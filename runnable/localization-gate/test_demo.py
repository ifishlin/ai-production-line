"""Runs run_demo.py three times in temporary folders: the full process must pass the gate,
and each deliberately broken variant must be refused by the gate it is meant to trip."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(*args):
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, str(HERE / "run_demo.py"), "--out", tmp, *args],
                           capture_output=True, text=True)
        report = Path(tmp, "demo_episode", "localization_output", "gate_report.md")
        return r.returncode, (report.read_text(encoding="utf-8") if report.exists() else ""), r.stdout + r.stderr


def status(report: str, gate: str) -> str:
    for line in report.splitlines():
        if line.startswith(f"| {gate} |"):
            return line.split("|")[3].strip().split()[-1]
    return "MISSING"


class DemoTests(unittest.TestCase):
    def test_full_run_passes_the_gate(self):
        code, report, log = run()
        self.assertEqual(code, 0, log[-2000:])
        for g in ("G2", "G3", "G4", "G5", "G7", "G8", "G9.1", "G11", "G12", "G13"):
            self.assertEqual(status(report, g), "PASS", g)
        self.assertEqual(status(report, "G10"), "SKIP")  # no production storyboard in the demo
        self.assertIn("ja-JP.ESTIMATED.srt", log)        # no audio was recorded, so no plain .srt

    def test_unreviewed_lines_are_refused(self):
        code, report, _ = run("--break", "skip-review")
        self.assertNotEqual(code, 0)
        self.assertEqual(status(report, "G4"), "FAIL")

    def test_edit_after_snapshot_is_refused(self):
        code, report, _ = run("--break", "edit-after-snapshot")
        self.assertNotEqual(code, 0)
        self.assertEqual(status(report, "G4"), "FAIL")   # the edited line lost its review
        self.assertEqual(status(report, "G11"), "FAIL")  # and the delivery snapshot is stale


if __name__ == "__main__":
    unittest.main()
