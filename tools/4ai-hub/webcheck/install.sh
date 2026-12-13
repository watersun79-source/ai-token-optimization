#!/usr/bin/env bash
# oracle-webcheck 설치 · 검증 — 오라클 호기에서 허브가 스스로 돌린다(four_ai_hub.webcheck_setup, SSH 없이).
#   bash webcheck/install.sh [지문]
# 하는 일
#   1) 진단: 아키텍처 · CPU 수 · 메모리 · 스왑 · OS · glibc · sudo · 디스크 → webcheck/diag.json
#   2) 브라우저 venv(~/.4ai-browser): Playwright + Chromium headless shell 이 없으면 browser_install.sh(의존 패키지는
#      비밀번호 없는 sudo 가 될 때만 apt), 그 위에 fastapi · uvicorn
#   3) API 키: ~/.4ai-keys.env 에 ORACLE_WEBCHECK_API_KEY 가 없을 때만 새로 만든다(600). 값은 어디에도 출력하지 않는다.
#   4) CLI: /usr/local/bin/oracle-webcheck (sudo 가 없으면 ~/.local/bin/oracle-webcheck)
#   5) 서비스: /etc/systemd/system/oracle-webcheck.service — enable + restart(재부팅 뒤에도 뜬다).
#      sudo 가 없으면 crontab @reboot 줄 + 지금 바로 띄우기로 대신한다.
#   6) 검증(엔진 Lightpanda 먼저): CLI 한 번(https://example.com — HTTP 200 + 제목 Example Domain) · curl 로 API 한 번
#      (키 있음 200 · 키 없음 401) · systemctl 상태 → webcheck/verify.log
#   7) 공개 요약 webcheck/state.json — 허브 상태(hub.webcheck)와 호기 보고(note)가 이것을 읽는다. 비밀값 없음.
set -u
umask 022
HERE="$(cd "$(dirname "$0")" && pwd)"
HUB="$(dirname "$HERE")"
FP="${1:-}"
VENV="${FOURAI_BROWSER_VENV:-$HOME/.4ai-browser}"
PY="$VENV/bin/python"
KEYS="${ORACLE_WEBCHECK_KEYS_FILE:-$HOME/.4ai-keys.env}"
KEY_NAME="ORACLE_WEBCHECK_API_KEY"
HOST="${ORACLE_WEBCHECK_HOST:-127.0.0.1}"
PORT="${ORACLE_WEBCHECK_PORT:-8790}"
UNIT_NAME="oracle-webcheck.service"
UNIT_PATH="${ORACLE_WEBCHECK_UNIT_DIR:-/etc/systemd/system}/$UNIT_NAME"
BIN_DIR="${ORACLE_WEBCHECK_BIN_DIR:-/usr/local/bin}"
TEST_URL="${ORACLE_WEBCHECK_TEST_URL:-https://example.com}"
VERIFY="$HERE/verify.log"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) webcheck_install: $*"; }

SUDO=""
if [ "${ORACLE_WEBCHECK_NO_SUDO:-0}" != "1" ] && sudo -n true 2>/dev/null; then SUDO="sudo -n"; fi

# ---------------------------------------------------------------- 1) 진단
python3 - "$HERE/diag.json" "$HOME" "$([ -n "$SUDO" ] && echo true || echo false)" <<'PY'
import json, os, platform, shutil, sys
out, home, sudo = sys.argv[1], sys.argv[2], sys.argv[3] == "true"
mem = {}
try:
    for line in open("/proc/meminfo"):
        k, v = line.split(":", 1)
        mem[k] = int(v.split()[0]) // 1024
except (OSError, ValueError):
    pass
osname = ""
try:
    for line in open("/etc/os-release"):
        if line.startswith("PRETTY_NAME="):
            osname = line.split("=", 1)[1].strip().strip('"')
except OSError:
    pass
d = {"arch": platform.machine(), "cpus": os.cpu_count(), "kernel": platform.release(), "os": osname,
     "glibc": "-".join(platform.libc_ver()), "python3": platform.python_version(),
     "mem_total_mb": mem.get("MemTotal"), "mem_available_mb": mem.get("MemAvailable"),
     "swap_total_mb": mem.get("SwapTotal"), "swap_free_mb": mem.get("SwapFree"),
     "disk_free_mb": shutil.disk_usage(home).free // (1024 * 1024), "sudo": sudo}
json.dump(d, open(out, "w"), ensure_ascii=False)
PY
ARCH="$(uname -m)"
log "진단 $(tr -d '\n' < "$HERE/diag.json" | tr -s ' ')"

# ---------------------------------------------------------------- 2) 브라우저 venv + fastapi
if ! { [ -x "$PY" ] && "$PY" -c 'import playwright' 2>/dev/null; }; then
  log "Playwright 없음 — browser_install.sh 로 깐다"
  bash "$HUB/browser_install.sh" || log "browser_install.sh 실패(rc=$?)"
fi
if [ ! -x "$PY" ]; then
  log "브라우저 venv 없음 — 중단"; STAGE_FAIL="venv"
else
  if ! "$PY" -c 'import fastapi, uvicorn' 2>/dev/null; then
    log "fastapi · uvicorn 설치"
    "$PY" -m pip install -q --disable-pip-version-check "fastapi>=0.110,<1" "uvicorn>=0.29,<1" \
      || log "pip 실패(rc=$?)"
  fi
  # headless shell 이 이미 있으면 바로 끝난다(Lightpanda 가 안 될 때 대신 쓴다)
  "$PY" -m playwright install --only-shell chromium >/dev/null 2>&1 || log "playwright install chromium 실패(무시)"
  # 확인은 Lightpanda 기준(952MB 호기) — 없으면 고정 판을 sha256 확인 뒤 깐다(browser_install.sh lightpanda)
  if [ ! -x "$VENV/bin/lightpanda" ]; then
    log "Lightpanda 없음 — 깐다"
    bash "$HUB/browser_install.sh" lightpanda || log "Lightpanda 설치 실패(rc=$?) — Chromium 으로 확인"
  fi
  log "Lightpanda $("$VENV/bin/lightpanda" version 2>/dev/null || cat "$VENV/lightpanda.status" 2>/dev/null || echo 없음)"
fi

# ---------------------------------------------------------------- 3) API 키(값은 출력하지 않는다)
touch "$KEYS" && chmod 600 "$KEYS"
if ! grep -q "^${KEY_NAME}=." "$KEYS" 2>/dev/null; then
  (umask 077; printf '%s=%s\n' "$KEY_NAME" "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> "$KEYS")
  log "API 키 새로 만듦 → $KEYS 의 $KEY_NAME (값은 출력하지 않는다)"
  KEY_NEW=true
else
  KEY_NEW=false
fi
KEY_FP="$(grep "^${KEY_NAME}=" "$KEYS" | tail -1 | cut -d= -f2- | tr -d "'\"" | tr -d '\n' | sha256sum | cut -c1-8)"

# ---------------------------------------------------------------- 4) CLI
WRAP="#!/bin/sh
# oracle-webcheck — 허브가 놓은 파일(~/4ai-hub/webcheck/install.sh). 사용: oracle-webcheck [URL] [--json]
exec \"$PY\" -I \"$HERE/oracle_webcheck.py\" \"\$@\"
"
CLI=""
if [ -n "$SUDO" ]; then
  if printf '%s' "$WRAP" | $SUDO tee "$BIN_DIR/oracle-webcheck" >/dev/null && $SUDO chmod 755 "$BIN_DIR/oracle-webcheck"; then
    CLI="$BIN_DIR/oracle-webcheck"
  fi
fi
if [ -z "$CLI" ]; then
  mkdir -p "$HOME/.local/bin"
  printf '%s' "$WRAP" > "$HOME/.local/bin/oracle-webcheck" && chmod 755 "$HOME/.local/bin/oracle-webcheck" \
    && CLI="$HOME/.local/bin/oracle-webcheck"
fi
log "CLI ${CLI:-설치 실패}"

# ---------------------------------------------------------------- 5) 서비스
SERVICE="none"
UNIT="[Unit]
Description=oracle-webcheck — headless Chromium health API (4ai-hub)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$(id -un)
WorkingDirectory=$HERE
Environment=ORACLE_WEBCHECK_HOST=$HOST
Environment=ORACLE_WEBCHECK_PORT=$PORT
Environment=ORACLE_WEBCHECK_KEYS_FILE=$KEYS
ExecStart=$PY -I $HERE/webcheck_api.py
Restart=on-failure
RestartSec=5
Nice=10
MemoryMax=650M
TasksMax=256
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
"
if [ -n "$SUDO" ] && command -v systemctl >/dev/null 2>&1; then
  if printf '%s' "$UNIT" | $SUDO tee "$UNIT_PATH" >/dev/null \
      && $SUDO systemctl daemon-reload && $SUDO systemctl enable "$UNIT_NAME" >/dev/null 2>&1 \
      && $SUDO systemctl restart "$UNIT_NAME"; then
    SERVICE="systemd"
  else
    log "systemd 등록 실패"
  fi
fi
if [ "$SERVICE" = "none" ]; then
  # sudo 가 없으면: 재부팅 때 crontab @reboot 로 띄우고, 지금은 바로 띄운다
  START="env ORACLE_WEBCHECK_HOST=$HOST ORACLE_WEBCHECK_PORT=$PORT ORACLE_WEBCHECK_KEYS_FILE=$KEYS nohup nice -n 10 $PY -I $HERE/webcheck_api.py >> $HERE/api.log 2>&1 &"
  CUR="$(crontab -l 2>/dev/null || true)"
  if ! printf '%s\n' "$CUR" | grep -q "webcheck_api.py"; then
    { [ -n "$CUR" ] && printf '%s\n' "$CUR"; echo "# 4ai-hub oracle-webcheck API — 재부팅 때 띄운다(webcheck/install.sh)"; echo "@reboot sleep 30; $START"; } | crontab - \
      && log "crontab @reboot 줄 추가"
  fi
  pkill -f "$HERE/webcheck_api.py" 2>/dev/null; sleep 1
  ( cd "$HERE" && eval "setsid $START" ) && SERVICE="cron_reboot"
fi
log "서비스 $SERVICE ($HOST:$PORT)"

# ---------------------------------------------------------------- 6) 검증
: > "$VERIFY"
vlog() { echo "$*" | tee -a "$VERIFY"; }
vlog "== $(date -u +%Y-%m-%dT%H:%M:%SZ) oracle-webcheck verify ($(hostname -s 2>/dev/null) $ARCH)"
vlog "\$ oracle-webcheck $TEST_URL"
CLI_OUT="$("${CLI:-false}" "$TEST_URL" 2>&1)"; CLI_RC=$?
printf '%s\n' "$CLI_OUT" | tee -a "$VERIFY"
vlog "(exit $CLI_RC)"
[ -s /tmp/oracle_webcheck.png ] && vlog "$(ls -l /tmp/oracle_webcheck.png | awk '{print $5" bytes "$NF}')"

API_UP=false
for _ in $(seq 1 30); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" 2>/dev/null)"
  if [ "$code" = "401" ] || [ "$code" = "200" ] || [ "$code" = "503" ]; then API_UP=true; break; fi
  sleep 1
done
vlog "\$ curl -s -H 'X-API-Key: ***' 'http://127.0.0.1:$PORT/health/browser?url=$TEST_URL'"
API_BODY="$(grep "^${KEY_NAME}=" "$KEYS" | tail -1 | cut -d= -f2- | tr -d "'\"" \
  | sed 's/^/X-API-Key: /' | curl -s --max-time 60 -H @- -w '\nHTTP %{http_code}' \
    "http://127.0.0.1:$PORT/health/browser?url=$TEST_URL" 2>&1)"
printf '%s\n' "$API_BODY" | tee -a "$VERIFY"
API_CODE="$(printf '%s\n' "$API_BODY" | awk '/^HTTP /{print $2}' | tail -1)"
vlog "\$ curl -s 'http://127.0.0.1:$PORT/health/browser?url=$TEST_URL'   # 키 없이"
NOKEY_CODE="$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "http://127.0.0.1:$PORT/health/browser?url=$TEST_URL")"
vlog "HTTP $NOKEY_CODE"
if [ "$SERVICE" = "systemd" ]; then
  vlog "\$ systemctl is-enabled $UNIT_NAME; systemctl is-active $UNIT_NAME"
  SVC_ENABLED="$(systemctl is-enabled "$UNIT_NAME" 2>&1)"; SVC_ACTIVE="$(systemctl is-active "$UNIT_NAME" 2>&1)"
  vlog "$SVC_ENABLED $SVC_ACTIVE"
  # 재부팅 뒤에도 떠야 한다 — enabled · active 가 아니면 그대로 적어 FAIL 로 보이게
  { [ "$SVC_ENABLED" = "enabled" ] && [ "$SVC_ACTIVE" = "active" ]; } || SERVICE="systemd_${SVC_ENABLED}_${SVC_ACTIVE}"
  vlog "$(systemctl show "$UNIT_NAME" -p MainPID -p MemoryCurrent -p NRestarts 2>/dev/null | tr '\n' ' ')"
fi

# ---------------------------------------------------------------- 7) 공개 요약
"$PY" - "$HERE" "$FP" "$CLI" "$CLI_RC" "$SERVICE" "$API_UP" "${API_CODE:-}" "$NOKEY_CODE" "$KEY_FP" "$KEY_NEW" \
  "$HOST" "$PORT" "$API_BODY" "$CLI_OUT" <<'PY' || python3 - "$HERE" "$FP" <<'PY2'
import json, sys, time, re
here, fp, cli, cli_rc, service, api_up, api_code, nokey, key_fp, key_new, host, port, api_body, cli_out = sys.argv[1:15]
diag = {}
try:
    diag = json.load(open(f"{here}/diag.json"))
except Exception:
    pass
api = {}
try:
    api = json.loads(api_body.rsplit("\nHTTP ", 1)[0])
except Exception:
    pass
m = re.search(r"http_code=(\S+) elapsed_sec=(\S+) title=(.*)", cli_out)
cli_res = {"rc": int(cli_rc) if cli_rc.lstrip("-").isdigit() else 1}
if m:
    cli_res.update({"http_code": None if m.group(1) == "None" else int(m.group(1)),
                    "elapsed_sec": float(m.group(2)) if m.group(2) != "None" else None,
                    "title": json.loads(m.group(3)) if m.group(3).startswith('"') else None})
e = re.search(r"engine=(\S+)", cli_out)
if e:
    cli_res["engine"] = e.group(1)
# 정상 = CLI 성공 · 키 넣은 API 200 · 키 없이 401 · systemd 상시 구동(요구 사항). sudo 가 없어 cron 으로 띄웠으면 FAIL 로 보인다.
ok = cli_res["rc"] == 0 and api_code == "200" and nokey == "401" and service == "systemd"
state = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "fp": fp, "ok": ok,
         "arch": diag.get("arch"), "mem_total_mb": diag.get("mem_total_mb"), "swap_total_mb": diag.get("swap_total_mb"),
         "sudo": diag.get("sudo"), "cli": cli or None, "cli_check": cli_res, "service": service,
         "listen": f"{host}:{port}", "api_up": api_up == "true",
         "api_check": {"http": int(api_code) if api_code.isdigit() else None,
                       **{k: api.get(k) for k in ("status", "http_code", "title", "elapsed_sec", "engine", "error")
                          if k in api}},
         "api_nokey_http": int(nokey) if nokey.isdigit() else None,
         "key_fp": key_fp, "key_new": key_new == "true"}
try:
    sys.path.insert(0, here.rsplit("/", 1)[0])
    from four_ai_hub.webcheck_setup import note
    state["note"] = note(state)
except Exception:
    pass
with open(f"{here}/state.json.tmp", "w") as fh:
    json.dump(state, fh, ensure_ascii=False)
import os
os.replace(f"{here}/state.json.tmp", f"{here}/state.json")
print(json.dumps(state, ensure_ascii=False))
PY
import json, sys, time, os
here, fp = sys.argv[1:3]
json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "fp": fp, "ok": False,
           "error": "summary_failed"}, open(f"{here}/state.json", "w"))
PY2
log "끝"
