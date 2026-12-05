#!/usr/bin/env bash
# install.sh — Google Agent Mode 一键接入（ZCode + Codex）
# 用法与行为边界见 scripts/README.md。退出码：0 成功 / 1 失败 / 2 用法错误。
# Codex 对应关系（官方口径）：
#   技能：用户级 $HOME/.agents/skills（Codex 官方文档的用户级技能位置，与 ZCode 散装共用一份）；
#         项目级 <项目>/.agents/skills/。
#   提示词：~/.codex/prompts/mobile-*.md（项目级 <项目>/.codex/prompts/；官方已弃用的机制，入口以技能为准）。
#   子Agent：~/.codex/agents/<name>.toml（项目级 <项目>/.codex/agents/）。
#   钩子：~/.codex/hooks.json（项目级 <项目>/.codex/hooks.json）；布局没有 events 层也没有 enabled，
#         钩子默认开启，但非托管钩子必须由用户在 Codex 命令行里 /hooks 逐条信任后才运行；
#         安装器不代做，也不使用任何 bypass 参数。
set -u
umask 022

EXIT_OK=0; EXIT_FAIL=1; EXIT_USAGE=2
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

usage() {
  cat <<'EOF'
用法：install.sh [--harness zcode,codex|all] [--scope user|project] [--project DIR]
                 [--with-hooks] [--with-git-hooks] [--link] [--no-plugin]
                 [--force] [--dry-run] [--yes]
退出码：0 成功 / 1 失败 / 2 用法错误
EOF
}

die() { echo "错误：$*" >&2; exit "$EXIT_FAIL"; }
warn() { echo "WARN $*" >&2; }
info() { echo "$*"; }
usage_exit() { echo "参数错误：$*" >&2; usage; exit "$EXIT_USAGE"; }

# ---- 参数解析 ---------------------------------------------------------------
HARNESS_ARG="all"; SCOPE="user"; PROJECT_ARG=""; WITH_HOOKS=0; WITH_GIT_HOOKS=0
LINK=0; NO_PLUGIN=0; FORCE=0; DRY=0; YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --harness) [ $# -ge 2 ] || usage_exit "--harness 需要值"; HARNESS_ARG="$2"; shift 2 ;;
    --scope)   [ $# -ge 2 ] || usage_exit "--scope 需要值"; SCOPE="$2"; shift 2 ;;
    --project) [ $# -ge 2 ] || usage_exit "--project 需要值"; PROJECT_ARG="$2"; shift 2 ;;
    --with-hooks) WITH_HOOKS=1; shift ;;
    --with-git-hooks) WITH_GIT_HOOKS=1; shift ;;
    --link) LINK=1; shift ;;
    --no-plugin) NO_PLUGIN=1; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --yes) YES=1; shift ;;
    -h|--help) usage; exit "$EXIT_OK" ;;
    *) usage_exit "未知参数 $1" ;;
  esac
done

case "$HARNESS_ARG" in
  all) HARNESS_ZCODE=1; HARNESS_CODEX=1 ;;
  zcode) HARNESS_ZCODE=1; HARNESS_CODEX=0 ;;
  codex) HARNESS_ZCODE=0; HARNESS_CODEX=1 ;;
  zcode,codex|codex,zcode) HARNESS_ZCODE=1; HARNESS_CODEX=1 ;;
  *) usage_exit "未知 --harness：${HARNESS_ARG}（可选 zcode / codex / zcode,codex / all）" ;;
esac
[ "$SCOPE" = "user" ] || [ "$SCOPE" = "project" ] || usage_exit "--scope 只能是 user|project"
[ -n "$PROJECT_ARG" ] && SCOPE="project"

# ---- ROOT 与 python3 --------------------------------------------------------
ROOT="${GAM_ROOT:-$SCRIPT_DIR/..}"
ROOT="$(cd "$ROOT" && pwd)"
PYTHON_BIN="$(command -v python3 2>/dev/null || true)"
[ -x "${PYTHON_BIN:-/nonexistent}" ] || die "未找到 python3：同步与钩子配置合并均依赖 python3，请先安装 Python 3.9+ 再运行。"
if [ "$SCOPE" = "user" ]; then
  [ -n "${HOME:-}" ] && [ -d "${HOME:-/nonexistent}" ] || die "HOME 未设置或不是目录：拒绝安装（scope=user 的目标路径全部由 HOME 推导）。"
fi
[ -f "$ROOT/kit/manifest.json" ] || die "找不到清单 $ROOT/kit/manifest.json（可用环境变量 GAM_ROOT 指定套件根目录）"

TS="$(date +%Y%m%d-%H%M%S)"
TMP_FILES="$(mktemp "${TMPDIR:-/tmp}/gam-files.XXXXXX")"
trap 'rm -f "$TMP_FILES"' EXIT
: > "$TMP_FILES"

KIT="$ROOT/kit"
MANIFEST_JSON="$ROOT/kit/manifest.json"
KIT_SKILLS="$KIT/skills"
KIT_COMMANDS="$ROOT/$( "$PYTHON_BIN" -c 'import json,sys;print(json.load(open(sys.argv[1]))["commands_dir"])' "$MANIFEST_JSON" )"
KIT_AGENTS="$ROOT/$( "$PYTHON_BIN" -c 'import json,sys;print(json.load(open(sys.argv[1]))["agents_zcode_dir"])' "$MANIFEST_JSON" )"
KIT_HOOKS="$ROOT/$( "$PYTHON_BIN" -c 'import json,sys;print(json.load(open(sys.argv[1]))["hooks_dir"])' "$MANIFEST_JSON" )"
SNIPPET="$ROOT/adapters/codex/AGENTS.snippet.md"
VERSION="$( "$PYTHON_BIN" -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$MANIFEST_JSON" )"
SKILLS_LIST="$( "$PYTHON_BIN" -c 'import json,sys;print("\n".join(json.load(open(sys.argv[1]))["skills"]))' "$MANIFEST_JSON" )"

# ---- 目标表 -----------------------------------------------------------------
if [ "$SCOPE" = "user" ]; then
  SKILLS_ROOT="$HOME/.agents/skills"
  # Codex 官方文档：用户级技能位置是 $HOME/.agents/skills，与 ZCode 共用一份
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
  STATE_FILE="$HOME/.agents/gam-install.json"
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
  STATE_FILE="$PROJECT_DIR/.agents/gam-install.json"
fi
GIT_PROJECT_DIR="$(cd "${PROJECT_ARG:-$PWD}" && pwd)"
GATE_TARGET="$SKILLS_ROOT/mobile-guard/scripts/gate"

echo "== Google Agent Mode 安装 root=$ROOT scope=$SCOPE harness=zcode:$HARNESS_ZCODE,codex:$HARNESS_CODEX link=$LINK dry_run=$DRY"

# ---- 1) build 插件包 --------------------------------------------------------
if [ "$NO_PLUGIN" = "1" ]; then
  info "SKIP build（--no-plugin）"
else
  "$PYTHON_BIN" "$SCRIPT_DIR/gam_sync.py" build --root "$ROOT" || die "插件包构建失败"
fi

# ---- 预检：钩子前提（在任何写入前失败，dry-run 也执行） ----------------------
if [ "$WITH_HOOKS" = "1" ]; then
  [ -d "$KIT_HOOKS/scripts" ] || die "缺少钩子脚本目录 $KIT_HOOKS/scripts"
  [ -d "$KIT_SKILLS/mobile-guard" ] || die "--with-hooks 需要 kit 技能 mobile-guard（{{GATE}} 依赖）"
  if [ "$HARNESS_ZCODE" = "1" ]; then
    [ -f "$KIT_HOOKS/zcode.hooks.json" ] || die "--with-hooks 需要 $KIT_HOOKS/zcode.hooks.json（kit/hooks 可能仍在并行施工）"
  fi
  if [ "$HARNESS_CODEX" = "1" ]; then
    [ -f "$KIT_HOOKS/codex.hooks.json" ] || die "--with-hooks 需要 $KIT_HOOKS/codex.hooks.json（kit/hooks 可能仍在并行施工）"
    if [ -f "$CODEX_HOOKS_JSON" ]; then
      # 已存在的 hooks.json 必须是合法 JSON 对象，否则无法安全合并，安装器不会覆盖它
      "$PYTHON_BIN" - "$CODEX_HOOKS_JSON" <<'PYEOF' >/dev/null 2>&1 || \
        die "$CODEX_HOOKS_JSON 不是合法的 JSON 对象（无法安全合并，安装器不会覆盖它）"
import json, sys
from pathlib import Path
try:
    v = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except ValueError:
    sys.exit(1)
if not isinstance(v, dict):
    sys.exit(1)
PYEOF
    fi
  fi
fi
if [ "$WITH_GIT_HOOKS" = "1" ]; then
  [ -d "$KIT_HOOKS/git" ] || die "--with-git-hooks 需要 $KIT_HOOKS/git/（kit/hooks 可能仍在并行施工）"
  git -C "$GIT_PROJECT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 || \
    die "--with-git-hooks：$GIT_PROJECT_DIR 不是 git 仓库"
fi

# ---- 冲突检测（外来同名技能） ------------------------------------------------
is_ours_skill() { # $1=候选路径：指向 ROOT 内的软链，或含 .gam-source 的目录 → 我们装的
  local d="$1" res
  if [ -L "$d" ]; then
    res="$(readlink -f "$d" 2>/dev/null || true)"
    case "$res" in "$ROOT"/*) return 0 ;; *) return 1 ;; esac
  fi
  [ -d "$d" ] || return 1
  [ -f "$d/.gam-source" ] && return 0
  return 1
}

CONFLICTS=""
check_skill_conflicts() { # $1=skills_root $2=标签
  local root="$1" label="$2" s dst
  for s in $SKILLS_LIST; do
    dst="$root/$s"
    if [ -e "$dst" ] && ! is_ours_skill "$dst"; then
      CONFLICTS="$CONFLICTS  [$label] ${dst}（存在且无 .gam-source，视为外来同名技能）\n"
    fi
  done
}
if [ "$HARNESS_ZCODE" = "1" ] || [ "$HARNESS_CODEX" = "1" ]; then
  check_skill_conflicts "$SKILLS_ROOT" "主技能根"
fi

# ---- 文件级冲突检查（命令 / 子Agent / Codex 子Agent / Codex 提示词 / 钩子目录，发生在任何写入之前） ----
# 自标识：命令/提示词/Codex 子Agent TOML = 末个非空行含 google-agent-mode:managed；子Agent = frontmatter name 为我们的名字。
last_nonempty_line() { awk 'NF{line=$0} END{print line}' "$1" 2>/dev/null; }
is_our_marked_file() { # $1=目标文件（命令/提示词：末个非空行含 google-agent-mode:managed）
  local f="$1" last
  [ -f "$f" ] || return 1
  last="$(last_nonempty_line "$f")"
  case "$last" in *google-agent-mode:managed*) return 0 ;; *) return 1 ;; esac
}
is_our_agent_copy() { # $1=目标文件 $2=kit 源：逐字节一致才算我们装的
  # （frontmatter name 可被外来同名文件伪造，不作为身份依据；仅用于展示）
  local dst="$1" src="$2"
  [ -f "$dst" ] && [ -f "$src" ] && cmp -s "$dst" "$src"
}
FILE_CONFLICTS=""
check_file_conflict() { # $1=dst $2=标签
  [ -e "$1" ] || return 0
  is_our_marked_file "$1" && return 0
  FILE_CONFLICTS="$FILE_CONFLICTS  [$2] $1（存在且不含我们的标记，视为外来同名文件）\n"
}
if [ "$HARNESS_ZCODE" = "1" ] && [ -d "$KIT_COMMANDS" ]; then
  for md in "$KIT_COMMANDS"/*.md; do
    [ -e "$md" ] || continue
    check_file_conflict "$COMMANDS_ROOT/$(basename "$md")" "ZCode 命令"
  done
fi
if [ "$HARNESS_ZCODE" = "1" ] && [ -d "$KIT_AGENTS" ]; then
  for md in "$KIT_AGENTS"/*.md; do
    [ -e "$md" ] || continue
    dst="$AGENTS_DIR/$(basename "$md")"
    [ -e "$dst" ] || continue
    is_our_agent_copy "$dst" "$md" || FILE_CONFLICTS="$FILE_CONFLICTS  [ZCode 子Agent] ${dst}（存在且与 kit 源不一致，视为外来/已改动文件）\n"
  done
fi
if [ "$HARNESS_CODEX" = "1" ] && [ -d "$KIT_AGENTS" ]; then
  for md in "$KIT_AGENTS"/*.md; do
    [ -e "$md" ] || continue
    check_file_conflict "$CODEX_AGENTS_DIR/$(basename "${md%.md}").toml" "Codex 子Agent"
  done
fi
if [ "$HARNESS_CODEX" = "1" ] && [ -d "$KIT_COMMANDS" ]; then
  for md in "$KIT_COMMANDS"/*.md; do
    [ -e "$md" ] || continue
    check_file_conflict "$PROMPTS_DIR/mobile-$(basename "$md")" "Codex 提示词"
  done
fi
if [ "$WITH_HOOKS" = "1" ] && [ -d "$GAM_HOOKS_DIR" ] && [ ! -f "$GAM_HOOKS_DIR/.gam-source" ]; then
  FILE_CONFLICTS="$FILE_CONFLICTS  [钩子目录] ${GAM_HOOKS_DIR}（存在且无 .gam-source，视为外来同名目录）\n"
fi

if { [ -n "$CONFLICTS" ] || [ -n "$FILE_CONFLICTS" ]; } && [ "$FORCE" != "1" ]; then
  echo "检测到外来同名技能/文件，已中止安装、未写入任何文件（处理办法：加 --force 会先把外来项改名为 <名称>.bak-${TS}）：" >&2
  printf "%b" "$CONFLICTS" >&2
  printf "%b" "$FILE_CONFLICTS" >&2
  exit "$EXIT_FAIL"
fi

# ---- 确认 -------------------------------------------------------------------
if [ "$YES" != "1" ] && [ "$DRY" != "1" ] && [ -t 0 ]; then
  printf "继续安装？[y/N] "
  read -r ans
  case "$ans" in y|Y|yes|YES) ;; *) die "用户取消安装" ;; esac
fi

# ---- 动作函数 ----------------------------------------------------------------
record() { [ "$DRY" = "1" ] || printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$TMP_FILES"; }
do_mkdir() { [ "$DRY" = "1" ] || { mkdir -p "$1" || die "无法创建目录 $1（检查 HOME/权限）"; }; }
do_cp_file() {
  if [ "$DRY" = "1" ]; then info "COPY $1 -> $2"; else
    mkdir -p "$(dirname "$2")" || die "无法创建目录 $(dirname "$2")"
    cp -p "$1" "$2" || die "复制失败：$1 -> $2"
    info "COPY $1 -> $2"
  fi
}
do_cp_dir_fresh() { # $1=src $2=dst 目录：已存在且是我们装的则先删除再复制（幂等刷新）
  if [ "$DRY" = "1" ]; then info "COPY $1/ -> $2/"; else
    if [ -e "$2" ] && ! [ -L "$2" ]; then rm -rf "$2"; fi
    cp -R "$1" "$2" || die "复制失败：$1 -> $2"
    info "COPY $1/ -> $2/"
  fi
}
do_link_skill() { # $1=src $2=dst：软链 + 旁边写 .gam-source（软链目标是只读的 kit）
  if [ "$DRY" = "1" ]; then info "LINK $1 -> $2"; info "WRITE marker $2.gam-source"; else
    mkdir -p "$(dirname "$2")"
    if [ -d "$2" ] && [ ! -L "$2" ]; then rm -rf "$2"; fi
    [ -e "$2" ] || ln -s "$1" "$2"
    printf 'source=%s\nversion=%s\ninstalled_at=%s\nmode=link\n' "$1" "$VERSION" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$2.gam-source"
    info "LINK $1 -> $2"
  fi
}
write_marker() { # $1=marker路径 $2=kit源
  if [ "$DRY" = "1" ]; then info "WRITE marker $1"; else
    printf 'source=%s\nversion=%s\ninstalled_at=%s\n' "$2" "$VERSION" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$1"
    info "WRITE marker $1"
  fi
}
force_rename() {
  if [ "$DRY" = "1" ]; then info "RENAME $1 -> $1.bak-$TS"; else
    mv "$1" "$1.bak-$TS"; info "RENAME $1 -> $1.bak-${TS}（--force 保留外来目录为备份）"
  fi
}

resolve_conflicts() { # $1=skills_root
  local root="$1" s dst
  for s in $SKILLS_LIST; do
    dst="$root/$s"
    if [ -e "$dst" ] && ! is_ours_skill "$dst"; then
      [ "$FORCE" = "1" ] || die "存在冲突且未加 --force：$dst"
      force_rename "$dst"
    fi
  done
}
resolve_file_conflicts() { # --force 时把外来同名文件/钩子目录改名为 <名称>.bak-<TS>
  local dst
  if [ "$HARNESS_ZCODE" = "1" ] && [ -d "$KIT_COMMANDS" ]; then
    for md in "$KIT_COMMANDS"/*.md; do
      [ -e "$md" ] || continue
      dst="$COMMANDS_ROOT/$(basename "$md")"
      if [ -e "$dst" ] && ! is_our_marked_file "$dst"; then force_rename "$dst"; fi
    done
  fi
  if [ "$HARNESS_ZCODE" = "1" ] && [ -d "$KIT_AGENTS" ]; then
    for md in "$KIT_AGENTS"/*.md; do
      [ -e "$md" ] || continue
      dst="$AGENTS_DIR/$(basename "$md")"
      if [ -e "$dst" ] && ! is_our_agent_copy "$dst" "$md"; then force_rename "$dst"; fi
    done
  fi
  if [ "$HARNESS_CODEX" = "1" ] && [ -d "$KIT_AGENTS" ]; then
    for md in "$KIT_AGENTS"/*.md; do
      [ -e "$md" ] || continue
      dst="$CODEX_AGENTS_DIR/$(basename "${md%.md}").toml"
      if [ -e "$dst" ] && ! is_our_marked_file "$dst"; then force_rename "$dst"; fi
    done
  fi
  if [ "$HARNESS_CODEX" = "1" ] && [ -d "$KIT_COMMANDS" ]; then
    for md in "$KIT_COMMANDS"/*.md; do
      [ -e "$md" ] || continue
      dst="$PROMPTS_DIR/mobile-$(basename "$md")"
      if [ -e "$dst" ] && ! is_our_marked_file "$dst"; then force_rename "$dst"; fi
    done
  fi
  if [ "$WITH_HOOKS" = "1" ] && [ -d "$GAM_HOOKS_DIR" ] && [ ! -f "$GAM_HOOKS_DIR/.gam-source" ]; then
    force_rename "$GAM_HOOKS_DIR"
  fi
}

# ---- 2) 冲突处理 ------------------------------------------------------------
if [ "$HARNESS_ZCODE" = "1" ] || [ "$HARNESS_CODEX" = "1" ]; then resolve_conflicts "$SKILLS_ROOT"; fi
resolve_file_conflicts

# ---- 3) 技能（.gam-source 标记内容 = kit 源绝对路径 + 版本） ------------------
install_skills_to() { # $1=skills_root
  local root="$1" s src dst
  do_mkdir "$root"
  for s in $SKILLS_LIST; do
    src="$KIT_SKILLS/$s"; dst="$root/$s"
    if [ ! -d "$src" ]; then warn "SKIP 技能缺失（并行施工中）：$src"; continue; fi
    if [ "$LINK" = "1" ]; then
      do_link_skill "$src" "$dst"
    else
      do_cp_dir_fresh "$src" "$dst"
      write_marker "$dst/.gam-source" "$src"
    fi
    record "$dst" "$src" skill
  done
}
if [ "$HARNESS_ZCODE" = "1" ] || [ "$HARNESS_CODEX" = "1" ]; then
  install_skills_to "$SKILLS_ROOT"
fi

# ---- 4) 命令 / 子Agent（ZCode） ----------------------------------------------
if [ "$HARNESS_ZCODE" = "1" ] && [ -d "$KIT_COMMANDS" ]; then
  do_mkdir "$COMMANDS_ROOT"
  for md in "$KIT_COMMANDS"/*.md; do
    [ -e "$md" ] || continue
    dst="$COMMANDS_ROOT/$(basename "$md")"
    do_cp_file "$md" "$dst"; record "$dst" "$md" command
  done
fi
if [ "$HARNESS_ZCODE" = "1" ] && [ -d "$KIT_AGENTS" ]; then
  do_mkdir "$AGENTS_DIR"
  for md in "$KIT_AGENTS"/*.md; do
    [ -e "$md" ] || continue
    dst="$AGENTS_DIR/$(basename "$md")"
    do_cp_file "$md" "$dst"; record "$dst" "$md" agent
  done
fi

# ---- 5) Codex：提示词 / 子Agent / AGENTS 片段（技能与 ZCode 共用同一目录） ----
if [ "$HARNESS_CODEX" = "1" ] && [ -d "$KIT_COMMANDS" ] && ls "$KIT_COMMANDS"/*.md >/dev/null 2>&1; then
  if [ "$DRY" = "1" ]; then
    for md in "$KIT_COMMANDS"/*.md; do
      info "CONVERT $md -> $PROMPTS_DIR/mobile-$(basename "$md")"
    done
  else
    "$PYTHON_BIN" "$SCRIPT_DIR/gam_sync.py" codex-prompts --kit "$ROOT" --out "$PROMPTS_DIR" ${FORCE:+--force} >/dev/null || die "Codex 提示词转换失败"
    for md in "$KIT_COMMANDS"/*.md; do
      [ -e "$md" ] || continue
      dst="$PROMPTS_DIR/mobile-$(basename "$md")"
      info "CONVERT $md -> $dst"
      record "$dst" "$md" prompt
    done
  fi
fi
if [ "$HARNESS_CODEX" = "1" ] && [ -d "$KIT_AGENTS" ] && ls "$KIT_AGENTS"/*.md >/dev/null 2>&1; then
  if [ "$DRY" = "1" ]; then
    for md in "$KIT_AGENTS"/*.md; do
      [ -e "$md" ] || continue
      info "CONVERT $md -> $CODEX_AGENTS_DIR/$(basename "${md%.md}").toml"
    done
  else
    "$PYTHON_BIN" "$SCRIPT_DIR/gam_sync.py" codex-agents --kit "$ROOT" --out "$CODEX_AGENTS_DIR" ${FORCE:+--force} >/dev/null || die "Codex 子Agent转换失败"
    for md in "$KIT_AGENTS"/*.md; do
      [ -e "$md" ] || continue
      dst="$CODEX_AGENTS_DIR/$(basename "${md%.md}").toml"
      info "CONVERT $md -> $dst"
      record "$dst" "$md" codex_agent
    done
  fi
fi
AGENTS_MD_CREATED=0
if [ "$HARNESS_CODEX" = "1" ]; then
  [ -f "$SNIPPET" ] || die "缺少 AGENTS 片段源：$SNIPPET"
  if [ "$DRY" = "1" ]; then
    if [ -f "$AGENTS_MD" ]; then info "MERGE snippet $SNIPPET -> ${AGENTS_MD}（标记之间幂等替换，其余内容不动）"
    else info "WRITE snippet $SNIPPET -> ${AGENTS_MD}（新建）"; fi
  else
    MERGE_SNIPPET_OUT="$( "$PYTHON_BIN" - "$SNIPPET" "$AGENTS_MD" <<'PYEOF'
import sys
from pathlib import Path
snippet_p, target_p = Path(sys.argv[1]), Path(sys.argv[2])
snippet = snippet_p.read_text(encoding="utf-8")
start = "<!-- google-agent-mode:start -->"
end = "<!-- google-agent-mode:end -->"
if start not in snippet or end not in snippet:
    sys.exit("片段源缺少标记行")
created = not target_p.exists()
text = "" if created else target_p.read_text(encoding="utf-8")
if start in text and end in text:
    head = text.split(start, 1)[0]
    tail = text.rsplit(end, 1)[1]
    merged = head + snippet + tail
else:
    merged = (text.rstrip("\n") + "\n\n" if text.strip() else "") + snippet + "\n"
target_p.parent.mkdir(parents=True, exist_ok=True)
target_p.write_text(merged, encoding="utf-8")
print(("CREATE" if created else "MERGE") + " " + str(target_p))
PYEOF
)" || die "AGENTS 片段合并失败"
    info "$MERGE_SNIPPET_OUT"
    case "$MERGE_SNIPPET_OUT" in CREATE*) AGENTS_MD_CREATED=1 ;; esac
  fi
fi

# ---- 6) 钩子 ----------------------------------------------------------------
MERGE_PY='''import json,sys
from pathlib import Path
mode, config_p, tpl_p = sys.argv[1], sys.argv[2], sys.argv[3]
backup_p = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] else ""
cp = Path(config_p)
existed = cp.exists()
cfg = json.loads(cp.read_text(encoding="utf-8")) if existed else {}
hooks = cfg.get("hooks") if isinstance(cfg.get("hooks"), dict) else {}
events = hooks.get("events") if isinstance(hooks.get("events"), dict) else {}

def is_gam(h):
    return isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:")

def strip_gam(events):
    n, out = 0, {}
    for ev, groups in events.items():
        if not isinstance(groups, list):
            out[ev] = groups
            continue
        kept = []
        for g in groups:
            if not isinstance(g, dict) or not isinstance(g.get("hooks", []), list):
                kept.append(g)
                continue
            hs = g["hooks"]
            kept_h = [h for h in hs if not is_gam(h)]
            n += len(hs) - len(kept_h)
            if kept_h:
                g["hooks"] = kept_h
                kept.append(g)
        if kept:
            out[ev] = kept
    return out, n

events, removed = strip_gam(events)
other = sum(1 for gs in events.values() for g in gs
            if isinstance(g, dict) for h in g.get("hooks", []) if isinstance(h, dict) and not is_gam(h))
was_enabled = hooks.get("enabled")
if mode == "install":
    tpl = json.loads(Path(tpl_p).read_text(encoding="utf-8"))
    tpl_hooks = tpl.get("hooks") if isinstance(tpl.get("hooks"), dict) else tpl
    for ev, groups in (tpl_hooks.get("events") or {}).items():
        if isinstance(groups, list):
            events.setdefault(ev, []).extend(groups)
    hooks["enabled"] = True
hooks["events"] = events
cfg["hooks"] = hooks
if existed and backup_p:
    import shutil
    shutil.copy2(str(cp), backup_p)
    print("BACKUP " + backup_p)
cp.parent.mkdir(parents=True, exist_ok=True)
cp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("REMOVED_OLD " + str(removed))
print("OTHER_HOOKS " + str(other))
print("WAS_ENABLED " + json.dumps(was_enabled))
print("CREATED " + ("false" if existed else "true"))
'''

# Codex hooks.json 合并：布局没有 events 层也没有 enabled；只移除 statusMessage 以 gam:
# 开头的旧条目再加入新条目；其余键与钩子原样保留。
CODEX_MERGE_PY='''import json, shutil, sys
from pathlib import Path
mode, cfg_p, tpl_p = sys.argv[1], sys.argv[2], sys.argv[3]
backup_p = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] else ""
cp = Path(cfg_p)
existed = cp.exists()
cfg = {}
if existed:
    try:
        cfg = json.loads(cp.read_text(encoding="utf-8"))
    except ValueError as e:
        sys.exit("hooks.json 不是合法 JSON（%s），拒绝合并" % e)
    if not isinstance(cfg, dict):
        sys.exit("hooks.json 顶层不是 JSON 对象，拒绝合并")
hooks = cfg.get("hooks") if isinstance(cfg.get("hooks"), dict) else {}

def is_gam(h):
    return isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:")

removed, out = 0, {}
for ev, groups in hooks.items():
    if not isinstance(groups, list):
        out[ev] = groups
        continue
    kept = []
    for g in groups:
        if not isinstance(g, dict) or not isinstance(g.get("hooks", []), list):
            kept.append(g)
            continue
        hs = g["hooks"]
        kept_h = [h for h in hs if not is_gam(h)]
        removed += len(hs) - len(kept_h)
        if kept_h:
            g["hooks"] = kept_h
            kept.append(g)
    if kept:
        out[ev] = kept

gam = 0
if mode == "install":
    tpl = json.loads(Path(tpl_p).read_text(encoding="utf-8"))
    tpl_hooks = tpl.get("hooks") if isinstance(tpl.get("hooks"), dict) else {}
    for ev, groups in tpl_hooks.items():
        if not isinstance(groups, list):
            continue
        for g in groups:
            g = json.loads(json.dumps(g))
            out.setdefault(ev, []).append(g)
            gam += sum(1 for h in g.get("hooks", []) if is_gam(h))

other = sum(1 for gs in out.values() if isinstance(gs, list)
            for g in gs if isinstance(g, dict)
            for h in g.get("hooks", []) if isinstance(h, dict) and not is_gam(h))
if out:
    cfg["hooks"] = out
else:
    cfg.pop("hooks", None)
if existed and backup_p:
    shutil.copy2(str(cp), backup_p)
    print("BACKUP " + backup_p)
cp.parent.mkdir(parents=True, exist_ok=True)
cp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("REMOVED_OLD %d" % removed)
print("OTHER_HOOKS %d" % other)
print("CREATED %s" % ("false" if existed else "true"))
print("GAM_ENTRIES %d" % gam)
'''

HOOKS_INSTALLED=0; HOOKS_BACKUP=""; HOOKS_CREATED=0; HOOKS_GAM_COUNT=0
CODEX_HOOKS_INSTALLED=0; CODEX_HOOKS_BACKUP=""; CODEX_HOOKS_CREATED=0; CODEX_HOOKS_GAM_COUNT=0
if [ "$WITH_HOOKS" = "1" ]; then
  # ---- 6a 钩子脚本目录（两个 harness 共用 gam-hooks/scripts/） ----
  do_mkdir "$GAM_HOOKS_DIR"
  if [ "$DRY" = "1" ]; then
    info "COPY $KIT_HOOKS/scripts/ -> $GAM_HOOKS_DIR/scripts/（保留 scripts/ 子目录，配合 {{HOOKS_DIR}}/scripts/... 路径）"
  else
    mkdir -p "$GAM_HOOKS_DIR"
    if [ -d "$KIT_HOOKS/scripts" ]; then
      # 只有确认 gam-hooks 目录是我们装的（.gam-source）才整目录刷新 scripts/；
      # 外来目录已在冲突检查阶段中止或被 --force 改名备份，这里只是双保险。
      if [ -e "$GAM_HOOKS_DIR/scripts" ] && [ -f "$GAM_HOOKS_DIR/.gam-source" ]; then
        rm -rf "$GAM_HOOKS_DIR/scripts"
      fi
      cp -R "$KIT_HOOKS/scripts" "$GAM_HOOKS_DIR/scripts" || die "复制钩子脚本失败：$KIT_HOOKS/scripts -> $GAM_HOOKS_DIR/scripts"
      # 清理复制产物中的缓存文件
      find "$GAM_HOOKS_DIR/scripts" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || :
      find "$GAM_HOOKS_DIR/scripts" -name '*.pyc' -delete 2>/dev/null || :
      find "$GAM_HOOKS_DIR/scripts" -name '.DS_Store' -delete 2>/dev/null || :
      info "COPY $KIT_HOOKS/scripts/ -> $GAM_HOOKS_DIR/scripts/"
      (cd "$KIT_HOOKS/scripts" && find . -type f ! -name '*.pyc' ! -name '.DS_Store' ! -path '*/__pycache__/*' -print) |
      while IFS= read -r rel; do
        record "$GAM_HOOKS_DIR/scripts/${rel#./}" "$KIT_HOOKS/scripts/${rel#./}" hook_script
      done
    fi
    write_marker "$GAM_HOOKS_DIR/.gam-source" "$KIT_HOOKS/scripts"
  fi

  # ---- 6b ZCode：渲染 zcode.hooks.json 并合并进 ZCode config.json（仅 ZCode 时执行） ----
  if [ "$HARNESS_ZCODE" = "1" ]; then
    if [ "$DRY" = "1" ]; then
      info "MERGE hooks $KIT_HOOKS/zcode.hooks.json -> ${ZCODE_CONFIG}（先备份 <config>.bak-${TS}；enabled 置 true；只移除 statusMessage 以 gam: 开头的旧条目再加入新条目；其余键与钩子原样保留）"
    else
    HOOKS_BACKUP="$ZCODE_CONFIG.bak-$TS"
    RENDERED="$(mktemp "${TMPDIR:-/tmp}/gam-hooks.XXXXXX")"
    "$PYTHON_BIN" - "$KIT_HOOKS/zcode.hooks.json" "$RENDERED" "$PYTHON_BIN" "$GAM_HOOKS_DIR" "$GATE_TARGET" <<'PYEOF' || { rm -f "$RENDERED"; die "钩子模板占位符替换失败"; }
import json, sys
from pathlib import Path
tpl_p, out_p, pybin, hooks_dir, gate = sys.argv[1:6]
text = Path(tpl_p).read_text(encoding="utf-8")
text = text.replace("{{PYTHON}}", pybin).replace("{{GATE}}", gate).replace("{{HOOKS_DIR}}", hooks_dir)
data = json.loads(text)
data_hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else data
gam = 0
for groups in (data_hooks.get("events") or {}).values():
    for g in groups:
        for h in g.get("hooks", []):
            if str(h.get("statusMessage", "")).startswith("gam:"):
                gam += 1
Path(out_p).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("GAM_ENTRIES " + str(gam))
PYEOF
    GAM_LINE="$( "$PYTHON_BIN" -c "$MERGE_PY" install "$ZCODE_CONFIG" "$RENDERED" "$HOOKS_BACKUP" )" || { rm -f "$RENDERED"; die "钩子配置合并失败"; }
    rm -f "$RENDERED"
    GAM_ENTRIES_LINE="$(printf '%s\n' "$GAM_LINE" | sed -n 's/^GAM_ENTRIES //p')"
    HOOKS_GAM_COUNT="${GAM_ENTRIES_LINE:-0}"
    printf '%s\n' "$GAM_LINE"
    printf '%s\n' "$GAM_LINE" | grep -q 'CREATED true' && HOOKS_CREATED=1
    HOOKS_INSTALLED=1
    if printf '%s\n' "$GAM_LINE" | grep -q 'WAS_ENABLED false'; then
      echo "提醒：原配置 hooks.enabled 原为 false 且保留了其他钩子；已按规范置为 true，原样备份在 $HOOKS_BACKUP"
    fi
    fi
  fi

  # ---- 6c Codex：渲染 codex.hooks.json 并合并进 hooks.json（仅 Codex 时执行；布局无 events 层、无 enabled） ----
  if [ "$HARNESS_CODEX" = "1" ]; then
    if [ "$DRY" = "1" ]; then
      info "MERGE hooks $KIT_HOOKS/codex.hooks.json -> ${CODEX_HOOKS_JSON}（先备份 <file>.bak-${TS}；只移除 statusMessage 以 gam: 开头的旧条目再加入新条目；其余键与钩子原样保留）"
    else
      CODEX_HOOKS_BACKUP="$CODEX_HOOKS_JSON.bak-$TS"
      RENDERED="$(mktemp "${TMPDIR:-/tmp}/gam-hooks.XXXXXX")"
      "$PYTHON_BIN" - "$KIT_HOOKS/codex.hooks.json" "$RENDERED" "$PYTHON_BIN" "$GAM_HOOKS_DIR" "$GATE_TARGET" <<'PYEOF' || { rm -f "$RENDERED"; die "Codex 钩子模板占位符替换失败"; }
import json, sys
from pathlib import Path
tpl_p, out_p, pybin, hooks_dir, gate = sys.argv[1:6]
text = Path(tpl_p).read_text(encoding="utf-8")
text = text.replace("{{PYTHON}}", pybin).replace("{{GATE}}", gate).replace("{{HOOKS_DIR}}", hooks_dir)
data = json.loads(text)
# Codex 布局：data["hooks"] 直接是 事件名 -> handler 组列表，没有 events 层
data_hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else data
gam = 0
for groups in data_hooks.values():
    for g in groups:
        for h in g.get("hooks", []):
            if str(h.get("statusMessage", "")).startswith("gam:"):
                gam += 1
Path(out_p).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("GAM_ENTRIES " + str(gam))
PYEOF
      CODEX_MERGE_OUT="$( "$PYTHON_BIN" -c "$CODEX_MERGE_PY" install "$CODEX_HOOKS_JSON" "$RENDERED" "$CODEX_HOOKS_BACKUP" )" || { rm -f "$RENDERED"; die "Codex 钩子配置合并失败"; }
      rm -f "$RENDERED"
      CODEX_HOOKS_BACKUP="$(printf '%s\n' "$CODEX_MERGE_OUT" | sed -n 's/^BACKUP //p')"
      CODEX_HOOKS_GAM_COUNT="$(printf '%s\n' "$CODEX_MERGE_OUT" | sed -n 's/^GAM_ENTRIES //p')"
      CODEX_HOOKS_GAM_COUNT="${CODEX_HOOKS_GAM_COUNT:-0}"
      printf '%s\n' "$CODEX_MERGE_OUT"
      printf '%s\n' "$CODEX_MERGE_OUT" | grep -q 'CREATED true' && CODEX_HOOKS_CREATED=1
      CODEX_HOOKS_INSTALLED=1
    fi
  fi

  # ---- Codex config.toml 的 [features] hooks = false 预警（只提示不改文件；不打印 config.toml 内容） ----
  if [ "$HARNESS_CODEX" = "1" ] && [ -f "$CODEX_CONFIG_TOML" ]; then
    if [ -n "$( "$PYTHON_BIN" - "$CODEX_CONFIG_TOML" <<'PYEOF'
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
      echo "提醒：config.toml 里 [features] hooks = false：Codex 钩子不会运行。安装器不改 config.toml，需要你手工处理"
    fi
  fi
fi

# ---- 7) git hooks -----------------------------------------------------------
GIT_HOOKS_INSTALLED=0; GIT_HOOKS_DIR_TGT="$GIT_PROJECT_DIR/.githooks"
if [ "$WITH_GIT_HOOKS" = "1" ]; then
  if [ "$DRY" = "1" ]; then
    for f in pre-commit pre-push; do
      info "COPY $KIT_HOOKS/git/$f -> $GIT_HOOKS_DIR_TGT/$f"
    done
    info "MERGE git -C $GIT_PROJECT_DIR config core.hooksPath .githooks"
  else
    mkdir -p "$GIT_HOOKS_DIR_TGT"
    for f in pre-commit pre-push; do
      [ -f "$KIT_HOOKS/git/$f" ] || die "缺少 git 钩子模板：$KIT_HOOKS/git/$f"
      cp -p "$KIT_HOOKS/git/$f" "$GIT_HOOKS_DIR_TGT/$f"
      chmod 755 "$GIT_HOOKS_DIR_TGT/$f"
      info "COPY $KIT_HOOKS/git/$f -> $GIT_HOOKS_DIR_TGT/$f"
      record "$GIT_HOOKS_DIR_TGT/$f" "$KIT_HOOKS/git/$f" git_hook
    done
    write_marker "$GIT_HOOKS_DIR_TGT/.gam-source" "$KIT_HOOKS/git"
    git -C "$GIT_PROJECT_DIR" config core.hooksPath .githooks
    GIT_HOOKS_INSTALLED=1
    info "MERGE git config core.hooksPath=.githooks（仓库：${GIT_PROJECT_DIR}）"
    info "还原命令：git -C \"$GIT_PROJECT_DIR\" config --unset core.hooksPath"
  fi
fi

# ---- 8) 状态文件 ------------------------------------------------------------
if [ "$DRY" = "1" ]; then
  info "WRITE state $STATE_FILE"
else
  mkdir -p "$(dirname "$STATE_FILE")"
  GAM_STATE_ROOT="$ROOT" GAM_STATE_SCOPE="$SCOPE" GAM_STATE_PROJECT="${PROJECT_DIR:-}" \
  GAM_STATE_ZCODE="$HARNESS_ZCODE" GAM_STATE_CODEX="$HARNESS_CODEX" \
  GAM_STATE_SKILLS_ROOT="$SKILLS_ROOT" \
  GAM_STATE_COMMANDS="$COMMANDS_ROOT" GAM_STATE_AGENTS="$AGENTS_DIR" \
  GAM_STATE_AGENTS_MD="$AGENTS_MD" GAM_STATE_AGENTS_MD_CREATED="$AGENTS_MD_CREATED" \
  GAM_STATE_PROMPTS="$PROMPTS_DIR" GAM_STATE_CODEX_SKILLS="$CODEX_SKILLS_ROOT" \
  GAM_STATE_CODEX_AGENTS="$CODEX_AGENTS_DIR" GAM_STATE_CODEX_HOOKS_JSON="$CODEX_HOOKS_JSON" \
  GAM_STATE_HOOKS_DIR="$GAM_HOOKS_DIR" GAM_STATE_HOOKS_CFG="$ZCODE_CONFIG" \
  GAM_STATE_HOOKS_INSTALLED="$HOOKS_INSTALLED" GAM_STATE_HOOKS_CREATED="$HOOKS_CREATED" \
  GAM_STATE_HOOKS_BACKUP="$HOOKS_BACKUP" GAM_STATE_HOOKS_COUNT="$HOOKS_GAM_COUNT" \
  GAM_STATE_CODEX_HOOKS_INSTALLED="$CODEX_HOOKS_INSTALLED" GAM_STATE_CODEX_HOOKS_CREATED="$CODEX_HOOKS_CREATED" \
  GAM_STATE_CODEX_HOOKS_BACKUP="$CODEX_HOOKS_BACKUP" GAM_STATE_CODEX_HOOKS_COUNT="$CODEX_HOOKS_GAM_COUNT" \
  GAM_STATE_GIT_HOOKS="$GIT_HOOKS_INSTALLED" GAM_STATE_GIT_DIR="$GIT_HOOKS_DIR_TGT" \
  GAM_STATE_GIT_REPO="$GIT_PROJECT_DIR" GAM_STATE_VERSION="$VERSION" \
  "$PYTHON_BIN" - "$STATE_FILE" "$TMP_FILES" "$MANIFEST_JSON" <<'PYEOF'
import json, os, sys, datetime
from pathlib import Path
state_p, files_p, manifest_p = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
env = os.environ
files = []
for line in files_p.read_text(encoding="utf-8").splitlines():
    if line.strip():
        installed, source, typ = line.split("\t")
        files.append({"installed": installed, "source": source, "type": typ})
skills = json.loads(manifest_p.read_text(encoding="utf-8"))["skills"]
state = {
    "schema": 1,
    "tool": "google-agent-mode-installer",
    "version": env["GAM_STATE_VERSION"],
    "root": env["GAM_STATE_ROOT"],
    "scope": env["GAM_STATE_SCOPE"],
    "project": env["GAM_STATE_PROJECT"] or None,
    "harnesses": ([h for h, v in (("zcode", env["GAM_STATE_ZCODE"]), ("codex", env["GAM_STATE_CODEX"])) if v == "1"]),
    # 固定 true：Codex 技能与 ZCode 共用同一目录（兼容旧状态文件的读取方）
    "shared_codex_skills": True,
    "targets": {
        "skills_root": env["GAM_STATE_SKILLS_ROOT"],
        "commands_root": env["GAM_STATE_COMMANDS"],
        "agents_dir": env["GAM_STATE_AGENTS"],
        "agents_md": env["GAM_STATE_AGENTS_MD"],
        "agents_md_created": env["GAM_STATE_AGENTS_MD_CREATED"] == "1",
        "prompts_dir": env["GAM_STATE_PROMPTS"],
        "codex_skills_root": env["GAM_STATE_CODEX_SKILLS"],
        "codex_agents_dir": env["GAM_STATE_CODEX_AGENTS"],
        "codex_hooks_json": env["GAM_STATE_CODEX_HOOKS_JSON"],
        "gam_hooks_dir": env["GAM_STATE_HOOKS_DIR"],
        "zcode_config": env["GAM_STATE_HOOKS_CFG"],
    },
    "manifest_skills": skills,
    "files": files,
    "hooks": {
        "installed": env["GAM_STATE_HOOKS_INSTALLED"] == "1",
        "config": env["GAM_STATE_HOOKS_CFG"],
        "config_created": env["GAM_STATE_HOOKS_CREATED"] == "1",
        "backup": env["GAM_STATE_HOOKS_BACKUP"] or None,
        "gam_entries": int(env["GAM_STATE_HOOKS_COUNT"] or 0),
    },
    "codex_hooks": {
        "installed": env["GAM_STATE_CODEX_HOOKS_INSTALLED"] == "1",
        "config": env["GAM_STATE_CODEX_HOOKS_JSON"],
        "config_created": env["GAM_STATE_CODEX_HOOKS_CREATED"] == "1",
        "backup": env["GAM_STATE_CODEX_HOOKS_BACKUP"] or None,
        "gam_entries": int(env["GAM_STATE_CODEX_HOOKS_COUNT"] or 0),
    },
    "git_hooks": {
        "installed": env["GAM_STATE_GIT_HOOKS"] == "1",
        "repo": env["GAM_STATE_GIT_REPO"],
        "dir": env["GAM_STATE_GIT_DIR"],
        "files": ["pre-commit", "pre-push"],
    },
    "installed_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
}
state_p.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("WRITE state " + str(state_p))
PYEOF
fi

# ---- 9) 结束打印 ------------------------------------------------------------
echo ""
echo "== 完成。下一步："
echo "  1. 重开 ZCode / Codex 会话后生效（技能与命令在会话启动时扫描）。"
if [ "$NO_PLUGIN" != "1" ]; then
  echo "  2. 插件（可选，界面手工完成，Agent 不代做）：Plugin Marketplace → Add → Add Plugin Marketplace，粘贴目录："
  echo "       $ROOT/adapters"
  echo "     然后 Personal → dev-google-agent-mode → google-agent-mode → Install。"
fi
echo "  3. 体检与漂移校验：bash $SCRIPT_DIR/doctor.sh --verify"
echo "  4. 卸载：bash $SCRIPT_DIR/uninstall.sh --scope $SCOPE${PROJECT_ARG:+ --project \"$PROJECT_ARG\"}"
if [ "$HARNESS_CODEX" = "1" ]; then
  echo "  Codex："
  if [ "$WITH_HOOKS" = "1" ]; then
    echo "     - 钩子要你在 Codex 命令行里输入 /hooks 逐条信任后才会运行（gam:protect-gates、gam:stop-gate）"
  fi
  if [ "$NO_PLUGIN" != "1" ]; then
    echo "     - 插件（可选）：在 Codex 里打开 Plugins（命令行用 /plugins）→ 市场选 dev-google-agent-mode → 安装 google-agent-mode；市场文件在 $ROOT/.agents/plugins/marketplace.json。想在任意目录都看到它可执行：codex plugin marketplace add \"$ROOT\""
  fi
fi
if [ "$WITH_GIT_HOOKS" = "1" ] && [ "$DRY" != "1" ]; then
  echo "  5. 还原 git 钩子：git -C \"$GIT_PROJECT_DIR\" config --unset core.hooksPath"
fi
exit "$EXIT_OK"
