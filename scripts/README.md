# Google Agent Mode 接入层（scripts/）

一键把 `kit/` 里的技能、斜杠命令、子Agent、钩子接入 ZCode 与 Codex，并生成可在
ZCode 界面一键安装的本地插件包。所有路径从 `$HOME` / `$CODEX_HOME` / `--project`
参数推导，脚本内不出现任何硬编码用户目录。仅依赖 bash（兼容 macOS 自带 3.2）与
Python 3.9+ 标准库；JSON 读写一律经 python3，不用 sed/jq。

## 文件

| 文件 | 作用 |
|---|---|
| `gam_sync.py` | `build`（kit → adapters：ZCode 插件包 + marketplace、Codex 插件包 + 仓库级市场文件）/ `verify`（逐文件 sha256 漂移校验）/ `codex-prompts`（命令转 Codex 平铺提示词）/ `codex-agents`（子Agent md 转 Codex TOML） |
| `install.sh` | 安装到 ZCode / Codex（默认 scope=user） |
| `uninstall.sh` | 只卸载本套件装入的内容（自标识标记 + 状态文件） |
| `doctor.sh` | 接入体检 + 工具链体检，`--verify` 追加功能冒烟 |

ROOT 解析：环境变量 `GAM_ROOT` 优先，否则取脚本目录的上一级。

## install.sh

```
install.sh [--harness zcode,codex|all] [--scope user|project] [--project DIR]
           [--with-hooks] [--with-git-hooks] [--link] [--no-plugin]
           [--force] [--dry-run] [--yes]
```

退出码：`0` 成功 / `1` 失败（含冲突、前提缺失）/ `2` 用法错误。

行为要点：

1. 非 `--no-plugin` 时先执行 `gam_sync.py build`（dry-run 下也执行：adapters 属 ROOT 内的允许构建），
   生成 ZCode 插件包 `adapters/google-agent-mode/` + `adapters/marketplace.json`，以及 Codex 插件包
   `adapters/google-agent-mode-codex/` + 仓库级市场文件 `.agents/plugins/marketplace.json`。
2. **冲突检查（在任何写入之前统一执行）**：
   - 技能目录：目标存在且目录内无 `.gam-source`（也不是指向本 ROOT 的软链）→ 视为外来同名技能。
   - 文件级：ZCode 命令 / Codex 提示词 / Codex 子Agent TOML 目标已存在且末个非空行不含
     `google-agent-mode:managed` 标记；ZCode 子Agent 目标已存在且与 kit 源**逐字节不一致**
     （frontmatter name 可被伪造，不作为身份依据）→ 视为外来/已改动文件（`--force` 改名备份，
     绝不静默覆盖用户内容）。`gam_sync.py codex-prompts` / `codex-agents` 独立使用时有同样的守卫
     （`--force` 解锁）。
   - 钩子目录：`--with-hooks` 时 `$HOME/.agents/gam-hooks/`（project 级 `<repo>/.agents/gam-hooks/`）
     已存在且无 `.gam-source` → 视为外来同名目录。
   - Codex 钩子配置：`--with-hooks --harness codex` 时已存在的 `~/.codex/hooks.json`
     （project 级 `<repo>/.codex/hooks.json`）不是合法 JSON 对象 → 无法安全合并，中止且零写入。
   - 任一冲突：**列出全部冲突并 exit 1，不写任何文件**；`--force` 则先把外来项改名 `<名称>.bak-<时间戳>`
     （文件/目录同规则）再继续安装。
   - 安装后每个技能目录写 `.gam-source`（内容：kit 源绝对路径 + 版本）；钩子目录写 `.gam-source`。
3. `--link` 用软链安装技能；因软链目标是只读的 `kit/`，标记写在软链旁边：`<skills 根>/<skill>.gam-source`。
4. AGENTS 片段以 `<!-- google-agent-mode:start -->` / `...:end -->` 包裹，幂等替换，绝不触碰文件其余内容；
   移除片段后若文件为空且由安装器创建则删除整文件。
5. `--with-hooks` 把 `kit/hooks/scripts/` **整个子目录**复制为 `<gam-hooks>/scripts/`（钩子模板里的
   `{{HOOKS_DIR}}/scripts/xxx.py` 指向它），两个 harness 共用；钩子配置按 harness 分别合并，钩子默认不装：
   - **ZCode（仅 `--harness zcode`）**：渲染 `kit/hooks/zcode.hooks.json`（`{{PYTHON}}`=绝对 python3、
     `{{GATE}}`=已安装 mobile-guard 的 gate 绝对路径、`{{HOOKS_DIR}}`=gam-hooks 绝对路径）后合并进
     `~/.zcode/cli/config.json`（project 级 `<repo>/.zcode/config.json`）：先备份 `<config>.bak-<时间戳>`，
     保留用户其他键与其他钩子，只移除 `statusMessage` 以 `gam:` 开头的旧条目再加入新条目，
     `enabled` 置 true（若原为 false 且存在其他钩子会打印提醒）。
   - **Codex（仅 `--harness codex`）**：渲染 `kit/hooks/codex.hooks.json`（占位符同上）后合并进
     `~/.codex/hooks.json`（project 级 `<repo>/.codex/hooks.json`）：先备份 `<file>.bak-<时间戳>`，
     布局没有 `events` 层也没有 `enabled`，只移除 `gam:` 旧条目再加入新条目，其余键与钩子原样保留；
     已存在的 hooks.json 必须是合法 JSON 对象，否则中止且零写入。安装器**不改 `~/.codex/config.toml`**；
     若 config.toml 里 `[features] hooks = false` 只打印提醒（钩子不会运行）。
6. `--with-git-hooks`：仅当 `--project`（默认当前目录）是 git 仓库：复制 `kit/hooks/git/pre-commit|pre-push`
   到 `<repo>/.githooks/`（附 `.gam-source`），执行 `git config core.hooksPath .githooks`，并打印还原命令。
7. 结束打印下一步（重开会话、doctor、卸载、插件界面安装步骤）。**插件市场添加与插件安装必须由用户自己完成，
   Agent 不代做**：ZCode 在界面 `Plugin Marketplace → Add → Add Plugin Marketplace` 粘贴 `<ROOT>/adapters`
   → Personal → dev-google-agent-mode → google-agent-mode → Install；`--harness codex` 时另打印 Codex 下一步：
   钩子要在 Codex 命令行 `/hooks` 里逐条信任（`gam:protect-gates`、`gam:stop-gate`）后才运行；
   插件在 Plugins（命令行 `/plugins`）选市场 `dev-google-agent-mode` 安装 `google-agent-mode`
   （市场文件 `<ROOT>/.agents/plugins/marketplace.json`，或 `codex plugin marketplace add "<ROOT>"`）。

`--yes` 跳过交互确认；非交互（stdin 非 TTY）时无需 `--yes` 也直接执行。

## uninstall.sh

```
uninstall.sh [--harness ...] [--scope user|project] [--project DIR] [--dry-run] [--keep-hooks]
```

只删自己的：带 `.gam-source` 的技能目录（或指向 kit 的软链 + 旁边标记）、含
`google-agent-mode:managed` 标记的命令/提示词/Codex 子Agent TOML、与 kit 源逐字节一致的 ZCode 子Agent、
AGENTS 片段、`gam-hooks/`（含 `.gam-source`）、状态文件；**共用保留判断**：只卸一个 harness 而另一个仍在
使用共用技能/钩子脚本时（状态文件 harnesses 或标记探测），保留共用技能与 `~/.agents/gam-hooks/` 并打印
SKIP，两个 harness 都卸载时才删除；钩子配置只摘 `gam:` 条目（先备份）：ZCode config.json 只在卸 ZCode
时清理，Codex `hooks.json` 只在卸 Codex 时清理、摘完没有别的钩子且文件只剩 `hooks` 键时删除该文件；
状态文件仍整份删除，之后另一个 harness 靠标记识别；删除文件后用 `rmdir` 清理我们创建过的**空**目录
（commands 根及其父目录、skills 根、子Agent 目录（ZCode 与 Codex）、Codex 提示词目录、gam-hooks；
`rmdir` 只删空目录，非空自动保留，dry-run 也会打印这一步）；`core.hooksPath` 指向我们装的 `.githooks` 且目录内只有
我们的文件时才取消并删除。状态文件缺失时按自标识标记回退识别；内容对不上的文件**保守保留**并警告。
所有 `.bak-<时间戳>` 备份（含钩子配置备份）一律保留，需人工确认后自行清理。

## doctor.sh

```
doctor.sh [--harness ...] [--scope user|project] [--project DIR] [--verify] [--json]
```

- 接入体检：技能（期望 6 个 mobile-*）、命令（6）、子Agent（ZCode 个数对照 kit；Codex 另做 TOML
  结构检查）、钩子（ZCode `hooks.enabled` 与 `gam:` 条目数；Codex `hooks.json` 的 `gam:` 条目数）、
  Codex 提示词/AGENTS 片段（同目录有 `AGENTS.override.md` 时提醒：Codex 只读 override）、
  `config.toml` 里 `[features] hooks = false` 提醒、插件包（ZCode 与 Codex 各一份）；随后调
  `gam_sync.py verify` 报漂移。
- 工具链体检：iOS（xcodebuild、booted 模拟器数）、Android（adb/SDK/java）、HarmonyOS（hdc/hvigorw/ohpm）、
  H5（node/npm）、通用（python3/git），每项 ✅/⚠️/❌ + 一句修复提示。
- `--verify` 冒烟（用**已安装**副本，对 `ROOT/fixtures/h5-clean`；ZCode 或 Codex 任一安装即跑）：
  1. `gate detect --json` → 期望 exit 0 且 `platform=h5`；
  2. `gate run --level fast` → 期望 exit 0 且无 FAIL；
  3. `gate protect check --path <已安装 gate.config.json>` → 期望 exit 1（受保护）；
  4. `gam_ctx.py check` → 该干净夹具无记忆三件套，期望 exit 1 且报"不齐全"（证明工具工作正常）。
  任一不符 exit 1。冒烟若在夹具里产生 `.agent/` 报告且冒烟前不存在，doctor 会清掉以保持夹具原样。
- `--json`：以 JSON 汇总关键结果（输出在标准输出末尾），含 `codex_hooks.gam_entries`（Codex `hooks.json`
  的 `gam:` 条目数；文件不存在/不可解析/未检查时为 `-1`）。

## gam_sync.py

```
gam_sync.py build   [--root ROOT]
gam_sync.py verify  [--root ROOT] [--scope user|project] [--project DIR]
gam_sync.py codex-prompts --kit ROOT --out DIR [--force]
gam_sync.py codex-agents  --kit ROOT --out DIR [--force]
```

- `build`：先清空 `adapters/<name>/` 与 `adapters/marketplace.json` 再生成；排除
  `__pycache__`/`*.pyc`/`.DS_Store`；输出同步清单。插件包 `.zcode-plugin/plugin.json` 的
  `name` 匹配 `^[a-z0-9][a-z0-9._-]{0,127}$` 且等于目录名；`marketplace.json` 的
  `name=dev-google-agent-mode`、source 为相对本地目录 `./google-agent-mode`。插件钩子
  `hooks/hooks.json` 由 `zcode.plugin-hooks.json` 生成：仅把 `{{PYTHON}}` 换成 `python3`，
  `${ZCODE_PLUGIN_ROOT}` 保持原样。同时生成两个 Codex 产物：Codex 插件包
  `adapters/google-agent-mode-codex/`（`.codex-plugin/plugin.json`、`skills/`、`hooks/hooks.json`
  由 `codex.plugin-hooks.json` 原样落盘，`${PLUGIN_ROOT}` 由 Codex 运行时注入）与仓库级市场文件
  `.agents/plugins/marketplace.json`（name=`dev-google-agent-mode`，插件 `google-agent-mode`，
  source 为 `./adapters/google-agent-mode-codex`）。
- `verify`：优先读安装状态文件 `$HOME/.agents/gam-install.json`（project 级在
  `<repo>/.agents/gam-install.json`）；缺失时按目标表与自标识标记回退推导（不再默认两个
  harness 都装了：按命令/子Agent/AGENTS 片段等标记探测实际装了哪些）。逐文件比 sha256，
  技能目录做双向文件集对比（kit 多文件=MISSING、副本多文件=EXTRA、内容不同=DRIFT），
  Codex 提示词与 Codex 子Agent TOML 按转换结果比对（条目类型含 `codex_agent`），
  AGENTS 片段比对标记间内容；状态文件里 `codex_hooks.installed` 为 true 时校验
  `hooks.json` 存在且 `gam:` 条目数与记录一致。任一问题 exit 1。
- `codex-prompts`：`kit/commands/mobile/<n>.md` → `<out>/mobile-<n>.md`（去 frontmatter，
  保留正文与 `$ARGUMENTS`；正文里 `/mobile:` 改写为 `/prompts:mobile-<名>`，并追加一段
  Codex 运行说明；外来同名文件同样先冲突检查，`--force` 改名备份）。
- `codex-agents`：`kit/agents/zcode/<name>.md` → `<out>/<name>.toml`（正文原样 + 一段
  Codex 运行环境说明；`sandbox_mode = "read-only"`；末行 `# google-agent-mode:managed`；
  外来同名 TOML 同样先冲突检查，`--force` 改名备份）。

## 安装目标表（默认 scope=user）

| 资源 | user | project（`--project DIR`） |
|---|---|---|
| ZCode 技能 | `$HOME/.agents/skills/<skill>/` | `DIR/.agents/skills/<skill>/` |
| ZCode 命令 | `$HOME/.agents/commands/mobile/*.md` | `DIR/.agents/commands/mobile/*.md` |
| ZCode 子Agent | `$HOME/.zcode/agents/*.md` | `DIR/.zcode/agents/*.md`（**需核实**：该工作区位置未经官方文档证实） |
| 钩子脚本 | `$HOME/.agents/gam-hooks/scripts/` | `DIR/.agents/gam-hooks/scripts/` |
| 钩子配置 | `$HOME/.zcode/cli/config.json` | `DIR/.zcode/config.json` |
| Codex 技能 | 与 ZCode 共用 `$HOME/.agents/skills/`（Codex 官方用户级技能位置） | 与 ZCode 共用 `DIR/.agents/skills/`（只装一份） |
| Codex 子Agent | `${CODEX_HOME:-$HOME/.codex}/agents/mobile-*.toml`（只读沙箱） | `DIR/.codex/agents/*.toml` |
| Codex 钩子配置 | `${CODEX_HOME:-$HOME/.codex}/hooks.json`（仅 `--with-hooks` 且 `--harness codex`） | `DIR/.codex/hooks.json`（同条件） |
| Codex AGENTS 片段 | `${CODEX_HOME:-$HOME/.codex}/AGENTS.md` | `DIR/AGENTS.md` |
| Codex 提示词 | `${CODEX_HOME:-$HOME/.codex}/prompts/mobile-<n>.md` | `DIR/.codex/prompts/mobile-<n>.md` |
| git 钩子 | ——（git 钩子始终作用于 `--project`/当前目录的仓库） | `<repo>/.githooks/` |
| 安装状态 | `$HOME/.agents/gam-install.json` | `DIR/.agents/gam-install.json` |

`--project` 隐含 `--scope project`。

项目级安装提供技能和宿主配置入口。需要按 Multica 角色运行时，在目标项目的 Git 根目录登记 `.gam/roles.json`，再按角色分派任务。两套插件都从 `kit/` 生成，包含角色路由和 Score 版本对比。 [角色配置与对比流程](../docs/角色模式与Multica接入.md)

## 行为边界与已知限制

- 项目级子Agent 目录 `<repo>/.zcode/agents/` 未经官方文档证实（用户级
  `$HOME/.zcode/agents/` 与插件级 agents 已证实）；如不生效，请改用插件方式安装。
- `--link` 模式的技能标记在软链旁边（`<skill>.gam-source`），不在目录内。
- 斜杠命令 `/mobile:<name>` 的实际可用性取决于 ZCode 对 `~/.agents/commands/` 的扫描；
  命令名 = 子目录 `mobile` + 文件名的冒号拼接（如 `init.md` → `/mobile:init`）。
- 钩子默认不装；config 合并永远先备份，卸载不清备份。
- Codex 的具名审查者与语义裁判通过散装安装。Multica 可指派独立会话直接执行角色审查，确定性 Score 由随包脚本执行。
- Codex 钩子需用户在 Codex 命令行 `/hooks` 里逐条信任后才运行（安装器不代做，也不用 bypass 参数）；
  PreToolUse 对 shell 调用拦截不完整（官方说明，unified_exec），钩子是护栏不是强制边界。
- Codex 端真实会话行为（技能发现、钩子信任、插件安装、子Agent派生）未在本机实测。
- `fixtures/` 只读：doctor 冒烟产生的临时 `.agent/` 会自动清理。
