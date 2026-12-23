# Source excerpts

Files copied unchanged from the two private source projects, chosen because they carry the design decisions the case files describe. They are not runnable on their own (they import the rest of their projects); they are here to be read. Comments and documents are in Chinese, as the projects are.

## animation-studio (case 1)

| File | What to look for |
|---|---|
| `checkpoints.json` | The 25 steps and their 64 checkpoints: `auto` (a program checks a file), `rule` (a program checks a rule with parameters from `rules.json`), `manual` (a person ticks it), `stop` (the user must confirm). `writes` says which files each step owns; writing one outside its step is refused. |
| `rules.json` | Every "may / must not" per step, with parameters. `common_must_not` is the user's own list, kept in data so it cannot be forgotten. |
| `executors.json` | Who receives each request and how: Claude CLI, Codex, the Claude in the chat, the user through a form, or a script. `max_attempts: 3`; `quota_patterns` stop a batch when a CLI reports its usage limit. |
| `requests_spec.json` | The envelope every request shares and the 47 request definitions, each with its inputs, rules and a `result_schema` written as an example. |
| `reqcheck.py` | The three checks on a reply (envelope, shape, per-request rules) and the per-request rule functions. `parse()` carries the 2026-12-10 stray-brace case. The core of it is reproduced, runnable, in `runnable/request-check`. |

## video-pipeline (case 2)

| File | What to look for |
|---|---|
| `script.py` | `GATES` near the top: 26 named gates, each with the failure it exists for, then `measure()`, which runs them. The rest of the file is the script model they measure. |
| `audit.py` | The deterministic subtitle audit: what can be measured is measured here so that only doubtful runs need eyes. Extracted, runnable, as `runnable/subtitle-qa`. |
| `transcribe.py` | Whisper once, then sensitive decoding only inside the silences, with three filters and a `gap_report.json` that records every accepted and rejected line. |
| `release.py` | Pre-upload listing of every field that cannot be changed after upload, a batch that refuses if any video fails, idempotent uploads, private by default. |
| `CLAUDE.md` | The project's working rules for the assistant. The first section is the rule that a fixed bug becomes a gate, with the table of bugs that did. |
| `MEASURING.md` | Two prompting strategies compared on tokens by class, seconds and dollars per step. |
| `PLATFORM.md` | YouTube's monetisation policy, quoted with its retrieval date, compared line by line with what the pipeline produces; guesses marked as guesses. |
| `TESTED.md` | A full run with a local 7B model, step by step, with the mechanism's result and the model's output judged separately. |

The localization tools (case 3) are not excerpted here because they are included whole, and run, in `runnable/localization-gate/skill/`.
