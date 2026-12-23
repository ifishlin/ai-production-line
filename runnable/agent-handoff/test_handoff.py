import json
import unittest
from pathlib import Path

from handoff import collaborate

BRIEF = json.loads(Path("examples/brief.json").read_text())
MODELS = {"reviewer": "test", "translator": "test"}
FIXED = "Please give Lin the blue notebook before 3 PM."


def simulate(*actions):
    replies = iter(actions)

    def respond(role, model, brief, history):
        expected, action, draft = next(replies)
        assert role == expected
        return json.dumps({"action": action, "draft": draft, "message": "Test message"})

    return collaborate(BRIEF, MODELS, respond, budget=len(actions))


class HandoffTest(unittest.TestCase):
    def test_revision_and_approval(self):
        result = simulate(("reviewer", "request_revision", ""),
                          ("translator", "submit", FIXED),
                          ("reviewer", "approve", ""))
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["draft"], FIXED)

    def test_premature_approval_is_vetoed(self):
        result = simulate(("reviewer", "approve", ""), ("translator", "submit", FIXED))
        self.assertEqual(result["messages"][1]["action"], "veto")
        self.assertEqual(result["status"], "human")

    def test_unauthorized_approval(self):
        result = simulate(("reviewer", "request_revision", ""), ("translator", "approve", ""))
        self.assertEqual(result["status"], "human")

    def test_stalled_work(self):
        result = simulate(("reviewer", "request_revision", ""),
                          ("translator", "submit", BRIEF["draft"]))
        self.assertEqual(result["reason"], "Repeated draft")

    def test_blocker(self):
        self.assertEqual(simulate(("reviewer", "escalate", ""))["status"], "human")
