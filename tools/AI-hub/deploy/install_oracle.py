#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""4-AI 허브를 오라클 1·2호기에 배포한다.

  python3 tools/AI-hub/deploy/install_oracle.py files     # 파일·설정·안내문
  python3 tools/AI-hub/deploy/install_oracle.py cron      # 크론·상주 서버
  python3 tools/AI-hub/deploy/install_oracle.py test      # 단위 시험·회차·검증
  python3 tools/AI-hub/deploy/install_oracle.py all

경계: 기존 서비스(worker.py·a1-retry.sh·oracle_watch_agent.py·pickle-sync.sh·clone_agent.py)의
파일과 크론 줄은 건드리지 않는다. 새 블록만 `# AI-hub` 표식으로 덧붙인다.
"""
from __future__ import annotations

import json
import os
import secrets
import stat
import sys
from pathlib import Path

import paramiko

KEY = "/workspace/recovery/oracle-ssh/ssh-key-2026-12-02.key"
SRC = Path("/workspace/work/ai-token-optimization/tools/AI-hub")
TOKENS = Path("/workspace/recovery/4ai-tokens.md")
BRIDGE = "https://pickle-fleet-hub.watersun79.workers.dev"

HOSTS_FILE = Path("/workspace/recovery/oracle-ssh/hosts.env")


def _hosts() -> dict:
    """공인 IP 는 저장소에 두지 않는다 — 비공개 파일/환경변수에서 읽는다."""
    ips = {}
    try:
        for line in HOSTS_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, _, v = line.partition("=")
                ips[k.strip()] = v.strip()
    except OSError:
        pass
    return {
        "1": {"ip": ips.get("ORACLE_1_IP") or os.environ.get("ORACLE_1_IP", ""),
              "name": "pickle-always-free-1", "cron": "4-59/10 * * * *"},
        "2": {"ip": ips.get("ORACLE_2_IP") or os.environ.get("ORACLE_2_IP", ""),
              "name": "pickle-always-free-2", "cron": "9-59/10 * * * *"},
    }


HOSTS = {}

# 배포 파일 목록은 자동 업데이트(selfupdate)와 같은 한 곳에서 읽는다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai_hub.selfupdate import DEPLOY_FILES as FILES  # noqa: E402

ENSURE = """#!/bin/sh
# AI-hub 로컬 HTTP(127.0.0.1:8788)가 죽어 있으면 다시 띄운다. nice 19 로 부하 밴드를 건드리지 않는다.
set -u
HUB="$HOME/AI-hub"
if [ -f "$HUB/STOPPED" ]; then exit 0; fi
if ! /usr/bin/python3 - "$HUB" <<'PY' >/dev/null 2>&1
import socket, sys
s = socket.socket(); s.settimeout(2)
raise SystemExit(0 if s.connect_ex(("127.0.0.1", 8788)) == 0 else 1)
PY
then
  nohup nice -n 19 /usr/bin/python3 "$HUB/ai_hub_cli.py" serve --port 8788 >> "$HUB/serve.log" 2>&1 &
fi
"""


def conn(host: str) -> paramiko.SSHClient:
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, username="ubuntu", key_filename=KEY, timeout=20, banner_timeout=25)
    return c


def run(c: paramiko.SSHClient, cmd: str, timeout: int = 180) -> tuple[int, str]:
    _in, out, err = c.exec_command(cmd, timeout=timeout)
    text = out.read().decode("utf-8", "replace") + err.read().decode("utf-8", "replace")
    return out.channel.recv_exit_status(), text


def sftp_put(c: paramiko.SSHClient, local: Path, remote: str, mode: int = 0o644) -> None:
    sftp = c.open_sftp()
    try:
        d = os.path.dirname(remote)
        try:
            sftp.stat(d)
        except OSError:
            parts = d.split("/")
            cur = ""
            for p in parts:
                if not p:
                    continue
                cur += "/" + p
                try:
                    sftp.stat(cur)
                except OSError:
                    sftp.mkdir(cur)
        sftp.put(str(local), remote)
        sftp.chmod(remote, mode)
    finally:
        sftp.close()


def load_tokens() -> dict:
    if TOKENS.exists():
        try:
            data = json.loads(TOKENS.read_text(encoding="utf-8").split("\n\n")[-1])
            if isinstance(data, dict) and data.get("oracle"):
                return data
        except (ValueError, IndexError):
            pass
    data = {
        "oracle": secrets.token_hex(32),
        "chatgpt": secrets.token_hex(32),
        "gemini": secrets.token_hex(32),
        "claude": secrets.token_hex(32),
        "pickle": secrets.token_hex(32),
        "created_at": "2026-12-06",
    }
    TOKENS.write_text(
        "# 4-AI 허브 토큰 (비공개, 600)\n\n"
        "Worker 시크릿과 오라클 `~/.4ai-keys.env` 에만 넣는다. 공개 저장소·대화에 올리지 않는다.\n"
        "각 AI 에게는 자기 슬롯 토큰 하나만 준다.\n\n"
        + json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(TOKENS, 0o600)
    return data


def write_keys(c: paramiko.SSHClient, tokens: dict, tag: str) -> str:
    """~/.4ai-keys.env — 없으면 만들고, 있으면 비어 있는 항목만 채운다."""
    rc, cur = run(c, "cat ~/.4ai-keys.env 2>/dev/null || true")
    have = {}
    for line in cur.splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, _, v = line.partition("=")
            have[k.strip()] = v.strip()
    defaults = {
        "FOURAI_LIVE": "0",
        "GEMINI_API_KEY": "",
        "OPENAI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "FOURAI_GEMINI_MODEL": "gemini-2.0-flash",
        "FOURAI_OPENAI_MODEL": "gpt-4o-mini",
        "FOURAI_CLAUDE_MODEL": "claude-3-5-haiku-latest",
        "FOURAI_BRIDGE_URL": BRIDGE,
        "FOURAI_ORACLE_TOKEN": tokens["oracle"],
        "FOURAI_LOCAL_TOKEN": secrets.token_hex(24),
        "FOURAI_CHATGPT_TOKEN": tokens["chatgpt"],
        "FOURAI_GEMINI_TOKEN": tokens["gemini"],
        "FOURAI_CLAUDE_TOKEN": tokens["claude"],
        "FOURAI_PICKLE_TOKEN": tokens["pickle"],
        "FOURAI_ROOT": "/home/ubuntu/AI-hub",
        "FOURAI_REPO": "/home/ubuntu/pickle-memory/repo",
        "FOURAI_TURN_TIMEOUT_MIN": "30",
        "FOURAI_RELAY_URL": "",
        "FOURAI_RELAY_SECRET": "",
        "FOURAI_RELAY_AGENTS": "chatgpt,claude",
        "FOURAI_RELAY_MIN_INTERVAL_MIN": "60",
        "FOURAI_RELAY_RETRY_MIN": "10",
    }
    for k, v in defaults.items():
        if not have.get(k):
            have[k] = v
    body = "# 4-AI 허브 키 — 값은 서버 밖으로 내보내지 않는다. chmod 600.\n" + \
           "\n".join(f"{k}={v}" for k, v in have.items()) + "\n"
    sftp = c.open_sftp()
    with sftp.file("/home/ubuntu/.4ai-keys.env", "w") as fh:
        fh.write(body)
    sftp.chmod("/home/ubuntu/.4ai-keys.env", stat.S_IRUSR | stat.S_IWUSR)
    sftp.close()
    return "ok"


def deploy_files(c: paramiko.SSHClient, tag: str) -> str:
    run(c, "mkdir -p ~/AI-hub/ai_hub ~/AI-hub/adapters ~/AI-hub/tests")
    for rel in FILES:
        local = SRC / rel
        if not local.exists():
            return f"missing_local:{rel}"
        mode = 0o755 if rel == "ai_hub_cli.py" else 0o644
        sftp_put(c, local, f"/home/ubuntu/AI-hub/{rel}", mode)
    config = {"repo": "/home/ubuntu/pickle-memory/repo", "host": tag,
              "notes": "4-AI 허브. 키는 ~/.4ai-keys.env(600)."}
    sftp = c.open_sftp()
    with sftp.file("/home/ubuntu/AI-hub/config.json", "w") as fh:
        fh.write(json.dumps(config, ensure_ascii=False, indent=2) + "\n")
    with sftp.file("/home/ubuntu/AI-hub/ensure-serve.sh", "w") as fh:
        fh.write(ENSURE)
    sftp.chmod("/home/ubuntu/AI-hub/ensure-serve.sh", 0o755)
    sftp.close()
    return "ok"


def deploy_fleet_push(c: paramiko.SSHClient) -> str:
    """호기의 fleet_push.py 에 4ai_* 미러 필드를 넣는다(원본 보관 후 교체). 정본은 허브의 fleet_push.py —
    설치 뒤에는 허브가 selfupdate 크론마다 맞춰 끼운다(ai_hub.pusher)."""
    local = Path(__file__).resolve().parents[1] / "fleet_push.py"
    rc, _ = run(c, "cp -p ~/pickle-memory/tools/fleet_push.py ~/pickle-memory/tools/fleet_push.py.bak-4ai 2>/dev/null || true")
    sftp_put(c, local, "/home/ubuntu/pickle-memory/tools/fleet_push.py", 0o755)
    return "ok"


def deploy_cron(c: paramiko.SSHClient, tag: str) -> str:
    cron = HOSTS[tag]["cron"]
    if tag == "1":
        work = "round --pipeline --no-mock --bridge --quiet"
        # 중계 두 번(각 최대 60초) + Gemini + 마감 회차가 120초를 넘을 수 있다. 10분 간격이라 300초도 겹치지 않는다.
        limit = 300
    else:
        work = "mirror"
        limit = 120
    block = (
        "# AI-hub — 4-AI 통합 협업 허브(합의·강화학습). 기존 줄은 건드리지 않는다.\n"
        f"{cron} nice -n 19 timeout {limit} /usr/bin/python3 $HOME/AI-hub/ai_hub_cli.py {work} "
        ">> $HOME/AI-hub/cron.log 2>&1\n"
        "*/5 * * * * $HOME/AI-hub/ensure-serve.sh >/dev/null 2>&1\n"
        # 정각 원탁(매시 00분, LLM 호출 0) — 2호기는 1호기가 조용할 때만(--standby). 허브도 cronsync 로 스스로 넣는다.
        f"0 * * * * nice -n 19 timeout 240 /usr/bin/python3 $HOME/AI-hub/ai_hub_cli.py hourly{'' if tag == '1' else ' --standby'} "
        ">> $HOME/AI-hub/hourly.log 2>&1\n"
        # 자동 업데이트 — 저장소 사본(:05·:35 동기화) 뒤에 허브 파일을 시험 통과 시에만 교체·실패 시 되돌림.
        "20,50 * * * * nice -n 19 timeout 900 /usr/bin/python3 $HOME/AI-hub/ai_hub_cli.py selfupdate "
        ">> $HOME/AI-hub/selfupdate.log 2>&1\n"
        "@reboot sleep 25 && $HOME/AI-hub/ensure-serve.sh >/dev/null 2>&1\n"
    )
    rc, cur = run(c, "crontab -l 2>/dev/null || true")
    kept = [ln for ln in cur.splitlines()
            if "AI-hub" not in ln and "ensure-serve.sh" not in ln
            and not ln.strip().startswith("@reboot sleep 25")]
    tmp = "\n".join(kept).rstrip("\n") + "\n" + block
    sftp = c.open_sftp()
    with sftp.file("/home/ubuntu/.crontab.4ai", "w") as fh:
        fh.write(tmp)
    sftp.close()
    rc, out = run(c, "crontab /home/ubuntu/.crontab.4ai && rm -f /home/ubuntu/.crontab.4ai && crontab -l | tail -8")
    return out.strip() if rc == 0 else "cron_failed:" + out


def verify(c: paramiko.SSHClient, tag: str) -> str:
    parts = []
    rc, out = run(c, "cd ~/AI-hub && FOURAI_KEYS=/dev/null FOURAI_RELAY_STATE=/tmp/4ai-test-relay.json /usr/bin/python3 -m unittest discover -s tests -p 'test_*.py' 2>&1 | tail -4", timeout=300)
    parts.append(("tests", out.strip()))
    rc, out = run(c, "cd ~/AI-hub && /usr/bin/python3 ai_hub_cli.py init && FOURAI_RELAY_OFF=1 /usr/bin/python3 ai_hub_cli.py round --no-mock 2>&1 | tail -12", timeout=120)
    parts.append(("round", out.strip()))
    rc, out = run(c, "cd ~/AI-hub && /usr/bin/python3 ai_hub_cli.py verify", timeout=60)
    parts.append(("verify", out.strip()))
    rc, out = run(c, "cd ~/AI-hub && /usr/bin/python3 ai_hub_cli.py guide --write ~/AI-hub/4ai-join-guide.md && ls -l ~/AI-hub/4ai-join-guide.md", timeout=60)
    parts.append(("guide", out.strip()))
    rc, out = run(c, "~/AI-hub/ensure-serve.sh; sleep 3; curl -s http://127.0.0.1:8788/health; echo; tail -2 ~/AI-hub/serve.log 2>/dev/null", timeout=60)
    parts.append(("serve", out.strip()))
    rc, out = run(c, "tail -1 ~/pickle-load/reward.jsonl; crontab -l | grep -c AI-hub", timeout=30)
    parts.append(("load_cron", out.strip()))
    return json.dumps(dict(parts), ensure_ascii=False, indent=2)


def main(argv: list[str]) -> int:
    global HOSTS
    HOSTS = _hosts()
    step = argv[1] if len(argv) > 1 else "all"
    tokens = load_tokens()
    results = {}
    for tag, info in HOSTS.items():
        c = conn(info["ip"])
        try:
            res = {}
            if step in ("files", "all"):
                res["files"] = deploy_files(c, tag)
                res["keys"] = write_keys(c, tokens, tag)
                res["fleet_push"] = deploy_fleet_push(c)
            if step in ("cron", "all"):
                res["cron"] = deploy_cron(c, tag)
            if step in ("test", "all"):
                res["verify"] = json.loads(verify(c, tag))
            results[info["name"]] = res
        finally:
            c.close()
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
