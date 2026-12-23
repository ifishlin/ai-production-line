"""Audit timed caption JSON and keep automatic repairs when the score improves or ties."""

import argparse
import json
from pathlib import Path

from core.audit import inspect
from core.repair import repair


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON array of captions with start, end and text")
    parser.add_argument("--duration", type=float, help="Total media duration in seconds")
    parser.add_argument("--media", type=Path, help="Optional media for the audio-aware audit")
    args = parser.parse_args()

    segments = json.loads(args.input.read_text(encoding="utf-8"))
    before = inspect(segments, args.media, args.duration)
    repaired, notes = repair(segments, duration=args.duration)
    after = inspect(repaired, args.media, args.duration) if notes else before
    kept = bool(notes) and after["score"] <= before["score"]
    result = {
        "before": before,
        "after": after,
        "repair_kept": kept,
        "repair_notes": notes,
        "output_segments": repaired if kept else segments,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
