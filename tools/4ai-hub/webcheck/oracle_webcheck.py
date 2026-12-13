#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""oracle-webcheck — 오라클 호기에서 헤드리스 Chromium(Playwright)이 실제로 페이지를 여는지 한 번 본다.

  oracle-webcheck [URL]              # 기본 https://example.com
  oracle-webcheck URL --json         # 한 줄 JSON(API 서버가 이 형식을 쓴다)
  oracle-webcheck URL --no-screenshot --timeout 20

출력: HTTP 상태 코드 · 응답 시간 · 페이지 제목. 스크린샷은 /tmp/oracle_webcheck.png(--screenshot 으로 바꾼다).
끝 코드: 0 = 페이지를 열었고 HTTP 상태가 400 미만, 1 = 그 밖(오류 까닭을 stderr 에 남긴다).

Chromium 은 --no-sandbox 로 띄운다(요청 사항 — 무료 호기의 일반 사용자 권한에서 샌드박스가 막히는 경우가 있어서).
Playwright 는 허브의 브라우저 venv(~/.4ai-browser, browser_install.sh)에 있다 — 설치 스크립트가 놓는
/usr/local/bin/oracle-webcheck 는 그 venv 의 파이썬으로 이 파일을 부른다.
--block-private: 공인 주소가 아닌 곳(사설 · 루프백 · 메타데이터)으로 가는 요청은 첫 주소든 넘겨받은 주소든 막는다.
  밖에서 부르는 API 서버(webcheck_api.py)는 늘 이것을 켠다.
시한: --timeout 초 안에 결과를 낸다. 그보다 2초 더 걸리면 브라우저 프로세스를 끊고 timeout 으로 끝낸다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
if str(HUB) not in sys.path:
    sys.path.insert(0, str(HUB))

DEFAULT_URL = "https://example.com"
DEFAULT_SHOT = "/tmp/oracle_webcheck.png"
DEFAULT_TIMEOUT_S = 30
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


def _kill_children() -> None:
    try:
        from four_ai_hub import reaper
        reaper.kill_tree(os.getpid(), include_self=False, wait_s=1.0)
    except Exception:  # noqa: BLE001 - 끝내는 길이다
        pass


def run(url: str, timeout_s: float = DEFAULT_TIMEOUT_S, shot: str | None = DEFAULT_SHOT,
        block_private: bool = False, sync_playwright=None) -> dict:
    """→ {status, http_code, title, elapsed_sec, final_url, screenshot?, error?}."""
    t0 = time.monotonic()
    url = normalize(url)
    out: dict = {"status": "error", "url": url, "http_code": None, "title": None, "elapsed_sec": None}
    why = check_url(url, block_private)
    if why:
        out["error"] = why
        return out
    mem = mem_available_mb()
    if mem is not None and mem < MIN_MEM_MB:
        out["error"] = f"low_memory:{mem}MB"
        return out
    if sync_playwright is None:
        try:
            from playwright.sync_api import sync_playwright  # noqa: PLC0415
        except ImportError:
            out["error"] = "playwright_missing (browser_install.sh 로 ~/.4ai-browser 를 먼저 깐다)"
            return out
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
    out["status"] = "error" if out.get("error") else "ok"
    out["total_sec"] = round(time.monotonic() - t0, 2)
    return out


def human(res: dict) -> str:
    lines = [f"[oracle-webcheck] url={res.get('url')}"]
    if res.get("final_url") and res.get("final_url") != res.get("url"):
        lines.append(f"[oracle-webcheck] final_url={res['final_url']}")
    lines.append(f"[oracle-webcheck] http_code={res.get('http_code')} elapsed_sec={res.get('elapsed_sec')} "
                 f"title={json.dumps(res.get('title'), ensure_ascii=False)}")
    if res.get("screenshot"):
        lines.append(f"[oracle-webcheck] screenshot={res['screenshot']}")
    lines.append(f"[oracle-webcheck] {'OK' if res.get('status') == 'ok' else 'FAIL'}"
                 f" (browser_launch={res.get('launch_sec')}s total={res.get('total_sec')}s)")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="oracle-webcheck", description="헤드리스 Chromium 으로 페이지를 한 번 연다")
    ap.add_argument("url", nargs="?", default=DEFAULT_URL)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="초(기본 30)")
    ap.add_argument("--screenshot", default=DEFAULT_SHOT, help=f"스크린샷 경로(기본 {DEFAULT_SHOT})")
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
        res = run(a.url, timeout_s, None if a.no_screenshot else a.screenshot, a.block_private)
    finally:
        timer.cancel()
    emit(res)
    return 0 if res.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
