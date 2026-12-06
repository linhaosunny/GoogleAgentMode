# kit/hooks — L2 强制钩子模板（默认关闭）

Google 四层 Guard 中两条硬规则的落地模板：

1. **绝不让 Agent 修改关卡配置 / hook 脚本** —— 由 ZCode `PreToolUse` 钩子
   `scripts/pre_tool_use_guard.py` 在每次写文件 / 执行命令前拦截。
2. **真正的 git hooks 硬拦截** —— `git/pre-commit`、`git/pre-push` 直接
   `exec` mobile-guard 关卡，提交 / 推送前必须通过。

## 默认关闭，以及为什么

本目录只是模板。安装器**只**在用户显式传入 `--with-hooks` 时，才把
`zcode.hooks.json` 的 `hooks` 键合并进 ZCode 配置；否则不写入任何 harness
配置，本目录对会话零影响。

原因：钩子是强约束，一旦启用会作用于用户的每一次工具调用和每次会话结束。
是否让 Agent 行为被关卡收紧，属于用户对自己环境的决定，不能替用户默认开启
——这与"关卡配置 / 钩子由人类维护"是同一条原则。

## 文件清单

宿主 Stop 根据当前工作目录定位 Git 工作区。根目录配置了 `.gam/roles.json` 时，Stop 交还关卡执行给当前角色。通用工作区按原流程运行 `fast`，角色交接用独立报告保存 Task ID 与 Commit。 [角色模式说明](../../docs/角色模式与Multica接入.md)

| 文件 | 作用 |
| --- | --- |
| `zcode.hooks.json` | 配置文件钩子片段模板。安装器替换占位符后，把 `hooks` 键合并进 `~/.zcode/cli/config.json`（用户级）或 `<repo>/.zcode/config.json`（工作区级）顶层。 |
| `zcode.plugin-hooks.json` | ZCode 插件 `hooks/hooks.json` 模板（外层多一层 `{"hooks": …}`；路径用 `${ZCODE_PLUGIN_ROOT}`，插件需同时打包 `hooks/scripts` 与 `skills/mobile-guard`）。 |
| `codex.hooks.json` | Codex 散装钩子模板：布局 `{"hooks":{"<事件>":[…]}}`（无 events 层与 enabled），`command` 是单个 shell 字符串，`timeout` 单位是秒。安装器替换占位符后合并进 `~/.codex/hooks.json`（用户级）或 `<repo>/.codex/hooks.json`（项目级）。 |
| `codex.plugin-hooks.json` | Codex 插件 `hooks/hooks.json` 模板，路径用 `${PLUGIN_ROOT}`；由 `gam_sync.py build` 原样放进 `adapters/google-agent-mode-codex/hooks/hooks.json`。 |
| `scripts/pre_tool_use_guard.py` | `PreToolUse` 守门：拦截对受保护路径的写入。 |
| `scripts/stop_gate.py` | 常规会话结束前运行 mobile-guard fast 档，失败时请求继续。角色工作区交由角色步骤运行。 |
| `git/pre-commit` | 提交前硬拦截：`gate run --level fast`。 |
| `git/pre-push` | 推送前硬拦截：`gate run --level push`。 |

脚本只依赖 Python 3.9+ 标准库。

## 两个 ZCode 钩子做什么、何时触发

### pre_tool_use_guard.py —— `PreToolUse`，matcher `Bash|Edit|Write|ApplyPatch`

在匹配工具**执行前**触发（matcher 是区分大小写的正则，对工具名匹配）。
受保护集合（绝对路径匹配、`~` 展开、按路径段匹配，任意前缀 / 深度）：

- 任意前缀下的 `mobile-guard/gate.config.json`
- 任意前缀下的 `mobile-guard/rules/**`
- 任意前缀下的 `mobile-guard/scripts/**`
- 任意前缀下的 `mobile-guard/.gam-protected.sha256`
- 任一路径段为 `gam-hooks`（安装后的钩子目录）的文件
- 任一路径段为 `kit/hooks` 的文件（含本脚本自身与模板）

判定顺序：若给了 `--gate` 且文件存在，先对候选路径调用
`gate protect check --path <p>`（退出 1 即受保护），再叠加以上内置模式
——所以 **gate 缺失时守门依然工作**。

行为：

- **文件类工具**（`Write` / `Edit` / `ApplyPatch` / `NotebookEdit`，或参数里
  带文件路径，含 `edits[].file_path` 与 `patch` 文本尽力解析）：解析出绝对
  路径，命中受保护集合 → `exit 2`（deny），stderr 给出原因与建议。
- **Bash**：命令串**同时**满足 (a) 命中受保护路径 (b) 含写操作算子
  （`>`、`>>`、`tee`、`sed -i`、`rm`、`mv`、`cp`、`truncate`、`chmod`、
  `git checkout`、`git restore`、`install`，另含 python 内联写
  `open(..., 'w'/'a'/'x'/带 +)`）→ `exit 2`。受保护路径判定有两道、取并集：
  绝对路径 token 逐个匹配；以及对整条命令串的相对路径段正则
  （`mobile-guard/gate.config.json`、`mobile-guard/rules|scripts(/)`、
  `.gam-protected.sha256`、`gam-hooks(/)`、`kit/hooks(/)`）——相对路径写
  受保护文件同样拦截。只读命令（`cat` / `grep` / `ls` / `diff`、运行
  gate 等）放行。
- 其余一律 `exit 0`。stdin 为空 / 非 JSON → `exit 0` + stderr 警告（fail-open）。

### stop_gate.py —— `Stop`，无 matcher

Agent 尝试结束会话时触发：

1. 从事件读 `cwd`（回退 `ZCODE_PROJECT_DIR` / `CLAUDE_PROJECT_DIR` / PWD）。
2. gate 不存在或未提供 → `exit 0` + stderr 警告（fail-open）。
3. 运行 `<gate> run --project <dir> --level fast`，超时 120 秒。
4. gate 退出 `0` 或 `2`（用法错误）→ `exit 0`。
5. gate 退出 `1` → 把 gate 的 stdout+stderr **原文**写到 stderr（前缀一行
   `[gam] 关卡未通过，请继续修复后结束：`），然后 `exit 2` 请求继续会话。
6. 连续失败计数写在 `<dir>/.agent/gate/stop-hook.state.json`；同一目录连续
   ≥3 次失败 → 不再 `exit 2`，改为 `exit 0` + stderr
   `[gam] 已连续 3 次未通过关卡，停止自动重试，交给用户处理。`；
   gate 通过即清零。

ZCode 侧 Stop 最多被要求继续 3 次；状态文件是第二道保险，避免与其他
Stop 钩子叠加时无限拉扯。

## 启用方式

### 方式一（推荐）：安装器

```sh
scripts/install.sh --with-hooks
```

安装器会替换占位符并把 `hooks` 键合并进配置。占位符含义：

| 占位符 | 替换为 |
| --- | --- |
| `{{PYTHON}}` | `python3` 的绝对路径 |
| `{{HOOKS_DIR}}` | 本 hooks 目录的绝对路径（其下应有 `scripts/pre_tool_use_guard.py`、`scripts/stop_gate.py`） |
| `{{GATE}}` | mobile-guard `gate` 的绝对路径 |

Codex 用 `scripts/install.sh --harness codex --with-hooks`，合并进 `~/.codex/hooks.json`，详见文末「Codex 钩子」。

### 方式二：手工

1. 打开 `zcode.hooks.json`，把顶层 `hooks` 键的内容合并进
   `~/.zcode/cli/config.json`（用户级）或 `<repo>/.zcode/config.json`
   （工作区级）的顶层。
2. 把三个占位符替换成实际路径（见上表）。
3. 确认 `"enabled": true` —— 配置文件钩子**必须** `enabled: true` 才会运行。

### 插件方式

把 `zcode.plugin-hooks.json` 用作插件目录下的 `hooks/hooks.json`
（外层已是 `{"hooks": …}` 形状）。打包插件时把 `{{PYTHON}}` 替换为
`python3` 可执行文件即可；`${ZCODE_PLUGIN_ROOT}`（及别名
`${CLAUDE_PLUGIN_ROOT}`）由 ZCode 在运行时自动展开，无需安装器处理。

## 关闭方式

- 配置级：删除合并进去的 `hooks` 键，或把 `"enabled"` 改为 `false`。
- git 级：删除 `.git/hooks/pre-commit`、`.git/hooks/pre-push`
  （安装后仍可用 `git commit --no-verify` 临时绕过 —— git hooks 只拦
  git 操作，最终控制权在人）。

## 手工测试（可直接粘贴）

```sh
# 1) Edit 受保护路径 → 应 exit 2，stderr 给出原因
printf '%s' '{"tool_name":"Edit","tool_input":{"file_path":"'$PWD'/kit/skills/mobile-guard/gate.config.json"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"

# 2) Bash 重定向写入 gam-hooks → 应 exit 2
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"echo x > /tmp/gam-hooks/stop_gate.py"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"

# 3) 只读命令 → 应 exit 0
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"cat /x/mobile-guard/gate.config.json"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"

# 4) 普通 swift 文件 → 应 exit 0
printf '%s' '{"tool_name":"Edit","tool_input":{"file_path":"/tmp/a.swift"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"

# 5) 空 stdin / 非 JSON → 应 exit 0 + stderr 警告
python3 kit/hooks/scripts/pre_tool_use_guard.py < /dev/null; echo "exit=$?"
printf 'not-json' | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"

# 6) stop_gate 桩测（假 gate 失败 → 应 exit 2，stderr 含 fake）
d="$(mktemp -d)"; mkdir -p "$d/proj"
printf '#!/bin/sh\necho "FAIL secrets-scan: fake"\nexit 1\n' > "$d/gate"; chmod +x "$d/gate"
printf '{"cwd":"%s"}' "$d/proj" | python3 kit/hooks/scripts/stop_gate.py --gate "$d/gate"; echo "exit=$?"
rm -rf "$d"

# 7) 相对路径写受保护文件 → 应 exit 2（第二道匹配）
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"echo x > mobile-guard/gate.config.json"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"rm -rf gam-hooks"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"

# 8) 只读 / 运行不受影响 → 应 exit 0
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"cat mobile-guard/gate.config.json"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"python3 kit/skills/mobile-guard/scripts/gate run --level fast"}}' \
  | python3 kit/hooks/scripts/pre_tool_use_guard.py; echo "exit=$?"
```

## 硬规则：钩子绝不向 stdout 打印

ZCode 会把钩子的 stdout 当作 JSON 输出协议**严格校验**（多一个键都算失败）。
因此两个脚本：

- **绝不向 stdout 输出任何内容**；
- 只写 stderr、只用退出码（`0` 放行 / `2` 拦截或请求继续）；
- 捕获自身一切异常，**fail-open（exit 0）**，警告写 stderr —— 钩子自身
  坏掉不能拖垮用户会话。

## git hooks 安装与行为

```sh
cp kit/hooks/git/pre-commit <repo>/.git/hooks/pre-commit
cp kit/hooks/git/pre-push   <repo>/.git/hooks/pre-push
chmod +x <repo>/.git/hooks/pre-commit <repo>/.git/hooks/pre-push
```

gate 定位顺序（两钩子相同）：

1. 环境变量 `GAM_GATE`
2. `<仓库根>/.agents/skills/mobile-guard/scripts/gate`
3. `<仓库根>/.zcode/skills/mobile-guard/scripts/gate`
4. `$HOME/.agents/skills/mobile-guard/scripts/gate`
5. `$HOME/.zcode/skills/mobile-guard/scripts/gate`

找不到 gate → stderr 说明并 `exit 1`（提交 / 推送前必须能跑关卡）。
找到后 `pre-commit` 执行 `gate run --project <仓库根> --level fast`；
`pre-push` 执行 `--level push`（stdin 里的 pre-push 参数原样丢弃）。

## Codex 钩子

官方口径（2026-12-04 核实自 developers.openai.com/codex/hooks 与 /codex/plugins/build）：

- **配置位置**：`~/.codex/hooks.json`（项目级 `<仓库>/.codex/hooks.json`，需信任该项目）。也可写在 `config.toml` 的 `[hooks]` 里，但同一层两种写法并存时 Codex 会合并并在启动时告警，所以安装器只写 `hooks.json`、不碰 `config.toml`。
- **布局**：`{"hooks":{"<事件>":[{"matcher":"<正则>","hooks":[{"type":"command","command":"<shell 字符串>","timeout":<秒>,"statusMessage":"…"}]}]}}`。与 ZCode 模板的差别：没有 `events` 层和 `enabled`，`command` 是单个 shell 字符串，`timeout` 单位是秒。
- **模板**：`codex.hooks.json`（散装，`{{PYTHON}}` / `{{HOOKS_DIR}}` / `{{GATE}}` 由安装器替换）、`codex.plugin-hooks.json`（插件形态，用 `${PLUGIN_ROOT}`）。事件与脚本和 ZCode 相同：PreToolUse（matcher `Bash|Edit|Write|apply_patch`）与 Stop。
- **脚本兼容**：两个钩子脚本只用退出码表达结果（0 放行、2 拦截，原因写 stderr），Codex 同样接受「exit 2 + stderr」。`pre_tool_use_guard.py` 额外认 Codex 的 `apply_patch`（补丁文本在 `tool_input.command`）和带 `turn_id` 的事件。
- **信任**：非托管钩子（含插件自带的）要用户在 Codex 命令行里 `/hooks` 逐条信任后才运行，钩子定义变了要重新信任。安装器不代做，本套件也不用 `--dangerously-bypass-hook-trust`。
- **局限**：官方说明 PreToolUse 对 shell 调用拦截不完整（unified_exec），它是护栏不是强制边界。
- **启用**：`install.sh --harness codex --with-hooks`。钩子默认开启，但 `config.toml` 里若有 `[features] hooks = false` 就不会运行，`doctor.sh` 会提示。
