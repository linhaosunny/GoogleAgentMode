#!/usr/bin/env python3
"""test_stop_gate_roles.py — Stop 钩子角色模式兼容回归（仅标准库）。

覆盖 kit/hooks/scripts/stop_gate.py：
  - 通用模式（无 .gam/roles.json）保持旧行为：gate 真实运行，
    gate FAIL → Stop exit 2；
  - 项目根存在 .gam/roles.json 时 Stop 不代跑（exit 0，gate 未执行），
    hook cwd 在项目子目录也能命中；
  - Git worktree：worktree 根有 .gam/roles.json 同样不代跑；
  - 非 git 目录：cwd 本身有 .gam/roles.json 也不代跑，没有则旧行为；
  - roles.json 语法坏（非法 JSON）时 Stop 仍只按存在性判断（不解析），
    照旧不代跑——语法/身份校验属于角色入口 CLI 的职责。

运行：python3 kit/skills/mobile-guard/tests/test_stop_gate_roles.py -v
（需 PATH 上有 git 与 /bin/sh；缺 git 时相关用例跳过。）
"""

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
KIT_DIR = TESTS_DIR.parents[2]          # .../mobile-guard/tests → .../kit
STOP_GATE = KIT_DIR / "hooks" / "scripts" / "stop_gate.py"

HAVE_GIT = shutil.which("git") is not None


def sh(*argv, cwd=None, timeout=120):
    return subprocess.run(
        list(argv), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", timeout=timeout)


def make_gate_script(path, marker):
    """伪造 gate：真实执行时落 marker 并 exit 1（证明 Stop 代跑了关卡）。"""
    path.write_text(
        "#!/bin/sh\ntouch %s\nexit 1\n" % shlex.quote(str(marker)),
        encoding="utf-8")
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def run_stop_gate(gate, cwd):
    event = json.dumps({"cwd": str(cwd)})
    return subprocess.run(
        [sys.executable, str(STOP_GATE), "--gate", str(gate)],
        input=event, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", timeout=120)


def write_roles(root):
    gam = Path(root) / ".gam"
    gam.mkdir(parents=True, exist_ok=True)
    (gam / "roles.json").write_text(
        json.dumps({"version": 1, "agents": {}}), encoding="utf-8")


class StopGateRolesTests(unittest.TestCase):

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="gam-stopgate-test-"))
        self.gate = make_gate_script(self._tmp / "fake-gate.sh",
                                     self._tmp / "gate-ran.marker")

    def tearDown(self):
        shutil.rmtree(str(self._tmp), ignore_errors=True)

    @property
    def marker(self):
        return self._tmp / "gate-ran.marker"

    def assert_gate_ran(self):
        self.assertTrue(self.marker.exists(), "通用模式应真实运行 gate")

    def assert_gate_not_ran(self):
        self.assertFalse(self.marker.exists(), "角色模式 Stop 不应代跑 gate")


@unittest.skipUnless(HAVE_GIT, "PATH 上没有 git")
class StopGateGitTests(StopGateRolesTests):

    def make_repo(self):
        repo = self._tmp / "repo"
        repo.mkdir()
        (repo / "package.json").write_text("{}\n", encoding="utf-8")
        for args in (["git", "init", "-q"],
                     ["git", "config", "user.email", "stop-test@example.com"],
                     ["git", "config", "user.name", "stop-test"],
                     ["git", "add", "-A"],
                     ["git", "commit", "-qm", "init"]):
            sh(*args, cwd=str(repo))
        return repo

    def test_generic_mode_keeps_old_behavior(self):
        repo = self.make_repo()
        result = run_stop_gate(self.gate, repo)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")  # Stop 绝不写 stdout
        self.assert_gate_ran()

    def test_roles_at_root_subdir_cwd_skips(self):
        repo = self.make_repo()
        write_roles(repo)
        deep = repo / "packages" / "app"
        deep.mkdir(parents=True)
        result = run_stop_gate(self.gate, deep)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".gam/roles.json", result.stderr)
        self.assert_gate_not_ran()

    def test_dangling_root_config_does_not_delegate_to_stop(self):
        repo = self.make_repo()
        gam = repo / ".gam"
        gam.mkdir()
        (gam / "roles.json").symlink_to(gam / "missing.json")
        result = run_stop_gate(self.gate, repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_gate_not_ran()

    def test_subproject_config_does_not_opt_in_entire_repo(self):
        repo = self.make_repo()
        subproject = repo / "subproject"
        write_roles(subproject)
        result = run_stop_gate(self.gate, subproject)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assert_gate_ran()

    def test_roles_in_worktree_skips(self):
        repo = self.make_repo()
        worktree = self._tmp / "wt"
        added = sh("git", "worktree", "add", "-q", str(worktree),
                   "-b", "wt-branch", cwd=str(repo))
        if added.returncode != 0:
            self.skipTest("git worktree 不可用: %s" % added.stderr)
        write_roles(worktree)
        sub = worktree / "src"
        sub.mkdir()
        result = run_stop_gate(self.gate, sub)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".gam/roles.json", result.stderr)
        self.assert_gate_not_ran()
        sh("git", "worktree", "remove", "--force", str(worktree),
           cwd=str(repo))

    def test_worktree_without_roles_keeps_old_behavior(self):
        repo = self.make_repo()
        worktree = self._tmp / "wt2"
        added = sh("git", "worktree", "add", "-q", str(worktree),
                   "-b", "wt-branch-2", cwd=str(repo))
        if added.returncode != 0:
            self.skipTest("git worktree 不可用: %s" % added.stderr)
        result = run_stop_gate(self.gate, worktree)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assert_gate_ran()
        sh("git", "worktree", "remove", "--force", str(worktree),
           cwd=str(repo))

    def test_invalid_roles_json_still_skips(self):
        repo = self.make_repo()
        gam = repo / ".gam"
        gam.mkdir()
        (gam / "roles.json").write_text("{broken json", encoding="utf-8")
        result = run_stop_gate(self.gate, repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_gate_not_ran()


class StopGatePlainDirTests(StopGateRolesTests):

    def test_plain_dir_roles_in_cwd_skips(self):
        plain = self._tmp / "plain"
        plain.mkdir()
        write_roles(plain)
        result = run_stop_gate(self.gate, plain)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_gate_not_ran()

    def test_plain_dir_without_roles_keeps_old_behavior(self):
        plain = self._tmp / "plain2"
        plain.mkdir()
        result = run_stop_gate(self.gate, plain)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assert_gate_ran()


if __name__ == "__main__":
    unittest.main(verbosity=2)
