# Request check

The gate between a model's reply and everything that uses it. Extracted from the animation studio's `req/reqcheck.py` (case 1).

```bash
python3 reqcheck.py reply_ok.txt            # passes
python3 reqcheck.py reply_extra_brace.txt   # a real failure mode from 2026-12-10: recovered
python3 reqcheck.py reply_bad_shape.txt     # rejected, with the path of every fault
python3 -m unittest -v                      # 13 tests, standard library only
```

Every request the studio sends carries a `result_schema`: not a JSON Schema, an *example* of a good result. Keys must be present, a string written as `fact|claim|number|date` is an enumeration, a list's elements follow its first element, numbers and booleans are checked by type. Writing the schema as an example keeps it readable by the person who writes the prompt and by the model that receives it; the same object is pasted into the request text.

A reply goes through three checks in order and stops at the first failure:

1. **Envelope.** It parses as JSON and names the request it answers. Code fences and prose are stripped. A complete object followed by a stray `}` is read as the object, because that happened and the content was fine.
2. **Shape.** The `result` matches the example.
3. **Rules for this request.** A function registered per request id. The example here: fact numbers must be unique integers.

What happens on failure is the studio's business, not this file's: the reply is saved with its errors, the request is re-sent with the errors attached, and after three attempts the step stops and names the unmet checkpoint. A reply that passes all three is still not a finished step. The step's checkpoint is checked separately against the files on disk, which is how a syntactically perfect reply with zero facts in it was caught (see `artifacts/studio/actions_sample_ep8.jsonl`).
