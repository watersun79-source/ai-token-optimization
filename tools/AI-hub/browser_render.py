# -*- coding: utf-8 -*-
"""헤드리스 브라우저로 페이지 하나를 열어 글 · 링크를 뽑는다 — ai_hub.browse.render_page 가 하위 프로세스로 띄운다.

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

import base64
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from ai_hub.browse import MAX_SHOT_BYTES, url_ok  # noqa: E402

ARGS = ["--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions", "--mute-audio",
        "--renderer-process-limit=1", "--disable-background-networking", "--no-first-run",
        "--js-flags=--max-old-space-size=192"]
BLOCK_TYPES = {"image", "media", "font"}
# 글을 주지 않고 JS · 망만 쓰는 광고 · 추적 주소(뒤 일치) — 막으면 무료 호기 CPU 를 덜 쓴다
AD_HOSTS = ("doubleclick.net", "googlesyndication.com", "googleadservices.com", "google-analytics.com",
            "googletagmanager.com", "googletagservices.com", "adservice.google.com", "amazon-adsystem.com",
            "facebook.net", "scorecardresearch.com", "criteo.com", "criteo.net", "taboola.com", "outbrain.com",
            "hotjar.com", "clarity.ms", "adnxs.com", "pubmatic.com", "rubiconproject.com", "moatads.com")
ENGINES = ("lightpanda", "chromium")
DEADLINE_S = 36           # 이 안에 결과를 낸다 — 남은 시간(browse.JOB_BUDGET_S 46 − 시한)으로 가벼운 받기를 대신할 수 있게
CUT_S = 1.5               # 시한 + 이만큼 지나도 안 끝나면 브라우저 프로세스를 끊는다 → 막힌 Playwright 호출이 풀린다
HARD_S = 3.5              # 시한 + 이만큼이면 지금까지 나은 결과를 내고 바로 끝낸다(browse.RENDER_TIMEOUT_S 45 보다 먼저)
NAV_TIMEOUT_MS = 15000    # 응답이 와서 그리기 시작(commit)할 때까지
DCL_TIMEOUT_MS = 15000    # DOM 다 읽기(domcontentloaded) — 넘으면 읽힌 데까지만(partial)
IDLE_TIMEOUT_MS = 3000
ACTION_TIMEOUT_MS = 8000
ACTIONS_BUDGET_S = 14     # 동작 단계 전체 시한 — 길어도 화면 읽기(스냅샷)까지 시한 안에 남긴다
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


def ad_host(host: str) -> bool:
    h = (host or "").split(":", 1)[0].lower().rstrip(".")
    return any(h == d or h.endswith("." + d) for d in AD_HOSTS)


def browser_pids(procs: dict, me: int) -> list[int]:
    """me 의 자손 가운데 브라우저(Chromium · Lightpanda · 그것을 감싼 timeout)만 — Playwright 드라이버(node)는 빼고.

    드라이버를 살려 둬야 막혀 있던 호출이 '브라우저 닫힘' 오류로 풀리고 이 프로세스가 결과를 낼 수 있다."""
    from ai_hub import reaper as RP
    out = []
    for pid in RP.descendants(procs, me):
        cmd = (procs.get(pid) or {}).get("cmd") or ""
        low = cmd.lower()
        if "run-driver" in low or "playwright/driver" in low:
            continue
        if any(w in low for w in ("headless_shell", "chrome-linux", "chromium", "chrome_crashpad", "lightpanda")):
            out.append(pid)
    return out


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
    results = []
    action_error = None
    stopped = None
    shot = None
    acts = job.get("actions") or []
    nav = _track_nav(page) if acts else None
    act_end = min(deadline - 4.0, time.time() + ACTIONS_BUDGET_S) if acts else 0.0
    for i, act in enumerate(acts):
        kind = next(iter(act))
        if time.time() >= act_end:
            stopped = "action_budget"
            break
        left_ms = max(1000, int((act_end - time.time()) * 1000))
        state["acted"] = True   # 시도한 것만으로도 된다 — 실패한 뒤 다른 엔진으로 다시 해 두 번 실행되지 않게
        try:
            page.set_default_timeout(min(ACTION_TIMEOUT_MS, left_ms))
            if kind == "click":
                page.click(act["click"])
            elif kind == "fill":
                page.fill(act["fill"][0], act["fill"][1])
            elif kind == "type":
                page.click(act["type"][0])
                page.keyboard.type(act["type"][1])
            elif kind == "press":
                page.keyboard.press(act["press"])
            elif kind == "wait":
                page.wait_for_timeout(min(int(act["wait"]), left_ms))
            elif kind == "scroll":
                for _ in range(int(act["scroll"])):
                    page.mouse.wheel(0, 1200)
                    page.wait_for_timeout(300)
            elif kind == "select":
                page.select_option(act["select"][0], act["select"][1])
            elif kind == "screenshot":
                raw = page.screenshot(type="png", full_page=False, timeout=min(ACTION_TIMEOUT_MS, left_ms))
                if not isinstance(raw, (bytes, bytearray)) or not 0 < len(raw) <= MAX_SHOT_BYTES:
                    raise PWError(f"screenshot_too_large:{len(raw) if isinstance(raw, (bytes, bytearray)) else 0}")
                shot = {"mime": "image/png", "bytes": len(raw), "b64": base64.b64encode(bytes(raw)).decode("ascii")}
            done.append(kind)
            results.append({"index": i, "action": kind, "ok": True})
        except PWError as exc:
            msg = (str(exc).splitlines()[0][:120] if str(exc) else type(exc).__name__)
            done.append(f"{kind}:fail:{msg[:80]}")
            results.append({"index": i, "action": kind, "ok": False, "error": msg})
            action_error = {"index": i, "action": kind, "error": msg}
            stopped = "action_failed"
            break   # 실패한 뒤 다음 단계를 더 누르지 않는다(보내기 · 로그인이 엉뚱하게 두 번 되지 않게)
    if acts:
        page.set_default_timeout(min(ACTION_TIMEOUT_MS, _left_ms(deadline, 0.3)))
    if nav is not None:
        _settle(page, nav, deadline, PWError)
    snap = _snapshot(page, max_links, deadline, PWError)
    if nav is not None and page.url != snap["href"]:
        # 읽는 사이에 페이지가 넘어갔다(엔터 · 누르기의 응답이 늦게 옴) — 새 문서로 한 번 더
        _settle(page, nav, deadline, PWError, force=True)
        snap = _snapshot(page, max_links, deadline, PWError)
    out = {"ok": True, "status": resp.status if resp else None, "final_url": snap["href"] or page.url,
           "title": (snap["title"] or "")[:200], "text": snap["text"][:max_text], "links": snap["links"],
           "actions_done": done}
    if results:
        out["actions_result"] = results
    if action_error:
        out["action_error"] = action_error
    if stopped:
        out["actions_stopped"] = stopped
    if shot:
        out["screenshot"] = shot
    if nav is not None and nav.get("commit"):
        out["navigated"] = nav["commit"]
    if partial:
        out["partial"] = True
    return out


_SNAP_JS = ("(n) => { const seen = new Set(); const out = [];"
            " for (const a of document.querySelectorAll('a[href]')) {"
            "  const h = a.href; const t = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 100);"
            "  if (!t || !/^https?:/.test(h) || seen.has(h)) continue; seen.add(h); out.push([t, h]);"
            "  if (out.length >= n) break; }"
            " return [location.href, document.title || '', document.body ? document.body.innerText : '', out]; }")


def _track_nav(page) -> dict:
    """동작 중 메인 문서가 넘어가는지 — 요청이 떠났나(pending) · 새 문서가 섰나(commit 수).

    2026-12-13 실측: 위키 검색창에 입력 → 엔터 → 1.5초 기다림이면 Lightpanda 는 제목만 새 페이지이고 글은 옛 페이지,
    Chromium 은 읽는 도중 'Execution context was destroyed' 로 통째 실패했다. networkidle 은 옛 문서 기준이라 바로 풀린다.
    """
    nav = {"pending": False, "commit": 0}

    def on_request(req):
        try:
            if req.is_navigation_request() and req.frame == page.main_frame:
                nav["pending"] = True
        except Exception:  # noqa: BLE001 — 엔진마다 다르다(Lightpanda CDP)
            pass

    def on_failed(req):
        try:
            if req.is_navigation_request() and req.frame == page.main_frame:
                nav["pending"] = False
        except Exception:  # noqa: BLE001
            pass

    def on_nav(frame):
        if frame == page.main_frame:
            nav["pending"] = False
            nav["commit"] += 1

    try:
        page.on("request", on_request)
        page.on("requestfailed", on_failed)
        page.on("framenavigated", on_nav)
    except Exception:  # noqa: BLE001
        pass
    return nav


def _settle(page, nav: dict, deadline: float, PWError, force: bool = False) -> None:
    """동작이 페이지를 넘겼으면 새 문서가 설 때까지(요청이 떠났으면) → DOM 다 읽힐 때까지 → 잠깐 조용할 때까지."""
    if nav.get("pending"):
        try:
            page.wait_for_event("framenavigated", predicate=lambda f: f == page.main_frame,
                                timeout=min(NAV_TIMEOUT_MS, _left_ms(deadline, 0.4)))
        except PWError:
            pass
    if nav.get("commit") or force:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=min(DCL_TIMEOUT_MS, _left_ms(deadline, 0.5)))
        except PWError:
            pass
    try:
        page.wait_for_load_state("networkidle", timeout=min(IDLE_TIMEOUT_MS, _left_ms(deadline, 0.2)))
    except PWError:
        pass


def _snapshot(page, max_links: int, deadline: float, PWError, tries: int = 3) -> dict:
    """주소 · 제목 · 글 · 링크를 한 번에(같은 문서에서). 읽는 도중 문서가 바뀌면(context destroyed) 새 문서를 기다려 다시."""
    last = None
    for _ in range(tries):
        try:
            href, title, text, links = page.evaluate(_SNAP_JS, max_links)
            return {"href": href or "", "title": title or "", "text": text or "", "links": links or []}
        except PWError as exc:
            last = exc
            if time.time() >= deadline:
                break
            try:
                page.wait_for_load_state("domcontentloaded", timeout=min(DCL_TIMEOUT_MS, _left_ms(deadline, 0.5)))
            except PWError:
                pass
    raise last if last else PWError("snapshot")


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
    ctx = None
    try:
        ctx = _context(browser)
        ctx.route("**/*", guard)
        out = _browse(ctx.new_page(), job, deadline, state, PWError)
    except PWError as exc:
        out = {"ok": False, "error": f"chromium:{str(exc).splitlines()[0][:160]}"}
    finally:
        try:
            if ctx is not None:
                ctx.close()
        except Exception:  # noqa: BLE001 - 정리 실패가 결과를 덮지 않는다
            pass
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
        ctx = None
        try:
            ctx = _context(browser)
            ctx.route("**/*", guard)
            out = _browse(ctx.new_page(), job, deadline, state, PWError)
        except PWError as exc:
            out = {"ok": False, "error": f"lightpanda:{str(exc).splitlines()[0][:160]}"}
        finally:
            peak = _peak_mb(proc.pid)
            try:
                if ctx is not None:
                    ctx.close()
            except Exception:  # noqa: BLE001
                pass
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
            host_ok[host] = url_ok(u)[0] and not ad_host(host)
        return route.continue_() if host_ok[host] else route.abort()

    engines = [e for e in (job.get("engines") or ["chromium"]) if e in ENGINES]
    if not job.get("lightpanda"):
        engines = [e for e in engines if e != "lightpanda"]
    t0 = time.time()
    deadline = t0 + DEADLINE_S
    box: dict = {"best": None, "tried": [], "cut": False, "printed": False}
    lock = threading.Lock()

    def emit(final: dict) -> None:
        with lock:
            if box["printed"]:
                return
            box["printed"] = True
            if box["tried"] and len(engines) > 1:
                final["fallback"] = "; ".join(box["tried"])[:300]  # 어느 엔진이 왜 넘겼나 — 실측용
            if box["cut"]:
                final["cut"] = True
            final["render_ms"] = int((time.time() - t0) * 1000)
            print(json.dumps(final, ensure_ascii=False), flush=True)

    def cut() -> None:
        # 2026-12-13 실측: 유튜브 검색 결과가 무료 호기에서 시한(45초)을 넘겨 render_timeout — 결과 없이 끝났다.
        # 브라우저만 끊으면 막혀 있던 호출이 오류로 풀리고, 지금까지 나은 결과(또는 까닭)를 시한 안에 낸다.
        box["cut"] = True
        try:
            from ai_hub import reaper as RP
            for pid in browser_pids(RP.snapshot(), os.getpid()):
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass
        except Exception:  # noqa: BLE001
            pass

    def hard() -> None:
        emit(dict(box["best"] or {"ok": False, "error": "render_deadline"}))
        os._exit(0)

    timers = [threading.Timer(DEADLINE_S + CUT_S, cut), threading.Timer(DEADLINE_S + HARD_S, hard)]
    for tm in timers:
        tm.daemon = True
        tm.start()
    with sync_playwright() as p:
        for i, eng in enumerate(engines or ["chromium"]):
            if i and (box["cut"] or deadline - time.time() < FALLBACK_MIN_LEFT_S):
                box["tried"].append(f"{eng}:no_time")
                break
            state = {"acted": False}
            run = _lightpanda if eng == "lightpanda" else _chromium
            try:
                out = run(p, job, guard, deadline, state, PWError)
            except Exception as exc:  # noqa: BLE001 — 끊긴 브라우저를 닫다 난 오류도 결과로
                out = {"ok": False, "error": f"{eng}:{type(exc).__name__}:{str(exc).splitlines()[0][:100] if str(exc) else ''}",
                       "via": eng}
            if box["cut"] and not out.get("ok"):
                out["error"] = f"render_deadline:{out.get('error')}"[:200]
            box["best"] = better(box["best"], out)
            why = fallback_reason(out, state["acted"])
            if why is None:
                box["best"] = out
                break
            box["tried"].append(f"{eng}:{why}" + (f":{str(out.get('error'))[:60]}" if out.get("error") else ""))
    for tm in timers:
        tm.cancel()
    emit(dict(box["best"] or {"ok": False, "error": "no_engine"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
