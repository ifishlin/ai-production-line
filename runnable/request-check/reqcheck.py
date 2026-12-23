"""Check a model's reply before anything downstream is allowed to use it.

Extracted from the studio's ``req/reqcheck.py``. Every request the studio sends
to a model carries an envelope (which request it is, which step, which episode)
and a ``result_schema``: an *example* of what a good result looks like. The reply
comes back as free text. Three things are checked, in order, and the reply is
rejected on the first failure:

1. It parses as JSON and the envelope matches the request that was sent.
2. The ``result`` has the shape of the example (every key present, enums
   respected, element types right).
3. Request-specific rules, when any are registered for that request id.

A rejected reply is written to disk with its errors, the request is re-sent
with the errors attached, and after ``max_attempts`` the step stops and waits
for a person. Nothing here calls a model; that is the point.

Standard library only.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

ENUM_SEP = "|"
MAX_ENUM_OPTION_LEN = 8  # short options are enumerations; long strings are prose


def parse(text: str) -> dict:
    """Pull the first JSON object out of a reply.

    Models add code fences and surrounding prose; both are stripped. On
    2026-12-10 one reply was a complete object followed by a stray ``}``:
    ``json.loads`` fails on that, but a raw decode of the first complete object
    recovers it, so that is the fallback.
    """
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object in reply")
    try:
        return json.loads(t[a : b + 1])
    except json.JSONDecodeError:
        return json.JSONDecoder().raw_decode(t[a:])[0]


def match_example(example: Any, value: Any, path: str = "result") -> list[str]:
    """Compare ``value`` against an example of the expected result.

    dict: every key of the example must be present; a key written as ``<name>``
    stands for any key. list: when both are non-empty, each element is compared
    with the example's first element. str containing ``|``: an enumeration, the
    value must be one of the options. bool and numbers: type only.
    """
    errors: list[str] = []
    _match(example, value, path, errors)
    return errors


def _match(example: Any, value: Any, path: str, errors: list[str]) -> None:
    if isinstance(example, dict):
        if not isinstance(value, dict):
            errors.append(f"{path}: expected object")
            return
        for k, ex in example.items():
            if k.startswith("<"):
                for kk, vv in value.items():
                    _match(ex, vv, f"{path}.{kk}", errors)
                continue
            if k not in value:
                errors.append(f"{path}.{k}: missing")
            else:
                _match(ex, value[k], f"{path}.{k}", errors)
    elif isinstance(example, list):
        if not isinstance(value, list):
            errors.append(f"{path}: expected array")
            return
        if example and value:
            for i, v in enumerate(value):
                _match(example[0], v, f"{path}[{i}]", errors)
    elif isinstance(example, bool):
        if not isinstance(value, bool):
            errors.append(f"{path}: expected boolean")
    elif isinstance(example, (int, float)):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            errors.append(f"{path}: expected number")
    elif isinstance(example, str) and ENUM_SEP in example:
        opts = [x.strip() for x in example.split(ENUM_SEP)]
        if all(len(o) <= MAX_ENUM_OPTION_LEN for o in opts) and isinstance(value, str) and value and value not in opts:
            errors.append(f"{path}: '{value[:20]}' is not one of {ENUM_SEP.join(opts)}")


StepCheck = Callable[[dict], list[str]]


def check(request: dict, reply_text: str, step_checks: dict[str, StepCheck] | None = None) -> dict:
    """Run the three checks. Returns ``{"ok", "errors", "parsed"}``.

    ``request`` needs ``id`` and ``result_schema``; ``step_checks`` maps a
    request id to a function that inspects the parsed result and returns a list
    of error strings.
    """
    out: dict = {"ok": False, "errors": [], "parsed": None}
    try:
        parsed = parse(reply_text)
    except ValueError as e:
        out["errors"].append(str(e))
        return out
    out["parsed"] = parsed

    # 1. envelope
    for field in ("request", "result"):
        if field not in parsed:
            out["errors"].append(f"envelope: '{field}' missing")
    if out["errors"]:
        return out
    if parsed["request"] != request["id"]:
        out["errors"].append(f"envelope: reply is for {parsed['request']!r}, request was {request['id']!r}")
        return out

    # 2. shape
    schema = request.get("result_schema")
    if schema is not None:
        out["errors"] += match_example(schema, parsed["result"])
    if out["errors"]:
        return out

    # 3. request-specific rules
    fn = (step_checks or {}).get(request["id"])
    if fn:
        out["errors"] += fn(parsed["result"])

    out["ok"] = not out["errors"]
    return out


# ---------------------------------------------------------------------------
# One request-specific rule, as an example of the third check: a fact list
# must have unique integer numbers.

def facts_numbered(result: dict) -> list[str]:
    ns = [x.get("n") for x in result.get("facts", []) if isinstance(x, dict)]
    errors = []
    if len(ns) != len(set(ns)):
        errors.append("facts: duplicate n")
    if any(not isinstance(n, int) or isinstance(n, bool) for n in ns):
        errors.append("facts: n must be an integer")
    return errors


STEP_CHECKS: dict[str, StepCheck] = {"R2": facts_numbered}


if __name__ == "__main__":
    import sys
    from pathlib import Path

    here = Path(__file__).parent
    request = json.loads((here / "examples" / "request_R2.json").read_text())
    name = sys.argv[1] if len(sys.argv) > 1 else "reply_ok.txt"
    reply = (here / "examples" / name).read_text()
    result = check(request, reply, STEP_CHECKS)
    print(json.dumps({"reply": name, "ok": result["ok"], "errors": result["errors"]}, indent=1, ensure_ascii=False))
    sys.exit(0 if result["ok"] else 1)
