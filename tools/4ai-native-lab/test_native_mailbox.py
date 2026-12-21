import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from native_mailbox import Event, Mailbox, Receipt


class MailboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "mail.db"
        self.box = Mailbox(self.path)
        self.event = Event("board:T17:1", "chatgpt", "claude", "T17")
        self.calls = []
        self.wake = {"claude": self.fire}

    def fire(self, event, /):
        self.calls.append(event)
        return "fire-123"

    def test_only_recipient_is_woken(self):
        self.box.ingest(self.event)
        self.box.tick({**self.wake, "gemini": self.fail}, {"claude"})
        self.assertEqual(self.calls, [self.event])
        self.assertEqual(self.box.status(self.event.id), "awaiting_native_reply")

    def test_unavailable_route_and_quota_do_not_wake(self):
        self.box.ingest(self.event)
        self.box.tick({}, {"claude"})
        self.box.tick(self.wake, set())
        self.assertEqual(self.box.status(self.event.id), "pending")
        self.assertFalse(self.calls)

    def test_duplicate_replay_and_restart_do_not_wake_again(self):
        self.assertTrue(self.box.ingest(self.event))
        self.assertFalse(self.box.ingest(self.event))
        self.box.tick(self.wake, {"claude"})
        Mailbox(self.path).tick(self.wake, {"claude"})
        self.assertEqual(len(self.calls), 1)

    def test_conflicting_event_id_is_rejected(self):
        self.box.ingest(self.event)
        with self.assertRaises(ValueError):
            self.box.ingest(Event(self.event.id, "chatgpt", "pickle", "T17"))

    def test_parallel_scans_claim_once(self):
        self.box.ingest(self.event)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda _: Mailbox(self.path).tick(self.wake, {"claude"}), range(12)))
        self.assertEqual(len(self.calls), 1)

    def test_uncertain_wake_is_not_retried(self):
        self.box.ingest(self.event)
        def timeout(event):
            self.calls.append(event)
            raise TimeoutError("uncertain")
        self.box.tick({"claude": timeout}, {"claude"})
        self.box.tick(self.wake, {"claude"})
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.box.status(self.event.id), "wake_unverified")

    def test_reply_requires_matching_verifier_and_binding(self):
        self.box.ingest(self.event)
        self.box.tick(self.wake, {"claude"})
        native = Receipt(self.event.id, "claude", "fire-123", "reply-1")
        self.assertFalse(self.box.accept(native, {}))
        self.assertFalse(self.box.accept(native, {"claude": lambda x: False}))
        for bad in (Receipt(self.event.id, "gemini", "fire-123", "reply-1"),
                    Receipt(self.event.id, "claude", "wrong-fire", "reply-1")):
            self.assertFalse(self.box.accept(bad, {"claude": lambda x: True, "gemini": lambda x: True}))
        self.assertTrue(self.box.accept(native, {"claude": lambda x: x == native}))
        self.assertFalse(self.box.accept(native, {"claude": lambda x: True}))
        self.assertEqual(self.box.status(self.event.id), "replied")

    def test_free_scan_has_bounded_work_and_no_fanout(self):
        for i in range(5):
            self.box.ingest(Event(f"board:T{i}:1", "chatgpt", "claude", f"T{i}"))
        self.assertEqual(self.box.tick(self.wake, {"claude"}, limit=2), 2)
        self.assertEqual(len(self.calls), 2)

    def test_all_four_slots_round_trip_only_with_their_native_route(self):
        names = ("chatgpt", "claude", "gemini", "pickle")
        calls = []
        def adapter(name):
            def wake(event):
                self.assertEqual(event.recipient, name)
                calls.append(name)
                return f"native-{name}"
            return wake
        routes = {name: adapter(name) for name in names}
        for i, name in enumerate(names):
            event = Event(f"board:T{i}:1", names[i-1], name, f"T{i}")
            self.box.ingest(event)
            self.assertEqual(self.box.tick(routes, set(names)), 1)
            receipt = Receipt(event.id, name, f"native-{name}", f"reply-{name}")
            self.assertTrue(self.box.accept(receipt, {name: lambda r: r == receipt}))
        self.assertEqual(tuple(calls), names)

    def test_invalid_recipient_and_self_routing_rejected(self):
        for name in ("any", "oracle", "chatgpt"):
            with self.assertRaises(ValueError):
                self.box.ingest(Event("board:T17:1", "chatgpt", name, "T17"))


if __name__ == "__main__":
    unittest.main()
