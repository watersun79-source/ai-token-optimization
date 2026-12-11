"""AI BOT read-only offline agent workflow.

ResearchBot -> BuilderBot -> VerifierBot are *local Python functions*, not
separate LLM services or ChatGPT automations. LangGraph-style flow is a
self-authored dependency-free adaptation (no vendored upstream code).

The only imported project gate is a fixed source tree sibling of this package.
No network, model API, remote account, subprocess or writing calls occur.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parents[1] / ".github" / "skills" / "ai-bot-incremental-audit"
SCRIPT_FILE = SKILL_ROOT / "scripts" / "read_only_bridge.py"
CATALOG_FILE = Path(__file__).resolve().parent / "official_agent_catalog.json"
ROLES = ("ResearchBot", "BuilderBot", "VerifierBot")
APPROVED_UPSTREAM = ("LangGraph", "MIT", "fc0602feecdd6748623c852ab534e1ca612673c7", "https://github.com/langchain-ai/langgraph")


@dataclass
class AgentState:
    role_log: list[str] = field(default_factory=list)
    selected_agent: str | None = None
    agent_status: str = "UNVERIFIED"
    plan: dict[str, Any] = field(default_factory=dict)
    gate_result: dict[str, Any] = field(default_factory=dict)


def _load_bridge():
    # Fixed, bundled file (not input-controlled), importing local gate only.
    if not SCRIPT_FILE.is_file() or not (SKILL_ROOT / "receipt_gate.py").is_file():
        raise FileNotFoundError("required pinned local gate missing")
    spec = importlib.util.spec_from_file_location("read_only_bridge_agent_upgrade", SCRIPT_FILE)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load local bridge")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def research_bot(state: AgentState, catalog: dict[str, Any]) -> None:
    state.role_log.append("ResearchBot")
    entries = catalog.get("agents")
    if not isinstance(entries, list) or not entries:
        state.agent_status = "BLOCKED_CATALOG"
        return
    approved = [x for x in entries if isinstance(x, dict)
                and x.get("selected_pattern") is True
                and x.get("license") in {"MIT", "Apache-2.0"}
                and x.get("archived") is False
                and x.get("github_blob_sha") and x.get("url", "").startswith("https://github.com/")]
    if len(approved) != 1 or (approved[0].get("name"), approved[0].get("license"),
                                  approved[0].get("github_blob_sha"), approved[0].get("url")) != APPROVED_UPSTREAM:
        state.agent_status = "BLOCKED_CATALOG"
        return
    state.selected_agent = approved[0]["name"]
    state.agent_status = "OFFICIAL_SOURCE_INDEX_ONLY_NOT_INSTALLED"


def builder_bot(state: AgentState) -> None:
    state.role_log.append("BuilderBot")
    state.plan = {
        "mode": "OFFLINE_READ_ONLY",
        "pattern": state.selected_agent,
        "source_code_vendored": False,
        "framework_installed": False,
        "external_agent_invoked": False,
        "model_calls": 0,
        "paid_api_calls": 0,
        "allowed_remote_writes": 0,
        "allowed_page_writes": 0,
        "github_main_modified": False,
        "existing_automations_modified": False,
        "workflow": ["ResearchBot", "BuilderBot", "VerifierBot"],
    }


def verifier_bot(state: AgentState, page: Any, peek: Any) -> None:
    state.role_log.append("VerifierBot")
    if state.agent_status == "BLOCKED_CATALOG":
        state.gate_result = {"status": "NO_UPDATE", "reason": "untrusted catalog", "allow_page_write": False, "allow_remote_write": False}
        return
    bridge = _load_bridge()
    # `assess()` reuses the previously verified fail-closed input gate.
    state.gate_result = bridge.assess(page, peek)
    if state.gate_result.get("status") not in {"NEW_CANDIDATE_READ_ONLY", "NO_UPDATE"}:
        state.gate_result = {"status": "NO_UPDATE", "reason": "unsupported gate status", "allow_page_write": False, "allow_remote_write": False}
    state.gate_result["allow_page_write"] = False
    state.gate_result["allow_remote_write"] = False


def run(page: Any, peek: Any, *, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Pure in-memory workflow with a fixed 3-step bound, no mutations."""
    if catalog is None:
        catalog = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    state = AgentState()
    research_bot(state, catalog)
    builder_bot(state)
    verifier_bot(state, page, peek)
    assert state.role_log == list(ROLES)
    assert state.plan["allowed_remote_writes"] == 0
    assert state.gate_result["allow_page_write"] is False
    assert state.gate_result["allow_remote_write"] is False
    return {
        "schema": "AI_BOT_LOCAL_AGENT_WORKFLOW_V1",
        "status": state.gate_result["status"],
        "selected_pattern": state.selected_agent,
        "agent_pattern_status": state.agent_status,
        "roles_executed": state.role_log,
        "role_count": len(state.role_log),
        "role_type": "LOCAL_PYTHON_FUNCTIONS_NOT_EXTERNAL_MODELS",
        "plan": state.plan,
        "gate": state.gate_result,
        "provenance": "UNVERIFIED_OFFLINE_SNAPSHOTS",
        "official_host_execution_proven": False,
        "external_calls": 0,
        "model_calls": 0,
        "paid_calls": 0,
        "allow_page_write": False,
        "allow_remote_write": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline 3-role AI BOT read-only agent")
    parser.add_argument("--page", type=Path, required=True, help="separately acquired sanitized Page snapshot")
    parser.add_argument("--peek", type=Path, required=True, help="separately acquired sanitized host peek snapshot")
    args = parser.parse_args(argv)
    try:
        bridge = _load_bridge()
        result = run(bridge._load(args.page), bridge._load(args.peek))
    except (OSError, UnicodeError, ValueError, TypeError, ImportError, json.JSONDecodeError) as exc:
        result = {"schema": "AI_BOT_LOCAL_AGENT_WORKFLOW_V1", "status": "NO_UPDATE",
                  "reason": "INVALID_INPUT_" + type(exc).__name__,
                  "external_calls": 0, "model_calls": 0, "paid_calls": 0,
                  "allow_page_write": False, "allow_remote_write": False}
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "NEW_CANDIDATE_READ_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
