# -*- coding: utf-8 -*-
"""헤드리스 Chromium 으로 페이지 하나를 열어 글 · 링크를 뽑는다 — four_ai_hub.browse.render_page 가 하위 프로세스로 띄운다.

stdin: {"url", "actions": [...], "max_text", "max_links"}  →  stdout 마지막 줄: 결과 JSON 한 줄.
Playwright 는 오라클 호기의 별도 venv(~/.4ai-browser, browser_install.sh)에만 있다 — 허브 시험은 이 파일을 import 하지 않는다.
끝나면 브라우저를 닫아 메모리를 돌려준다. 하위 요청마다 공인 주소인지 본다(사설망 · 메타데이터 차단).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from four_ai_hub.browse import url_ok  # noqa: E402

ARGS = ["--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions", "--mute-audio",
        "--renderer-process-limit=1", "--disable-background-networking", "--no-first-run",
        "--js-flags=--max-old-space-size=192"]
BLOCK_TYPES = {"image", "media", "font"}
NAV_TIMEOUT_MS = 15000    # 응답이 와서 그리기 시작(commit)할 때까지
DCL_TIMEOUT_MS = 15000    # DOM 다 읽기(domcontentloaded) — 넘으면 읽힌 데까지만(partial)
IDLE_TIMEOUT_MS = 3000
ACTION_TIMEOUT_MS = 8000


def _oom_first() -> None:
    try:
        with open("/proc/self/oom_score_adj", "w") as fh:
            fh.write("1000")
    except OSError:
        pass


def main() -> int:
    job = json.loads(sys.stdin.read() or "{}")
    url = str(job.get("url") or "")
    max_text = int(job.get("max_text") or 30000)
    max_links = int(job.get("max_links") or 80)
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

    t0 = time.time()
    out: dict = {"ok": False}
    with sync_playwright() as p:
        launch = {"headless": True, "args": ARGS}
        exe = os.environ.get("FOURAI_CHROMIUM_PATH")
        if exe:
            launch["executable_path"] = exe
        try:
            browser = p.chromium.launch(**launch)
        except PWError as exc:
            print(json.dumps({"ok": False, "error": f"chromium_launch:{str(exc).splitlines()[0][:120]}",
                              "render_ms": int((time.time() - t0) * 1000)}))
            return 0
        try:
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR",
                                      service_workers="block", accept_downloads=False)
            ctx.route("**/*", guard)
            page = ctx.new_page()
            page.set_default_timeout(ACTION_TIMEOUT_MS)
            # 무거운 페이지(2026-12-09 GitHub pulls: domcontentloaded 25초 초과)도 서버가 그린 글은 이미 DOM 에 있다 —
            # commit 까지만 기다리고, 다 읽히기는 시한 안에서만 기다린 뒤 있는 데까지 읽는다.
            resp = page.goto(url, wait_until="commit", timeout=NAV_TIMEOUT_MS)
            partial = False
            try:
                page.wait_for_load_state("domcontentloaded", timeout=DCL_TIMEOUT_MS)
            except PWError:
                partial = True
            if not partial:
                try:
                    page.wait_for_load_state("networkidle", timeout=IDLE_TIMEOUT_MS)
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
                except PWError as exc:
                    done.append(f"{next(iter(act))}:fail:{str(exc).splitlines()[0][:80]}")
            if job.get("actions"):
                try:
                    page.wait_for_load_state("networkidle", timeout=IDLE_TIMEOUT_MS)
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
                   "title": (page.title() or "")[:200], "text": text[:max_text], "links": links,
                   "via": "chromium", "actions_done": done}
            if partial:
                out["partial"] = True
        except PWError as exc:
            out = {"ok": False, "error": f"chromium:{str(exc).splitlines()[0][:160]}"}
        finally:
            browser.close()
    out["render_ms"] = int((time.time() - t0) * 1000)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
