# 4AI Collaboration and Long-term Evidence Memory · isolated V1

Date: 2026-12-06 (KST). Scope: **proposal + verified read-only integration evidence**. Does not supersede the existing main-branch 3AI standard or enable any new paid model/API call.

## Roles and transport
- ChatGPT: orchestration, result binding, final output.
- Gemini: independent investigation / cross-check.
- Claude: adversarial review and contradictions.
- Pickle AI: asynchronous intake, answer retrieval, memory-index participation.
- Existing asynchronous collaboration channel: GitHub Issue #33. A comment is **not** proof that the named provider model was invoked; an actual production step receipt is needed.

## Verified Activepieces readback (official connector)
- OpenAI, Google Gemini, Anthropic Claude project connections: ACTIVE; charge/free quota **not verified**.
- 3AI flow `kt2N9yCVA3dLkFiNPSMsH` production run `z0da2WLrORD7mBmLfxqE3`: SUCCEEDED, four answer/merge text outputs present, 2026-12-06T02:20:01Z.
- Pickle intake `p3rZMeHfxOE8W9UDi5ba5`: run `qMYDN2BYL8eKa69MTJQpD` SUCCEEDED with memory-index read and answer-store step.
- Pickle output `4wWkD432xlF7xQf78HgwX`: sampled 10 successful transport/poll runs; **2 done with nonempty answers matching two sampled intake request IDs**, **8 pending**. Successful transport/poll ≠ answer ready.
- Existing repository protocol: HOT/WARM/COLD tiering, FTS index, memory reinforcement *quality score*, not proof of model weight training.

## Proposed fail-closed memory feedback protocol
1. Keep each provider result keyed to official `flow_run_id` / `result_id` / provider, with original connector receipt and SHA-256; only store **metadata and sanitized summaries**, not private model prompts.
2. Require an independently fetched, actually completed response. `pending`, connector `SUCCEEDED` with no answer, stale/duplicate IDs and self-attestation are never promoted.
3. Independent reviewer must differ from original actor and carry its own receipt. Exact duplicate feedback is ignored; disagreement preserved.
4. Update local review/ranking scores or retrievable method notes only. These are **feedback-driven procedural improvements**, not reinforcement learning of underlying LLM model weights.
5. Persistent shared memory writes (D1/CAS or existing HOT/WARM/COLD) require separate authorization, provenance, expected-version CAS and independent readback.
6. Any provider calls require confirmed quota/cost approval; NO_WRITE for main, existing task schedules, production Activepieces flows, deployment and secrets.

## Isolated prototype evidence
- Python standard library, SQLite (metadata/feedback ledger), provider API calls = 0.
- Local and clean extraction: **14/14 tests PASS** for pending/fail-closed, evidence SHA schema, idempotence, independent feedback, no weight-training claims.
- The prototype source/test bundle is attached in the originating ChatGPT conversation, **not deployed** from this branch. This note only is committed here as a reviewable handoff.

## Acceptance gates for future controlled deployment
- Secure host adapter verifies real official connector receipts; do not trust a user-controlled `direct_readback` flag as a signature.
- Each Pickle `requestId` must bind to an actual `done` response; do not count pending.
- Provider cost/remaining free quota verified before calls.
- Regression tests on duplicate polling, conflicting reviews, stale evidence, replay, PII filtering, and CAS conflicts.
- Independently re-read any new remote file/commit and production changes; no silent activation.

Status: **Existing 4AI transport PARTIAL; end-to-end sampled response PASS for 2 matched requests; new automated 4AI learning deployment UNVERIFIED/NOT EXECUTED.**
