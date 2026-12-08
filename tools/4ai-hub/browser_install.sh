#!/usr/bin/env bash
# 오라클 호기에 원격 브라우저(Playwright + Chromium headless shell)와 캐글 CLI 를 사용자 영역 venv 에 깐다.
# four_ai_hub.relay.ensure_browser 가 하루 한 번까지 분리 실행한다(flock · timeout · nice). 끄기: FOURAI_BROWSER_INSTALL=0.
# 시스템 패키지(python3-venv · Chromium 의존 라이브러리)는 비밀번호 없는 sudo 가 될 때만 깐다.
set -u
VENV="${FOURAI_BROWSER_VENV:-$HOME/.4ai-browser}"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) browser_install: $*"; }
SUDO=""
if sudo -n true 2>/dev/null; then SUDO="sudo -n"; fi

if [ ! -x "$VENV/bin/python" ]; then
  if ! python3 -m venv "$VENV" 2>/dev/null; then
    rm -rf "$VENV"
    if [ -n "$SUDO" ]; then
      log "python3-venv 설치"
      $SUDO apt-get update -q >/dev/null 2>&1 || true
      $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-venv >/dev/null 2>&1 || true
    fi
    python3 -m venv "$VENV" || { log "venv 실패"; exit 2; }
  fi
fi
"$VENV/bin/python" -m pip install -q --disable-pip-version-check --upgrade pip >/dev/null 2>&1 || true
"$VENV/bin/python" -m pip install -q --disable-pip-version-check playwright kaggle || { log "pip 실패"; exit 3; }
if [ -n "$SUDO" ]; then
  $SUDO "$VENV/bin/python" -m playwright install-deps chromium >/dev/null 2>&1 || log "install-deps 실패(무시하고 계속)"
fi
"$VENV/bin/python" -m playwright install --only-shell chromium || "$VENV/bin/python" -m playwright install chromium \
  || { log "chromium 내려받기 실패"; exit 4; }
"$VENV/bin/python" - <<'PY' || { log "시험 실패"; exit 5; }
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--disable-dev-shm-usage", "--disable-gpu"])
    page = b.new_page()
    page.set_content("<p>ok</p>")
    assert page.inner_text("p") == "ok"
    b.close()
print("chromium ok")
PY
log "완료 $("$VENV/bin/python" -c 'from importlib.metadata import version; print("playwright", version("playwright"))')"
