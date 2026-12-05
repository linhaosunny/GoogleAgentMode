#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gam_sync.py — Google Agent Mode 套件同步工具（仅 Python 3.9+ 标准库）。

子命令：
  build [--root ROOT]                     kit → adapters 生成 ZCode 插件包、Codex 插件包
                                          （adapters/<name>-codex 与 .codex-plugin/plugin.json）
                                          与两份 marketplace（adapters/marketplace.json、
                                          .agents/plugins/marketplace.json）
  verify [--root ROOT] [--scope user|project] [--project DIR]
                                          对已安装副本逐文件比 sha256，报告漂移；有漂移 exit 1
  codex-prompts --kit ROOT --out DIR      kit/commands/mobile/<n>.md → 平铺 mobile-<n>.md（去 frontmatter，
                                          /mobile: 改写为 /prompts:mobile-<名>，追加 Codex 运行说明）
  codex-agents --kit ROOT --out DIR       kit/agents/zcode/<name>.md → Codex 子 Agent <name>.toml
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

TOOL = "gam_sync"
EXCLUDE_NAMES = {"__pycache__", ".DS_Store"}
EXCLUDE_SUFFIXES = {".pyc"}
MANAGED_MARK = "google-agent-mode:managed"
SNIPPET_START = "<!-- google-agent-mode:start -->"
SNIPPET_END = "<!-- google-agent-mode:end -->"
MARKETPLACE_NAME = "dev-google-agent-mode"
DEVELOPER_NAME = "leeshaxin"
EXPECTED_SKILLS = 6


def fail(msg, code=1):
    print("错误：%s" % msg, file=sys.stderr)
    sys.exit(code)


def default_root():
    env = os.environ.get("GAM_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def load_manifest(root: Path) -> dict:
    mp = root / "kit" / "manifest.json"
    if not mp.is_file():
        fail("找不到清单 %s" % mp)
    return json.loads(mp.read_text(encoding="utf-8"))


def excluded(p: Path) -> bool:
    return p.name in EXCLUDE_NAMES or p.suffix in EXCLUDE_SUFFIXES


def copy_tree(src: Path, dst: Path):
    dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.rglob("*")):
        if excluded(item):
            continue
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------

def copy_kit_skills(manifest, kit, plugin_root, warnings):
    """把 manifest 列出的技能复制到 plugin_root/skills/（相同排除规则），返回复制成功的技能名。"""
    (plugin_root / "skills").mkdir(parents=True, exist_ok=True)
    copied = []
    for skill in manifest["skills"]:
        src = kit / "skills" / skill
        if src.is_dir():
            copy_tree(src, plugin_root / "skills" / skill)
            copied.append(skill)
        else:
            warnings.append("技能缺失（并行施工中？）：%s" % src)
    return copied


def cmd_build(args):
    root = Path(args.root).expanduser().resolve() if args.root else default_root()
    manifest = load_manifest(root)
    kit = root / "kit"
    adapters = root / "adapters"
    plugin = adapters / manifest["name"]
    icon = kit / "assets" / "icon.png"
    has_icon = icon.is_file()
    warnings = []
    written = []

    if plugin.exists():
        shutil.rmtree(plugin)
    old_mp = adapters / "marketplace.json"
    if old_mp.is_file():
        old_mp.unlink()

    # skills
    for skill in copy_kit_skills(manifest, kit, plugin, warnings):
        written.append("skills/%s/" % skill)
    if has_icon:
        shutil.copy2(icon, plugin / "icon.png")

    # commands
    cmd_src = root / manifest["commands_dir"]
    if cmd_src.is_dir():
        copy_tree(cmd_src, plugin / "commands" / cmd_src.name)
        written.append("commands/%s/" % cmd_src.name)
    else:
        warnings.append("命令目录缺失：%s" % cmd_src)

    # agents
    agents_src = root / manifest["agents_zcode_dir"]
    if agents_src.is_dir():
        copy_tree(agents_src, plugin / "agents")
        written.append("agents/")
    else:
        warnings.append("子Agent 目录缺失：%s" % agents_src)

    # hooks（可选：kit/hooks 可能仍在并行施工）
    hooks_src = root / manifest["hooks_dir"]
    hooks_json_declared = False
    if hooks_src.is_dir():
        scripts = hooks_src / "scripts"
        if scripts.is_dir():
            copy_tree(scripts, plugin / "hooks" / "scripts")
            written.append("hooks/scripts/")
        tpl = hooks_src / "zcode.plugin-hooks.json"
        if tpl.is_file():
            (plugin / "hooks").mkdir(parents=True, exist_ok=True)
            # 插件钩子模板：仅把 {{PYTHON}} 换成 PATH 上的可执行名 python3；
            # ${ZCODE_PLUGIN_ROOT} 由 ZCode 插件加载器解析，保持原样。
            text = tpl.read_text(encoding="utf-8").replace("{{PYTHON}}", "python3")
            (plugin / "hooks" / "hooks.json").write_text(text, encoding="utf-8")
            if "{{" in text:
                warnings.append("插件 hooks.json 仍残留 {{...}} 占位符：%s" % (plugin / "hooks" / "hooks.json"))
            written.append("hooks/hooks.json")
            hooks_json_declared = True
        git_hooks = hooks_src / "git"
        if git_hooks.is_dir():
            copy_tree(git_hooks, plugin / "hooks" / "git")
            written.append("hooks/git/")

    # plugin manifest
    plugin_manifest = {
        "name": manifest["name"],
        "version": manifest["version"],
        "description": manifest["description"],
        "author": {"name": DEVELOPER_NAME},
        "skills": "skills",
        "commands": "commands",
        "agents": "agents",
    }
    if hooks_json_declared:
        plugin_manifest["hooks"] = "hooks/hooks.json"
    pm_dir = plugin / ".zcode-plugin"
    pm_dir.mkdir(parents=True, exist_ok=True)
    pm_path = pm_dir / "plugin.json"
    pm_path.write_text(json.dumps(plugin_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    written.append(".zcode-plugin/plugin.json")

    # marketplace
    zh_desc = manifest["description"]
    marketplace = {
        "name": MARKETPLACE_NAME,
        "plugins": [
            {
                "name": manifest["name"],
                "source": "./%s" % manifest["name"],
                "version": manifest["version"],
                "description": manifest["description"],
                "author": {"name": DEVELOPER_NAME},
                "displayName": "Google Agent Mode (Mobile)",
                "displayName_i18n": {"zh-CN": "Google 移动端 Agent 模式"},
                "description_i18n": {"zh-CN": zh_desc},
                "category": "developer-tools",
            }
        ],
    }
    zcode_icon_url = manifest.get("zcode_marketplace_icon_url")
    if zcode_icon_url:
        marketplace["plugins"][0]["icon"] = zcode_icon_url
    elif has_icon:
        marketplace["plugins"][0]["icon"] = "./%s/icon.png" % manifest["name"]
    mp_path = adapters / "marketplace.json"
    mp_path.write_text(json.dumps(marketplace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    written.append("marketplace.json")

    # ------------------------------------------------------------------
    # Codex 插件包（adapters/<name>-codex）：先删旧再生成
    # ------------------------------------------------------------------
    codex_plugin = adapters / ("%s-codex" % manifest["name"])
    if codex_plugin.exists():
        shutil.rmtree(codex_plugin)
    copy_kit_skills(manifest, kit, codex_plugin, warnings)

    codex_hooks_declared = False
    codex_tpl = kit / "hooks" / "codex.plugin-hooks.json"
    if codex_tpl.is_file():
        codex_scripts = kit / "hooks" / "scripts"
        if codex_scripts.is_dir():
            copy_tree(codex_scripts, codex_plugin / "hooks" / "scripts")
        (codex_plugin / "hooks").mkdir(parents=True, exist_ok=True)
        # 插件钩子模板原文落盘；${PLUGIN_ROOT} 由 Codex 运行时注入，保持原样。
        codex_hooks_text = codex_tpl.read_text(encoding="utf-8")
        (codex_plugin / "hooks" / "hooks.json").write_text(codex_hooks_text, encoding="utf-8")
        if "{{" in codex_hooks_text:
            warnings.append("Codex 插件 hooks.json 仍残留 {{...}} 占位符：%s" % (codex_plugin / "hooks" / "hooks.json"))
        codex_hooks_declared = True
    else:
        warnings.append("Codex 钩子模板缺失，不生成 hooks 部分：%s" % codex_tpl)

    codex_plugin_manifest = {
        "name": manifest["name"],
        "version": manifest["version"],
        "description": manifest["description"],
        "skills": "./skills/",
    }
    if codex_hooks_declared:
        codex_plugin_manifest["hooks"] = "./hooks/hooks.json"
    codex_plugin_manifest["interface"] = {
        "displayName": "Google Agent Mode (Mobile)",
        "shortDescription": "移动端四层 Agent 工作流：上下文地图、确定性关卡、独立审查、评估",
        "longDescription": manifest["description"],
        "developerName": DEVELOPER_NAME,
        "category": "Productivity",
    }
    if has_icon:
        codex_icon_path = codex_plugin / "assets" / "icon.png"
        codex_icon_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon, codex_icon_path)
        codex_plugin_manifest["interface"]["composerIcon"] = "./assets/icon.png"
        codex_plugin_manifest["interface"]["logo"] = "./assets/icon.png"
    cpm_dir = codex_plugin / ".codex-plugin"
    cpm_dir.mkdir(parents=True, exist_ok=True)
    (cpm_dir / "plugin.json").write_text(
        json.dumps(codex_plugin_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Codex 仓库级市场文件（.agents/plugins/marketplace.json）：先写同目录临时文件再 os.replace
    codex_marketplace = {
        "name": MARKETPLACE_NAME,
        "interface": {"displayName": "Google Agent Mode (Mobile)"},
        "plugins": [
            {
                "name": manifest["name"],
                "source": {"source": "local", "path": "./adapters/%s-codex" % manifest["name"]},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }
        ],
    }
    cmp_dir = root / ".agents" / "plugins"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    cmp_tmp = cmp_dir / "marketplace.json.tmp"
    cmp_tmp.write_text(json.dumps(codex_marketplace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(cmp_tmp), str(cmp_dir / "marketplace.json"))

    print("== build 完成：root=%s" % root)
    for w in warnings:
        print("WARN %s" % w)
    print("生成文件（相对 adapters/%s 与 adapters/）：" % manifest["name"])
    all_files = sorted(p for p in plugin.rglob("*") if p.is_file())
    for f in all_files:
        print("  %s" % f.relative_to(adapters).as_posix())
    print("  marketplace.json")
    print("共 %d 个文件（含 marketplace.json）" % (len(all_files) + 1))
    codex_files = sorted(p for p in codex_plugin.rglob("*") if p.is_file())
    print("Codex 插件包：%s（%d 个文件）" % (codex_plugin.relative_to(root).as_posix(), len(codex_files)))
    print("Codex 市场文件：%s" % (cmp_dir / "marketplace.json").relative_to(root).as_posix())
    return 0


# ---------------------------------------------------------------------------
# codex-prompts
# ---------------------------------------------------------------------------

def strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("\n---", 1)
        if len(parts) == 2:
            rest = parts[1]
            if rest.startswith("\n"):
                rest = rest[1:]
            return rest
    return text


PROMPT_MANAGED_LINE = "<!-- google-agent-mode:managed -->"
CODEX_PROMPT_NOTE = (
    "## Codex 运行说明\n"
    "- 子Agent：Codex 只在你明确要求时才派生子Agent。需要独立审查或裁决时，显式调用 `spawn_agent`，"
    "agent 类型名与上文同名（mobile-reviewer / mobile-visual-qa / mobile-judge，定义在 ~/.codex/agents/*.toml，只读沙箱）；"
    "该 agent 未安装时，退而使用内置 review-agent 或新开会话内联 prompt pack。\n"
    "- 调用其他提示词用 `/prompts:mobile-<名>`；调用技能用 `$mobile-<名>`。"
)


def convert_command_md(text: str) -> str:
    body = strip_frontmatter(text)
    # Codex 自定义提示词的调用写法是 /prompts:<名>
    body = body.replace("/mobile:", "/prompts:mobile-")
    lines = body.split("\n")
    idx = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip() == PROMPT_MANAGED_LINE:
            idx = i
            break
    note_lines = CODEX_PROMPT_NOTE.split("\n")
    if idx is None:
        # 找不到 managed 标记行：直接追加在末尾
        return body.rstrip("\n") + "\n\n" + CODEX_PROMPT_NOTE + "\n"
    # 插在标记行之前，前后各空一行
    return "\n".join(lines[:idx] + [""] + note_lines + [""] + lines[idx:])


# ---------------------------------------------------------------------------
# codex-agents：kit/agents/zcode/<name>.md → Codex 子 Agent <name>.toml
# ---------------------------------------------------------------------------

def _toml_basic_escape(value: str) -> str:
    """TOML 基本字符串转义：反斜杠与双引号。"""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _split_frontmatter_lines(text: str):
    """返回 (frontmatter 行列表, 正文行列表)；无完整 frontmatter 时返回 (None, None)。"""
    if not text.startswith("---"):
        return None, None
    lines = text.split("\n")
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            return lines[1:i], lines[i + 1:]
    return None, None


def _single_line_value(line: str):
    """解析「key: "值"」「key: '值'」「key: 值」三种单行写法，返回 (key, value) 或 None。"""
    if ":" not in line:
        return None
    key, _, val = line.partition(":")
    key = key.strip()
    val = val.strip()
    if not key or not val:
        return None
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        val = val[1:-1]
    return key, val


AGENT_CODEX_NOTE_LINES = [
    "",
    "## 运行环境说明（Codex）",
    '- 你是 Codex 的自定义子 Agent，由主 Agent 用 spawn_agent 显式派生；只读由 sandbox_mode = "read-only" 强制。',
    "- 本环境没有名为 Read 的工具：读文件用 shell 只读命令（如 cat、sed、rg）；看图用 view_image 工具。",
    "- 不要再派生其他 Agent。",
]


def convert_agent_md(text: str) -> str:
    """kit/agents/zcode/<name>.md 全文 → Codex 子 Agent TOML 文本（纯函数）。"""
    fm_lines, body_lines = _split_frontmatter_lines(text)
    if fm_lines is None:
        raise ValueError('没有完整的 YAML frontmatter（需以 --- 开头、以 --- 行结束）')
    fields = {}
    for ln in fm_lines:
        kv = _single_line_value(ln)
        if kv is not None:
            fields.setdefault(kv[0], kv[1])
    name = fields.get("name")
    description = fields.get("description")
    if not name or not description:
        raise ValueError("frontmatter 里取不到 name 或 description（只支持单行 key: 值 / \"值\" / '值' 三种写法）")
    # 正文原样，仅去掉开头空行
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    body = "\n".join(body_lines).rstrip("\n")
    if "'''" in body:
        raise ValueError("正文包含 '''（三连单引号），无法安全写入 TOML 多行字面字符串")
    out = []
    out.append("# 由安装器从 kit/agents/zcode/%s.md 生成，勿手工修改" % name)
    out.append('name = "%s"' % _toml_basic_escape(name))
    out.append('description = "%s"' % _toml_basic_escape(description))
    out.append('sandbox_mode = "read-only"')
    out.append("developer_instructions = '''")
    out.append(body)
    out.extend(AGENT_CODEX_NOTE_LINES)
    out.append("'''")
    out.append("# google-agent-mode:managed")
    return "\n".join(out) + "\n"


MANAGED_MARK = "google-agent-mode:managed"


def is_managed_md(p: Path) -> bool:
    """末个非空行含 google-agent-mode:managed 视为我们装的提示词。"""
    try:
        lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return False
    return bool(lines) and MANAGED_MARK in lines[-1]


def probe_harnesses(t: dict) -> list:
    """无状态文件时按自标识标记探测 harnesses；两个都探测不到时仍返回 ["zcode", "codex"]。"""
    found = []
    zcode = False
    if t["commands_root"].is_dir() and \
            any(is_managed_md(p) for p in t["commands_root"].glob("mobile-*.md")):
        zcode = True
    if not zcode and t["agents_dir"].is_dir():
        zcode = any(p.is_file() for p in t["agents_dir"].glob("mobile-*.md"))
    if zcode:
        found.append("zcode")
    codex = False
    if t["agents_md"].is_file():
        try:
            codex = SNIPPET_START in t["agents_md"].read_text(encoding="utf-8")
        except OSError:
            codex = False
    if not codex and t["prompts_dir"].is_dir():
        codex = any(is_managed_md(p) for p in t["prompts_dir"].glob("mobile-*.md"))
    if not codex and t["codex_agents_dir"].is_dir():
        codex = any(is_managed_md(p) for p in t["codex_agents_dir"].glob("mobile-*.toml"))
    if codex:
        found.append("codex")
    return found or ["zcode", "codex"]


def cmd_codex_prompts(args):
    root = Path(args.kit).expanduser().resolve()
    manifest = load_manifest(root)
    cmd_dir = root / manifest["commands_dir"]
    out_dir = Path(args.out).expanduser().resolve()
    if not cmd_dir.is_dir():
        fail("命令目录不存在：%s" % cmd_dir)
    # 先做文件级冲突检查（任何写入之前）：已存在且无我们标记 → 外来文件
    conflicts = []
    pairs = []
    for md in sorted(cmd_dir.glob("*.md")):
        out = out_dir / ("mobile-%s.md" % md.stem)
        pairs.append((md, out))
        if out.exists() and not is_managed_md(out):
            conflicts.append(str(out))
    if conflicts and not args.force:
        print("检测到外来同名提示词，已中止、未写入任何文件（加 --force 会先改名为 <名称>.md.bak-<时间戳>）：",
              file=sys.stderr)
        for c in conflicts:
            print("  [Codex 提示词] %s（存在且不含 google-agent-mode:managed 标记）" % c, file=sys.stderr)
        sys.exit(1)
    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for md, out in pairs:
        if out.exists() and not is_managed_md(out):
            backup = out.parent / (out.name + ".bak-%s" % datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
            out.rename(backup)
            print("RENAME %s -> %s（--force 保留外来文件为备份）" % (out, backup))
        out.write_text(convert_command_md(md.read_text(encoding="utf-8")), encoding="utf-8")
        print("CONVERT %s -> %s" % (md, out))
        count += 1
    print("共转换 %d 个提示词" % count)
    return 0


def cmd_codex_agents(args):
    root = Path(args.kit).expanduser().resolve()
    manifest = load_manifest(root)
    agents_src = root / manifest["agents_zcode_dir"]
    out_dir = Path(args.out).expanduser().resolve()
    if not agents_src.is_dir():
        fail("子Agent 目录不存在：%s" % agents_src)
    # 先做文件级冲突检查（任何写入之前）：已存在且无我们标记 → 外来文件
    conflicts = []
    pairs = []
    for md in sorted(agents_src.glob("*.md")):
        out = out_dir / (md.stem + ".toml")
        pairs.append((md, out))
        if out.exists() and not is_managed_md(out):
            conflicts.append(str(out))
    if conflicts and not args.force:
        print("检测到外来同名子Agent文件，已中止、未写入任何文件（加 --force 会先改名为 <名称>.toml.bak-<时间戳>）：",
              file=sys.stderr)
        for c in conflicts:
            print("  [Codex 子Agent] %s（存在且不含 google-agent-mode:managed 标记）" % c, file=sys.stderr)
        sys.exit(1)
    # 先全部转换（纯文本操作，任何源文件非法都在写盘前报错）
    texts = []
    for md, _out in pairs:
        try:
            texts.append(convert_agent_md(md.read_text(encoding="utf-8")))
        except ValueError as e:
            fail("%s：%s" % (md, e))
    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for (md, out), text in zip(pairs, texts):
        if out.exists() and not is_managed_md(out):
            backup = out.parent / (out.name + ".bak-%s" % datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
            out.rename(backup)
            print("RENAME %s -> %s（--force 保留外来文件为备份）" % (out, backup))
        out.write_text(text, encoding="utf-8")
        print("CONVERT %s -> %s" % (md, out))
        count += 1
    print("共转换 %d 个子Agent" % count)
    return 0


# ---------------------------------------------------------------------------
# verify：目标表与 install.sh 保持一致
# ---------------------------------------------------------------------------

def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()


def target_table(root: Path, scope: str, project: Path) -> dict:
    manifest = load_manifest(root)
    home = Path.home()
    if scope == "user":
        t = {
            "skills_root": home / ".agents" / "skills",
            "commands_root": home / ".agents" / "commands" / "mobile",
            "agents_dir": home / ".zcode" / "agents",
            "agents_md": codex_home() / "AGENTS.md",
            "prompts_dir": codex_home() / "prompts",
            "codex_skills_root": home / ".agents" / "skills",  # 官方 Codex 用户级技能位置，与 ZCode 共用一份
            "codex_agents_dir": codex_home() / "agents",
            "codex_hooks_json": codex_home() / "hooks.json",
            "gam_hooks_dir": home / ".agents" / "gam-hooks",
            "zcode_config": home / ".zcode" / "cli" / "config.json",
            "state_file": home / ".agents" / "gam-install.json",
        }
    else:
        t = {
            "skills_root": project / ".agents" / "skills",
            "commands_root": project / ".agents" / "commands" / "mobile",
            "agents_dir": project / ".zcode" / "agents",
            "agents_md": project / "AGENTS.md",
            "prompts_dir": project / ".codex" / "prompts",
            "codex_skills_root": project / ".agents" / "skills",  # 与 ZCode 共用，只装一份
            "codex_agents_dir": project / ".codex" / "agents",
            "codex_hooks_json": project / ".codex" / "hooks.json",
            "gam_hooks_dir": project / ".agents" / "gam-hooks",
            "zcode_config": project / ".zcode" / "config.json",
            "state_file": project / ".agents" / "gam-install.json",
        }
    t["manifest"] = manifest
    t["kit"] = root / "kit"
    t["snippet"] = root / "adapters" / "codex" / "AGENTS.snippet.md"
    return t


def list_files(d: Path):
    if not d.is_dir():
        return []
    return sorted(p for p in d.rglob("*") if p.is_file() and not excluded(p))


def derive_entries(root: Path, t: dict, harnesses) -> list:
    """无状态文件时按目标表回退推导 (type, installed, source) 三元组。"""
    entries = []
    manifest = t["manifest"]
    if "zcode" in harnesses or "codex" in harnesses:
        for skill in manifest["skills"]:
            src = t["kit"] / "skills" / skill
            dst = t["skills_root"] / skill
            if dst.exists():
                entries.append({"type": "skill", "installed": str(dst), "source": str(src)})
        if t["commands_root"].is_dir():
            cmd_dir = root / manifest["commands_dir"]
            for md in sorted(t["commands_root"].glob("*.md")):
                entries.append({"type": "command", "installed": str(md),
                                "source": str(cmd_dir / md.name)})
        if t["agents_dir"].is_dir():
            for md in sorted(t["agents_dir"].glob("*.md")):
                src = t["kit"] / "agents" / "zcode" / md.name
                if src.is_file():
                    entries.append({"type": "agent", "installed": str(md), "source": str(src)})
    if "codex" in harnesses:
        shared_codex = t["codex_skills_root"] == t["skills_root"]
        seen = set()
        for skill in manifest["skills"]:
            src = t["kit"] / "skills" / skill
            dst = t["codex_skills_root"] / skill
            if shared_codex and skill in seen:
                continue
            seen.add(skill)
            if dst.exists() and not shared_codex:
                entries.append({"type": "codex_skill", "installed": str(dst), "source": str(src)})
        if t["prompts_dir"].is_dir():
            for md in sorted(t["prompts_dir"].glob("mobile-*.md")):
                base = md.name[len("mobile-"):]
                src_cmd = root / manifest["commands_dir"] / base
                if src_cmd.is_file():
                    entries.append({"type": "prompt", "installed": str(md), "source": str(src_cmd)})
        if t["codex_agents_dir"].is_dir():
            for toml_p in sorted(t["codex_agents_dir"].glob("*.toml")):
                src = t["kit"] / "agents" / "zcode" / (toml_p.stem + ".md")
                if src.is_file():
                    entries.append({"type": "codex_agent", "installed": str(toml_p), "source": str(src)})
    return entries


def diff_skill_dir(src: Path, dst: Path, out: list, label: str):
    src_files = {p.relative_to(src).as_posix() for p in list_files(src)}
    dst_files = {p.relative_to(dst).as_posix() for p in list_files(dst)}
    dst_files.discard(".gam-source")
    for rel in sorted(src_files | dst_files):
        s, d = src / rel, dst / rel
        key = "%s/%s" % (label, rel)
        if rel not in dst_files:
            out.append(("MISSING", key, "安装副本缺文件"))
        elif rel not in src_files:
            out.append(("EXTRA", key, "安装副本多出文件（kit 中已不存在）"))
        elif sha256_file(s) != sha256_file(d):
            out.append(("DRIFT", key, "sha256 不一致"))


def cmd_verify(args):
    root = (Path(args.root).expanduser().resolve() if args.root else default_root())
    scope = args.scope or "user"
    project = Path(args.project).expanduser().resolve() if args.project else Path.cwd().resolve()
    t = target_table(root, scope, project)
    state_path = t["state_file"]

    harnesses = ["zcode", "codex"]
    state = None
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            harnesses = state.get("harnesses", harnesses)
        except (ValueError, OSError) as e:
            print("WARN 状态文件不可读（%s），按标记回退识别" % e)
    else:
        print("WARN 未找到安装状态文件 %s，按目标表与标记回退识别" % state_path)
        harnesses = probe_harnesses(t)

    entries = []
    if state and isinstance(state.get("files"), list):
        entries = state["files"]
    else:
        entries = derive_entries(root, t, harnesses)

    problems = []
    checked = 0
    for e in entries:
        typ = e.get("type", "")
        ipath = Path(e["installed"])
        spath = Path(e["source"])
        if typ == "skill":
            if not ipath.is_dir():
                problems.append(("MISSING", str(ipath), "技能目录缺失"))
                continue
            diff_skill_dir(spath, ipath, problems, ipath.name)
            checked += 1
            continue
        if typ == "codex_skill":
            if not ipath.is_dir():
                problems.append(("MISSING", str(ipath), "Codex 技能目录缺失"))
                continue
            diff_skill_dir(spath, ipath, problems, ipath.name)
            checked += 1
            continue
        # 单文件类：command / agent / prompt / hook_script / git_hook
        if not ipath.is_file():
            problems.append(("MISSING", str(ipath), "安装文件缺失"))
            continue
        checked += 1
        if typ == "prompt":
            expect = convert_command_md(spath.read_text(encoding="utf-8"))
            if ipath.read_text(encoding="utf-8") != expect:
                problems.append(("DRIFT", str(ipath), "与转换后的 kit 命令不一致"))
            continue
        if typ == "codex_agent":
            if not spath.is_file():
                problems.append(("EXTRA", str(ipath), "kit 源已不存在"))
                continue
            try:
                expect = convert_agent_md(spath.read_text(encoding="utf-8"))
            except ValueError as e:
                problems.append(("DRIFT", str(ipath), "kit 子Agent 源无法转换（%s）" % e))
                continue
            if ipath.read_text(encoding="utf-8") != expect:
                problems.append(("DRIFT", str(ipath), "与转换后的 kit 子Agent 不一致"))
            continue
        if not spath.is_file():
            problems.append(("EXTRA", str(ipath), "kit 源已不存在"))
            continue
        if ipath.is_symlink():
            if Path(os.path.realpath(str(ipath))) != Path(os.path.realpath(str(spath))):
                problems.append(("DRIFT", str(ipath), "软链目标已改变"))
            continue
        if sha256_file(spath) != sha256_file(ipath):
            problems.append(("DRIFT", str(ipath), "sha256 不一致"))

    # AGENTS 片段
    if "codex" in harnesses and t["agents_md"].is_file():
        text = t["agents_md"].read_text(encoding="utf-8")
        n_start = text.count(SNIPPET_START)
        n_end = text.count(SNIPPET_END)
        if n_start != 1 or n_end != 1:
            problems.append(("DRIFT", str(t["agents_md"]),
                             "片段标记出现 %d/%d 次（期望各 1 次）" % (n_start, n_end)))
        else:
            block = text.split(SNIPPET_START, 1)[1].split(SNIPPET_END, 1)[0]
            expect = t["snippet"].read_text(encoding="utf-8")
            expect_block = expect.split(SNIPPET_START, 1)[1].split(SNIPPET_END, 1)[0]
            if block != expect_block:
                problems.append(("DRIFT", str(t["agents_md"]), "片段内容与源不一致"))
            checked += 1
    elif "codex" in harnesses and not t["agents_md"].is_file():
        problems.append(("MISSING", str(t["agents_md"]), "AGENTS.md 不存在或无片段"))

    # 钩子脚本
    if state and state.get("hooks", {}).get("installed"):
        hooks_src = t["kit"] / t["manifest"]["hooks_dir"] / "scripts"
        ghd = t["gam_hooks_dir"]
        if not ghd.is_dir():
            problems.append(("MISSING", str(ghd), "钩子目录缺失"))
        elif hooks_src.is_dir():
            diff_skill_dir(hooks_src, ghd, problems, "gam-hooks")

    # Codex hooks.json
    if state and state.get("codex_hooks", {}).get("installed"):
        codex_hooks = state["codex_hooks"]
        hp = Path(codex_hooks["config"]) if codex_hooks.get("config") else t["codex_hooks_json"]
        if not hp.is_file():
            problems.append(("MISSING", str(hp), "Codex hooks.json 缺失"))
        else:
            try:
                hooks_data = json.loads(hp.read_text(encoding="utf-8"))
            except ValueError as e:
                problems.append(("DRIFT", str(hp), "JSON 解析失败（%s）" % e))
            else:
                n_gam = 0
                events = hooks_data.get("hooks", {})
                if isinstance(events, dict):
                    for handlers in events.values():
                        if not isinstance(handlers, list):
                            continue
                        for entry in handlers:
                            if not isinstance(entry, dict):
                                continue
                            for h in entry.get("hooks", []) or []:
                                if isinstance(h, dict) and str(h.get("statusMessage", "")).startswith("gam:"):
                                    n_gam += 1
                expected = codex_hooks.get("gam_entries")
                if expected is None or n_gam != expected:
                    problems.append(("DRIFT", str(hp),
                                     "gam: 钩子条目数 %d 与期望 %s 不一致" % (n_gam, expected)))

    # 汇总
    print("== gam_sync verify（root=%s scope=%s project=%s）" % (root, scope, project if scope == "project" else "-"))
    print("已核对 %d 项" % checked)
    if problems:
        for kind, key, why in problems:
            print("%s %s：%s" % (kind, key, why))
        print("结果：漂移/缺失 %d 项" % len(problems))
        return 1
    print("结果：与 kit 一致，无漂移")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog=TOOL, description="Google Agent Mode kit 同步/校验工具")
    sub = ap.add_subparsers(dest="command")

    p_build = sub.add_parser("build", help="kit → adapters 生成插件包与 marketplace")
    p_build.add_argument("--root", help="套件根目录（默认 GAM_ROOT 或脚本上级）")

    p_verify = sub.add_parser("verify", help="校验已安装副本与 kit 是否一致")
    p_verify.add_argument("--root", help="套件根目录")
    p_verify.add_argument("--scope", choices=["user", "project"], default=None)
    p_verify.add_argument("--project", help="project 级项目目录（默认当前目录）")

    p_cp = sub.add_parser("codex-prompts", help="kit 命令转 Codex 平铺提示词")
    p_cp.add_argument("--kit", required=True, help="套件根目录")
    p_cp.add_argument("--out", required=True, help="输出目录")
    p_cp.add_argument("--force", action="store_true",
                      help="外来同名提示词先改名为 <名称>.md.bak-<时间戳> 再写入")

    p_ca = sub.add_parser("codex-agents", help="kit 子Agent 转 Codex TOML")
    p_ca.add_argument("--kit", required=True, help="套件根目录")
    p_ca.add_argument("--out", required=True, help="输出目录")
    p_ca.add_argument("--force", action="store_true",
                      help="外来同名子Agent文件先改名为 <名称>.toml.bak-<时间戳> 再写入")

    args = ap.parse_args(argv)
    if args.command == "build":
        return cmd_build(args)
    if args.command == "verify":
        return cmd_verify(args)
    if args.command == "codex-prompts":
        return cmd_codex_prompts(args)
    if args.command == "codex-agents":
        return cmd_codex_agents(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
