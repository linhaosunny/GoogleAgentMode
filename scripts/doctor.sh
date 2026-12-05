#!/usr/bin/env bash
# doctor.sh — Google Agent Mode 接入体检 + 工具链体检（+ 可选功能冒烟 --verify）
# 用法见 scripts/README.md。退出码：0 正常 / 1 体检或冒烟发现问题 / 2 用法错误。
set -u
umask 022

EXIT_OK=0; EXIT_FAIL=1; EXIT_USAGE=2
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

usage() {
  cat <<'EOF'
用法：doctor.sh [--harness zcode,codex|all] [--scope user|project] [--project DIR]
                [--verify] [--json]
退出码：0 正常 / 1 发现问题（漂移、冒烟不符等） / 2 用法错误
EOF
}
die() { echo "错误：$*" >&2; exit "$EXIT_FAIL"; }
warn() { echo "WARN $*" >&2; }
usage_exit() { echo "参数错误：$*" >&2; usage; exit "$EXIT_USAGE"; }

HARNESS_ARG="all"; SCOPE="user"; PROJECT_ARG=""; VERIFY=0; JSON=0
while [ $# -gt 0 ]; do
  case "$1" in
    --harness) [ $# -ge 2 ] || usage_exit "--harness 需要值"; HARNESS_ARG="$2"; shift 2 ;;
    --scope)   [ $# -ge 2 ] || usage_exit "--scope 需要值"; SCOPE="$2"; shift 2 ;;
    --project) [ $# -ge 2 ] || usage_exit "--project 需要值"; PROJECT_ARG="$2"; shift 2 ;;
    --verify) VERIFY=1; shift ;;
    --json) JSON=1; shift ;;
    -h|--help) usage; exit "$EXIT_OK" ;;
    *) usage_exit "未知参数 $1" ;;
  esac
done
case "$HARNESS_ARG" in
  all) HZ=1; HC=1 ;;
  zcode) HZ=1; HC=0 ;;
  codex) HZ=0; HC=1 ;;
  zcode,codex|codex,zcode) HZ=1; HC=1 ;;
  *) usage_exit "未知 --harness：$HARNESS_ARG" ;;
esac
[ "$SCOPE" = "user" ] || [ "$SCOPE" = "project" ] || usage_exit "--scope 只能是 user|project"
[ -n "$PROJECT_ARG" ] && SCOPE="project"

ROOT="${GAM_ROOT:-$SCRIPT_DIR/..}"
ROOT="$(cd "$ROOT" && pwd)"
PYTHON_BIN="$(command -v python3 2>/dev/null || true)"
[ -x "${PYTHON_BIN:-/nonexistent}" ] || die "未找到 python3：doctor 依赖 python3。"
[ -f "$ROOT/kit/manifest.json" ] || die "找不到清单 $ROOT/kit/manifest.json"

EXPECTED_SKILLS="$( "$PYTHON_BIN" -c 'import json,sys;print(len(json.load(open(sys.argv[1]))["skills"]))' "$ROOT/kit/manifest.json" )"
EXPECTED_AGENTS="$( ls "$ROOT"/kit/agents/zcode/*.md 2>/dev/null | wc -l | tr -d ' ' )"
EXPECTED_CODEX_AGENTS="$EXPECTED_AGENTS"   # kit/agents/zcode/*.md 的个数（与 ZCode 子Agent 同源）
SNIPPET_START="<!-- google-agent-mode:start -->"

if [ "$SCOPE" = "user" ]; then
  SKILLS_ROOT="$HOME/.agents/skills"
  # Codex 官方文档：用户级技能位置是 $HOME/.agents/skills，与 ZCode 共用一份（无独立 Codex 技能目录）
  CODEX_SKILLS_ROOT="$HOME/.agents/skills"
  COMMANDS_ROOT="$HOME/.agents/commands/mobile"
  AGENTS_DIR="$HOME/.zcode/agents"
  CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
  AGENTS_MD="$CODEX_HOME/AGENTS.md"
  PROMPTS_DIR="$CODEX_HOME/prompts"
  CODEX_AGENTS_DIR="$CODEX_HOME/agents"
  CODEX_HOOKS_JSON="$CODEX_HOME/hooks.json"
  CODEX_CONFIG_TOML="$CODEX_HOME/config.toml"
  GAM_HOOKS_DIR="$HOME/.agents/gam-hooks"
  ZCODE_CONFIG="$HOME/.zcode/cli/config.json"
else
  PROJECT_DIR="$(cd "${PROJECT_ARG:-$PWD}" && pwd)"
  SKILLS_ROOT="$PROJECT_DIR/.agents/skills"
  CODEX_SKILLS_ROOT="$SKILLS_ROOT"   # 与 ZCode 共用，只装一份
  COMMANDS_ROOT="$PROJECT_DIR/.agents/commands/mobile"
  AGENTS_DIR="$PROJECT_DIR/.zcode/agents"
  AGENTS_MD="$PROJECT_DIR/AGENTS.md"
  PROMPTS_DIR="$PROJECT_DIR/.codex/prompts"
  CODEX_AGENTS_DIR="$PROJECT_DIR/.codex/agents"
  CODEX_HOOKS_JSON="$PROJECT_DIR/.codex/hooks.json"
  CODEX_CONFIG_TOML="$PROJECT_DIR/.codex/config.toml"
  GAM_HOOKS_DIR="$PROJECT_DIR/.agents/gam-hooks"
  ZCODE_CONFIG="$PROJECT_DIR/.zcode/config.json"
fi
STATE_FILE=""
if [ "$SCOPE" = "user" ]; then STATE_FILE="$HOME/.agents/gam-install.json"; else STATE_FILE="$PROJECT_DIR/.agents/gam-install.json"; fi

# 汇总数据（供 --json）
declare -a REPORT_LINES
note() { REPORT_LINES+=("$1"); [ "$JSON" = "1" ] || echo "$1"; }

# ---- 接入体检 ----------------------------------------------------------------
mobile_skill_count() { # $1=skills_root → 已安装且带 SKILL.md 的 mobile-* 数量
  local root="$1" n=0 d
  [ -d "$root" ] || { echo 0; return; }
  for d in "$root"/mobile-*/; do
    [ -d "$d" ] || continue
    [ -f "${d}SKILL.md" ] || continue
    n=$((n + 1))
  done
  echo "$n"
}

count_gam_hooks() { # $1=配置文件 → "enabled 空格 gam数"
  local f="$1"
  [ -f "$f" ] || { echo "- -"; return; }
  "$PYTHON_BIN" - "$f" <<'PYEOF'
import json, sys
from pathlib import Path
try:
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except Exception:
    print("- -")
    sys.exit(0)
hooks = cfg.get("hooks")
if not isinstance(hooks, dict):
    print("false 0")
    sys.exit(0)
events = hooks.get("events") if isinstance(hooks.get("events"), dict) else {}
n = 0
for groups in events.values():
    if not isinstance(groups, list):
        continue
    for g in groups:
        if not isinstance(g, dict):
            continue
        for h in g.get("hooks", []):
            if isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:"):
                n += 1
print("%s %d" % ("true" if hooks.get("enabled") is True else "false", n))
PYEOF
}

count_codex_gam_hooks() { # $1=hooks.json → statusMessage 以 gam: 开头的 handler 数
  # 文件不存在输出 "-"；不是合法 JSON 输出 "err"
  local f="$1"
  [ -f "$f" ] || { echo "-"; return; }
  "$PYTHON_BIN" - "$f" <<'PYEOF'
import json, sys
from pathlib import Path
try:
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except ValueError:
    print("err")
    sys.exit(0)
n = 0
hooks = cfg.get("hooks") if isinstance(cfg.get("hooks"), dict) else {}
for groups in hooks.values():
    if not isinstance(groups, list):
        continue
    for g in groups:
        if not isinstance(g, dict):
            continue
        for h in g.get("hooks", []):
            if isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:"):
                n += 1
print(n)
PYEOF
}

note "== 接入体检（scope=${SCOPE}）"
if [ "$HZ" = "1" ]; then
  N="$(mobile_skill_count "$SKILLS_ROOT")"
  if [ "$N" = "$EXPECTED_SKILLS" ]; then
    note "✅ ZCode 技能：${SKILLS_ROOT}（mobile-* 共 $N 个，期望 ${EXPECTED_SKILLS}）"
  else
    note "⚠️  ZCode 技能：${SKILLS_ROOT}（mobile-* 共 $N 个，期望 ${EXPECTED_SKILLS}；若 mobile-score 尚在并行施工属正常）"
  fi
  if [ -d "$COMMANDS_ROOT" ]; then
    C=$(ls "$COMMANDS_ROOT"/*.md 2>/dev/null | wc -l | tr -d ' ')
    note "✅ ZCode 命令：${COMMANDS_ROOT}（$C 个，期望 6）→ /mobile:init 等"
  else
    note "❌ ZCode 命令目录不存在：${COMMANDS_ROOT}（修复：bash $SCRIPT_DIR/install.sh --harness zcode）"
  fi
  if [ -d "$AGENTS_DIR" ]; then
    A=$(ls "$AGENTS_DIR"/mobile-*.md 2>/dev/null | wc -l | tr -d ' ')
    note "✅ ZCode 子Agent：${AGENTS_DIR}（$A 个，期望 ${EXPECTED_AGENTS}）"
  else
    note "⚠️  ZCode 子Agent 目录不存在：${AGENTS_DIR}（修复：install.sh --harness zcode）"
  fi
  HP="$(count_gam_hooks "$ZCODE_CONFIG")"
  HP_ENABLED="${HP%% *}"; HP_N="${HP##* }"
  if [ -f "$ZCODE_CONFIG" ] && [ "$HP_ENABLED" = "true" ] && [ "$HP_N" -gt 0 ] 2>/dev/null; then
    note "✅ 钩子：${ZCODE_CONFIG}（enabled=${HP_ENABLED}，gam: 条目 $HP_N 个；未装钩子属正常，--with-hooks 可装）"
  elif [ -f "$ZCODE_CONFIG" ]; then
    note "⚠️  钩子：${ZCODE_CONFIG}（enabled=${HP_ENABLED}，gam: 条目 $HP_N 个；默认不装钩子，如需：install.sh --with-hooks）"
  else
    note "⚠️  钩子配置不存在：${ZCODE_CONFIG}（默认不装钩子；如需：install.sh --with-hooks）"
  fi
  if [ -d "$GAM_HOOKS_DIR" ]; then
    note "✅ 钩子脚本目录：$GAM_HOOKS_DIR"
  else
    note "⚠️  钩子脚本目录不存在：${GAM_HOOKS_DIR}（默认不装钩子）"
  fi
fi
if [ "$HC" = "1" ]; then
  N="$(mobile_skill_count "$CODEX_SKILLS_ROOT")"
  if [ "$N" = "$EXPECTED_SKILLS" ]; then
    note "✅ Codex 技能：${CODEX_SKILLS_ROOT}（mobile-* 共 $N 个，期望 ${EXPECTED_SKILLS}；与 ZCode 共用同一目录）"
  else
    note "⚠️  Codex 技能：${CODEX_SKILLS_ROOT}（mobile-* 共 $N 个，期望 ${EXPECTED_SKILLS}；修复：install.sh --harness codex）"
  fi
  if [ -d "$PROMPTS_DIR" ]; then
    P=$(ls "$PROMPTS_DIR"/mobile-*.md 2>/dev/null | wc -l | tr -d ' ')
    note "✅ Codex 提示词：${PROMPTS_DIR}（$P 个，期望 6）（官方已弃用的机制，入口以技能为准）"
  else
    note "⚠️  Codex 提示词目录不存在：${PROMPTS_DIR}（修复：install.sh --harness codex）"
  fi
  if [ -d "$CODEX_AGENTS_DIR" ]; then
    A=$(ls "$CODEX_AGENTS_DIR"/mobile-*.toml 2>/dev/null | wc -l | tr -d ' ')
    BAD_AGENTS=""
    for tf in "$CODEX_AGENTS_DIR"/mobile-*.toml; do
      [ -f "$tf" ] || continue
      if ! "$PYTHON_BIN" - "$tf" <<'PYEOF' >/dev/null 2>&1; then
import sys
from pathlib import Path
p = Path(sys.argv[1])
text = p.read_text(encoding="utf-8")
required = ("name", "description", "developer_instructions", "sandbox_mode")
try:
    import tomllib  # Python 3.11+：能导入就真解析
except ModuleNotFoundError:
    tomllib = None
if tomllib is not None:
    try:
        data = tomllib.loads(text)
    except Exception:
        sys.exit(1)
    ok = all(isinstance(data.get(k), str) and data.get(k) for k in required)
    ok = ok and data.get("sandbox_mode") == "read-only"
    sys.exit(0 if ok else 1)
# Python 3.9 无 tomllib：按四行做文本检查
ok = True
for k in required:
    if k == "sandbox_mode":
        ok = ok and ('sandbox_mode = "read-only"' in text)
    else:
        ok = ok and any(ln.strip().startswith(k + " = ") for ln in text.splitlines())
sys.exit(0 if ok else 1)
PYEOF
        BAD_AGENTS="$BAD_AGENTS $(basename "$tf")"
      fi
    done
    if [ "$A" = "$EXPECTED_CODEX_AGENTS" ] && [ -z "$BAD_AGENTS" ]; then
      note "✅ Codex 子Agent：${CODEX_AGENTS_DIR}（$A 个，期望 ${EXPECTED_CODEX_AGENTS}；只读沙箱）"
    else
      note "❌ Codex 子Agent：${CODEX_AGENTS_DIR}（$A 个，期望 ${EXPECTED_CODEX_AGENTS}；问题文件:${BAD_AGENTS:- 无}；修复：重跑 install.sh --harness codex）"
    fi
  else
    note "⚠️  Codex 子Agent 目录不存在：${CODEX_AGENTS_DIR}（修复：install.sh --harness codex）"
  fi
  if [ -f "$AGENTS_MD" ] && grep -q "$SNIPPET_START" "$AGENTS_MD"; then
    note "✅ Codex AGENTS 片段：${AGENTS_MD}（google-agent-mode 片段存在）"
  else
    note "⚠️  Codex AGENTS 片段缺失：${AGENTS_MD}（修复：install.sh --harness codex）"
  fi
  if [ -f "$(dirname "$AGENTS_MD")/AGENTS.override.md" ]; then
    note "⚠️  Codex 同目录存在 AGENTS.override.md：Codex 只读 override，本套件的 AGENTS.md 片段不会生效"
  fi
  CODEX_C="$(count_codex_gam_hooks "$CODEX_HOOKS_JSON")"
  if [ "$CODEX_C" = "2" ]; then
    note "✅ Codex 钩子：${CODEX_HOOKS_JSON}（gam: 条目 2 个；需在 Codex 里 /hooks 手工信任后才运行）"
  elif [ "$CODEX_C" = "-" ]; then
    note "⚠️  Codex 钩子配置不存在：${CODEX_HOOKS_JSON}（默认不装；如需：install.sh --harness codex --with-hooks）"
  else
    note "⚠️  Codex 钩子：${CODEX_HOOKS_JSON}（gam: 条目 ${CODEX_C} 个，期望 2；修复：重跑 install.sh --harness codex --with-hooks）"
  fi
  if [ -f "$CODEX_CONFIG_TOML" ] && [ -n "$( "$PYTHON_BIN" - "$CODEX_CONFIG_TOML" <<'PYEOF'
import sys
from pathlib import Path
try:
    lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
except OSError:
    sys.exit(0)
table = ""
for raw in lines:
    line = raw.strip()
    if line.startswith("[") and line.endswith("]") and not line.startswith("[["):
        table = line[1:-1].strip()
        continue
    if not line or line.startswith("#"):
        continue
    if table != "features":
        continue
    key, sep, val = line.partition("=")
    if not sep:
        continue
    key = key.strip().strip('"').strip("'").lower()
    val = val.strip().strip('"').strip("'").lower()
    if key in ("hooks", "codex_hooks") and val == "false":
        print("HOOKS_DISABLED")
        sys.exit(0)
PYEOF
)" ]; then
    note "⚠️  config.toml 里 [features] hooks = false：Codex 钩子不会运行。安装器不改 config.toml，需要你手工处理"
  fi
fi
if [ -f "$ROOT/adapters/google-agent-mode/.zcode-plugin/plugin.json" ] && [ -f "$ROOT/adapters/marketplace.json" ]; then
  note "✅ 本地插件包：$ROOT/adapters/google-agent-mode + marketplace.json（界面安装见 install.sh 输出）"
else
  note "⚠️  插件包未生成（install.sh 默认会 build；或用 --no-plugin 跳过）"
fi
if [ -f "$ROOT/adapters/google-agent-mode-codex/.codex-plugin/plugin.json" ] && [ -f "$ROOT/.agents/plugins/marketplace.json" ]; then
  note "✅ Codex 插件包：adapters/google-agent-mode-codex/.codex-plugin/plugin.json + .agents/plugins/marketplace.json"
else
  note "⚠️  Codex 插件包未生成（install.sh 默认会 build；或用 --no-plugin 跳过）"
fi

# 漂移校验
if [ "$SCOPE" = "project" ]; then
  VERIFY_ARGS="--scope project --project $PROJECT_DIR"
else
  VERIFY_ARGS=""
fi
"$PYTHON_BIN" "$SCRIPT_DIR/gam_sync.py" verify --root "$ROOT" $VERIFY_ARGS > "${TMPDIR:-/tmp}/gam-doctor-verify.$$" 2>&1
VERIFY_RC=$?
if [ "$JSON" != "1" ]; then
  cat "${TMPDIR:-/tmp}/gam-doctor-verify.$$"
fi
rm -f "${TMPDIR:-/tmp}/gam-doctor-verify.$$"
if [ "$VERIFY_RC" = "0" ]; then
  note "✅ 漂移校验：已安装副本与 kit 一致"
else
  note "❌ 漂移校验：gam_sync verify 退出码 ${VERIFY_RC}（修复：重跑 install.sh 刷新）"
fi

# ---- 工具链体检 ----------------------------------------------------------------
note "== 工具链体检"
tool_ok()   { note "✅ $*"; }
tool_warn() { note "⚠️  $*"; }
tool_bad()  { note "❌ $*"; }

have() { command -v "$1" >/dev/null 2>&1; }

# 通用
if have python3; then tool_ok "python3：$(command -v python3)"; else tool_bad "python3 未安装（修复：xcode-select 或 brew install python3）"; fi
if have git; then tool_ok "git：$(git --version 2>/dev/null)"; else tool_bad "git 未安装（修复：xcode-select --install）"; fi

# iOS
if have xcodebuild; then
  XV="$(xcodebuild -version 2>/dev/null | head -1)"
  tool_ok "iOS xcodebuild：${XV:-可用}"
  BOOTED=0
  if have xcrun; then
    BOOTED="$(xcrun simctl list devices booted 2>/dev/null | grep -c '(Booted)' | tr -d ' ')"
    [ -n "$BOOTED" ] || BOOTED=0
  fi
  if [ "$BOOTED" -gt 0 ] 2>/dev/null; then
    tool_ok "iOS 模拟器：booted $BOOTED 台"
  else
    tool_warn "iOS 模拟器：无 booted 设备（修复：打开 Simulator 或 xcrun simctl boot <设备>）"
  fi
else
  tool_bad "iOS xcodebuild 不可用（修复：从 App Store 安装 Xcode 并 xcode-select -s）"
fi

# Android
ADB_PATH="$(command -v adb 2>/dev/null || true)"
[ -z "$ADB_PATH" ] && [ -n "${ANDROID_HOME:-}" ] && [ -x "$ANDROID_HOME/platform-tools/adb" ] && ADB_PATH="$ANDROID_HOME/platform-tools/adb"
[ -z "$ADB_PATH" ] && [ -x "$HOME/Library/Android/sdk/platform-tools/adb" ] && ADB_PATH="$HOME/Library/Android/sdk/platform-tools/adb"
if [ -n "$ADB_PATH" ]; then
  tool_ok "Android adb：$ADB_PATH"
else
  tool_bad "Android adb 不在 PATH（修复：安装 Android Studio，把 platform-tools 加入 PATH 或设置 ANDROID_HOME）"
fi
SDK_DIR="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
if [ -d "$SDK_DIR" ]; then
  tool_ok "Android SDK 目录：$SDK_DIR"
else
  tool_warn "Android SDK 目录未找到：${SDK_DIR}（修复：设置 ANDROID_HOME 指向 SDK）"
fi
if java -version >/dev/null 2>&1; then
  tool_ok "java：$(java -version 2>&1 | head -1)"
else
  tool_bad "java 不可用（修复：brew install --cask temurin 或 Android Studio 自带 JDK）"
fi

# HarmonyOS
HDC_PATH="$(command -v hdc 2>/dev/null || true)"
[ -z "$HDC_PATH" ] && [ -x "/Applications/DevEco-Studio.app/Contents/sdk/default/openharmony/toolchains/hdc" ] && \
  HDC_PATH="/Applications/DevEco-Studio.app/Contents/sdk/default/openharmony/toolchains/hdc"
if [ -n "$HDC_PATH" ]; then
  tool_ok "HarmonyOS hdc：$HDC_PATH"
else
  tool_warn "HarmonyOS hdc 不可用（修复：安装 DevEco-Studio 并把 toolchains 加入 PATH）"
fi
if have hvigorw; then
  tool_ok "HarmonyOS hvigorw：$(command -v hvigorw)"
else
  tool_warn "HarmonyOS hvigorw 不在 PATH（修复：用项目内 hvigorw，或在 DevEco Terminal 中运行）"
fi
if have ohpm; then
  tool_ok "HarmonyOS ohpm：$(command -v ohpm)"
else
  tool_warn "HarmonyOS ohpm 不在 PATH（修复：DevEco-Studio → Settings → Build 执行 ohpm 安装）"
fi

# H5
if have node; then tool_ok "H5 node：$(node --version 2>/dev/null)（$(command -v node)）"; else tool_bad "H5 node 未安装（修复：brew install node 或 nvm）"; fi
if have npm; then tool_ok "H5 npm：$(npm --version 2>/dev/null)"; else tool_bad "H5 npm 未安装（随 node 一起安装）"; fi

# ---- --verify 功能冒烟 --------------------------------------------------------
SMOKE_RC=0
if [ "$VERIFY" = "1" ]; then
  note "== 功能冒烟（--verify）"
  FIXTURE="$ROOT/fixtures/h5-clean"
  GATE="$SKILLS_ROOT/mobile-guard/scripts/gate"
  CTX="$SKILLS_ROOT/mobile-context/scripts/gam_ctx.py"
  if [ ! -d "$FIXTURE" ]; then
    note "❌ 冒烟夹具缺失：$FIXTURE"
    SMOKE_RC=1
  fi
  if { [ "$HZ" = "1" ] || [ "$HC" = "1" ]; } && [ "$SMOKE_RC" = "0" ]; then
    if [ ! -x "$GATE" ]; then
      note "❌ 已安装的 gate 不存在：${GATE}（先 install.sh）"
      SMOKE_RC=1
    else
      # 冒烟前记录夹具是否已有 .agent（gate 会写运行报告），冒烟后恢复原样
      HAD_AGENT_DIR=0
      [ -d "$FIXTURE/.agent" ] && HAD_AGENT_DIR=1
      DETECT_OUT="$("$GATE" detect --project "$FIXTURE" --json 2>&1)"; DETECT_RC=$?
      echo "$DETECT_OUT" | head -12
      if [ "$DETECT_RC" != "0" ] || ! printf '%s' "$DETECT_OUT" | grep -q '"platform": "h5"'; then
        note "❌ gate detect --json 未识别 h5（exit=${DETECT_RC}）"; SMOKE_RC=1
      else
        note "✅ gate detect --json：platform=h5"
      fi
      RUN_OUT="$("$GATE" run --project "$FIXTURE" --level fast --json 2>&1)"; RUN_RC=$?
      if [ "$RUN_RC" != "0" ] || printf '%s' "$RUN_OUT" | grep -q '"status": "FAIL"'; then
        note "❌ gate run --level fast 未通过（exit=${RUN_RC}）"; SMOKE_RC=1
        printf '%s\n' "$RUN_OUT" | head -20
      else
        note "✅ gate run --level fast：exit 0，无 FAIL"
      fi
      PROTECT_OUT="$("$GATE" protect check --path "$SKILLS_ROOT/mobile-guard/gate.config.json" 2>&1)"; PROTECT_RC=$?
      if [ "$PROTECT_RC" = "1" ] && printf '%s' "$PROTECT_OUT" | grep -q "PROTECTED"; then
        note "✅ gate protect check：受保护配置正确报 PROTECTED（exit 1）"
      else
        note "❌ gate protect check 期望 exit 1 + PROTECTED，实得 exit=${PROTECT_RC}：${PROTECT_OUT}"; SMOKE_RC=1
      fi
    fi
    if [ -f "$CTX" ]; then
      CTX_OUT="$(python3 -I "$CTX" check --project "$FIXTURE" 2>&1)"; CTX_RC=$?
      if [ "$CTX_RC" = "1" ] && printf '%s\n' "$CTX_OUT" | grep -q "不齐全" && \
         printf '%s\n' "$CTX_OUT" | grep -q "AGENTS.md：缺失"; then
        note "✅ gam_ctx check：对无记忆三件套的干净夹具正确报不齐全（exit 1，4 项缺失）"
      else
        note "❌ gam_ctx check 行为不符期望（exit=${CTX_RC}，期望 exit 1 且列出缺失）"; SMOKE_RC=1
      fi
    else
      note "❌ 已安装的 gam_ctx.py 不存在：$CTX"
      SMOKE_RC=1
    fi
    # 清理冒烟在夹具中产生的 .agent（夹具目录只读约定；冒烟前已存在则不动）
    if [ "${HAD_AGENT_DIR:-0}" != "1" ] && [ -d "$FIXTURE/.agent" ]; then
      rm -rf "$FIXTURE/.agent"
    fi
  fi
fi

# ---- 汇总 / JSON 输出 ---------------------------------------------------------
CODEX_GAM_JSON="-1"   # 无法解析（不存在 / err / 未检查）时为 -1
case "${CODEX_C:-}" in
  ""|-|err) CODEX_GAM_JSON="-1" ;;
  *) CODEX_GAM_JSON="$CODEX_C" ;;
esac
if [ "$JSON" = "1" ]; then
  "$PYTHON_BIN" - "$ROOT" "$SCOPE" "$VERIFY_RC" "$SMOKE_RC" "${HP_ENABLED:-na}" "${HP_N:-0}" "$CODEX_GAM_JSON" <<'PYEOF'
import json, sys
root, scope, verify_rc, smoke_rc = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
out = {
    "root": root,
    "scope": scope,
    "hooks": {"enabled": sys.argv[5], "gam_entries": int(sys.argv[6])},
    "codex_hooks": {"gam_entries": int(sys.argv[7])},
    "drift_verify_exit": verify_rc,
    "smoke_exit": smoke_rc,
    "ok": verify_rc == 0 and smoke_rc == 0,
}
print(json.dumps(out, ensure_ascii=False, indent=2))
PYEOF
fi

if [ "$VERIFY_RC" != "0" ] || [ "$SMOKE_RC" != "0" ]; then
  exit "$EXIT_FAIL"
fi
exit "$EXIT_OK"
