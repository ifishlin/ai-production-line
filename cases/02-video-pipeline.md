# Case 2 · Video pipeline: 26 gates, one cost ledger, and a rule that every bug becomes a check

**Input:** a URL or a news topic. **Output:** a subtitled explainer or a vertical short, ready to upload.
**Source project:** `Video_pipeline` (private). 481 commits, 2026-08-25 → 2026-11-08. Python, FFmpeg, faster-whisper, a local Qwen model over an SSH tunnel to Ollama, and the Claude CLI.

## Two stages

```
URL ──[stage 1: produce.py, 8 steps]──▶ a publishable video
                                            │
                                            └──[stage 2: editor]──▶ a mended video (only when stage 1 fell short)
```

Stage 1 is the product; stage 2 is a safety net. The project README says it plainly: anything that cannot be done automatically is a gap in stage 1, not something "left for a person".

```
[1/8] Prepare       download or read a file, extract audio
[2/8] Transcribe    faster-whisper once; then revisit only the silences in sensitive mode
[3/8] Connect       pick who answers this run: qwen / claude / none / replay / ask
[4/8] Correct       mend misheard proper nouns, translate
[5/8] Audit & mend  deterministic audit of the captions; mechanical repairs, rolled back if the score gets worse
[6/8] Review        the model reads what will actually go out, not the draft
[7/8] Plan cards    where an information card goes and what it says
[8/8] Render        burn captions and cards, write final.mp4
```

Step 5 is extracted as [`runnable/subtitle-qa`](../runnable/subtitle-qa). The transcription step's gap-filling is a small example of the house style: sensitive decoding recovers quiet speech but invents words when applied to a whole video, so it is applied only to stretches with no caption, and every recovered line passes three filters (silence probability, a confidence floor, similarity to nearby captions) and is written to `gap_report.json` with its reason, accepted or not.

## The gates

The script that becomes a video passes `measure()`, a list of 26 named gates. 20 block the build; 6 warn. Each gate has a one-line reason, and each reason is a real failure. A few:

| Gate | Blocks | Why it exists |
|---|---|---|
| `uncredited` | yes | Three quoted clips shipped without a source credit; the channel logo was still there so nobody noticed |
| `samey` | yes | Six identical word cards in a row at the end; each fine alone, together a slideshow |
| `unchecked` | yes | A picture was chosen from its search term without being opened; a wall-mounted fuse box became "close-up of a bill" |
| `stand_in` | yes | A stock photo of a stranger under a real person's name |
| `resaid` | yes | Lines were edited, the spoken script was not; the video read the old line. Fixed with a fingerprint of the line at the time the narration was written |
| `clipped` | yes | A caption that wraps to three lines loses its tail, and only in the burned frame |
| `simplified` | yes | Simplified Chinese slipped through; checked by double OpenCC conversion |
| `hollow` | warn | One second of speech over a four-and-a-half-second shot is not a pause, it is an unfinished line |

The project's `CLAUDE.md` turns this into a rule for the assistant: after fixing a bug, ask whether the rule can become a gate, a step in the flow, or something that is produced every time so that looking is forced. Its justification is an observation from the project's own history: every rule that was ever violated was one written only in a document; every rule that held was one a program computed. And visual errors never raise. A photo pushed off-frame, a cut-off caption, a missing credit: no exception, no failed test, the build succeeds. They exist only when someone looks.

## Costs are measured, not estimated

Every call to the Claude CLI is appended to `costs/ledger.jsonl` with the task, model, seconds, token counts by class (new, cache write, cache read, output) and the price. [`ledger_summary.json`](../artifacts/video/ledger_summary.json) aggregates it:

- **369 calls, US$106.59, 2.52 M output tokens** over 9 working days (2026-10-16 → 11-17), for one long-form production and its English twin.
- Opus 295 calls / $91.76; Sonnet 74 calls / $14.83.
- The most expensive tasks were matching footage to the timeline ($21.31, 134 calls) and planning shots ($20.34, 45 calls, 3.5 hours of model time).
- Two calls failed; the ledger keeps the error text.

`docs/MEASURING.md` uses the same columns to compare two prompting strategies for the same four steps: $2.05 vs $2.42, with cache reads and thinking tokens separated, so the choice was made on numbers.

## Shipping

`tools/release.py` lists every field that will be attached to the upload (title, category, language, privacy, made-for-kids, AI disclosure, thumbnail) and refuses the batch if any video fails `publish.check_youtube()`. Uploads are private by default and idempotent: `uploaded.json` records the video id so a re-run never uploads twice. Making a video public is a button the person presses in YouTube Studio, on purpose not automated. Eight shorts (Chinese and English versions) were uploaded this way in October 2026.

`docs/PLATFORM.md` compares YouTube's *Inauthentic Content* policy, quoted with its retrieval date, against what the pipeline actually produces, line by line, and marks which conclusions are guesses.

## Tested with a weak model on purpose

`docs/TESTED.md` records a full run with a local 7B model: the mechanism passed every step, and the model's output failed the gate at step 5. The two verdicts are kept apart. A pipeline that only works with the strongest model is not tested; one whose gates catch a weak model's output is.

## What I did and what the AI did

I set the two-stage principle, wrote every rule that became a gate after seeing the failure, decided what gets measured, and watched the videos. Claude Code wrote the code: 450 of the 481 commits carry its co-author trailer. The pipeline then uses a local Qwen model for proofreading and translation and the Claude CLI for writing, so the project is both built with and built on language models.

## Limits

- No unit tests in the source project. The gates test the *output*; the code is exercised by running it. I would not ship this to a team without a test suite.
- Step 7 (what deserves an explanatory card, and from which source) is the largest unsolved part, and the README says so rather than hiding it.
- Shorts built from news reporting are not shown here; this repo includes only aggregate numbers from that work.
