# 角色模式与 Multica 接入

本指南面向把 GoogleAgentMode 接入 Multica（或类似多 Agent 平台）的项目维护者与各角色 Agent，说明：角色路由的启用方式、职责边界、CLI 契约、交接协议，以及一条可直接执行的 **ZCode ↔ Codex 跨运行时交接例子**。技能侧速查见 `kit/skills/mobile-harness/SKILL.md` 与 `kit/skills/mobile-harness/references/roles.md`。

## §1 概念：通用模式 vs 角色模式

| 模式 | 进入条件 | 行为 |
|------|----------|------|
| 通用（universal） | 项目没有 `.gam/roles.json`，且未显式 `--role` | 保留现有技能入口与 Learn→Guard→Review→Score 循环与宿主行为，**不新增执行前提**；`--phase`/`--action` 仅回显不限制 |
| 角色（role） | 显式 `--role`，或项目存在 `.gam/roles.json` 且 `MULTICA_AGENT_ID` 映射命中 | 必须显式 `--phase`；只允许该角色该阶段的动作；越权/未知/冲突/缺失身份退出 2，不回退通用 |

关键兼容约定：

- **仅有 Multica 环境变量不会激活角色模式**。`MULTICA_AGENT_ID` 只在项目存在 `.gam/roles.json` 时作为映射输入读取；没有配置文件，环境变量再多也走旧模式。
- 角色映射不能被参数覆盖：受管理模式下显式 `--role` 与映射角色必须一致（同角色可通过，异角色拒绝）。
- 角色路由是**工作流程控制**，不伪装为安全边界：真正决定"能读写什么"的是宿主工作区权限；真正决定"是谁"的是 Multica/CI 按实际身份的鉴权。文字自称角色不产生任何权限（CLI 除 `MULTICA_AGENT_ID` 外不读取任何身份类环境变量）。

## §2 三个职责层：角色门禁 / 宿主 ACL / Multica issue

| 层 | 负责 | 不负责 |
|----|------|--------|
| 角色质量门禁（`gam_role.py` + 角色阶段步骤 + gate 证据判定） | 谁能进哪个阶段、做什么动作、按什么协议交接；必跑项 SKIP 不得进下一阶段；Commit 核对 | 不做文件系统权限控制；不替代身份鉴权 |
| 宿主工作区权限（ZCode/Codex ACL、git、文件系统） | 按实际身份控制真正能读写什么 | 不理解角色语义 |
| Multica issue（指派、阶段子任务、评论） | 角色→任务的所有权、阶段状态流转、跨运行时交接的讨论载体 | 不校验代码质量 |

维护者启用角色模式 = 在项目根放置 `.gam/roles.json` 并在 Multica 上按角色指派 issue；两者缺一不可。

## §3 受管理配置 `.gam/roles.json`

```json
{"version": 1, "agents": {"<Multica Agent ID>": "frontend"}}
```

- 由项目维护者维护；映射目标只能是 `frontend`、`backend`、`development-lead`、`qa-engineer`、`qa-manager`。
- 文件存在即进入受管理模式，以下情形 CLI 一律退出 2（不回退通用）：`MULTICA_AGENT_ID` 缺失/为空、ID 未登记、文件无法打开、坏 JSON、`version` 缺失或 ≠ 1、缺 `agents` 对象、映射目标未知、显式 `--role` ≠ 映射角色。
- 宿主 Stop hook 只判断"项目是否存在 `.gam/roles.json`"来决定是否代跑关卡（不复制解析规则）；有角色配置的工作区由明确的角色步骤调用关卡，保留通用工作流原 Stop 行为。
- 两套适配器提供同一套路由。会话未加载宿主钩子时，仍可通过 Skills 和显式 CLI 执行角色动作。

## §4 CLI 契约速查

```
python3 kit/skills/mobile-harness/scripts/gam_role.py [--project DIR] [--role ID] [--phase ID] [--action ID]
```

- 成功打印 JSON（stdout 仅 JSON）；拒绝退出码 2，原因写 stderr，stdout 为空。
- 角色模式省略 `--action` = 列出动作与交付说明；给 `--action` = 逐动作判定。
- `--project` 缺省取 `$ZCODE_PROJECT_DIR`，否则当前目录；独立会话（cwd 在项目外）用 `--project` 指向仓库即可共用同一份角色配置。
- 回归测试：`python3 -m unittest discover -s kit/skills/mobile-harness/tests -v`。
- 动作权限与类型见 [角色和阶段矩阵](../kit/skills/mobile-harness/references/roles.md)。

## §5 交接协议

交接到同一 Multica Issue 或其阶段子任务，交接说明必须携带：

1. **Task ID**——显式写明（不依赖 `MULTICA_TASK_ID` 对任意子进程可见）；
2. **固定 Commit**——完整 SHA；接手方运行前必须核对 `git rev-parse HEAD` 与之一致；
3. **关卡档位与必跑项及实际结果**——PASS/FAIL/SKIP 语义照旧，必跑项 SKIP 不能进入下一阶段；
4. **可访问的报告或 CI 链接**——角色交接的 gate run 使用显式报告接口：`gate run --report PATH --task-id ID --commit FULL_SHA`（报告端接口由 mobile-guard 承担；显式报告不得被 Stop 刷写，缺失/格式错误/重复/Commit 不符 → 拒绝作为交付证据）。

## §6 可执行例子：ZCode（frontend 实现）↔ Codex（独立审查接手）

frontend 角色在 ZCode 完成实现并提交证据，development-lead 在独立 Codex 会话接手审查。每个会话在自己的检出中设置 `REPO` 为目标项目 Git 根，`PROJECT` 为移动项目目录，`GAM_KIT` 为包含 `skills/` 的套件或插件目录。运行源码夹具时，`REPO` 指向 GoogleAgentMode 仓库，`PROJECT="$REPO/fixtures/h5-clean"`，`GAM_KIT="$REPO/kit"`。

### 第 0 步（维护者，一次性）：启用角色模式

```bash
cd "$REPO"
mkdir -p .gam
cat > .gam/roles.json <<'EOF'
{"version": 1, "agents": {"0aa1aaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa": "frontend",
                          "2cc2cccc-cccc-4ccc-9ccc-cccccccccccc": "development-lead",
                          "4ee4eeee-eeee-4eee-8eee-eeeeeeeeeeee": "qa-manager"}}
EOF
```

将示例 ID 换成对应 Multica Agent 的 ID。开发与 QA 角色同时接入时，把各自身份加入同一份映射。

### 第 1 步（ZCode，frontend 角色）：实现 → 自检 → 交接

```bash
cd "$REPO"
# ① 判模式（受管理时自动映射 frontend；显式同角色亦可 --role frontend）
python3 "$GAM_KIT/skills/mobile-harness/scripts/gam_role.py" --project "$PROJECT" --phase implement

# ② 按动作目录执行：edit-code → run-mobile-guard（commit 档随改随跑，交接前 push 档）
"$GAM_KIT/skills/mobile-guard/scripts/gate" run --project "$PROJECT" --level commit

# ③ 角色交接的 gate run：显式报告 + 任务与提交身份
TASK_ID="CHAR-9"
COMMIT="$(git rev-parse HEAD)"
"$GAM_KIT/skills/mobile-guard/scripts/gate" run --project "$PROJECT" --level push \
  --report ".agent/gate/handoff-$TASK_ID.json" --task-id "$TASK_ID" --commit "$COMMIT"

# ④ 逐动作自判（可选，确认自己没越权）
python3 "$GAM_KIT/skills/mobile-harness/scripts/gam_role.py" --project "$PROJECT" --phase implement --action submit-evidence
```

把 JSON 作为同一 Multica Issue 的附件，或将有读取权限的 CI 报告链接加入交接。独立检出通过附件或 CI 下载报告到本地。

```markdown
【implement → development-review 交接】
- Task ID: CHAR-9
- 固定 Commit: <上一步打印的完整 SHA>
- 基线 Commit: <审查范围起点的完整 SHA>
- 关卡: push；必跑 compile、unit-test、lockfile-integrity、protected-config-integrity 均 PASS
- 报告: Issue 附件 handoff-CHAR-9.json（或 CI 链接）
```

### 第 2 步（Codex，development-lead/外部审查角色）：核对 → 只读审查 → 验收

```bash
# 先在独立工作区检出交接单中的候选 Commit。
cd "$REPO"
REPORT="$HOME/Downloads/handoff-CHAR-9.json"
TASK_ID="CHAR-9"
# COMMIT 取交接单提供的完整 SHA。

# ① 用 --project 指向仓库，判定接手动作（受管理时由本机 MULTICA_AGENT_ID 映射为 development-lead）
python3 "$GAM_KIT/skills/mobile-harness/scripts/gam_role.py" --project "$PROJECT" \
  --role development-lead --phase development-review --action dispatch-independent-review

# ② 证据核对：报告存在、task_id/commit 与交接一致、工作区跟踪内容无未提交改动
python3 "$GAM_KIT/skills/mobile-review/scripts/verify_handover.py" --project "$PROJECT" \
  --report "$REPORT" --task-id "$TASK_ID" --commit "$COMMIT" \
  --level push --require compile unit-test lockfile-integrity protected-config-integrity

# ③ 以本会话为独立上下文执行只读审查：内联
#    kit/skills/mobile-review/references/prompts/reviewer.md + 对应平台 checklist；
#    外部审查角色接手后不再派生子 Agent。
# ④ 审查收敛后给出研发验收结论（审批动作 record-dev-acceptance），
#    通过则携固定 Commit 交接 qa-execution（qa-engineer 同协议接手）。
```

越权即拒绝（两边行为一致，可自测）：

```bash
python3 "$GAM_KIT/skills/mobile-harness/scripts/gam_role.py" --project "$PROJECT" \
  --role frontend --phase development-review
# → 退出码 2：角色 frontend 不能进入阶段 development-review（该阶段属于 development-lead）
```

## §7 第四层 Score

技能、项目指引或关卡变更后，开发经理在变更 Issue 下发起评估并指派测试经理。交接写明 Task ID、基线与候选版本、预期改进、评估问题、统一的模型与运行时，以及评分套件。

```bash
# 开发经理的 Multica 会话
python3 "$GAM_KIT/skills/mobile-harness/scripts/gam_role.py" \
  --project "$PROJECT" --phase score --action request-score

# 测试经理的 Multica 会话
python3 "$GAM_KIT/skills/mobile-harness/scripts/gam_role.py" \
  --project "$PROJECT" --phase score --action run-skill-eval

SCORE="$GAM_KIT/skills/mobile-score/scripts/run_evals.py"
python3 "$SCORE" run --trajectory baseline.jsonl --json baseline.json
python3 "$SCORE" run --trajectory candidate.jsonl --json candidate.json
python3 "$SCORE" compare baseline.json candidate.json --revision --json score-comparison.json
```

两侧轨迹分别标记 `baseline` 和 `kit`，记录 `meta.model` 和 `meta.revision`。测试经理按同一套件和模式评分，在原 Issue 回报执行得分变化、tokens、耗时、诊断及证据。若 `run` 退出 1 且已经生成报告，仍用该报告参与对比。若 `compare --revision` 拒绝输入，记录证据不足。开发经理据此记录结论和后续工作。

## §8 已知范围

- 无设备的移动构建（iOS/Android/HarmonyOS 模拟器缺失）或未认证的运行时：对应关卡按既有语义记 SKIP，仅记录真实范围，必跑项 SKIP 不得交接。
- L2 直调 gate 与原默认报告（`.agent/gate/last-run.json`）保留给旧工作流；角色交接一律走显式 `--report PATH --task-id ID --commit FULL_SHA`。

共享交接报告保留状态和耗时。调试时可在本地执行通用 Guard 查看命令与诊断。交接执行所用的 `.gam/gate.override.json` 须已纳入候选提交。
