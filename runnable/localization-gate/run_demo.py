#!/usr/bin/env python3
"""Run the localization process end to end on a five-line demo episode, with scripted agents.

    python3 run_demo.py                      # full run, expects the delivery gate to PASS
    python3 run_demo.py --break skip-review   # the reviewer never signs off: G4 fails
    python3 run_demo.py --break edit-after-snapshot
                                             # a line is edited after the delivery snapshot: G4 and G11 fail
    python3 run_demo.py --out /tmp/x          # work somewhere else (default: ./out)

The tools under skill/tools/ are the production ones. In production, the translator, the
reviewer, the native-ear editor and the subtitle translator are separate Claude agents with
their own prompts (skill/prompts/). Here each of them is a function that returns canned
text, so the run is deterministic and needs no model. Everything the tools check, write and
refuse is real. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE / "skill" / "tools"
SRC = HERE / "demo_episode"


# ---------------------------------------------------------------- helpers
def tool(name: str, *args, check: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(TOOLS / name), *map(str, args)]
    print(f"\n$ {name} {' '.join(map(str, args))}")
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    if out:
        print("  " + out.replace("\n", "\n  ")[:1500])
    if check and r.returncode:
        raise SystemExit(f"{name} exited {r.returncode}")
    return r


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def png(path: Path, rgb: tuple[int, int, int], w: int = 64, h: int = 36) -> None:
    """A flat-colour PNG, so prepare_episode.py finds an image per shot."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# ---------------------------------------------------------------- the scripted agents
def translator(batch: dict) -> dict:
    """Plays prompts/01_translate_batch.md. Returns the batch result file."""
    canned = {
        "001-01": ("You are running, and the ground under your feet is all mud.",
                   "You're running, and the ground under your feet is nothing but mud.",
                   "Wide shot, runner small against tall trunks; mud visible. Supports the plain statement."),
        "001-02": ("And in your whole life, you have never run this fast.",
                   "And you've never run this fast in your life.",
                   "Same shot. No irony in the face; a plain, urgent line."),
        "002-01": ("The T. rex behind you (pause) is closer than you think.",
                   "That T. rex behind you (pause) is closer than you think.",
                   "T. rex fills the frame behind the runner; the pause lands on the reveal."),
        "003-01": ("", "", "Silent shot: the runner's feet. No narration."),
        "004-01": ("The good news is, it has already eaten today.",
                   "The good news is, it's already had lunch.",
                   "Close-up of the T. rex, mouth closed, relaxed. The joke is in the narration, kept."),
    }
    lines = []
    for f in batch["focus_lines"]:
        draft, final, why = canned[f["line_id"]]
        lines.append({"shot_id": f["shot_id"], "line_id": f["line_id"], "draft_en": draft, "target_en_us": final,
                      "visual_checked": True, "image_reasoning": why,
                      "change_reason": "contractions; natural word order" if draft != final else "",
                      "delivery_notes": "", "notes": "", "alternatives": []})
    return {"batch_id": batch["batch_id"], "translator": "demo-translator (scripted)", "lines": lines}


def reviewer(result: dict, only: list[str] | None = None) -> dict:
    """Plays prompts/02_review_batch.md. Scores, never edits."""
    rows = []
    for ln in result["lines"]:
        if only and ln["line_id"] not in only:
            continue
        rows.append({"line_id": ln["line_id"], "fidelity": 5, "naturalness": 5, "humor": "N/A", "visual_fit": 5,
                     "structure": 5, "speakability": 5, "consistency": 5, "intent_pass": "PASS",
                     "register_pass": "PASS", "terminology_status": "OK", "status": "PASS",
                     "comments": "Meaning, pause position and glossary term preserved; reads aloud cleanly."})
    return {"reviewer": "demo-reviewer (scripted, independent)", "lines": rows}


def native_editor_dub() -> list[dict]:
    """Plays prompts/07_native_pass_dub.md: one suggestion, in the tool's findings format."""
    return [{"line_id": "004-01", "severity": "should",
             "problem": "'had lunch' is fine but a US narrator would more likely say 'eaten' for a predator",
             "current": "it's already had lunch", "suggested": "it's already eaten today"}]


def subtitle_translator_ja() -> dict:
    """Plays prompts/05_subtitle_translate.md for ja-JP: full translations plus condensed cues
    within the locale rules (13 full-width characters per line, 2 lines, 4 characters per second)."""
    return {
        "locale": "ja-JP", "translator": "demo-subtitle-translator-ja (scripted)",
        "terms": [{"zh": "暴龍", "en": "T. rex", "target": "ティラノサウルス"}],
        "lines": [
            {"line_id": "001-01", "full_translation": "君は走っている。足元は一面のぬかるみだ。", "notes": ""},
            {"line_id": "001-02", "full_translation": "そして君は人生でこんなに速く走ったことはない。", "notes": ""},
            {"line_id": "002-01", "full_translation": "後ろのティラノサウルスは、君が思うより近い。", "notes": ""},
            {"line_id": "004-01", "full_translation": "朗報は、あいつが今日はもう食事を済ませていることだ。", "notes": ""},
        ],
        "cues": [
            {"cue_id": "001-01.1", "source_line_ids": ["001-01"], "text": "君は走っている\n足元はぬかるみだらけ", "condensation": ""},
            {"cue_id": "001-02.1", "source_line_ids": ["001-02"], "text": "こんな全力疾走は\n人生初だ", "condensation": "「這輩子從來沒」→「人生初」"},
            {"cue_id": "002-01.1", "source_line_ids": ["002-01"], "text": "後ろのティラノは", "condensation": "ティラノサウルス→ティラノ (reading speed)"},
            {"cue_id": "002-01.2", "source_line_ids": ["002-01"], "text": "思ったより近い", "condensation": "reveal after （停） kept in its own cue"},
            {"cue_id": "004-01.1", "source_line_ids": ["004-01"], "text": "朗報は\n今日はもう満腹なことだ", "condensation": "「吃飽了」→「満腹」"},
        ],
        "omitted_line_ids": [],
    }


def subtitle_reviewer_ja(part: dict) -> dict:
    return {"reviewer": "demo-subtitle-reviewer-ja (scripted)", "cues": [
        {"cue_id": c["cue_id"], "fidelity": 5, "naturalness": 5, "humor": "N/A", "completeness": 5,
         "av_consistency": 5, "readability": 5, "language_rules": "PASS", "status": "PASS",
         "comments": "within 13 chars/line; reveal split kept"} for c in part["cues"]]}


def native_editor_ja() -> list[dict]:
    return [{"cue_id": "002-01.2", "severity": "nice", "problem": "a Japanese narrator would keep the subject implicit here",
             "current": "思ったより近い", "suggested": "思うより近いぞ"}]


# ---------------------------------------------------------------- the run
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=HERE / "out")
    ap.add_argument("--break", dest="broken", choices=["skip-review", "edit-after-snapshot"], default=None)
    a = ap.parse_args()

    ep = (a.out / "demo_episode").resolve()
    if a.out.exists():
        shutil.rmtree(a.out)
    shutil.copytree(SRC, ep)
    (ep / "images").mkdir()
    for shot, rgb in (("001", (180, 140, 90)), ("002", (120, 100, 60)), ("003", (90, 90, 90)), ("004", (160, 120, 80))):
        png(ep / "images" / f"{shot}.png", rgb)
    out = ep / "localization_output"
    print(f"episode: {ep}")

    # 1. prepare: stable line ids, batches, problems report
    tool("prepare_episode.py", ep)

    # 2. translate (scripted agent), 3. independent review, merged into the result file
    batch = json.loads((out / "batches" / "batch_01.json").read_text(encoding="utf-8"))
    result = translator(batch)
    dump(out / "work" / "batch_01.result.json", result)
    if a.broken != "skip-review":
        dump(out / "work" / "review_01.json", reviewer(result))
        tool("merge_reviews.py", ep)

    # 4. assemble deliverables, 5. structural validation
    tool("assemble_outputs.py", ep)
    tool("validate_localization.py", ep, "--ratio", "0")

    # 6. native-ear pass on the English: recorded, decided, applied; the edited line goes back to review
    tool("native_pass.py", "prepare", ep, "--target", "en-US-dub", "--parts", "1")
    dump(out / "native_pass" / "en-US-dub" / "agent_findings.json", native_editor_dub())
    tool("native_pass.py", "record", ep, "--target", "en-US-dub", "--file",
         out / "native_pass" / "en-US-dub" / "agent_findings.json", "--reviewer", "demo-native-editor (scripted)")
    tool("native_pass.py", "decide", ep, "--target", "en-US-dub", "--accept-all", "--decided-by", "demo-user")
    if a.broken != "skip-review":
        result = json.loads((out / "work" / "batch_01.result.json").read_text(encoding="utf-8"))
        dump(out / "work" / "review_native.json", reviewer(result, only=["004-01"]))
        tool("merge_reviews.py", ep, "--review-file", out / "work" / "review_native.json")
    tool("assemble_outputs.py", ep)
    tool("validate_localization.py", ep, "--ratio", "0")

    # 7. subtitle master with timing. The demo has no recorded audio, so the timing is marked
    #    ESTIMATED: the tools then name the files *.ESTIMATED.srt and the gate accepts nothing else.
    timing = "line_id,start_ms,end_ms,status\n" + "\n".join(
        f"{lid},{s},{e},ESTIMATED" for lid, s, e in (
            ("001-01", 0, 4600), ("001-02", 4700, 7900), ("002-01", 8000, 14400), ("003-01", 14400, 15900), ("004-01", 16000, 20200)))
    (out / "timing.csv").write_text(timing + "\n", encoding="utf-8")
    tool("build_subtitle_master.py", ep, "--timing", out / "timing.csv")

    # 8. subtitles ja-JP: scripted translator and reviewer, assembled, validated against the locale rules
    part = subtitle_translator_ja()
    dump(out / "subtitles" / "work" / "ja-JP" / "part_01.json", part)
    dump(out / "subtitles" / "work" / "ja-JP" / "review_part_01.json", subtitle_reviewer_ja(part))
    tool("assemble_subtitles.py", ep, "--locales", "ja-JP", "--fps", "25")
    tool("validate_subtitles.py", ep, "--locales", "ja-JP", "--fps", "25", "--video-ms", "20500")

    # 9. native-ear pass on the Japanese cues, then re-assemble and re-validate as the tool says
    tool("native_pass.py", "prepare", ep, "--target", "ja-JP", "--parts", "1")
    dump(out / "native_pass" / "ja-JP" / "agent_findings.json", native_editor_ja())
    tool("native_pass.py", "record", ep, "--target", "ja-JP", "--file", out / "native_pass" / "ja-JP" / "agent_findings.json",
         "--reviewer", "demo-native-editor-ja (scripted)")
    tool("native_pass.py", "decide", ep, "--target", "ja-JP", "--accept-all", "--decided-by", "demo-user")
    tool("assemble_subtitles.py", ep, "--locales", "ja-JP", "--fps", "25")
    tool("validate_subtitles.py", ep, "--locales", "ja-JP", "--fps", "25", "--video-ms", "20500")

    # 10. delivery snapshot, handoff note, delivery config
    tool("revision.py", "snapshot", ep, "--label", "v1")
    (out / "handoff").mkdir(exist_ok=True)
    (out / "handoff" / "README.md").write_text(
        "# Demo episode, delivery v1\n\nEnglish dub script and ja-JP subtitles (timing ESTIMATED, no audio was recorded).\n",
        encoding="utf-8")
    dump(out / "delivery.json", {"dest": str(a.out.resolve() / "delivery_dest"), "locales": ["ja-JP"], "fps": 25,
                                 "video_ms": 20500, "ratio": 0, "handoff_files": ["README.md"]})

    if a.broken == "edit-after-snapshot":
        tool("revision.py", "edit-en", ep, "--line", "001-02", "--text", "And you've never run this fast, ever.",
             "--reason", "late change nobody re-reviewed")
        tool("assemble_outputs.py", ep)

    # 11. the gate: re-runs the validators, then checks that every step happened
    r = tool("gate.py", ep, check=False)
    print("\n" + ("GATE PASS" if r.returncode == 0 else "GATE FAIL") + f"  report: {out / 'gate_report.md'}")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
