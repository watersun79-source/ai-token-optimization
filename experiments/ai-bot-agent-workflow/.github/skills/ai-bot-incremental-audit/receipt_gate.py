"""Deterministic, offline-only decision gate for new official host-completed results.

This module never queries a provider, mutates a Page, or claims a scheduled trigger kind.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

@dataclass(frozen=True)
class Decision:
    status: str
    reason: str
    candidate_id: str | None = None
    scheduled_for: str | None = None
    completed_at: str | None = None
    safe_to_consider_page_write: bool = False
    trigger_kind: str = "UNVERIFIED"
    internal_mission: str = "UNVERIFIED"
    site_raw_evidence: str = "UNVERIFIED"
    hud_render: str = "UNVERIFIED"


def _time(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("missing or non-string timestamp")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def gate(baseline: dict[str, Any], host: dict[str, Any]) -> Decision:
    """Return NEW_COMPLETED only for a newer, fully consistent result.

    All official provenance must be established by the caller. This is a local
    consistency filter, not a native host attestation or a CI test.
    """
    try:
        old_id = baseline["last_observed_host_completed_run_id"]
        old_when = _time(baseline["last_observed_host_completed_at"])
        old_schedule = _time(baseline["last_observed_scheduled_for"])
        if not isinstance(old_id, str) or not old_id:
            raise ValueError("baseline run id absent")
        run = host["run_details"]["last_run"]
        result = host["run_details"]["latest_result"]
        if not isinstance(run, dict) or not isinstance(result, dict):
            return Decision("NO_UPDATE", "missing official run/result")
        if run.get("recorded_status") != "completed":
            return Decision("NO_UPDATE", "host run not completed")
        run_id = run.get("id")
        if not isinstance(run_id, str) or not run_id:
            return Decision("NO_UPDATE", "missing run id")
        if run_id == old_id:
            return Decision("NO_UPDATE", "already recorded")
        if result.get("run_id") != run_id:
            return Decision("NO_UPDATE", "run/result ID mismatch")
        if not isinstance(run.get("scheduled_for"), str) or result.get("scheduled_for") != run.get("scheduled_for"):
            return Decision("NO_UPDATE", "scheduled_for mismatch")
        if result.get("completed_at") != run.get("completed_at"):
            return Decision("NO_UPDATE", "completed_at mismatch")
        if result.get("content_truncated") is not False or result.get("is_failure_message") is True:
            return Decision("NO_UPDATE", "result truncated/failure/unknown")
        scheduled = _time(run["scheduled_for"])
        started = _time(run["started_at"])
        created = _time(result["created_at"])
        completed = _time(run["completed_at"])
        if not (started <= created <= completed):
            return Decision("NO_UPDATE", "host timestamps inconsistent")
        if scheduled <= old_schedule or completed <= old_when:
            return Decision("NO_UPDATE", "older or equal period")
        return Decision("NEW_COMPLETED", "official completion appears newer; provenance still required", run_id, run["scheduled_for"], run["completed_at"], True)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return Decision("NO_UPDATE", "missing/invalid evidence: " + type(exc).__name__)


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: python receipt_gate.py <baseline.json> <official_host_read.json>", file=sys.stderr)
        return 2
    try:
        baseline = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        host = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        result = gate(baseline, host)
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print("INVALID_INPUT: " + type(exc).__name__, file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
