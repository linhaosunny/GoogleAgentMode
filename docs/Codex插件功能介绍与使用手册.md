# Google Agent Mode（Mobile）Codex 插件功能介绍与使用手册

插件标识为 `google-agent-mode@dev-google-agent-mode`。首次接入时，选一个已有构建基线、改动范围明确的任务，把目标平台、关卡结果和审查发现留给团队复核。 [接入指南](接入指南.md)

## 功能介绍

Google Agent Mode（Mobile）把移动开发任务拆成理解项目、验证改动、独立审查和评估工作流四个阶段。插件提供 iOS、Android、HarmonyOS 和 H5 的平台参考与关卡。Flutter、React Native 和 uni-app 等混合工程按本次任务的目标平台选用对应能力，框架级测试仍使用项目自己的命令。

| 技能 | 何时使用 | 主要产物 |
| --- | --- | --- |
| `mobile-harness` | 开始一项开发任务，或需要把实现、验证和审查串起来 | 四层流程的统一入口，按目标平台调用下列技能 |
| `mobile-context` | 首次接入项目，或恢复上次任务 | `AGENTS.md` 项目地图，以及 `.agent/memory/` 内的任务、决策和已知问题台账 |
| `mobile-platforms` | 确认构建、测试或设备调试方式 | 对应平台的工程结构、工具链和操作参考 |
| `mobile-guard` | 改动后、提交前或推送前 | 关卡的 `PASS`、`FAIL`、`SKIP` 和原始日志 |
| `mobile-review` | 关键改动需要独立审查，或需要走查界面、拆分大 PR | 带文件与行号的审查发现、截图走查结果或 PR 拆分建议 |
| `mobile-score` | 技能、项目指引或关卡变更后评估 Agent 执行 | 基于事件轨迹的评分、版本对比和诊断 |

插件随包提供两条 Codex 钩子。`PreToolUse` 在匹配的工具调用前检查受保护的关卡文件。通用模式下，`Stop` 在会话轮次结束前运行 `fast` 档。项目 Git 根目录存在 `.gam/roles.json` 时，由对应角色显式运行关卡。工具匹配覆盖、沙箱权限和 CI 各自由宿主或工程控制。 [插件钩子清单](../adapters/google-agent-mode-codex/hooks/hooks.json) · [Codex 钩子文档](https://learn.chatgpt.com/docs/hooks)

已有 Codex CLI 试用覆盖安装、卸载、技能发现和受控钩子触发。Multica 的角色验证覆盖 ZCode 与 Codex 会话间的 H5 报告交接及 Score 分工。此次角色验证范围为 CLI 与会话流程，宿主插件安装和移动端真机另行验收。 [角色模式与 Multica 接入](角色模式与Multica接入.md)

## 使用手册

### 1. 准备环境

以已验证的 macOS 环境为例，准备 Codex 桌面端或带插件命令的 Codex CLI、Bash、Python 3.9+ 和 Git。先确认目标项目自己的构建、测试和 lint 命令，按需准备以下工具。首次试用可从项目副本或单独分支开始。

| 目标平台 | 开始前确认 |
| --- | --- |
| iOS | Xcode、正确的 `.xcworkspace` 或 `.xcodeproj`、scheme。按项目需要准备 CocoaPods、SwiftLint 和模拟器运行时。 |
| Android | JDK、Android SDK 和项目的 Gradle Wrapper。需要运行界面时准备模拟器或真机。 |
| HarmonyOS | 项目要求的 DevEco Studio、SDK 和 Hvigor。截图走查需要可连接的模拟器或真机。 |
| H5 | 项目要求的 Node.js 版本、包管理器和锁文件。截图走查需要可访问的页面和浏览器。 |

### 2. 安装插件并审阅钩子

1. **桌面端**。在 Codex 中打开 `GoogleAgentMode` 源码目录作为工作区。在「插件」的「个人」页找到 **Google Agent Mode (Mobile)**，点击 `+` 安装。列表没有刷新时重启桌面应用，再打开这个工作区查看。该条目由项目的本地市场提供。[项目市场配置](../.agents/plugins/marketplace.json) · [本地插件安装说明](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)
2. **CLI**。使用带 `codex plugin add` 的版本。本项目在 `codex-cli 0.173.0-alpha.4.1` 上验证过下面的命令。把示例路径换成实际源码根目录，根目录下应有 `.agents/plugins/marketplace.json`。 [CLI 市场说明](https://developers.openai.com/plugins/build/plugins#add-a-marketplace-from-the-cli)

   ```bash
   codex plugin marketplace add "/absolute/path/to/GoogleAgentMode"
   codex plugin add google-agent-mode@dev-google-agent-mode
   ```

3. **检查技能和钩子**。切换到要开发的移动项目，新开 Codex 会话。在输入框键入 `$`，确认能从插件来源选择 `mobile-harness`。要启用自动检查，在桌面端通过输入框的 **Review hooks** 或「设置 → Hooks」审阅两条钩子，CLI 用 `/hooks`。核对来源和脚本后，由使用者逐条信任。插件更新后若提示重新审阅，检查变更再确认。[钩子信任说明](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

### 3. 跑完第一个任务

在目标项目的 Codex 会话中选择插件的 `mobile-harness`，或使用下面的输入。将示例任务换成当前应用中可以复现的小改动。

以下示例使用通用模式。团队按角色执行时，由项目配置映射身份，先校验 `learn` 和当前阶段动作，再通过 Multica Issue 交接证据。 [角色配置与交接示例](角色模式与Multica接入.md)

> `$google-agent-mode:mobile-harness` 本次只做 iOS 设置页的空状态文案改动。先读取项目的 `AGENTS.md`，确认目标工程、构建方式和验收条件。完成后运行 `commit` 档，列出改动文件以及每个关卡的结果和证据路径。

1. **Learn**。有 `AGENTS.md` 就先读现有约定。第一次接入时，让 `mobile-context` 生成缺失的项目地图及台账，并按实际项目补全入口、目标平台和验证命令。任务间可用 `PLAN.md` 恢复进度、用 `DECISIONS.md` 查已作决定、用 `BUGS.md` 查本次暂缓的问题。即使 `check` 显示齐全，也核对生成内容中的平台与待补充项。[上下文技能](../adapters/google-agent-mode-codex/skills/mobile-context/SKILL.md)
2. **Guard**。改动后运行 `commit`。推送或合并前运行 `push`，并补跑项目中未被插件覆盖的测试。出现 `FAIL` 时先读原始日志，修复后重跑同一档位。同一关卡连续失败达到三次时，保留日志并报告当前卡点。
3. **Review**。关键改动完成后，开一个新的只读 Codex 会话，选 `mobile-review` 的 `code` 模式。提供任务范围、Git diff、对应档位的关卡报告和目标平台。审查结果应给出文件与行号、影响场景和可复现证据。界面改动可选 `visual`，提供模拟器、真机或浏览器截图。大改动可选 `pr`，生成拆分建议。独立审查可通过新会话完成，具名子 Agent 属于可选配置。[审查技能与清单入口](../adapters/google-agent-mode-codex/skills/mobile-review/SKILL.md)
4. **Score**。技能、关卡或项目指引变更后，从真实会话整理 JSONL 轨迹，用 `mobile-score` 比较改动前后的执行表现。在角色模式下，开发经理发起，测试经理独立评分和回报。 [评分轨迹格式](../adapters/google-agent-mode-codex/skills/mobile-score/references/eval-design.md)

### 4. 手动运行关卡并读结果

在会话内可直接要求 `mobile-guard` 按指定档位运行。下列命令适合从插件源码排查，使用的是源码中的同一套关卡脚本。示例为 Flutter 的 iOS 目标，原生单平台项目把 `GAM_PROJECT` 改为实际平台工程目录。

```bash
GAM_PLUGIN_ROOT="/absolute/path/to/GoogleAgentMode/adapters/google-agent-mode-codex"
GAM_PROJECT="/absolute/path/to/flutter-project/ios"
GAM_GATE="$GAM_PLUGIN_ROOT/skills/mobile-guard/scripts/gate"

"$GAM_GATE" detect --project "$GAM_PROJECT" --json
"$GAM_GATE" list --project "$GAM_PROJECT"
"$GAM_GATE" run --project "$GAM_PROJECT" --level commit --json
```

| 档位 | 检查内容 | 建议时机 |
| --- | --- | --- |
| `fast` | 关卡配置完整性、密钥扫描、依赖锁完整性和测试改动检查 | 快速检查。`Stop` 自动运行此档。 |
| `commit` | `fast` 加编译和 lint | 改动完成后、提交前 |
| `push` 或 `full` | `commit` 加单测 | 推送或合并前 |

`PASS` 表示该关卡执行并通过，`FAIL` 表示执行失败，`SKIP` 表示跳过。`run` 退出 `0` 表示没有 `FAIL`，结果可能含有 `SKIP`。退出 `1` 时定位失败项，退出 `2` 时检查参数或脚本报错。缺少工具链、仓库或测试配置都可能产生 `SKIP`，交付时注明跳过的项目。项目自定义命令可由维护者写入目标目录的 `.gam/gate.override.json`，例如指定正确的 iOS 工作区及 scheme。[关卡说明](../adapters/google-agent-mode-codex/skills/mobile-guard/references/gates.md)

通用运行更新目标目录下的 `.agent/gate/last-run.json`。角色交接时使用 `--report PATH --task-id ID --commit FULL_SHA` 另存对应档位的报告，再由外部审查会话校验同一提交和全部必跑项。对外共享日志前先脱敏，尤其是密钥扫描的原始输出。 [角色交接协议](角色模式与Multica接入.md)

### 5. 评估技能和工作流

用 `selftest` 检查评分器。要测版本变更的效果，使用相同任务、平台、模型、运行时和评分套件，分别收集改动前版本与候选版本的 JSONL。两侧标记为 `baseline` 和 `kit`，记录 `meta.model` 与 `meta.revision`。

```bash
GAM_EVAL="$GAM_PLUGIN_ROOT/skills/mobile-score/scripts/run_evals.py"

python3 "$GAM_EVAL" selftest
python3 "$GAM_EVAL" run --trajectory ./baseline.jsonl --json ./baseline-score.json
python3 "$GAM_EVAL" run --trajectory ./candidate.jsonl --json ./candidate-score.json
python3 "$GAM_EVAL" compare ./baseline-score.json ./candidate-score.json --revision --json ./comparison.json
```

评分退出 1 时可保留生成的报告用于对比。测试经理核对完成状态与技能激活证据，在原 Issue 回报执行得分、tokens 和耗时。通用的启用效果对照可使用未启用套件的基线与原有 `compare` 命令。 [评分设计与手工导出步骤](../adapters/google-agent-mode-codex/skills/mobile-score/references/eval-design.md)

### 6. 排查和卸载

| 现象 | 处理方法 |
| --- | --- |
| 「个人」页能看到插件，仍显示 `+` | 本地市场把可安装的条目提供给当前工作区。点击 `+` 安装，随后在新会话中确认能选择插件技能。 |
| 安装后没找到插件技能 | 重新打开会话，输入 `$`，按插件来源查找。若同时装过散装技能，从选择器确认选中的是插件版本。 |
| 钩子没有触发 | 在 Hooks 页面或 `/hooks` 确认两条插件钩子的状态。检查当前工作目录和触发事件，构建与测试继续用手动关卡命令。 |
| Flutter 根目录显示 `unknown` 或生成了 H5 地图 | 确认本次目标是 iOS 还是 Android，为 Guard 显式指定 `ios/` 或 `android/`，按真实结构补全 `AGENTS.md`。Dart 和 Flutter 测试用项目约定的命令单独运行。 |
| iOS 能编译，但 lint 或单测未通过 | 分别核对 SwiftLint 输出、工作区、scheme 和测试目标。报告里分别记录编译、lint 和测试结果。 |
| 插件列表仍是默认图标 | 清单中配置了 `assets/icon.png`。若刚更新源码，确认已重新安装当前包并重启桌面应用，再检查显示。 |

桌面端可从已安装插件的详情菜单卸载。使用 CLI 时，按下面的顺序操作。第二条只适用于曾通过 CLI 单独登记该市场、且现在也要移除这条市场记录的情况。

```bash
codex plugin remove google-agent-mode@dev-google-agent-mode
codex plugin marketplace remove dev-google-agent-mode
```

卸载后新开会话，确认插件技能和钩子不再加载。打开 `GoogleAgentMode` 源码工作区时，项目市场仍可展示带 `+` 的可安装条目。业务工程内的 `AGENTS.md`、`.agent/memory/` 和关卡报告由项目自行管理，按团队需要保留或归档。[本地市场的发现规则](https://developers.openai.com/plugins/build/plugins#how-local-marketplaces-work)
