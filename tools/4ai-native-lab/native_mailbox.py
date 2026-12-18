"""Isolated T17 native-only handoff core. No network clients or scheduled entry point."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3

SLOTS = frozenset(("chatgpt", "claude", "gemini", "pickle"))
IDENT = re.compile(r"[A-Za-z0-9._:-]{1,128}")


@dataclass(frozen=True)
class Event:
    id: str
    sender: str
    recipient: str
    task_id: str


@dataclass(frozen=True)
class Receipt:
    event_id: str
    agent: str
    wake_id: str
    reply_id: str


def valid_id(value):
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


class Mailbox:
    def __init__(self, path: Path):
        self.path = path
        with closing(self._db()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS message(
                id TEXT PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL,
                task TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                wake TEXT, reply TEXT, UNIQUE(recipient, reply))""")

    def _db(self):
        return sqlite3.connect(self.path, timeout=8, isolation_level=None)

    def ingest(self, event):
        """Only an authenticated ingress may create Event objects from board data."""
        if (event.sender not in SLOTS or event.recipient not in SLOTS
                or event.sender == event.recipient
                or not valid_id(event.id) or not valid_id(event.task_id)):
            raise ValueError("invalid routing event")
        with closing(self._db()) as db:
            result = db.execute(
                "INSERT INTO message(id,sender,recipient,task) VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING",
                (event.id, event.sender, event.recipient, event.task_id))
            if result.rowcount:
                return True
            prior = db.execute("SELECT sender,recipient,task FROM message WHERE id=?", (event.id,)).fetchone()
            if prior != (event.sender, event.recipient, event.task_id):
                raise ValueError("event id conflicts with prior routing")
            return False

    def status(self, event_id):
        with closing(self._db()) as db:
            row = db.execute("SELECT state FROM message WHERE id=?", (event_id,)).fetchone()
            return row[0] if row else None

    def tick(self, native_wakers, free_slots, *, limit=1):
        """The trusted caller supplies verified native routes and freshly budgeted slots."""
        if not isinstance(limit, int) or not 1 <= limit <= 16:
            raise ValueError("limit outside 1..16")
        eligible = sorted(SLOTS & set(native_wakers) & set(free_slots))
        if not eligible:
            return 0
        attempts = 0
        for _ in range(limit):
            with closing(self._db()) as db:
                db.execute("BEGIN IMMEDIATE")
                params = ",".join("?" for _ in eligible)
                row = db.execute(
                    f"SELECT id,sender,recipient,task FROM message WHERE state='pending'"
                    f" AND recipient IN ({params}) ORDER BY rowid LIMIT 1", eligible).fetchone()
                if row is None:
                    db.commit()
                    break
                event = Event(*row)
                db.execute("UPDATE message SET state='wake_unverified' WHERE id=?", (event.id,))
                db.commit()
            attempts += 1
            try:
                wake_id = native_wakers[event.recipient](event)
            except Exception:
                continue  # May already have fired. Never silently retry or use a proxy.
            if valid_id(wake_id):
                with closing(self._db()) as db:
                    db.execute("UPDATE message SET state='awaiting_native_reply',wake=? WHERE id=?",
                               (wake_id, event.id))
        return attempts

    def accept(self, receipt, native_verifiers):
        """The native verifier must independently authenticate the original reply."""
        if receipt.agent not in SLOTS or not all(map(valid_id, (
                receipt.event_id, receipt.wake_id, receipt.reply_id))):
            return False
        verifier = native_verifiers.get(receipt.agent)
        if verifier is None:
            return False
        key = (receipt.event_id, receipt.agent, receipt.wake_id)
        match = "id=? AND recipient=? AND wake=? AND state='awaiting_native_reply'"
        with closing(self._db()) as db:
            if not db.execute("SELECT 1 FROM message WHERE " + match, key).fetchone():
                return False
        try:
            if verifier(receipt) is not True:
                return False
        except Exception:
            return False
        with closing(self._db()) as db:
            try:
                return db.execute("UPDATE message SET state='replied',reply=? WHERE " + match,
                                  (receipt.reply_id, *key)).rowcount == 1
            except sqlite3.IntegrityError:
                return False

    def has_reply(self, receipt):
        with closing(self._db()) as db:
            return db.execute("""SELECT 1 FROM message WHERE id=? AND recipient=?
                AND wake=? AND reply=? AND state='replied'""",
                (receipt.event_id, receipt.agent, receipt.wake_id, receipt.reply_id)).fetchone() is not None
