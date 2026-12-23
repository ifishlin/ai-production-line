"""Runs the CLI on the bundled fixture and on a clean caption set."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(path: Path) -> dict:
    r = subprocess.run([sys.executable, str(HERE / "check_subtitles.py"), str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


class CheckSubtitlesTests(unittest.TestCase):
    def test_fixture_is_repaired_and_the_repair_is_kept(self):
        d = run(HERE / "examples" / "captions.json")
        self.assertEqual(d["before"]["score"], 9)
        self.assertEqual(d["after"]["score"], 0)
        self.assertTrue(d["repair_kept"])
        self.assertEqual(d["before"]["counts"]["overlap"], 1)
        starts = [s["start"] for s in d["output_segments"]]
        ends = [s["end"] for s in d["output_segments"]]
        self.assertTrue(all(e <= s for e, s in zip(ends, starts[1:])), "repaired captions still overlap")

    def test_clean_captions_need_no_repair(self):
        clean = [{"start": 0.0, "end": 2.0, "text": "One."}, {"start": 2.1, "end": 4.0, "text": "Two."},
                 {"start": 4.1, "end": 6.0, "text": "Three."}]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(clean, f)
        d = run(Path(f.name))
        self.assertEqual(d["before"]["findings"], [])
        self.assertFalse(d["repair_kept"])
        self.assertEqual([s["text"] for s in d["output_segments"]], ["One.", "Two.", "Three."])


if __name__ == "__main__":
    unittest.main()
