"""LOCAL-ONLY gate adapter for the staged AI BOT v3.4 skill.

Does not fetch native/Space/GitHub data, authorize writes, or invoke an agent.
Receives separately acquired read-only snapshots and returns only advice.
A caller must independently establish each snapshot's official provenance.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json
import re
import sys
from typing import Any

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))  # pinned local original; not a user-controlled path
from receipt_gate import gate  # noqa: E402

PAGE_ID = "page_953a7b475e148191b9b70e69745e1254"
MAIN_ID = "6ae8db67fef081919af59fecbf162552"
WATCH_ID = "6b0b46cc77fc8191b66d8be275200cc8"
KEYS = (
    "last_observed_host_completed_run_id",
    "last_observed_scheduled_for",
    "last_observed_host_completed_at",
    "last_verified_html_sha256",
)
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
KEYLINE = re.compile(r"^`(last_[a-z0-9_]+) = ([^`\r\n]+)`\s*$")
MAX_INPUT_BYTES = 512 * 1024


def _utc(text: Any) -> datetime:
    if not isinstance(text, str) or not text or len(text) > 48:
        raise ValueError("timestamp required")
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def _iso(value: str) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def _deny(reason: str) -> dict[str, Any]:
    return {
        "schema": "AI_BOT_V34_LOCAL_READONLY_BRIDGE_V1",
        "status": "NO_UPDATE",
        "reason": reason,
        "candidate_run_id": None,
        "candidate_scheduled_for": None,
        "candidate_completed_at": None,
        "provenance": "UNVERIFIED_BY_OFFLINE_ADAPTER",
        "trigger_kind": "UNVERIFIED",
        "internal_mission": "UNVERIFIED",
        "site_raw_evidence": "UNVERIFIED",
        "hud_render": "UNVERIFIED",
        "deployment_sha": "UNVERIFIED",
        "allow_remote_write": False,
        "allow_page_write": False,
        "external_calls": 0,
    }


def _parse_page(page: Any) -> dict[str, str]:
    if not isinstance(page, dict):
        raise ValueError("page required")
    # Accept either an actual ChatGPT_Space.read_page response or a reduced,
    # caller-supplied snapshot. Neither shape itself authenticates the caller.
    if isinstance(page.get("metadata"), dict) and isinstance(page.get("content"), dict):
        meta, content = page["metadata"], page["content"]
        if meta.get("page_id") != content.get("page_id"):
            raise ValueError("page envelope identity mismatch")
        page_id, revision, blocks = meta.get("page_id"), meta.get("current_sequence"), content.get("blocks")
    else:
        page_id, revision, blocks = page.get("page_id"), page.get("revision"), page.get("blocks")
    if page_id != PAGE_ID:
        raise ValueError("page id mismatch")
    if type(revision) is not int or revision < 1:
        raise ValueError("missing revision")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("page blocks missing")
    found: dict[str, list[str]] = {k: [] for k in KEYS}
    for b in blocks:
        if not isinstance(b, dict) or not isinstance(b.get("markdown"), str):
            raise ValueError("invalid page block")
        for line in b["markdown"].splitlines():
            match = KEYLINE.fullmatch(line)
            if match and match[1] in found:
                found[match[1]].append(match[2])
    if any(len(found[k]) != 1 for k in KEYS):
        raise ValueError("missing or duplicate canonical key")
    values = {k: found[k][0] for k in KEYS}
    if not HEX64.fullmatch(values["last_verified_html_sha256"]):
        raise ValueError("invalid local html sha")
    _utc(values["last_observed_scheduled_for"])
    _utc(values["last_observed_host_completed_at"])
    if not values["last_observed_host_completed_run_id"].strip():
        raise ValueError("empty baseline id")
    return values


def _validate_peek(peek: Any) -> dict[str, Any]:
    if not isinstance(peek, dict) or peek.get("status") == "ERROR":
        raise ValueError("peek unavailable")
    arr = peek.get("automations")
    # A scoped peek is expected to return exactly the requested task.
    if not isinstance(arr, list) or len(arr) != 1:
        raise ValueError("ambiguous scoped peek")
    task = arr[0]
    if not isinstance(task, dict) or task.get("id") != MAIN_ID or task.get("is_enabled") is not True:
        raise ValueError("wrong or inactive reservation")
    # timing_mode is a monitoring setting, not raw evidence of trigger kind.
    detail = task.get("run_details")
    if not isinstance(detail, dict):
        raise ValueError("missing run details")
    run = detail.get("last_run")
    result = detail.get("latest_result")
    if not isinstance(run, dict) or not isinstance(result, dict):
        raise ValueError("missing last run or result")
    # Strict fail-closed fields not checked by the original 15-test sample.
    if (result.get("content_truncated") is not False
            or result.get("is_failure_message") is not False
            or result.get("requires_user_action") is not False
            or not isinstance(result.get("content_text"), str)
            or not result["content_text"].strip()):
        raise ValueError("result missing complete nonfailure body")
    # Semantically equal ISO representations are equivalent, but only when
    # individually parsed to aware instants. Mismatches remain NO_UPDATE.
    if _utc(run.get("scheduled_for")) != _utc(result.get("scheduled_for")):
        raise ValueError("scheduled_for mismatch")
    if _utc(run.get("completed_at")) != _utc(result.get("completed_at")):
        raise ValueError("completed_at mismatch")
    _utc(run.get("started_at"))
    _utc(result.get("created_at"))
    norm_run = {**run, "scheduled_for": _iso(run["scheduled_for"]), "completed_at": _iso(run["completed_at"])}
    norm_result = {**result, "scheduled_for": _iso(result["scheduled_for"]), "completed_at": _iso(result["completed_at"])}
    return {"run_details": {"last_run": norm_run, "latest_result": norm_result}}


def assess(page: Any, peek: Any) -> dict[str, Any]:
    """Return a read-only candidate decision, never authority to update a Page.

    This cannot authenticate a serialized input, even one with official-looking
    names. Only an authorized official tool call made by the caller can do so.
    """
    try:
        baseline = _parse_page(page)
        normalized = _validate_peek(peek)
        decision = gate(baseline, normalized)
        if decision.status != "NEW_COMPLETED":
            return _deny("native gate: " + decision.reason)
        # Even with structurally consistent snapshots, do NOT promote input
        # declarations or text claims to authenticated evidence/writer rights.
        d = _deny("new candidate, but live official provenance not attested here")
        d["status"] = "NEW_CANDIDATE_READ_ONLY"
        d["candidate_run_id"] = decision.candidate_id
        d["candidate_scheduled_for"] = decision.scheduled_for
        d["candidate_completed_at"] = decision.completed_at
        return d
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        return _deny("INVALID_INPUT_" + type(exc).__name__)


def _load(path: Path) -> Any:
    # Does not follow size-bomb or duplicate JSON keys as if canonical evidence.
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError("input too large")
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError("duplicate JSON key")
            out[k] = v
        return out
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs)


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: python read_only_bridge.py <page_snapshot.json> <peek_snapshot.json>", file=sys.stderr)
        return 2
    try:
        result = assess(_load(Path(sys.argv[1])), _load(Path(sys.argv[2])))
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if result["status"] == "NEW_CANDIDATE_READ_ONLY" else 2
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        print(json.dumps(_deny("INVALID_INPUT_" + type(exc).__name__), ensure_ascii=False, sort_keys=True))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
