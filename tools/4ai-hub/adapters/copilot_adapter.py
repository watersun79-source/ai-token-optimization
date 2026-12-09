# -*- coding: utf-8 -*-
"""Claude 칸 대체 경로 — GitHub Copilot CLI(`copilot -p`)에 같은 프롬프트를 보내 claude 차례를 채운다.

왜
  Claude Pro 가 2027-01-05 에 끝나면 claude_fire_watcher 가 깨우던 Claude 예약 작업도 멈춘다.
  Copilot CLI 는 GitHub 계정 하나로 돈다(Free 포함). 유료 플랜이면 Claude 모델을 고를 수 있고,
  Free 는 '자동 모델 선택만' 된다(2026-12 GitHub 문서) — 그때는 답한 모델이 Claude 가 아닐 수 있어
  제출의 model 에 `copilot:auto` 로 남긴다.

켜기 — 오라클 ~/.4ai-keys.env (피클이 넣는다. 값은 어디에도 출력하지 않는다)
  FOURAI_COPILOT=1
  COPILOT_GITHUB_TOKEN=github_pat_…   사람 계정 소유 fine-grained PAT, 권한은 'Copilot Requests' 하나
                                       (classic ghp_ 는 안 된다). `copilot login` 으로 했으면 대신
  FOURAI_COPILOT_AUTH=login
  FOURAI_COPILOT_MODEL=               비우면 자동 선택. 유료 플랜이면 예: claude-haiku-4.5
  FOURAI_COPILOT_DAILY=1              하루(KST) 상한
  FOURAI_COPILOT_MONTHLY=45           한 달(UTC) 상한 — 장부 quotas.json 의 copilot_claude 와 같은 값
  FOURAI_COPILOT_BIN=copilot          PATH 에 없으면 절대 경로
  FOURAI_COPILOT_TIMEOUT=120          1호기 크론 한도(300초) 안에 다른 차례와 함께 끝나게
  FOURAI_COPILOT_RETRY_H=6            실패한 뒤 쉬는 시간
  FOURAI_COPILOT_MIN_MEM_MB=300       남은 메모리가 이보다 적으면 부르지 않는다(1호기 952MB)

비용 · 안전
  · 부르기 *전에* 하루 · 달 수를 올린다 — 실패한 호출도 요청(크레딧)을 썼을 수 있다.
  · 하루 상한은 하루에 고르게: k 번째(0부터) 호출은 KST 하루의 k/상한 이 지난 뒤에만.
  · 실패하면 RETRY_H 시간 쉰다. 한도 · 크레딧 오류면 그날(KST) 끝까지, 인증 오류면 24시간.
    쉬는 동안 이 어댑터는 꺼진 것으로 보여 claude 차례는 예전 경로(예약 작업 Fire)로 돌아간다.
  · 도구는 못 쓰게 한다(셸 · 쓰기 · URL 거부, 사람에게 묻지 않음). 빈 임시 폴더에서 돌리고
    환경 변수도 최소(PATH · HOME · LANG · 토큰)만 넘긴다. 출력 원문 · 토큰은 상태 · 로그에 남기지 않는다.
  · 설치 검증 회차(FOURAI_RELAY_OFF=1)와 FOURAI_COPILOT_OFF=1 에서는 부르지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import base

KST = timezone(timedelta(hours=9))
STATE = "copilot-state.json"
DEFAULT_DAILY = 1
DEFAULT_MONTHLY = 45
DEFAULT_TIMEOUT_S = 120
DEFAULT_RETRY_H = 6.0
DEFAULT_MIN_MEM_MB = 300
AUTH_REST_S = 24 * 3600
DENY_TOOLS = ("shell", "write", "url")
_ON = ("1", "true", "yes", "on")
_SECRET = re.compile(r"(github_pat_|gh[opusr]_)[A-Za-z0-9_]+")
# 오류 분류 — 앞에서부터 처음 맞는 것. 원문은 버리고 이 낱말만 남긴다.
_KINDS = (
    ("copilot_quota", re.compile(r"quota|rate.?limit|\b429\b|credit|premium request|limit (?:reached|exceeded)"
                                 r"|exceeded|usage limit", re.I)),
    ("copilot_auth", re.compile(r"\b401\b|\b403\b|unauthori[sz]ed|authenticat|not logged in|log ?in|"
                                r"no (?:valid )?token|permission", re.I)),
    ("copilot_model", re.compile(r"model", re.I)),
    ("copilot_args", re.compile(r"unknown (?:option|argument)|invalid (?:option|argument)|error: option", re.I)),
)


def _on(value) -> bool:
    return str(value or "").strip().lower() in _ON


def _num(value, default: float, lo: float = 0.0) -> float:
    try:
        return max(lo, float(value)) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def state_path(keys_path=None) -> Path:
    env = os.environ.get("FOURAI_COPILOT_STATE")
    if env:
        return Path(env).expanduser()
    root = base.load_keys(keys_path).get("FOURAI_ROOT") or "~/4ai-hub"
    return Path(root).expanduser() / STATE


def mem_available_mb(path: str = "/proc/meminfo") -> int | None:
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def classify(text: str) -> str:
    for kind, pat in _KINDS:
        if pat.search(text or ""):
            return kind
    return "copilot_exit"


def _run(args, cwd, env, timeout):
    return subprocess.run(args, cwd=cwd, env=env, timeout=timeout, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, check=False)


class CopilotAdapter:
    name = "claude"
    kind = "live"

    def __init__(self, keys_path=None, state_file=None, clock=time.time, run=_run,
                 meminfo: str = "/proc/meminfo", which=shutil.which):
        self.keys_path = keys_path
        self._state_file = Path(state_file) if state_file else None
        self.clock = clock
        self.run = run
        self.meminfo = meminfo
        self.which = which

    # ── 설정 ───────────────────────────────────────────────────────────
    def _keys(self) -> dict[str, str]:
        return base.load_keys(self.keys_path)

    def state_file(self) -> Path:
        return self._state_file or state_path(self.keys_path)

    def _bin(self, keys) -> str | None:
        raw = keys.get("FOURAI_COPILOT_BIN") or "copilot"
        if "/" in raw:
            p = Path(raw).expanduser()
            return str(p) if p.is_file() and os.access(p, os.X_OK) else None
        return self.which(raw)

    def limits(self, keys=None) -> tuple[int, int]:
        keys = self._keys() if keys is None else keys
        return (int(_num(keys.get("FOURAI_COPILOT_DAILY"), DEFAULT_DAILY)),
                int(_num(keys.get("FOURAI_COPILOT_MONTHLY"), DEFAULT_MONTHLY)))

    # ── 상태(하루 · 달 수, 쉼) ────────────────────────────────────────
    def _state(self) -> dict:
        try:
            data = json.loads(self.state_file().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, state: dict) -> None:
        p = self.state_file()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            pass

    def _counts(self, state: dict, t: float) -> tuple[int, int]:
        dt = datetime.fromtimestamp(t, KST)
        day = dt.date().isoformat()
        month = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m")
        d = int(state.get("day_used") or 0) if state.get("day") == day else 0
        m = int(state.get("month_used") or 0) if state.get("month") == month else 0
        return d, m

    def why_not(self) -> str | None:
        """지금 부를 수 없는 이유(낱말) — None 이면 불러도 된다."""
        if _on(os.environ.get("FOURAI_COPILOT_OFF")) or _on(os.environ.get("FOURAI_RELAY_OFF")):
            return "off"
        keys = self._keys()
        if not _on(keys.get("FOURAI_COPILOT")):
            return "off"
        if keys.get("FOURAI_COPILOT_AUTH", "").strip().lower() != "login" \
                and not base.key_configured("COPILOT_GITHUB_TOKEN", self.keys_path):
            return "no_token"
        if not self._bin(keys):
            return "no_cli"
        t = self.clock()
        state = self._state()
        rest = state.get("rest_until")
        if isinstance(rest, (int, float)) and rest > t:
            return "resting"
        daily, monthly = self.limits(keys)
        d, m = self._counts(state, t)
        if m >= monthly:
            return "monthly_cap"
        if d >= daily:
            return "daily_cap"
        start = datetime.fromtimestamp(t, KST).replace(hour=0, minute=0, second=0, microsecond=0)
        if d and (t - start.timestamp()) / 86400.0 < d / max(1, daily):
            return "paced"
        need = int(_num(keys.get("FOURAI_COPILOT_MIN_MEM_MB"), DEFAULT_MIN_MEM_MB))
        have = mem_available_mb(self.meminfo)
        if have is not None and have < need:
            return "low_mem"
        return None

    def available(self) -> bool:
        return self.why_not() is None

    def _count(self, t: float) -> dict:
        state = self._state()
        d, m = self._counts(state, t)
        state.update({"day": datetime.fromtimestamp(t, KST).date().isoformat(), "day_used": d + 1,
                      "month": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m"),
                      "month_used": m + 1})
        self._save(state)
        return state

    def _finish(self, t: float, model: str, err: str | None, secs: float) -> None:
        state = self._state()
        state["last"] = {"at": datetime.fromtimestamp(t, KST).isoformat(timespec="minutes"),
                         "ok": not err, "err": err or "", "model": model, "secs": int(secs)}
        state.pop("rest_until", None)
        if err:
            keys = self._keys()
            if err == "copilot_quota":
                end = datetime.fromtimestamp(t, KST).replace(hour=0, minute=0, second=0, microsecond=0) \
                    + timedelta(days=1)
                state["rest_until"] = end.timestamp()
            elif err == "copilot_auth":
                state["rest_until"] = t + AUTH_REST_S
            else:
                state["rest_until"] = t + _num(keys.get("FOURAI_COPILOT_RETRY_H"), DEFAULT_RETRY_H) * 3600
        self._save(state)

    # ── 호출 ───────────────────────────────────────────────────────────
    def ask(self, prompt: str) -> tuple[str, str | None, str]:
        """프롬프트 하나 → (표준 출력, 오류 낱말 또는 None, 모델 표시). 부르기 전에 수를 올린다."""
        keys = self._keys()
        model = (keys.get("FOURAI_COPILOT_MODEL") or "").strip()
        label = "copilot:" + (model or "auto")
        binary = self._bin(keys)
        if not binary:
            return "", "copilot_no_cli", label
        t = self.clock()
        self._count(t)
        args = [binary, "-p", prompt, "-s", "--no-ask-user"]
        args += [f"--deny-tool={tool}" for tool in DENY_TOOLS]
        if model:
            args.append(f"--model={model}")
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR") if os.environ.get(k)}
        env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
        env["COPILOT_AUTO_UPDATE"] = "false"
        token = keys.get("COPILOT_GITHUB_TOKEN", "")
        if token and not token.startswith("(없음"):
            env["COPILOT_GITHUB_TOKEN"] = token
        timeout = _num(keys.get("FOURAI_COPILOT_TIMEOUT"), DEFAULT_TIMEOUT_S, lo=10)
        out, err = "", None
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="4ai-copilot-") as cwd:
            try:
                cp = self.run(args, cwd, env, timeout)
                out = cp.stdout or ""
                if cp.returncode != 0:
                    err = classify(_SECRET.sub("", f"{cp.stderr or ''}\n{out[-2000:]}"))
            except subprocess.TimeoutExpired:
                err = "copilot_timeout"
            except OSError:
                err = "copilot_no_cli"
        self._finish(t, label, err, time.monotonic() - t0)
        return out, err, label

    def propose(self, question: str, canonical: str, snippets: list[dict],
                handoff=None) -> dict | None:
        if not self.available():
            return None
        prompt = base.instruction(question, canonical, snippets, "claude",
                                  handoff.get("_text", "") if handoff else "")
        out, err, label = self.ask(prompt)
        if err:
            return {"agent": self.name, "mode": "live", "error": err}
        obj = base.extract_json(out)
        if not obj or not isinstance(obj.get("claims"), list) or not obj["claims"]:
            state = self._state()
            if isinstance(state.get("last"), dict):
                state["last"].update({"ok": False, "err": "copilot_no_json"})
                self._save(state)
            return {"agent": self.name, "mode": "live", "error": "copilot_no_json"}
        return {"agent": self.name, "mode": "live", "canonical_sha": canonical, "model": label,
                "claims": obj.get("claims") or [], "next_actions": obj.get("next_actions") or []}

    def check(self) -> dict:
        """설치 확인(피클용) — 요청 1회를 쓴다. 상한 · 쉼은 무시하지 않는다."""
        why = self.why_not()
        if why:
            return {"ok": False, "why_not": why}
        out, err, label = self.ask('JSON 하나만 출력한다: {"ok": true}')
        obj = base.extract_json(out) if not err else None
        ok = bool(obj and obj.get("ok") is True)
        return {"ok": ok, "model": label, **({"err": err} if err else {}),
                **({} if ok or err else {"err": "copilot_no_json"})}

    def public(self) -> dict | None:
        """허브 상태(/4ai/brief)용 — 켜졌을 때만. 실행마다 바뀌는 값(경과 초 · 남은 초)은 싣지 않는다."""
        keys = self._keys()
        if not _on(keys.get("FOURAI_COPILOT")):
            return None
        state = self._state()
        daily, monthly = self.limits(keys)
        d, m = self._counts(state, self.clock())
        last = state.get("last") if isinstance(state.get("last"), dict) else {}
        out = {"day_used": d, "daily": daily, "month_used": m, "monthly": monthly,
               "model": (keys.get("FOURAI_COPILOT_MODEL") or "auto").strip() or "auto"}
        if last:
            out["last"] = "ok" if last.get("ok") else (last.get("err") or "error")
            out["last_at"] = last.get("at", "")
        why = self.why_not()
        if why in ("no_token", "no_cli", "resting"):  # low_mem 은 분마다 오락가락해 상태 지문을 흔든다 — 싣지 않는다
            out["blocked"] = why
        return out
