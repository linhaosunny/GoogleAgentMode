# 生产级 AI Agent 四层架构：视频方法与 `devrel-demos` 模块映射清单

> 视频 BV1Q6yrzwEeg《谷歌工程师讲透生产级 AI Agent：从演示到可靠系统的四层架构》
> 原视频：Google Cloud Tech《...》，五位 Google 工程师联合讲解，2026-11 发布，时长 27:04
> 仓库：https://github.com/GoogleCloudPlatform/devrel-demos

---

## 0. 这次为什么映射是可信的

与上一份不同，这次视频与仓库**同属 Google Cloud 生态**，视频中的案例直接就是仓库里的 demo：

- 第三层 Review 讲解中，主讲人 YK **直接演示了仓库里的 `repo-walkthrough` skill**（"它叫 repo walkthrough，也就是代码仓库导览"），并说"这个仓库里的这个 PR"——指的就是 `devrel-demos` 本身；
- 第二层 Skills 讲解中，Remi 直接介绍 **Google Cloud developer 插件**（一键安装、开发者知识 MCP 服务器、IAM/费用护栏、150+ skills）；
- 因此下面"方法 → 模块"的映射，多处是**视频直接点名**的，其余是功能等价的对应，均已标注。

---

## 1. 视频核心内容：四层架构（Learn / Guard / Review / Score）

**总纲**：从「提示词工程」转向「循环工程」。模型是固定黑盒，可靠性靠围绕它搭建的 **harness**。

```
引擎原型 = 模型(Gemini) + 工具(命令行/文件系统/MCP) + while 循环
裸循环非常脆弱 → 外包四层机制：

┌─────────────────────────────────────────────────────────────┐
│ L1 Learn    行动前管好上下文：上下文地图 + 磁盘记忆 + 模块化 Skills │
│ L2 Guard    确定性护栏：编译/类型/固定输入测试/lint/密钥扫描/依赖锁  │
│ L3 Review   语义+多模态审查：独立审查 Agent + 截图/录屏 + 大 PR 切分  │
│ L4 Score    评估 harness 本身：工具使用/轨迹/多轮记忆/多 Agent 交接   │
└─────────────────────────────────────────────────────────────┘
```

| 层 | 核心问题 | 视频讲的具体方法 |
|---|---|---|
| **L1 Learn** | 行动前上下文管理 | ① 简洁"上下文地图"（AGENTS.md 之类，轻量，指引去哪找，而非过时大手册）② 磁盘上的 Markdown 计划/任务清单做持久化记忆 ③ Skills 按需加载，别把 Cloud Run/IAM 说明全塞进上下文 |
| **L1 Skills 细节** | Skill 机制 | 渐进式披露三阶段：**发现**（只读名字+描述）→ **激活**（描述匹配后加载完整 SKILL.md）→ **执行**（脚本/参考文档按需加载）。一个 skill 够用就别做插件；复杂领域才用 **plugin.json** 把多 skills + 实时 MCP 服务 + 路由规则打包 |
| **L2 Guard** | 确定性护栏 | 编译器/类型检查/固定输入测试/lint/密钥扫描/软件成分分析/规则化安全测试；红绿 TDD（新测试必先失败，否则打回）；真正的 git hooks（测试被改/覆盖率下降/配置被改→自动失败）；测试多跑几遍抓 flaky；锁文件+漏洞扫描+防依赖抢注；关卡失败回传原始日志、重试上限 3 次；**绝不让 Agent 改关卡配置/hook 脚本**（排除可写范围）；反复出现的问题先写关卡再更新 skill |
| **L3 Review** | 语义+多模态审查 | 生成与评判拆开：全新无偏见上下文里起独立审查 Agent；多模态无头浏览器跑应用、截图/录屏做视觉 QA；20 万行 PR 先问"该不该这么大，能否拆 10 个"；吃西瓜式换角度切开；交互式逐文件一句话摘要；repo walkthrough 生成可视化+视频；PR 转音频审查 |
| **L4 Score** | 评估 harness 本身 | 四种模式：① **工具使用**（选对工具/参数/顺序，模拟工具+样本数据）② **结果+轨迹**（不逐字匹配，衡量相似度；trace 评估调用序列，LLM 裁判评效率）③ **单轮→多轮**（跨轮记忆与状态）④ **工作流/多 Agent**（测节点交接、委派是否正确、信息是否正确，端到端验证） |

---

## 2. 四层方法 → 仓库模块映射总表

### L1 Learn（学习：上下文 / 记忆 / Skills）

| 视频方法 | 处理的情况 | 对应仓库模块 | 使用的机制 | 对应度 |
|---|---|---|---|---|
| 简洁上下文地图 | 给循环一份轻量指引，指引去哪找，而非过时大手册 | `agents/newsroom-harness/AGENTS.md`、`agents/repo-walkthrough/skills/repo-walkthrough/SKILL.md` | AGENTS.md 作为每轮入口；SKILL.md 作为按需"门廊" | 直接 |
| 磁盘持久化记忆 | 长任务跨轮记录完成/失败/下一步 | `agents/newsroom-harness/memory/`（`memory_graph.json`、`dream.py`）、`agents/self-maintaining-wiki/skills/wiki-dream/SKILL.md` | 图记忆 + dreaming 例行（提升已验证事实、剪除谣言） | 直接 |
| 模块化 Skills + 渐进式披露 | 不把 Cloud Run/IAM 说明全塞进上下文 | `agents/skills/`：`go-project-setup`、`latest-software-version`、`video-description`；`agents/skills/README.md`（Standards：YAML frontmatter name/description） | 每个 skill 独立文件夹 + SKILL.md + references/ + scripts/；描述匹配才加载 | 直接 |
| Skill 自带模板/示例/校验脚本 | 让 skill 落地为可执行工作流 | `agents/skills/video-description/`：`references/TEMPLATES.md`、`references/EXAMPLES.md`、`scripts/validate.py`、`assets/evaluations.json` | few-shot 模板 + 自动校验 + 回归测试 | 直接 |
| 多 skills + MCP + 路由打包成插件 | 复杂领域需要部件协同 | `agents/local-mcp-demo-plugin/`：`plugin.json`、`mcp_config.json`、`skills/auditing-inventory/SKILL.md`、`scripts/mcp_server.py` | 插件清单统一打包 skill + MCP 服务 | 直接 |
| Google Cloud developer 插件（视频点名） | 实时文档 + IAM/费用护栏 + 150+ skills | `agents/skills/`（可安装集合）、`agents/local-mcp-demo-plugin/`（机制范例） | 一键安装的 skills 目录 + 知识 MCP server | 呼应（仓库提供机制，非该商业插件本体） |
| 极简 skill（定义型 / 一句话型） | 固定词义、极短约定 | `agents/skills/latest-software-version/SKILL.md`、`agents/elevating-antigravity/skills/*/SKILL.md` | 小而专的 SKILL.md | 呼应 |

### L2 Guard（防护：确定性关卡）

| 视频方法 | 处理的情况 | 对应仓库模块 | 使用的机制 | 对应度 |
|---|---|---|---|---|
| 绝不让 Agent 改关卡配置/hook 脚本 | 防止 Agent 绕过护栏 | `agents/safety-gate/`：`safety_gate.py`、`hooks.json`、`ARCHITECTURE.md` | `PreToolUse` 三阶段 gate：Stage1 静态规则(<5ms)→Stage2 flash-lite(0.8s)→Stage3 pro(3.5s)，每次调用二元 allow/deny，消除权限提示；实测 41,010 次调用 | 直接 |
| 真正的 git hooks / 生命周期钩子 | 不是提示词里客气请求，而是硬拦截 | `agents/local-mcp-demo-plugin/hooks.json` + `scripts/audit_hook.py`、`agents/newsroom-harness/hooks.json` | PreToolUse/PostToolUse 审计；Stop hook 自动跑 3 个 grading | 直接 |
| 独立裁判 / 规则化安全测试 | 命中规则即拦，无模糊地带 | `agents/newsroom-harness/grades/`：`check_truth.py`、`check_safety.py`、`check_reading.py`、`run_all_grades.py` | 三个确定性 referee：查来源凭证/拦注入与密钥泄漏/强制 ≤6.5 年级阅读水平 | 直接 |
| 固定输入测试 + failed-first | 新测试立刻通过说明没测新东西 | `agents/newsroom-harness/tests/test_harness.py`、`agents/skills/video-description/scripts/test_validate.py`、`agents/local-mcp-demo-plugin`（4 种执行模式对照） | 单元测试、回归 corpus、明确断言 | 呼应 |
| 用失败日志优化 skill | 反复修复模式写进 SKILL.md，关卡仍常开 | `agents/inspect-agent-skills-eval/`、`agents/local-mcp-demo-plugin/skills/auditing-inventory/SKILL.md` | 评估失败归因 → skill 迭代 | 呼应 |
| 依赖锁定/漏洞扫描 | 防依赖抢注 | `agents/skills/README.md`（ruff lint 标准） | 工具链规范 | 部分（仓库无专门 demo） |

### L3 Review（审查：生成与评判拆开 + 多模态）

| 视频方法 | 处理的情况 | 对应仓库模块 | 使用的机制 | 对应度 |
|---|---|---|---|---|
| **repo walkthrough（视频直接点名）** | 20 万行大 PR"吃西瓜"式换角度切开 | `agents/repo-walkthrough/`：plugin.json + `skills/repo-walkthrough/`（`SKILL.md`、`scripts/fetch_repo.py`、`build_walkthrough.mjs`、Gemini TTS、MP4 渲染） | 把代码/diff/PR/仓库变成分层交互式可视化网站 + 语音导览 MP4；支持 `--diff <rev>..<rev>` | **视频直接点名** |
| 多模态视觉 QA（截图/录屏→评审→自动修） | UI 元素重叠等 bug | `agents/repo-walkthrough`（Playwright + Chrome 无头录屏渲染）、`agents/skills/video-description/` | 无头浏览器渲染 + Gemini 多模态检查 | 呼应 |
| 独立审查 Agent（全新上下文） | 不让写代码的 Agent 自己批改 | `agents/newsroom-harness/grades/`（独立 grade 脚本 + Stop hook）、`agents/multi-agent-system/agents/judge/`（Judge 微服务，结构化输出评估研究质量） | 生成/评判分离 | 直接 |
| PR 转音频审查 | 播客式听审 | `agents/repo-walkthrough`（Gemini TTS 语音导览 + MP4）、`agents/skills/video-description/`（转录→优化描述） | TTS + 音频产物 | 直接 |
| 交互式逐文件摘要 | 快速理解大 PR | `agents/repo-walkthrough/skills/repo-walkthrough/SKILL.md` | 分层图谱 + 逐层讲解 | 呼应 |

### L4 Score（评分：评估 harness 本身）

GoogleAgentMode 的实现支持用真实轨迹比较改动前版本和候选版本。Multica 项目由开发经理发起评估，测试经理运行评分并回报结论。 [本仓库架构规格](ARCHITECTURE.md) · [角色接入与命令](docs/角色模式与Multica接入.md)

| 视频方法 | 处理的情况 | 对应仓库模块 | 使用的机制 | 对应度 |
|---|---|---|---|---|
| 评估工具使用（选工具/参数/顺序，模拟工具） | 像对 Agent 动作做单元测试 | `agents/inspect-agent-skills-eval/`（`skills-eval.py`、`questions.json`）、`agents/mcp-v2-gke/bench/`（7 类任务 × 3 次，30 次调用/10 分钟/3M token 上限）、`agents/local-mcp-demo-plugin`（Eager/Lazy 4 路对照） | 模拟工具+样本数据、固定调用预算、对照实验 | 直接 |
| 结果+轨迹评估（相似度、trace、LLM 裁判） | 不确定性，不能逐字匹配 | `agents/inspect-agent-skills-eval/`：原子事实评分 + 二次曲线惩罚、`inspect view` 样本级 trace、`inspect_viz_heatmap.py` 热力图、`tocsv.py` 遥测 | 检查 `activate_skill` 是否发生、`is_baseline_or_has_activated_skill`、`completed` 区分基础设施噪声；诊断"Model Reasoning Loop" vs "Environment Noise" | 直接 |
| 单轮→多轮（跨轮记忆/状态） | 用户改口要退订单 202 | `agents/newsroom-harness/memory/dream.py`、`agents/self-maintaining-wiki`（跨会话记忆）、`agents/inspect-agent-skills-eval/questions.json`（可扩展多轮样本） | 持久化记忆 + 多轮样本配置 | 呼应 |
| 工作流/多 Agent 交接评估 | 委派给正确 Agent、交接正确信息 | `agents/multi-agent-system/`（Orchestrator + Researcher + Judge + Content Builder，A2A 微服务）、`agents/workflow-dynamic/`（root agent 动态调度 subagents）、`agents/builder-connect-2026-adk-go-a2a-workshop/`（图工作流 + A2A 第二 Agent）、`agents/inspect-agent-skills-eval/`（baseline vs skill-augmented） | 节点交接测试、A2A 委派、集成→端到端评估 | 直接 |
| 评估/比较 harness 配置本身 | 改 AGENTS.md/换模型后另一条工作流悄悄崩 | `agents/tenkai/`（Go 实验框架，SQLite 单一真源，A/B 测系统提示词/工具可用性/agent 配置）、`agents/governed-model-routing/`（workhorse vs frontier 路由，记录 trajectory/token/cost，`report.py` 比较 cost per resolved task）、`agents/coding-harness-opt/`（`harness_opt.py` + 测试） | 统计严格的 A/B、轨迹与成本度量、harness 优化 | 直接 |
| baseline vs skill 对比（判断 skill 是否真有用） | skill 可能被忽略或拖累 | `agents/inspect-agent-skills-eval/`：baseline run vs skill-augmented run、`thrifty_system_prompt.txt` | 五类诊断：高效率高提升 / 高提升 / 代价膨胀的惨胜 / 等效多余 / 上下文过载与 skill 倒退 | 直接 |

---

## 3. 按"你遇到什么情况 → 用哪个模块"速查

| 情况 | 视频方法层 | 仓库模块 / 文件 |
|---|---|---|
| Agent 每次重读海量文档撑爆上下文 | L1 | `agents/skills/`（按需加载的 SKILL.md）；`agents/newsroom-harness/AGENTS.md`（轻量入口） |
| 长任务跨轮失忆 | L1 | `agents/newsroom-harness/memory/`；`agents/self-maintaining-wiki/skills/wiki-dream/` |
| 团队工作流要打包给任何 Agent 复用 | L1 | `agents/skills/video-description/`（模板+示例+校验+回归）；`agents/local-mcp-demo-plugin/plugin.json` |
| 想给某 subagent 限定 MCP 可见性 | L1 插件 | `agents/declared-subagents-demo/agents/*.md`（默认继承/仅本地/白名单全局/私有内联四种） |
| 提示词求 Agent"别乱来"没用 | L2 | `agents/safety-gate/`（PreToolUse 三元级联硬拦截）；`agents/newsroom-harness/grades/`（3 个确定性裁判） |
| Agent 为拿绿灯改测试/加 skip | L2 | `agents/newsroom-harness/tests/`、`agents/local-mcp-demo-plugin/hooks.json`（PostToolUse 审计） |
| Agent 跳过测试直接声称"构建通过" | L2 | `agents/governed-model-routing`（Tier0/gates：tests after edits, lint, AST signatures） |
| 20 万行 PR 没法逐行读 | L3 | **`agents/repo-walkthrough/`**（视频直接演示；`--diff` 生成分层可视化+MP4） |
| UI 元素重叠等视觉 bug | L3 | `agents/repo-walkthrough`（Playwright 无头录屏）+ Gemini 多模态评审 |
| 让独立 Agent 审查而非自评 | L3 | `agents/multi-agent-system/agents/judge/`；`agents/newsroom-harness/grades/` + Stop hook |
| 想听 PR 而不是看 | L3 | `agents/repo-walkthrough`（Gemini TTS 语音导览）；`agents/skills/video-description/` |
| 评估 Agent 有没有正确用工具 | L4 | `agents/inspect-agent-skills-eval/`；`agents/mcp-v2-gke/bench/`；`agents/local-mcp-demo-plugin`（Eager/Lazy 对照） |
| 同测试两次结果不同 | L4 | `agents/inspect-agent-skills-eval/`（相似度评分、trace、LLM 裁判、二次曲线惩罚） |
| 评估多 Agent 交接 | L4 | `agents/multi-agent-system/`（A2A）；`agents/workflow-dynamic/`；`agents/builder-connect-2026-adk-go-a2a-workshop/` |
| 改了配置/模型怕别的流程崩 | L4 | `agents/tenkai/`（A/B 实验框架）；`agents/governed-model-routing/`（trajectory+token+cost）；`agents/coding-harness-opt/` |
| 判断 skill 是否名副其实 | L4 | `agents/inspect-agent-skills-eval/`（基线 vs 增强对比、五类诊断、skill 激活追踪） |

---

## 4. 视频中提到的关键"模块名词"与仓库对应

| 视频原话 | 仓库对应实体 |
|---|---|
| "repo walkthrough，也就是代码仓库导览" | `agents/repo-walkthrough/`（plugin + SKILL.md，视频中直接演示） |
| "Google Cloud developer 插件" | `agents/skills/` 目录 + `agents/local-mcp-demo-plugin/`（插件结构范例） |
| "开发者知识 MCP 服务器" | `agents/local-mcp-demo-plugin/scripts/mcp_server.py`、`agents/mcp-v2-gke/`（Google-managed MCP servers） |
| "IAM 和费用护栏" | `agents/mcp-v2-gke/`（Workload Identity Federation、审批流程、调用预算）、`agents/safety-gate/` |
| "150+ Google Cloud skills" | `agents/skills/`（go-project-setup / latest-software-version / video-description 等） |
| "plugin.json 清单文件" | `agents/local-mcp-demo-plugin/plugin.json`、`agents/repo-walkthrough/plugin.json`、`agents/declared-subagents-demo/plugin.json` |
| "harness" | `agents/newsroom-harness/`、`agents/coding-harness-opt/`、`agents/governed-model-routing/`（Tier 0 harness actions） |
| "while 循环" | `agents/multi-agent-system`（LoopAgent + SequentialAgent）、`agents/workflow-dynamic`（动态调度循环） |

---

## 5. 参考来源

- 视频：https://www.bilibili.com/video/BV1Q6yrzwEeg （中文配音 27:04；原视频 Google Cloud Tech，五位工程师）
- 仓库 README 与源码（均已访问核对）：
  - `agents/README.md`、`agents/skills/README.md`
  - `agents/safety-gate/README.md`（41,010 次真实调用评测）
  - `agents/newsroom-harness/README.md`（Persona + Traffic-Light + Graph Memory + 3 Referees）
  - `agents/repo-walkthrough/README.md` + `skills/repo-walkthrough/SKILL.md`
  - `agents/inspect-agent-skills-eval/README.md`（Inspect AI 评估框架）
  - `agents/local-mcp-demo-plugin/README.md`、`agents/declared-subagents-demo/README.md`
  - `agents/governed-model-routing/README.md`、`agents/tenkai/README.md`
  - `agents/multi-agent-system/README.md`、`agents/workflow-dynamic/README.md`
  - `agents/mcp-v2-gke/README.md`、`agents/self-maintaining-wiki/README.md`
  - `agents/builder-connect-2026-adk-go-a2a-workshop/README.md`
