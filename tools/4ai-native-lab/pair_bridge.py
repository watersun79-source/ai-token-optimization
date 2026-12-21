"""Offline-first adapters for one scoped ChatGPT ↔ Claude handoff."""
import hashlib
import hmac
import json
import re
from urllib.request import Request

from native_mailbox import Event, valid_id

REQ = re.compile(r"\[T17 request\] task=(T[0-9]{1,9})")
ROUTINE = re.compile(r"trig_[A-Za-z0-9]{1,96}")
SESSION = re.compile(r"session_[A-Za-z0-9]{1,96}")


def positive_int(value):
    return type(value) is int and value > 0


class PairBridge:
    def __init__(self, mailbox, *, repo_id, pr, actor_id, secret):
        if not all(map(positive_int, (repo_id, pr, actor_id))) or not secret:
            raise ValueError("trusted GitHub scope is required")
        self.box, self.repo_id, self.pr, self.actor_id, self.secret = mailbox, repo_id, pr, actor_id, secret

    def ingest(self, event_kind, signature, raw, verify_chatgpt_origin):
        """GitHub account is not app identity. Verify the original Work receipt separately."""
        if event_kind != "issue_comment" or not isinstance(raw, bytes) or len(raw) > 1_000_000:
            return False
        if not isinstance(signature, str) or not re.fullmatch(r"sha256=[0-9a-f]{64}", signature):
            return False
        expected = "sha256=" + hmac.new(self.secret, raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return False
        try:
            item = json.loads(raw)
            issue, comment = item["issue"], item["comment"]
            match = REQ.fullmatch(comment["body"])
            comment_id = comment["id"]
            if not (item["action"] == "created" and item["repository"]["id"] == self.repo_id
                    and issue["number"] == self.pr and isinstance(issue["pull_request"], dict)
                    and item["sender"]["id"] == comment["user"]["id"] == self.actor_id
                    and match and positive_int(comment_id)):
                return False
        except (KeyError, TypeError, ValueError):
            return False
        try:
            if verify_chatgpt_origin(comment_id) is not True:
                return False
        except Exception:
            return False
        return self.box.ingest(Event(f"gh:{self.repo_id}:{self.pr}:{comment_id}",
                                     "chatgpt", "claude", match.group(1)))


class ClaudeFire:
    """The injected transport is single-attempt and must not redirect or retry."""
    def __init__(self, routine, token, transport):
        if not ROUTINE.fullmatch(routine) or not token or "\r" in token or "\n" in token:
            raise ValueError("invalid routine configuration")
        self.routine, self.token, self.transport = routine, token, transport

    def __call__(self, event):
        if (event.sender != "chatgpt" or event.recipient != "claude"
                or not re.fullmatch(r"gh:[0-9]+:[0-9]+:[0-9]+", event.id)
                or not re.fullmatch(r"T[0-9]{1,9}", event.task_id)):
            raise ValueError("outside direct pair scope")
        body = json.dumps({"text": f"T17 direct handoff. event={event.id} task={event.task_id}"}).encode()
        req = Request(f"https://api.anthropic.com/v1/claude_code/routines/{self.routine}/fire",
                      data=body, method="POST",
                      headers={"Authorization": "Bearer " + self.token,
                               "anthropic-version": "2026-10-21",
                               "Content-Type": "application/json"})
        status, result = self.transport(req)
        if status != 200 or not isinstance(result, dict) or result.get("type") != "routine_fire":
            return None
        session = result.get("claude_code_session_id")
        return session if isinstance(session, str) and SESSION.fullmatch(session) else None


def pr_notice(receipt, mailbox):
    """Return only a correlation marker. Publishing is a separate authorized action."""
    if (receipt.agent != "claude" or not re.fullmatch(r"gh:[0-9]+:[0-9]+:[0-9]+", receipt.event_id)
            or not valid_id(receipt.reply_id) or not mailbox.has_reply(receipt)):
        raise ValueError("no verified Claude reply")
    return f"[T17 reply] event={receipt.event_id} receipt={receipt.reply_id}"
