#!/usr/bin/env python3
"""test_gam_role.py — gam_role.py 回归测试（仅标准库，Python 3.9+）。

运行：
  python3 -m unittest discover -s kit/skills/mobile-harness/tests -v
  # 或
  python3 kit/skills/mobile-harness/tests/test_gam_role.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / "scripts" / "gam_role.py"

ROLES_CONFIG_OK = {"version": 1, "agents": {"agent-frontend-1": "frontend",
                                            "agent-lead-1": "development-lead"}}


def run_cli(args, env_extra=None, cwd=None):
    """隔离环境运行 CLI：清掉宿主可能带的角色/项目环境变量，保证用例确定性。"""
    env = dict(os.environ)
    env.pop("MULTICA_AGENT_ID", None)
    env.pop("ZCODE_PROJECT_DIR", None)
    if env_extra:
        for k, v in env_extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
    proc = subprocess.run([sys.executable, str(CLI)] + list(args),
                          capture_output=True, text=True, env=env,
                          cwd=str(cwd) if cwd else None)
    return proc


def out_json(proc):
    return json.loads(proc.stdout)


class TempProjectTest(unittest.TestCase):
    """带临时项目目录的用例基类。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gam-role-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # resolve() 抹平 macOS /tmp → /private/tmp 符号链接，保证路径断言一致
        self.project = (self.tmp / "proj").resolve()
        self.project.mkdir(parents=True)

    def write_config(self, data=None, raw=None):
        gam = self.project / ".gam"
        gam.mkdir(exist_ok=True)
        target = gam / "roles.json"
        if raw is not None:
            target.write_text(raw, encoding="utf-8")
        else:
            target.write_text(json.dumps(data if data is not None else ROLES_CONFIG_OK),
                              encoding="utf-8")
        return target


class UniversalModeTests(TempProjectTest):

    def test_universal_default_no_config_no_role(self):
        proc = run_cli(["--project", str(self.project)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertEqual(data["mode"], "universal")
        self.assertIsNone(data["resolved_role"])
        self.assertEqual(len(data["loop"]), 4)
        self.assertIn("不作为限制", data["note"])
        self.assertIn("不会激活角色模式", data["note"])

    def test_env_alone_does_not_activate_role_mode(self):
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out_json(proc)["mode"], "universal")

    def test_phase_action_not_enforced_in_universal_mode(self):
        proc = run_cli(["--project", str(self.project),
                        "--phase", "deploy-not-real", "--action", "nope"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertEqual(data["mode"], "universal")
        self.assertEqual(data["requested_phase"], {"value": "deploy-not-real", "enforced": False})
        self.assertEqual(data["requested_action"], {"value": "nope", "enforced": False})
        self.assertIn("不校验/不限制", data["compat"])

    def test_missing_project_dir_rejected(self):
        proc = run_cli(["--project", str(self.tmp / "nope")])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("项目目录不存在", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_default_project_is_cwd(self):
        proc = run_cli([], cwd=self.project)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out_json(proc)["project"], str(self.project))


class ExplicitRoleTests(TempProjectTest):

    def test_role_mode_requires_explicit_phase(self):
        proc = run_cli(["--project", str(self.project), "--role", "frontend"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("需要显式 --phase", proc.stderr)
        self.assertIn("learn, implement", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_frontend_implement_listing(self):
        proc = run_cli(["--project", str(self.project),
                        "--role", "frontend", "--phase", "implement"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertEqual((data["mode"], data["resolved_role"], data["role_source"]),
                         ("role", "frontend", "explicit"))
        ids = [a["action"] for a in data["actions"]]
        self.assertIn("run-mobile-guard", ids)
        self.assertNotIn("run-server-self-check", ids)  # backend 专属
        self.assertIn("edit-code", ids)
        kinds = {a["kind"] for a in data["actions"]}
        self.assertIn("self-check", kinds)
        self.assertIn("handoff", kinds)
        self.assertNotIn("approval", kinds)  # implement 阶段无审批动作
        self.assertEqual(data["handoff"]["to_role"], "development-lead")

    def test_backend_implement_listing(self):
        proc = run_cli(["--project", str(self.project),
                        "--role", "backend", "--phase", "implement"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ids = [a["action"] for a in out_json(proc)["actions"]]
        self.assertIn("run-server-self-check", ids)
        self.assertNotIn("run-mobile-guard", ids)  # frontend 专属

    def test_action_adjudication_allowed(self):
        proc = run_cli(["--project", str(self.project), "--role", "frontend",
                        "--phase", "implement", "--action", "run-mobile-guard"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertEqual(data["action"], "run-mobile-guard")
        self.assertTrue(data["allowed"])
        self.assertEqual(data["kind"], "self-check")
        self.assertFalse(data["approval"])
        self.assertIn("--report PATH --task-id ID --commit FULL_SHA", data["how"])

    def test_phase_denied_for_role(self):
        proc = run_cli(["--project", str(self.project),
                        "--role", "frontend", "--phase", "development-review"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不能进入阶段 development-review", proc.stderr)
        self.assertIn("learn, implement", proc.stderr)
        self.assertIn("development-lead", proc.stderr)  # 指明阶段归属角色
        self.assertEqual(proc.stdout, "")

    def test_lead_cannot_implement(self):
        proc = run_cli(["--project", str(self.project),
                        "--role", "development-lead", "--phase", "implement"])
        self.assertEqual(proc.returncode, 2)

    def test_unknown_role_rejected(self):
        proc = run_cli(["--project", str(self.project), "--role", "designer"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未知角色", proc.stderr)

    def test_unknown_phase_rejected(self):
        proc = run_cli(["--project", str(self.project),
                        "--role", "frontend", "--phase", "deploy"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未知阶段", proc.stderr)
        self.assertIn("qa-acceptance", proc.stderr)  # 列出合法阶段

    def test_unknown_action_rejected(self):
        proc = run_cli(["--project", str(self.project), "--role", "frontend",
                        "--phase", "implement", "--action", "nope"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未知动作", proc.stderr)
        self.assertIn("edit-code", proc.stderr)  # 列出可用动作
        self.assertEqual(proc.stdout, "")

    def test_action_owned_by_other_role_rejected(self):
        proc = run_cli(["--project", str(self.project), "--role", "frontend",
                        "--phase", "implement", "--action", "run-server-self-check"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("属于: backend", proc.stderr)

    def test_action_in_other_phase_rejected(self):
        proc = run_cli(["--project", str(self.project), "--role", "frontend",
                        "--phase", "implement", "--action", "conclude-test-quality"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不属于阶段 implement", proc.stderr)
        self.assertIn("qa-acceptance", proc.stderr)

    def test_learn_open_to_all_roles(self):
        for role in ("frontend", "backend", "development-lead",
                     "qa-engineer", "qa-manager"):
            proc = run_cli(["--project", str(self.project),
                            "--role", role, "--phase", "learn"])
            self.assertEqual(proc.returncode, 0, "%s: %s" % (role, proc.stderr))
            ids = [a["action"] for a in out_json(proc)["actions"]]
            self.assertIn("read-context", ids)

    def test_approval_actions_only_in_review_phases(self):
        # 审批动作全表只有两个，且只属于对应角色阶段
        cases = [
            ("development-lead", "development-review", {"record-dev-acceptance"}),
            ("qa-manager", "qa-acceptance", {"conclude-test-quality"}),
        ]
        for role, phase, expect in cases:
            proc = run_cli(["--project", str(self.project), "--role", role, "--phase", phase])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = out_json(proc)
            approvals = {a["action"] for a in data["actions"] if a["approval"]}
            self.assertEqual(approvals, expect)
            kinds = {a["kind"] for a in data["actions"]}
            self.assertIn("approval", kinds)
            if phase == "development-review":
                # 审批动作与辅助审查动作在同一阶段内可区分
                self.assertIn("auxiliary-review", kinds)
        # 其余任何角色阶段都不含审批动作
        for role, phases in (("frontend", ["learn", "implement"]),
                             ("backend", ["learn", "implement"]),
                             ("qa-engineer", ["learn", "qa-execution"])):
            for phase in phases:
                proc = run_cli(["--project", str(self.project), "--role", role, "--phase", phase])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertFalse([a for a in out_json(proc)["actions"] if a["approval"]])

    def test_qa_manager_acceptance_conclusion(self):
        proc = run_cli(["--project", str(self.project), "--role", "qa-manager",
                        "--phase", "qa-acceptance", "--action", "conclude-test-quality"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertTrue(data["approval"])
        self.assertIn("GO / CONDITIONAL_GO / NO_GO / INCOMPLETE", data["how"])
        self.assertIn("Multica 指派与宿主", data["authority_note"])

    def test_external_session_via_project_flag(self):
        # 独立会话（cwd 在项目外）用 --project 指向仓库即可参与同一角色配置
        proc = run_cli(["--project", str(self.project), "--role", "development-lead",
                        "--phase", "development-review", "--action",
                        "dispatch-independent-review"],
                       cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertTrue(data["allowed"])
        self.assertIn("不再递归创建子 Agent", data["how"])


class ManagedMappingTests(TempProjectTest):

    def test_score_handoff_between_development_lead_and_qa_manager(self):
        self.write_config({"version": 1, "agents": {
            "lead": "development-lead", "quality": "qa-manager", "dev": "frontend",
        }})
        for agent, action, next_role in (
            ("lead", "request-score", "qa-manager"),
            ("quality", "run-skill-eval", "development-lead"),
            ("quality", "judge-eval-results", "development-lead"),
            ("lead", "record-improvements", None),
        ):
            with self.subTest(agent=agent, action=action):
                proc = run_cli(["--project", str(self.project), "--phase", "score",
                                "--action", action], env_extra={"MULTICA_AGENT_ID": agent})
                self.assertEqual(proc.returncode, 0, proc.stderr)
                data = out_json(proc)
                self.assertEqual(data["handoff"]["to_role"], next_role)
                self.assertFalse(data["approval"])

    def test_score_rejects_wrong_role(self):
        for role, action in (("development-lead", "run-skill-eval"),
                             ("qa-manager", "request-score"),
                             ("qa-manager", "record-improvements"),
                             ("qa-engineer", "run-skill-eval")):
            with self.subTest(role=role, action=action):
                proc = run_cli(["--project", str(self.project), "--phase", "score",
                                "--role", role, "--action", action])
                self.assertEqual(proc.returncode, 2, proc.stderr)

    def test_config_is_loaded_from_git_root_for_nested_project(self):
        self.write_config()
        (self.project / ".git").write_text("gitdir: /simulated/worktree/metadata")
        nested = self.project / "modules" / "app"
        nested.mkdir(parents=True)
        proc = run_cli(["--project", str(nested), "--phase", "implement"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out_json(proc)["resolved_role"], "frontend")

    def test_boolean_version_is_rejected(self):
        self.write_config(dict(ROLES_CONFIG_OK, version=True))
        proc = run_cli(["--project", str(self.project), "--phase", "implement"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 2, proc.stderr)

    def test_qa_cannot_initialize_shared_context(self):
        proc = run_cli(["--project", str(self.project), "--role", "qa-engineer",
                        "--phase", "learn", "--action", "init-context"])
        self.assertEqual(proc.returncode, 2, proc.stderr)


    def test_managed_mapping_resolves_role(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project), "--phase", "learn"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = out_json(proc)
        self.assertEqual((data["mode"], data["resolved_role"], data["role_source"]),
                         ("role", "frontend", "managed"))

    def test_managed_explicit_same_role_ok(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project), "--role", "frontend",
                        "--phase", "learn"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out_json(proc)["role_source"], "managed")

    def test_managed_explicit_conflicting_role_rejected(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project), "--role", "backend",
                        "--phase", "implement"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不能被参数 --role backend 覆盖", proc.stderr)
        self.assertIn("frontend", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_managed_missing_identity_rejected(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project), "--phase", "learn"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未提供 MULTICA_AGENT_ID", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_managed_empty_identity_rejected(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": ""})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未提供 MULTICA_AGENT_ID", proc.stderr)

    def test_managed_unregistered_identity_rejected(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "agent-unknown-9"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未在 .gam/roles.json 登记", proc.stderr)

    def test_managed_role_without_config_env_ignored(self):
        # 无配置 + 显式角色：环境变量即便存在也不参与（显式角色优先，映射无从谈起）
        proc = run_cli(["--project", str(self.project), "--role", "qa-engineer",
                        "--phase", "qa-execution"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out_json(proc)["role_source"], "explicit")

    def test_bad_json_rejected(self):
        self.write_config(raw="{version: 1, agents: {}}")
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不是合法 JSON", proc.stderr)

    def test_wrong_version_rejected(self):
        self.write_config({"version": 2, "agents": {"a": "frontend"}})
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "a"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("版本不受支持", proc.stderr)

    def test_missing_version_rejected(self):
        self.write_config({"agents": {"a": "frontend"}})
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "a"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("缺少 version", proc.stderr)

    def test_missing_agents_rejected(self):
        self.write_config({"version": 1})
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "a"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("缺少 agents 对象", proc.stderr)

    def test_unknown_mapping_target_rejected(self):
        self.write_config({"version": 1, "agents": {"a": "designer"}})
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "a"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("未知角色映射目标", proc.stderr)
        self.assertIn("designer", proc.stderr)

    def test_unreadable_config_rejected(self):
        # 目录占位 roles.json → 打开失败必须明确拒绝（不回退通用模式）
        self.write_config(raw="placeholder").unlink()
        (self.project / ".gam" / "roles.json").mkdir()
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("无法打开", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_managed_requires_phase_too(self):
        self.write_config()
        proc = run_cli(["--project", str(self.project)],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("需要显式 --phase", proc.stderr)

    def test_managed_bad_config_blocks_even_explicit_role(self):
        # 受管理模式下配置损坏时，即使显式传了同角色也必须拒绝（先修配置）
        self.write_config(raw="not json at all")
        proc = run_cli(["--project", str(self.project), "--role", "frontend",
                        "--phase", "learn"],
                       env_extra={"MULTICA_AGENT_ID": "agent-frontend-1"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不是合法 JSON", proc.stderr)


class ContractTests(TempProjectTest):
    """固定契约：动作目录、阶段矩阵与 kind 枚举的静态一致性。"""

    def setUp(self):
        super().setUp()
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("gam_role", str(CLI))
        spec = importlib.util.spec_from_loader("gam_role", loader)
        self.mod = importlib.util.module_from_spec(spec)
        loader.exec_module(self.mod)

    def test_every_role_has_at_least_one_phase(self):
        covered = set()
        for roles in self.mod.PHASE_ROLES.values():
            covered.update(roles)
        self.assertEqual(covered, set(self.mod.ROLES))

    def test_every_phase_has_actions(self):
        for phase in self.mod.PHASES:
            self.assertTrue(self.mod.PHASE_ACTIONS[phase], phase)

    def test_actions_unique_within_phase(self):
        for phase, actions in self.mod.PHASE_ACTIONS.items():
            ids = [a["action"] for a in actions]
            self.assertEqual(len(ids), len(set(ids)), phase)

    def test_roles_on_actions_belong_to_phase(self):
        for phase, actions in self.mod.PHASE_ACTIONS.items():
            for a in actions:
                if a["roles"]:
                    for r in a["roles"]:
                        self.assertIn(r, self.mod.PHASE_ROLES[phase],
                                      "%s/%s role %s" % (phase, a["action"], r))

    def test_approval_actions_exactly_two_and_authoritative(self):
        approvals = [(p, a) for p, actions in self.mod.PHASE_ACTIONS.items()
                     for a in actions if a["authority"]]
        self.assertEqual(sorted(p for p, _ in approvals),
                         ["development-review", "qa-acceptance"])
        self.assertTrue(all(a["kind"] == "approval" for _, a in approvals))

    def test_self_check_and_auxiliary_never_approve(self):
        for actions in self.mod.PHASE_ACTIONS.values():
            for a in actions:
                if a["kind"] in ("self-check", "auxiliary-review"):
                    self.assertFalse(a["authority"], a["action"])
                if a["kind"] == "approval":
                    self.assertTrue(a["authority"], a["action"])

    def test_implement_roles_split(self):
        guard = self.mod.PHASE_ACTIONS["implement"]
        by_id = {a["action"]: a for a in guard}
        self.assertEqual(by_id["run-mobile-guard"]["roles"], ["frontend"])
        self.assertEqual(by_id["run-server-self-check"]["roles"], ["backend"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
