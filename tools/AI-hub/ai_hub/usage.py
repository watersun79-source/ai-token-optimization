# -*- coding: utf-8 -*-
"""모든 AI · 서버 사용량 한 장 — 무료 한도 대비 얼마나 썼나(2026-12-09 사용자 지시: "모든 ai 서버 등등 사용량 체크").

무엇을
  ai      한도 장부(tools/resilience/quotas.json)의 모든 자원 — 쓴 양 · 한도 · % · 창 · 초기화 시각.
          아무도 세지 않는 자원은 tracked:false 로 싣고 숫자를 지어내지 않는다(예: GitHub Models · 캐글 GPU).
          · copilot_claude: claude 칸 대체 경로(adapters/copilot_adapter) 의 이 달 수를 장부에 맞춘다(켰을 때만).
          · cf_*: Cloudflare 계정 분석(GraphQL, 읽기 전용 토큰)을 1시간에 한 번 — 키가 있을 때만.
          · neon_cu_hours: NEON_DATABASE_URL 이 있을 때만(지휘 임대, ai_hub/lease).
  server  이 호기 — 메모리 · 스왑 · 디스크 · load1 · CPU steal(앞 회차부터) · 가동 일수 · 허브 프로세스 RSS.

어디로
  `usage.json`(허브 루트)과 게시 상태의 맨 위 `usage`. 상태 지문(bridge.VOLATILE_FIELDS)에서는 빼서 숫자만
  바뀌었다고 다시 올리지 않는다 — 다른 내용이 바뀌거나 30분 심장 박동 때 함께 실려 간다(KV 쓰기 0 추가).
  Worker 는 /usage · MCP get_usage · 상태판 · /4ai/brief 의 usage_hot 으로 모든 AI 앱 · 사람에게 보인다.

비밀값 · 개인정보
  토큰 · 계정 ID 는 싣지 않는다. 오류는 낱말만(cf_http_403 등). 실패해도 회차를 막지 않는다(fail-open).

키(선택)
  CF_ANALYTICS_TOKEN=…   Cloudflare API 토큰 — 권한은 Account Analytics: Read 하나(비밀값)
  CF_ACCOUNT_ID=…        Cloudflare 계정 ID
  끄기: FOURAI_USAGE=0
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .schema import KST

USAGE_FILE = "usage.json"
SAMPLE_FILE = "usage-sample.json"
CF_FILE = "cf-usage.json"
CF_EVERY_S = 3600
CF_STALE_S = 3 * 3600
# 날이 바뀐 직후(UTC 00:00)에 잰 0 은 아직 쌓이기 전의 값이다 — 한 시간 동안 0 을 붙들면
# 실제로는 한도를 넘겨 가며 쓰고 있어도 0/90000 으로 보인다(2026-12-17 KV 읽기 10만 초과 장애).
CF_EARLY_S = 600          # 이 시각 전에 잰 표본은 '첫 표본'
CF_EARLY_RECHECK_S = 600  # 첫 표본을 믿는 시간은 10분까지
CF_GQL = "https://api.cloudflare.com/client/v4/graphql"
HOT_PCT = 70
PROCS = (("relay_worker", "relay_worker.py"), ("gemini_worker", "gemini_worker.py"),
         ("chromium", "chrom"), ("lightpanda", "lightpanda"),
         ("copilot", "copilot"), ("hub_round", "ai_hub_cli.py"))
_OFF = ("0", "false", "no", "off")

# 자원 → (누구 몫, 사람이 읽는 이름). quotas.json 에 새 자원이 생기면 이름 없이도 실린다.
LABELS = {
    "workers_ai_gpt_oss": ("chatgpt", "ChatGPT 칸 · Workers AI gpt-oss 브리지"),
    "gemini_flash": ("gemini", "Gemini Flash 무료 키"),
    "gemini_flash_lite": ("gemini", "Gemini Flash-Lite 무료 키"),
    "claude_routine_runs": ("claude", "Claude 예약 작업 Fire(구독)"),
    "copilot_claude": ("claude", "Copilot CLI(claude 칸 대체)"),
    "github_models_high": ("github", "GitHub Models 상위 등급"),
    "github_models_low": ("github", "GitHub Models 하위 등급"),
    "cf_requests": ("cloudflare", "Workers 요청"),
    "cf_kv_reads": ("cloudflare", "KV 읽기"),
    "cf_kv_writes": ("cloudflare", "KV 쓰기"),
    "neon_cu_hours": ("neon", "Neon CU-시간"),
    "kaggle_gpu_hours": ("kaggle", "Kaggle GPU 시간"),
}
ALWAYS_TRACKED = ("workers_ai_gpt_oss", "gemini_flash", "gemini_flash_lite", "claude_routine_runs")


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_USAGE", "1")).strip().lower() not in _OFF


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _keys(keys_path=None) -> dict:
    try:
        hub_dir = Path(__file__).resolve().parents[1]
        if str(hub_dir) not in sys.path:
            sys.path.insert(0, str(hub_dir))
        from adapters import base
        return base.load_keys(keys_path)
    except Exception:  # noqa: BLE001
        return {}


def _configured(keys: dict, name: str) -> bool:
    v = str(keys.get(name) or "").strip()
    return bool(v) and not v.startswith("(없음")


def _minute(t: float) -> str:
    return datetime.fromtimestamp(t, KST).isoformat(timespec="minutes")


def _kst(iso) -> str:
    """장부의 UTC 초기화 시각 → 한국시간(분 단위). 못 읽으면 빈 칸."""
    try:
        return datetime.fromisoformat(str(iso)).astimezone(KST).isoformat(timespec="minutes")
    except (TypeError, ValueError):
        return ""


# ── 서버 ────────────────────────────────────────────────────────────────
def _meminfo(path: str) -> dict[str, int]:
    out = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                name, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    out[name.strip()] = int(parts[0])  # kB
    except OSError:
        pass
    return out


def _pct(part: float, whole: float) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


def _procs_rss(proc_root: str) -> dict[str, int]:
    """허브가 띄운 프로세스별 RSS 합(MB) — 이름이 cmdline 에 들어 있는 것만."""
    out: dict[str, int] = {}
    try:
        pids = [p for p in os.listdir(proc_root) if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        try:
            cmd = Path(proc_root, pid, "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            if not cmd:
                continue
            name = next((n for n, needle in PROCS if needle in cmd), None)
            if not name:
                continue
            rss = 0
            for line in Path(proc_root, pid, "status").read_text(encoding="utf-8").splitlines():
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1])
                    break
            out[name] = out.get(name, 0) + rss
        except (OSError, ValueError, IndexError):
            continue
    return {k: round(v / 1024) for k, v in sorted(out.items())}


def server(root, now: float, environ=None) -> dict:
    env = os.environ if environ is None else environ
    out: dict = {}
    mem = _meminfo(env.get("FOURAI_MEMINFO") or "/proc/meminfo")
    total, avail = mem.get("MemTotal"), mem.get("MemAvailable")
    if total and avail is not None:
        out["mem_total_mb"] = round(total / 1024)
        out["mem_avail_mb"] = round(avail / 1024)
        out["mem_pct"] = _pct(total - avail, total)
    stotal, sfree = mem.get("SwapTotal"), mem.get("SwapFree")
    if stotal:
        out["swap_pct"] = _pct(stotal - (sfree or 0), stotal)
    try:
        du = shutil.disk_usage(Path(root).expanduser())
        out["disk_pct"] = _pct(du.used, du.total)
        out["disk_free_gb"] = round(du.free / 1e9, 1)
    except OSError:
        pass
    try:
        out["load1"] = round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):
        pass
    try:
        up = float(Path(env.get("FOURAI_UPTIME") or "/proc/uptime").read_text().split()[0])
        out["uptime_d"] = round(up / 86400, 1)
    except (OSError, ValueError, IndexError):
        pass
    # CPU steal — 앞 표본(usage-sample.json, 보통 앞 회차)부터 지금까지
    try:
        from . import heal as H
        ticks = H.cpu_ticks()
        sample_path = Path(root) / SAMPLE_FILE
        prev_doc = _read_json(sample_path)
        prev = prev_doc.get("ticks")
        doc = {"at": now}
        if ticks:
            if isinstance(prev, list) and len(prev) == 2:
                ds, dt = ticks[0] - prev[0], ticks[1] - prev[1]
                if dt > 0 and ds >= 0:
                    out["steal_pct"] = round(100.0 * ds / dt, 1)
            doc["ticks"] = list(ticks)
        # 누가 CPU 를 먹나(2026-12-12 steal 재발) — 앞 표본부터 comm 이름별 CPU % 상위 5 · 부모 잃은 수거 후보 수.
        # comm 은 실행 파일 이름뿐(인자 없음)이라 개인정보가 실리지 않는다.
        from . import reaper as RP
        procs = RP.snapshot(env.get("FOURAI_PROC_ROOT") or "/proc")
        if procs:
            prev_at = prev_doc.get("at")
            if isinstance(prev_at, (int, float)) and isinstance(prev_doc.get("cpu"), dict):
                top = RP.top_cpu(prev_doc["cpu"], procs, float(now) - float(prev_at))
                if top:
                    out["procs_cpu"] = top
            out["orphans"] = len(RP.find_orphans(procs))
            doc["cpu"] = RP.cpu_sample(procs)
        if ticks or procs:
            _write_json(sample_path, doc)
    except Exception:  # noqa: BLE001
        pass
    procs = _procs_rss(env.get("FOURAI_PROC_ROOT") or "/proc")
    if procs:
        out["procs_mb"] = procs
    return out


# ── Cloudflare 계정 분석(선택) ────────────────────────────────────────
CF_QUERY = """query Usage($acct: String!, $start: Time!, $end: Time!, $day: Date!) {
  viewer { accounts(filter: {accountTag: $acct}) {
    workersInvocationsAdaptive(limit: 10000, filter: {datetime_geq: $start, datetime_lt: $end}) { sum { requests } }
    kvOperationsAdaptiveGroups(limit: 100, filter: {date_geq: $day, date_leq: $day}) {
      sum { requests } dimensions { actionType } }
  } }
}"""


def _post_gql(token: str, body: dict, timeout: int = 20) -> tuple[int, dict | None, str]:
    req = urllib.request.Request(CF_GQL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {token}", "content-type": "application/json", "User-Agent": "pickle-AI-hub/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read(500_000).decode("utf-8", "replace")), ""
    except urllib.error.HTTPError as exc:
        return exc.code, None, f"cf_http_{exc.code}"
    except Exception as exc:  # noqa: BLE001
        return 0, None, "cf_" + type(exc).__name__


def parse_cf(data: dict | None) -> tuple[dict | None, str]:
    """GraphQL 답 → ({requests, kv:{read,write,delete,list}}, 오류 낱말)."""
    if not isinstance(data, dict):
        return None, "cf_no_json"
    if data.get("errors"):
        return None, "cf_graphql"
    try:
        acct = data["data"]["viewer"]["accounts"][0]
    except (KeyError, IndexError, TypeError):
        return None, "cf_shape"
    requests = 0
    for row in acct.get("workersInvocationsAdaptive") or []:
        requests += int(((row or {}).get("sum") or {}).get("requests") or 0)
    kv = {"read": 0, "write": 0, "delete": 0, "list": 0}
    for row in acct.get("kvOperationsAdaptiveGroups") or []:
        kind = str(((row or {}).get("dimensions") or {}).get("actionType") or "").lower()
        if kind in kv:
            kv[kind] += int(((row or {}).get("sum") or {}).get("requests") or 0)
    return {"requests": requests, "kv": kv}, ""


def cf_usage(root, now: float, keys: dict, post=_post_gql, force: bool = False) -> dict | None:
    """오늘(UTC) Cloudflare 계정 사용량 — 1시간에 한 번만 묻고 cf-usage.json 에 둔다. 키가 없으면 None."""
    if not (_configured(keys, "CF_ANALYTICS_TOKEN") and _configured(keys, "CF_ACCOUNT_ID")):
        return None
    path = Path(root) / CF_FILE
    cached = _read_json(path)
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    at = cached.get("checked_at")
    start = datetime.fromisoformat(day + "T00:00:00+00:00")
    early = isinstance(at, (int, float)) and 0 <= at - start.timestamp() < CF_EARLY_S and not (
        cached.get("requests") or any((cached.get("kv") or {}).values()))
    if (not force and cached.get("day") == day and isinstance(at, (int, float))
            and 0 <= now - at < (CF_EARLY_RECHECK_S if early else CF_EVERY_S)):
        return cached
    body = {"query": CF_QUERY, "variables": {
        "acct": keys["CF_ACCOUNT_ID"].strip(), "day": day,
        "start": start.isoformat().replace("+00:00", "Z"),
        "end": (start + timedelta(days=1)).isoformat().replace("+00:00", "Z")}}
    status, data, err = post(keys["CF_ANALYTICS_TOKEN"].strip(), body)
    parsed, perr = parse_cf(data) if status == 200 else (None, err or f"cf_http_{status}")
    if parsed is None:
        keep = {k: cached[k] for k in ("day", "requests", "kv", "at") if k in cached and cached.get("day") == day}
        out = {**keep, "day": day, "checked_at": now, "error": perr}
    else:
        out = {"day": day, "checked_at": now, "at": now, **parsed, "error": ""}
    _write_json(path, out)
    return out


# ── AI · 서비스 한도 ──────────────────────────────────────────────────
def _tracked(name: str, keys: dict, cf: dict | None, now: float, copilot_on: bool) -> bool:
    if name in ALWAYS_TRACKED:
        return True
    if name == "copilot_claude":
        return copilot_on
    if name.startswith("cf_"):
        return bool(cf and cf.get("at") and now - float(cf["at"]) < CF_STALE_S)
    if name == "neon_cu_hours":
        return _configured(keys, "NEON_DATABASE_URL")
    return False


def _why(name: str, keys: dict, cf: dict | None) -> str:
    """세지 못하는 까닭 한 마디 — 상태판 · 브리핑이 '0' 으로 읽지 않고 무엇을 하면 되는지 알게(비밀값 없음)."""
    if name == "copilot_claude":
        return "Copilot 안 켬"
    if name.startswith("cf_"):
        if not (_configured(keys, "CF_ANALYTICS_TOKEN") and _configured(keys, "CF_ACCOUNT_ID")):
            return "분석 토큰 없음(USER_STEPS ⑧)"
        err = str((cf or {}).get("error") or "")[:24]
        return f"분석 오류 {err}" if err else "분석 3시간 넘게 못 받음"
    if name == "neon_cu_hours":
        return "Neon 안 씀"
    if name.startswith("github_models"):
        return "허브가 안 씀"
    if name == "kaggle_gpu_hours":
        return "캐글 API 가 남은 시간을 안 줌"
    return "세는 곳 없음"


def ai(root, repo, now: float, keys: dict, cf: dict | None = None) -> list[dict]:
    from . import ledger as L
    led = L.open_ledger(root, repo)
    if led is None:
        return []
    copilot_on = False
    try:
        hub_dir = Path(__file__).resolve().parents[1]
        if str(hub_dir) not in sys.path:
            sys.path.insert(0, str(hub_dir))
        from adapters import copilot_adapter
        pub = copilot_adapter.CopilotAdapter().public()
        if pub:
            copilot_on = True
            led.set_used("copilot_claude", int(pub.get("month_used") or 0), now=now)
    except Exception:  # noqa: BLE001
        pass
    if cf and cf.get("at") and now - float(cf["at"]) < CF_STALE_S:
        kv = cf.get("kv") or {}
        for res, val in (("cf_requests", cf.get("requests")), ("cf_kv_reads", kv.get("read")),
                         ("cf_kv_writes", kv.get("write"))):
            if isinstance(val, int):
                led.set_used(res, val, now=now)
    try:
        rows = led.Q.status(led.conn, led.limits, now=now)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for row in rows:
        name = row["resource"]
        who, label = LABELS.get(name, ("other", name))
        item = {"id": name, "who": who, "label": label, "window": row.get("window"),
                "resets_at": _kst(row.get("resets_at")), "tracked": _tracked(name, keys, cf, now, copilot_on)}
        limit = float(row.get("limit") or 0)
        item["limit"] = int(limit) if limit == int(limit) else limit
        if item["tracked"]:
            used = float(row.get("used") or 0)
            item["used"] = int(used) if used == int(used) else round(used, 2)
            item["pct"] = round(100.0 * used / limit) if limit else None
            item["state"] = row.get("state")
            if row.get("cooling_s"):
                item["state"] = "resting"
        else:
            item["why"] = _why(name, keys, cf)
        out.append(item)
    order = {"chatgpt": 0, "gemini": 1, "claude": 2, "cloudflare": 3, "github": 4, "neon": 5, "kaggle": 6}
    out.sort(key=lambda i: (not i["tracked"], order.get(i["who"], 9), i["id"]))
    return out


def hot(items: list[dict], server_info: dict | None = None, limit: int = 4) -> list[str]:
    """70% 넘은 것 — 높은 것부터 짧은 줄로(브리핑 · Slack 용)."""
    rows = [(i["pct"], f"{i['id']} {i['used']}/{i['limit']} ({i['pct']}%)")
            for i in items if i.get("tracked") and isinstance(i.get("pct"), (int, float)) and i["pct"] >= HOT_PCT]
    s = server_info or {}
    for key, name in (("mem_pct", "mem"), ("disk_pct", "disk"), ("swap_pct", "swap")):
        v = s.get(key)
        if isinstance(v, (int, float)) and v >= 85:
            rows.append((v, f"{name} {round(v)}%"))
    return [text for _, text in sorted(rows, key=lambda r: -r[0])[:limit]]


def snapshot(store, now: float | None = None, keys_path=None, node: str = "", cf_post=_post_gql) -> dict | None:
    """한 장 — usage.json 에 쓰고 돌려준다. 꺼졌거나 실패하면 None."""
    if not enabled():
        return None
    t = time.time() if now is None else float(now)
    try:
        keys = _keys(keys_path)
        root = Path(store.root)
        cf = None
        try:
            cf = cf_usage(root, t, keys, post=cf_post)
        except Exception:  # noqa: BLE001
            cf = None
        items = ai(root, store.repo(), t, keys, cf)
        srv = server(root, t)
        out = {"at": _minute(t), "node": node or os.environ.get("FOURAI_NODE") or "", "ai": items, "server": srv,
               "hot": hot(items, srv)}
        if cf:
            out["cloudflare"] = {"day": cf.get("day"), "kv": cf.get("kv"), "requests": cf.get("requests"),
                                 **({"error": cf["error"]} if cf.get("error") else {})}
        _write_json(root / USAGE_FILE, out)
        return out
    except Exception:  # noqa: BLE001 - 사용량 때문에 회차가 멈추지 않게
        return None


def render_text(snap: dict | None) -> str:
    """사람이 터미널에서 읽는 표(ai_hub_cli.py usage)."""
    if not snap:
        return "사용량 없음(FOURAI_USAGE=0 이거나 장부 없음)\n"
    lines = [f"# 사용량 {snap.get('at', '')} {snap.get('node', '')}".rstrip()]
    for i in snap.get("ai") or []:
        if i.get("tracked"):
            lines.append(f"- {i['label']}: {i['used']}/{i['limit']} ({i.get('pct')}%) {i.get('state', '')}"
                         f" · {i['window']} · 초기화 {i['resets_at'][5:16].replace('T', ' ')}")
        else:
            why = f" · {i['why']}" if i.get("why") else ""
            lines.append(f"- {i['label']}: 미측정(한도 {i['limit']}, {i['window']}{why})")
    s = snap.get("server") or {}
    if s:
        parts = [(f"메모리 {{}}%" + (f" (여유 {s['mem_avail_mb']}MB)" if s.get("mem_avail_mb") is not None else ""), "mem_pct"),
                 ("스왑 {}%", "swap_pct"), ("디스크 {}%", "disk_pct"), ("load {}", "load1"),
                 ("steal {}%", "steal_pct"), ("가동 {}일", "uptime_d")]
        shown = [fmt.format(s[key]) for fmt, key in parts if s.get(key) is not None]
        if shown:
            lines.append("- 서버: " + " · ".join(shown))
        if s.get("procs_mb"):
            lines.append("- 프로세스(MB): " + ", ".join(f"{k} {v}" for k, v in s["procs_mb"].items()))
        if s.get("procs_cpu"):
            lines.append("- CPU 상위(%): " + ", ".join(f"{k} {v}" for k, v in s["procs_cpu"]))
        if s.get("orphans"):
            lines.append(f"- 고아 후보: {s['orphans']}")
    if snap.get("cloudflare", {}).get("error"):
        lines.append(f"- Cloudflare 분석 오류: {snap['cloudflare']['error']}")
    if snap.get("hot"):
        lines.append("- 70% 넘음: " + " · ".join(snap["hot"]))
    return "\n".join(lines) + "\n"
