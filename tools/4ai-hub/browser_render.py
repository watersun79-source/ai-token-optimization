# -*- coding: utf-8 -*-
"""헤드리스 브라우저로 페이지 하나를 열어 글 · 링크를 뽑는다 — four_ai_hub.browse.render_page 가 하위 프로세스로 띄운다.

stdin: {"url", "actions": [...], "max_text", "max_links", "engines": ["lightpanda", "chromium"], "lightpanda": 경로}
→ stdout 마지막 줄: 결과 JSON 한 줄(via: lightpanda | chromium).
Playwright 는 오라클 호기의 별도 venv(~/.4ai-browser, browser_install.sh)에만 있다 — 이 파일은 Playwright 없이도
import 된다(main 안에서만 부른다). 허브 시험은 엔진 고르기 규칙(fallback_reason · better · lightpanda_cmd)만 본다.

엔진
  lightpanda  Zig 로 새로 짠 CDP 브라우저(AGPL-3.0, 고치지 않은 공개 바이너리를 따로 띄워 쓴다). 2026-12-09 실측
              최고 메모리 25~102MB(Chromium 346~485MB) — 1GB 호기에 맞다. 아직 모든 웹 API 를 갖추지는 않았다.
  chromium    Playwright 의 headless shell. 무겁지만 거의 모든 페이지가 된다.
  Lightpanda 가 실패하거나(못 띄움 · 못 엶) 글이 비었고 시간이 남으면 Chromium 으로 다시 연다. 단 동작(클릭 · 입력)을
  하나라도 해 버렸으면 두 번 하지 않는다(보내기 같은 일이 두 번 될 수 있다).

끝나면 브라우저를 닫아 메모리를 돌려준다. 하위 요청마다 공인 주소인지 본다(사설망 · 메타데이터 차단).
Lightpanda 는 timeout 으로 감싸 띄운다 — 이 프로세스가 시한에 죽어도 고아로 남지 않는다.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from four_ai_hub.browse import url_ok  # noqa: E402

ARGS = ["--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions", "--mute-audio",
        "--renderer-process-limit=1", "--disable-background-networking", "--no-first-run",
        "--js-flags=--max-old-space-size=192"]
BLOCK_TYPES = {"image", "media", "font"}
ENGINES = ("lightpanda", "chromium")
DEADLINE_S = 40           # browse.RENDER_TIMEOUT_S(45) 안에 결과를 낸다
NAV_TIMEOUT_MS = 15000    # 응답이 와서 그리기 시작(commit)할 때까지
DCL_TIMEOUT_MS = 15000    # DOM 다 읽기(domcontentloaded) — 넘으면 읽힌 데까지만(partial)
IDLE_TIMEOUT_MS = 3000
ACTION_TIMEOUT_MS = 8000
LP_START_S = 5            # Lightpanda 가 포트를 열 때까지
LP_HTTP_TIMEOUT_MS = 12000
LP_MAX_RESPONSE = 20 * 1024 * 1024
FALLBACK_MIN_LEFT_S = 15  # 남은 시간이 이보다 적으면 Chromium 으로 다시 열지 않는다
EMPTY_TEXT = 40           # 이보다 짧은 글이면 "비었다"


def _oom_first() -> None:
    try:
        with open("/proc/self/oom_score_adj", "w") as fh:
            fh.write("1000")
    except OSError:
        pass


# ------------------------------------------------------------------ 고르기 규칙(시험 대상)

def fallback_reason(out: dict, acted: bool) -> str | None:
    """이 결과를 두고 다음 엔진으로 다시 열어야 하나 — 까닭(error · partial · empty) 또는 None."""
    if acted:
        return None  # 동작을 이미 했다 — 다시 하면 두 번 된다
    if not out.get("ok"):
        return "error"
    if out.get("partial"):
        return "partial"
    if len((out.get("text") or "").strip()) < EMPTY_TEXT:
        return "empty"
    return None


def better(a: dict | None, b: dict) -> dict:
    """둘 중 나은 결과: 된 쪽, 둘 다 되면 글이 긴 쪽(같으면 뒤 — 나중 엔진이 더 완전하다)."""
    if a is None:
        return b
    if bool(a.get("ok")) != bool(b.get("ok")):
        return a if a.get("ok") else b
    return a if len(a.get("text") or "") > len(b.get("text") or "") else b


def lightpanda_cmd(exe: str, port: int, secs: float, environ=None, which=shutil.which) -> list[str]:
    env = os.environ if environ is None else environ
    cmd = [exe, "serve", "--host", "127.0.0.1", "--port", str(port), "--block-private-networks",
           "--log-level", "error", "--http-timeout", str(LP_HTTP_TIMEOUT_MS),
           "--http-max-response-size", str(LP_MAX_RESPONSE), "--locale", "ko-KR"]
    cmd += shlex.split(env.get("FOURAI_LIGHTPANDA_ARGS") or "")  # 운영자용(예: 프록시 뒤에서 시험)
    if which("timeout"):
        cmd = ["timeout", "-k", "2", str(max(5, int(secs))), *cmd]
    return cmd


def _free_port() -> int:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _peak_mb(pid: int) -> int | None:
    """timeout 아래 Lightpanda 의 최고 메모리(VmHWM)."""
    try:
        kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        target = int(kids[0]) if kids else pid
        for line in Path(f"/proc/{target}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


# ------------------------------------------------------------------ 열기

def _left_ms(deadline: float, share: float = 1.0) -> int:
    return max(1000, int((deadline - time.time()) * 1000 * share))


def _browse(page, job: dict, deadline: float, state: dict, PWError) -> dict:
    url = str(job.get("url") or "")
    max_text = int(job.get("max_text") or 30000)
    max_links = int(job.get("max_links") or 80)
    page.set_default_timeout(min(ACTION_TIMEOUT_MS, _left_ms(deadline, 0.3)))
    # 무거운 페이지(2026-12-09 GitHub pulls: domcontentloaded 25초 초과)도 서버가 그린 글은 이미 DOM 에 있다 —
    # commit 까지만 기다리고, 다 읽히기는 시한 안에서만 기다린 뒤 있는 데까지 읽는다.
    resp = page.goto(url, wait_until="commit", timeout=min(NAV_TIMEOUT_MS, _left_ms(deadline, 0.5)))
    partial = False
    try:
        page.wait_for_load_state("domcontentloaded", timeout=min(DCL_TIMEOUT_MS, _left_ms(deadline, 0.6)))
    except PWError:
        partial = True
    if not partial:
        try:
            page.wait_for_load_state("networkidle", timeout=min(IDLE_TIMEOUT_MS, _left_ms(deadline, 0.2)))
        except PWError:
            pass
    done = []
    for act in job.get("actions") or []:
        try:
            if "click" in act:
                page.click(act["click"])
            elif "fill" in act:
                page.fill(act["fill"][0], act["fill"][1])
            elif "press" in act:
                page.keyboard.press(act["press"])
            elif "wait" in act:
                page.wait_for_timeout(int(act["wait"]))
            elif "scroll" in act:
                for _ in range(int(act["scroll"])):
                    page.mouse.wheel(0, 1200)
                    page.wait_for_timeout(300)
            elif "select" in act:
                page.select_option(act["select"][0], act["select"][1])
            done.append(next(iter(act)))
            state["acted"] = True
        except PWError as exc:
            done.append(f"{next(iter(act))}:fail:{str(exc).splitlines()[0][:80]}")
    if job.get("actions"):
        try:
            page.wait_for_load_state("networkidle", timeout=min(IDLE_TIMEOUT_MS, _left_ms(deadline, 0.2)))
        except PWError:
            pass
    text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
    links = page.evaluate(
        "(n) => { const seen = new Set(); const out = [];"
        " for (const a of document.querySelectorAll('a[href]')) {"
        "  const h = a.href; const t = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 100);"
        "  if (!t || !/^https?:/.test(h) || seen.has(h)) continue; seen.add(h); out.push([t, h]);"
        "  if (out.length >= n) break; } return out; }", max_links)
    out = {"ok": True, "status": resp.status if resp else None, "final_url": page.url,
           "title": (page.title() or "")[:200], "text": text[:max_text], "links": links, "actions_done": done}
    if partial:
        out["partial"] = True
    return out


def _context(browser):
    return browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR",
                               service_workers="block", accept_downloads=False)


def _chromium(p, job: dict, guard, deadline: float, state: dict, PWError) -> dict:
    launch = {"headless": True, "args": ARGS}
    exe = os.environ.get("FOURAI_CHROMIUM_PATH")
    if exe:
        launch["executable_path"] = exe
    try:
        browser = p.chromium.launch(**launch)
    except PWError as exc:
        return {"ok": False, "error": f"chromium_launch:{str(exc).splitlines()[0][:120]}"}
    try:
        ctx = _context(browser)
        ctx.route("**/*", guard)
        out = _browse(ctx.new_page(), job, deadline, state, PWError)
    except PWError as exc:
        out = {"ok": False, "error": f"chromium:{str(exc).splitlines()[0][:160]}"}
    finally:
        browser.close()
    out["via"] = "chromium"
    return out


def _lightpanda(p, job: dict, guard, deadline: float, state: dict, PWError) -> dict:
    exe = str(job.get("lightpanda") or "")
    port = _free_port()
    err = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(lightpanda_cmd(exe, port, deadline - time.time() + 3), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=err)
    except OSError as exc:
        err.close()
        return {"ok": False, "error": f"lightpanda_spawn:{type(exc).__name__}", "via": "lightpanda"}
    out: dict = {"ok": False, "error": "lightpanda_start"}
    peak = None
    try:
        up = time.time() + LP_START_S
        while time.time() < up and proc.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.05)
        else:
            err.seek(0)
            tail = err.read().decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
            return {"ok": False, "error": f"lightpanda_start:{proc.poll()}:{tail[0][:100]}", "via": "lightpanda"}
        try:
            browser = p.chromium.connect_over_cdp(f"ws://127.0.0.1:{port}", timeout=8000)
        except PWError as exc:
            return {"ok": False, "error": f"lightpanda_connect:{str(exc).splitlines()[0][:120]}", "via": "lightpanda"}
        try:
            ctx = _context(browser)
            ctx.route("**/*", guard)
            out = _browse(ctx.new_page(), job, deadline, state, PWError)
        except PWError as exc:
            out = {"ok": False, "error": f"lightpanda:{str(exc).splitlines()[0][:160]}"}
        finally:
            peak = _peak_mb(proc.pid)
            try:
                browser.close()
            except PWError:
                pass
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
        err.close()
    out["via"] = "lightpanda"
    if peak:
        out["peak_mb"] = peak
    return out


def main() -> int:
    job = json.loads(sys.stdin.read() or "{}")
    url = str(job.get("url") or "")
    ok, why = url_ok(url)
    if not ok:
        print(json.dumps({"ok": False, "error": f"blocked:{why}"}))
        return 0
    _oom_first()
    from playwright.sync_api import Error as PWError
    from playwright.sync_api import sync_playwright

    host_ok: dict[str, bool] = {}

    def guard(route):
        req = route.request
        if req.resource_type in BLOCK_TYPES:
            return route.abort()
        u = req.url
        if u.startswith(("data:", "blob:", "about:")):
            return route.continue_()
        host = u.split("/", 3)[2] if "://" in u else ""
        if host not in host_ok:
            host_ok[host] = url_ok(u)[0]
        return route.continue_() if host_ok[host] else route.abort()

    engines = [e for e in (job.get("engines") or ["chromium"]) if e in ENGINES]
    if not job.get("lightpanda"):
        engines = [e for e in engines if e != "lightpanda"]
    t0 = time.time()
    deadline = t0 + DEADLINE_S
    best, tried = None, []
    with sync_playwright() as p:
        for i, eng in enumerate(engines or ["chromium"]):
            if i and deadline - time.time() < FALLBACK_MIN_LEFT_S:
                tried.append(f"{eng}:no_time")
                break
            state = {"acted": False}
            run = _lightpanda if eng == "lightpanda" else _chromium
            out = run(p, job, guard, deadline, state, PWError)
            best = better(best, out)
            why = fallback_reason(out, state["acted"])
            if why is None:
                best = out
                break
            tried.append(f"{eng}:{why}" + (f":{str(out.get('error'))[:60]}" if out.get("error") else ""))
    out = best or {"ok": False, "error": "no_engine"}
    if tried and len(engines) > 1:
        out["fallback"] = "; ".join(tried)[:300]  # 어느 엔진이 왜 넘겼나 — 실측용
    out["render_ms"] = int((time.time() - t0) * 1000)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
