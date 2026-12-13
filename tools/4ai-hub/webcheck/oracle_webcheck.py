#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""oracle-webcheck — 오라클 호기에서 브라우저가 실제로 페이지를 여는지 한 번 본다(952MB 호기 — Lightpanda 기준).

  oracle-webcheck [URL]                 # 기본 https://example.com — HTTP 200 + 제목 "Example Domain" 이면 exit 0
  oracle-webcheck URL --json            # 한 줄 JSON(API 서버가 이 형식을 쓴다)
  oracle-webcheck URL --expect-title 글  # 제목에 이 글이 있어야 성공
  oracle-webcheck URL --engine chromium # Chromium 만 — 스크린샷(/tmp/oracle_webcheck.png)이 필요할 때

엔진(--engine auto, 기본): 허브 원격 브라우저와 같은 길(four_ai_hub.browse.render_page → browser_render.py).
  Lightpanda(가볍다, 수십 MB)로 먼저 열고, 안 되거나 비었을 때만 헤드리스 Chromium(--no-sandbox 아님 — 허브 설정)으로
  다시 연다. 메모리가 모자라면 Chromium 은 건너뛴다. 사설 · 루프백 · 메타데이터 주소는 늘 막는다. Lightpanda 는 화면을 그리지
  않아 스크린샷이 없다.
--engine chromium: Playwright Chromium 을 --no-sandbox 로 직접 띄운다(스크린샷 가능). --block-private 로 사설 주소를 막는다.
출력: HTTP 상태 코드 · 응답 시간 · 페이지 제목 · 쓴 엔진. 끝 코드 0 = 열림(HTTP 400 미만, 기대 제목 일치), 1 = 그 밖
  (까닭을 stderr 에). 기대 제목: --expect-title, 주지 않으면 https://example.com 일 때만 "Example Domain".
Playwright · Lightpanda 는 허브의 브라우저 venv(~/.4ai-browser, browser_install.sh)에 있다 — 설치 스크립트가 놓는
/usr/local/bin/oracle-webcheck 는 그 venv 의 파이썬으로 이 파일을 부른다.
시한: --timeout 초(기본 45) 안에 결과를 낸다. 그보다 2초 더 걸리면 브라우저 프로세스를 끊고 timeout 으로 끝낸다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
if str(HUB) not in sys.path:
    sys.path.insert(0, str(HUB))

DEFAULT_URL = "https://example.com"
DEFAULT_SHOT = "/tmp/oracle_webcheck.png"
DEFAULT_TIMEOUT_S = 45     # browser_render 시한(36초) + 시작 · 정리
EXPECT_TITLES = {"example.com": "Example Domain", "www.example.com": "Example Domain"}
ENGINES = ("auto", "chromium")
MIN_MEM_MB = 180          # 남은 메모리(MemAvailable)가 이보다 적으면 Chromium 을 띄우지 않는다(952MB 호기)
ARGS = ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions", "--mute-audio",
        "--no-first-run", "--disable-background-networking", "--renderer-process-limit=1"]
GRACE_S = 2.0             # 시한 + 이만큼이면 감시가 브라우저를 끊는다


def normalize(url: str) -> str:
    url = (url or "").strip() or DEFAULT_URL
    if "://" not in url:
        url = "https://" + url
    return url


def mem_available_mb() -> int | None:
    try:
        with open(os.environ.get("FOURAI_MEMINFO") or "/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def check_url(url: str, block_private: bool) -> str | None:
    """막을 까닭 또는 None."""
    if not url.startswith(("http://", "https://")):
        return "scheme"
    if not block_private:
        return None
    from four_ai_hub.browse import url_ok
    ok, why = url_ok(url)
    return None if ok else f"blocked:{why}"


def default_expect(url: str) -> str | None:
    """https://example.com(첫 페이지)만 기대 제목이 정해져 있다."""
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if u.path in ("", "/") and not u.query:
        return EXPECT_TITLES.get((u.hostname or "").lower())
    return None


def _render(url: str, timeout_s: float) -> dict:
    from four_ai_hub.browse import render_page
    return render_page(url, None, timeout=timeout_s)


def _kill_children() -> None:
    try:
        from four_ai_hub import reaper
        reaper.kill_tree(os.getpid(), include_self=False, wait_s=1.0)
    except Exception:  # noqa: BLE001 - 끝내는 길이다
        pass


def run(url: str, timeout_s: float = DEFAULT_TIMEOUT_S, shot: str | None = None, block_private: bool = False,
        engine: str = "auto", expect_title: str | None = None, sync_playwright=None, render=None) -> dict:
    """→ {status, http_code, title, elapsed_sec, engine, final_url, screenshot?, error?}."""
    t0 = time.monotonic()
    url = normalize(url)
    expect = default_expect(url) if expect_title is None else (expect_title or None)
    out: dict = {"status": "error", "url": url, "http_code": None, "title": None, "elapsed_sec": None}
    if engine == "chromium":
        why = check_url(url, block_private)
        nav = run_chromium(out, url, t0, timeout_s, shot, block_private, sync_playwright) if not why else {}
        if why:
            out["error"] = why
    else:
        why = check_url(url, False)  # 사설 주소는 render_page 가 막는다(늘)
        nav = {}
        if why:
            out["error"] = why
        else:
            run_light(out, url, t0, timeout_s, render or _render)
    return judge(out, nav, t0, expect)


def run_light(out: dict, url: str, t0: float, timeout_s: float, render) -> None:
    """Lightpanda → (안 되면) Chromium — 허브 원격 브라우저와 같은 길."""
    res = render(url, timeout_s) or {}
    out["engine"] = res.get("via") or "lightpanda"
    out["http_code"] = res.get("status")
    out["title"] = (res.get("title") or "")[:300] or None
    if res.get("final_url"):
        out["final_url"] = res["final_url"]
    ms = res.get("ms")
    out["elapsed_sec"] = round(ms / 1000, 2) if isinstance(ms, (int, float)) else round(time.monotonic() - t0, 2)
    for k in ("peak_mb", "partial"):
        if res.get(k):
            out[k] = res[k]
    if res.get("fallback"):
        out["fallback"] = str(res["fallback"])[:200]
    if not res.get("ok"):
        out["error"] = str(res.get("error") or "render_failed")[:200]


def run_chromium(out: dict, url: str, t0: float, timeout_s: float, shot: str | None, block_private: bool,
                 sync_playwright=None) -> dict:
    """Playwright Chromium 을 --no-sandbox 로 직접 — 스크린샷이 필요할 때. 메인 문서 응답(nav)을 돌려준다."""
    out["engine"] = "chromium"
    mem = mem_available_mb()
    if mem is not None and mem < MIN_MEM_MB:
        out["error"] = f"low_memory:{mem}MB"
        return {}
    if sync_playwright is None:
        try:
            from playwright.sync_api import sync_playwright  # noqa: PLC0415
        except ImportError:
            out["error"] = "playwright_missing (browser_install.sh 로 ~/.4ai-browser 를 먼저 깐다)"
            return {}
    deadline = t0 + float(timeout_s)

    def left_ms(cap: float) -> float:
        return max(500.0, min(cap, (deadline - time.monotonic()) * 1000))

    nav: dict = {}  # 메인 문서 응답 — 본문 없는 404 등은 goto 가 응답 대신 오류를 던진다(상태 코드는 여기서)

    try:
        with sync_playwright() as p:
            launch = {"headless": True, "args": ARGS, "timeout": left_ms(20000)}
            exe = os.environ.get("FOURAI_CHROMIUM_PATH")
            if exe:
                launch["executable_path"] = exe
            browser = p.chromium.launch(**launch)
            out["launch_sec"] = round(time.monotonic() - t0, 2)
            try:
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                if block_private:
                    from four_ai_hub.browse import url_ok
                    seen: dict[str, bool] = {}

                    def guard(route):
                        u = route.request.url
                        if not u.startswith(("http://", "https://")):
                            return route.continue_()
                        host = u.split("/", 3)[2] if u.count("/") >= 2 else ""
                        if host not in seen:
                            seen[host] = url_ok(u)[0]
                        return route.continue_() if seen[host] else route.abort()
                    ctx.route("**/*", guard)
                page = ctx.new_page()

                def on_response(r):
                    try:
                        if r.request.is_navigation_request() and r.frame == page.main_frame:
                            nav["status"] = r.status
                    except Exception:  # noqa: BLE001
                        pass
                page.on("response", on_response)
                n0 = time.monotonic()
                resp = page.goto(url, wait_until="domcontentloaded", timeout=left_ms(20000))
                out["http_code"] = resp.status if resp is not None else nav.get("status")
                try:
                    page.wait_for_load_state("load", timeout=left_ms(5000))
                except Exception:  # noqa: BLE001 - 다 안 읽혀도 제목 · 상태는 있다
                    out["partial"] = True
                out["elapsed_sec"] = round(time.monotonic() - n0, 2)
                out["title"] = (page.title() or "")[:300]
                out["final_url"] = page.url
                if shot:
                    try:
                        page.screenshot(path=shot, timeout=left_ms(8000))
                        out["screenshot"] = shot
                    except Exception as exc:  # noqa: BLE001
                        out["screenshot_error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}"
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - 무엇이든 한 줄 까닭으로
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
        out["error"] = f"{type(exc).__name__}: {msg[:200]}"
    return nav


def judge(out: dict, nav: dict, t0: float, expect: str | None) -> dict:
    """상태 코드 · 기대 제목으로 성패를 정한다."""
    if out.get("elapsed_sec") is None:
        out["elapsed_sec"] = round(time.monotonic() - t0, 2)
    if out.get("http_code") is None and nav.get("status"):
        out["http_code"] = nav["status"]
        if nav["status"] >= 400:
            out["error"] = f"http_{nav['status']}"  # 브라우저는 됐다 — 사이트가 오류 코드를 줬다
    code = out.get("http_code")
    if "error" not in out:
        if code is None:
            out["error"] = "no_response"
        elif code >= 400:
            out["error"] = f"http_{code}"
    if expect:
        out["expect_title"] = expect
        if "error" not in out and expect not in (out.get("title") or ""):
            out["error"] = f"title_mismatch: {json.dumps(out.get('title'), ensure_ascii=False)[:80]}"
    out["status"] = "error" if out.get("error") else "ok"
    out["total_sec"] = round(time.monotonic() - t0, 2)
    return out


def human(res: dict) -> str:
    lines = [f"[oracle-webcheck] url={res.get('url')}"]
    if res.get("final_url") and res.get("final_url") != res.get("url"):
        lines.append(f"[oracle-webcheck] final_url={res['final_url']}")
    lines.append(f"[oracle-webcheck] http_code={res.get('http_code')} elapsed_sec={res.get('elapsed_sec')} "
                 f"title={json.dumps(res.get('title'), ensure_ascii=False)}")
    eng = f"[oracle-webcheck] engine={res.get('engine')}"
    if res.get("peak_mb"):
        eng += f" peak_mb={res['peak_mb']}"
    if res.get("fallback"):
        eng += f" fallback={res['fallback']}"
    if res.get("expect_title"):
        eng += f" expect_title={json.dumps(res['expect_title'], ensure_ascii=False)}"
    lines.append(eng)
    if res.get("screenshot"):
        lines.append(f"[oracle-webcheck] screenshot={res['screenshot']}")
    lines.append(f"[oracle-webcheck] {'OK' if res.get('status') == 'ok' else 'FAIL'} (total={res.get('total_sec')}s)")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="oracle-webcheck", description="헤드리스 Chromium 으로 페이지를 한 번 연다")
    ap.add_argument("url", nargs="?", default=DEFAULT_URL)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="초(기본 45)")
    ap.add_argument("--engine", choices=ENGINES, default="auto",
                    help="auto = Lightpanda 먼저(기본) · chromium = Chromium 만(스크린샷)")
    ap.add_argument("--expect-title", default=None, help="제목에 이 글이 있어야 성공(기본: example.com 이면 Example Domain)")
    ap.add_argument("--screenshot", default=DEFAULT_SHOT, help=f"스크린샷 경로(--engine chromium, 기본 {DEFAULT_SHOT})")
    ap.add_argument("--no-screenshot", action="store_true")
    ap.add_argument("--json", action="store_true", help="한 줄 JSON 으로")
    ap.add_argument("--block-private", action="store_true", help="공인 주소가 아닌 곳으로 가는 요청을 막는다")
    a = ap.parse_args(argv)
    timeout_s = max(5.0, min(120.0, a.timeout))
    printed = threading.Event()
    lock = threading.Lock()

    def emit(res: dict) -> None:
        with lock:
            if printed.is_set():
                return
            printed.set()
            if a.json:
                print(json.dumps(res, ensure_ascii=False), flush=True)
            else:
                print(human(res), flush=True)
            if res.get("status") != "ok":
                print(f"[oracle-webcheck] ERROR {res.get('error')}", file=sys.stderr, flush=True)

    def watchdog() -> None:
        _kill_children()
        emit({"status": "error", "url": normalize(a.url), "http_code": None, "title": None,
              "elapsed_sec": round(timeout_s + GRACE_S, 2), "error": "timeout"})
        os._exit(1)

    timer = threading.Timer(timeout_s + GRACE_S, watchdog)
    timer.daemon = True
    timer.start()
    try:
        shot = None if (a.no_screenshot or a.engine != "chromium") else a.screenshot
        res = run(a.url, timeout_s, shot, a.block_private, a.engine, a.expect_title)
    finally:
        timer.cancel()
    emit(res)
    return 0 if res.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
