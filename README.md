# AI production line

Three systems I built with and on language models between August and December 2026, which together take a book chapter to a narrated animation in Chinese and then to an English dub with Japanese, German and Spanish subtitles. This repository is the case study: what each system does, the numbers it produced, the parts of it that run here, and what the AI did versus what I did.

**Demo site with the YouTube episode:** https://ifishlin.github.io/ai-production-line/

```
photos of a chapter ──▶ [1] animation studio ──▶ Chinese episode ──▶ [3] localization ──▶ English dub + ja/de/es subtitles
                                                                         ▲
a URL or news topic ──▶ [2] video pipeline ──▶ subtitled explainer     (same gate design, same validators)
```

| | [1 · Animation studio](cases/01-animation-studio.md) | [2 · Video pipeline](cases/02-video-pipeline.md) | [3 · Localization](cases/03-localization.md) |
|---|---|---|---|
| Turns | book chapter photos | a URL or topic | Chinese narration + shot images |
| into | a 20-minute 2D animation | a subtitled explainer or short | US-English dub script, 3 subtitle locales |
| Models | Claude CLI, Codex, image and voice models | Claude CLI, local Qwen 7B, faster-whisper | Claude, as 3 separate agents |
| Size | 111 commits, 25 steps, 47 request types | 481 commits, 8 steps, 80+ modules | 14 tools, 10 prompts, 8 locale rule files |
| Evidence | 40,602 action records over 15 episodes | 26 gates; 369 priced model calls, US$106.59 | 2 episodes, 413 lines, 2,157 cues, 15/15 gates |
| Runs here | [`request-check`](runnable/request-check) | [`subtitle-qa`](runnable/subtitle-qa) | [`localization-gate`](runnable/localization-gate), [`agent-handoff`](runnable/agent-handoff) |
| Read here | [`source-excerpts/animation-studio`](source-excerpts/animation-studio) | [`source-excerpts/video-pipeline`](source-excerpts/video-pipeline) | the whole toolset, in `localization-gate/skill` |

## What they have in common

The same five habits run through all three. Each came from a failure, and each case file names the failure.

1. **A model's reply is checked before anything uses it, and a valid reply is still not a finished step.** Envelope, shape, rules; then the checkpoint looks at the files on disk. (case 1)
2. **A bug, once fixed, becomes a check.** A gate the build cannot pass, a step that puts the thing in front of you, or an output produced every time so that looking happens. Rules that live only in a document were the ones that got broken. (case 2)
3. **The model that produced something does not judge it.** Translation and review are separate agents with separate prompts; the reviewer cannot edit. (case 3)
4. **Every decision and every write is a record.** Who did it, when, with what reason; native-speaker suggestions are recorded with the decision and the decider; an override needs the user's own words. (cases 1, 3)
5. **Cost and coverage are measured, not estimated**, and the numbers say what they do not cover. 1,192 reviewed cues is review coverage, not a native speaker's approval. (cases 2, 3)

## Run something

Everything uses the Python standard library (3.10 or newer) and no model. `agent-handoff` can also do a live run against a local Ollama; its tests do not need one.

```bash
cd runnable/localization-gate && python3 run_demo.py        # the real localization tools, end to end, on a 5-line episode
cd runnable/localization-gate && python3 run_demo.py --break skip-review   # and the gate refusing a skipped step
cd runnable/request-check     && python3 reqcheck.py reply_bad_shape.txt   # a model reply rejected, with the path of each fault
cd runnable/subtitle-qa       && python3 check_subtitles.py examples/captions.json
cd runnable/agent-handoff     && python3 -m unittest
```

`localization-gate` is the production toolset itself (12 tools, 10 prompts, 8 locale rule files), with the four model agents replaced by scripted functions so the run is deterministic. The other three are small extracts rewritten to stand alone. Each folder has tests: `python3 -m unittest` inside it.

## Read the source

[`source-excerpts/`](source-excerpts) holds 13 files copied unchanged from the two private projects: the studio's checkpoint, rule, executor and request tables and its reply checker; the video pipeline's gate list, subtitle audit, transcription, release tool, working rules, cost comparison, platform-policy review and local-model test log.

## Artifacts

Files taken from the live projects as they were produced, lightly trimmed, not rewritten. They are in Chinese where the projects are; the case files explain them.

| | |
|---|---|
| [`artifacts/studio/`](artifacts/studio) | an excerpt of the checkpoints table, the request envelope and the 47 request ids, action counts, 24 consecutive action records showing a failed checkpoint and the stop, and one reply-check result |
| [`artifacts/video/`](artifacts/video) | the cost ledger aggregated by day and by task |
| [`artifacts/localization/`](artifacts/localization) | the delivery gate reports of both episodes, a validation report, two full review rows, the first subtitle cues in Japanese and German, the Japanese timed-text rules |

## Who did what

The code in the three source projects was written by Claude Code and Codex from my specifications; in the video pipeline 450 of 481 commits carry Claude's co-author trailer. I designed the workflows, wrote the rules the checks enforce, reviewed every output that reached a person, and asked for each mechanism after seeing the failure that needed it. The runnable extracts and this write-up were produced the same way and I ran what is shown.

The source projects are private. The animation adapts chapters of a published book (narration rewritten, not read), and the demo site links to the published episode on YouTube. The video pipeline's news shorts are not included; only aggregate numbers from that work are.

## License

Code in `runnable/` is under the MIT license (see `LICENSE`). The video excerpt, frames, and the artifacts under `artifacts/` are shown for review and are not licensed for reuse.
