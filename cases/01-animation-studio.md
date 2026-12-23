# Case 1 · Animation studio: a 25-step pipeline where the checkpoint, not the model, says a step is done

**Input:** photographs of a book chapter. **Output:** an 8–20 minute narrated 2D animation in Chinese, with an English version made by case 3.
**Source project:** `stickman_pipeline` (private). 111 commits, 2026-11-06 → 2026-12-10, then daily use through December. Web UI + CLI, Python standard library, local only.

## What it does

A person photographs a chapter. The studio turns it into an episode in 25 steps: list every factual claim in the chapter and check each one against a source, write the script, draw maps and a character roster, break the script into shots, generate the images, pick the best candidate per shot, record narration with a trained voice, assemble a rough cut with sound effects, and finally produce the English version.

Each step is driven by *requests* to a model (Claude CLI or Codex), by a program, or by a person. 47 request types share one envelope. The person is asked at 7 stop points and otherwise only when something fails.

| | |
|---|---|
| Steps · stop points | 25 · 7 |
| Checkpoints | 64 (39 program checks on files, 16 rule checks with parameters, 9 ticked by a person) |
| Request types | 47, one envelope ([`request_envelope.json`](../artifacts/studio/request_envelope.json)) |
| Episodes in the workspace | 15 (chapters of one book); EP1 finished, EP2–EP5 at rough cut, EP6–EP15 through fact-checking |
| Action records | 40,602 lines of `actions.jsonl` across the 15 episodes, 2026-12-03 → 12-22 ([`action_counts.json`](../artifacts/studio/action_counts.json)) |
| Finished episode | EP1: 190 shots, 204 narration lines, 1080p25, 19 min 41 s in the English version |

## The three decisions that shaped it

**1. A valid reply is not a finished step.** A model's reply passes three checks (envelope, shape, request-specific rules; see [`runnable/request-check`](../runnable/request-check)). Passing them lets the reply be *adopted*. Whether the step is *done* is decided by the step's checkpoints, which look at the files on disk. The difference matters. On 2026-12-10, episode 8, the fact-listing request came back well-formed with `"facts": []` and a note that the input photos were not where the rules said. The reply was adopted, the checkpoint "fact list exists, at least one entry" failed on `0 records`, and the run stopped naming that checkpoint ([`actions_sample_ep8.jsonl`](../artifacts/studio/actions_sample_ep8.jsonl), lines 6–20). Without the second check, an empty fact list would have flowed into script writing.

**2. Every write is a record, and nothing writes around the system.** The workspace of an episode can only be changed through the web API or `cli.py`, which call the same code. Each write is appended to `actions.jsonl` with who did it (`you`, `claude`, `import`, `auto`), and each step owns the files it may write; a write to a file whose step is not in progress is refused (`423 WriteLocked`) unless the user's own words are attached as the override reason. `audit.py` looks for files changed without a record. Resetting a step snapshots everything first.

**3. Rules live in data, not in memory.** `checkpoints.json`, `rules.json`, `executors.json`, `requests/spec.json` and `text.json` hold the steps, the rules and parameters, who executes what, every request format and every string the UI prints. This came from a specific complaint by the user: a rule that only exists in a chat transcript or an assistant's memory gets dropped. A rule that the program reads is enforced or visibly fails.

## Failure handling, as built

- A reply that fails its checks is saved with the errors, re-sent with the errors attached, up to 3 attempts (`executors.json: max_attempts`). The third failure stops the step.
- CLI output matching `quota_patterns` ("usage limit", "limit reached") stops the whole batch, prints the recovery time, and the same command resumes later from where it stopped.
- `dryrun.py` runs the full pipeline with fake executors (no model, no image service) to catch breakage after a code change.
- Problems a model reports inside a reply (`problems: [...]`) are copied into the episode's `issues.json` so they survive the request.

## What I did and what the AI did

I designed the 25 steps, decided where a person must confirm, wrote the rules the checks enforce, reviewed every rough cut, and asked for each of the mechanisms above after seeing the failure that motivated it. Claude Code wrote nearly all of the Python (the commits carry its trailer) from those specifications, and the studio in turn drives Claude CLI and Codex as its executors. The image generation runs on Google Flow through a browser automation (`flowbot`) because the subscription has no API; narration uses a GPT-SoVITS voice trained on my own recordings.

## Limits

- One user, one machine. The web server has no auth and is not meant to be exposed.
- The checks verify structure and rules. Whether a script is good is still my judgement at the stop points.
- The source book is copyrighted; narration is rewritten, not read. The repo here shows a short excerpt of one episode only.
