# -*- coding: utf-8 -*-
"""원격 브라우저 작업 — Worker 의 MCP `browse` 가 Durable Object(BrowserRelay)를 거쳐 오라클로 보낸 일을 한다.

왜
  피클의 원격 브라우저는 화면을 통째로 보고 조작해 일일 한도를 크게 쓴다. 웹 확인 대부분은 본문 글만 있으면
  된다. 그래서 오라클(무료)이 페이지를 열어 글 · 링크만 뽑고, Worker 가 find · max_chars 로 더 줄여 넘긴다.

방법(mode)
  fetch   urllib 로 받아 HTML 을 글로(가볍다 — 메모리 수 MB)
  render  헤드리스 브라우저(Playwright, 별도 venv · 하위 프로세스) — JS 로 그리는 페이지 · 클릭 · 입력.
          Lightpanda(가벼운 CDP 브라우저 — 2026-12-09 실측 최고 메모리 25~102MB)를 먼저, 안 되면 Chromium(346~485MB).
  actions 선택 단계(최대 MAX_ACTIONS=10) — MCP 경계에서 validate_actions 로 엄격히 검사하고 render 로 강제한다.
          click · fill · type · press · wait · scroll · select · screenshot(1장, base64 는 300KB 까지).
          actions 가 있으면 10분 캐시를 건너뛰고, 값이 틀리면 조용히 버리지 않고 bad_actions 로 거절한다.
  auto   fetch 해 보고 글이 거의 없거나 JS 가 필요하다고 하면 render
  문서   fetch 가 PDF · docx · xlsx · pptx 를 받으면 MarkItDown(MIT, 오라클 venv 의 별도 venv · 하위 프로세스)으로
         마크다운 글로 바꾼다(2026-12-24 대표님 지시). 안 깔렸거나 FOURAI_MARKITDOWN=0 이면 예전처럼 unsupported_type.
         LLM 클라이언트를 넘기지 않으므로 바깥 API 를 부르지 않는다(무료). 하위 프로세스는 비밀 없는 환경 · 시한 ·
         oom_score_adj 1000 · 남은 메모리 MD_MIN_MEM_MB 이상일 때만.

안전
  · http/https 만. 호스트가 가리키는 주소가 모두 공인(global) IP 여야 한다 — 사설망 · 루프백 · 링크 로컬
    (클라우드 메타데이터 169.254.169.254) · CGNAT 는 막는다. 리다이렉트도 하나하나 본다.
    브라우저는 하위 요청마다 같은 검사를 한다(browser_render.py). Lightpanda 는 --block-private-networks 로 한 번 더.
  · Chromium 은 남은 메모리(MemAvailable)가 RENDER_MIN_MEM_MB, Lightpanda 는 LIGHTPANDA_MIN_MEM_MB 이상일 때만,
    시한 안에서, 끝나면 프로세스째 닫는다.
    oom_score_adj 1000 — 메모리가 모자라면 커널이 허브 대신 브라우저를 먼저 끝낸다.
  · 이미지 · 영상 · 글꼴은 받지 않는다(데이터 · 메모리 절약).
"""
from __future__ import annotations

import html
import importlib.util
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MAX_TEXT = 30000
MAX_LINKS = 80
FETCH_BYTES = 2_000_000
FETCH_TIMEOUT_S = 20
RENDER_TIMEOUT_S = 45
JOB_BUDGET_S = 46         # Worker 중계는 50초 기다린다 — render 가 실패해도 이 안에서 가벼운 받기로 대신할 수 있을 때만
FALLBACK_MIN_S = 5
RENDER_MIN_MEM_MB = 220
LIGHTPANDA_MIN_MEM_MB = 120   # Lightpanda 만 — 이보다 적으면 render 를 하지 않는다
LIGHTPANDA_VERSION = "1.0.7"  # browser_install.sh 의 LP_VERSION 과 같아야 한다(시험이 본다)
MAX_ACTIONS = 10           # browse actions 최대 단계(2026-12-25 T16 — Worker 스키마 maxItems 와 같아야 한다)
MAX_ACTION_SELECTOR = 300
MAX_ACTION_TEXT = 2000
MAX_ACTION_WAIT_MS = 5000
MAX_ACTION_WAIT_TOTAL_MS = 10000   # 한 번의 browse 에서 기다리는 시간 합 상한
MAX_SCREENSHOTS = 1
MAX_SHOT_BYTES = 300_000   # PNG 한 장 상한(300KB → base64 400KB · DO 메시지 1MB 안)
ACTION_KINDS = ("click", "fill", "type", "press", "wait", "scroll", "select", "screenshot")
# 문서 → 마크다운(MarkItDown). 판은 browser_install.sh 의 MD_VERSION 과 같아야 한다(시험이 본다).
MARKITDOWN_VERSION = "0.1.10"
DOC_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}
DOC_EXT_TYPES = {v: k for k, v in DOC_TYPES.items()}
DOC_BYTES = 8_000_000     # 문서는 HTML 보다 크다 — 바꿀 수 있을 때만 이만큼 받는다
MD_TIMEOUT_S = 20         # 받기(20초) + 바꾸기(20초) < JOB_BUDGET_S
MD_MIN_MEM_MB = 250       # 2026-12-24 실측 바꾸기 한 번 최고 메모리 164~168MB(magika 포함)
# JS 앱이 그려질 자리(빈 껍데기의 표시). 짧은 정적 페이지 끝의 분석용 <script> 하나로는 Chromium 을 띄우지 않는다
# (2026-12-09 실측: example.com 이 <script src=/s.js> 를 달자 매번 Chromium 으로 갔다).
MOUNT_HINT = re.compile(r"""id=["']?(root|app|__next|__nuxt|svelte|main-app)["'\s>]|<app-root|ng-version=|data-reactroot""", re.I)
SHELL_MAX_TEXT = 300      # 이보다 짧고 마운트 자리가 있으면 껍데기
SHELL_EMPTY_TEXT = 40     # 이보다 짧고 스크립트가 있으면 마운트 자리가 없어도 껍데기
JS_HINT = re.compile(r"enable javascript|javascript (is )?(required|disabled)|자바스크립트|you need to enable", re.I)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 pickle-4ai"
_OFF = ("0", "false", "no", "off")


# ------------------------------------------------------------------ 주소 검사

def _host_ips(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    return sorted({i[4][0] for i in infos})


def url_ok(url: str, resolve=_host_ips) -> tuple[bool, str]:
    """(통과, 까닭). 공인 주소가 아니면 막는다."""
    try:
        u = urllib.parse.urlsplit(str(url))
    except ValueError:
        return False, "bad_url"
    if u.scheme not in ("http", "https"):
        return False, "scheme"
    if not u.hostname or u.username or u.password:
        return False, "host"
    try:
        port = u.port
    except ValueError:
        return False, "port"
    if port is not None and not (1 <= port <= 65535):
        return False, "port"
    host = u.hostname.rstrip(".").lower()
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        return False, "private_host"
    try:
        literal = ipaddress.ip_address(host)
        ips = [str(literal)]
    except ValueError:
        ips = resolve(host)
        if not ips:
            return False, "dns"
    for ip in ips:
        try:
            a = ipaddress.ip_address(ip.split("%")[0])
        except ValueError:
            return False, "dns"
        if not a.is_global or a.is_multicast:
            return False, "private_ip"
    return True, ""


# ------------------------------------------------------------------ HTML → 글

_SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "object", "canvas", "head"}
_BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "nav", "aside", "ul", "ol", "li",
          "table", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "form", "dl", "dt", "dd",
          "figure", "figcaption", "details", "summary", "br", "hr"}


class _Text(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.out: list[str] = []
        self.title: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip = 0
        self._in_title = False
        self._a: list | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
            return
        if tag in _SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in _BLOCK:
            self.out.append("\n")
        if tag == "li":
            self.out.append("- ")
        elif tag in ("h1", "h2", "h3"):
            self.out.append("# ")
        elif tag in ("td", "th"):
            self.out.append(" ")  # 표 칸 — 배치용 표(뉴스 목록 등)에 구분자를 넣으면 토큰만 는다
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                self._a = [urllib.parse.urljoin(self.base, href), []]

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
            return
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in _BLOCK:
            self.out.append("\n")
        if tag == "a" and self._a is not None:
            text = " ".join("".join(self._a[1]).split())[:100]
            if text and len(self.links) < MAX_LINKS * 3:
                self.links.append((text, self._a[0]))
            self._a = None

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "hr") and not self._skip:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)
            return
        if self._skip:
            return
        self.out.append(data)
        if self._a is not None:
            self._a[1].append(data)


def tidy(text: str) -> str:
    text = re.sub(r"[ \t\f\v ​]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(src: str, base: str = "") -> dict:
    p = _Text(base)
    try:
        p.feed(src)
        p.close()
    except Exception:  # noqa: BLE001 - 깨진 HTML 도 받은 데까지는 쓴다
        pass
    seen, links = set(), []
    for text, href in p.links:
        if href in seen:
            continue
        seen.add(href)
        links.append([text, href])
        if len(links) >= MAX_LINKS:
            break
    return {"title": " ".join("".join(p.title).split())[:200], "text": tidy("".join(p.out)), "links": links}


# ------------------------------------------------------------------ fetch

class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, check):
        super().__init__()
        self.check = check

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        ok, why = self.check(newurl)
        if not ok:
            raise urllib.error.URLError(f"blocked_redirect:{why}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _charset(ctype: str, head: bytes) -> str:
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", head, re.I)
    if not m:
        return "utf-8"
    cs = m.group(1)
    return (cs.decode("ascii", "ignore") if isinstance(cs, bytes) else cs) or "utf-8"


def app_shell(text: str, html: str) -> bool:
    """글이 거의 없고 스크립트가 그리는 페이지인가 — 그때만 Chromium 이 값을 한다."""
    n = len((text or "").strip())
    if n >= SHELL_MAX_TEXT or "<script" not in html.lower():
        return False
    return n < SHELL_EMPTY_TEXT or bool(MOUNT_HINT.search(html[:200000]))


def doc_kind(ctype: str, url: str) -> tuple[str, str] | None:
    """(mimetype, 확장자) — MarkItDown 으로 바꿀 문서면. 형식이 octet-stream · 비었으면 주소 끝 확장자로 본다."""
    low = (ctype or "").split(";")[0].strip().lower()
    if low in DOC_TYPES:
        return low, DOC_TYPES[low]
    if low in ("", "application/octet-stream", "binary/octet-stream", "application/x-download"):
        path = urllib.parse.urlsplit(str(url)).path.lower()
        for ext, mime in DOC_EXT_TYPES.items():
            if path.endswith(ext):
                return mime, ext
    return None


def fetch_page(url: str, check=url_ok, opener=None, max_bytes: int = FETCH_BYTES,
               timeout: float = FETCH_TIMEOUT_S, environ=None, convert=None) -> dict:
    ok, why = check(url)
    if not ok:
        return {"ok": False, "error": f"blocked:{why}"}
    opener = opener or urllib.request.build_opener(_SafeRedirect(check))
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,application/json;q=0.8,*/*;q=0.3",
        "Accept-Language": "ko,en;q=0.8"})
    t0 = time.time()
    kind = None
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            final = resp.geturl()
            ctype = resp.headers.get("content-type", "")
            kind = doc_kind(ctype, final) if markitdown_python(environ) else None
            if kind:
                max_bytes = max(max_bytes, DOC_BYTES)
            body = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        status, final, ctype = exc.code, url, exc.headers.get("content-type", "") if exc.headers else ""
        try:
            body = exc.read(max_bytes + 1)
        except OSError:
            body = b""
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return {"ok": False, "error": f"fetch:{str(reason)[:80]}"}
    truncated = len(body) > max_bytes
    body = body[:max_bytes]
    out = {"ok": True, "status": status, "final_url": final, "content_type": ctype.split(";")[0][:60],
           "bytes": len(body), "via": "fetch", "ms": int((time.time() - t0) * 1000)}
    low = ctype.lower()
    if kind and status < 400:
        # openxmlformats 형식 이름에는 'xml' 이 들어 있다 — 글 갈래보다 먼저 본다(zip 바이트를 글로 풀지 않게)
        if truncated:
            return {"ok": False, "error": f"doc_too_large:>{max_bytes // 1_000_000}MB", "status": status,
                    "final_url": final}
        res = (convert or convert_doc)(body, kind[0], kind[1], environ=environ)
        if not res.get("ok"):
            return {"ok": False, "error": str(res.get("error") or "doc_failed")[:120], "status": status,
                    "final_url": final}
        out.update({"title": str(res.get("title") or "")[:200], "text": tidy(str(res.get("text") or "")),
                    "links": [], "via": "fetch+markitdown", "doc": kind[1][1:]})
        out["ms"] = int((time.time() - t0) * 1000)
        out["text"] = out["text"][:MAX_TEXT]
        out["source_truncated"] = False
        return out
    text = body.decode(_charset(ctype, body[:2048]), "replace")
    if "html" in low or (not low and text.lstrip()[:15].lower().startswith(("<!doctype", "<html"))):
        out.update(html_to_text(text, final))
        out["js_hint"] = bool(JS_HINT.search(text[:200000])) and len(out["text"]) < 1500
        out["app_shell"] = app_shell(out["text"], text)
    elif low.startswith("text/") or "json" in low or ("xml" in low and "openxmlformats" not in low):
        out.update({"title": "", "text": tidy(text), "links": []})
    else:
        return {"ok": False, "error": f"unsupported_type:{out['content_type'] or '?'}", "status": status,
                "final_url": final}
    out["text"] = out["text"][:MAX_TEXT]
    out["source_truncated"] = truncated
    return out


# ------------------------------------------------------------------ 문서 → 마크다운 (MarkItDown)

_MD_CHILD = r"""
import io, json, sys
try:
    with open("/proc/self/oom_score_adj", "w") as fh:
        fh.write("1000")
except OSError:
    pass
mime, ext = sys.argv[1], sys.argv[2]
data = sys.stdin.buffer.read()
from markitdown import MarkItDown, StreamInfo
res = MarkItDown(enable_plugins=False).convert_stream(io.BytesIO(data), stream_info=StreamInfo(mimetype=mime, extension=ext))
sys.stdout.write(json.dumps({"ok": True, "title": res.title or "", "text": res.markdown or ""}, ensure_ascii=False))
"""


def _md_dir(env) -> Path:
    return _venv(env) / "md"


def markitdown_python(environ=None) -> str | None:
    """MarkItDown 이 깔린 파이썬. FOURAI_MARKITDOWN=0 이면 안 쓴다.
    FOURAI_MARKITDOWN_PYTHON > <브라우저 venv>/md/bin/python(설치 스크립트가 'ok' 를 남긴 때만)."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_MARKITDOWN", "1")).strip().lower() in _OFF:
        return None
    given = env.get("FOURAI_MARKITDOWN_PYTHON")
    if given:
        return given if Path(given).exists() else None
    py = _md_dir(env) / "bin" / "python"
    try:
        ok = (_md_dir(env) / "markitdown.status").read_text(encoding="utf-8").startswith("ok")
    except OSError:
        ok = False
    return str(py) if ok and py.exists() else None


def markitdown_state(environ=None) -> str:
    """ready · off · missing · 설치 스크립트가 남긴 까닭(pip_failed · selftest_failed …)."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_MARKITDOWN", "1")).strip().lower() in _OFF:
        return "off"
    if markitdown_python(env):
        return "ready"
    try:
        why = (_md_dir(env) / "markitdown.status").read_text(encoding="utf-8").strip().splitlines()[0][:60]
    except (OSError, IndexError):
        why = ""
    return why if why and not why.startswith("ok") else "missing"


def convert_doc(body: bytes, mime: str, ext: str, environ=None, timeout: float = MD_TIMEOUT_S) -> dict:
    """문서 바이트 → {ok, title, text}. 하위 프로세스(비밀 없는 환경 · 시한)에서 MarkItDown 을 돌린다."""
    env = os.environ if environ is None else environ
    py = markitdown_python(env)
    if not py:
        return {"ok": False, "error": "markitdown_missing"}
    mem = mem_available_mb()
    if mem is not None and mem < MD_MIN_MEM_MB:
        return {"ok": False, "error": f"low_memory:{mem}MB"}
    clean = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "LANG": "C.UTF-8"}
    try:
        proc = subprocess.Popen([py, "-I", "-c", _MD_CHILD, mime, ext], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean, start_new_session=True)
    except OSError as exc:
        return {"ok": False, "error": f"doc_spawn:{type(exc).__name__}"}
    try:
        out, err = proc.communicate(body, timeout=timeout)
    except subprocess.TimeoutExpired:
        _killpg(proc.pid)
        try:
            proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError):
            pass
        return {"ok": False, "error": "doc_timeout"}
    _killpg(proc.pid)
    try:
        res = json.loads((out or b"").decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        tail = (err or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        return {"ok": False, "error": f"doc_failed:{proc.returncode}:{tail[0][:100]}"}
    if not isinstance(res, dict) or not res.get("ok"):
        return {"ok": False, "error": "doc_bad_output"}
    res["text"] = str(res.get("text") or "")[:MAX_TEXT * 2]
    return res


# ------------------------------------------------------------------ render (Chromium)

def _venv(env) -> Path:
    return Path(env.get("FOURAI_BROWSER_VENV") or "~/.4ai-browser").expanduser()


def browser_python(environ=None) -> str | None:
    """Playwright 가 깔린 파이썬. FOURAI_BROWSER_PYTHON > ~/.4ai-browser/bin/python > 지금 파이썬(있으면)."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_BROWSER", "1")).strip().lower() in _OFF:
        return None
    given = env.get("FOURAI_BROWSER_PYTHON")
    if given:
        return given if Path(given).exists() else None
    venv = _venv(env) / "bin" / "python"
    if venv.exists():
        return str(venv)
    if importlib.util.find_spec("playwright") is not None:
        return sys.executable
    return None


def lightpanda_bin(environ=None) -> str | None:
    """Lightpanda 실행 파일. FOURAI_LIGHTPANDA=0 이면 안 쓴다. FOURAI_LIGHTPANDA_BIN > <venv>/bin/lightpanda."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_LIGHTPANDA", "1")).strip().lower() in _OFF:
        return None
    given = env.get("FOURAI_LIGHTPANDA_BIN")
    path = Path(given) if given else _venv(env) / "bin" / "lightpanda"
    return str(path) if path.is_file() and os.access(path, os.X_OK) else None


def lightpanda_state(environ=None) -> str:
    """ready · off · missing · 설치 스크립트가 남긴 까닭(unsupported:glibc… · sha_mismatch · download_failed …)."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_LIGHTPANDA", "1")).strip().lower() in _OFF:
        return "off"
    if lightpanda_bin(env):
        return "ready"
    try:
        why = (_venv(env) / "lightpanda.status").read_text(encoding="utf-8").strip().splitlines()[0][:60]
    except (OSError, IndexError):
        why = ""
    return why if why and not why.startswith("ok") else "missing"


def mem_available_mb(meminfo: str | None = None) -> int | None:
    path = meminfo or os.environ.get("FOURAI_MEMINFO") or "/proc/meminfo"
    try:
        with open(path) as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def clean_actions(actions) -> list[dict]:
    """허용된 동작만(클릭 · 입력 · 키 · 기다림 · 스크롤 · 고르기 · 스크린샷), 최대 MAX_ACTIONS 개.

    render_page 안의 마지막 방어다(모르는 동작은 버리고 시한 값은 자른다). MCP 경계에서는 validate_actions 가
    더 엄격하게 먼저 거른다 — 형식이 틀리면 조용히 버리지 않고 구조화된 실패를 돌려준다.
    """
    out = []
    for a in actions if isinstance(actions, list) else []:
        if not isinstance(a, dict) or len(out) >= MAX_ACTIONS:
            continue
        if isinstance(a.get("click"), str) and a["click"].strip():
            out.append({"click": a["click"][:MAX_ACTION_SELECTOR]})
        elif isinstance(a.get("fill"), list) and len(a["fill"]) == 2 and all(isinstance(x, str) for x in a["fill"]):
            out.append({"fill": [a["fill"][0][:MAX_ACTION_SELECTOR], a["fill"][1][:MAX_ACTION_TEXT]]})
        elif isinstance(a.get("type"), list) and len(a["type"]) == 2 and all(isinstance(x, str) for x in a["type"]):
            out.append({"type": [a["type"][0][:MAX_ACTION_SELECTOR], a["type"][1][:MAX_ACTION_TEXT]]})
        elif isinstance(a.get("press"), str):
            out.append({"press": a["press"][:40]})
        elif isinstance(a.get("wait"), (int, float)) and not isinstance(a.get("wait"), bool):
            out.append({"wait": max(0, min(MAX_ACTION_WAIT_MS, int(a["wait"])))})
        elif isinstance(a.get("scroll"), (int, float)) and not isinstance(a.get("scroll"), bool):
            out.append({"scroll": max(1, min(10, int(a["scroll"])))})
        elif isinstance(a.get("select"), list) and len(a["select"]) == 2 and all(isinstance(x, str) for x in a["select"]):
            out.append({"select": [a["select"][0][:MAX_ACTION_SELECTOR], a["select"][1][:200]]})
        elif a.get("screenshot") is True:
            out.append({"screenshot": True})
    return out


def _action_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v  # bool · NaN 제외


def validate_actions(actions) -> tuple[list[dict], str]:
    """MCP 경계의 엄격한 actions 검사 — (단계 목록, 까닭). 까닭이 비어 있지 않으면 실행하지 않는다.

    · list 만 · 최대 MAX_ACTIONS 단계(넘으면 거부 — 조용히 자르지 않는다)
    · 단계마다 허용 동작(ACTION_KINDS) 한 가지만 든 객체
    · wait ≤ MAX_ACTION_WAIT_MS · 합 ≤ MAX_ACTION_WAIT_TOTAL_MS · scroll 1~10 · screenshot 은 True 한 장까지
    """
    if not isinstance(actions, list):
        return [], "bad_actions:not_list"
    if len(actions) > MAX_ACTIONS:
        return [], f"too_many_actions:{len(actions)}>{MAX_ACTIONS}"
    out, waits, shots = [], 0, 0
    for i, a in enumerate(actions):
        if not isinstance(a, dict) or len(a) != 1:
            return [], f"bad_actions:{i}:shape"
        kind, val = next(iter(a.items()))
        if kind not in ACTION_KINDS:
            return [], f"bad_actions:{i}:unknown"
        if kind == "click":
            if not isinstance(val, str) or not val.strip() or len(val) > MAX_ACTION_SELECTOR:
                return [], f"bad_actions:{i}:click"
            out.append({"click": val})
        elif kind in ("fill", "type"):
            if (not isinstance(val, (list, tuple)) or len(val) != 2 or not all(isinstance(x, str) for x in val)
                    or not val[0].strip() or len(val[0]) > MAX_ACTION_SELECTOR or len(val[1]) > MAX_ACTION_TEXT):
                return [], f"bad_actions:{i}:{kind}"
            out.append({kind: [val[0], val[1]]})
        elif kind == "press":
            if not isinstance(val, str) or not val.strip() or len(val) > 40:
                return [], f"bad_actions:{i}:press"
            out.append({"press": val})
        elif kind == "wait":
            if not _action_num(val) or val < 0 or val > MAX_ACTION_WAIT_MS:
                return [], f"bad_actions:{i}:wait"
            waits += int(val)
            if waits > MAX_ACTION_WAIT_TOTAL_MS:
                return [], f"actions_too_slow:{waits}>{MAX_ACTION_WAIT_TOTAL_MS}"
            out.append({"wait": int(val)})
        elif kind == "scroll":
            if not _action_num(val) or val != int(val) or not (1 <= int(val) <= 10):
                return [], f"bad_actions:{i}:scroll"
            out.append({"scroll": int(val)})
        elif kind == "select":
            if (not isinstance(val, (list, tuple)) or len(val) != 2 or not all(isinstance(x, str) for x in val)
                    or not val[0].strip() or len(val[0]) > MAX_ACTION_SELECTOR or len(val[1]) > 200):
                return [], f"bad_actions:{i}:select"
            out.append({"select": [val[0], val[1]]})
        elif kind == "screenshot":
            if val is not True:
                return [], f"bad_actions:{i}:screenshot"
            shots += 1
            if shots > MAX_SCREENSHOTS:
                return [], f"too_many_screenshots:{shots}>{MAX_SCREENSHOTS}"
            out.append({"screenshot": True})
    if not out:
        return [], "bad_actions:empty"
    return out, ""


def _run_render(cmd, stdin_text: str, timeout: float, cwd: str) -> subprocess.CompletedProcess:
    """browser_render.py 를 자기 세션에서 돌리고, 시한이 지나면 자손 전부(Playwright 드라이버 · Chromium 이 다른
    프로세스 묶음이어도)를 끝낸다 — 예전 subprocess.run(timeout) 은 파이썬 하나만 죽여 고아를 남겼다(2026-12-12 steal 재발).
    정상으로 끝나도 같은 묶음에 남은 자손이 있으면 치운다."""
    from . import reaper as RP
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, cwd=cwd, start_new_session=True)
    try:
        out, err = proc.communicate(stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        RP.kill_tree(proc.pid, wait_s=1.0)  # 살아 있을 때 자손을 ppid 사슬로 찾아 끈다
        _killpg(proc.pid)
        try:
            proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError):
            pass
        raise
    _killpg(proc.pid)  # 정상 끝 — 같은 묶음에 남은 자손(드라이버 등)을 치운다. 따로 묶음을 만든 브라우저는 reaper 몫
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _killpg(pgid: int) -> None:
    import signal
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (OSError, AttributeError):
        pass


def render_page(url: str, actions=None, check=url_ok, environ=None, run=subprocess.run,
                timeout: float = RENDER_TIMEOUT_S) -> dict:
    ok, why = check(url)
    if not ok:
        return {"ok": False, "error": f"blocked:{why}"}
    py = browser_python(environ)
    if not py:
        return {"ok": False, "error": "browser_missing"}
    lp = lightpanda_bin(environ)
    engines = ["lightpanda", "chromium"] if lp else ["chromium"]
    mem = mem_available_mb()
    if mem is not None and mem < RENDER_MIN_MEM_MB:
        if not lp or mem < LIGHTPANDA_MIN_MEM_MB:
            return {"ok": False, "error": f"low_memory:{mem}MB"}
        engines = ["lightpanda"]  # Chromium 을 띄울 메모리는 없다 — 가벼운 쪽만
    job = {"url": url, "actions": clean_actions(actions), "max_text": MAX_TEXT, "max_links": MAX_LINKS,
           "engines": engines}
    if lp:
        job["lightpanda"] = lp
    t0 = time.time()
    try:
        if run is subprocess.run:
            cp = _run_render([py, "-I", str(HERE / "browser_render.py")], json.dumps(job), timeout, str(HERE))
        else:
            cp = run([py, "-I", str(HERE / "browser_render.py")], input=json.dumps(job), capture_output=True,
                     text=True, timeout=timeout, cwd=str(HERE))
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "render_timeout"}
    except OSError as exc:
        return {"ok": False, "error": f"render_spawn:{type(exc).__name__}"}
    try:
        out = json.loads((cp.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        tail = (cp.stderr or "").strip().splitlines()[-1:] or [""]
        return {"ok": False, "error": f"render_failed:{cp.returncode}:{tail[0][:120]}"}
    if not isinstance(out, dict):
        return {"ok": False, "error": "render_bad_output"}
    out.setdefault("via", "chromium")
    out["ms"] = int((time.time() - t0) * 1000)
    if isinstance(out.get("text"), str):
        out["text"] = tidy(out["text"])[:MAX_TEXT]
    return out


def needs_render(res: dict) -> bool:
    if not res.get("ok") or res.get("doc"):
        return False  # 막힌 주소 · 받지 못하는 형식 · 문서(MarkItDown)는 Chromium 도 같다
    # 짧아도 스크립트 없는 정적 페이지는 그대로 — JS 앱 껍데기 · JS 요구 문구만 Chromium 으로
    return bool(res.get("js_hint")) or bool(res.get("app_shell")) or not (res.get("text") or "").strip()


def run_browse(args: dict, environ=None, fetch=fetch_page, render=render_page, clock=time.monotonic) -> dict:
    """mode 에 따라 fetch · render. auto 는 fetch 결과가 비었거나 JS 를 요구하면 render 로 넘어간다."""
    url = str((args or {}).get("url") or "")[:2000]
    mode = str((args or {}).get("mode") or "auto")
    actions = (args or {}).get("actions")
    if actions:
        actions, why = validate_actions(actions)
        if why:
            return {"ok": False, "error": why}
        mode = "render"
    if mode == "fetch":
        return fetch(url)
    if mode == "render":
        t0 = clock()
        res = render(url, actions, environ=environ)
        err = str(res.get("error") or "")
        left = JOB_BUDGET_S - (clock() - t0)
        if res.get("ok") and res.get("partial") and not actions and left >= FALLBACK_MIN_S \
                and len((res.get("text") or "").strip()) < SHELL_MAX_TEXT:
            alt = fetch(url, timeout=max(FALLBACK_MIN_S, min(FETCH_TIMEOUT_S, left)))
            if alt.get("ok") and len(alt.get("text") or "") > len(res.get("text") or ""):
                alt["note"] = "render 가 시한 안에 다 읽지 못함 — 가벼운 받기 결과가 더 길다"
                return alt
            return res
        if res.get("ok") or actions or err.startswith("blocked:"):
            return res
        if err != "browser_missing" and left < FALLBACK_MIN_S:
            return res
        alt = fetch(url, timeout=max(FALLBACK_MIN_S, min(FETCH_TIMEOUT_S, left)))
        if not alt.get("ok"):
            return res
        alt["note"] = ("chromium 미설치 — 가벼운 받기로 대신" if err == "browser_missing"
                       else f"render 실패({err[:80]}) — 가벼운 받기로 대신")
        return alt
    first = fetch(url)
    if not needs_render(first):
        return first
    second = render(url, None, environ=environ)
    if second.get("ok"):
        return second
    if first.get("ok"):
        first["note"] = f"render 실패({second.get('error')}) — 가벼운 받기 결과"
    return first


# ── 글 줄이기 · 원격 browse(Claude 세션용, 2026-12-10) ──────────────────────────────
# 사용자: "클로드는 효율적인 원격 웹브라우저 있으면 적용해줘" — Claude Code 세션은 이 CLI 하나로 웹을 글만 읽는다.
# find · max_chars 는 Worker browseResult 와 같은 규칙(일치 줄 앞뒤 한 줄, OR 낱말). 이 호기에 render 가 없고
# 슬롯 · 오라클 토큰이 있으면 Worker MCP browse(오라클 Lightpanda → Chromium)로 넘긴다.

def find_lines(text: str, find: str) -> tuple[str, int | None, list[str]]:
    """find 낱말(공백 · 쉼표 · | 로 OR)이 든 줄과 앞뒤 한 줄만. (글, 일치 줄 수, 낱말들)."""
    terms = [t for t in re.split(r"\s*[|,]\s*|\s+", str(find or "").lower()) if t][:10]
    if not terms:
        return text, None, []
    lines = text.split("\n")
    keep, matched = set(), 0
    for i, ln in enumerate(lines):
        low = ln.lower()
        if any(t in low for t in terms):
            matched += 1
            keep.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(lines))
    out, prev = [], -2
    for i in sorted(keep):
        if i != prev + 1 and out:
            out.append("…")
        if lines[i].strip():
            out.append(lines[i])
        prev = i
    return "\n".join(out), matched, terms


def filter_result(res: dict, find: str = "", max_chars: int = 1500, links: bool = False) -> dict:
    """run_browse 결과를 find · max_chars 로 줄인다(본문 text · 링크 links · 일치 수 find_matched · 잘림 cut)."""
    body = res.get("text") or ""
    total = len(body)
    matched, terms = None, []
    if find:
        body, matched, terms = find_lines(body, find)
    max_chars = max(200, min(int(max_chars or 1500), 12000))
    out = {k: res.get(k) for k in ("ok", "status", "via", "title", "final_url", "error", "note", "fallback", "peak_mb", "ms")}
    out.update(text=body[:max_chars], total_chars=total, cut=len(body) > max_chars, find_matched=matched)
    if links:
        ls = res.get("links") or []
        if terms:
            ls = [x for x in ls if any(t in f"{x[0]} {x[1]}".lower() for t in terms)]
        out["links"] = ls[:30]
    return out


def needs_remote(res: dict) -> bool:
    """이 호기에서 render 를 못 해 JS 페이지를 다 읽지 못했다(원격 browse 로 넘길 때)."""
    note = str(res.get("note") or "") + " " + str(res.get("error") or "")
    return "browser_missing" in note or "chromium 미설치" in note or (not res.get("ok") and "render" in note)


def remote_browse(bridge: str, token: str, args: dict, timeout: float = 60, opener=None) -> tuple[bool, str]:
    """Worker MCP browse 를 부른다 — (성공, 글). 토큰은 헤더로만, 글에 되돌리지 않는다."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "browse", "arguments": {k: v for k, v in args.items() if v not in (None, "", False)}}}).encode()
    req = urllib.request.Request(f"{bridge.rstrip('/')}/mcp", data=body, method="POST", headers={
        "content-type": "application/json", "accept": "application/json, text/event-stream",
        "authorization": f"Bearer {token}", "User-Agent": "pickle-AI-hub/1.0"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as resp:
            raw = resp.read(400_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return False, f"remote_http_{exc.code}"
    except Exception as exc:  # noqa: BLE001
        return False, f"remote_unreachable: {type(exc).__name__}"
    if raw.lstrip().startswith("event:") or "\ndata:" in raw:
        raw = "\n".join(ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:"))
    try:
        r = json.loads(raw).get("result") or {}
    except ValueError:
        return False, "remote_bad_json"
    text = "\n".join(c.get("text", "") for c in r.get("content") or [] if isinstance(c, dict))
    return (not r.get("isError")), text
