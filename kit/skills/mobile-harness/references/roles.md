# 角色与阶段路由（gam_role.py）

本文件是 `scripts/gam_role.py` 的完整说明：角色 × 阶段矩阵、动作目录、受管理配置、退出行为与交接协议。快速上手见本技能 SKILL.md 的"通用/角色执行规划入口"，接入与跨运行时交接见 `docs/角色模式与Multica接入.md`。

## 一、两种模式

| 模式 | 进入条件 | 行为 |
|------|----------|------|
| 通用（universal） | 项目没有 `.gam/roles.json`，且未传 `--role` | 输出 Learn→Guard→Review→Score 经典路由；**不新增执行前提**；`--phase`/`--action` 仅原样回显、不校验不限制 |
| 角色（role） | 显式 `--role`，或 `.gam/roles.json` + `MULTICA_AGENT_ID` 映射命中 | 必须**显式 `--phase`**；输出该角色在此阶段允许的动作与交付说明；`--action` 逐动作判定 |

- 角色来源只有两种：显式 `--role`，或受管理映射。两者同时存在必须一致：显式同角色可通过，异角色拒绝（映射不能被参数覆盖）。
- **仅有 `MULTICA_AGENT_ID` 等环境变量不会激活角色模式**——映射只在项目存在 `.gam/roles.json` 时读取。
- 除 `MULTICA_AGENT_ID`（且仅在存在配置时）外，CLI 不读取任何身份类环境变量；**文字自称角色不产生任何权限**。
- 角色模式遇未知角色/阶段/动作、越权、映射缺失或配置损坏：退出码 2 + stderr 可操作原因，**不回退通用模式**。

## 二、角色 × 阶段矩阵（固定）

| 阶段 | frontend | backend | development-lead | qa-engineer | qa-manager |
|------|:---:|:---:|:---:|:---:|:---:|
| learn | ✅ | ✅ | ✅ | ✅ | ✅ |
| implement | ✅ | ✅ | — | — | — |
| development-review | — | — | ✅ | — | — |
| qa-execution | — | — | — | ✅ | — |
| qa-acceptance | — | — | — | — | ✅ |
| score | — | — | ✅ | — | ✅ |

分工要点（与设计行为约定一致）：

- 五种角色均能 learn。
- implement 阶段：frontend 跑 **mobile-guard**（移动端 Guard），backend 跑**项目服务端自检**；两者都**仅提交证据**，不产生验收结论。
- development-review：development-lead 发起/执行**独立只读代码审查**（另一 Agent/会话、独立上下文）并负责研发验收。
- qa-execution：qa-engineer 对**固定版本**独立测试，可用 visual。
- qa-acceptance：qa-manager 审核证据链，给**测试质量结论**。
- score：技能、项目指引或关卡变更后，development-lead 发起评估并指派 qa-manager，用 `mobile-score` 运行基线对比并回报。

## 三、动作目录与 kind

每个动作有唯一 id 和一个 `kind`，审批动作与自检、辅助审查机器可区分：

| kind | 含义 | 能否审批 |
|------|------|:---:|
| `execution` | 执行类：具体做事 | 否 |
| `self-check` | 自检类：对本人产出跑关卡/自检，仅提交证据 | 否 |
| `auxiliary-review` | 辅助审查类：走查/视觉/diff 自查，产出发现但不构成审批 | 否 |
| `approval` | 审批类：阶段验收结论（通过/打回） | **是** |
| `handoff` | 交接类：按协议把任务与证据交给下一角色/阶段 | 否 |

全表审批动作只有两个：

- `development-review` / `record-dev-acceptance`（development-lead）：研发验收结论。
- `qa-acceptance` / `conclude-test-quality`（qa-manager）：GO / CONDITIONAL_GO / NO_GO / INCOMPLETE。

审批输出带 `authority_note`：审批权限来自 **Multica 指派与宿主工作区 ACL**，按实际身份鉴权；本 CLI 只做工作流路由，**不伪装为安全边界**。

各阶段动作速览：

| 阶段 | 动作（kind） |
|------|--------------|
| learn | `init-context`（execution）· `read-context`（execution）· `read-memory`（execution）· `survey-code`（auxiliary-review）；初始化和共享台账更新由开发经理执行，开发与 QA 分别通过 `read-implementation-scope` 和 `read-test-scope` 核对范围 |
| implement | `edit-code`（execution）· `survey-diff`（auxiliary-review）· `run-mobile-guard`（self-check，frontend）· `run-server-self-check`（self-check，backend）· `submit-evidence`（handoff） |
| development-review | `read-dev-evidence`（execution）· `verify-workspace`（execution）· `dispatch-independent-review`（execution）· `review-findings`（auxiliary-review）· `record-dev-acceptance`（**approval**） |
| qa-execution | `read-dev-evidence`（execution）· `verify-fixed-version`（execution）· `run-independent-test`（execution）· `run-visual-qa`（auxiliary-review）· `submit-test-results`（handoff） |
| qa-acceptance | `read-test-evidence`（execution）· `audit-must-run`（execution）· `conclude-test-quality`（**approval**） |
| score | development-lead：`request-score`、`record-improvements`（handoff）；qa-manager：`run-skill-eval`（execution）、`judge-eval-results`（auxiliary-review） |

## 四、CLI 契约

```
python3 <技能目录>/scripts/gam_role.py [--project DIR] [--role ID] [--phase ID] [--action ID]
```

- `--project` 缺省取 `$ZCODE_PROJECT_DIR`，否则当前目录（与 mobile-guard 一致）。
- **成功打印 JSON**（stdout 仅 JSON，UTF-8）；**拒绝退出码 2**，原因与可操作提示写 stderr，stdout 保持为空。
- 角色模式省略 `--action` = 列出该角色此阶段的动作与交付说明；给出 `--action` = 逐动作判定（`allowed: true` 或退出 2）。
- 通用模式 `--phase`/`--action` 不校验不限制，输出里的 `note`/`compat` 字段即明文兼容说明。
- 回归测试：`python3 -m unittest discover -s kit/skills/mobile-harness/tests -v`。

## 五、受管理配置 `.gam/roles.json`

```json
{"version": 1, "agents": {"<Multica Agent ID>": "frontend"}}
```

- 由**项目维护者**配置；映射目标只能是 `frontend`、`backend`、`development-lead`、`qa-engineer`、`qa-manager`。
- 发现配置（文件存在）即进入受管理模式，以下情形**一律退出 2**，不回退通用模式：

| 情形 | 行为 |
|------|------|
| `MULTICA_AGENT_ID` 缺失/为空 | 拒绝（缺身份） |
| ID 未登记在 `agents` | 拒绝（未登记） |
| 文件无法打开 / 不是合法 JSON | 拒绝 |
| `version` 缺失或 ≠ 1 | 拒绝 |
| 缺 `agents` 对象 / 映射目标不是五种角色之一 | 拒绝 |
| 显式 `--role` ≠ 映射角色 | 拒绝（不能被参数覆盖；同角色可通过） |

- 配置语法由本 CLI（入口侧）定义；宿主 Stop hook 只判断"项目是否存在 `.gam/roles.json`"来决定是否代跑关卡，不复制解析规则。
- 允许**仓库内**或**独立角色会话**（cwd 在项目外）调用：独立会话用 `--project <仓库>` 指向同一份配置即可。

## 六、交接协议（跨阶段/跨运行时）

Guard 证据交接到同一 Multica Issue 或其阶段子任务，必须携带：

1. **Task ID**（交接说明显式提供；不依赖 `MULTICA_TASK_ID` 对任意子进程可见）；
2. **固定 Commit**（完整 SHA；后续运行必须核对 Commit）；
3. **关卡档位与必跑项实际结果**（PASS/FAIL/SKIP 语义照旧；**必跑项 SKIP 不能进入下一阶段**）;
4. **可访问的报告或 CI 链接**——角色交接的 gate run 使用显式报告接口：`gate run --report PATH --task-id ID --commit FULL_SHA`（该报告端接口由 mobile-guard 承担，本 CLI 只引用不实现）。

证据判定（由 development-review / qa-acceptance 的读取动作执行）：报告缺失、格式错误、重复报告或 Commit 与实际检出的完整 Git HEAD 不符 → 拒绝作为交付/验收证据，不修改已有文件。

Score 在同一 Issue 或其子任务中交接。发起记录包含 Task ID、两个版本、变更假设、统一任务与运行条件。测试经理提交两侧轨迹或链接、对比报告及证据缺口，开发经理记录后续事项。

## 七、职责边界（不是安全边界）

| 层 | 职责 |
|----|------|
| 角色质量门禁（gam_role.py + 角色阶段步骤） | 工作流控制：谁能进哪个阶段、做什么动作、按什么协议交接 |
| 宿主工作区权限（ZCode/Codex ACL、git、文件系统） | 按实际身份控制真正能读写什么 |
| Multica / CI | 角色指派、阶段与任务状态、按实际身份的 issue/CI 鉴权 |

角色路由不伪装为安全边界：它约束"流程该怎么做"，不替代宿主 ACL 与平台鉴权。
