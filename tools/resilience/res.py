# -*- coding: utf-8 -*-
"""명령줄 — 사람·AI·크론이 같은 규칙으로 부른다. 출력은 JSON 한 덩어리.

  python3 tools/resilience/res.py status [--health '{"h1":120,"h2":90,"worker":30,"neon":60,"github":10}']
  python3 tools/resilience/res.py baton acquire --agent pickle [--ttl 3600]
  python3 tools/resilience/res.py baton renew --agent pickle --term 3
  python3 tools/resilience/res.py quota use gemini_flash_lite
  python3 tools/resilience/res.py plan --health '{"h1":false,"h2":true,"worker":true,"neon":false,"github":true}'
  python3 tools/resilience/res.py sync --to /path/other.db

저장소 위치: --db 또는 RESILIENCE_DB, 없으면 ~/.resilience/state.db
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from resilience import baton as B  # noqa: E402
from resilience import failover as F  # noqa: E402
from resilience import outbox as O  # noqa: E402
from resilience import quota as Q  # noqa: E402
from resilience import tasks as T  # noqa: E402
from resilience.store import connect  # noqa: E402


def _health(raw: str | None) -> dict | None:
    if not raw:
        return None
    data = json.loads(raw)
    if any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in data.values()):
        return F.up_from_ages(data)  # 숫자면 '마지막 소식 뒤 경과 초'
    return {k: bool(v) for k, v in data.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="res.py")
    ap.add_argument("--db", default=os.environ.get("RESILIENCE_DB") or str(Path.home() / ".resilience" / "state.db"))
    ap.add_argument("--quotas", default=str(HERE / "quotas.json"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status")
    s.add_argument("--health")

    b = sub.add_parser("baton")
    b.add_argument("action", choices=["acquire", "renew", "release", "show"])
    b.add_argument("--agent", default="")
    b.add_argument("--term", type=int, default=0)
    b.add_argument("--ttl", type=float, default=3600)

    q = sub.add_parser("quota")
    q.add_argument("action", choices=["use", "room"])
    q.add_argument("resource")
    q.add_argument("--amount", type=float, default=1)

    p = sub.add_parser("plan")
    p.add_argument("--health", required=True)

    y = sub.add_parser("sync")
    y.add_argument("--to", required=True)

    args = ap.parse_args(argv)

    if args.cmd == "plan":
        print(json.dumps(F.plan(_health(args.health)), ensure_ascii=False))
        return 0

    Path(args.db).expanduser().parent.mkdir(parents=True, exist_ok=True)
    conn = connect(Path(args.db).expanduser())
    limits = Q.load_limits(args.quotas)

    if args.cmd == "status":
        cur = B.current(conn)
        out = {"baton": asdict(cur) if cur else None, "tasks": T.counts(conn),
               "quota": Q.status(conn, limits), "outbox_pending": len(O.pending(conn))}
        health = _health(args.health)
        if health is not None:
            out["plan"] = F.plan(health)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if args.cmd == "baton":
        if args.action == "show":
            cur = B.current(conn)
            print(json.dumps(asdict(cur) if cur else None, ensure_ascii=False))
            return 0
        if not args.agent:
            ap.error("--agent 가 필요하다")
        if args.action == "acquire":
            got = B.acquire(conn, args.agent, ttl_s=args.ttl)
            print(json.dumps({"ok": got is not None, "baton": asdict(got) if got else asdict(B.current(conn))},
                             ensure_ascii=False))
            return 0 if got else 3
        ok = (B.renew(conn, args.agent, args.term, ttl_s=args.ttl) if args.action == "renew"
              else B.release(conn, args.agent, args.term))
        print(json.dumps({"ok": ok}, ensure_ascii=False))
        return 0 if ok else 3

    if args.cmd == "quota":
        if args.resource not in limits:
            ap.error(f"모르는 자원: {args.resource}")
        if args.action == "room":
            ok = Q.room(conn, limits, args.resource, args.amount)
            print(json.dumps({"ok": ok}, ensure_ascii=False))
        else:
            ok, info = Q.use(conn, limits, args.resource, args.amount)
            print(json.dumps({"ok": ok, **info}, ensure_ascii=False))
        return 0 if ok else 3

    if args.cmd == "sync":
        dst = connect(Path(args.to).expanduser())
        print(json.dumps({"moved": O.sync(conn, dst)}, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
