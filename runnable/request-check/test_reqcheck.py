import json
import unittest
from pathlib import Path

from reqcheck import STEP_CHECKS, check, match_example, parse

HERE = Path(__file__).parent
REQUEST = json.loads((HERE / "examples" / "request_R2.json").read_text())


def reply(name: str) -> str:
    return (HERE / "examples" / name).read_text()


class ParseTests(unittest.TestCase):
    def test_strips_fences_and_prose(self):
        self.assertEqual(parse(reply("reply_ok.txt"))["request"], "R2")

    def test_recovers_from_trailing_brace(self):
        self.assertEqual(parse(reply("reply_extra_brace.txt"))["result"]["count"], 2)

    def test_no_object_raises(self):
        with self.assertRaises(ValueError):
            parse("Sorry, I could not read the pages.")


class MatchTests(unittest.TestCase):
    def test_missing_key_and_wrong_types(self):
        errors = match_example({"a": 0, "b": "", "c": True}, {"a": "x", "c": 1})
        self.assertEqual(sorted(errors), ["result.a: expected number", "result.b: missing", "result.c: expected boolean"])

    def test_enum(self):
        self.assertEqual(match_example({"kind": "fact|claim"}, {"kind": "claim"}), [])
        self.assertEqual(match_example({"kind": "fact|claim"}, {"kind": "joke"}), ["result.kind: 'joke' is not one of fact|claim"])

    def test_long_options_are_prose_not_enum(self):
        self.assertEqual(match_example({"note": "one sentence|or a longer explanation"}, {"note": "anything"}), [])

    def test_wildcard_key(self):
        self.assertEqual(match_example({"<photo>": {"page": 0}}, {"01.jpg": {"page": 1}, "02.jpg": {"page": "x"}}), ["result.02.jpg.page: expected number"])

    def test_list_elements_follow_first_example(self):
        self.assertEqual(match_example([{"n": 0}], [{"n": 1}, {}]), ["result[1].n: missing"])


class CheckTests(unittest.TestCase):
    def test_good_reply_passes_all_three(self):
        out = check(REQUEST, reply("reply_ok.txt"), STEP_CHECKS)
        self.assertTrue(out["ok"], out["errors"])

    def test_extra_brace_still_passes(self):
        self.assertTrue(check(REQUEST, reply("reply_extra_brace.txt"), STEP_CHECKS)["ok"])

    def test_bad_shape_is_rejected_with_paths(self):
        out = check(REQUEST, reply("reply_bad_shape.txt"), STEP_CHECKS)
        self.assertFalse(out["ok"])
        self.assertIn("result.count: expected number", out["errors"])
        self.assertIn("result.reshoot: missing", out["errors"])
        self.assertIn("result.facts[0].kind: 'trivia' is not one of fact|claim|number|date", out["errors"])
        self.assertIn("result.facts[1].kind: missing", out["errors"])

    def test_wrong_request_id(self):
        out = check(REQUEST, '{"request": "R3", "result": {}}')
        self.assertEqual(out["errors"], ["envelope: reply is for 'R3', request was 'R2'"])

    def test_step_rule_runs_only_after_shape_passes(self):
        text = json.dumps({"request": "R2", "result": {"chapter": "c", "count": 2, "reshoot": [], "facts": [
            {"n": 1, "page": 1, "text": "a", "kind": "fact"}, {"n": 1, "page": 1, "text": "b", "kind": "fact"}]}})
        out = check(REQUEST, text, STEP_CHECKS)
        self.assertEqual(out["errors"], ["facts: duplicate n"])


if __name__ == "__main__":
    unittest.main()
