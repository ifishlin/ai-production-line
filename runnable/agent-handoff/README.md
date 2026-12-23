# Agent Handoff · Two agents, one translation brief

Give a reviewer a Chinese source and a flawed English draft. The reviewer can send feedback directly to a translator, who can ask a question or submit a revision. The agents decide when to hand work back. A Python router delivers messages and enforces the rules. No person needs to copy text between chat windows.

**[Read the original brief](examples/brief.json) · [Inspect a real local run](examples/run.json)**

```mermaid
flowchart LR
    B[Brief and draft] --> R[Reviewer]
    R -->|Request revision| T[Translator]
    T -->|Ask or submit| R
    R -->|Approve| V{Phrase checks}
    V -->|Veto with feedback| T
    V -->|Pass| A[Accepted]
    R -->|Escalate| H[Human review]
    T -->|Escalate| H
```

## Run it

Use Python 3.10+ and a running local Ollama server. The Python client uses only the standard library.

```bash
ollama pull qwen2.5:7b
python3 handoff.py
```

Both agents use the same local model by default, with separate system prompts, action permissions and inference calls. They share the brief and message history. To assign different installed models, use `--reviewer` and `--translator`. To try another translation, copy the example JSON, edit the instructions and phrase lists, and pass `--brief your-file.json`.

## What to inspect

- **Autonomy.** Each model selects a permitted action and writes its own feedback or revision. The router maps the action to the recipient. The decision to request a revision comes from the model.
- **Authority.** Only the translator can change the draft. Only the reviewer can propose acceptance. A deterministic check can veto acceptance when a required phrase is missing or a forbidden phrase appears.
- **Stopping.** Repeated drafts, malformed messages, unavailable models, explicit escalation and the six-turn limit return a human-review result with exit code 1. Accepted runs exit with code 0.
- **Limits.** This is a bounded, turn-based collaboration demo. Shared model biases can survive review. Phrase checks cover literal requirements and cannot certify translation quality.

## Test without Ollama

```bash
python3 -m unittest -v
```

The tests inject scripted replies to exercise routing, vetoes, permissions and stopping behavior. The saved example uses live inference. Model outputs can vary.
