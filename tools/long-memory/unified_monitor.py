#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피클·뮤즈·AI팀·서버 실시간 통합 모니터 (2026-12-25 대표님 지시, 보드 T473).

오라클 h1/h2(1GB Micro)에 상시 데몬을 두지 않는다(추가 RAM 0MB). 실행할 때만 Cloudflare Worker 허브
(pickle-fleet-hub)와 로컬 파일을 읽어 한 장의 요약 + JSON 을 만든다. stdlib 만 사용, LLM 토큰 0.

조회원
  · /health                 → 허브 지연 ms·kv_last_error
  · /ai/brief               → level·why·h1/h2·hub.in_sync·doctor·quota 4종·board open/blocked·pipeline·muse·relay
  · /ai/events?stats=1      → SSE clients(라벨)·WS clients/라벨
  · /ai/board               → blocked 태스크 상세(ago_s)
  · state/clone-audit.json  → 오라클 클론 감사 최근 결과 (--with-clones 면 audit_clones.py --json 새로 실행)
  · quota_calc.py status    → 피클 로컬 현재 사용량 %

사용
  python3 external-memory/tools/unified_monitor.py              # 터미널 요약
  python3 external-memory/tools/unified_monitor.py --json       # notes/unified-status-latest.json 저장
  python3 external-memory/tools/unified_monitor.py --with-clones  # 클론 감사 새로 실행(SSH ~10초)
  python3 external-memory/tools/unified_monitor.py --strict     # 상시 blocked 도 error 로

종료 코드
  0 정상(경고만 있어도 0) · 2 이상(error) 있음 (허브 연결 실패 포함).

이상 규칙(plan.md)
  error: level != ok · hub.in_sync != true · sse clients > 0 · ws_clients < 2 · 새 blocked(ago_s <= 1800)
         (--strict 면 상시 blocked 도 error)
  warn : 상시 blocked(ago_s > 1800, 이미 보고된 건) · doctor.level != ok · 노드 age_s > 1200
         · 클론 감사 level != ok 또는 24시간 초과 · 허브 quota 'red'
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
WS = "/workspace"
HUB = "https://pickle-fleet-hub.watersun79.workers.dev"
TOKENS_PATH = os.path.join(WS, "recovery/4ai-tokens.md")
OUT_JSON = os.path.join(WS, "notes/unified-status-latest.json")
CLONE_AUDIT_STATE = os.path.join(WS, "state/clone-audit.json")
CLONE_AUDIT_FALLBACK = os.path.join(WS, "scratch/1225-inspect/audit_clones.json")
QUOTA_CALC = os.path.join(WS, "external-memory/tools/quota_calc.py")
AUDIT_CLONES = os.path.join(WS, "work-oracle/muse-clone/audit_clones.py")
UA = "pickle-unified-monitor/1.0"
BLOCKED_STANDING_S = 1800  # 이보다 오래 막힌 blocked = 이미 보고된 상시 건(warn)
NODE_STALE_S = 1200
CLONE_STALE_S = 86400


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")


def load_token() -> str:
    with open(TOKENS_PATH, "r", encoding="utf-8") as fh:
        m = re.search(r'"pickle"\s*:\s*"([a-f0-9]+)"', fh.read())
    if not m:
        raise RuntimeError("pickle token not found")
    return m.group(1)


def hub_get(tok: str, path: str, timeout: float = 12.0):
    """(status, ms, data, error) — 토큰 값은 절대 출력하지 않는다."""
    t0 = time.time()
    req = urllib.request.Request(HUB + path, headers={
        "Authorization": f"Bearer {tok}", "User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status = r.status
            body = r.read().decode("utf-8", "replace")
        ms = round((time.time() - t0) * 1000, 1)
        try:
            return status, ms, json.loads(body), None
        except ValueError:
            return status, ms, None, "non_json_body"
    except urllib.error.HTTPError as e:
        ms = round((time.time() - t0) * 1000, 1)
        return e.code, ms, None, f"http_{e.code}"
    except Exception as e:  # noqa: BLE001
        ms = round((time.time() - t0) * 1000, 1)
        return None, ms, None, type(e).__name__ + ":" + str(e)[:80]


def read_quota_local():
    try:
        out = subprocess.run([sys.executable, QUOTA_CALC, "status"], cwd=WS,
                             capture_output=True, text=True, timeout=15)
        d = json.loads((out.stdout or "").strip().splitlines()[-1])
        return {"used_pct": d.get("used_pct"), "exact_pct": d.get("exact_pct"), "scale": d.get("scale")}
    except Exception as e:  # noqa: BLE001
        return {"error": type(e).__name__ + ":" + str(e)[:80]}


def read_clone_audit(with_clones: bool):
    src = "state"
    if with_clones:
        try:
            p = subprocess.run([sys.executable, AUDIT_CLONES, "--json"], cwd=WS,
                               capture_output=True, text=True, timeout=180)
            d = json.loads(p.stdout) if p.stdout.strip().startswith("{") else None
            if d is None:
                raise RuntimeError(f"rc={p.returncode} no json")
            src = "live"
        except Exception as e:  # noqa: BLE001
            return {"available": False, "error": "with_clones_failed:" + type(e).__name__ + ":" + str(e)[:80]}
    else:
        path = CLONE_AUDIT_STATE if os.path.exists(CLONE_AUDIT_STATE) else CLONE_AUDIT_FALLBACK
        try:
            with open(path, "r", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception as e:  # noqa: BLE001
            return {"available": False, "error": "no_audit_json:" + type(e).__name__}
    hosts = d.get("hosts") or {}
    out = {"available": True, "source": src, "at": d.get("at"), "level": d.get("level"),
           "issues": d.get("issues") or [], "notes": d.get("notes") or [],
           "github_main": (d.get("github_main") or {}).get("sha7")}
    for tag in ("h1", "h2"):
        h = hosts.get(tag) or {}
        out[tag] = {"load1": h.get("load1"), "head7": h.get("repo_head7"),
                    "manifest_ok": (h.get("manifest_check") or {}).get("ok"),
                    "manifest": f"{(h.get('manifest_check') or {}).get('files_ok')}/{(h.get('manifest_check') or {}).get('files_total')}"}
    # 감사 시각 경과(초)
    try:
        at = str(d.get("at") or "")
        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", at)
        if m:
            t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
            out["age_s"] = int((datetime.now(KST) - t).total_seconds())
    except Exception:  # noqa: BLE001
        pass
    return out


def quota_is_red(s: str) -> bool:
    return isinstance(s, str) and ("red" in s.lower())


def main() -> int:
    ap = argparse.ArgumentParser(description="피클·뮤즈·AI팀·서버 실시간 통합 모니터")
    ap.add_argument("--json", action="store_true", help=f"{OUT_JSON} 저장")
    ap.add_argument("--with-clones", action="store_true", help="audit_clones.py --json 새로 실행(SSH)")
    ap.add_argument("--strict", action="store_true", help="상시 blocked 도 error 로 처리")
    ap.add_argument("--quiet", action="store_true", help="요약 출력 생략")
    args = ap.parse_args()

    t0 = time.time()
    anomalies = []  # [{code, severity, detail}]

    def add(code, severity, detail):
        anomalies.append({"code": code, "severity": severity, "detail": detail})

    try:
        tok = load_token()
    except Exception as e:  # noqa: BLE001
        add("token_missing", "error", type(e).__name__)
        tok = None

    out = {"at": now_kst(), "hub": HUB}

    # 1) /health
    health = {"ok": False}
    if tok:
        st, ms, d, err = hub_get(tok, "/health")
        health = {"status": st, "ms": ms, "ok": bool(d and d.get("ok")), "ts": (d or {}).get("ts"),
                  "kv_last_error": (d or {}).get("kv_last_error"), "error": err}
        if not health["ok"]:
            add("health_fail", "error", f"status={st} err={err}")
    out["health"] = health

    # 2) /ai/brief
    brief = None
    if tok:
        st, ms, d, err = hub_get(tok, "/ai/brief")
        if d and d.get("ok", True) and ("level" in d):
            brief = d
        else:
            add("brief_fail", "error", f"status={st} err={err}")
    if brief:
        level = brief.get("level")
        why = brief.get("why") or []
        hubd = brief.get("hub") or {}
        nodes = brief.get("nodes") or {}
        doctor = brief.get("doctor") or {}
        board = brief.get("board") or {}
        pipe = brief.get("pipeline") or {}
        add_info = {
            "level": level, "why": why, "in_sync": hubd.get("in_sync"), "build": hubd.get("build"),
            "selfupdate": hubd.get("selfupdate"), "doctor_level": doctor.get("level"),
            "doctor_codes": doctor.get("codes") or [], "nodes": nodes, "quota": brief.get("quota") or {},
            "board_open": board.get("open"), "board_blocked": board.get("blocked"),
            "board_top": board.get("top") or [], "pipeline": {"current": pipe.get("current"), "progress": pipe.get("progress"),
            "state_age_s": pipe.get("state_age_s")}, "muse": brief.get("muse") or {},
            "relay": {"connected": (brief.get("relay") or {}).get("connected")},
            "pickle_inbox": {"pending": (brief.get("pickle_inbox") or {}).get("pending")},
            "render_age_s": brief.get("render_age_s"), "brief_status": st, "brief_ms": ms,
        }
        out.update({k: add_info[k] for k in ("level", "why", "in_sync", "build", "doctor_level", "doctor_codes",
                                              "nodes", "quota", "board_open", "board_blocked", "board_top",
                                              "pipeline", "muse", "relay", "pickle_inbox", "render_age_s",
                                              "brief_ms")})
        if level != "ok":
            add("level_not_ok", "error", f"level={level} why={why}")
        if hubd.get("in_sync") is not True:
            add("not_in_sync", "error", f"in_sync={hubd.get('in_sync')}")
        if doctor.get("level") not in (None, "ok"):
            add("doctor_level", "warn", f"{doctor.get('level')} {doctor.get('codes')}")
        for tag, n in nodes.items():
            if isinstance(n, dict):
                age = n.get("age_s")
                if age is not None and age > NODE_STALE_S:
                    add("node_age", "warn", f"{tag} age_s={age}")
        for k, v in (brief.get("quota") or {}).items():
            if quota_is_red(v):
                add("quota_red", "warn", f"{k}={v}")
    else:
        out.update({"level": None, "in_sync": None, "nodes": {}, "quota": {}, "board_open": None,
                    "board_blocked": None, "board_top": [], "doctor_level": None, "doctor_codes": []})

    # 3) /ai/events?stats=1
    events = {}
    if tok:
        st, ms, d, err = hub_get(tok, "/ai/events?stats=1")
        if d:
            events = {"clients": d.get("clients"), "ws_clients": d.get("ws_clients"),
                      "total_clients": d.get("total_clients"), "ws_labels": d.get("ws_labels") or [],
                      "labels": d.get("labels") or [], "last_id": d.get("last_id"), "ms": ms}
            if d.get("clients", 0) > 0:
                add("sse_clients_gt0", "error", f"clients={d.get('clients')} labels={d.get('labels') or []}")
            if (d.get("ws_clients") or 0) < 2:
                add("ws_clients_lt2", "error", f"ws_clients={d.get('ws_clients')} labels={d.get('ws_labels') or []}")
        else:
            events = {"error": err, "status": st}
            add("events_stats_fail", "error", f"status={st} err={err}")
    out["events"] = events

    # 4) blocked 태스크 상세(ago_s 로 새 막힘/상시 구분)
    blocked_tasks = []
    if tok and brief and (brief.get("board") or {}).get("blocked"):
        st, ms, d, err = hub_get(tok, "/ai/board", timeout=15)
        tasks = (d or {}).get("tasks") or []
        for t in tasks:
            if t.get("state") != "blocked":
                continue
            ago = t.get("ago_s") or 0
            standing = ago > BLOCKED_STANDING_S
            blocked_tasks.append({"id": t.get("id"), "owner": t.get("owner"), "ago_s": ago, "standing": standing,
                                  "title": (t.get("title") or "")[:70]})
        for b in blocked_tasks:
            if b["standing"] and not args.strict:
                add("board_blocked_standing", "warn", f"{b['id']}({b['owner']}) ago_s={b['ago_s']}")
            else:
                add("board_blocked", "error", f"{b['id']}({b['owner']}) ago_s={b['ago_s']}")
        if not blocked_tasks and brief.get("board_blocked"):
            add("board_blocked", "error", f"board.blocked={brief.get('board_blocked')} (목록 조회 실패)")
    out["blocked_tasks"] = blocked_tasks

    # 5) 클론 감사
    clones = read_clone_audit(args.with_clones)
    out["clones"] = clones
    if clones.get("available"):
        if clones.get("level") != "ok":
            add("clones_level", "warn", f"level={clones.get('level')} issues={len(clones.get('issues') or [])}")
        if (clones.get("age_s") or 0) > CLONE_STALE_S:
            add("clones_stale", "warn", f"age_s={clones.get('age_s')} at={clones.get('at')}")
    else:
        add("clones_unavailable", "warn", clones.get("error") or "no_audit")

    # 6) 로컬 쿼터
    out["quota_local"] = read_quota_local()

    errors = [a for a in anomalies if a["severity"] == "error"]
    warns = [a for a in anomalies if a["severity"] == "warn"]
    exit_code = 2 if errors else 0
    elapsed_ms = round((time.time() - t0) * 1000, 1)
    out.update({"exit_code": exit_code, "errors": len(errors), "warnings": len(warns),
                "anomalies": anomalies, "elapsed_ms": elapsed_ms})

    if args.json:
        os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
        tmp = OUT_JSON + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, OUT_JSON)

    if not args.quiet:
        print_summary(out)
    return exit_code


def print_summary(o: dict) -> None:
    L = []
    status = "✅ 정상" if o["exit_code"] == 0 and not o["warnings"] else ("⚠️ 경고" if o["exit_code"] == 0 else "🚨 이상")
    L.append(f"📡 통합 모니터 {o['at']}  [{status}]  error={o['errors']} warn={o['warnings']}  ({o['elapsed_ms']}ms)")
    h = o.get("health") or {}
    ev = o.get("events") or {}
    L.append(f"허브     /health {h.get('status')} {h.get('ms')}ms ok={h.get('ok')} · level={o.get('level')} why={o.get('why')} "
             f"· in_sync={o.get('in_sync')} build={o.get('build')} · doctor={o.get('doctor_level')}{o.get('doctor_codes') or ''}")
    nodes = o.get("nodes") or {}
    parts = []
    for tag in ("h1", "h2"):
        n = nodes.get(tag) or {}
        parts.append(f"{tag} ok={n.get('ok')} age={n.get('age_s')}s load_ok tests={n.get('tests_ok')} cpu={n.get('cpu_pct')}% "
                     f"disk={n.get('disk_pct')}% head={str(n.get('head'))[:12]}")
    L.append("서버     " + " | ".join(parts))
    L.append(f"실시간   SSE clients={ev.get('clients')} labels={ev.get('labels')} · WS clients={ev.get('ws_clients')} "
             f"labels={ev.get('ws_labels')} · total={ev.get('total_clients')}")
    q = o.get("quota") or {}
    ql = o.get("quota_local") or {}
    L.append("쿼터     " + " · ".join(f"{k} {v}" for k, v in q.items()) +
             f" · 피클 로컬 {ql.get('used_pct')}%(exact {ql.get('exact_pct')})")
    bt = o.get("blocked_tasks") or []
    L.append(f"보드     open={o.get('board_open')} blocked={o.get('board_blocked')}" +
             ((" [" + ", ".join(f"{b['id']}/{b['owner']} {b['ago_s']}s" + ("(상시)" if b['standing'] else "(새)") for b in bt) + "]") if bt else ""))
    pipe = o.get("pipeline") or {}
    muse = o.get("muse") or {}
    L.append(f"파이프   {pipe.get('progress')} {pipe.get('current')} age={pipe.get('state_age_s')}s · "
             f"뮤즈 {muse.get('state')} age={muse.get('ago_s')}s stale={muse.get('stale')} · "
             f"relay={(o.get('relay') or {}).get('connected')} · pickle_inbox pending={(o.get('pickle_inbox') or {}).get('pending')}")
    c = o.get("clones") or {}
    if c.get("available"):
        L.append(f"클론감사 {c.get('at')} level={c.get('level')} issues={len(c.get('issues') or [])} "
                 f"h1 load1={((c.get('h1') or {}).get('load1'))} h2 load1={((c.get('h2') or {}).get('load1'))} "
                 f"manifest h1={((c.get('h1') or {}).get('manifest'))} h2={((c.get('h2') or {}).get('manifest'))} src={c.get('source')}")
    else:
        L.append(f"클론감사 없음 ({c.get('error')})")
    if o.get("anomalies"):
        for a in o["anomalies"]:
            mark = "🚨" if a["severity"] == "error" else "⚠️"
            L.append(f"  {mark} {a['code']}: {a['detail']}")
    else:
        L.append("이상 없음")
    print("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
