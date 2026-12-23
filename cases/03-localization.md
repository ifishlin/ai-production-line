# Case 3 · Localization: translation with an independent reviewer, and a delivery gate that re-runs the checks

**Input:** the Chinese narration of a finished episode (one line per shot, with the image of each shot). **Output:** a US-English dub script for TTS, and Japanese, German and Latin-American Spanish subtitles with real timing.
**Source project:** `manga_localization`, later packaged as two reusable Claude Code skills (`narration-localization`, `localization-revisions`). 14 tools, 2,604 lines, standard library only; 10 prompt templates; per-locale subtitle rules for 8 languages.

| | Episode 1 | Episode 2 |
|---|---:|---:|
| Narration lines (Chinese → English) | 204 | 209 |
| Shots with an image opened by the translator | 190 / 190 | 209 / 209 |
| Subtitle cues reviewed (ja-JP, de-DE, es-419) | 1,192 | 965 |
| Native-ear suggestions on the English: adopted / declined | 12 / 1 | 11 / 2 |
| Structural validation | 0 errors, 1 warning | 0 errors, 16 warnings |
| Delivery gate | 15 / 15 PASS | 15 / 15 PASS |

**Run it:** [`runnable/localization-gate`](../runnable/localization-gate) runs these same tools end to end on a five-line demo episode, and shows the gate refusing a skipped review and a late edit.

Reports as produced: [`gate_report_ep1.md`](../artifacts/localization/gate_report_ep1.md), [`gate_report_ep2.md`](../artifacts/localization/gate_report_ep2.md), [`validation_report_ep2.md`](../artifacts/localization/validation_report_ep2.md). Two review rows with every field: [`review_rows_sample.csv`](../artifacts/localization/review_rows_sample.csv).

## How a line is translated

1. **Prepare.** A program assigns a stable `line_id` to every line (`054-02`: shot 54, second line), checks that every shot has its image, and cuts the episode into batches with surrounding context.
2. **Style sheet first.** Before any batch is translated, one pass over the whole episode writes the terms, the tense, the person, the unit conversions and the lines that set up jokes paid off later. Several translators then work in parallel on different stretches and stay consistent because they share it.
3. **Translate with the picture open.** Each batch prompt carries the image of each shot, and the result records what the translator saw and whether it changed the wording (`visual_checked`, `image_reasoning`). The method is adapted from Lippmann et al., COLING 2025 (line-numbered, image-aided manga translation); the sources file says exactly which parts of that work were read and which were not.
4. **Independent review.** A separate agent scores every line on fidelity, naturalness, humor, visual fit, structure, speakability and consistency, and *cannot edit*. Failed lines go back to the translator; three rounds at most. Its scores and comments are in the review CSV.
5. **Native-ear pass.** A third prompt reads the English as an American voice-over editor would, looking only for translationese and words a TTS voice stumbles on. Each suggestion is recorded with a decision and who made it. One suggestion in episode 1 was declined because adopting it would have changed a line that had already been recorded.
6. **Validate.** A program checks the structure: every id present once and in order, pause markers matched, glossary terms present, line lengths estimated. It says in its own header that it checks structure only; meaning and humor come from the review, and AI review is not native-speaker validation. Warnings stay visible rather than being silenced: episode 2's 16 are all glossary terms the translator deliberately rendered differently.

## The delivery gate

`gate.py` is one program that checks *the whole process was done*, not that the files look right. It re-runs the validators itself rather than trusting an old report, then checks for evidence of each step: every line and cue independently reviewed, native-ear pass recorded and decided, shot map current, snapshot current, handoff notes present, and **no fabricated timing**: subtitle files may only be written from a timing table produced by the actual rendered video. `deliver.py` refuses to copy anything unless the gate passes.

## Subtitles

Each locale has a rules file derived from the Netflix timed-text style guides, with the URL and the date it was read ([`subtitle_rules_ja-JP.json`](../artifacts/localization/subtitle_rules_ja-JP.json): 13 full-width characters per line, 4 characters per second for adult audiences). Subtitles are translated from the Chinese directly, per language in parallel, then condensed to the locale's reading speed and reviewed cue by cue. Text is drafted while timing is `PENDING`; SRT/VTT exist only once timing is `VERIFIED`. In the third delivery of episode 1, five narration lines that span two or three shots were split so that no cue crosses a shot cut. First cues: [`ja-JP`](../artifacts/localization/ja-JP_first_cues.srt), [`de-DE`](../artifacts/localization/de-DE_first_cues.srt).

## Fitting the dub to the picture

The English is longer than the Chinese, and the pictures are fixed. A separate step measures each English line as synthesized, compares it with the room available in its shot, and chooses a playback speed per shot. Episode 1: 190 shots, all at 1.25× (one at 1.26×), median fill 85 % of the available room, no line over. The English dub script in the final delivery is then re-exported from what was actually recorded, so the delivered text and the audio match word for word.

## Revisions after delivery

The Chinese narration changed after the English had been made (11 lines in episode 1, factual corrections such as 66.5 → 66 million years). The second skill finds exactly which English lines, TTS clips and subtitle cues are affected and redoes only those, leaving everything else and its review record untouched.

## What I did and what the AI did

I set the method (stable ids, picture-aided batches, a reviewer that cannot edit, decisions recorded with their maker), chose the sources, and made the calls the process escalated to me. Claude performed the translation, the review and the native-ear pass as separate agents with separate prompts, and wrote the tools. No model was trained and no API key is needed; the whole process runs inside a Claude Code session.

## Limits

The numbers measure coverage and process, not quality. 1,192 reviewed cues means every cue was read by a second agent and either passed or revised; it does not mean a Japanese speaker has approved them. The gate report says this in its last line, and so should anyone quoting these figures.
