#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""4ai — 4-AI 통합 협업 허브 CLI (오라클 1·2호기).

  python3 ~/4ai-hub/4ai.py init                    # 디렉터리·설정 준비
  python3 ~/4ai-hub/4ai.py read [--topic 말] [--json]
  python3 ~/4ai-hub/4ai.py status
  python3 ~/4ai-hub/4ai.py round [--question "…"] [--no-mock] [--bridge]
  python3 ~/4ai-hub/4ai.py submit --agent gemini --file sub.json
  python3 ~/4ai-hub/4ai.py guide [--write 4ai-join-guide.md] [--bridge-url URL]
  python3 ~/4ai-hub/4ai.py serve [--host 127.0.0.1] [--port 8788]
  python3 ~/4ai-hub/4ai.py pull | push | bridge-health
  python3 ~/4ai-hub/4ai.py export [--json]
  python3 ~/4ai-hub/4ai.py verify
  python3 ~/4ai-hub/4ai.py selfupdate [--dry-run] [--source DIR] [--target DIR] [--restart-serve]   # 저장소 사본 → 시험 통과 시 교체

경계: 전화·문자·메일·결제·광고 동의 없음. 공개 게시 없음. 개인정보는 넣지 않고, 들어오면 지운다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from four_ai_hub import bridge as B  # noqa: E402
from four_ai_hub import guide as G  # noqa: E402
from four_ai_hub import pipeline as PL  # noqa: E402
from four_ai_hub import memory, service  # noqa: E402
from adapters.base import load_keys  # noqa: E402
from four_ai_hub.schema import AGENTS, validate_submission  # noqa: E402
from four_ai_hub.store import HubStore  # noqa: E402


def root_dir(args) -> Path:
    return Path(args.root or os.environ.get("FOURAI_ROOT") or "~/4ai-hub").expanduser().resolve()


def _print(obj, as_json=False):
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    elif isinstance(obj, str):
        print(obj)
    else:
        print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_init(args) -> int:
    root = root_dir(args)
    store = HubStore(root)
    if not store.config_path.exists():
        repo = Path(args.repo).expanduser().resolve() if args.repo else None
        if repo is None:
            for cand in (Path.home() / "pickle-memory" / "repo", root.parent):
                if (cand / "HOT.md").exists():
                    repo = cand
                    break
        store.config_path.write_text(json.dumps({
            "repo": str(repo) if repo else "",
            "created_at": store.state().get("at"),
            "notes": "4-AI hub. 키는 ~/.4ai-keys.env(600) 에만 둔다.",
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"4ai root: {root}")
    print(f"repo: {store.repo()}")
    print(f"config: {store.config_path}")
    return 0


def cmd_read(args) -> int:
    store = HubStore(root_dir(args))
    view = service.read_view(store, args.topic or "")
    if args.json:
        _print(view, True)
        return 0
    if not view.get("round_id"):
        print("아직 회차가 없다 — `4ai.py round` 를 먼저 돌린다.")
        return 0
    pl = view.get("pipeline") or {}
    if pl:
        print(f"파이프라인 {pl.get('progress')} · 현재 {pl.get('current') or '완료'} — {pl.get('current_role') or ''}")
        if pl.get("question"):
            print(f"이번 턴 질문: {pl['question']}")
        ho = view.get("pipeline_handoff") or {}
        if ho.get("confirmed"):
            print("앞 턴 확정: " + ho["confirmed"][0]["text"][:120])
    print(f"회차 {view['round_id']} · {view['at']}")
    print(f"질문: {view['question']}")
    print(f"합의 {view['consensus_score']} · 참여 {view['quorum']} · 보상 {view['reward']}/9")
    print("확정:")
    for c in view["confirmed"][:3]:
        print(f"  - {c['text'][:160]} ({','.join(c['agents'])}, {c['consensus']})")
    print("미검증:")
    for c in view["unverified"][:3]:
        print(f"  - {c['text'][:160]} ({','.join(c['agents'])}, {c['consensus']})")
    if view["conflicts"]:
        print(f"충돌 {len(view['conflicts'])}건:")
        for c in view["conflicts"][:3]:
            print(f"  - {c['key']}: 지지 {c['supporting']} vs 반박 {c['refuting']}")
    print("다음 할 일:")
    for a in view["next_actions"][:5]:
        print(f"  - {a}")
    return 0


def cmd_status(args) -> int:
    store = HubStore(root_dir(args))
    st = store.state()
    keys = load_keys()
    out = {
        "root": str(store.root),
        "repo": str(store.repo()),
        "round": st.get("round_id"),
        "at": st.get("at"),
        "quorum": st.get("quorum"),
        "consensus": st.get("consensus_score"),
        "reward": {"score": st.get("rl_4ai_reward"), "max": st.get("reward_max"),
                   "components": (st.get("reward") or {}).get("components")},
        "mode": {"live": (st.get("reward") or {}).get("live_agents", []),
                 "local": (st.get("reward") or {}).get("local_agents", []),
                 "mock": (st.get("reward") or {}).get("mock_agents", [])},
        "conflicts": len(st.get("conflicts") or []),
        "memory_total": st.get("memory_total"),
        "stats": store.stats(),
        "adapters": {name: bool(keys.get({"chatgpt": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY",
                                          "claude": "ANTHROPIC_API_KEY"}.get(name, ""), ""))
                     and str(keys.get("FOURAI_LIVE", "0")) in ("1", "true", "yes", "on")
                     for name in ("chatgpt", "gemini", "claude")},
        "bridge": {"url": keys.get("FOURAI_BRIDGE_URL", ""),
                   "oracle_token": bool(keys.get("FOURAI_ORACLE_TOKEN"))},
    }
    _print(out, True)
    return 0


def _auto_selfupdate() -> dict:
    """10분 크론(round · mirror)마다 — 설치본이 저장소 사본과 다르면 selfupdate 를 백그라운드로 띄운다.

    교체는 시험 통과 시에만 하고 serve 를 다시 띄운다(four_ai_hub.selfupdate.auto_spawn). 회차를 막지 않는다.
    """
    try:
        from four_ai_hub import selfupdate as SU
        return SU.auto_spawn(HERE)
    except Exception as exc:  # noqa: BLE001 - 자동 업데이트 실패가 회차를 막지 않는다
        return {"action": "error", "error": type(exc).__name__}


def _lease_primary(store) -> dict:
    """1호기 크론 회차 — Neon 임대를 2호기가 쥐고 있으면 이번 회차는 쉰다(두 곳이 함께 게시하지 않게)."""
    try:
        from four_ai_hub import lease as LS
        return LS.primary_turn(store)
    except Exception as exc:  # noqa: BLE001 - 임대 확인 실패는 1호기를 막지 않는다
        return {"run": True, "why": f"lease_error:{type(exc).__name__}"}


def _standby_lock(store):
    """2호기 대신 회차는 하나만 — 잠금을 못 잡으면 None(이미 도는 중)."""
    import fcntl
    fh = open(store.root / "standby.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def cmd_round(args) -> int:
    root = root_dir(args)
    store = HubStore(root)
    bridge = B.Bridge(store)
    pulled = None
    lease = None
    standby_lock = None
    if getattr(args, "standby", False):
        standby_lock = _standby_lock(store)
        if standby_lock is None:
            print(json.dumps({"standby": True, "skipped": "already_running"}))
            return 0
        lease = {"run": True, "why": "standby"}
    elif args.bridge and args.quiet and getattr(args, "pipeline", False):
        lease = _lease_primary(store)
        if not lease.get("run"):
            auto = _auto_selfupdate()
            print(json.dumps({"standby": True, "lease": lease.get("why"),
                              "selfupdate": auto.get("action")}, ensure_ascii=False))
            return 0
    watch = {}
    if args.bridge and args.quiet and getattr(args, "pipeline", False) and not getattr(args, "standby", False):
        watch = _gemini_watch(store)
    if args.bridge and bridge.configured():
        pulled = bridge.pull()
    bridge_ok = (True if (pulled or {}).get("ok") else
                 (None if not args.bridge else False))
    runner = service.run_pipeline if getattr(args, "pipeline", False) else service.run_round
    result = runner(store, question=args.question, allow_mock=not args.no_mock,
                    bridge_ok=bridge_ok, source="cron" if args.quiet else "cli")
    pushed = None
    if args.bridge and bridge.configured():
        pushed = bridge.publish(result.get("state"))
    auto = _auto_selfupdate()
    doc = {}
    if args.bridge and args.quiet and getattr(args, "pipeline", False):
        doc = _doctor(store, bridge, "h2" if getattr(args, "standby", False) else "h1",
                      state=result.get("state"))
    if args.quiet:
        rec = result.get("record") or {}
        pl = result.get("pipeline") or {}
        print(json.dumps({"round": rec.get("round_id") or (result.get("state") or {}).get("round_id"),
                          "reward": rec.get("reward"),
                          "quorum": rec.get("quorum"),
                          "pipeline": pl.get("progress"),
                          "turn": pl.get("current"),
                          "complete": result.get("complete", True),
                          "pulled": (pulled or {}).get("added"),
                          "pushed": (pushed or {}).get("ok"),
                          "push_skipped": (pushed or {}).get("skipped"),
                          "lease": (lease or {}).get("why"),
                          "doctor": doc.get("level") or doc.get("action"),
                          "gemini_watch": watch.get("action"),
                          "selfupdate": auto.get("action")}, ensure_ascii=False))
        if "state" in result:
            return 0 if result["state"].get("ok") else 1
        return 0
    if "bridge" in result:
        print(result["bridge"])
    else:
        pl = result.get("pipeline") or {}
        print(f"파이프라인 {pl.get('progress')} · 현재 {pl.get('current') or '완료'} · {pl.get('status')}")
        for row in result.get("log", []):
            print(f"  {row.get('agent')}: {row.get('status')} ({row.get('mode')})")
    print()
    if "state" in result:
        print(f"보상 rl_4ai_reward: {result['state']['rl_4ai_reward']}/{result['state']['reward_max']}")
    print("구성: " + ", ".join(f"{k}={v}" for k, v in
                              result["state"]["reward"]["components"].items()))
    print(f"실제 참여: {result['state']['reward']['live_agents'] + result['state']['reward']['local_agents']}"
          f" · 모의: {result['state']['reward']['mock_agents']}" if "state" in result else "")
    if pulled is not None:
        print(f"브리지 pull: {pulled}")
    if pushed is not None:
        print(f"브리지 push: {pushed}")
    return 0 if result["state"]["ok"] else 1


def cmd_submit(args) -> int:
    store = HubStore(root_dir(args))
    raw_text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
    try:
        body = json.loads(raw_text)
    except ValueError:
        print("JSON 이 아니다")
        return 2
    body.setdefault("agent", args.agent)
    sub, errors, blocked = validate_submission(body, agent=args.agent)
    if sub is None:
        print(json.dumps({"ok": False, "errors": errors, "pii_blocked": blocked}, ensure_ascii=False))
        return 2
    counts = store.add_submissions([sub])
    print(json.dumps({"ok": True, "submission_id": sub["submission_id"],
                      "queued": bool(counts["added"]), "duplicate": counts["duplicate"],
                      "pii_blocked": blocked}, ensure_ascii=False))
    return 0


def cmd_guide(args) -> int:
    store = HubStore(root_dir(args))
    text = G.build_guide(str(store.repo()), bridge_url=args.bridge_url or "")
    if args.write:
        out = Path(args.write).expanduser()
        out.write_text(text, encoding="utf-8")
        print(f"guide: {out} ({len(text)} bytes)")
    else:
        print(text)
    if args.publish:
        res = B.Bridge(store).push_guide(text)
        print(f"guide publish: {res}")
    return 0


def cmd_serve(args) -> int:
    from four_ai_hub import server as S
    store = HubStore(root_dir(args))
    text = G.build_guide(str(store.repo()), local_url=f"http://{args.host}:{args.port}")
    httpd = S.make_server(store, host=args.host, port=args.port, guide_text=text)
    print(f"4ai hub listening on http://{args.host}:{args.port} (root={store.root})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def cmd_pull(args) -> int:
    store = HubStore(root_dir(args))
    _print(B.Bridge(store).pull())
    return 0


def cmd_push(args) -> int:
    store = HubStore(root_dir(args))
    _print(B.Bridge(store).publish(force=True))  # 손으로 부를 때는 바뀐 것이 없어도 올린다
    return 0


def cmd_bridge_health(args) -> int:
    store = HubStore(root_dir(args))
    _print(B.Bridge(store).health())
    return 0


def cmd_export(args) -> int:
    store = HubStore(root_dir(args))
    st = store.state()
    if args.json:
        _print(st, True)
        return 0
    try:
        print((store.root / "bridge.md").read_text(encoding="utf-8"))
    except OSError:
        print(service.render_bridge(st))
    return 0


def _get_public(url: str):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "pickle-4ai-hub/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _age_s(iso) -> float | None:
    from datetime import datetime, timezone
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - t).total_seconds())
    except (TypeError, ValueError):
        return None


def _get_status(br):
    try:
        out = _get_public(f"{br.url}/status")
        return out if isinstance(out, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _get_state(br):
    try:
        out = _get_public(f"{br.url}/4ai/state")
        return out if isinstance(out, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _get_llm(br):
    """브리지 Worker 의 오늘 LLM 수(/4ai/health 공개 · KV 읽기 1건) — 허브 장부와 대조한다."""
    if not br.url:
        return None
    try:
        out = _get_public(f"{br.url}/4ai/health")
        return out.get("llm") if isinstance(out, dict) and isinstance(out.get("llm"), dict) else None
    except Exception:  # noqa: BLE001
        return None


def _gemini_watch(store) -> dict:
    """1호기 회차마다 상주 gemini_worker 를 본다 — 죽었거나 · 멈췄거나 · 옛 코드면 다시 띄운다(four_ai_hub.gemini_watch)."""
    try:
        from four_ai_hub import gemini_watch as W
        return W.ensure(store.root, HERE)
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}


def _get_kv_error(br):
    """Worker /health 의 kv_last_error(KV 무료 쓰기 한도 소진 등) — 읽기 전용, KV 를 읽지도 않는다."""
    if not br.url:
        return None
    try:
        out = _get_public(f"{br.url}/health")
        return out.get("kv_last_error") if isinstance(out, dict) and isinstance(out.get("kv_last_error"), dict) else None
    except Exception:  # noqa: BLE001
        return None


def _doctor(store, br, node: str, state=None, status=None) -> dict:
    """허브 의사 — 30분에 한 번(four_ai_hub.doctor). 실패해도 회차 · 베끼기를 막지 않는다.

    state 가 없으면(파이프라인이 아직 running 이라 이번 회차가 새 상태를 내지 않았을 때) 공개 /4ai/state 를
    직접 읽는다. 2026-12-08: 이것 없이 넘겨 Worker 가 멀쩡한데 worker_down 위급이 떴다.
    """
    try:
        import time
        from four_ai_hub import doctor as D
        if not D.enabled():
            return {"action": "disabled"}
        if 0 <= time.time() - float(D.read_mark(store.root).get("at") or 0) < D.CHECK_EVERY_S:
            return {"action": "recent"}
        if status is None and br.url:
            status = _get_status(br)
        if state is None and br.url:
            state = _get_state(br)
        return D.run(store, node=node, state=state, status=status,
                     turn_timeout_s=service.turn_timeout_s() or 1800.0, llm=_get_llm(br), kv=_get_kv_error(br))
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}


def _standby_decision(store, br, state, status=None) -> dict:
    """1호기가 조용하면 2호기가 회차를 대신 돌릴지(four_ai_hub.lease.standby_turn)."""
    try:
        from four_ai_hub import lease as LS
        h1 = ((status or {}).get("nodes") or {}).get("h1") or {}
        h1_age = float(h1["age_s"]) if "age_s" in h1 else None
        state_age = _age_s((state or {}).get("pipeline_at")) if isinstance(state, dict) else None
        out = LS.standby_turn(store, h1_age_s=h1_age, state_age_s=state_age, bridge_ok=br.configured())
        out["h1_age_s"] = None if h1_age is None else int(h1_age)
        return out
    except Exception as exc:  # noqa: BLE001 - 판단 실패면 예전처럼 베끼기만
        return {"run": False, "why": f"lease_error:{type(exc).__name__}"}


def _spawn_standby_round(store) -> str:
    """대신 회차를 백그라운드로 — 2호기 mirror 크론의 120초 시한과 무관하게 300초까지 돈다."""
    import shutil
    import subprocess
    cmd = [sys.executable, "-B", str(HERE / "4ai.py"), "--root", str(store.root), "round",
           "--pipeline", "--no-mock", "--bridge", "--quiet", "--standby"]
    if shutil.which("timeout"):
        cmd = ["timeout", "300"] + cmd
    if shutil.which("nice"):
        cmd = ["nice", "-n", "19"] + cmd
    try:
        with open(store.root / "standby.log", "a", encoding="utf-8") as log:
            subprocess.Popen(cmd, cwd=str(HERE), stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as exc:
        return f"spawn_failed:{type(exc).__name__}"
    return "started"


def cmd_mirror(args) -> int:
    """2호기용 — 마스터(1호기)가 Worker 에 게시한 합의 상태를 그대로 받아 적는다.

    1호기가 조용하면(four_ai_hub.lease) 베끼는 대신 회차를 대신 돌리고, 돌아오면 돌려준다.
    """
    store = HubStore(root_dir(args))
    br = B.Bridge(store)
    auto = _auto_selfupdate()  # Worker 읽기가 실패해도 설치본 갱신은 한다
    if not br.url:
        print(json.dumps({"ok": False, "error": "no_bridge_url", "selfupdate": auto.get("action")}))
        return 1
    state, error = None, None
    try:
        state = _get_public(f"{br.url}/4ai/state")
    except Exception as exc:  # noqa: BLE001
        error = type(exc).__name__
    status = _get_status(br)
    standby = _standby_decision(store, br, state, status)
    if standby.get("run"):
        standby["spawn"] = _spawn_standby_round(store)
        print(json.dumps({"ok": True, "standby": standby, "selfupdate": auto.get("action")},
                         ensure_ascii=False))
        return 0
    if error or not isinstance(state, dict) or not state.get("round_id"):
        doc = _doctor(store, br, "h2", state=state if isinstance(state, dict) else None, status=status)
        print(json.dumps({"ok": False, "error": error or "no_state", "lease": standby.get("why"),
                          "doctor": doc.get("level") or doc.get("action"),
                          "selfupdate": auto.get("action")}))
        return 0
    # 베끼기가 먼저 — 의사(git ls-remote · 공개 끝점 몇 건)가 느려 크론 시한(120초)에 잘려도 사본은 이미 새것이다.
    # 2026-12-08: 2호기 state.json 이 30~40분씩 한 회차 뒤처졌다(1/8 OCPU, CPU 100% 순간).
    before = store.state().get("state_sha16")
    store.write_state(state)
    service._merge_fleet(store, state)
    text = G.build_guide(str(store.repo()), bridge_url=br.url)
    (store.root / "4ai-join-guide.md").write_text(text, encoding="utf-8")
    after = state.get("state_sha16")
    doc = _doctor(store, br, "h2", state=state, status=status)
    print(json.dumps({"ok": True, "round": state.get("round_id"), "turn": (state.get("pipeline") or {}).get("current"),
                      "reward": state.get("rl_4ai_reward"), "changed": before != after,
                      "lease": standby.get("why"), "doctor": doc.get("level") or doc.get("action"),
                      "selfupdate": auto.get("action")}, ensure_ascii=False))
    return 0


def cmd_doctor(args) -> int:
    """허브 의사를 지금 한 번(30분 간격 무시) — 발견 목록을 JSON 으로."""
    from four_ai_hub import doctor as D
    store = HubStore(root_dir(args))
    br = B.Bridge(store)
    state = None
    if br.url:
        try:
            state = _get_public(f"{br.url}/4ai/state")
        except Exception:  # noqa: BLE001
            state = None
    out = D.run(store, node=args.node, state=state if isinstance(state, dict) else None,
                status=_get_status(br) if br.url else None, force=True,
                turn_timeout_s=service.turn_timeout_s() or 1800.0)
    out["findings"] = D.read_mark(store.root).get("codes", [])
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_selfupdate(args) -> int:
    """저장소 사본(main)의 허브 파일로 이 설치본을 갱신한다 — 시험 통과 시에만, 실패하면 되돌린다."""
    from four_ai_hub import selfupdate as SU
    # --target: 저장소 사본의 4ai.py 로 설치본을 갱신할 때(오라클 동기화 워커가 쓴다). 기본은 이 설치본.
    target = Path(args.target).expanduser() if getattr(args, "target", "") else HERE
    source = Path(args.source).expanduser() if args.source else SU.source_dir(target)
    out = SU.apply(source, target, dry_run=args.dry_run)
    if out.get("action") == "updated" and getattr(args, "restart_serve", False):
        out["serve"] = SU.restart_serve(target)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


def cmd_verify(args) -> int:
    store = HubStore(root_dir(args))
    st = store.state()
    checks = {
        "repo_has_hot": (store.repo() / "HOT.md").exists(),
        "canonical_sha": len(memory.canonical_sha(store.repo())) == 64,
        "state": bool(st.get("round_id")),
        "reward_le_9": float(st.get("rl_4ai_reward") or 0) <= 9.0,
        "no_conflicts_in_ok": not (st.get("ok") and st.get("conflicts")),
        "memory_jsonl": store.memory_path.exists() or not int(st.get("memory_total") or 0),
        "bridge_block": store.bridge_path.exists(),
    }
    ok = all(checks.values()) or not st.get("round_id")
    _print({"ok": ok, "checks": checks, "root": str(store.root)}, True)
    return 0 if ok else 1


def cmd_pipeline(args) -> int:
    store = HubStore(root_dir(args))
    action = args.action
    if action == "start":
        canonical = memory.canonical_sha(store.repo())
        prev = PL.PipelineStore(store.root).load()
        p = PL.new_pipeline(args.question or service._next_question(store), canonical,
                            __import__("four_ai_hub.schema", fromlist=["now_iso"]).now_iso())
        # 앞 회차·큐에 이미 있던 제출은 새 차례로 다시 쓰지 않는다(2026-12-06 17:14·17:24 실측 사고).
        carried = service.seed_used(store, prev, p["created_at"])
        if carried:
            p["used"] = carried
        PL.PipelineStore(store.root).save(p)
        _print({"ok": True, "pipeline": PL.summary(p)}, True)
        return 0
    if action == "status":
        _print(service.pipeline_status(store), True)
        return 0
    if action == "next":
        st = service.pipeline_status(store)
        if not st.get("next_agent"):
            print("파이프라인이 없다 — `4ai.py pipeline start`")
            return 0
        print(f"차례: {st['next_agent']}")
        print(PL.ROLES.get(st["next_agent"], ""))
        if st.get("handoff_to_next"):
            print()
            print(PL.handoff_text(st["handoff_to_next"]))
        return 0
    if action == "submit":
        raw_text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        try:
            body = json.loads(raw_text)
        except ValueError:
            print("JSON 이 아니다")
            return 2
        out = service.submit_pipeline_turn(store, args.agent, body, question=args.question)
        _print(out, True)
        return 0 if out.get("ok") else 2
    if action == "run":
        result = service.run_pipeline(store, question=args.question, allow_mock=not args.no_mock)
        pl = result.get("pipeline") or {}
        print(f"파이프라인 {pl.get('progress')} · 현재 {pl.get('current') or '완료'} · {pl.get('status')}")
        for row in result.get("log", []):
            print(f"  {row.get('agent')}: {row.get('status')} ({row.get('mode')})")
        if result.get("complete"):
            st = result["state"]
            print(f"보상 rl_4ai_reward: {st['rl_4ai_reward']}/{st['reward_max']}")
            print(f"합의 {st['consensus_score']} · 참여 {st['quorum']}")
        return 0
    return 2


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="4ai", description="4-AI 통합 협업 허브")
    p.add_argument("--root", default="", help="허브 데이터 폴더(기본 ~/4ai-hub)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init"); s.add_argument("--repo", default=""); s.set_defaults(fn=cmd_init)
    s = sub.add_parser("read"); s.add_argument("--topic", default=""); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_read)
    s = sub.add_parser("status"); s.set_defaults(fn=cmd_status)
    s = sub.add_parser("round"); s.add_argument("--question", default=None); s.add_argument("--no-mock", action="store_true")
    s.add_argument("--bridge", action="store_true"); s.add_argument("--quiet", action="store_true"); s.add_argument("--pipeline", action="store_true")
    s.add_argument("--standby", action="store_true", help="2호기가 1호기 대신 도는 회차(mirror 가 띄운다)"); s.set_defaults(fn=cmd_round)
    s = sub.add_parser("pipeline"); s.add_argument("action", choices=["start", "status", "next", "submit", "run"])
    s.add_argument("--question", default=None); s.add_argument("--agent", choices=AGENTS, default="chatgpt")
    s.add_argument("--file", default=""); s.add_argument("--no-mock", action="store_true"); s.set_defaults(fn=cmd_pipeline)
    s = sub.add_parser("submit"); s.add_argument("--agent", choices=AGENTS, required=True)
    s.add_argument("--file", default=""); s.set_defaults(fn=cmd_submit)
    s = sub.add_parser("guide"); s.add_argument("--write", default=""); s.add_argument("--bridge-url", default=""); s.add_argument("--publish", action="store_true"); s.set_defaults(fn=cmd_guide)
    s = sub.add_parser("serve"); s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8788); s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("pull"); s.set_defaults(fn=cmd_pull)
    s = sub.add_parser("push"); s.set_defaults(fn=cmd_push)
    s = sub.add_parser("mirror"); s.set_defaults(fn=cmd_mirror)
    s = sub.add_parser("bridge-health"); s.set_defaults(fn=cmd_bridge_health)
    s = sub.add_parser("export"); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_export)
    s = sub.add_parser("verify"); s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("doctor"); s.add_argument("--node", default="h1", choices=["h1", "h2", "other"]); s.set_defaults(fn=cmd_doctor)
    s = sub.add_parser("selfupdate"); s.add_argument("--source", default=""); s.add_argument("--dry-run", action="store_true")
    s.add_argument("--target", default=""); s.add_argument("--restart-serve", action="store_true")
    s.set_defaults(fn=cmd_selfupdate)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
