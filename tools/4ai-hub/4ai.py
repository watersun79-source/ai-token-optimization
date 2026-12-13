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
  python3 ~/4ai-hub/4ai.py inbox [--ack SEQ] [--json]   # 피클 인수인계 큐(four_ai_hub.handoff)
  python3 ~/4ai-hub/4ai.py heal                         # 자가 치유 이력 · 켜진 깃발(four_ai_hub.heal)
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
from four_ai_hub import solo as SOLO  # noqa: E402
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


def _selfupdate(store) -> dict:
    """자가 치유의 느림 모드(steal 스로틀, four_ai_hub.heal)면 자동 배포 시험을 미룬다 — 스로틀 중 시험은
    시한에 걸려 거절되고 deploy_stuck 만 남긴다. 아니면 _auto_selfupdate.

    그 앞에서 호기 상태 푸셔(~/pickle-memory/tools/fleet_push.py)도 설치본과 맞춘다(four_ai_hub.pusher)."""
    _pusher(store)
    _cronsync(store)
    _webcheck(store)
    try:
        from four_ai_hub import heal as H
        if H.defer_selfupdate(store.root):
            return {"action": "deferred_slow"}
    except Exception:  # noqa: BLE001
        pass
    return _auto_selfupdate()


def _cronsync(store) -> dict:
    """정각 원탁 크론 줄(4ai.py hourly)이 없으면 한 줄만 덧붙인다 — SSH 없이(four_ai_hub.cronsync). 회차를 막지 않는다."""
    try:
        from four_ai_hub import cronsync as CS
        return CS.ensure(store.root, HERE)
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}


def _webcheck(store) -> dict:
    """oracle-webcheck(CLI + API 서버 + systemd)를 처음 · 코드가 바뀌었을 때 설치 · 검증한다 — SSH 없이
    (four_ai_hub.webcheck_setup). 설치는 분리 실행이라 회차를 막지 않는다."""
    try:
        from four_ai_hub import webcheck_setup as WC
        return WC.ensure(store.root, HERE)
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}


def _pusher(store) -> dict:
    """설치본의 fleet_push.py 가 호기에 놓인 것과 다르면 --dry-run 을 거쳐 바꿔 끼운다. 회차를 막지 않는다."""
    try:
        from four_ai_hub import pusher as P
        return P.ensure(store.root, HERE)
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}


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
    node = "h2" if getattr(args, "standby", False) else "h1"
    os.environ.setdefault("FOURAI_NODE", node)
    reaped = _reap(store, node)  # 고아(시한에 잘린 브라우저 · 멈춘 회차)를 먼저 치워 steal 을 키우지 않게
    ticks0 = _cpu_ticks()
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
            auto = _selfupdate(store)
            print(json.dumps({"standby": True, "lease": lease.get("why"),
                              "selfupdate": auto.get("action")}, ensure_ascii=False))
            return 0
    watch = {}
    if args.bridge and args.quiet and getattr(args, "pipeline", False) and not getattr(args, "standby", False):
        watch = _gemini_watch(store, node)
        watch["relay"] = _relay_watch(store, node)
    if args.bridge and bridge.configured():
        pulled = bridge.pull()
        _pickle_ack(store, bridge.last_health, node)
    bridge_ok = (True if (pulled or {}).get("ok") else
                 (None if not args.bridge else False))
    runner = service.run_pipeline if getattr(args, "pipeline", False) else service.run_round
    result = runner(store, question=args.question, allow_mock=not args.no_mock,
                    bridge_ok=bridge_ok, source="cron" if args.quiet else "cli")
    pushed = None
    guide = None
    if args.bridge and bridge.configured():
        pushed = bridge.publish(result.get("state"))
        if not getattr(args, "standby", False):  # 안내는 1호기 하나만 올린다 — 바뀌었을 때만(지문)
            try:
                guide = bridge.publish_guide(G.build_guide(str(store.repo())))
            except Exception as exc:  # noqa: BLE001 — 안내 올리기가 회차를 막지 않는다
                guide = {"ok": False, "error": type(exc).__name__}
    solo = {}
    if args.bridge and args.quiet and getattr(args, "pipeline", False) and not getattr(args, "standby", False):
        # 판에서 ChatGPT 하나에게 맡긴 일(폰 /m · 다른 AI) — 회차 뒤에, 장부 · 고르게 쓰기 안에서 하나만.
        solo = SOLO.chatgpt_tick(store)
    _steal(store, ticks0, node)
    auto = _selfupdate(store)
    doc = {}
    if args.bridge and args.quiet and getattr(args, "pipeline", False):
        publish = (lambda: bridge.publish(force=True)) if bridge.configured() else None
        doc = _doctor(store, bridge, node, state=result.get("state"), publish=publish)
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
                          "guide": None if guide is None else (guide.get("skipped") or ("sent" if guide.get("ok") else guide.get("error"))),
                          "lease": (lease or {}).get("why"),
                          "doctor": doc.get("level") or doc.get("action"),
                          "gemini_watch": watch.get("action"),
                          "relay_watch": (watch.get("relay") or {}).get("action"),
                          "healed": doc.get("healed"),
                          "solo": solo.get("action"),
                          "reaped": reaped.get("killed") or None,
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


def _get_health(br):
    """브리지 Worker 의 /4ai/health(공개 · KV 읽기 몇 건) — 오늘 LLM 수(llm) · 피클 받기(pickle_ack)."""
    if not br.url:
        return None
    try:
        out = _get_public(f"{br.url}/4ai/health")
        return out if isinstance(out, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _get_llm(br, health=None):
    """브리지 Worker 의 오늘 LLM 수 — 허브 장부와 대조한다."""
    out = health if health is not None else _get_health(br)
    return out.get("llm") if isinstance(out, dict) and isinstance(out.get("llm"), dict) else None


def _pickle_ack(store, health, node: str):
    """피클이 MCP ack_pickle_inbox 로 받았다고 한 순번(/4ai/health pickle_ack[node])까지 인수인계 큐에서 지운다."""
    try:
        from four_ai_hub import handoff as HO
        seq = ((health or {}).get("pickle_ack") or {}).get(node)
        if isinstance(seq, int) and not isinstance(seq, bool) and seq > 0:
            return HO.ack(store.root, seq)
    except Exception:  # noqa: BLE001 - 받기 실패는 다음 회차가 다시 한다
        pass
    return None


def _reap(store, node: str) -> dict:
    """1·2호기 회차마다 /proc 을 한 번 훑어 부모 잃은 브라우저 · 멈춘 일회성 명령을 끈다(four_ai_hub.reaper)."""
    try:
        from four_ai_hub import reaper as RP
        return RP.reap(store.root, node=node)
    except Exception as exc:  # noqa: BLE001 - 수거 실패가 회차를 막지 않는다
        return {"action": "error", "error": type(exc).__name__}


def _cpu_ticks():
    try:
        from four_ai_hub import heal as H
        return H.cpu_ticks()
    except Exception:  # noqa: BLE001
        return None


def _steal(store, ticks0, node: str):
    """회차 동안 하이퍼바이저가 가져간 CPU 몫(steal)이 크면 느림 모드(four_ai_hub.heal.on_steal)."""
    try:
        from four_ai_hub import heal as H
        return H.on_steal(store.root, ticks0, H.cpu_ticks(), node=node)
    except Exception:  # noqa: BLE001
        return None


def _gemini_watch(store, node: str = "h1") -> dict:
    """1호기 회차마다 상주 gemini_worker 를 본다 — 죽었거나 · 멈췄거나 · 옛 코드면 다시 띄운다(four_ai_hub.gemini_watch).

    다시 띄웠으면 자가 치유 이력(worker_dead · worker_hung · worker_stale)에 남긴다.
    """
    try:
        from four_ai_hub import gemini_watch as W
        out = W.ensure(store.root, HERE)
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}
    try:
        from four_ai_hub import heal as H
        H.from_watch(store.root, out, node=node)
    except Exception:  # noqa: BLE001
        pass
    return out


def _relay_watch(store, node: str = "h1") -> dict:
    """회차마다 상주 relay_worker(원격 브라우저 · 캐글 · 공용 기억 메모 중계)를 본다(four_ai_hub.relay.ensure).

    다시 띄웠으면 자가 치유 이력에 relay 로 남긴다. Chromium 이 없으면 하루 한 번까지 설치를 띄운다.
    """
    try:
        from four_ai_hub import relay as R
        out = R.ensure(store.root, HERE, node=node)
    except Exception as exc:  # noqa: BLE001
        return {"action": "error", "error": type(exc).__name__}
    try:  # 원격 브라우저 6시간 · 캐글 24시간마다 스스로 한 번 — hub.relay.selftest
        test = R.selftest(store.root)
        if test.get("action") not in ("disabled", "none"):
            out["selftest"] = test
    except Exception as exc:  # noqa: BLE001
        out["selftest"] = {"action": "error", "error": type(exc).__name__}
    try:
        from four_ai_hub import heal as H
        if out.get("action") in ("restarted", "start_failed"):
            H.on_worker_restart(store.root, str(out.get("verdict") or "dead"), ok=out["action"] == "restarted",
                                detail=f"relay {out.get('stopped') or ''}".strip(), node=node)
    except Exception:  # noqa: BLE001
        pass
    return out


def _get_kv_error(br):
    """Worker /health 의 kv_last_error(KV 무료 쓰기 한도 소진 등) — 읽기 전용, KV 를 읽지도 않는다."""
    if not br.url:
        return None
    try:
        out = _get_public(f"{br.url}/health")
        return out.get("kv_last_error") if isinstance(out, dict) and isinstance(out.get("kv_last_error"), dict) else None
    except Exception:  # noqa: BLE001
        return None


def _doctor(store, br, node: str, state=None, status=None, publish=None) -> dict:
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
        health = _get_health(br)
        if node != "h1":
            _pickle_ack(store, health, node)  # 2호기는 회차가 없으니 의사(30분)가 받기를 챙긴다
        return D.run(store, node=node, state=state, status=status,
                     turn_timeout_s=service.turn_timeout_s() or 1800.0, llm=_get_llm(br, health),
                     kv=_get_kv_error(br), publish=publish)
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
    os.environ.setdefault("FOURAI_NODE", "h2")
    auto = _selfupdate(store)  # Worker 읽기가 실패해도 설치본 갱신은 한다
    relay = _relay_watch(store, os.environ.get("FOURAI_NODE") or "h2")  # 2호기도 중계를 맡는다(두 호기 중 여유 있는 쪽)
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
                      "relay_watch": relay.get("action"), "selfupdate": auto.get("action")}, ensure_ascii=False))
    return 0


def cmd_hourly(args) -> int:
    """정각 원탁(매시 00분 크론) — 병렬 수집 · 검증 · 한도 몫 · 넘기기 · 공용 기억 · 적용. LLM 호출 0(four_ai_hub.hourly)."""
    from four_ai_hub import hourly as H
    from four_ai_hub import selfupdate as SU
    from four_ai_hub import usage as U
    from four_ai_hub.bridge import _request
    store = HubStore(root_dir(args))
    br = B.Bridge(store)
    node = "h2" if args.standby else "h1"
    os.environ.setdefault("FOURAI_NODE", node)
    url, token = br.url, br.token
    out = H.run(
        store.root, node=node, standby=args.standby,
        read_remote=(lambda: _get_public(f"{url}/4ai/state")) if url else None,
        read_board=(lambda: _get_public(f"{url}/4ai/board")) if url else None,
        read_status=(lambda: _get_status(br)) if url else None,
        read_usage=lambda: U.snapshot(store, node=node),
        post_board=(lambda body: _request("POST", f"{url}/4ai/board", token, body, timeout=10)) if url and token else None,
        post_note=(lambda body: _request("POST", f"{url}/memory/note", token, body, timeout=15)) if url and token else None,
        apply=lambda: _selfupdate(store),
        deploy_info=lambda: SU.build_info(HERE))
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(json.dumps({k: out.get(k) for k in ("action", "why", "line", "routed", "memory_shared", "applied", "said")},
                         ensure_ascii=False))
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
    if out.get("action") in ("updated", "rejected", "rolled_back"):
        try:  # 배포 결과도 피클 인수인계 큐에 — 피클이 쉬는 동안 무엇이 깔렸는지 · 왜 거절됐는지
            from four_ai_hub import handoff as HO
            build = SU.build_id(source) or "?"
            HO.push(root_dir(args), "deploy", f"deploy:{out['action']}:{build}",
                    f"selfupdate {out['action']} build {build} ({len(out.get('changed') or [])} files)",
                    level="info" if out["action"] == "updated" else "warn")
        except Exception:  # noqa: BLE001
            pass
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


def cmd_inbox(args) -> int:
    """피클 인수인계 큐 — 안 받은 항목 전부(오래된 순). --ack SEQ 면 그 순번까지 받은 것으로 지운다."""
    from four_ai_hub import handoff as HO
    root = root_dir(args)
    if args.ack:
        print(json.dumps({"acked": HO.ack(root, args.ack), "upto": args.ack}))
        return 0
    data = HO.listing(root)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return 0
    print(f"피클 인수인계 큐 {data['path']} · 안 받은 {len(data['items'])} · 받은 순번 {data['acked']} · 덜어낸 {data['dropped']}")
    for it in data["items"]:
        n = f" ×{it.get('n')}" if int(it.get("n") or 1) > 1 else ""
        print(f"  #{it['seq']} {it.get('at')} {it.get('level'):8} {it.get('kind'):7} {it.get('text')}{n}")
    return 0


def cmd_heal(args) -> int:
    """자가 치유 — 지난 24시간 무늬별 수 · 되풀이 · 켜진 깃발 · 마지막 5건."""
    from four_ai_hub import heal as H
    print(json.dumps(H.public(root_dir(args)) or {}, ensure_ascii=False, indent=1))
    return 0


def cmd_usage(args) -> int:
    """모든 AI · 서버 사용량 한 장(four_ai_hub/usage.py). --json 이면 JSON, --cf-check 면 Cloudflare 분석을 지금 묻는다."""
    from four_ai_hub import usage as U
    store = HubStore(root_dir(args))
    if args.cf_check:
        from adapters.base import load_keys
        cf = U.cf_usage(store.root, __import__("time").time(), load_keys(), force=True)
        print(json.dumps(cf if cf is not None else {"error": "cf_not_configured"}, ensure_ascii=False, indent=1))
        return 0 if cf and not cf.get("error") else 1
    snap = U.snapshot(store, node=os.environ.get("FOURAI_NODE", ""))
    print(json.dumps(snap, ensure_ascii=False, indent=1) if args.json else U.render_text(snap), end="" if not args.json else "\n")
    return 0


def cmd_copilot(args) -> int:
    """claude 칸 대체 경로(Copilot CLI) — 상태. --check 면 실제로 한 번 불러 설치를 확인한다(요청 1회)."""
    from adapters import copilot_adapter
    ad = copilot_adapter.CopilotAdapter()
    out = {"why_not": ad.why_not(), "public": ad.public()}
    if args.check:
        out["check"] = ad.check()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if not args.check or out["check"].get("ok") else 1


def cmd_relay(args) -> int:
    """중계(원격 브라우저 · 캐글 · 메모) — 상주 워커 상태와 지키미 판정. --ensure 면 판정대로 띄운다."""
    from four_ai_hub import relay as R
    root = root_dir(args)
    out = {"public": R.public(root), "check": R.check(root, HERE)}
    if args.ensure:
        out["ensure"] = R.ensure(root, HERE, node=os.environ.get("FOURAI_NODE") or args.node)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_browse(args) -> int:
    """페이지 하나를 글만 읽는다 — 첫 줄 JSON(via · 상태), 다음은 본문(find 로 일치 줄만 · --chars 로 길이).

    Claude Code 세션도 이것으로 웹을 읽는다(웹 도구보다 글자 수가 적다). 이 호기에 render 가 없어 JS 페이지를 다 못 읽었고
    슬롯(FOURAI_BOARD_TOKEN) · 오라클 토큰이 있으면 Worker MCP browse 로 넘긴다(--remote 면 처음부터).
    """
    from four_ai_hub import board as BD
    from four_ai_hub import browse as BR
    find = args.find if isinstance(getattr(args, "find", None), str) else ""
    links = getattr(args, "links", False) is True
    remote = getattr(args, "remote", False) is True
    chars = args.chars if isinstance(args.chars, int) else 1500
    res = None
    if not remote:
        res = BR.run_browse({"url": args.url, "mode": args.mode})
    if remote or BR.needs_remote(res):
        bridge, token, _who = BD.cli_target()
        if token:
            ok, text = BR.remote_browse(bridge, token, {"url": args.url, "mode": args.mode, "find": find,
                                                        "max_chars": chars, "links": links})
            if ok or remote:
                print(json.dumps({"ok": ok, "via": "remote"}, ensure_ascii=False))
                print(text)
                return 0 if ok else 1
        elif remote:
            print(json.dumps({"ok": False, "error": "no_token", "hint": "FOURAI_BOARD_TOKEN(슬롯 토큰) 또는 ~/.4ai-keys.env"}, ensure_ascii=False))
            return 2
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res.get("ok") else 1
    out = BR.filter_result(res, find, chars, links)
    head = {k: out.get(k) for k in ("ok", "status", "via", "peak_mb", "fallback", "title", "final_url", "error", "note", "ms")}
    if find:
        head["find"] = out["find_matched"]
    if out["cut"]:
        head["cut"] = f"{chars}/{len(BR.find_lines(res.get('text') or '', find)[0]) if find else out['total_chars']}"
    print(json.dumps(head, ensure_ascii=False))
    print(out["text"] or ("(일치하는 줄 없음)" if find else ""))
    for t, h in out.get("links") or []:
        print(f"- {t} → {h}")
    return 0 if res.get("ok") else 1


def cmd_board(args) -> int:
    """협업 판(Worker /4ai/board) — 읽기(기본 마크다운) · status · add · update.

    쓰기 토큰: FOURAI_BOARD_TOKEN(슬롯 토큰 — 그 AI 이름으로) 또는 ~/.4ai-keys.env 의 FOURAI_ORACLE_TOKEN(허브 · --as 로 대신).
    """
    from four_ai_hub import board as BD
    url, token, who = BD.cli_target()
    if args.action in (None, "show"):
        code, text = BD.cli_read(url, "json" if args.json else "md")
        print(text)
        return 0 if code == 200 else 1
    if not token:
        print(json.dumps({"ok": False, "error": "no_token",
                          "hint": "FOURAI_BOARD_TOKEN(슬롯 토큰) 또는 ~/.4ai-keys.env FOURAI_ORACLE_TOKEN"}, ensure_ascii=False))
        return 2
    if args.action == "status":
        args.doing = args.doing or args.text
    elif args.action == "add":
        args.title = args.title or args.text
    elif args.action == "update":
        args.id = args.id or args.text
    code, data, err = BD.cli_post(url, token, BD.cli_body(args.action, args))
    out = data if isinstance(data, dict) else {"ok": False, "error": err or f"http_{code}"}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if code == 200 and out.get("ok") else 1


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
    s = sub.add_parser("inbox"); s.add_argument("--ack", type=int, default=0); s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_inbox)
    s = sub.add_parser("heal"); s.set_defaults(fn=cmd_heal)
    s = sub.add_parser("copilot"); s.add_argument("--check", action="store_true"); s.set_defaults(fn=cmd_copilot)
    s = sub.add_parser("usage"); s.add_argument("--json", action="store_true"); s.add_argument("--cf-check", action="store_true")
    s.set_defaults(fn=cmd_usage)
    s = sub.add_parser("relay"); s.add_argument("--ensure", action="store_true")
    s.add_argument("--node", default="h1"); s.set_defaults(fn=cmd_relay)
    s = sub.add_parser("browse"); s.add_argument("url"); s.add_argument("--mode", default="auto",
                                                                        choices=["auto", "fetch", "render"])
    s.add_argument("--json", action="store_true"); s.add_argument("--chars", "--max-chars", type=int, default=1500)
    s.add_argument("--find", default="", help="이 낱말이 든 줄(앞뒤 한 줄)만 — 공백 · 쉼표 · | 로 OR")
    s.add_argument("--links", action="store_true", help="링크도(find 가 있으면 일치하는 것만)")
    s.add_argument("--remote", action="store_true", help="처음부터 Worker MCP browse(오라클)로 — 슬롯 · 오라클 토큰 필요")
    s.set_defaults(fn=cmd_browse)
    s = sub.add_parser("board", help="협업 판 읽기 · 쓰기(서버 · 모든 AI · 할 일)")
    s.add_argument("action", nargs="?", choices=["show", "status", "add", "update"], default="show")
    s.add_argument("text", nargs="?", default="", help="status: 하는 일 · add: 제목 · update: 번호(T3)")
    s.add_argument("--json", action="store_true"); s.add_argument("--doing", default=None); s.add_argument("--state", default=None)
    s.add_argument("--title", default=None); s.add_argument("--detail", default=None); s.add_argument("--kind", default=None, choices=["task", "ask"])
    s.add_argument("--owner", default=None); s.add_argument("--id", default=None); s.add_argument("--note", default=None)
    s.add_argument("--as", dest="as_", default=None, choices=["chatgpt", "claude", "gemini", "pickle"])
    s.set_defaults(fn=cmd_board)
    s = sub.add_parser("hourly", help="정각 원탁 — 매시 00분 크론(LLM 호출 0)"); s.add_argument("--standby", action="store_true")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_hourly)
    s = sub.add_parser("doctor"); s.add_argument("--node", default="h1", choices=["h1", "h2", "other"]); s.set_defaults(fn=cmd_doctor)
    s = sub.add_parser("selfupdate"); s.add_argument("--source", default=""); s.add_argument("--dry-run", action="store_true")
    s.add_argument("--target", default=""); s.add_argument("--restart-serve", action="store_true")
    s.set_defaults(fn=cmd_selfupdate)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
