#!/usr/bin/env python3
"""test_handover_report.py — gate run 显式交接报告回归（仅标准库）。

覆盖：
  - --report/--task-id/--commit 三项必须齐全（缺参数 → 退出 2，不产任何报告）；
  - 报告含 task_id 与 commit 身份、version 2/kind 标记；
  - 不写/不覆盖默认 <项目>/.agent/gate/last-run.json；
  - 错误 SHA（不完整/不相符）、跟踪文件未提交改动 → 退出 2 不发布；
  - 路径冲突（已存在/并发双跑只有一个赢家）、Git 元数据、已跟踪文件、
    默认报告路径 → 退出 2；
  - 关卡真实 FAIL 也照常发布报告；
  - 相对 --report 路径以当前命令工作目录为准；
  - 关卡执行期间 HEAD 变化 → 退出 2 拒绝发布；
  - 通用模式（不带三项）仍写默认 last-run.json（version 1，含 retry 字段）。

运行：python3 kit/skills/mobile-guard/tests/test_handover_report.py -v
（需 PATH 上有 git；无 git 时整组跳过。）
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
GATE_PY = SKILL_DIR / "scripts" / "gam_gate.py"
DEFAULT_REPORT_RELPATH = os.path.join(".agent", "gate", "last-run.json")


def sh(*argv, cwd=None, timeout=120):
    return subprocess.run(
        list(argv), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", timeout=timeout)


class MiniRepo(object):
    """干净的 H5 迷你仓库：零依赖（lockfile PASS）、无敏感内容。"""

    def __init__(self, base, package=None):
        self.root = Path(base)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "package.json").write_text(
            json.dumps(package or {"name": "demo", "version": "1.0.0"},
                       ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (self.root / "index.js").write_text("console.log(1)\n",
                                            encoding="utf-8")
        for args in (["git", "init", "-q"],
                     ["git", "config", "user.email", "gate-test@example.com"],
                     ["git", "config", "user.name", "gate-test"],
                     ["git", "add", "-A"],
                     ["git", "commit", "-qm", "init"]):
            sh(*args, cwd=str(self.root))

    def git(self, *argv):
        return sh("git", *argv, cwd=str(self.root))

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()

    def commit_all(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def gate(self, *extra, cwd=None, project=None, timeout=300):
        argv = [sys.executable, str(GATE_PY), "run",
                "--project", str(project or self.root)] + list(extra)
        return subprocess.run(
            argv, cwd=str(cwd or self.root), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace",
            timeout=timeout)

    def default_report(self):
        return self.root / DEFAULT_REPORT_RELPATH


@unittest.skipUnless(shutil.which("git"), "PATH 上没有 git")
class HandoverReportTests(unittest.TestCase):

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="gam-handover-test-"))
        self.repo = MiniRepo(self._tmp / "repo")
        self.report = self._tmp / "reports" / "handover.json"

    def tearDown(self):
        shutil.rmtree(str(self._tmp), ignore_errors=True)

    def trio(self, report=None, task="CHAR-TEST-1", commit=None,
             level=("--level", "fast"), extra=(), project=None):
        report = report or self.report
        commit = commit or self.repo.head()
        argv = list(level) + ["--report", str(report), "--task-id", task,
                              "--commit", commit] + list(extra)
        return self.repo.gate(*argv, project=project)

    # -- 参数完整性 ---------------------------------------------------------

    def test_partial_trio_refused(self):
        head = self.repo.head()
        partials = [
            ["--report", str(self.report)],
            ["--task-id", "CHAR-TEST-1"],
            ["--commit", head],
            ["--report", str(self.report), "--task-id", "CHAR-TEST-1"],
            ["--report", str(self.report), "--commit", head],
            ["--task-id", "CHAR-TEST-1", "--commit", head],
            ["--report", ""],
        ]
        for extra in partials:
            with self.subTest(extra=extra):
                result = self.repo.gate("--level", "fast", *extra)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(self.report.exists())
                self.assertFalse(self.repo.default_report().exists())

    # -- 正常发布与身份 -----------------------------------------------------

    def test_publishes_identity_report(self):
        result = self.trio(extra=("--json",))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.report.is_file())
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["kind"], "mobile-guard-handover")
        self.assertEqual(data["task_id"], "CHAR-TEST-1")
        self.assertEqual(data["commit"], self.repo.head())
        self.assertEqual(data["summary"]["fail"], 0)
        # stdout（--json）同样携带身份
        out = json.loads(result.stdout)
        self.assertEqual(out["task_id"], "CHAR-TEST-1")
        self.assertEqual(out["commit"], self.repo.head())
        # 不写默认报告
        self.assertFalse(self.repo.default_report().exists())

    def test_report_records_git_root_for_subdir_project(self):
        sub = self.repo.root / "app"
        sub.mkdir()
        result = self.repo.gate(
            "--level", "fast", "--report", str(self.report),
            "--task-id", "CHAR-TEST-1", "--commit", self.repo.head(),
            project=sub)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(Path(data["git_root"]),
                         Path(os.path.realpath(str(self.repo.root))))

    # -- 绑定校验：SHA / 脏工作区 -------------------------------------------

    def test_wrong_sha_refused(self):
        for bad in ("0" * 40, self.repo.head()[:10], self.repo.head()[:-1]):
            with self.subTest(bad=bad):
                result = self.trio(commit=bad)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(self.report.exists())
                self.assertFalse(self.repo.default_report().exists())

    def test_dirty_tracked_refused(self):
        (self.repo.root / "index.js").write_text("console.log(2)\n",
                                                 encoding="utf-8")
        result = self.trio()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.report.exists())
        self.assertFalse(self.repo.default_report().exists())

    def test_staged_new_file_refused(self):
        (self.repo.root / "staged.txt").write_text("x", encoding="utf-8")
        self.repo.git("add", "staged.txt")
        result = self.trio()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.report.exists())

    def test_untracked_files_allowed(self):
        (self.repo.root / "notes.txt").write_text("untracked", encoding="utf-8")
        result = self.trio()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.report.is_file())

    def test_untracked_gate_override_is_refused(self):
        override = self.repo.root / ".gam" / "gate.override.json"
        override.parent.mkdir()
        override.write_text("{}", encoding="utf-8")
        result = self.trio()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("提交关卡覆盖文件", result.stderr)
        self.assertFalse(self.report.exists())

    def test_hidden_override_changes_refused(self):
        path = ".gam/gate.override.json"
        override = self.repo.root / path
        override.parent.mkdir()
        override.write_text("{}", encoding="utf-8")
        self.repo.commit_all("add approved override")
        marked = self.repo.git("update-index", "--assume-unchanged", path)
        self.assertEqual(marked.returncode, 0, marked.stderr)
        override.write_text('{"platforms": {}}', encoding="utf-8")
        self.assertEqual(self.repo.git("status", "--porcelain").stdout, "")
        result = self.trio()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("候选提交内容不一致", result.stderr)
        self.assertFalse(self.report.exists())

    def test_handover_omits_command_diagnostics(self):
        result = self.trio()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(report["diagnostics"], "omitted")
        for gate in report["gates"]:
            self.assertTrue({"cmd", "reason", "log_tail"}.isdisjoint(gate))

    def test_head_change_during_run_refused(self):
        # scripts.build 存在时 compile 关卡走 gate.override.json 覆盖的 cmd；
        # 用它让关卡执行期间产生一次空提交 → HEAD 变化 → 拒绝发布。
        (self.repo.root / "package.json").write_text(json.dumps({
            "name": "demo", "version": "1.0.0",
            "scripts": {"build": "echo ok"}}), encoding="utf-8")
        self.repo.commit_all("add build script")
        gam = self.repo.root / ".gam"
        gam.mkdir(exist_ok=True)
        (gam / "gate.override.json").write_text(json.dumps({
            "platforms": {"h5": {"compile": {
                "cmd": "git commit --allow-empty -qm bump"}}}
        }), encoding="utf-8")
        self.repo.commit_all("add reviewed gate override")
        head_before = self.repo.head()
        result = self.trio(level=("--level", "commit"))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.report.exists())
        self.assertFalse(self.repo.default_report().exists())
        self.assertNotEqual(self.repo.head(), head_before)

    # -- 路径安全 -----------------------------------------------------------

    def test_existing_path_refused(self):
        self.report.parent.mkdir(parents=True, exist_ok=True)
        self.report.write_text("KEEP", encoding="utf-8")
        result = self.trio()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.report.read_text(encoding="utf-8"), "KEEP")

    def test_git_metadata_path_refused(self):
        result = self.trio(report=self.repo.root / ".git" / "handover.json")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((self.repo.root / ".git" / "handover.json").exists())

    def test_tracked_path_refused(self):
        target = self.repo.root / "index.js"
        before = target.read_text(encoding="utf-8")
        result = self.trio(report=target)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), before)

    def test_default_report_path_refused(self):
        target = self.repo.default_report()
        result = self.trio(report=target)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(target.exists())

    def test_legacy_report_is_reserved_across_git_subprojects(self):
        nested = self.repo.root / "application"
        nested.mkdir()
        outer = self.repo.default_report()
        inner = nested / ".agent/gate/last-run.json"
        for project, target in ((self.repo.root, inner), (nested, outer)):
            result = self.trio(report=target, project=project)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("默认报告", result.stderr)
            self.assertFalse(target.exists())

    def test_legacy_report_name_is_reserved_through_shared_state_directory(self):
        shared = self._tmp / "shared"
        shared.mkdir()
        agent = self.repo.root / ".agent"
        agent.mkdir()
        (agent / "gate").symlink_to(shared, target_is_directory=True)
        for name in ("last-run.json", "stop-hook.state.json.tmp"):
            with self.subTest(name=name):
                target = shared / name
                result = self.trio(report=target)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(target.exists())

    def test_legacy_hook_state_paths_refused(self):
        for name in ("fail-streak.json", "stop-hook.state.json"):
            with self.subTest(name=name):
                target = self.repo.default_report().with_name(name)
                result = self.trio(report=target)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(target.exists())

    def test_relative_report_resolves_from_cwd(self):
        elsewhere = self._tmp / "elsewhere"
        elsewhere.mkdir()
        result = self.repo.gate(
            "--level", "fast", "--report", "rel-report.json",
            "--task-id", "CHAR-TEST-1", "--commit", self.repo.head(),
            cwd=elsewhere)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((elsewhere / "rel-report.json").is_file())
        self.assertFalse((self.repo.root / "rel-report.json").exists())

    def test_concurrent_runs_single_winner(self):
        argv = [sys.executable, str(GATE_PY), "run",
                "--project", str(self.repo.root), "--level", "fast",
                "--report", str(self.report),
                "--task-id", "CHAR-TEST-1", "--commit", self.repo.head()]
        procs = [subprocess.Popen(
            argv, cwd=str(self.repo.root), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace")
            for _ in range(2)]
        for process in procs:
            process.communicate(timeout=300)
        codes = [process.returncode for process in procs]
        self.assertEqual(codes.count(0), 1, codes)
        self.assertEqual(codes.count(2), 1, codes)
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(data["task_id"], "CHAR-TEST-1")
        # 失败方不得留下临时文件
        leftovers = [p.name for p in self.report.parent.iterdir()
                     if p.name.startswith(".gam-report-")]
        self.assertEqual(leftovers, [])

    # -- 失败也有报告 -------------------------------------------------------

    def test_failure_still_published(self):
        leak = self.repo.root / "leak.js"
        leak.write_text('const key = "AKIAIOSFODNN7EXAMPLE";\n',
                        encoding="utf-8")
        self.repo.commit_all("add leak")
        result = self.trio()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(self.report.is_file())
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(data["exit_code"], 1)
        self.assertGreaterEqual(data["summary"]["fail"], 1)
        ids = [g["id"] for g in data["gates"] if g["status"] == "FAIL"]
        self.assertIn("secrets-scan", ids)
        self.assertFalse(self.repo.default_report().exists())

    # -- 通用模式不变 -------------------------------------------------------

    def test_default_mode_unchanged(self):
        result = self.repo.gate("--level", "fast")
        self.assertEqual(result.returncode, 0, result.stderr)
        target = self.repo.default_report()
        self.assertTrue(target.is_file())
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertIn("retry_limit", data)
        self.assertIn("retry_warnings", data)
        self.assertNotIn("task_id", data)
        self.assertNotIn("kind", data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
