# Localization gate

The production tools from case 3, run end to end on a five-line demo episode.

```bash
python3 run_demo.py                            # prepare → translate → review → native pass → subtitles → snapshot → gate
python3 run_demo.py --break skip-review        # the reviewer never signs off: gate G4 fails
python3 run_demo.py --break edit-after-snapshot # a line changes after the delivery snapshot: G4 and G11 fail
python3 -m unittest -v                         # the three runs above, in temporary folders (~10 s)
```

`skill/` is the `narration-localization` Claude Code skill as used on the real episodes: 12 tools (standard library), 10 prompt templates, the per-locale subtitle rules and the references, plus `revision.py` from the companion `localization-revisions` skill. Two lines were changed so the copy finds its sibling files instead of `~/.claude/skills/...`; they are marked `# demo:`. Nothing else was edited. Four tools that need the production studio or external CLIs (`cell_map.py`, `timing_from_render.py`, `second_opinion.py`, `deliver.py`) are left out.

## What is scripted and what is real

In production the translator, the reviewer, the native-ear editor and the subtitle translator are separate Claude agents, each given one of the prompts in `skill/prompts/`. In `run_demo.py` each is a function that returns canned output in the exact format the prompt asks for. The run is therefore deterministic and needs no model.

Everything else is the real thing: `prepare_episode.py` assigns the line ids and builds the batch, `merge_reviews.py` refuses a review whose line ids do not match, `assemble_outputs.py` refuses to build deliverables while any line is untranslated, `validate_localization.py` and `validate_subtitles.py` check structure against the locale rules, `native_pass.py` records each suggestion with its decision and decider and sends an edited English line back to review, `revision.py snapshot` freezes what is delivered, and `gate.py` re-runs the validators and checks that each step happened before anything may be copied out.

## What the run shows

- **An accepted native-ear suggestion is not the end of that line.** `native_pass.py decide` applies it through `revision.py edit-en`, which sets the line's review status to `NOT_REVIEWED`. The gate's G4 then fails until an independent review of the edited line is merged. The demo does that; `--break skip-review` does not.
- **Timing is never invented.** The demo has no recorded audio, so its timing table is marked `ESTIMATED`. The tools then write `ja-JP.ESTIMATED.srt`, never `ja-JP.srt`, and G12 accepts only that.
- **The locale rules bite.** The first version of this demo's Japanese cues failed `validate_subtitles.py` at 4.4 characters per second against the Netflix limit of 4 for Japanese; the cue was shortened and the line given more time. The validator's output is kept in the run log.
- **A late edit is caught twice.** `--break edit-after-snapshot` changes one English line after the snapshot: G11 sees the delivered text no longer matches the snapshot, and G4 sees the line lost its review.

The gate's report is in Chinese, as the production one is; the last two lines of every report say that the program re-ran the validators and that AI review is not native-speaker review.
