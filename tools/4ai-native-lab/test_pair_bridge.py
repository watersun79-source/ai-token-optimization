import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

from native_mailbox import Mailbox, Receipt
from pair_bridge import ClaudeFire, PairBridge, pr_notice

SECRET = b"mock-signing-key"
REPO = 23
PR = 118
ACTOR = 456


def frame(**changes):
    record = {"action": "created", "repository": {"id": REPO},
              "issue": {"number": PR, "pull_request": {}},
              "sender": {"id": ACTOR},
              "comment": {"id": 101, "body": "[T17 request] task=T17", "user": {"id": ACTOR}}}
    record.update(changes)
    return json.dumps(record).encode()


def signed(raw):
    return "sha256=" + hmac.new(SECRET, raw, hashlib.sha256).hexdigest()


class PairTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.box = Mailbox(Path(self.dir.name) / "box.sqlite")
        self.bridge = PairBridge(self.box, repo_id=REPO, pr=PR, actor_id=ACTOR, secret=SECRET)
        self.sent = []

    def ingest(self, raw):
        return self.bridge.ingest("issue_comment", signed(raw), raw, lambda id: id == 101)

    def test_signature_scope_marker_and_authenticated_origin(self):
        raw = frame()
        self.assertFalse(self.bridge.ingest("issue_comment", "sha256=bad", raw, lambda _: True))
        self.assertFalse(self.bridge.ingest("issue_comment", signed(raw), raw, lambda _: False))
        for row in [frame(action="edited"), frame(repository={"id": 1}),
                    frame(issue={"number": 118}), frame(issue={"number": 119,"pull_request": {}}),
                    frame(sender={"id": 777}),
                    frame(comment={"id":101,"body":"[T17 reply] task=T17","user":{"id":ACTOR}})]:
            self.assertFalse(self.ingest(row))
        self.assertTrue(self.ingest(raw))
        self.assertFalse(self.ingest(raw))

    def transport(self, request):
        self.sent.append(request)
        self.assertEqual(request.full_url, "https://api.anthropic.com/v1/claude_code/routines/trig_demo/fire")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer mock-token")
        data = json.loads(request.data)
        self.assertEqual(set(data), {"text"})
        self.assertIn("gh:23:118:101", data["text"])
        return 200, {"type":"routine_fire", "claude_code_session_id":"session_demo"}

    def test_mock_round_trip_uses_original_native_receipt_and_safe_notice(self):
        self.assertTrue(self.ingest(frame()))
        native = ClaudeFire("trig_demo", "mock-token", self.transport)
        self.assertEqual(self.box.tick({"claude": native}, set()), 0)
        self.assertEqual(self.box.tick({"claude": native}, {"claude"}), 1)
        self.assertEqual(self.box.tick({"claude": native}, {"claude"}), 0)
        self.assertEqual(self.box.status("gh:23:118:101"), "awaiting_native_reply")
        reply = Receipt("gh:23:118:101", "claude", "session_demo", "reply_1")
        self.assertFalse(self.box.accept(reply, {"claude": lambda _: False}))
        self.assertTrue(self.box.accept(reply, {"claude": lambda r: r == reply}))
        marker = pr_notice(reply, self.box)
        self.assertIn("reply_1", marker)
        self.assertNotIn("mock-token", marker)
        self.assertFalse(self.ingest(frame(comment={"id":102,"body":marker,"user":{"id":ACTOR}})))
        self.assertEqual(len(self.sent), 1)

    def test_rate_limit_does_not_retry(self):
        self.ingest(frame())
        def rate_limited(req):
            self.sent.append(req)
            return 429, {}
        self.box.tick({"claude": ClaudeFire("trig_demo","mock-token",rate_limited)}, {"claude"})
        self.assertEqual(self.box.status("gh:23:118:101"), "wake_unverified")
        self.assertEqual(self.box.tick({"claude": ClaudeFire("trig_demo","mock-token",rate_limited)}, {"claude"}), 0)
        self.assertEqual(len(self.sent), 1)

    def test_no_notice_on_fire_ack_alone(self):
        self.ingest(frame())
        self.box.tick({"claude": ClaudeFire("trig_demo","mock-token",self.transport)}, {"claude"})
        with self.assertRaises(ValueError):
            pr_notice(Receipt("gh:23:118:101","claude","session_demo","reply_1"), self.box)
