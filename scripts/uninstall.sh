#!/usr/bin/env bash
# uninstall.sh — 只卸载 Google Agent Mode 安装的内容（按状态文件 + 自标识标记）
# 用法见 scripts/README.md。退出码：0 成功 / 1 失败 / 2 用法错误。
set -u
umask 022

EXIT_OK=0; EXIT_FAIL=1; EXIT_USAGE=2
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

usage() {
  cat <<'EOF'
用法：uninstall.sh [--harness zcode,codex|all] [--scope user|project] [--project DIR]
                   [--dry-run] [--keep-hooks]
退出码：0 成功 / 1 失败 / 2 用法错误
EOF
}
die() { echo "错误：$*" >&2; exit "$EXIT_FAIL"; }
warn() { echo "WARN $*" >&2; }
info() { echo "$*"; }
usage_exit() { echo "参数错误：$*" >&2; usage; exit "$EXIT_USAGE"; }

HARNESS_ARG="all"; SCOPE="user"; PROJECT_ARG=""; DRY=0; KEEP_HOOKS=0
while [ $# -gt 0 ]; do
  case "$1" in
    --harness) [ $# -ge 2 ] || usage_exit "--harness 需要值"; HARNESS_ARG="$2"; shift 2 ;;
    --scope)   [ $# -ge 2 ] || usage_exit "--scope 需要值"; SCOPE="$2"; shift 2 ;;
    --project) [ $# -ge 2 ] || usage_exit "--project 需要值"; PROJECT_ARG="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --keep-hooks) KEEP_HOOKS=1; shift ;;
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
[ -x "${PYTHON_BIN:-/nonexistent}" ] || die "未找到 python3：卸载钩子配置需要 python3。"
[ -f "$ROOT/kit/manifest.json" ] || die "找不到清单 $ROOT/kit/manifest.json"

TS="$(date +%Y%m%d-%H%M%S)"
MANIFEST_JSON="$ROOT/kit/manifest.json"
MANAGED_MARK="google-agent-mode:managed"
SNIPPET_START="<!-- google-agent-mode:start -->"
SNIPPET_END="<!-- google-agent-mode:end -->"

if [ "$SCOPE" = "user" ]; then
  SKILLS_ROOT="$HOME/.agents/skills"
  # Codex 官方文档：用户级技能位置是 $HOME/.agents/skills，与 ZCode 共用一份（无独立 Codex 技能目录）
  COMMANDS_ROOT="$HOME/.agents/commands/mobile"
  AGENTS_DIR="$HOME/.zcode/agents"
  CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
  AGENTS_MD="$CODEX_HOME/AGENTS.md"
  PROMPTS_DIR="$CODEX_HOME/prompts"
  CODEX_AGENTS_DIR="$CODEX_HOME/agents"
  CODEX_HOOKS_JSON="$CODEX_HOME/hooks.json"
  GAM_HOOKS_DIR="$HOME/.agents/gam-hooks"
  ZCODE_CONFIG="$HOME/.zcode/cli/config.json"
  STATE_FILE="$HOME/.agents/gam-install.json"
else
  PROJECT_DIR="$(cd "${PROJECT_ARG:-$PWD}" && pwd)"
  SKILLS_ROOT="$PROJECT_DIR/.agents/skills"
  COMMANDS_ROOT="$PROJECT_DIR/.agents/commands/mobile"
  AGENTS_DIR="$PROJECT_DIR/.zcode/agents"
  AGENTS_MD="$PROJECT_DIR/AGENTS.md"
  PROMPTS_DIR="$PROJECT_DIR/.codex/prompts"
  CODEX_AGENTS_DIR="$PROJECT_DIR/.codex/agents"
  CODEX_HOOKS_JSON="$PROJECT_DIR/.codex/hooks.json"
  GAM_HOOKS_DIR="$PROJECT_DIR/.agents/gam-hooks"
  ZCODE_CONFIG="$PROJECT_DIR/.zcode/config.json"
  STATE_FILE="$PROJECT_DIR/.agents/gam-install.json"
fi

echo "== Google Agent Mode 卸载 root=$ROOT scope=$SCOPE dry_run=$DRY keep_hooks=$KEEP_HOOKS"

# ---- 读状态文件（缺失则按标记回退识别） --------------------------------------
STATE=""
if [ -f "$STATE_FILE" ]; then
  STATE="$(cat "$STATE_FILE")"
  info "SOURCE 状态文件 $STATE_FILE"
else
  warn "未找到状态文件 ${STATE_FILE}，改为按自标识标记（.gam-source / $MANAGED_MARK / 片段标记）回退识别"
fi

state_has() { printf '%s' "$STATE" | "$PYTHON_BIN" -c 'import json,sys; d=json.load(sys.stdin); v=d.get(sys.argv[1]); print(json.dumps(v) if v is not None else "")' "$1" 2>/dev/null; }
files_of_type() { # $1=type → 每行 "installed<TAB>source"
  [ -n "$STATE" ] || return 0
  printf '%s' "$STATE" | "$PYTHON_BIN" -c '
import json, sys
d = json.load(sys.stdin)
for f in d.get("files", []):
    if f.get("type") == sys.argv[1]:
        print(f["installed"] + "\t" + f.get("source", ""))
' "$1" 2>/dev/null
}

# ---- 共用技能/钩子脚本保留判断（必须在删除任何东西之前计算） --------------------
last_nonempty_line() { awk 'NF{line=$0} END{print line}' "$1" 2>/dev/null; }
has_marked_file() { # $1=目录 $2=glob：是否存在末个非空行含 MANAGED_MARK 的文件
  local d="$1" pat="$2" f last
  [ -d "$d" ] || return 1
  for f in "$d"/$pat; do
    [ -f "$f" ] || continue
    last="$(last_nonempty_line "$f")"
    case "$last" in *"$MANAGED_MARK"*) return 0 ;; esac
  done
  return 1
}
state_harnesses() { # 状态文件存在时输出 harnesses 数组（空格分隔），否则输出空
  [ -n "$STATE" ] || return 0
  printf '%s' "$STATE" | "$PYTHON_BIN" -c 'import json,sys; d=json.load(sys.stdin); print(" ".join(d.get("harnesses", [])))' 2>/dev/null || true
}
STATE_HARNESS="$(state_harnesses)"
case " $STATE_HARNESS " in *" zcode "*) ZCODE_IN_STATE=1 ;; *) ZCODE_IN_STATE=0 ;; esac
case " $STATE_HARNESS " in *" codex "*) CODEX_IN_STATE=1 ;; *) CODEX_IN_STATE=0 ;; esac
probe_zcode_installed() { # 卸载 codex 时判断 zcode 是否仍在使用共用技能/钩子脚本
  [ "$ZCODE_IN_STATE" = "1" ] && return 0
  has_marked_file "$COMMANDS_ROOT" 'mobile-*.md' && return 0
  ls "$AGENTS_DIR"/mobile-*.md >/dev/null 2>&1 && return 0
  return 1
}
probe_codex_installed() { # 卸载 zcode 时判断 codex 是否仍在使用共用技能/钩子脚本
  [ "$CODEX_IN_STATE" = "1" ] && return 0
  [ -f "$AGENTS_MD" ] && grep -q "$SNIPPET_START" "$AGENTS_MD" 2>/dev/null && return 0
  has_marked_file "$PROMPTS_DIR" 'mobile-*.md' && return 0
  has_marked_file "$CODEX_AGENTS_DIR" 'mobile-*.toml' && return 0
  return 1
}
ZCODE_STILL_INSTALLED=0; CODEX_STILL_INSTALLED=0
probe_zcode_installed && ZCODE_STILL_INSTALLED=1
probe_codex_installed && CODEX_STILL_INSTALLED=1
# KEEP_SHARED_SKILLS=1：只卸一个 harness，而另一个仍在使用共用技能/钩子脚本
KEEP_SHARED_SKILLS=0
if { [ "$HC" = "1" ] && [ "$HZ" = "0" ] && [ "$ZCODE_STILL_INSTALLED" = "1" ]; } || \
   { [ "$HZ" = "1" ] && [ "$HC" = "0" ] && [ "$CODEX_STILL_INSTALLED" = "1" ]; }; then
  KEEP_SHARED_SKILLS=1
fi

is_ours_skill() {
  local d="$1" res
  if [ -L "$d" ]; then
    res="$(readlink -f "$d" 2>/dev/null || true)"
    case "$res" in "$ROOT"/*) return 0 ;; *) return 1 ;; esac
  fi
  [ -d "$d" ] || return 1
  [ -f "$d/.gam-source" ] && return 0
  return 1
}

rm_path() { # $1=路径 $2=说明
  if [ "$DRY" = "1" ]; then info "DELETE $1（$2）"; else
    rm -rf "$1"; info "DELETE $1（$2）"
  fi
}
strip_file() { # $1=文件 $2=期望 kit 源（空则只按标记） $3=类型
  local f="$1"
  [ -f "$f" ] || return 0
  if [ "$DRY" = "1" ]; then info "DELETE ${f}（我们的$3）"; return 0; fi
  rm -f "$f"; info "DELETE ${f}（我们的$3）"
}

# ---- 1) 技能目录 ------------------------------------------------------------
removed_any=0
remove_skills_from() { # $1=skills_root（只处理该根下的条目）
  local root="$1" s dst sibling
  [ -d "$root" ] || return 0
  if [ -n "$STATE" ]; then
    while IFS="$(printf '\t')" read -r dst src; do
      [ -n "$dst" ] || continue
      case "$dst" in "$root"|"$root"/*) ;; *) continue ;; esac
      if is_ours_skill "$dst"; then
        rm_path "$dst" "技能（.gam-source/软链确认）"
        if [ -e "$dst.gam-source" ]; then
          rm_path "$dst.gam-source" "软链标记"
        fi
        removed_any=1
      else
        warn "跳过（无我们的标记，疑似外来目录）：$dst"
      fi
    done < <(files_of_type skill)
  else
    for dst in "$root"/*/; do
      [ -e "$dst" ] || continue
      dst="${dst%/}"
      s="$(basename "$dst")"
      if is_ours_skill "$dst"; then
        rm_path "$dst" "技能（.gam-source/软链确认）"
        if [ -e "$dst.gam-source" ]; then
          rm_path "$dst.gam-source" "软链标记"
        fi
        removed_any=1
      fi
    done
  fi
}
if [ "$HZ" = "1" ] || [ "$HC" = "1" ]; then
  if [ "$KEEP_SHARED_SKILLS" = "1" ]; then
    info "SKIP ${SKILLS_ROOT}/mobile-*（共用技能，另一个 harness 仍在使用；两个 harness 都卸载时才会删除）"
  else
    remove_skills_from "$SKILLS_ROOT"
  fi
fi

# ---- 2) 命令 / 子Agent / 提示词（自标识标记） --------------------------------
remove_marked_files() { # $1=glob目录 $2=glob模式 $3=类型说明
  local dir="$1" pat="$2" label="$3" f
  [ -d "$dir" ] || return 0
  if [ -n "$STATE" ]; then
    while IFS="$(printf '\t')" read -r f src; do
      [ -n "$f" ] || continue
      if [ -f "$f" ] && grep -q "$MANAGED_MARK" "$f" 2>/dev/null; then
        strip_file "$f" "$src" "$label"
        removed_any=1
      elif [ -f "$f" ]; then
        warn "跳过（状态文件声明但无标记，保守保留）：$f"
      fi
    done < <(files_of_type "$4")
  else
    for f in "$dir"/$pat; do
      [ -f "$f" ] || continue
      if grep -q "$MANAGED_MARK" "$f" 2>/dev/null; then
        strip_file "$f" "" "$label"
        removed_any=1
      fi
    done
  fi
}
if [ "$HZ" = "1" ]; then
  remove_marked_files "$COMMANDS_ROOT" '*.md' "斜杠命令" command
  if [ -n "$STATE" ]; then
    while IFS="$(printf '\t')" read -r f src; do
      [ -n "$f" ] || continue
      if [ -f "$f" ]; then
        if [ -f "$src" ] && cmp -s "$f" "$src"; then
          strip_file "$f" "$src" "子Agent"
          removed_any=1
        else
          warn "跳过（内容与 kit 源不一致，保守保留，请人工确认）：$f"
        fi
      fi
    done < <(files_of_type agent)
  else
    for src in "$ROOT/kit/agents/zcode"/*.md; do
      [ -f "$src" ] || continue
      f="$AGENTS_DIR/$(basename "$src")"
      if [ -f "$f" ] && cmp -s "$f" "$src"; then
        strip_file "$f" "$src" "子Agent"
        removed_any=1
      fi
    done
  fi
fi
if [ "$HC" = "1" ]; then
  remove_marked_files "$PROMPTS_DIR" 'mobile-*.md' "Codex 提示词" prompt
  remove_marked_files "$CODEX_AGENTS_DIR" '*.toml' "Codex 子Agent" codex_agent
fi

# ---- 3) AGENTS.md 片段 -------------------------------------------------------
if [ "$HC" = "1" ] && [ -f "$AGENTS_MD" ]; then
  if grep -q "$SNIPPET_START" "$AGENTS_MD" 2>/dev/null; then
    if [ "$DRY" = "1" ]; then
      info "EDIT ${AGENTS_MD}（移除 google-agent-mode 片段，其余内容不动）"
    else
      "$PYTHON_BIN" - "$AGENTS_MD" <<'PYEOF' && removed_any=1
import sys
from pathlib import Path
p = Path(sys.argv[1])
start = "<!-- google-agent-mode:start -->"
end = "<!-- google-agent-mode:end -->"
text = p.read_text(encoding="utf-8")
if start in text and end in text:
    head = text.split(start, 1)[0]
    tail = text.rsplit(end, 1)[1]
    merged = head + (tail[1:] if tail.startswith("\n") else tail)
    if merged.strip():
        p.write_text(merged, encoding="utf-8")
        print("EDIT %s（片段已移除，其余内容保留）" % p)
    else:
        p.unlink()
        print("DELETE %s（移除片段后为空，该文件由安装器创建）" % p)
PYEOF
    fi
  else
    info "SKIP ${AGENTS_MD}（无我们的片段标记）"
  fi
fi

# ---- 4) 钩子 ----------------------------------------------------------------
if [ "$KEEP_HOOKS" = "1" ]; then
  info "SKIP 钩子（--keep-hooks：保留 gam-hooks/ 与配置中的 gam: 条目）"
else
  if [ "$KEEP_SHARED_SKILLS" = "1" ] && [ -d "$GAM_HOOKS_DIR" ]; then
    info "SKIP ${GAM_HOOKS_DIR}（钩子脚本目录两个 harness 共用，另一个 harness 仍在使用；两个 harness 都卸载时才会删除）"
  elif [ -d "$GAM_HOOKS_DIR" ] && [ -f "$GAM_HOOKS_DIR/.gam-source" ]; then
    rm_path "$GAM_HOOKS_DIR" "钩子脚本目录（.gam-source 确认）"
    removed_any=1
  elif [ -d "$GAM_HOOKS_DIR" ]; then
    warn "跳过 ${GAM_HOOKS_DIR}（缺 .gam-source，保守保留）"
  fi
  # ZCode config.json 里的 gam: 条目：只在卸载 ZCode 时清理
  if [ "$HZ" = "1" ]; then
  if [ -f "$ZCODE_CONFIG" ]; then
    if [ "$DRY" = "1" ]; then
      info "EDIT ${ZCODE_CONFIG}（移除 statusMessage 以 gam: 开头的条目；先备份 <config>.bak-${TS}）"
    else
      "$PYTHON_BIN" - "$ZCODE_CONFIG" "$ZCODE_CONFIG.bak-$TS" <<'PYEOF' && removed_any=1
import json, shutil, sys
from pathlib import Path
cfg_p, backup_p = Path(sys.argv[1]), sys.argv[2]
cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
hooks = cfg.get("hooks")
if not isinstance(hooks, dict):
    print("SKIP %s（无 hooks 键，不改写）" % cfg_p)
    sys.exit(0)
events = hooks.get("events") if isinstance(hooks.get("events"), dict) else {}
def is_gam(h):
    return isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:")
removed, out = 0, {}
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
        removed += len(hs) - len(kept_h)
        if kept_h:
            g["hooks"] = kept_h
            kept.append(g)
    if kept:
        out[ev] = kept
if removed == 0 and not out:
    print("EDIT %s（gam: 条目 0 个，配置未改动）" % cfg_p)
    sys.exit(0)
shutil.copy2(str(cfg_p), backup_p)
print("BACKUP " + backup_p)
others = sum(1 for gs in out.values() for g in gs if isinstance(g, dict) for h in g.get("hooks", []) if isinstance(h, dict))
if not out and len(cfg) == 1:
    cfg_p.unlink()
    print("DELETE %s（该配置仅含钩子键且已无任何钩子条目）" % cfg_p)
else:
    hooks["events"] = out
    cfg["hooks"] = hooks
    cfg_p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("EDIT %s（移除 %d 个 gam: 条目；其余键与钩子原样保留；enabled 未改动）" % (cfg_p, removed))
sys.exit(0)
PYEOF
    fi
  else
    info "SKIP ${ZCODE_CONFIG}（不存在）"
  fi
  fi
  # Codex hooks.json 里的 gam: 条目：只在卸载 Codex 时清理
  if [ "$HC" = "1" ] && [ -f "$CODEX_HOOKS_JSON" ]; then
    if [ "$DRY" = "1" ]; then
      info "EDIT ${CODEX_HOOKS_JSON}（移除 statusMessage 以 gam: 开头的条目；先备份 <file>.bak-${TS}；移除后已无任何钩子条目且文件只剩 hooks 键时删除该文件）"
    else
      "$PYTHON_BIN" - "$CODEX_HOOKS_JSON" "$CODEX_HOOKS_JSON.bak-$TS" <<'PYEOF' && removed_any=1
import json, shutil, sys
from pathlib import Path
p, backup = Path(sys.argv[1]), sys.argv[2]
try:
    cfg = json.loads(p.read_text(encoding="utf-8"))
except ValueError as e:
    print("SKIP %s（不是合法 JSON（%s），不改写，请人工处理）" % (p, e))
    sys.exit(0)
if not isinstance(cfg, dict) or not isinstance(cfg.get("hooks"), dict):
    print("SKIP %s（无 hooks 键，不改写）" % p)
    sys.exit(0)

def is_gam(h):
    return isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:")

hooks = cfg["hooks"]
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
if removed == 0 and not out:
    print("EDIT %s（gam: 条目 0 个，配置未改动）" % p)
    sys.exit(0)
shutil.copy2(str(p), backup)
print("BACKUP " + backup)
others = sum(1 for gs in out.values() if isinstance(gs, list)
             for g in gs if isinstance(g, dict) for h in g.get("hooks", []) if isinstance(h, dict))
rest = {k: v for k, v in cfg.items() if k != "hooks"}
if others == 0 and not rest:
    p.unlink()
    print("DELETE %s（已无任何钩子条目且文件只剩 hooks 键）" % p)
else:
    if others == 0:
        cfg.pop("hooks", None)
    else:
        cfg["hooks"] = out
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("EDIT %s（移除 %d 个 gam: 条目；其余键与钩子原样保留）" % (p, removed))
PYEOF
    fi
  fi
fi

# ---- 5) git hooks -----------------------------------------------------------
GIT_REPO="${PROJECT_DIR:-$(cd "${PROJECT_ARG:-$PWD}" && pwd)}"
GIT_HOOKS_DIR_TGT="$GIT_REPO/.githooks"
handled_git=0
if [ -n "$STATE" ]; then
  GIT_INFO="$(state_has git_hooks)"
  if printf '%s' "$GIT_INFO" | grep -q '"installed": true'; then
    handled_git=1
  fi
fi
if [ "$handled_git" != "1" ]; then
  [ -d "$GIT_HOOKS_DIR_TGT" ] && [ -f "$GIT_HOOKS_DIR_TGT/.gam-source" ] && handled_git=1
fi
if [ "$handled_git" = "1" ]; then
  CUR_HP="$(git -C "$GIT_REPO" config core.hooksPath 2>/dev/null || true)"
  case "$CUR_HP" in
    .githooks|"$(readlink -f "$GIT_HOOKS_DIR_TGT" 2>/dev/null)"|"$(cd "$GIT_HOOKS_DIR_TGT" 2>/dev/null && pwd)")
      if [ "$DRY" = "1" ]; then
        info "MERGE git -C $GIT_REPO config --unset core.hooksPath"
        info "DELETE ${GIT_HOOKS_DIR_TGT}（目录内只有我们安装的文件）"
      else
        only_ours=1
        for f in "$GIT_HOOKS_DIR_TGT"/* "$GIT_HOOKS_DIR_TGT"/.[!.]*; do
          [ -e "$f" ] || continue
          case "$(basename "$f")" in
            pre-commit|pre-push|.gam-source) ;;
            *) only_ours=0; warn "跳过删除 ${GIT_HOOKS_DIR_TGT}（含非我们安装的文件：$(basename "$f")）" ;;
          esac
        done
        if [ "$only_ours" = "1" ]; then
          git -C "$GIT_REPO" config --unset core.hooksPath && info "MERGE git config --unset core.hooksPath（${GIT_REPO}）"
          rm_path "$GIT_HOOKS_DIR_TGT" "git 钩子目录"
          removed_any=1
        fi
      fi
      ;;
    *)
      info "SKIP git hooks（core.hooksPath=$CUR_HP 不指向我们安装的 .githooks）"
      ;;
  esac
fi

# ---- 6) 状态文件 ------------------------------------------------------------
if [ -f "$STATE_FILE" ]; then
  rm_path "$STATE_FILE" "安装状态文件"
  removed_any=1
fi

# ---- 7) 清理我们创建过的空目录（rmdir 只删空目录，非空自动保留，天然安全） ----
# 覆盖：commands 根及其父目录、skills 根、子Agent 目录（ZCode 与 Codex）、
# Codex 提示词目录、gam-hooks 目录；project 级再加 .agents。
rmdir_if_empty() { # $1=目录
  local d="$1"
  [ -n "$d" ] || return 0
  [ -d "$d" ] || return 0
  if [ "$DRY" = "1" ]; then
    info "RMDIR ${d}（若为空）"
  else
    if rmdir "$d" 2>/dev/null; then
      info "RMDIR ${d}（空目录已清理）"
      removed_any=1
    fi
  fi
}
rmdir_if_empty "$COMMANDS_ROOT"
rmdir_if_empty "$(dirname "$COMMANDS_ROOT")"
if [ "$KEEP_SHARED_SKILLS" != "1" ]; then
  rmdir_if_empty "$SKILLS_ROOT"
fi
rmdir_if_empty "$AGENTS_DIR"
if [ "$HC" = "1" ]; then
  rmdir_if_empty "$PROMPTS_DIR"
  rmdir_if_empty "$CODEX_AGENTS_DIR"
fi
rmdir_if_empty "$GAM_HOOKS_DIR"
if [ "$SCOPE" = "project" ]; then
  rmdir_if_empty "$(dirname "$SKILLS_ROOT")"
fi

if [ "$removed_any" != "1" ] && [ "$DRY" != "1" ]; then
  warn "未发现 Google Agent Mode 安装痕迹（可能本就未安装）"
fi
echo "== 卸载结束。注意：.bak-<时间戳> 备份（含钩子配置备份 ${ZCODE_CONFIG}.bak-*、${CODEX_HOOKS_JSON}.bak-*）均被保留，请人工确认后自行清理。"
exit "$EXIT_OK"
