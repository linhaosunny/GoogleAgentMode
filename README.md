# Google Agent Mode — 通用移动开发 harness 套件

一句话定位：把 Google 工程师的四层 Agent 架构（L1 Learn / L2 Guard / L3 Review / L4 Score）改造成 iOS / Android / HarmonyOS / H5 通用的移动开发 harness 套件。核心主张：从"提示词工程"转向"循环工程"——可靠性不靠提示词措辞，靠模型周围的 harness（上下文地图 + 确定性关卡 + 独立审查 + 评估闭环）。

蓝本：[GoogleCloudPlatform/devrel-demos](https://github.com/GoogleCloudPlatform/devrel-demos) 的 `agents/` 目录，逐机制提取见 `docs/01-蓝本提取.md`。

## 四层速览

| 层 | 技能 | 入口 | 解决什么 |
|---|---|---|---|
| L1 Learn | `mobile-context` | `/mobile:init`；`gam_ctx.py init\|check` | 进项目 1 分钟建好 AGENTS.md 上下文地图与 `.agent/memory/{PLAN,DECISIONS,BUGS}.md` 磁盘记忆 |
| L2 Guard | `mobile-guard` | `/mobile:guard`、`gate detect\|list\|run\|protect` | 分档关卡输出 PASS/FAIL/SKIP，角色交接可生成与任务和 Commit 绑定的报告 |
| L3 Review | `mobile-review` | `/mobile:review` | 生成与评判分离：code 独立审查 / visual 截图多模态 QA / pr 大 PR 切分 |
| L4 Score | `mobile-score` | `/mobile:score`、`run_evals.py run\|compare\|selftest` | 用会话轨迹评估 Agent 执行，比较版本前后的得分、tokens 和耗时 |

- 路由入口：`mobile-harness`（Learn→Guard→Review→Score 循环、失败处理纪律、决策表）。
- 平台知识：`mobile-platforms`（先判平台，只读对应一份 reference，不四份全读）。

## 通用模式与角色模式

- **通用模式**是默认用法，单个 Agent 按四层流程推进任务。
- **角色模式**支持显式 `--role`，或在项目 Git 根目录维护 `.gam/roles.json`，按 Multica 提供的 `MULTICA_AGENT_ID` 映射角色。阶段动作由 `gam_role.py` 校验，任务和报告可在 ZCode 与 Codex 会话之间通过 Multica Issue 交接。技能、项目指引或关卡变更后，开发经理发起 Score，测试经理用 `compare --revision` 做基线对比并回报。 [角色模式与 Multica 接入](docs/角色模式与Multica接入.md)

## 3 步上手

前置：macOS、bash、python3（≥3.9）、git；ZCode 和/或 Codex 已安装。

```bash
# ① 体检：确认前提与工具链现状（不写任何文件）
bash scripts/doctor.sh

# ② 预演：看安装计划，零写入（会先重建 adapters/，属仓库内允许构建）
bash scripts/install.sh --harness zcode,codex --dry-run

# ③ 正式安装；可选 --with-hooks 启用钩子（ZCode 与 Codex 各两条，默认关闭）
bash scripts/install.sh --harness zcode,codex

# 装完复核（含功能冒烟）
bash scripts/doctor.sh --verify
```

默认装到用户级：ZCode 技能 `~/.agents/skills/mobile-*`、命令 `~/.agents/commands/mobile/`（即 `/mobile:init` `/mobile:plan` `/mobile:guard` `/mobile:review` `/mobile:score` `/mobile:doctor`）、子Agent `~/.zcode/agents/{mobile-reviewer,mobile-visual-qa,mobile-judge}.md`；Codex 部分与 ZCode 共用技能 `~/.agents/skills/mobile-*`（Codex 官方用户级技能位置），另有子Agent `~/.codex/agents/mobile-{reviewer,visual-qa,judge}.toml`（只读沙箱）、提示词 `~/.codex/prompts/mobile-*.md`（官方已弃用的机制，入口以技能为准）、AGENTS 片段写入 `~/.codex/AGENTS.md`。项目级用 `--scope project --project <DIR>`。

**如果你是 Agent**：不要直接照上面执行，按 `docs/接入指南.md` §2 的 runbook 执行（先 dry-run、零写入自检、装后 `--verify`、把原始输出回报给用户）。

ZCode 插件包是可选的另一种接入形态，**必须在界面手工安装**（Agent 不代做）：`Plugin Marketplace → Add → Add Plugin Marketplace` 粘贴本仓库 `adapters/` 目录 → `Personal → dev-google-agent-mode → google-agent-mode → Install`。

Codex 插件包是 Codex 端的对应形态：`adapters/google-agent-mode-codex/` 与仓库级市场文件 `.agents/plugins/marketplace.json`（name=`dev-google-agent-mode`，插件 `google-agent-mode`）。安装入口是 Codex 的 Plugins（命令行 `/plugins`）里选市场安装，或先用 `codex plugin marketplace add "<本仓库路径>"` 登记本地市场。插件只带技能与钩子，子Agent仍要散装安装（`--harness codex`）；同样必须由用户自己操作，Agent 不代做。

## 目录地图

```
GoogleAgentMode/
├── kit/                     # 单一真源（harness 无关）
│   ├── manifest.json
│   ├── skills/mobile-{harness,context,platforms,guard,review,score}/
│   ├── commands/mobile/     # /mobile:* 斜杠命令（6 个）
│   ├── agents/zcode/        # mobile-reviewer / mobile-visual-qa / mobile-judge
│   └── hooks/               # PreToolUse 守卫 + Stop 关卡 + git hooks 模板（默认关闭）
├── scripts/                 # gam_sync.py build|verify|codex-prompts|codex-agents；install/uninstall/doctor
├── adapters/                # build 产物：google-agent-mode/（ZCode 插件包）、google-agent-mode-codex/（Codex 插件包）、marketplace.json、codex/AGENTS.snippet.md
├── .agents/plugins/         # marketplace.json：Codex 仓库级市场文件（build 产物）
├── fixtures/                # 只读测试夹具（h5-clean / h5-lock-drift / ios-clean / ios-secret / android / harmonyos）
├── docs/                    # 使用、接入、Multica 和插件手册
└── _blueprint/              # 蓝本只读参考副本：不执行、不安装、不参与构建
```

## 文档索引

| 文档 | 内容 |
|---|---|
| `docs/01-蓝本提取.md` | 蓝本逐模块提取、机制→移动端对照表（§2）、刻意差异（§4） |
| `docs/02-验证记录.md` | 逐项验证结果（验证员工单产出，以其为准） |
| `docs/使用指南.md` | 日常使用：每个技能的触发方式/输入输出/退出码、档位纪律、钩子、磁盘记忆维护、完整 iOS 示例会话、FAQ |
| `docs/接入指南.md` | 一键接入与一键移植：给人看的 3 条命令 + 给 Agent 的 runbook + ZCode 与 Codex 插件包 + 故障排查 + 安全边界 |
| [角色模式与 Multica 接入](docs/角色模式与Multica接入.md) | 角色配置、跨运行时交接与 Score 版本对比 |
| [Codex 插件手册](docs/Codex插件功能介绍与使用手册.md) | 插件安装、钩子审阅与使用步骤 |
| `docs/路线图.md` | P1/P2 待办 |
| `ARCHITECTURE.md` | 结构与数据流、逐层设计、关键设计决策、与蓝本的刻意差异、安全模型 |

## 已知边界（简版）

- Android 真实 gradle 构建/单测/lint、HarmonyOS 真实 hvigorw 构建与 codelinter 未在夹具上真实验证（夹具无完整工程，这些关卡对夹具走 SKIP）；iOS swiftlint 本机未装（lint 关 SKIP）。
- ZCode 界面装插件、技能被发现/触发、真实会话里钩子由 ZCode 触发——已于 2026-12-04 在真实会话验证，见 `docs/03`。
- Codex CLI 已验证安装与卸载、技能发现、钩子信任及受控触发。Multica 已实测 ZCode 与 Codex 的 H5 角色交接和 Score 分工。原生插件界面操作和真机验证各自有独立验收范围。 [Codex 插件手册](docs/Codex插件功能介绍与使用手册.md)
- Codex 具名子 Agent 由散装方式提供。角色模式的独立审查可交给单独的 Multica 会话，确定性 Score 由 Python 脚本运行。
- Codex 的 PreToolUse 对 shell 调用拦截不完整（官方说明，unified_exec）：钩子是护栏不是强制边界。
- PreToolUse 守卫是启发式的：只读带重定向的命令可能被误拦，被拦时停下向用户说明，不要换写法绕过。
- 轨迹评估目前靠手工导出 JSONL（自动采集在路线图）；项目级子Agent 目录 `<repo>/.zcode/agents/` 未经官方文档证实。
- 逐项验证结果一律以 `docs/02-验证记录.md` 为准；完整边界见 `ARCHITECTURE.md` ⑥ 与 `docs/接入指南.md` §7。

## 来源与许可

- 蓝本仓库：GoogleCloudPlatform/devrel-demos（Apache License 2.0），commit `58f48cf0872f2acb5659c69c164c0d8419aa278f`；提取过程与合规声明见 `docs/01-蓝本提取.md` §0。
- `_blueprint/` 是蓝本的只读参考副本：只读、不执行、不安装。
- 本套件仅依赖 bash（兼容 macOS 自带 3.2）与 Python 3.9+ 标准库，零第三方依赖。
