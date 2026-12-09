#!/usr/bin/env bash
# 오라클 호기에 원격 브라우저(Playwright + Lightpanda + Chromium headless shell)와 캐글 CLI 를 사용자 영역 venv 에 깐다.
# four_ai_hub.relay.ensure_browser 가 하루 한 번까지 분리 실행한다(flock · timeout · nice). 끄기: FOURAI_BROWSER_INSTALL=0.
# 시스템 패키지(python3-venv · Chromium 의존 라이브러리)는 비밀번호 없는 sudo 가 될 때만 깐다.
# 인자 lightpanda: Chromium 이 이미 있는 호기에 Lightpanda 만 더 깐다(venv 가 있어야 한다).
# Lightpanda: 고정 판(LP_VERSION)의 공개 바이너리를 sha256 으로 확인해 쓴다. 고치지 않고 따로 띄운다(AGPL-3.0).
#   glibc 가 모자라면(x86_64 2.35 · aarch64 2.38) 받지 않고 $VENV/lightpanda.status 에 까닭만 남긴다 — Chromium 으로 계속.
set -u
VENV="${FOURAI_BROWSER_VENV:-$HOME/.4ai-browser}"
LP_VERSION="1.0.7"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) browser_install: $*"; }
SUDO=""
if sudo -n true 2>/dev/null; then SUDO="sudo -n"; fi

lp_status() { echo "$1" > "$VENV/lightpanda.status"; log "lightpanda: $1"; }

install_lightpanda() {
  case "$(uname -m)" in
    x86_64) arch=x86_64-linux; sha=955491863b0eec8c92a2093697205d331a8944174965ba3f772c67492e3a4d16; need=2.35 ;;
    aarch64|arm64) arch=aarch64-linux; sha=ab128c4ee3e4892781be117f0c1efe7ba00b71922fd12e507568ab4f48610511; need=2.38 ;;
    *) lp_status "unsupported:arch_$(uname -m)"; return 0 ;;
  esac
  have="$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}')"
  if [ -z "$have" ] || ! printf '%s\n%s\n' "$need" "$have" | sort -V -C; then
    lp_status "unsupported:glibc_${have:-unknown}<${need}"; return 0
  fi
  dest="$VENV/bin/lightpanda"
  if [ -x "$dest" ] && "$dest" version 2>/dev/null | grep -qx "$LP_VERSION"; then
    lp_status "ok $LP_VERSION"; return 0
  fi
  command -v curl >/dev/null 2>&1 || { lp_status "no_curl"; return 0; }
  part="$dest.part"
  rm -f "$part"
  if ! curl -fsSL --retry 2 --max-time 600 -o "$part" \
      "https://github.com/lightpanda-io/browser/releases/download/$LP_VERSION/lightpanda-$arch"; then
    rm -f "$part"; lp_status "download_failed"; return 0
  fi
  got="$(sha256sum "$part" | awk '{print $1}')"
  if [ "$got" != "$sha" ]; then rm -f "$part"; lp_status "sha_mismatch"; return 0; fi
  chmod 755 "$part"
  if ! "$part" version 2>/dev/null | grep -qx "$LP_VERSION"; then rm -f "$part"; lp_status "run_failed"; return 0; fi
  mv -f "$part" "$dest"
  lp_status "ok $LP_VERSION"
}

if [ "${1:-}" = "lightpanda" ]; then
  [ -x "$VENV/bin/python" ] || { log "venv 없음 — 전체 설치가 먼저"; exit 2; }
  install_lightpanda
  exit 0
fi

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
if [ "${FOURAI_LIGHTPANDA:-1}" != "0" ]; then install_lightpanda; fi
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
