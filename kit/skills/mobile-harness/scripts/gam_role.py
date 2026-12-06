#!/usr/bin/env python3
"""gam_role.py — mobile-harness 通用/角色执行规划路由 CLI。

用法：
  gam_role.py [--project DIR]                                     # 通用模式：输出 Learn→Guard→Review→Score 路由
  gam_role.py [--project DIR] --role ID --phase ID                # 角色模式：列出该角色在此阶段的动作与交付说明
  gam_role.py [--project DIR] --role ID --phase ID --action ID    # 角色模式：判定单个动作是否允许
  gam_role.py [--project DIR] --role ID                           # 拒绝：角色模式需要显式阶段（错误里列出可用阶段）

行为约定：
  - 成功打印 JSON（stdout 仅 JSON，UTF-8）；拒绝退出码 2，原因与可操作提示写 stderr，stdout 保持为空。
  - 角色来源只有两种：显式 --role，或 <项目>/.gam/roles.json + 环境变量 MULTICA_AGENT_ID 的映射。
    两者同时存在时必须一致（显式同角色可通过，异角色拒绝，不能被参数覆盖）。
  - 仅在项目存在 .gam/roles.json 时读取 MULTICA_AGENT_ID 作为映射输入；只有环境变量、无配置文件时
    不激活角色模式（仍走通用模式）。除 MULTICA_AGENT_ID 外不读取任何身份类环境变量——
    文字自称角色不产生任何权限。
  - 无角色输出通用模式；--phase/--action 只在角色模式作为限制，通用模式原样回显且不生效（见输出 note）。
  - 角色模式必须显式 --phase；未知角色/阶段/动作、越权、映射缺失或配置损坏一律退出 2，不回退通用模式。
  - 审批（approval）动作只有两个：development-lead 的研发验收（development-review 阶段）、
    qa-manager 的测试质量结论（qa-acceptance 阶段）。自检（self-check）与辅助审查
    （auxiliary-review）动作只产出证据或发现，不构成审批。审批权限来自 Multica 指派与宿主 ACL，
    本 CLI 只做工作流路由，不伪装为安全边界。
  - 报告端接口由 mobile-guard（gate run --report PATH --task-id ID --commit FULL_SHA）承担；
    本 CLI 只在交接说明中引用它，不实现报告写入。
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROLES = ("frontend", "backend", "development-lead", "qa-engineer", "qa-manager")
PHASES = ("learn", "implement", "development-review", "qa-execution", "qa-acceptance", "score")
KINDS = ("execution", "self-check", "auxiliary-review", "approval", "handoff")

MANAGED_CONFIG_REL = Path(".gam") / "roles.json"
SUPPORTED_CONFIG_VERSION = 1

ROLE_TITLES = {
    "frontend": "前端/插件入口开发",
    "backend": "后端/执行与报告开发",
    "development-lead": "开发经理（架构/审查/研发验收）",
    "qa-engineer": "QA 工程师（独立测试执行）",
    "qa-manager": "QA 经理（测试质量结论）",
}

# 阶段 → 允许进入的角色（设计固定矩阵；五种角色均能 learn）
PHASE_ROLES = {
    "learn": ["frontend", "backend", "development-lead", "qa-engineer", "qa-manager"],
    "implement": ["frontend", "backend"],
    "development-review": ["development-lead"],
    "qa-execution": ["qa-engineer"],
    "qa-acceptance": ["qa-manager"],
    "score": ["development-lead", "qa-manager"],
}

PHASE_META = {
    "learn": {
        "title": "Learn（开工）",
        "entry": "接到任务、进入项目。",
        "exit": "项目地图及本阶段的职责、范围和交付标准已确认；缺少共享上下文时通知开发经理。",
    },
    "implement": {
        "title": "Implement（实现）",
        "entry": "PLAN 台账有一项进行中。",
        "exit": "改动完成且自检关卡通过；证据（报告/任务 ID/固定 Commit）齐全后交接 development-review。",
    },
    "development-review": {
        "title": "Development Review（研发验收）",
        "entry": "收到开发证据：Task ID、固定 Commit、关卡档位与必跑项实际结果、可访问报告。",
        "exit": "给出研发验收结论；通过 → 交接 qa-execution（携带固定 Commit），打回 → 列修复事项退回 implement。",
    },
    "qa-execution": {
        "title": "QA Execution（独立测试）",
        "entry": "收到研发验收通过的固定 Commit 与交接说明。",
        "exit": "对固定版本完成独立测试（可用 visual），测试结果与证据交接 qa-acceptance。",
    },
    "qa-acceptance": {
        "title": "QA Acceptance（测试质量结论）",
        "entry": "收到 QA 证据链：报告、Task ID、固定 Commit、必跑项及实际结果。",
        "exit": "给出 GO / CONDITIONAL_GO / NO_GO / INCOMPLETE 结论与缺口说明。",
    },
    "score": {
        "title": "Score（Agent 执行评估）",
        "entry": "技能、项目指引或关卡变更后，开发经理发起评估并指派测试经理。",
        "exit": "测试经理回报基线对比和证据，开发经理记录结论与后续改进。",
    },
}

AUTHORITY_NOTE = (
    "审批权限来自 Multica 指派与宿主工作区 ACL，按实际身份鉴权；"
    "本判定只是工作流路由，文字自称角色不会获得任何审批权限。"
)


def _act(action_id, kind, title, how, roles=None, evidence=None, authority=False):
    """动作定义：roles=None 表示阶段内所有角色可用；authority=True 标记审批动作。"""
    return {
        "action": action_id,
        "kind": kind,
        "title": title,
        "how": how,
        "roles": list(roles) if roles else None,
        "evidence": evidence,
        "authority": authority,
    }


GATE_HANDOFF_FLAGS = "--report PATH --task-id ID --commit FULL_SHA"
EVIDENCE_MUST_CARRY = [
    "Task ID（交接说明显式提供，不依赖 MULTICA_TASK_ID 对子进程可见）",
    "固定 Commit（完整 SHA；后续运行必须核对 Commit）",
    "关卡档位与必跑项实际结果（PASS/FAIL/SKIP；必跑项 SKIP 不得交接）",
    "可访问的报告路径或 CI 链接（gate run 角色交接用 %s）" % GATE_HANDOFF_FLAGS,
]

# 阶段 → 动作目录（每个阶段动作可区分；kind 区分执行/自检/辅助审查/审批/交接）
PHASE_ACTIONS = {
    "learn": [
        _act("init-context", "execution", "建立项目地图",
             "无 AGENTS.md 时由开发经理调用 mobile-context init 并填实占位；已有地图不重建。",
             roles=["development-lead"]),
        _act("update-task-plan", "execution", "维护任务台账",
             "按任务范围写入任务拆分与验收标准。",
             roles=["development-lead"]),
        _act("read-context", "execution", "读项目地图与平台参考",
             "读 AGENTS.md；需要平台知识时用 mobile-platforms，只读对应平台那份。"),
        _act("read-implementation-scope", "execution", "确认开发任务范围",
             "确认负责的模块、目标平台、接口约定和验收标准。",
             roles=["frontend", "backend"]),
        _act("read-test-scope", "execution", "确认测试和验收范围",
             "核对测试计划、必测场景和指定的验证环境。",
             roles=["qa-engineer", "qa-manager"]),
        _act("read-memory", "execution", "读跨轮记忆",
             "读 .agent/memory/：PLAN.md 找进行中项，DECISIONS.md 看最新 3 条，BUGS.md 避免踩坑。"),
        _act("survey-code", "auxiliary-review", "只读代码走查",
             "按地图只读走查相关模块；不修改代码、不下验收结论，发现仅供参考。"),
    ],
    "implement": [
        _act("edit-code", "execution", "按 PLAN 单项实现",
             "一次只推进 PLAN 一项，改动聚焦，不顺手重构无关代码。"),
        _act("survey-diff", "auxiliary-review", "提交前自查 diff",
             "git diff 走查本人改动；辅助性质，不替代独立代码审查。"),
        _act("run-mobile-guard", "self-check", "运行 mobile-guard 关卡并仅提交证据",
             "commit 档随改随跑，交接前跑 push 档；gate run 角色交接用 %s。"
             % GATE_HANDOFF_FLAGS,
             roles=["frontend"],
             evidence="自检动作只提交证据，不产生验收结论；必跑项 SKIP 不得交接。"),
        _act("run-server-self-check", "self-check", "运行项目服务端自检并仅提交证据",
             "按项目自身的构建/测试/lint 入口自检；结果仅作为证据提交，不产生验收结论。",
             roles=["backend"],
             evidence="自检动作只提交证据；必跑项 SKIP 不得交接。"),
        _act("submit-evidence", "handoff", "提交开发证据并交接 development-review",
             "按交接协议把任务交给 development-lead；后续运行必须核对 Commit。",
             evidence="；".join(EVIDENCE_MUST_CARRY)),
    ],
    "development-review": [
        _act("read-dev-evidence", "execution", "核对开发证据",
             "检查报告存在且格式正确、Task ID 与 Commit 完整、Commit 与实际检出的完整 Git HEAD 一致；"
             "缺失、格式错误、重复报告或 Commit 不符 → 拒绝作为交付证据并退回。"),
        _act("verify-workspace", "execution", "核对工作区真实状态",
             "确认工作区针对已提交版本：跟踪内容无未提交改动；普通未跟踪文件由平台 Guard 检查，"
             "交付报告路径单独保存。"),
        _act("dispatch-independent-review", "execution", "发起独立只读代码审查",
             "派另一 Agent/会话从独立上下文审查（mobile-review 外部独立角色审查入口）；"
             "Multica 外部审查角色接手时直接以该会话执行审查，不再递归创建子 Agent。"),
        _act("review-findings", "auxiliary-review", "复核独立审查发现",
             "按 P0/P1/P2 复核发现、影响与复现路径；修复循环 ≤3 轮，每轮重跑 guard commit 档。"),
        _act("record-dev-acceptance", "approval", "研发验收结论",
             "给出通过/打回结论；通过则携带固定 Commit 交接 qa-execution，打回则列修复事项退回 implement。",
             authority=True),
    ],
    "qa-execution": [
        _act("read-dev-evidence", "execution", "读取开发证据与固定 Commit",
             "核对交接说明中的 Task ID、固定 Commit、必跑项结果与报告/CI 链接。"),
        _act("verify-fixed-version", "execution", "核对被测版本",
             "确认被测检出 = 交接的固定 Commit（后续运行必须核对 Commit）；不一致停止测试并退回。"),
        _act("run-independent-test", "execution", "对固定版本独立测试",
             "独立执行测试矩阵；不修改被测代码与关卡配置。"),
        _act("run-visual-qa", "auxiliary-review", "visual 走查（可用）",
             "mobile-review visual 模式截图走查 UI；辅助审查，发现不构成测试质量结论。"),
        _act("submit-test-results", "handoff", "提交测试结果并交接 qa-acceptance",
             "把测试结果与证据交给 qa-manager。",
             evidence="；".join(EVIDENCE_MUST_CARRY)),
    ],
    "qa-acceptance": [
        _act("read-test-evidence", "execution", "审核 QA 证据链",
             "核对报告存在且格式正确、Task ID、固定 Commit 与必跑项实际结果；"
             "缺失、格式错误、重复报告或 Commit 不符 → 拒绝作为验收输入。"),
        _act("audit-must-run", "execution", "核对必跑项",
             "必跑项 SKIP 不得给 GO；PASS/FAIL/SKIP 与退出 0/1/2 语义照旧。"),
        _act("conclude-test-quality", "approval", "测试质量结论",
             "给出 GO / CONDITIONAL_GO / NO_GO / INCOMPLETE 与缺口说明。",
             authority=True),
    ],
    "score": [
        _act("request-score", "handoff", "发起 Score 并指派测试经理",
             "技能、项目指引或关卡变更后，在原 Multica Issue 或其子任务登记评估，指派 qa-manager。"
             "说明变更假设、基线和候选版本、同一任务、模型、运行时和评分套件。",
             roles=["development-lead"]),
        _act("run-skill-eval", "execution", "运行 mobile-score 基线对比",
             "在匹配条件下取得基线和候选轨迹，对两侧运行同一套件，再用 compare --revision 对比。",
             roles=["qa-manager"]),
        _act("judge-eval-results", "auxiliary-review", "判断 Agent 执行变化",
             "核对准确率、tokens、耗时和轨迹证据，回报改善、持平、退步或证据不足。",
             roles=["qa-manager"]),
        _act("record-improvements", "handoff", "写回改进事项",
             "复核测试经理的报告，将结论和下一轮事项记入 Issue、DECISIONS 或路线图。",
             roles=["development-lead"]),
    ],
}

UNIVERSAL_LOOP = [
    {"step": "learn", "skill": "mobile-context / mobile-platforms",
     "when": "进入项目第一步：建/读 AGENTS.md 地图，按需只读对应平台参考"},
    {"step": "guard", "skill": "mobile-guard",
     "when": "每次改完代码、声称完成前跑 commit 档；提交/推送前跑 push 档"},
    {"step": "review", "skill": "mobile-review",
     "when": "关键改动、大 diff、安全/权限相关改动，需要第二双眼睛时"},
    {"step": "score", "skill": "mobile-score",
     "when": "改了技能本体 / AGENTS.md / 关卡配置之后，技能自检"},
]

UNIVERSAL_NOTE = (
    "通用模式：项目未配置角色（.gam/roles.json 不存在）且未显式指定 --role，"
    "保留现有技能入口与 Learn→Guard→Review→Score 循环，不新增执行前提。"
    "仅有 MULTICA_AGENT_ID 等环境变量不会激活角色模式。"
    "--phase/--action 限制只在角色模式生效，此处仅原样回显、不作为限制。"
)


# ---------------------------------------------------------------------------
# 拒绝与输出
# ---------------------------------------------------------------------------

def reject(reason, hints=()):
    """拒绝：原因 + 可操作提示写 stderr，退出码 2；stdout 保持为空。"""
    sys.stderr.write("gam_role 拒绝: %s\n" % reason)
    for h in hints:
        sys.stderr.write("  %s\n" % h)
    sys.exit(2)


def emit(payload):
    """成功：stdout 仅 JSON（UTF-8、缩进 2）。"""
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _action_allowed_for(action, role):
    return action["roles"] is None or role in action["roles"]


def _public_action(action):
    out = {
        "action": action["action"],
        "kind": action["kind"],
        "title": action["title"],
        "how": action["how"],
        "approval": bool(action["authority"]),
    }
    if action["evidence"]:
        out["evidence"] = action["evidence"]
    if action["authority"]:
        out["authority_note"] = AUTHORITY_NOTE
    return out


def _phase_handoff(phase, role, action=None):
    """阶段出口的交付说明（handoff 目标与必带项）。"""
    if phase == "implement":
        return {
            "to_phase": "development-review",
            "to_role": "development-lead",
            "must_carry": EVIDENCE_MUST_CARRY,
            "gate_flags": GATE_HANDOFF_FLAGS,
            "note": "报告端接口由 mobile-guard（后端任务）承担，本 CLI 只做路由与交接说明。",
        }
    if phase == "development-review":
        return {
            "to_phase": "qa-execution（通过）或 implement（打回）",
            "to_role": "qa-engineer（通过）或原实现角色（打回）",
            "must_carry": EVIDENCE_MUST_CARRY,
            "note": "研发验收通过必须携带固定 Commit；后续运行必须核对 Commit。",
        }
    if phase == "qa-execution":
        return {
            "to_phase": "qa-acceptance",
            "to_role": "qa-manager",
            "must_carry": EVIDENCE_MUST_CARRY,
            "note": "测试结果针对固定版本；qa-acceptance 复核证据链后给测试质量结论。",
        }
    if phase == "qa-acceptance":
        return {
            "to_phase": "总协调者/同一 Multica Issue",
            "to_role": None,
            "must_carry": ["GO / CONDITIONAL_GO / NO_GO / INCOMPLETE 结论", "缺口说明", "候选 Commit"],
            "note": "结论发布到 Issue；后续候选版本需重新走验收。",
        }
    if phase == "score":
        if action == "record-improvements":
            return {
                "to_phase": "implement",
                "to_role": None,
                "must_carry": ["评估结论与证据", "后续改进事项"],
            }
        if role == "development-lead":
            return {
                "to_phase": "score",
                "to_role": "qa-manager",
                "must_carry": ["Task ID", "基线与候选版本", "任务、模型、运行时与评分套件", "变更假设"],
            }
        return {
            "to_phase": "score",
            "to_role": "development-lead",
            "must_carry": ["Task ID", "两侧轨迹或链接", "对比报告", "结论与证据缺口"],
        }
    return None


# ---------------------------------------------------------------------------
# 角色解析
# ---------------------------------------------------------------------------

def resolve_project(raw):
    path = Path(os.path.abspath(os.path.expanduser(raw)))
    if not path.is_dir():
        reject("项目目录不存在: %s" % path, ["用 --project 指向已存在的项目根目录"])
    return path


def load_roles_config(project):
    """读取 <项目>/.gam/roles.json。

    返回 (config 或 None, path)。文件不存在 → (None, path)；无法打开或格式不正确 → 直接退出 2。
    """
    resolved = project.resolve()
    repo_root = next((ancestor for ancestor in (resolved, *resolved.parents)
                      if (ancestor / ".git").exists()), resolved)
    path = repo_root / MANAGED_CONFIG_REL
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        if not path.is_symlink():
            return None, path
        reject("仓库角色配置无法打开: %s（%s）" % (path, e.strerror))
    except (OSError, UnicodeError) as e:
        reject("仓库角色配置无法打开: %s（%s）" % (path, e),
               ["修复文件权限，或删除损坏的 .gam/roles.json（受管理模式随删除回到通用模式）"])
    try:
        data = json.loads(raw)
    except ValueError as e:
        reject("仓库角色配置不是合法 JSON: %s（%s）" % (path, e),
               ["修正 .gam/roles.json 语法后再调用"])
    if not isinstance(data, dict):
        reject("仓库角色配置格式不正确（顶层必须是对象）: %s" % path,
               ['合法格式：{"version":1,"agents":{"<Multica Agent ID>":"<角色 ID>"}}'])
    if "version" not in data:
        reject("仓库角色配置缺少 version 字段: %s" % path,
               ['当前仅支持 {"version":1,...}'])
    if type(data["version"]) is not int or data["version"] != SUPPORTED_CONFIG_VERSION:
        reject("仓库角色配置版本不受支持: version=%r（仅支持 %d）: %s"
               % (data["version"], SUPPORTED_CONFIG_VERSION, path),
               ["升级配置或改回 version=1"])
    agents = data.get("agents")
    if not isinstance(agents, dict):
        reject("仓库角色配置缺少 agents 对象: %s" % path,
               ['合法格式：{"version":1,"agents":{"<Multica Agent ID>":"<角色 ID>"}}'])
    for agent_id, role_id in agents.items():
        if not isinstance(agent_id, str) or not agent_id.strip():
            reject("仓库角色配置 agents 存在空键: %s" % path,
                   ["agents 的键必须是 MULTICA_AGENT_ID 全文"])
        if role_id not in ROLES:
            reject("仓库角色配置存在未知角色映射目标: %r → %r: %s" % (agent_id, role_id, path),
                   ["映射目标只能是: %s" % ", ".join(ROLES)])
    return data, path


def resolve_role(args, project):
    """返回 (role, source)；source ∈ explicit | managed。无角色 → (None, None)。"""
    config, path = load_roles_config(project)
    explicit = args.role
    if config is None:
        # 无配置：只有显式 --role 才进入角色模式；环境变量本身不激活角色模式。
        if explicit is not None:
            if explicit not in ROLES:
                reject("未知角色: %s" % explicit,
                       ["可选角色: %s" % ", ".join(ROLES)])
            return explicit, "explicit"
        return None, None
    # 受管理模式：配置存在即要求身份映射，显式 --role 只能与之相同。
    env_id = os.environ.get("MULTICA_AGENT_ID")  # 仅作为映射输入读取
    if not env_id:
        reject("项目已配置角色（%s）但未提供 MULTICA_AGENT_ID" % path,
               ["受管理模式要求 daemon 提供的 MULTICA_AGENT_ID；缺失即拒绝，不回退通用模式",
                "若确要通用模式，请由项目维护者移除 .gam/roles.json"])
    agents = config["agents"]
    if env_id not in agents:
        reject("MULTICA_AGENT_ID 未在 .gam/roles.json 登记: %s" % env_id,
               ["已登记的 Agent ID 数: %d；请项目维护者补登记或核对身份" % len(agents)])
    mapped = agents[env_id]
    if explicit is not None and explicit != mapped:
        reject("环境映射角色为 %s，不能被参数 --role %s 覆盖" % (mapped, explicit),
               ["显式同角色可通过：--role %s；异角色请走 Multica 重新指派" % mapped])
    return mapped, "managed"


# ---------------------------------------------------------------------------
# 角色模式判定
# ---------------------------------------------------------------------------

def phase_catalog(phase):
    """阶段内全部动作（含其他角色的），用于精确报错。"""
    return PHASE_ACTIONS.get(phase, [])


def actions_for(role, phase):
    return [a for a in phase_catalog(phase) if _action_allowed_for(a, role)]


def role_phase_listing(role, source, phase, project, action=None):
    actions = actions_for(role, phase)
    meta = PHASE_META[phase]
    payload = {
        "mode": "role",
        "project": str(project),
        "resolved_role": role,
        "role_title": ROLE_TITLES[role],
        "role_source": source,
        "phase": phase,
        "phase_title": meta["title"],
        "allowed": True,
        "entry": meta["entry"],
        "exit": meta["exit"],
        "actions": [_public_action(a) for a in actions],
        "kinds": {
            "execution": "执行类：具体做事",
            "self-check": "自检类：对本人产出跑关卡/自检，仅提交证据，不产生验收结论",
            "auxiliary-review": "辅助审查类：走查/视觉等，产出发现但不构成审批",
            "approval": "审批类：阶段验收结论（通过/打回），仅 development-lead 与 qa-manager 拥有",
            "handoff": "交接类：按协议把任务与证据交给下一角色/阶段",
        },
    }
    handoff = _phase_handoff(phase, role, action)
    if handoff:
        payload["handoff"] = handoff
    return payload


def adjudicate(role, source, phase, action_id, project):
    """判定单个动作。未知/越权/不属于该阶段一律拒绝退出 2。"""
    allowed = actions_for(role, phase)
    for a in allowed:
        if a["action"] == action_id:
            payload = role_phase_listing(role, source, phase, project, action_id)
            payload.pop("actions")
            payload["action"] = action_id
            detail = _public_action(a)
            payload.update(detail)
            payload["allowed"] = True
            return payload
    # 拒绝路径：给出可操作差别化原因
    catalog = {a["action"]: a for a in phase_catalog(phase)}
    if action_id in catalog:
        owner = catalog[action_id]["roles"]
        reject("角色 %s 在阶段 %s 无权执行动作 %s（该动作属于: %s）"
               % (role, phase, action_id, ", ".join(owner or [])),
               ["阶段 %s 中角色 %s 的可用动作: %s" % (phase, role, ", ".join(a["action"] for a in allowed) or "（无）"),
                "如需该动作，请在 Multica 把任务指派给对应角色"])
    elsewhere = [p for p in PHASES if any(a["action"] == action_id for a in phase_catalog(p))]
    if elsewhere:
        reject("动作 %s 不属于阶段 %s（出现在阶段: %s）" % (action_id, phase, ", ".join(elsewhere)),
               ["先 --phase 切到正确阶段再判定动作",
                "阶段 %s 中角色 %s 的可用动作: %s"
                % (phase, role, ", ".join(a["action"] for a in actions_for(role, phase)) or "（无）")])
    reject("未知动作: %s" % action_id,
           ["阶段 %s 的可用动作: %s"
            % (phase, ", ".join(a["action"] for a in phase_catalog(phase)) or "（无）"),
            "省略 --action 可列出角色在此阶段的全部动作"])


def role_phases(role):
    return [p for p in PHASES if role in PHASE_ROLES[p]]


def require_phase_in_role_mode(args, role, source):
    if not args.phase:
        allowed = role_phases(role)
        reject("角色模式需要显式 --phase（角色 %s）" % role,
               ["角色 %s 允许的阶段: %s" % (role, ", ".join(allowed)),
                "示例: --phase %s" % allowed[0]])
    if args.phase not in PHASES:
        reject("未知阶段: %s" % args.phase,
               ["合法阶段: %s" % ", ".join(PHASES)])
    if role not in PHASE_ROLES[args.phase]:
        reject("角色 %s 不能进入阶段 %s" % (role, args.phase),
               ["角色 %s 允许的阶段: %s" % (role, ", ".join(role_phases(role))),
                "阶段 %s 属于角色: %s" % (args.phase, ", ".join(PHASE_ROLES[args.phase])),
                "如需该阶段工作，请在 Multica 把任务指派给对应角色"])


# ---------------------------------------------------------------------------
# 通用模式
# ---------------------------------------------------------------------------

def universal_output(args, project):
    payload = {
        "mode": "universal",
        "project": str(project),
        "resolved_role": None,
        "role_source": None,
        "loop": UNIVERSAL_LOOP,
        "note": UNIVERSAL_NOTE,
    }
    if args.phase is not None:
        payload["requested_phase"] = {"value": args.phase, "enforced": False}
    if args.action is not None:
        payload["requested_action"] = {"value": args.action, "enforced": False}
    if args.phase is not None or args.action is not None:
        payload["compat"] = ("通用模式不校验/不限制 --phase 与 --action；"
                             "需要阶段与动作判定请显式传 --role 进入角色模式。")
    return payload


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        prog="gam_role.py",
        description="mobile-harness 通用/角色执行规划路由 CLI（成功打印 JSON，拒绝退出 2）")
    p.add_argument("--project", default=None,
                   help="项目根目录；缺省取 $ZCODE_PROJECT_DIR，否则当前目录")
    p.add_argument("--role", default=None,
                   help="显式角色 ID；与 .gam/roles.json 映射同时存在时必须一致"
                        "（未知角色在角色解析时拒绝，不用 choices 拦截以保持通用模式兼容）")
    p.add_argument("--phase", default=None,
                   help="阶段 ID；只在角色模式作为限制并校验，通用模式仅回显不校验")
    p.add_argument("--action", default=None,
                   help="动作 ID；与 --phase 同用时逐动作判定，角色模式省略则列出可用动作")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    raw_project = args.project or os.environ.get("ZCODE_PROJECT_DIR") or os.getcwd()
    project = resolve_project(raw_project)
    role, source = resolve_role(args, project)
    if role is None:
        emit(universal_output(args, project))
        return 0
    require_phase_in_role_mode(args, role, source)
    if not args.action:
        emit(role_phase_listing(role, source, args.phase, project))
    else:
        emit(adjudicate(role, source, args.phase, args.action, project))
    return 0


if __name__ == "__main__":
    sys.exit(main())
