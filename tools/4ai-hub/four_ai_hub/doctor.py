# -*- coding: utf-8 -*-
"""허브 의사(doctor) — 30분마다 허브 전체를 살피고, 문제가 바뀔 때만 알린다.

누가 · 언제
  1호기 round 크론과 2호기 mirror 크론이 끝에 부른다(각 호기 30분에 한 번, doctor.json 표시).
  2호기는 1호기의 감시자다 — 1호기가 죽으면 1호기는 아무것도 못 알리기 때문이다.
  Slack 에는 '지금 회차를 돌리는 쪽'만 올린다: 평소 1호기, 1호기가 조용하거나 2호기가 임대를 쥐면 2호기.

무엇을 보나(공개 끝점 /status · /4ai/state 와 이 호기의 저장소 사본만 — 토큰 0)
  node_silent       호기가 Worker 에 20분 넘게 소식이 없다              → 2호기 대신 돌기(lease.py)
  state_stale       게시 상태(pipeline_at)가 50분 넘게 묵었다             → 1호기 회차 크론 확인
  turn_stuck        지금 차례가 시한(30분)+20분 넘게 서 있다             → 차례 시한(skipped)이 닫는다
  deploy_stuck      설치본 ≠ 저장소 사본이 2시간 넘게 · selfupdate 거절/되돌림 → 묵은 잠금 자동 정리(selfupdate)
  tests_failing     호기의 저장소 시험 실패(tests_ok=false)               → hub.repo_tests 로 원인 확인
  copy_behind       이 호기 사본 ≠ GitHub main 이 2시간 넘게(백업 대조)    → 매시 동기화
  memory_copy_mismatch  이 호기 기억 지문 ≠ 게시된 기억 지문이 2시간 넘게
  memory_local_edit 사본에서 HOT · WARM · RESTORE 를 손으로 고쳤다(커밋 안 됨)
  disk_high         디스크 85% 이상
  quota_resting     무료 한도가 쉬는 중(정보)                             → 장부가 다음 창에 푼다
  failover_active   2호기가 회차를 돌리는 중                              → 1호기가 돌아오면 돌려준다
  worker_down       Worker 끝점에 닿지 못했다
  render_stale      사람용 상태판(Render) 깨우기가 3시간 넘게 성공하지 못했다(30분 간격 · 15분 잠은 정상)
  gemini_worker_down 상주 gemini_worker 의 심장 박동이 5분 넘게 없다            → 워커 다시 띄우기(피클 · SSH)
  gemini_failing    gemini_worker 가 Gemini API 호출에 실패하고 있다(코드: http_4xx 등) → 키 · 모델 이름 확인
  gemini_worker_stale gemini_worker 가 설치본과 다른 옛 코드로 돈다(지키미가 30분에 한 번 다시 띄운다)
                    → 이 코드가 남아 있으면 다시 띄우기가 실패하는 것 — gemini-worker.log 확인
  bridge_unaccounted 브리지 Worker 의 오늘 LLM 수(/4ai/health)가 허브 장부보다 5 넘게 많다 → 장부 밖 호출자
  kv_quota          Worker 가 최근 1시간 안에 KV 쓰기를 한도 오류로 실패했다(/health kv_last_error.quota) — 무료
                    쓰기 1,000/일 소진. 상태 게시 · 호기 기록이 00:00 UTC(09:00 KST)까지 멈춘다 → 위급
  kv_write_failing  최근 1시간 안에 한도가 아닌 KV 쓰기 오류 → 경고
  fire_watcher_silent 최근 3시간 안에 끝난 파이프라인에서 claude 차례가 Fire 없이(no_fire) 3번 넘게 연달아 넘어갔다
                    → 1호기 claude_fire_watcher 가 죽었거나 막혔다(2026-12-08 10:04~16:40 KST 6시간 반 무발사)
  claude_routine_dormant claude 예약 작업 경로가 잠들었다(four_ai_hub.routine — Fire · 제출 없이 3번 넘게, 6시간 넘게)
                    → 파이프라인은 claude 차례를 바로 넘기고 6시간마다 한 번 시험한다. Pro 가 끝났으면 키 파일에
                    FOURAI_CLAUDE_ROUTINE_END 를 넣어 끄면(경고 사라짐) 되고, 아니면 감시를 살린다 → 경고
  heal_recurring    자가 치유(four_ai_hub.heal)가 같은 무늬를 24시간에 3번 넘게 고쳤다 — 1차 복구로는 근본 원인이
                    안 풀린다(공개 상태 hub.heal.count_24h) → 사람 · 피클이 원인 확인
                    마지막 치유가 3시간 넘었으면(hub.heal.last_at) 가라앉은 것으로 보고 빼고, steal_throttle 처럼
                    고칠 것이 없는 환경 탓만 남으면 info 로 낮춘다(경고가 피클 한도를 쓰게 하지 않게)

자가 치유 · 인수인계(2026-12-08)
  진단마다 1차 복구를 먼저 한다(four_ai_hub.heal.from_findings): kv_quota → 게시 줄이기, state_stale(1호기) →
  그 자리에서 강제 게시. 경고 · 위급 코드가 새로 생기거나 사라지면 피클 인수인계 큐(four_ai_hub.handoff)에 한 줄,
  하루 요약도 한 줄 — 피클이 쉬는 동안 본 일을 다음 세션에 /4ai/brief 한 번으로 받는다.

알림
  SLACK_WEBHOOK_URL(키 파일, https://hooks.slack.com/ 만) 이 있으면 경고 · 위급 목록이 바뀔 때 한 번,
  위급이 이어지면 6시간마다 한 번 다시. 없으면 doctor.json 과 공개 상태 hub.doctor 에만 남는다.
  메시지에는 코드 · 호기 · 숫자만 — 개인정보 · 비밀값 · 경로를 넣지 않는다.

끄기: FOURAI_DOCTOR=0.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

CHECK_EVERY_S = 1800
REMIND_S = 6 * 3600
NODE_SILENT_S = 1200
STATE_STALE_S = 3000
TURN_GRACE_S = 1200
LAG_S = 2 * 3600
DISK_WARN = 85.0
BRIDGE_GAP = 5  # Worker 수 − 허브 장부 수. 2호기 대신 돌기 몇 번은 정상
RENDER_STALE_S = 3 * 3600  # Render 는 30분마다 깨우고 15분이면 잔다 — 깨우기가 여섯 번 연달아 실패해야 경고
MARK = "doctor.json"
LEVELS = ("info", "warn", "critical")
_OFF = ("0", "false", "no", "off")
MEMORY_DOCS = ("HOT.md", "WARM.md", "RESTORE.md")

FIX = {
    "node_silent": "1호기면 2호기가 대신 돈다(lease). 오래가면 오라클 콘솔에서 인스턴스 상태 확인",
    "state_stale": "회차 크론 · Worker 게시 확인(cron.log)",
    "turn_stuck": "차례 시한이 skipped 로 닫는다. 이어지면 gemini_worker 상태 확인",
    "deploy_stuck": "묵은 잠금은 selfupdate 가 스스로 푼다. 이어지면 selfupdate 를 손으로 한 번",
    "tests_failing": "공개 상태 hub.repo_tests 의 실패 이름 확인",
    "copy_behind": "매시 동기화가 따라잡는다. 이어지면 동기화 크론 확인",
    "memory_copy_mismatch": "두 사본의 기억이 다르다 — 동기화 뒤에도 남으면 사람 확인",
    "memory_local_edit": "사본에서 커밋 안 된 기억 수정 — 사람 확인(지우지 않는다)",
    "disk_high": "로그 · 캐시 정리",
    "quota_resting": "장부가 다음 창에 푼다",
    "failover_active": "1호기가 돌아오면 2호기가 돌려준다",
    "worker_down": "Cloudflare Worker 상태 확인",
    "gemini_worker_down": "1호기에서 gemini_worker 다시 띄우기: cd ~/4ai-hub && nohup python3 gemini_worker.py >> gemini-worker.log 2>&1 &",
    "gemini_worker_stale": "지키미(four_ai_hub/gemini_watch.py)가 자동으로 다시 띄운다. 남아 있으면 1호기 tail -20 ~/4ai-hub/gemini-worker.log",
    "gemini_failing": "오류 코드로 판단: http_400/404 = 모델 이름, http_401/403 = 키(~/.gemini_api_key), http_429 = 한도",
    "bridge_unaccounted": "허브 장부에 안 잡힌 /4ai/llm 호출 — 2호기 대신 돌기 · 다른 스크립트가 같은 토큰으로 부르는지 확인",
    "fire_watcher_silent": "1호기(피클 · SSH 읽기): pgrep -af claude_fire_watcher; tail -40 ~/claude_fire_watcher.log — 죽었으면 다시 띄우고, HTTP 4xx 면 예약 작업 API 토큰 확인",
    "claude_routine_dormant": "Pro 가 끝났으면 1·2호기 키 파일에 FOURAI_CLAUDE_ROUTINE_END=<만료일> (또는 FOURAI_CLAUDE_ROUTINE=0) — 아니면 fire_watcher_silent 와 같이 감시 확인. Copilot 경로(USER_STEPS ⑥ 라)를 켜면 하루 1번은 채워진다",
    "kv_quota": "Cloudflare KV 무료 쓰기(1,000/일) 소진 — 09:00 KST 에 풀린다. 잦은 쓰기(호기 push 주기 · 회차 게시) 줄이기",
    "kv_write_failing": "Worker 의 KV 쓰기 오류 — /health 의 kv_last_error 확인, 이어지면 Cloudflare 상태 확인",
    "heal_recurring": "hub.heal.last 의 무늬별 원인 확인 — 1차 복구(재시작 · 게시 줄이기 · 중계 쉬기)가 되풀이된다",
    "render_stale": "사람용 상태판만 영향(4-AI 연동과 무관). Worker 의 RENDER_URL · Render 서비스 정지 여부 확인",
}


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_DOCTOR", "1")).strip().lower() not in _OFF


def _age(iso, now: float) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return max(0.0, now - t.timestamp())
    except (TypeError, ValueError):
        return None


def _f(code, level, target, detail="") -> dict:
    return {"code": code, "level": level, "target": target, "detail": str(detail)[:160],
            "fix": FIX.get(code, "")}


def _turn_age(pipeline: dict, now: float) -> float | None:
    """지금 차례가 기다린 초 — 앞 차례가 끝난 시각(없으면 파이프라인 시작 시각)부터."""
    turns = pipeline.get("turns") or []
    ages = [a for a in (_age(t.get("completed_at"), now) for t in turns) if a is not None]
    if ages:
        return min(ages)
    pid = str(pipeline.get("id") or "")
    return _age(pid[2:], now) if pid.startswith("p-") else None


def _bridge_gap(state, llm, now: float) -> str:
    """Worker 의 오늘(UTC) LLM 수와 게시된 허브 장부(workers_ai_gpt_oss)의 차이가 크면 한 줄."""
    if not isinstance(llm, dict) or not isinstance(state, dict):
        return ""
    q = (((state.get("hub") or {}).get("quota") or {}).get("workers_ai_gpt_oss") or {})
    w, h = llm.get("used"), q.get("used")
    if llm.get("day") != datetime.fromtimestamp(now, timezone.utc).date().isoformat():
        return ""
    if not isinstance(w, (int, float)) or not isinstance(h, (int, float)) or w - h < BRIDGE_GAP:
        return ""
    return f"worker={int(w)};hub={int(h)}"


KV_ERROR_RECENT_S = 3600
FIRE_SILENT_N = 3
FIRE_SILENT_WINDOW_S = 3 * 3600
HEAL_RECUR_24H = 3
HEAL_ACTIVE_S = 3 * 3600          # 마지막 치유가 이보다 오래면 '가라앉음' — 고친 뒤 24시간 내내 경고를 쥐지 않는다
# 사람이 고칠 것이 없는 환경 탓(하이퍼바이저 steal) · 회차가 스스로 끝까지 치우는 것(고아 수거) — 되풀이도 정보로만
HEAL_ENV_CODES = ("steal_throttle", "orphan_reap")


def no_fire_streak(root, now: float) -> int:
    """가장 최근에 끝난 파이프라인부터 claude 차례가 no_fire 로 넘어간 연속 수(quota_paced 는 건너뛰고 센다)."""
    from . import digest as DG
    streak = 0
    for row in reversed(DG._rows(Path(root) / DG.PIPELINES)[-30:]):
        end = DG._kst(row.get("completed_at"))
        if end is None or not 0 <= now - end.timestamp() <= FIRE_SILENT_WINDOW_S:
            break
        turn = next((t for t in row.get("turns") or [] if t.get("agent") == "claude"), None)
        reason = str((turn or {}).get("reason") or "")
        if turn is None or reason.startswith(("quota_paced", "routine_dormant", "routine_off")):
            continue
        if turn.get("status") == "skipped" and reason.startswith("no_fire"):
            streak += 1
            continue
        break
    return streak


def _kv_finding(kv, now: float) -> dict | None:
    """/health 의 kv_last_error(그 isolate 가 본 마지막 KV 쓰기 오류) — 1시간 안의 것만."""
    if not isinstance(kv, dict) or not isinstance(kv.get("ts"), (int, float)):
        return None
    age = now - float(kv["ts"])
    if not 0 <= age < KV_ERROR_RECENT_S:
        return None
    key = str(kv.get("key") or "?")
    key = key if key.replace("_", "").replace("-", "").isalnum() and len(key) <= 24 else "other"
    if kv.get("quota"):
        return _f("kv_quota", "critical", "worker", f"key={key};age_s={int(age)}")
    return _f("kv_write_failing", "warn", "worker", f"key={key};age_s={int(age)}")


def diagnose(*, state, status, now: float, local: dict | None = None,
             turn_timeout_s: float = 1800.0, llm: dict | None = None, kv: dict | None = None,
             no_fire: int = 0, routine: dict | None = None) -> list[dict]:
    """순수 함수 — 공개 상태와 이 호기 정보로 발견 목록을 만든다.

    routine: four_ai_hub.routine.dormant() 결과(잠들었을 때만 dict). 사람이 끈 경우(off)는 넘기지 않는다.
    """
    out: list[dict] = []
    if no_fire >= FIRE_SILENT_N:
        out.append(_f("fire_watcher_silent", "warn", "claude", f"no_fire_streak={int(no_fire)}"))
    if isinstance(routine, dict):
        out.append(_f("claude_routine_dormant", "warn", "claude", f"fails={int(routine.get('fails') or 0)}"))
    kvf = _kv_finding(kv, now)
    if kvf:
        out.append(kvf)
    gap = _bridge_gap(state, llm, now)
    if gap:
        out.append(_f("bridge_unaccounted", "warn", "worker", gap))
    if status is None:
        out.append(_f("worker_down", "critical", "worker", "status"))
    else:
        nodes = status.get("nodes") or {}
        for nid in ("h1", "h2"):
            n = nodes.get(nid)
            if not n:
                out.append(_f("node_silent", "critical", nid, "no record"))
                continue
            age = n.get("age_s")
            if isinstance(age, (int, float)) and age > NODE_SILENT_S:
                out.append(_f("node_silent", "critical", nid, f"age_s={int(age)}"))
            if n.get("tests_ok") is False:
                out.append(_f("tests_failing", "warn", nid, f"head={str(n.get('head') or '')[:12]}"))
            disk = n.get("disk_pct")
            if isinstance(disk, (int, float)) and disk >= DISK_WARN:
                out.append(_f("disk_high", "warn", nid, f"disk_pct={disk}"))
        render = status.get("render") or {}
        r_age = render.get("last_ok_age_s")
        if render.get("url") and (r_age is None or (isinstance(r_age, (int, float)) and r_age > RENDER_STALE_S)):
            out.append(_f("render_stale", "warn", "render", f"last_ok_age_s={r_age}"))
    if state is None:
        if status is not None:
            out.append(_f("worker_down", "critical", "worker", "4ai/state"))
    else:
        age = _age(state.get("pipeline_at"), now)
        if age is not None and age > STATE_STALE_S:
            out.append(_f("state_stale", "critical", "hub", f"pipeline_at_age_s={int(age)}"))
        pl = state.get("pipeline") or {}
        if pl.get("status") == "running" and pl.get("current"):
            wait = _turn_age(pl, now)
            if wait is not None and wait > turn_timeout_s + TURN_GRACE_S:
                out.append(_f("turn_stuck", "warn", str(pl.get("current")), f"waiting_s={int(wait)}"))
        hub = state.get("hub") or {}
        last = hub.get("last_selfupdate") or {}
        if last.get("action") in ("rejected", "rolled_back"):
            out.append(_f("deploy_stuck", "warn", "hub", f"selfupdate={last.get('action')}"))
        elif hub.get("in_sync") is False:
            # 새 코드가 들어온 때(source_at)부터 잰다. 마지막 설치 시각으로 재면 조용한 2시간 뒤 첫 병합마다 오경보였다.
            since = _age(hub.get("source_at"), now) if hub.get("source_at") else _age(last.get("at"), now)
            if since is None or since > LAG_S:
                out.append(_f("deploy_stuck", "warn", "hub",
                              f"in_sync=false;last={last.get('action')};age_s={int(since or 0)}"))
        gw = hub.get("gemini_worker") or {}
        if gw.get("state") == "silent":
            out.append(_f("gemini_worker_down", "critical", "gemini", "heartbeat>5m"))
        elif gw.get("state") == "failing":
            out.append(_f("gemini_failing", "warn", "gemini", f"error={gw.get('error')}"))
        if gw.get("stale_code") and gw.get("state") != "silent":
            out.append(_f("gemini_worker_stale", "warn", "gemini", "code!=installed"))
        for res, q in sorted((hub.get("quota") or {}).items()):
            if q.get("state") in ("resting", "red"):
                out.append(_f("quota_resting", "info", res, f"{q.get('state')} until={q.get('rest_until', '')}"))
        lease = hub.get("lease") or {}
        if lease.get("holder") == "h2":
            out.append(_f("failover_active", "warn", "h2", f"mode={lease.get('mode')}"))
        heal = hub.get("heal") or {}
        healed = heal.get("count_24h") or {}
        last_at = heal.get("last_at")

        def active(code) -> bool:
            if not isinstance(last_at, dict):  # 옛 호기(last_at 없음)는 예전처럼
                return True
            age = _age(last_at.get(code), now)
            return age is not None and age <= HEAL_ACTIVE_S
        many = sorted(c for c, n in healed.items() if isinstance(n, int) and n >= HEAL_RECUR_24H and active(c))
        if many:
            sev = "info" if all(c in HEAL_ENV_CODES for c in many) else "warn"
            out.append(_f("heal_recurring", sev, "hub", ",".join(f"{c}={healed[c]}" for c in many)[:80]))
    if local:
        node = local.get("node") or "?"
        if local.get("behind_s", 0) > LAG_S:
            out.append(_f("copy_behind", "warn", node, f"behind_s={int(local['behind_s'])}"))
        if local.get("mismatch_s", 0) > LAG_S:
            out.append(_f("memory_copy_mismatch", "warn", node, f"mismatch_s={int(local['mismatch_s'])}"))
        if local.get("dirty"):
            out.append(_f("memory_local_edit", "warn", node, ",".join(local["dirty"])[:80]))
    return out


def level(findings) -> str:
    worst = 0
    for f in findings:
        worst = max(worst, LEVELS.index(f["level"]))
    return LEVELS[worst] if findings else "ok"


def key(findings) -> list[str]:
    """알림 기준 — 경고 · 위급의 (코드:대상)만. 숫자는 넣지 않는다(바뀔 때만 알리려고)."""
    return sorted({f"{f['code']}:{f['target']}" for f in findings if f["level"] != "info"})


def should_post(findings, mark: dict, now: float) -> str:
    """'' 이면 올리지 않는다. 그 밖에는 이유(changed · resolved · remind)."""
    k, prev = key(findings), mark.get("key") or []
    if k != prev:
        return "changed" if k else "resolved"
    if any(f["level"] == "critical" for f in findings):
        if now - float(mark.get("post_at") or 0) >= REMIND_S:
            return "remind"
    return ""


def slack_text(findings, node: str, why: str) -> str:
    if not key(findings):
        return f"[4-AI 허브 · {node}] 모두 정상으로 돌아왔다."
    head = {"changed": "상태가 바뀌었다", "remind": "위급이 이어진다", "resolved": "정상"}.get(why, why)
    lines = [f"[4-AI 허브 · {node}] {head} — {level(findings)}"]
    for f in findings:
        if f["level"] == "info":
            continue
        lines.append(f"• {f['level']} {f['code']} ({f['target']}) {f['detail']} → {f['fix']}")
    return "\n".join(lines[:12])


def slack_url(keys_path=None) -> str:
    try:
        from adapters.base import load_keys
        url = (load_keys(keys_path).get("SLACK_WEBHOOK_URL") or "").strip()
    except Exception:  # noqa: BLE001
        url = ""
    return url if url.startswith("https://hooks.slack.com/") else ""


def post_slack(url: str, text: str, opener=None) -> bool:
    """웹훅에 한 줄 글. 실패는 False — 주소는 어디에도 적지 않는다."""
    body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=10) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except Exception:  # noqa: BLE001
        return False


def _git(repo, *args, timeout=20) -> str:
    try:
        res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                             timeout=timeout, stdin=subprocess.DEVNULL)
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def local_copy(repo, published_sha: str | None, mark: dict, now: float, node: str, git=None) -> dict:
    """이 호기 저장소 사본의 백업 대조 — GitHub main 과 같은가 · 기억 지문이 게시본과 같은가.

    다름이 처음 보인 시각을 표시에 남겨, 매시 동기화가 따라잡을 시간(LAG_S)을 넘을 때만 경고한다.
    """
    git = git or _git
    from . import memory
    out = {"node": node}
    if not (Path(repo) / ".git").exists():
        return out
    head = git(repo, "rev-parse", "HEAD")
    remote = git(repo, "ls-remote", "origin", "refs/heads/main").split("\t")[0]
    out["head"] = head[:12]
    behind = bool(head and remote and head != remote)
    since = mark.get("behind_since") if behind else None
    out["behind_since"] = since if since is not None else (now if behind else None)
    out["behind_s"] = now - out["behind_since"] if behind else 0
    try:
        mine = memory.canonical_sha(repo)
    except OSError:
        mine = ""
    differ = bool(published_sha and mine and mine != published_sha)
    since = mark.get("mismatch_since") if differ else None
    out["mismatch_since"] = since if since is not None else (now if differ else None)
    out["mismatch_s"] = now - out["mismatch_since"] if differ else 0
    dirty = git(repo, "status", "--porcelain", "--", *MEMORY_DOCS)
    out["dirty"] = sorted({ln.split(None, 1)[-1] for ln in dirty.splitlines() if ln.strip()})
    return out


def read_mark(root) -> dict:
    try:
        data = json.loads((Path(root) / MARK).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def run(store, *, node: str, state, status, keys_path=None, now=None, force=False,
        opener=None, git=None, turn_timeout_s: float = 1800.0, llm: dict | None = None,
        kv: dict | None = None, publish=None) -> dict:
    """한 번 살핀다(30분에 한 번). 돌려주는 값은 크론 출력용 짧은 요약.

    publish: 1호기 회차가 넘기는 강제 게시(lambda: bridge.publish(force=True)) — state_stale 1차 복구용.
    """
    t = time.time() if now is None else float(now)
    if not enabled():
        return {"action": "disabled"}
    mark = read_mark(store.root)
    if not force and 0 <= t - float(mark.get("at") or 0) < CHECK_EVERY_S:
        return {"action": "recent", "level": mark.get("level")}
    published = (state or {}).get("canonical_sha") if isinstance(state, dict) else None
    try:
        local = local_copy(store.repo(), published, mark, t, node, git=git)
    except Exception:  # noqa: BLE001
        local = {"node": node}
    findings = diagnose(state=state, status=status, now=t, local=local, turn_timeout_s=turn_timeout_s, llm=llm, kv=kv,
                         no_fire=_safe_streak(store.root, t), routine=_safe_dormant(store.root, t, keys_path))
    healed = _heal(store.root, findings, node, publish, t)
    _handoff(store.root, findings, mark, node, t)
    h1 = ((status or {}).get("nodes") or {}).get("h1") or {}
    h1_silent = not h1 or float(h1.get("age_s") or 0) > NODE_SILENT_S
    holder = (((state or {}).get("hub") or {}).get("lease") or {}).get("holder")
    speaker = node == "h1" or h1_silent or holder == "h2"
    why = should_post(findings, mark, t)
    posted = None
    url = slack_url(keys_path) if (why and speaker) else ""
    if url:
        posted = post_slack(url, slack_text(findings, node, why), opener=opener)
    seen, seen_prev = _seen(mark, findings, t)
    daily = _daily(store, node, t, seen_prev, speaker, keys_path, opener)
    new = {"at": t, "level": level(findings), "key": key(findings) if (posted or not url) else mark.get("key", []),
           "post_at": t if posted else mark.get("post_at", 0),
           "codes": [f"{f['level']}:{f['code']}:{f['target']}" for f in findings][:20],
           "behind_since": local.get("behind_since"), "mismatch_since": local.get("mismatch_since"),
           "seen": seen, "seen_prev": seen_prev}
    path = Path(store.root) / MARK
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(new, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    out = {"action": "checked", "level": new["level"], "codes": new["key"], "posted": posted, "why": why or None}
    if daily:
        out["daily"] = daily
    if healed:
        out["healed"] = [f"{h.get('code')}:{h.get('action')}" for h in healed]
    return out


def _heal(root, findings, node, publish, t: float) -> list[dict]:
    try:
        from . import heal as H
        return H.from_findings(root, findings, node, publish=publish, now=t)
    except Exception:  # noqa: BLE001 - 치유가 의사를 막지 않는다
        return []


def _handoff(root, findings, mark: dict, node: str, t: float) -> None:
    """경고 · 위급 코드가 새로 생기거나 사라지면 피클 인수인계 큐에 한 줄(수준 · 코드 · 대상 · 숫자만)."""
    try:
        from . import handoff as HO
        prev = {}
        for c in mark.get("codes") or []:
            lv, _, rest = str(c).partition(":")
            if lv in ("warn", "critical"):
                prev[rest] = lv
        now_ = {f"{f['code']}:{f['target']}": f for f in findings if f["level"] in ("warn", "critical")}
        for k, f in now_.items():
            if k not in prev:
                HO.push(root, "doctor", f"doctor:{k}", f"[{node}] {f['level']} {f['code']}·{f['target']} {f.get('detail', '')}",
                        level=f["level"], node=node, now=t)
        for k in prev:
            if k not in now_:
                code, _, target = k.partition(":")
                HO.push(root, "doctor", f"doctor:{k}:clear", f"[{node}] cleared {code}·{target}", level="info",
                        node=node, now=t)
    except Exception:  # noqa: BLE001
        pass


def _safe_dormant(root, t: float, keys_path=None) -> dict | None:
    """claude 예약 작업 경로가 잠들었으면 dict — 사람이 끈 경우(routine_off)는 None(경고하지 않는다)."""
    try:
        from . import routine as RT
        from adapters.base import load_keys
        keys = load_keys(keys_path)
        if RT.retired(keys, t):
            return None
        return RT.dormant(root, t)
    except Exception:  # noqa: BLE001 - 의사는 멈추지 않는다
        return None


def _safe_streak(root, t: float) -> int:
    try:
        return no_fire_streak(root, t)
    except Exception:  # noqa: BLE001 - 의사는 멈추지 않는다
        return 0


def _seen(mark: dict, findings, t: float) -> tuple[dict, dict]:
    """그날(KST) 본 경고 · 위급 코드를 모은다 — 날이 바뀌면 어제 몫은 seen_prev 로."""
    from .digest import KST
    from datetime import datetime as _dt
    day = _dt.fromtimestamp(t, KST).date().isoformat()
    seen = mark.get("seen") if isinstance(mark.get("seen"), dict) else {}
    prev = mark.get("seen_prev") if isinstance(mark.get("seen_prev"), dict) else {}
    if seen.get("day") != day:
        prev = seen if seen.get("day") else prev
        seen = {"day": day, "codes": []}
    seen = {"day": day, "codes": sorted(set(seen.get("codes") or []) | set(key(findings)))[:30]}
    return seen, prev


def _daily(store, node, t, seen_prev, speaker, keys_path, opener):
    """01:30 KST 뒤 첫 회에 어제 하루 요약(four_ai_hub.digest)을 만든다. 회차를 돌린 호기에서만."""
    try:
        from . import digest as DG
        if not (Path(store.root) / DG.PIPELINES).exists():
            return None
        day = DG.due(t, DG.read(store.root).get("day"))
        if day is None:
            return None
        d = DG.build(store.root, day)
        if seen_prev.get("day") == d["day"] and seen_prev.get("codes"):
            d["doctor"] = list(seen_prev["codes"])
        DG.write(store.root, d)
        try:
            from . import handoff as HO
            HO.push(store.root, "daily", f"daily:{d['day']}",
                    f"[{node}] {d['day']} pipelines {d.get('pipelines', 0)} · rounds {d.get('rounds', 0)} · "
                    f"reward {d.get('reward_avg')} · doctor {','.join((d.get('doctor') or [])[:3]) or '-'}",
                    node=node, now=t)
        except Exception:  # noqa: BLE001
            pass
        url = slack_url(keys_path) if speaker else ""
        if url:
            post_slack(url, DG.text(d, node), opener=opener)
        return d["day"]
    except Exception:  # noqa: BLE001 - 요약 실패가 의사를 막지 않는다
        return None


def public(store) -> dict:
    """공개 상태용 — 수준과 코드 목록(바뀔 때만 바뀐다)."""
    mark = read_mark(store.root)
    if not mark.get("level"):
        return {}
    return {"level": mark["level"], "codes": list(mark.get("codes") or [])[:20]}
