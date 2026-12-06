#!/usr/bin/env python3
"""Verify the identity and required PASS results of a role handover report."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


def verify(args):
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", args.commit):
        raise ValueError("候选 Commit 必须是完整 Git SHA")
    git = ["git", "-C", args.project]
    head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    if head != args.commit:
        raise ValueError("检出的 HEAD 与候选 Commit 不一致")
    dirty = subprocess.check_output(
        [*git, "status", "--porcelain", "--untracked-files=no"], text=True
    ).strip()
    if dirty:
        raise ValueError("审查工作区存在未提交的跟踪文件改动")

    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    if (not isinstance(report, dict)
            or type(report.get("version")) is not int
            or report["version"] != 2
            or report.get("kind") != "mobile-guard-handover"):
        raise ValueError("需要 v2 Guard 交接报告")
    expected = {"task_id": args.task_id, "commit": args.commit, "level": args.level}
    for field, value in expected.items():
        if report.get(field) != value:
            raise ValueError("报告字段与交接不一致：%s" % field)

    workspace = report.get("workspace_verification")
    validated = ("commit_matches_head", "tracked_clean_before", "tracked_clean_after")
    if not isinstance(workspace, dict) or any(workspace.get(key) is not True for key in validated):
        raise ValueError("报告缺少有效的工作区验证")

    records = report.get("gates")
    if not isinstance(records, list):
        raise ValueError("关卡结果必须是列表")
    statuses = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("关卡记录格式无效")
        name, status = record.get("id"), record.get("status")
        if not isinstance(name, str) or not name or status not in ("PASS", "FAIL", "SKIP"):
            raise ValueError("关卡 ID 或状态无效")
        if name in statuses:
            raise ValueError("关卡结果重复：%s" % name)
        statuses[name] = status
    for name in args.require:
        if statuses.get(name) != "PASS":
            raise ValueError("必跑关卡未通过：%s (%s)" % (name, statuses.get(name, "MISSING")))
    summary = report.get("summary")
    actual = {status.lower(): sum(value == status for value in statuses.values())
              for status in ("PASS", "FAIL", "SKIP")}
    actual["total"] = len(statuses)
    if not isinstance(summary, dict) or any(
        type(summary.get(key)) is not int or summary[key] != count
        for key, count in actual.items()
    ):
        raise ValueError("报告汇总与关卡结果不一致")
    exit_code = report.get("exit_code")
    if type(exit_code) is not int or exit_code != 0 or actual["fail"]:
        raise ValueError("交接报告包含失败结果或内部错误")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--level", choices=("fast", "commit", "push", "full"), required=True)
    parser.add_argument("--require", nargs="+", required=True, metavar="GATE")
    args = parser.parse_args()
    try:
        verify(args)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("交接证据校验失败：%s" % exc, file=sys.stderr)
        return 2
    print("交接证据通过，必跑项均为 PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
