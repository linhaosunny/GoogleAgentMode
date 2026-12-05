#!/usr/bin/env python3
"""pr_split.py — 大 PR 度量与拆分顺序建议（mobile-review · pr 模式）。

按 `git merge-base HEAD <base>` 求公共祖先，再用 `git diff --numstat
<merge-base>...HEAD` 统计改动，按顶层目录/模块聚合改动行数与文件数，
输出表格、超阈值标志（默认 >400 行改动或 >10 文件）以及按
"核心 → 功能 → UI → 测试" 依赖顺序的拆分建议。

仅输出报告，不判定成败：度量与建议正常时退出码恒为 0；
git 命令失败等环境错误时打印原因并退出 1。

用法:
    python3 pr_split.py --base <branch> [--repo DIR] [--max-loc 400] [--max-files 10] [--json]
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import OrderedDict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 拆分层级（依赖顺序）：核心 → 功能 → UI → 测试；无法归类的放"其他"
LAYERS = ("核心", "功能", "UI", "测试", "其他")

_LAYER_KEYWORDS = (
    ("测试", ("test", "spec", "androidtest", "unittest", "xctest", "espresso", "fixture")),
    ("UI", ("ui/", "view", "screen", "component", "widget", "fragment", "layout",
            "res/", "assets/", "arkui", "pages/", "pages", "storyboard", "xib",
            "compose", "css", "styles")),
    ("功能", ("feature", "module", "domain", "api", "service", "scenes",
             "abilities", "capability")),
    ("核心", ("core", "common", "lib", "utils", "foundation", "base", "network",
             "storage", "data", "model", "kit", "shared", "platform")),
)


def fail(message):
    sys.stderr.write("pr_split.py: 错误: %s\n" % message)
    sys.exit(1)


def run_git(repo, args):
    cmd = ["git", "-C", repo] + args
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        fail("找不到 git 命令，请确认已安装 git。")
    if proc.returncode != 0:
        fail("git %s 执行失败：%s" % (" ".join(args), proc.stderr.strip() or proc.stdout.strip()))
    return proc.stdout


def resolve_merge_base(repo, base):
    """求 HEAD 与 base 的 merge-base。"""
    out = run_git(repo, ["merge-base", "HEAD", base]).strip()
    if not out:
        fail("无法计算 HEAD 与 %s 的 merge-base。" % base)
    return out.splitlines()[0]


def parse_numstat(diff_output):
    """解析 `git diff --numstat` 输出 → [(path, added, deleted, binary)]。"""
    entries = []
    for line in diff_output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added_s, deleted_s = parts[0], parts[1]
        path = parts[-1]
        # 重命名路径形如 "old{ => new}" 或 "old => new"，取展示名即可
        if added_s == "-" and deleted_s == "-":
            entries.append((path, 0, 0, True))
        else:
            try:
                entries.append((path, int(added_s), int(deleted_s), False))
            except ValueError:
                continue
    return entries


def top_module(path):
    """顶层目录/模块：取第一段路径；根目录散文件归入 (根目录文件)。"""
    head = path.split("/")[0]
    if "/" not in path:
        return "(根目录文件)"
    return head


def classify(path):
    """按路径关键词把模块归入 拆分层级（按路径段前缀匹配，避免子字符串误伤）。"""
    segments = path.lower().replace("\\", "/").split("/")
    for layer, keywords in _LAYER_KEYWORDS:
        for kw in keywords:
            base = kw.rstrip("/") if kw.endswith("/") else kw
            if any(seg.startswith(base) for seg in segments):
                return layer
    return "其他"


def aggregate(entries):
    modules = OrderedDict()
    for path, added, deleted, binary in entries:
        key = top_module(path)
        bucket = modules.setdefault(key, {
            "files": 0, "insertions": 0, "deletions": 0, "binary": 0,
            "layer_votes": {},
        })
        bucket["files"] += 1
        bucket["insertions"] += added
        bucket["deletions"] += deleted
        if binary:
            bucket["binary"] += 1
        layer = classify(path)
        bucket["layer_votes"][layer] = bucket["layer_votes"].get(layer, 0) + 1
    # 按改动量降序
    ordered = sorted(
        modules.items(),
        key=lambda kv: (kv[1]["insertions"] + kv[1]["deletions"], kv[1]["files"]),
        reverse=True,
    )
    result = OrderedDict()
    for key, stat in ordered:
        votes = stat.pop("layer_votes")
        # 模块层级 = 内部文件投票多数（平票按 LAYERS 优先序）
        layer = min(votes.items(),
                    key=lambda kv: (-kv[1], LAYERS.index(kv[0])))[0]
        stat["layer"] = layer
        result[key] = stat
    return result


def build_report(modules, totals, exceeds, reasons, max_loc, max_files, base, merge_base):
    table_rows = []
    for module, stat in modules.items():
        layer = stat["layer"]
        table_rows.append({
            "module": module,
            "files": stat["files"],
            "insertions": stat["insertions"],
            "deletions": stat["deletions"],
            "changed_lines": stat["insertions"] + stat["deletions"],
            "binary_files": stat["binary"],
            "layer": layer,
        })

    order = OrderedDict((layer, []) for layer in LAYERS)
    for row in table_rows:
        order[row["layer"]].append(row["module"])
    suggested = [
        {"layer": layer, "modules": order[layer]}
        for layer in LAYERS if order[layer]
    ]

    return {
        "base": base,
        "merge_base": merge_base,
        "threshold": {"max_loc": max_loc, "max_files": max_files},
        "total": totals,
        "exceeds": exceeds,
        "exceeds_reasons": reasons,
        "modules": table_rows,
        "suggested_split_order": suggested,
    }


def print_text(report):
    width = max([len(r["module"]) for r in report["modules"]] + [len("模块")])
    header = "%-*s  %6s  %7s  %7s  %6s  %4s" % (
        width, "模块", "文件数", "+新增", "-删除", "合计", "二进制")
    print(header)
    print("-" * len(header))
    for row in report["modules"]:
        binary = str(row["binary_files"]) if row["binary_files"] else "-"
        print("%-*s  %6d  %7d  %7d  %6d  %4s" % (
            width, row["module"], row["files"], row["insertions"],
            row["deletions"], row["changed_lines"], binary))
    total = report["total"]
    print("-" * len(header))
    print("%-*s  %6d  %7d  %7d  %6d" % (
        width, "合计", total["files"], total["insertions"],
        total["deletions"], total["changed_lines"]))

    print()
    print("阈值: 改动行数 >%d 或 文件数 >%d" % (
        report["threshold"]["max_loc"], report["threshold"]["max_files"]))
    if report["exceeds"]:
        print("状态: 超阈值 — %s" % "；".join(report["exceeds_reasons"]))
        print("先回答两个问题: 该不该这么大？能否拆成 <=10 个更小的 PR？")
        print("建议拆分顺序（按依赖顺序）: 核心 -> 功能 -> UI -> 测试")
        for item in report["suggested_split_order"]:
            print("  %s: %s" % (item["layer"], ", ".join(item["modules"])))
        print("参照 assets/review-report.md 给出逐 PR 方案；"
              "可视化/语音导览用 repo-walkthrough 技能。")
    else:
        print("状态: 未超阈值，无需强制拆分。")


def main():
    parser = argparse.ArgumentParser(
        description="大 PR 度量与拆分顺序建议（仅报告，正常退出码 0）。")
    parser.add_argument("--base", required=True, help="对比基准分支/提交")
    parser.add_argument("--repo", default=os.getcwd(), help="仓库目录（默认当前目录）")
    parser.add_argument("--max-loc", type=int, default=400, help="改动行数阈值（默认 400）")
    parser.add_argument("--max-files", type=int, default=10, help="文件数阈值（默认 10）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args()

    repo = os.path.abspath(args.repo)
    if not os.path.isdir(os.path.join(repo, ".git")) and \
            subprocess.run(["git", "-C", repo, "rev-parse", "--git-dir"],
                           capture_output=True).returncode != 0:
        fail("%s 不是 git 仓库。" % repo)

    merge_base = resolve_merge_base(repo, args.base)
    diff_output = run_git(repo, ["diff", "--numstat", "%s...HEAD" % merge_base])
    entries = parse_numstat(diff_output)
    if not entries:
        fail("HEAD 与 %s (merge-base %s) 之间没有可统计的改动。" % (args.base, merge_base))

    totals = {
        "files": len(entries),
        "insertions": sum(e[1] for e in entries),
        "deletions": sum(e[2] for e in entries),
        "changed_lines": sum(e[1] + e[2] for e in entries),
        "binary_files": sum(1 for e in entries if e[3]),
    }
    reasons = []
    if totals["changed_lines"] > args.max_loc:
        reasons.append("%d 行改动 > %d" % (totals["changed_lines"], args.max_loc))
    if totals["files"] > args.max_files:
        reasons.append("%d 个文件 > %d" % (totals["files"], args.max_files))
    exceeds = bool(reasons)

    report = build_report(aggregate(entries), totals, exceeds, reasons,
                          args.max_loc, args.max_files, args.base, merge_base)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("base=%s  merge-base=%s" % (args.base, merge_base[:12]))
        print_text(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
