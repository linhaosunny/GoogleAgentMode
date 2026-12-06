# ARCHITECTURE — 结构、数据流与设计决策

## ① 问题与主张

Agent 在移动项目里失败的方式很固定：没读上下文就动手（不知道去哪找什么、改完跑什么）、声称"构建通过"却没跑过确定性命令、自己写自己审、改了 harness 自身却不知道有没有变差。这四类失败靠提示词约束不住——模型会忘、会跳、会被长上下文稀释。

蓝本（GoogleCloudPlatform/devrel-demos 的 `agents/` 目录）给出的是另一条路：**可靠性靠模型周围的 harness**。本套件把它的四层架构改造成通用移动开发（iOS / Android / HarmonyOS / H5）的 harness：

- **L1 Learn**：进项目先把"去哪找什么、改完跑什么"固化成磁盘上的上下文地图与任务台账；
- **L2 Guard**：改完代码用可复现命令做确定性判定，FAIL 回传原始日志；
- **L3 Review**：生成与评判分离，审查由全新上下文的独立审查者执行；
- **L4 Score**：评 harness 本身有没有用，用确定性判分与 A/B 对比回答"值不值它的上下文代价"。

即从"提示词工程"转向"循环工程"。蓝本逐机制提取见 `docs/01-蓝本提取.md`；机制 → 移动端落点对照表见其 §2。

## ② 总体结构图

```
                         kit/  （单一真源，harness 无关）
                           │
                           │ scripts/gam_sync.py build
                           ▼
        adapters/google-agent-mode/  +  adapters/google-agent-mode-codex/
        （ZCode 插件包 .zcode-plugin/plugin.json） （Codex 插件包 .codex-plugin/plugin.json）
        adapters/marketplace.json  +  .agents/plugins/marketplace.json
        （本地市场 dev-google-agent-mode）        （Codex 仓库级市场，同名 dev-google-agent-mode）
                           │
       ┌───────────────────┴──────────────────────┐
       │ scripts/install.sh（散装复制为主，--link 可改软链）│
       ▼                                          ▼
   ZCode                                       Codex
   ~/.agents/skills/mobile-*/                  ~/.agents/skills/mobile-*/（与 ZCode 共用）
   ~/.agents/commands/mobile/*.md              ~/.codex/prompts/mobile-*.md（官方已弃用）
   ~/.zcode/agents/{mobile-reviewer,           ~/.codex/agents/mobile-*.toml（只读沙箱）
     mobile-visual-qa,mobile-judge}.md         ~/.codex/AGENTS.md（标记行之间
   （可选 --with-hooks：~/.agents/gam-hooks/      幂等替换的片段）
     + ~/.zcode/cli/config.json 合并两条钩子）  （可选 --with-hooks：~/.codex/hooks.json
                                               合并两条钩子，需用户 /hooks 逐条信任）

通用模式数据流（Learn → Guard → Review → Score 循环）：

  AGENTS.md（上下文地图） ←── gam_ctx.py init/check（L1，进项目第一步）
       │
       ▼
  .agent/memory/PLAN.md（台账，一次挂 3–5 项，每项一句可验证判据）
       │  挑一项 → 实现
       ▼
  gate run --level commit（L2 确定性关卡）
       │  默认报告写 .agent/gate/last-run.json（FAIL 附原始日志末 40 行）
       ▼
  mobile-review（L3：读 last-run.json + diff，独立审查者输出 [P0|P1|P2] 发现）
       │  修复循环 ≤3 轮，每轮修后重跑 commit 档
       ▼
  台账全部完成 → gate run --level push → 提交/推送
       │
       ▼（改了技能/地图/关卡配置之后，离线）
  run_evals.py run/compare（L4：轨迹 JSONL → facts 二值判分 → 五类诊断）
```

## ③ 逐层设计

每层给出：机制、入口、对应蓝本条目（行号指 `docs/01-蓝本提取.md` §2 对照表，订正后行号不变）。

### L1 `mobile-context` — 上下文地图与磁盘记忆

- **机制**：`gam_ctx.py init` 生成 AGENTS.md 上下文地图（≤150 行、"指路不写手册"、模板兜底值以 `待人工补充` 占位且**必须人工填实**才算完成）与 `.agent/memory/{PLAN,DECISIONS,BUGS}.md` 三件套；`check` 校验齐全性/行数/残留占位符。平台识别优先调 mobile-guard 的 `gate detect`，失败回退内置信号识别。PLAN 一次挂 3–5 项、每项一句可验证判据；DECISIONS 倒序追加不改旧条目；BUGS 只记不修。
- **入口**：`python3 <技能目录>/scripts/gam_ctx.py init|check [--project <项目根>] [--force]`；斜杠命令 `/mobile:init`、`/mobile:plan`。
- **蓝本条目**：§2 第 6 行（newsroom 33 行上下文地图写法）、第 8 行（图记忆简化为三类记录）、第 9 行（dream 例行——本轮未实现，见路线图）。

### L2 `mobile-guard` — 确定性关卡

- **机制**：`gate` CLI（bash 包装 → `gam_gate.py`）四个子命令 `detect/list/run/protect`；档位 fast ⊂ commit ⊂ push（`full` 为 push 别名）；四平台各 5 项 P0（compile / unit-test / lint / secrets-scan / lockfile-integrity），另有通用 protected-config-integrity 与 test-modification。外部命令有超时（`timeouts` 配置），超时 kill 进程树记 `FAIL(TIMEOUT)`；工具链缺失记 `SKIP(TOOLCHAIN_MISSING: <tool>)` 不算失败；FAIL 打印原始日志末 40 行，通用模式的 JSON 报告写入 `<项目>/.agent/gate/last-run.json`。protected-config-integrity 逐条校验 `.gam-protected.sha256` 清单，FAIL 即中止本次其余关卡（篡改后的配置可能执行任意命令）。退出码：0 无 FAIL（SKIP 允许）/ 1 有 FAIL / 2 用法或内部错误。
- **入口**：`gate run --project <DIR> --level fast|commit|push [--only N1,N2] [--json]`。ZCode 命令为 `/mobile:guard`。
- **交接报告**：同时传入 `--report PATH --task-id ID --commit FULL_SHA` 可独立生成 v2 报告。关卡仍在 `--project` 的目录执行，版本取所属 Git 工作区的 HEAD，运行前后核对跟踪文件状态与关卡覆盖内容。报告以独占方式发布，保留关卡状态并省略命令和原始日志。
- **蓝本条目**：§2 第 1 行（三阶段分级 → 档位化）、第 4 行（关卡自身写保护 → sha256 清单）、第 5 行（项目配置写入拦截 → rules/）、第 12 行（密钥/注入正则 → 移动端密钥面）、第 23 行（Tier0 每次编辑复跑测试 → commit/push 档触发）。

### L3 `mobile-review` — 独立审查

- **机制**：写代码的 Agent 不得自评；审查由全新无偏上下文执行。通用入口提供三种模式。`code`（必传任务描述、diff 范围、`.agent/gate/last-run.json`、平台 checklist 四项，产出 `[P0|P1|P2] 祈使句标题 — path:line`）；`visual`（构建→安装→启动→截屏→能读图的独立审查者逐张对照 checklist）；`pr`（度量超 400 行或 10 文件先答"该不该这么大、能否拆"）。修复循环 ≤3 轮，每轮修后重跑 commit 档。
- **入口**：ZCode 委派子Agent `mobile-reviewer` / `mobile-visual-qa`；Codex：`spawn_agent` 派生自定义 agent `mobile-reviewer` / `mobile-visual-qa`（只读沙箱；Codex 只在明确要求时才派生）；未安装自定义 agent 时退路同前——内置只读审查技能 `review-agent`，或新建子 Agent 内联 prompt pack（`references/prompts/`）。斜杠命令 `/mobile:review`；命令行兜底 `visual_qa.py capture`（支持 `--dry-run`）、`pr_split.py --base <branch>`。
- **角色交接**：使用 `external-role` 让独立审查会话读取固定提交的 diff。用 `verify_handover.py` 核对 Task ID、HEAD、档位、报告结构和必跑关卡，必跑项必须各有一条 PASS。开发经理完成研发验收后交测试工程师，测试经理复核独立 QA 结果。
- **蓝本条目**：§2 第 11 行（三类裁判 → 构建/代码/截图三类审查者）、第 19 行（`--diff` 区间分析 + 大 PR 按 diff 切分）、第 25 行（子 Agent = md 文件）、第 20 行（产物 schema 方法论 → 截图 QA）。

### L4 `mobile-score` — 评估层

- **机制**：`run_evals.py run` 对 JSONL 轨迹做 facts 正负二值判分（must/never 同权，每条 fact 给证据行号），零模型调用；汇总 `pass_rate` 与曲线上分 `curved_score = floor(100 × mean_fact²)`，附审计标志 `completed` / `skill_activated`（休眠运行：`variant=kit` 却无技能激活证据）。`compare` 按 accuracy / tokens / latency 三维差值输出五类诊断之一 + 处置建议。`selftest` 是 failed-first 断言（bad 轨迹必须恰好让指定 case 失败）。语义类事实才委派 `mobile-judge`（输出严格 `status∈{pass,fail}` JSON）。
- **入口**：`run_evals.py run --trajectory <traj.jsonl> [--suite ...] [--mode ...] [--json ...]` 对单条轨迹评分，`compare BASELINE.json CANDIDATE.json [--revision]` 比较两份报告，`selftest` 检查评分器。ZCode 可用 `/mobile:score`。轨迹格式见 [评估设计与轨迹格式](kit/skills/mobile-score/references/eval-design.md)。
- **版本对比**：`compare --revision` 校验两侧任务、平台、运行时、模型、评分套件指纹和模式，要求版本标识不同、轨迹完整且候选有技能激活证据。比较报告记录执行得分变化、tokens、耗时及诊断。

### 角色模式与跨运行时交接

默认使用通用模式。显式传入 `--role` 可以按角色演练，项目 Git 根中的 `.gam/roles.json` 可以通过 `MULTICA_AGENT_ID` 映射受管理角色。角色模式要求 `--phase`，并按 `--action` 校验具体动作。Multica 负责任务指派，宿主负责文件权限。

- **Learn**：各角色可以读取项目上下文，开发经理负责初始化共享地图并维护共享台账。
- **Guard 与 Review**：实现角色交关卡证据，开发经理完成独立研发审查与验收，测试工程师执行独立 QA，测试经理给出测试质量结论。
- **Score**：技能、项目指引或关卡变更后，开发经理用 `request-score` 发起并在 Multica 指派测试经理。测试经理用 `run-skill-eval` 对改动前版本和候选评分，再用 `judge-eval-results` 回报结论。开发经理用 `record-improvements` 记录处置。 [配置、动作与跨运行时示例](docs/角色模式与Multica接入.md)
- **蓝本条目**：§2 第 21 行（A/B + facts 分解判分）、第 22 行（五类诊断）、第 13 行（failed-first 断言）、第 26 行（裁判结构化输出 + 禁移交）、第 16 行（校验分级与回归用例组织）。

### 路由与平台知识：`mobile-harness` + `mobile-platforms`

- `mobile-harness` 是总入口：循环节奏表、硬规则（重试上限 3、不改关卡、不为变绿改测试、复发问题先加关卡）、"用户说 X → 调用 Y"决策表。
- `mobile-platforms` 是四平台知识索引与守门人：先按识别信号判平台（iOS → Android → HarmonyOS → H5 顺序，防混合仓误判），再只读对应一份 `references/<platform>.md`；每份六节固定结构，第③节命令表与 gate P0 五项对齐，**最终以 `gate list` 输出为准**。
- **蓝本条目**：§2 第 7 行（红/黄/绿权限清单 → 决策表）、第 14 行（Skills 标准 + 渐进披露）、第 15 行（"NEVER GUESS"版本事实戒律——落点约定，脚本在路线图）。

### 钩子（默认关闭）与安装层

- **机制**：`--with-hooks` 才把两条 process 型钩子合并进 `~/.zcode/cli/config.json`（或 `<repo>/.zcode/config.json`）：PreToolUse（matcher `Bash|Edit|Write|ApplyPatch`，`pre_tool_use_guard.py` 事前拦截对关卡配置/规则/脚本/钩子目录的写入）与 Stop（`stop_gate.py` 对项目跑 fast 档，失败请求继续，同一项目连续 3 次失败后停手）。`--with-git-hooks` 另装 git pre-commit（fast）/ pre-push（push）到 `.githooks` 并设 `core.hooksPath`。
- **Codex 钩子**：`--harness codex --with-hooks` 时同样的两条钩子合并进 `~/.codex/hooks.json`（项目级 `<仓库>/.codex/hooks.json`，需信任该项目；合并前先备份）。布局与 ZCode 不同：没有 `events` 层也没有 `enabled`、`timeout` 单位是秒。Codex 钩子默认开启，但非托管钩子（含插件自带的）必须由用户在 Codex 命令行 `/hooks` 里逐条信任后才运行，安装器不代做；官方说明 PreToolUse 对 shell 调用拦截不完整（unified_exec）——它是护栏不是强制边界。`config.toml` 里 `[features] hooks = false` 时钩子不会运行：安装器不改 config.toml，只打印提醒。
- **角色工作区**：Git 根目录存在 `.gam/roles.json` 时，宿主 Stop 会交还关卡执行给明确的角色步骤，按需生成 v2 交接报告。通用 Stop 继续运行 fast 档。
- **入口**：`scripts/install.sh --with-hooks [--with-git-hooks]`；安装层三件套 `install.sh` / `uninstall.sh` / `doctor.sh`（`--verify` 追加功能冒烟）。
- **蓝本条目**：§2 第 2、3 行（hook stdin JSON 协议与 payload 归一化 → `kit/hooks/scripts/pre_tool_use_guard.py` 与 `stop_gate.py`，失败策略有意改为 fail-open）、第 10 行（Stop 跑独立裁判 → 改跑 fast 档关卡）、第 17 行（审计与拦截分离——审计型钩子在路线图）、第 28 行（install/setup/doctor 三段式）、第 18 行（插件清单 → `adapters/google-agent-mode/`）。

## ④ 关键设计决策

每条：决策 / 理由 / 备选。

1. **档位化关卡（fast ⊂ commit ⊂ push）**。/ 理由：移动端构建是分钟级，"每次编辑后复跑测试"（蓝本 Tier0，`docs/01` §2 第 23 行）不可接受；fast 档秒级纯静态检查可高频跑，重命令只在 commit/push 边界跑。/ 备选：蓝本原方案（每次 tracked 文件变更复跑测试）——在 iOS 全量编译上不可行；或只留一档全量——日常改动反馈太慢。
2. **钩子默认关闭**。/ 理由：钩子作用于用户每一次工具调用和每次会话结束，属强约束；是否让 Agent 行为被关卡收紧是用户对自己环境的决定，与"关卡配置由人类维护"是同一条原则。/ 备选：默认启用 + 一键关闭——未经同意收紧用户环境，不可接受。
3. **钩子与守卫 fail-open（自身异常放行并写 stderr）**，对照蓝本 safety-gate 的 fail-closed。/ 理由：ZCode 里钩子非零退出会中断会话/拦截工具调用，钩子自身坏掉时 fail-closed 会让整个会话不可用；ZCode 自身权限层仍然在（本守卫不是唯一防线）；且本守卫只保护一类路径（关卡配置与钩子目录），漏放一次的代价远小于会话瘫痪。/ 备选：fail-closed——改成它只需修改两个钩子脚本（`kit/hooks/scripts/pre_tool_use_guard.py`、`stop_gate.py`）各自的顶层兜底 `except` 分支，把"warn + return 0"改为拦截退出码即可，属单点改动。
4. **关卡防篡改双层**：`.gam-protected.sha256` 清单（protected-config-integrity 事后可验证）+ PreToolUse 守卫事前拦截。/ 理由：只做事前拦截有绕过面（写算子表不可能穷举，`Path.write_text`、`find -delete` 都不在表内）；只做事后校验则篡改后的配置可能已经执行过任意命令——protected-config-integrity 一旦 FAIL 即中止其余关卡。两层取并集覆盖对方绕过面。/ 备选：只留其一——各自都有明确绕过路径。
5. **单一真源 + 两套安装形态**：`kit/` 是唯一编辑对象，`gam_sync.py build` 生成 `adapters/google-agent-mode/` 插件包与 `adapters/marketplace.json`，`install.sh` 散装复制（`--link` 可改软链）到各 harness。Codex 另有插件包 `adapters/google-agent-mode-codex/` 与仓库级市场文件 `.agents/plugins/marketplace.json`；Codex 的具名子 Agent 通过散装安装。Multica 接入可将审查交给独立会话，确定性 Score 直接使用随包脚本。/ 理由：技能内容与 harness 解耦，漂移有 `gam_sync.py verify` 逐文件 sha256 兜底；插件形态给不想散装的用户一个界面一键入口。/ 备选：直接维护两份副本——必然漂移；只做插件包——散装路径（项目级、CI、Codex）无法覆盖。
6. **组合而非重造**：设备/模拟器操作路由到宿主已有技能（`ios-dev` / `android-dev` / `harmonyos-emulator-dev` / `web-gui-tester`），可视化走查路由到 `repo-walkthrough`，命令行只做兜底。/ 理由：宿主技能带 MCP 工具与成熟会话管理，重造只会更差且增加上下文负担。/ 备选：自研设备控制层——维护成本高、能力弱于宿主插件。
7. **零第三方依赖**：仅 bash（兼容 macOS 自带 3.2）+ Python 3.9+ 标准库，JSON 读写一律经 python3。/ 理由：安装器与钩子在用户机器上裸跑，不应要求 pip/uv/网络；蓝本评测层依赖 Inspect AI/Harbor/Docker（`docs/01` §4 第 6 条）被刻意舍弃，只照搬方法。/ 备选：引入 rich/jsonschema 等小依赖——收益为零、失败面增大。
8. **重试上限 3，三处一致**：`mobile-harness` 硬规则、`mobile-guard` 读结果纪律、`stop_gate.py` 连续失败计数（≥3 次停手交用户）全部取 3。/ 理由：第 3 次仍 FAIL 说明假设空间已穷尽，继续重试是烧 token 的盲试；三处数字一致避免"技能说 3 次、钩子拦 5 次"的精神分裂。/ 备选：按关卡耗时动态调整——复杂度不值，且难以向用户解释。
9. **生成与评判分离**：写代码的 Agent 不得自评，审查者必须全新上下文（ZCode 子Agent / Codex 自定义 agent（只读沙箱，`spawn_agent` 显式派生）/ Codex `review-agent` / prompt pack 内联）。/ 理由：同一上下文自评会被自己的实现思路锚定，蓝本 newsroom 三裁判与本条是同一原则的两种落地。/ 备选：同上下文自查清单——实测形同虚设。
10. **评估确定性 runner 优先**：facts 全部由 `run_evals.py` 判（正则/序列/谓词检查类型），零模型调用；只有语义类事实才委派 `mobile-judge`，且其输出严格 `status∈{pass,fail}` JSON。/ 理由：模型判分不稳定且贵；确定性 runner 可重复、可 failed-first 自测；裁判被锁死为协议输出，防止评估者越权接管流程。/ 备选：LLM-as-judge 全量判分——噪声大、不可回归。

## ⑤ 与蓝本的刻意差异清单

| # | 蓝本做法 | 本套件做法 | 原因 |
|---|---|---|---|
| 1 | safety-gate hook 异常 fail-closed（输出 deny） | 钩子/守卫 fail-open（exit 0 + stderr 警告） | ZCode 非零退出会中断会话；见决策 3 |
| 2 | hook 通过 stdout 回 JSON 决策（allow/deny） | 两个钩子**绝不向 stdout 输出**（stdout 被严格 JSON 校验），只用退出码 0/2 + stderr | 适配 ZCode 钩子协议 |
| 3 | Tier0"每次编辑后复跑测试" | 档位化：fast（秒级静态）⊂ commit ⊂ push | 移动端构建分钟级 |
| 4 | 三阶段含 LLM 分级裁决（Stage2/3） | gate 全部确定性判定，无 LLM 关卡 | 构建已慢，LLM 分级未实现（路线图候选） |
| 5 | 图记忆 nodes/edges + scratchpad + dream 例行 | `.agent/memory/` 三个 markdown（PLAN/DECISIONS/BUGS） | 移动端要记的是台账/决策/风险，md 对人可读可 diff；dream 式固化在路线图 |
| 6 | Truth/Safety/Reading 三裁判查文稿 | 审查员/视觉QA/裁判 查 diff/构建日志/截图 | 产物形态不同 |
| 7 | Flesch-Kincaid 阅读水平关 | 舍弃（公式只对英文有效），中文可读性量化未做 | 见 `docs/01` §4 第 8 条 |
| 8 | GCP/IAM/Docker 沙箱护栏 | 移动端资产：keystore/profile/签名指纹/密钥规则重写 | 保护对象不同 |
| 9 | 评测用 Inspect AI / Harbor / Docker | 纯标准库 runner，只照搬 A/B + facts + 五类诊断方法 | 零依赖决策 |
| 10 | 插件清单含 logo/homepage/suggestedPrompts | 裁剪为 ZCode 规范字段（name/version/description/displayName/category） | `docs/01` §2 第 18 行的"suggestedPrompts 换移动端话术"未保留：ZCode 插件清单无该字段诉求 |
| 11 | newsroom Stop 钩子跑全量裁判 | 通用 Stop 跑 fast 档，连续 3 次失败熔断。角色项目显式执行关卡 | 会话结束要快，失败重试要有上限 |

## ⑥ 安全模型

### 安装器会写哪些文件

| 资源 | user（默认） | project（`--scope project --project DIR`） |
|---|---|---|
| ZCode 技能 | `~/.agents/skills/<skill>/` | `DIR/.agents/skills/<skill>/`（两 harness 共用一份） |
| ZCode 命令 | `~/.agents/commands/mobile/*.md` | `DIR/.agents/commands/mobile/*.md` |
| ZCode 子Agent | `~/.zcode/agents/*.md` | `DIR/.zcode/agents/*.md`（**需核实**：该位置未经官方文档证实） |
| 钩子脚本 | `~/.agents/gam-hooks/scripts/` | `DIR/.agents/gam-hooks/scripts/` |
| 钩子配置（ZCode） | 合并进 `~/.zcode/cli/config.json` | 合并进 `DIR/.zcode/config.json` |
| 钩子配置（Codex） | 合并进 `~/.codex/hooks.json`（仅 `--harness codex`） | 合并进 `DIR/.codex/hooks.json`（仅 `--harness codex`） |
| Codex 技能 | 与 ZCode 共用 `~/.agents/skills/` | 与 ZCode 共用 `DIR/.agents/skills/` |
| Codex 子Agent | `~/.codex/agents/mobile-*.toml`（只读沙箱） | `DIR/.codex/agents/*.toml` |
| Codex AGENTS 片段 | `~/.codex/AGENTS.md`（标记之间幂等替换） | `DIR/AGENTS.md` |
| Codex 提示词 | `~/.codex/prompts/mobile-*.md` | `DIR/.codex/prompts/mobile-*.md` |
| git 钩子 | —— | `<repo>/.githooks/` + `git config core.hooksPath .githooks` |
| 安装状态 | `~/.agents/gam-install.json` | `DIR/.agents/gam-install.json` |

### 备份在哪

- 钩子配置合并前自动备份 `<config>.bak-<时间戳>`（ZCode config.json 与 Codex `hooks.json` 同规则，即 `hooks.json.bak-<时间戳>`）；
- `--force` 安装时，外来/已改动的同名项先改名 `<名称>.bak-<时间戳>` 再继续；
- 卸载**不删**任何 `.bak-` 备份，需人工确认后自行清理。

### 冲突策略（在任何写入之前统一检查，任一冲突即列出全部并 exit 1，零写入）

- 技能目录：目标存在且目录内无 `.gam-source`（也不是指向本仓库的软链）→ 外来同名技能；
- 命令/提示词文件：目标已存在且末个非空行不含 `google-agent-mode:managed` 标记 → 外来文件；
- 子Agent 文件：目标已存在且与 kit 源**逐字节不一致** → 外来/已改动（frontmatter name 可伪造，不作身份依据）；
- 钩子目录：已存在且无 `.gam-source` → 外来同名目录；
- `--force` 不是覆盖，是把外来项改名备份后再装。

### 不会做的事

- 不碰用户 config 里其他键与其他钩子——只增删 `statusMessage` 以 `gam:` 开头的条目；
- 不删除备份；不自动安装任何工具链（doctor 只报 ❌ 与修复提示）；
- `fixtures/` 只读（doctor 冒烟的临时产物会自动清理）；
- ZCode 插件的市场添加与安装必须用户在界面完成，Agent 不代做；
- 不改 `~/.codex/config.toml`（`[features] hooks = false` 只打印提醒）；不代做 Codex 钩子的 `/hooks` 信任；不使用任何 bypass 参数（含 `--dangerously-bypass-hook-trust`）；
- 钩子脚本自身异常 fail-open，绝不向 stdout 输出（stdout 被当严格 JSON 校验）。

## ⑦ 附录：与"主模型–worker 分工范式"的衔接

本套件与用户全局 AGENTS.md 的主模型–worker 分工范式（Rule 1/2/3）同构互补：
`PLAN.md` 台账即 Rule 2 台账的磁盘化——同一份"3–5 项 + 可验证判据"台账从对话搬进 `.agent/memory/`，跨轮不丢；
worker 产出必须经主模型亲读复核即 Rule 3——L3 的生成与评判分离是它在移动端的固化（审查者全新上下文、只读）；
关卡即 Rule 2 §4"主路径先跑通再补测试"的确定性版本——fast ⊂ commit ⊂ push 把"先跑通"变成退出码可判的闸门。
