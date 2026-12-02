"""Run the standalone checker against real Feather snapshots, without an SDK."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import pandas as pd

from tests import test_prepared_dataset as fixture


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_prepared_market_data.py"


class PreparedMarketCheckerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.PreparedDatasetTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.build()

    def run_check(self, *arguments):
        return subprocess.run([sys.executable, str(SCRIPT), "--prepared-root",
                               str(self.fixture.output), *map(str, arguments)],
                              cwd=ROOT, capture_output=True, text=True)

    def report(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("[校验] 开始打开prepared快照", result.stdout)
        self.assertIn("[对照开始]", result.stdout)
        self.assertIn("[对照进度]", result.stdout)
        return json.loads(result.stdout[result.stdout.rindex("\n{") + 1:])

    def test_direct_execution_prints_progress_and_strict_success_report(self):
        before = (self.fixture.output / "manifest.json").read_bytes()
        output = self.fixture.root / "comparison.json"
        report = self.report(self.run_check("--output", output))
        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["equal"])
        self.assertEqual((report["source_files_compared"], report["rows_compared"]), (12, 36))
        self.assertEqual(json.loads(output.read_text()), report)
        self.assertEqual((self.fixture.output / "manifest.json").read_bytes(), before)

    def test_changed_original_fails_without_publishing_a_success_report(self):
        source = next(iter(self.fixture.paths.values()))
        frame = pd.read_feather(source)
        frame.loc[0, "close"] = 102.
        frame.to_feather(source)
        output = self.fixture.root / "comparison.json"
        result = self.run_check("--output", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Raw source changed since snapshot", result.stderr)
        self.assertNotIn('"status": "passed"', result.stdout)
        self.assertFalse(output.exists())

    def test_modified_partition_is_rejected_by_full_integrity_check(self):
        manifest = json.loads((self.fixture.output / "manifest.json").read_text())
        name = next(name for name in manifest["artifacts"] if name.startswith("fut/"))
        target = self.fixture.output / name
        content = bytearray(target.read_bytes())
        content[len(content) // 2] ^= 1
        target.write_bytes(content)
        result = self.run_check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PREPARED_INTEGRITY", result.stderr)
        self.assertNotIn('"status": "passed"', result.stdout)

    def test_date_selection_and_empty_range_have_explicit_results(self):
        day = self.fixture.days[1]
        report = self.report(self.run_check("--start-day", day, "--end-day", day))
        self.assertEqual((report["source_files_compared"], report["rows_compared"]), (4, 12))
        result = self.run_check("--start-day", "2030-01-01")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No prepared sources in comparison range", result.stderr)

    def test_reports_cannot_replace_prior_evidence_or_mutate_the_snapshot(self):
        output = self.fixture.root / "keep.json"
        output.write_text("keep")
        result = self.run_check("--output", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(output.read_text(), "keep")
        output = self.fixture.output / "new-report.json"
        result = self.run_check("--output", output)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("immutable prepared", result.stderr)
        self.assertFalse(output.exists())

    def test_relocated_data_script_has_a_working_main_guard_and_help(self):
        project = self.fixture.root / "project"
        target = project / "demos/00_data/check_prepared_market_data.py"
        target.parent.mkdir(parents=True)
        (project / "demos/08_option_vega").mkdir()
        shutil.copyfile(SCRIPT, target)
        result = subprocess.run([sys.executable, str(target), "--help"],
                                cwd=self.fixture.root, env={**os.environ, "PYTHONPATH": ""},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--prepared-root", result.stdout)


if __name__ == "__main__":
    unittest.main()
