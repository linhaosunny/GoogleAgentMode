#!/usr/bin/env python3
"""gam_gate.py — mobile-guard L2 确定性关卡 CLI。

用法：
  gate detect [--project DIR] [--json]
  gate list   [--project DIR]
  gate run    [--project DIR] [--level fast|commit|push|full]
              [--only N1,N2] [--json]
  gate run    --project DIR --report PATH --task-id ID --commit FULL_SHA
              [--level ...] [--only ...] [--json]   # 显式交接报告
  gate protect check --path PATH
  gate protect init

退出码（run）：0=无 FAIL（SKIP 允许）；1=≥1 FAIL；2=用法/内部错误。

显式交接报告（--report/--task-id/--commit 三项必须齐全）：
  - 报告单独原子发布（同目录临时文件 + 硬链接，排他不覆盖）；
  - 绑定 --project 的 Git 根工作区：--commit 须等于完整 HEAD SHA，
    执行前后 HEAD 一致且跟踪文件无未提交改动；
  - 不写默认报告 <项目>/.agent/gate/last-run.json，也不更新失败计数；
  - 相对 --report 路径以当前命令工作目录为准；
  - 关卡真实 FAIL 也照常发布报告（保留失败结果）；用法/绑定校验失败
    （含路径冲突、错误 SHA、缺参数）不发布并退出 2。
"""

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from platforms import common, ios, android, harmonyos, h5  # noqa: E402

PLATFORM_MODULES = {
    "ios": ios,
    "android": android,
    "harmonyos": harmonyos,
    "h5": h5,
}
PLATFORM_PRIORITY = ["ios", "android", "harmonyos", "h5"]

VALID_LEVELS = ("fast", "commit", "push", "full")
LEVEL_ALIASES = {"full": "push"}

# 关卡档位与说明（tier = 该关卡从哪一档开始跑）
GATE_TIERS = {
    "secrets-scan": "fast",
    "protected-config-integrity": "fast",
    "lockfile-integrity": "fast",
    "test-modification": "fast",
    "compile": "commit",
    "lint": "commit",
    "unit-test": "push",
}
GATE_DESCRIPTIONS = {
    "secrets-scan": "按 rules/secrets.patterns.json 扫描硬编码密钥与敏感文件",
    "protected-config-integrity": "校验关卡配置 sha256 清单，防止关卡配置被篡改",
    "lockfile-integrity": "校验依赖锁文件存在且与声明一致",
    "test-modification": "检测测试文件改动是否引入跳过/禁用标记",
    "compile": "确定性编译关卡",
    "unit-test": "运行单元测试（固定输入）",
    "lint": "运行静态检查（平台有配置时才跑）",
}
PLATFORM_GATE_ATTR = {
    "compile": "compile_gate",
    "unit-test": "unit_test_gate",
    "lint": "lint_gate",
    "lockfile-integrity": "lockfile_gate",
}
UNIVERSAL_GATES = {
    "secrets-scan": common.secrets_scan_gate,
    "protected-config-integrity": common.protected_config_integrity_gate,
    "test-modification": common.test_modification_gate,
}
ALL_GATE_ORDER = [
    "protected-config-integrity", "secrets-scan", "lockfile-integrity",
    "test-modification", "compile", "lint", "unit-test",
]
RETRY_LIMIT = 3
STREAK_FILE = ".agent/gate/fail-streak.json"
REPORT_FILE = ".agent/gate/last-run.json"
OVERRIDE_FILE = ".gam/gate.override.json"


class InternalError(Exception):
    pass


# ---------------------------------------------------------------------------
# 公共解析
# ---------------------------------------------------------------------------

def resolve_project(args_value, tolerate_missing=False):
    raw = args_value or os.environ.get("ZCODE_PROJECT_DIR") or os.getcwd()
    path = Path(raw).expanduser()
    resolved = Path(os.path.abspath(str(path)))
    if not resolved.is_dir():
        if tolerate_missing:
            return resolved
        raise common.UsageError("项目目录不存在: %s" % resolved)
    return resolved


def detect_platform(project):
    for pid in PLATFORM_PRIORITY:
        signals = PLATFORM_MODULES[pid].match(project)
        if signals:
            return pid, signals
    return "unknown", []


def load_cfg():
    cfg = common.load_json(common.CONFIG_PATH)
    if "levels" not in cfg or "platforms" not in cfg:
        raise common.UsageError("gate.config.json 结构不完整（缺 levels/platforms）")
    return cfg


def apply_override(cfg, project, handover=None):
    """项目根 .gam/gate.override.json 只允许覆盖平台关卡 cmd 等参数。

    不得关闭 secrets-scan 与 protected-config-integrity。
    """
    override_path = project / OVERRIDE_FILE
    if handover is not None:
        content = handover["override"]
        if content is None:
            return cfg
        override = json.loads(content.decode("utf-8"))
    else:
        if not override_path.is_file():
            return cfg
        override = common.load_json(override_path)
    if not isinstance(override, dict):
        raise common.UsageError("关卡覆盖文件必须包含 JSON 对象")
    if "levels" in override:
        raise common.UsageError(
            ".gam/gate.override.json 不允许覆盖 levels（不得关闭 secrets-scan 与 protected-config-integrity）")
    merged = json.loads(json.dumps(cfg))
    for pid, section in (override.get("platforms") or {}).items():
        target = merged.setdefault("platforms", {}).setdefault(pid, {})
        for key, value in section.items():
            if key == "compile":  # cmd 覆盖：compile→compile，unit-test→unit-test
                target.setdefault("compile", {}).update(value)
            else:
                target.setdefault(key, {}).update(value)
    return merged


def resolve_gate_order(cfg, level, only):
    level_key = LEVEL_ALIASES.get(level, level)
    gate_ids = list((cfg.get("levels") or {}).get(level_key) or [])
    if not gate_ids:
        raise common.UsageError("级别 %s 未定义任何关卡" % level_key)
    valid = set(GATE_TIERS)
    if only:
        wanted = [x.strip() for x in only.split(",") if x.strip()]
        unknown = [w for w in wanted if w not in valid]
        if unknown:
            raise common.UsageError("未知关卡: %s（可选: %s）"
                                    % (", ".join(unknown), ", ".join(sorted(valid))))
        return [g for g in ALL_GATE_ORDER if g in set(wanted)]
    return gate_ids


# ---------------------------------------------------------------------------
# detect / list
# ---------------------------------------------------------------------------

def cmd_detect(args):
    project = resolve_project(args.project, tolerate_missing=True)
    if project.is_dir():
        platform, signals = detect_platform(project)
        module = PLATFORM_MODULES.get(platform)
        toolchain = module.toolchain(project) if module else {}
    else:
        platform, signals, toolchain = "unknown", [], {}
    payload = {
        "project": str(project),
        "platform": platform,
        "signals": signals,
        "toolchain": toolchain,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("项目: %s" % project)
        print("平台: %s" % platform)
        print("signals:")
        if signals:
            for s in signals:
                print("  - %s" % s)
        else:
            print("  (无)")
        print("toolchain:")
        if toolchain:
            for name, info in sorted(toolchain.items()):
                if info.get("available"):
                    print("  %s: %s" % (name, info.get("path")))
                else:
                    print("  %s: 未安装" % name)
        else:
            print("  (无)")
    return 0


def cmd_list(args):
    project = resolve_project(args.project)
    platform, _ = detect_platform(project)
    print("平台: %s" % platform)
    if platform == "unknown":
        print("未知平台，未定义关卡。")
        return 0
    module = PLATFORM_MODULES[platform]
    notes = getattr(module, "GATE_NOTES", {})
    rows = []
    for gid in ALL_GATE_ORDER:
        desc = GATE_DESCRIPTIONS.get(gid, "")
        note = notes.get(gid)
        if note:
            desc = "%s（%s）" % (desc, note)
        rows.append((gid, GATE_TIERS.get(gid, "-"), desc))
    width = max(len(r[0]) for r in rows) + 2
    print("%s%s说明" % ("名称".ljust(width), "档位".ljust(9)))
    print("-" * (width + 9 + 20))
    for gid, tier, desc in rows:
        print("%s%s%s" % (gid.ljust(width), tier.ljust(9), desc))
    return 0


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------

def committed_override(project, git_root, commit):
    """Verify and return the committed override bytes used by a handover run."""
    project_root = project.resolve()
    override = project_root / OVERRIDE_FILE
    relative = override.relative_to(git_root.resolve()).as_posix()
    code, entry = common.run_git(
        git_root, ["--literal-pathspecs", "ls-tree", commit, "--", relative]
    )
    if code:
        raise common.UsageError("无法读取候选提交的关卡覆盖：%s" % override)
    if not entry and not os.path.lexists(str(override)):
        return None
    fields = entry.split("\t", 1)[0].split()
    if len(fields) != 3 or fields[0] not in ("100644", "100755"):
        raise common.UsageError("交接报告要求提交关卡覆盖文件：%s" % override)
    if not override.is_file() or override.resolve() != override:
        raise common.UsageError("交接工作区的关卡覆盖必须是常规文件：%s" % override)
    committed = subprocess.run(
        ["git", "-C", str(git_root), "cat-file", "blob", fields[2]],
        capture_output=True, timeout=30, check=True,
    ).stdout
    if override.read_bytes() != committed:
        raise common.UsageError("工作区关卡覆盖与候选提交内容不一致：%s" % override)
    return committed


def parse_explicit_args(args, project):
    """解析 --report/--task-id/--commit 三元组；未提供任一项 → None。

    提供了但三项不齐、格式错误、或工作区绑定校验失败 → UsageError（退出 2）。
    """
    values = {"report": args.report, "task-id": args.task_id,
              "commit": args.commit}
    present = [k for k, v in values.items() if v is not None]
    if not present:
        return None
    missing = [k for k in ("report", "task-id", "commit") if k not in present]
    if missing:
        raise common.UsageError(
            "--report/--task-id/--commit 必须三项齐全才能生成显式交接报告"
            "（缺少: %s）" % ", ".join(missing))
    task_id = str(args.task_id).strip()
    if not task_id:
        raise common.UsageError("--task-id 不能为空")
    if not str(args.report).strip():
        raise common.UsageError("--report 不能为空")
    commit = str(args.commit).strip().lower()
    if not common.FULL_SHA_RE.match(commit):
        raise common.UsageError(
            "--commit 必须是完整 Git SHA（40/64 位十六进制）: %r" % args.commit)

    git_root = common.git_workspace_root(project)
    if git_root is None:
        raise common.UsageError(
            "显式报告只绑定 --project 的 Git 根工作区（当前不是可用的"
            " Git 工作区）: %s" % project)
    head = common.git_head_full(git_root)
    if head is None:
        raise common.UsageError("无法读取 Git HEAD: %s" % git_root)
    if head != commit:
        raise common.UsageError(
            "--commit 与实际检出 HEAD 不符（期望 %s，实际 %s），"
            "拒绝作为交付证据" % (commit, head))
    dirty = common.git_tracked_dirty(git_root)
    if dirty is None:
        raise common.UsageError("无法确认跟踪文件状态: %s" % git_root)
    if dirty:
        raise common.UsageError(
            "跟踪文件存在未提交改动（%d 项，如 %s）；先提交或恢复后再生成"
            "显式报告" % (len(dirty), dirty[0]))

    override = committed_override(project, git_root, head)
    report_path = common.resolve_explicit_report_path(args.report)
    reserved_outputs = (REPORT_FILE, STREAK_FILE, ".agent/gate/stop-hook.state.json",
                        ".agent/gate/stop-hook.state.json.tmp")
    common.check_explicit_report_path(
        report_path, git_root, reserved_outputs)
    if os.path.lexists(str(report_path)):
        raise common.UsageError("报告路径已存在，拒绝覆盖: %s" % report_path)
    return {
        "task_id": task_id,
        "commit": head,
        "report_path": report_path,
        "git_root": git_root,
        "override": override,
    }


def verify_explicit_workspace(request, project):
    """关卡执行后的复核：HEAD 未变、跟踪文件仍无未提交改动。"""
    override = committed_override(project, request["git_root"], request["commit"])
    if override != request["override"]:
        raise common.UsageError("关卡执行期间覆盖配置发生变化")
    head_after = common.git_head_full(request["git_root"])
    if head_after is None or head_after != request["commit"]:
        raise common.UsageError(
            "关卡执行期间 HEAD 发生变化（%s → %s），拒绝发布交接报告"
            % (request["commit"], head_after))
    dirty = common.git_tracked_dirty(request["git_root"])
    if dirty is None:
        raise common.UsageError("无法复核跟踪文件状态: %s" % request["git_root"])
    if dirty:
        raise common.UsageError(
            "关卡执行后跟踪文件出现未提交改动（%d 项，如 %s），"
            "拒绝发布交接报告" % (len(dirty), dirty[0]))

def execute_gate(gate_id, platform, module, project, cfg):
    """执行单个关卡；返回 (GateOutcome, internal_error)。"""
    try:
        if gate_id in UNIVERSAL_GATES:
            outcome = UNIVERSAL_GATES[gate_id](project, cfg)
        elif platform == "unknown":
            outcome = common.GateOutcome(common.STATUS_SKIP,
                                         reason="未知平台，无平台关卡实现")
        else:
            outcome = getattr(module, PLATFORM_GATE_ATTR[gate_id])(project, cfg)
        return outcome, False
    except common.UsageError as e:
        return (common.GateOutcome(common.STATUS_FAIL,
                                   reason="USAGE_ERROR: %s" % e), True)
    except Exception as e:  # 关卡实现自身异常 → 内部错误
        body = "INTERNAL_ERROR: %s: %s\n%s" % (e.__class__.__name__, e,
                                               traceback.format_exc())
        return (common.GateOutcome(common.STATUS_FAIL, reason="INTERNAL_ERROR",
                                   log=body), True)


def update_streaks(project, results):
    """连续失败计数：同一关卡连续失败达到上限时提示停止重试。"""
    streak_path = project / STREAK_FILE
    streaks = {}
    if streak_path.is_file():
        try:
            streaks = json.loads(streak_path.read_text(encoding="utf-8"))
        except ValueError:
            streaks = {}
    warned = []
    for r in results:
        gid = r["id"]
        if r["status"] == common.STATUS_FAIL:
            streaks[gid] = int(streaks.get(gid, 0)) + 1
            if streaks[gid] >= RETRY_LIMIT:
                warned.append((gid, streaks[gid]))
        else:
            streaks.pop(gid, None)
    streak_path.parent.mkdir(parents=True, exist_ok=True)
    streak_path.write_text(json.dumps(streaks, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    return warned


def cmd_run(args):
    project = resolve_project(args.project)
    cfg = load_cfg()
    level = (args.level or "fast").lower()
    if level not in VALID_LEVELS:
        raise common.UsageError("非法级别 %r（可选: fast|commit|push|full）" % args.level)
    explicit = parse_explicit_args(args, project)
    cfg = apply_override(cfg, project, explicit)
    platform, signals = detect_platform(project)
    module = PLATFORM_MODULES.get(platform)
    order = resolve_gate_order(cfg, level, args.only)

    results = []
    tampered = False
    internal_error = False
    for gate_id in order:
        if tampered:
            results.append({
                "id": gate_id, "tier": GATE_TIERS.get(gate_id, "-"),
                "status": common.STATUS_SKIP,
                "reason": "关卡配置被篡改，中止后续关卡",
                "cmd": None, "exit_code": None, "duration_ms": 0,
                "log_tail": "",
            })
            continue
        outcome, err = execute_gate(gate_id, platform, module, project, cfg)
        internal_error = internal_error or err
        results.append({
            "id": gate_id,
            "tier": GATE_TIERS.get(gate_id, "-"),
            "status": outcome.status,
            "reason": outcome.reason,
            "cmd": outcome.cmd,
            "exit_code": outcome.exit_code,
            "duration_ms": outcome.duration_ms or 0,
            "log_tail": outcome.log_tail(),
        })
        if gate_id == "protected-config-integrity" and \
           outcome.status == common.STATUS_FAIL:
            tampered = True

    summary = {
        "total": len(results),
        "pass": sum(1 for r in results if r["status"] == common.STATUS_PASS),
        "fail": sum(1 for r in results if r["status"] == common.STATUS_FAIL),
        "skip": sum(1 for r in results if r["status"] == common.STATUS_SKIP),
    }
    exit_code = 2 if internal_error else (1 if summary["fail"] else 0)

    if explicit:
        # 显式交接报告：复核工作区后单独原子发布；不写默认 last-run.json，
        # 也不更新失败计数（重试计数属于通用工作流，交接运行只产证据）。
        verify_explicit_workspace(explicit, project)
        report = {
            "version": 2,
            "kind": "mobile-guard-handover",
            "tool": "mobile-guard",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "project": str(project),
            "git_root": str(explicit["git_root"]),
            "platform": platform,
            "signals": signals,
            "level": level,
            "task_id": explicit["task_id"],
            "commit": explicit["commit"],
            "workspace_verification": {
                "commit_matches_head": True,
                "tracked_clean_before": True,
                "tracked_clean_after": True,
            },
            "gates": [{key: gate[key] for key in ("id", "tier", "status", "exit_code", "duration_ms")}
                      for gate in results],
            "diagnostics": "omitted",
            "summary": summary,
            "exit_code": exit_code,
        }
        report_path = common.publish_report_exclusive(
            explicit["report_path"],
            json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        report["report_path"] = str(report_path)
    else:
        warned = update_streaks(project, results)
        report_path = project / REPORT_FILE
        report = {
            "version": 1,
            "tool": "mobile-guard",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "project": str(project),
            "platform": platform,
            "signals": signals,
            "level": level,
            "gates": results,
            "summary": summary,
            "retry_limit": RETRY_LIMIT,
            "retry_warnings": [{"gate": g, "streak": n} for (g, n) in warned],
            "exit_code": exit_code,
        }
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        report["report_path"] = str(report_path)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human_run(report, report_path)
    return exit_code


def print_human_run(report, report_path):
    print("== mobile-guard run ==")
    print("项目: %s" % report["project"])
    if report.get("kind") == "mobile-guard-handover":
        print("交接: task_id=%s commit=%s" % (report.get("task_id"),
                                              report.get("commit")))
    print("平台: %s  级别: %s" % (report["platform"], report["level"]))
    print("-" * 72)
    for g in report["gates"]:
        line = "[%s] %s (%s) %sms" % (g["status"], g["id"], g["tier"],
                                      g["duration_ms"])
        if g.get("reason"):
            line += "  %s" % g["reason"]
        print(line)
        if g.get("cmd"):
            print("       cmd: %s" % g["cmd"])
        if g["status"] == common.STATUS_FAIL and g.get("log_tail"):
            print("       ---- 原始日志（末尾 %d 行）----" % common.LOG_TAIL_LINES)
            for log_line in g["log_tail"].splitlines()[-common.LOG_TAIL_LINES:]:
                print("       | " + log_line)
            print("       ----------------------------------------")
    print("-" * 72)
    s = report["summary"]
    print("汇总: 共 %d | PASS %d | FAIL %d | SKIP %d → 退出码 %d"
          % (s["total"], s["pass"], s["fail"], s["skip"], report["exit_code"]))
    for w in report.get("retry_warnings") or []:
        print("警告: 关卡 %s 已连续失败 %d 次（上限 %d）：停止重试，如实上报。"
              % (w["gate"], w["streak"], report["retry_limit"]))
    print("报告: %s" % report_path)


# ---------------------------------------------------------------------------
# protect
# ---------------------------------------------------------------------------

def is_protected_path(path_str):
    raw = Path(os.path.expanduser(path_str))
    candidates = [Path(os.path.abspath(str(raw)))]
    try:
        candidates.append(Path(os.path.realpath(str(raw))))
    except OSError:
        pass
    for cand in candidates:
        if "kit" in cand.parts and "hooks" in cand.parts:
            segs = list(cand.parts)
            for i, seg in enumerate(segs):
                if seg == "kit" and i + 1 < len(segs) and segs[i + 1] == "hooks":
                    return True
        for cand_resolved in candidates:
            try:
                rel = cand_resolved.relative_to(common.SKILL_DIR)
            except ValueError:
                continue
            rp = rel.as_posix()
            if rp == "gate.config.json" or rp == ".gam-protected.sha256" or \
               rp.startswith("rules/") or rp.startswith("scripts/"):
                return True
    return False


def cmd_protect(args):
    if args.protect_command == "init":
        count = common.write_manifest()
        print("已生成受保护清单: %s（%d 个文件）" % (common.MANIFEST_PATH, count))
        print("注意：该命令仅应由人类在评审后执行。")
        return 0
    # check
    if not args.path:
        raise common.UsageError("protect check 需要 --path PATH")
    if is_protected_path(args.path):
        print("PROTECTED: %s" % args.path)
        return 1
    print("NOT PROTECTED: %s" % args.path)
    return 0


# ---------------------------------------------------------------------------
# main / argparse
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="gate", description="mobile-guard L2 确定性关卡 CLI")
    sub = parser.add_subparsers(dest="command")

    p_detect = sub.add_parser("detect", help="探测项目平台与工具链")
    p_detect.add_argument("--project", default=None)
    p_detect.add_argument("--json", action="store_true")
    p_detect.set_defaults(func=cmd_detect)

    p_list = sub.add_parser("list", help="列出该平台的关卡")
    p_list.add_argument("--project", default=None)
    p_list.set_defaults(func=cmd_list)

    p_run = sub.add_parser("run", help="执行关卡")
    p_run.add_argument("--project", default=None)
    p_run.add_argument("--level", default=None,
                       help="fast|commit|push|full（full 为 push 别名）")
    p_run.add_argument("--only", default=None,
                       help="只跑指定关卡，逗号分隔，如 secrets-scan,lint")
    p_run.add_argument("--report", default=None,
                       help="显式交接报告路径（须与 --task-id/--commit 三项齐全；"
                            "相对路径以当前命令工作目录为准；原子排他发布）")
    p_run.add_argument("--task-id", default=None,
                       help="交接任务 ID（如 Multica Issue ID，写入报告身份）")
    p_run.add_argument("--commit", default=None,
                       help="完整 Git HEAD SHA（40/64 位十六进制），须与检出一致")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_protect = sub.add_parser("protect", help="受保护文件管理")
    p_sub = p_protect.add_subparsers(dest="protect_command")
    p_check = p_sub.add_parser("check", help="检查路径是否属于受保护集合")
    p_check.add_argument("--path", required=True)
    p_check.set_defaults(func=cmd_protect)
    p_init = p_sub.add_parser("init",
                              help="重建受保护清单（仅人类在评审后执行）")
    p_init.set_defaults(func=cmd_protect)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    if args.command == "protect" and not getattr(args, "protect_command", None):
        parser.parse_args(["protect", "--help"])
        return 2
    try:
        return args.func(args)
    except common.UsageError as e:
        print("用法/配置错误: %s" % e, file=sys.stderr)
        return 2
    except Exception as e:  # 顶层内部错误
        print("内部错误: %s: %s" % (e.__class__.__name__, e), file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
