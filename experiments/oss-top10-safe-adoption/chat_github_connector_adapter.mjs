/**
 * Chat connector -> isolated rate-limited reader adaptation, NOT a Site plugin.
 *
 * The caller supplies an actual authorized connector function. This module does
 * not import connector APIs, make HTTP calls, load credentials or prove the
 * caller's identity. A serialized replay is never authentication evidence.
 */
import { createConnectedReadGate } from './site_github_connected_read_gate.mjs';

export const REPO = 'watersun79-source/ai-token-optimization';
export const PR_NUMBER = 30;

/**
 * Wrap an actual Chat GitHub fetch_pr function. The return code 200 is a local
 * adapter sentinel indicating a structurally successful connector response;
 * it is NOT an observed GitHub HTTP status. The existing gate rejects all
 * operating permissions even if the SHA is well formed.
 */
export function createChatGithubAdapter({fetchPr, clock = Date.now} = {}) {
  const gate = createConnectedReadGate({clock});
  let invocationCount = 0;
  const reader = typeof fetchPr !== 'function' ? undefined : async (request) => {
    if (request.repository !== REPO || request.pull_request !== PR_NUMBER || request.method !== 'GET') {
      return {status: 422};
    }
    invocationCount += 1;
    const envelope = await fetchPr({repo_full_name: REPO, pr_number: PR_NUMBER});
    const pr = envelope?.result?.pull_request;
    if (pr === null || typeof pr !== 'object' || Array.isArray(pr)) return {status: 422};
    if (pr.number !== PR_NUMBER || pr.state !== 'open' || pr.merged !== false) return {status: 422};
    return {status: 200, data: {number: pr.number, head: {sha: pr.head_sha}}};
  };
  return Object.freeze({
    async observe() {
      const result = await gate.observe(reader);
      return Object.freeze({
        ...result,
        connectedReaderInvocations: invocationCount,
        connectorAuthProvenance: 'UNVERIFIED_LOCAL_ADAPTER',
        actualGithubHttpStatus: null,
        connectorResultMapping: 'LOCAL_SENTINEL_NOT_HTTP',
      });
    },
  });
}

/**
 * Offline-only replay: records are untrusted local input, never tool calls.
 * This accepts ONLY the minimal redacted shape exported by a Chat operator.
 */
export function fromSanitizedSnapshot(snapshot, {clock = Date.now} = {}) {
  // Pin one validated observation. A mutable or accessor-backed source must
  // not change the replay evidence between creation and the deferred read.
  let pinned = null;
  try {
    if (snapshot && !Array.isArray(snapshot) && typeof snapshot === 'object') {
      const candidate = {
        repository: snapshot.repository, number: snapshot.number,
        provider: snapshot.provider, call_count: snapshot.call_count,
        state: snapshot.state, merged: snapshot.merged,
        head_sha: snapshot.head_sha,
      };
      if (candidate.repository === REPO && candidate.number === PR_NUMBER &&
          candidate.provider === 'mcp__GitHub__fetch_pr' && candidate.call_count === 1 &&
          candidate.state === 'open' && candidate.merged === false &&
          typeof candidate.head_sha === 'string' && /^[a-f0-9]{40}$/.test(candidate.head_sha)) {
        pinned = Object.freeze(candidate);
      }
    }
  } catch { /* Untrusted accessor: invalid replay, never a live call. */ }
  const fetchPr = pinned ? async ({repo_full_name, pr_number}) => {
    if (repo_full_name !== REPO || pr_number !== PR_NUMBER) throw new Error('scoped request mismatch');
    return {result: {pull_request: {
      number: pinned.number, head_sha: pinned.head_sha,
      state: pinned.state, merged: pinned.merged,
    }}};
  } : undefined;
  // A replay invokes an in-process fixture, never the connected GitHub tool.
  // Do not report that fixture invocation as a live connector call.
  const localAdapter = createChatGithubAdapter({fetchPr, clock});
  return Object.freeze({
    async observe() {
      const result = await localAdapter.observe();
      return Object.freeze({
        ...result,
        connectedReaderInvocations: 0,
        simulatedReaderInvocations: result.connectedReaderInvocations,
        liveConnectorCallsByReplay: 0,
        replayOnly: true,
      });
    },
  });
}
