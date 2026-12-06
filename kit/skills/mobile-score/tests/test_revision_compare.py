import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]
RUNNER = SKILL / "scripts" / "run_evals.py"


class RevisionCompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.base = self.make_report("old", "baseline", "bad")
        self.candidate = self.make_report("new", "kit", "good")
        self.comparison = self.directory / "comparison.json"

    def cli(self, *args):
        return subprocess.run([sys.executable, str(RUNNER), *map(str, args)],
                              capture_output=True, text=True, timeout=10)

    def make_report(self, revision, variant, sample):
        lines = (SKILL / "trajectories" / (sample + ".jsonl")).read_text().splitlines()
        header = json.loads(lines[0])
        header["meta"].update(model="test-model", revision=revision, variant=variant)
        lines[0] = json.dumps(header)
        if "meta_end" not in json.loads(lines[-1]):
            lines.append(json.dumps({"meta_end": {}}))
        trajectory = self.directory / (revision + ".jsonl")
        trajectory.write_text("\n".join(lines) + "\n", encoding="utf-8")
        report = self.directory / (revision + ".json")
        result = self.cli("run", "--trajectory", trajectory, "--json", report)
        self.assertEqual(result.returncode, 1 if sample == "bad" else 0, result.stderr)
        return report

    def compare(self, *options):
        return self.cli("compare", self.base, self.candidate, *options, "--json", self.comparison)

    def test_baseline_with_failed_facts_can_be_compared(self):
        result = self.compare("--revision")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(self.comparison.read_text(encoding="utf-8"))
        self.assertEqual(output["revisions"], {"baseline": "old", "candidate": "new"})
        self.assertEqual(output["accuracy_result"], "improved")
        self.assertIsNone(output["deltas"]["tokens"])

    def test_revision_compare_rejects_mismatched_or_incomplete_evidence(self):
        original = self.candidate.read_text(encoding="utf-8")
        mutations = (
            ("meta", "model", "another-model", "meta.model"),
            ("meta", "revision", "old", "不同的版本"),
            ("suite", "cases_sha256", "different", "评分套件"),
            ("audit", "completed", False, "轨迹不完整"),
            ("audit", "skill_activated", False, "技能激活"),
        )
        for section, key, value, diagnostic in mutations:
            with self.subTest(key=key):
                report = json.loads(original)
                report[section][key] = value
                self.candidate.write_text(json.dumps(report), encoding="utf-8")
                result = self.compare("--revision")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(diagnostic, result.stderr)
                self.assertFalse(self.comparison.exists())

    def test_legacy_compare_accepts_reports_without_revision_metadata(self):
        for path in (self.base, self.candidate):
            report = json.loads(path.read_text(encoding="utf-8"))
            report["meta"].pop("revision")
            report["meta"].pop("model")
            report["suite"].pop("cases_sha256")
            report.pop("mode")
            path.write_text(json.dumps(report), encoding="utf-8")
        result = self.compare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("revisions", json.loads(self.comparison.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
