# -*- coding: utf-8 -*-
"""자동 업데이트 — 오라클이 동기화한 저장소 사본에서 허브 파일을 받아, 시험을 통과할 때만 바꾼다.

  python3 ~/4ai-hub/4ai.py selfupdate            # 바뀐 파일이 있으면 시험 → 교체 → 확인 → 실패 시 되돌림
  python3 ~/4ai-hub/4ai.py selfupdate --dry-run  # 무엇이 바뀔지만 본다

흐름
  1. 원본 = config.json 의 repo(오라클 크론이 main 으로 맞추는 저장소 사본) 아래 tools/4ai-hub
  2. DEPLOY_FILES 중 sha256 이 다른 파일만 고른다. 없으면 끝(action=none).
  3. 지금 파일 + 바뀐 파일로 임시 트리를 만들고 그 안에서 허브 단위 시험을 돌린다.
     시험은 빈 키 파일로 돌린다 — 실제 모델·중계를 부르지 않는다.
     실패하면 아무것도 바꾸지 않는다(action=rejected).
  4. 바뀔 파일을 .selfupdate/backup 에 떠 두고 파일마다 원자적으로 바꾼다.
  5. 바꾼 뒤 가져오기 확인(import)이 실패하면 백업으로 되돌린다(action=rolled_back).

경계: 키 파일·config.json·크론·상태 파일(state·pipeline·inbox)은 건드리지 않는다.

멈춤 진단 · 자가 복구(2026-12-08)
  2026-12-06 21:44Z 뒤로 오라클 설치본이 한 번도 바뀌지 않았다 — 10분 크론과 매시 동기화가 selfupdate 를
  띄우는데도 selfupdate.jsonl 에 기록이 하나도 없었다(rejected 조차). 기록 없이 끝나는 길은 잠금이 잡혀
  있을 때(busy)와 프로세스가 기록 전에 죽을 때뿐이다. 그래서
  · 시험을 시작할 때 `testing` 을 먼저 적는다 — 그 뒤 죽으면 공개 상태(hub.last_selfupdate)에 남는다.
  · 잠금이 잡혀 있으면 잡은 프로세스(pid · 나이 · selfupdate 여부)를 `busy` 로 적는다.
  · 잡은 것이 STALE_LOCK_S 보다 오래된 selfupdate 프로세스면(정상 실행은 timeout 900 안에 끝난다)
    그 프로세스 묶음만 멈추고 이어 간다(`stale_lock_cleared`). 다른 프로세스는 건드리지 않는다.
  · 시험은 자기 프로세스 묶음에서 돌리고, 시한이 지나면 묶음째 끝낸다 — 남은 자식이 출력 관을 쥐고
    있어도 기다림이 끝나지 않는 일이 없게.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# 오라클 ~/4ai-hub 에 놓이는 파일(설치 스크립트 deploy/install_oracle.py 도 이 목록을 쓴다).
DEPLOY_FILES = [
    "4ai.py", "README.md", "BRIDGE_SPEC.md",
    "four_ai_hub/__init__.py", "four_ai_hub/schema.py", "four_ai_hub/consensus.py",
    "four_ai_hub/reward.py", "four_ai_hub/store.py", "four_ai_hub/service.py",
    "four_ai_hub/server.py", "four_ai_hub/bridge.py", "four_ai_hub/guide.py",
    "four_ai_hub/memory.py", "four_ai_hub/pipeline.py", "four_ai_hub/selfupdate.py",
    # 한도 장부 연결 — 저장소 tools/resilience 를 읽는다(없으면 예전처럼 돈다).
    "four_ai_hub/ledger.py", "four_ai_hub/lease.py", "four_ai_hub/doctor.py", "four_ai_hub/digest.py",
    "four_ai_hub/gemini_watch.py", "four_ai_hub/heal.py", "four_ai_hub/handoff.py", "four_ai_hub/routine.py", "four_ai_hub/usage.py",
    # 협업 판(service.py 가 불러온다). 2026-12-10 목록에서 빠져 임시 트리 시험이 막혔다(rejected) — 아래 시험이 다시 막는다.
    "four_ai_hub/board.py", "four_ai_hub/solo.py",
    # 호기 상태 푸셔(CPU 는 steal 뺀 우리 몫) — 허브가 ~/pickle-memory/tools/ 에 맞춰 끼운다(four_ai_hub.pusher). 2026-12-10.
    "fleet_push.py", "four_ai_hub/pusher.py",
    # 정각 원탁(매시 00분, LLM 호출 0)과 그 크론 줄을 허브가 스스로 넣는 것. 2026-12-12.
    "four_ai_hub/hourly.py", "four_ai_hub/cronsync.py",
    # 고아 수거(시한에 잘린 브라우저 · 멈춘 회차가 steal 을 키우지 않게) — 2026-12-12.
    "four_ai_hub/reaper.py",
    # oracle-webcheck — 헤드리스 Chromium 진단 CLI + API 서버(systemd). 허브가 스스로 설치 · 검증한다. 2026-12-13.
    "four_ai_hub/webcheck_setup.py", "webcheck/install.sh", "webcheck/oracle_webcheck.py", "webcheck/webcheck_api.py",
    "adapters/__init__.py", "adapters/base.py", "adapters/pickle_adapter.py",
    "adapters/gemini_adapter.py", "adapters/openai_adapter.py", "adapters/anthropic_adapter.py",
    "adapters/relay_adapter.py", "adapters/copilot_adapter.py",
    # 상주 워커 — gemini(3/4) 즉시 제출과 pickle(4/4) 즉시 완주. 예전에는 목록에 없어 오라클 사본이
    # 갱신되지 않았다. 워커는 코드가 바뀌면 스스로 다시 뜬다(gemini_worker.Reloader).
    "gemini_worker.py", "pickle_turn.py",
    # 원격 브라우저 · 캐글 · 공용 기억 메모 중계(Worker Durable Object ↔ 오라클 WebSocket). 2026-12-08.
    "relay_worker.py", "browser_render.py", "browser_install.sh",
    "four_ai_hub/wsclient.py", "four_ai_hub/browse.py", "four_ai_hub/kaggle_run.py", "four_ai_hub/relay.py",
    "tests/helpers.py", "tests/test_schema.py", "tests/test_consensus.py", "tests/test_reward.py",
    "tests/test_store_round.py", "tests/test_adapters.py", "tests/test_server.py",
    "tests/test_guide.py", "tests/test_bridge.py", "tests/test_pipeline.py", "tests/test_e2e_bridge.py",
    "tests/test_realtime.py", "tests/test_selfupdate.py",
    "tests/test_pickle_turn.py", "tests/test_gemini_worker.py", "tests/test_ledger.py", "tests/test_lease.py", "tests/test_doctor.py", "tests/test_digest.py", "tests/test_slot_health.py", "tests/test_gemini_watch.py",
    "tests/test_heal.py", "tests/test_handoff.py",
    "tests/test_wsclient.py", "tests/test_browse.py", "tests/test_relay.py", "tests/test_kaggle_run.py",
    "tests/test_copilot.py", "tests/test_routine.py", "tests/test_usage.py", "tests/test_board.py", "tests/test_solo.py",
    "tests/test_pusher.py", "tests/test_hourly.py", "tests/test_reaper.py", "tests/test_webcheck.py",
]

STALE_LOCK_S = 20 * 60  # selfupdate 의 바깥 시한(timeout 900)보다 넉넉히 길게

SMOKE = "import four_ai_hub.service, four_ai_hub.pipeline, four_ai_hub.bridge, four_ai_hub.selfupdate"


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def plan(source: Path, target: Path, files=None) -> dict:
    files = list(files or DEPLOY_FILES)
    missing = [f for f in files if _sha(source / f) is None]
    changed = [f for f in files if f not in missing and _sha(source / f) != _sha(target / f)]
    return {"changed": changed, "missing_source": missing}


def _copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".su-", dir=str(dst.parent))
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        shutil.copymode(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _hermetic_env(workdir: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("FOURAI_")}
    empty = workdir / "empty-keys.env"
    empty.write_text("", encoding="utf-8")
    env["FOURAI_KEYS"] = str(empty)
    env["FOURAI_RELAY_STATE"] = str(workdir / "relay-state.json")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _tail(text: str, n: int = 600) -> str:
    return (text or "")[-n:]


def _log(target: Path, record: dict) -> None:
    record = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
    try:
        with open(target / "selfupdate.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _proc_age_s(pid: int) -> float | None:
    """리눅스 /proc 으로 프로세스 나이(초). 모르면 None."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        start_ticks = int(stat.rsplit(")", 1)[1].split()[19])
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        return max(0.0, uptime - start_ticks / os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError, IndexError):
        return None


def lock_holder(lock_path: Path, proc_locks: str = "/proc/locks") -> dict | None:
    """flock 을 쥔 프로세스 — {pid, age_s, selfupdate}. 리눅스가 아니거나 못 찾으면 None."""
    try:
        st = os.stat(lock_path)
        lines = Path(proc_locks).read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        parts = line.split()
        if "->" in parts or len(parts) < 6 or parts[1] != "FLOCK":
            continue  # '->' 는 기다리는 쪽
        try:
            pid = int(parts[4])
            ino = int(parts[5].rsplit(":", 1)[1])
        except (ValueError, IndexError):
            continue
        if ino != st.st_ino or pid <= 0:
            continue
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            argv = []
        names = [Path(a.decode("utf-8", "replace")).name for a in argv if a]
        age = _proc_age_s(pid)
        return {"pid": pid, "age_s": int(age) if age is not None else None,
                "selfupdate": "4ai.py" in names and "selfupdate" in names}
    return None


def _stale(holder: dict | None) -> bool:
    return bool(holder and holder.get("selfupdate") and holder.get("pid") != os.getpid()
                and (holder.get("age_s") or 0) >= STALE_LOCK_S)


def clear_stale(holder: dict, kill=os.killpg, getpgid=os.getpgid, sleep=None) -> bool:
    """오래 멈춘 selfupdate 프로세스 묶음만 끝낸다(TERM → 5초 → KILL)."""
    import signal
    import time
    sleep = sleep or time.sleep
    if not _stale(holder):
        return False
    try:
        pgid = getpgid(holder["pid"])
        kill(pgid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        return True  # 이미 없다
    for _ in range(10):
        sleep(0.5)
        try:
            kill(pgid, 0)
        except (OSError, ProcessLookupError):
            return True
    try:
        kill(pgid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    return True


def _run_bounded(cmd, cwd: str, env: dict, timeout: int) -> subprocess.CompletedProcess:
    """자기 프로세스 묶음에서 돌리고, 시한이 지나면 묶음째 끝낸다(남은 자식이 관을 쥐어도 기다리지 않는다)."""
    import signal
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _take_lock(lock) -> bool:
    try:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except ImportError:  # pragma: no cover - 오라클은 리눅스
        return True
    except OSError:
        return False


def apply(source: Path, target: Path, files=None, python: str = sys.executable,
          test_timeout: int = 300, dry_run: bool = False, run=subprocess.run) -> dict:
    source, target = Path(source), Path(target)
    files = list(files or DEPLOY_FILES)
    if not (source / "4ai.py").exists():
        return {"ok": False, "action": "no_source", "source": str(source)}
    work = target / ".selfupdate"
    work.mkdir(parents=True, exist_ok=True)
    lock = open(work / "lock", "w")
    try:
        if not _take_lock(lock):
            holder = lock_holder(work / "lock")
            if _stale(holder) and not dry_run:
                cleared = clear_stale(holder)
                _log(target, {"ok": False, "action": "stale_lock_cleared" if cleared else "stale_lock",
                              "holder": holder})
                import time
                for _ in range(20):
                    if _take_lock(lock):
                        break
                    time.sleep(0.5)
                else:
                    return {"ok": False, "action": "busy", "holder": holder}
            else:
                if not dry_run:
                    _log(target, {"ok": True, "action": "busy", "holder": holder})
                return {"ok": True, "action": "busy", "holder": holder}

        p = plan(source, target, files)
        if p["missing_source"]:
            out = {"ok": False, "action": "no_source", "missing": p["missing_source"][:5]}
            _log(target, out)
            return out
        if not p["changed"]:
            return {"ok": True, "action": "none"}
        if dry_run:
            return {"ok": True, "action": "would_update", "changed": p["changed"]}

        # 3) 임시 트리에서 시험
        staging = work / "staging"
        shutil.rmtree(staging, ignore_errors=True)
        for f in files:
            src = source / f if f in p["changed"] else target / f
            if src.exists():
                (staging / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, staging / f)
        env = _hermetic_env(work)
        # 여기서 죽으면(시한 · 메모리 부족 · 강제 종료) 이 기록이 마지막으로 남아 원격에서 보인다.
        _log(target, {"ok": None, "action": "testing", "changed": p["changed"], "pid": os.getpid()})
        test_cmd = [python, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]
        try:
            if run is subprocess.run:
                res = _run_bounded(test_cmd, str(staging), env, test_timeout)
            else:
                res = run(test_cmd, cwd=str(staging), env=env, capture_output=True, text=True,
                          timeout=test_timeout)
            passed, detail = res.returncode == 0, _tail(res.stderr)
        except subprocess.TimeoutExpired:
            passed, detail = False, "test_timeout"
        if not passed:
            out = {"ok": False, "action": "rejected", "changed": p["changed"], "tests": detail}
            _log(target, out)
            return out

        # 4) 백업 후 교체
        backup = work / "backup"
        shutil.rmtree(backup, ignore_errors=True)
        absent = []
        for f in p["changed"]:
            if (target / f).exists():
                (backup / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target / f, backup / f)
            else:
                absent.append(f)
        for f in p["changed"]:
            _copy_atomic(source / f, target / f)

        # 5) 확인 — 실패하면 되돌린다
        try:
            smoke = run([python, "-c", SMOKE], cwd=str(target), env=env,
                        capture_output=True, text=True, timeout=60)
            smoke_ok, smoke_detail = smoke.returncode == 0, _tail(smoke.stderr, 300)
        except subprocess.TimeoutExpired:
            smoke_ok, smoke_detail = False, "smoke_timeout"
        if not smoke_ok:
            for f in p["changed"]:
                if f in absent:
                    (target / f).unlink(missing_ok=True)
                elif (backup / f).exists():
                    _copy_atomic(backup / f, target / f)
            out = {"ok": False, "action": "rolled_back", "changed": p["changed"], "smoke": smoke_detail}
            _log(target, out)
            return out
        shutil.rmtree(staging, ignore_errors=True)
        out = {"ok": True, "action": "updated", "changed": p["changed"]}
        _log(target, out)
        return out
    finally:
        lock.close()


def restart_serve(target: Path, run=subprocess.run) -> str:
    """교체 뒤 상주 로컬 서버(`4ai.py serve`)가 새 코드로 돌게 한다.

    ensure-serve.sh 가 있을 때만 한다(그 스크립트가 다시 띄우는 책임을 진다). STOPPED 면 건드리지 않는다.
    """
    target = Path(target)
    ensure = target / "ensure-serve.sh"
    if (target / "STOPPED").exists() or not ensure.exists():
        return "skipped"
    try:
        run(["pkill", "-f", f"{target}/4ai.py serve"], capture_output=True, text=True, timeout=20)
        res = run([str(ensure)], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "failed"
    return "restarted" if res.returncode == 0 else "failed"


def build_id(root: Path, files=None) -> str | None:
    """배포 파일 묶음의 지문 12자리 — 설치본과 저장소 사본이 같은 코드인지 한눈에 비교한다."""
    h = hashlib.sha256()
    seen = 0
    for f in sorted(files or DEPLOY_FILES):
        digest = _sha(Path(root) / f)
        seen += digest is not None
        h.update(f"{f}\0{digest or '-'}\n".encode("utf-8"))
    return h.hexdigest()[:12] if seen else None


def last_event(target: Path) -> dict | None:
    """selfupdate.jsonl 마지막 기록(updated · rejected · rolled_back · no_source)의 요약만."""
    try:
        with open(Path(target) / "selfupdate.jsonl", "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 8192))
            lines = [ln for ln in fh.read().decode("utf-8", "replace").splitlines() if ln.strip()]
        rec = json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict):
        return None
    return {"at": rec.get("at"), "action": rec.get("action"), "ok": rec.get("ok"),
            "changed": len(rec.get("changed") or [])}


def build_info(target: Path, source: Path | None = None) -> dict:
    """state.json 의 `hub` 절 — 원격(get_4ai_state)에서 배포 · 자동 업데이트를 확인하는 근거.

    경로 · 시험 출력은 싣지 않는다(공개 상태에 나가므로 지문과 결과만).
    """
    target = Path(target)
    src = Path(source) if source else source_dir(target)
    build = build_id(target)
    source_build = build_id(src) if src.is_dir() else None
    in_sync = (build == source_build) if (build and source_build) else None
    info = {
        "build": build,
        "source_build": source_build,
        "in_sync": in_sync,
        "last_selfupdate": last_event(target),
    }
    if in_sync is False:  # 저장소 사본이 언제 바뀌었나 — 의사가 '설치 대기'를 마지막 설치가 아니라 이때부터 잰다
        info["source_at"] = source_changed_at(src)
    return info


def source_changed_at(src: Path) -> str | None:
    newest = 0.0
    for rel in DEPLOY_FILES:
        try:
            newest = max(newest, (Path(src) / rel).stat().st_mtime)
        except OSError:
            continue
    return datetime.fromtimestamp(newest, timezone.utc).isoformat(timespec="seconds") if newest else None


_OFF = ("0", "off", "no", "false")
AUTO_COOLDOWN_S = 60 * 60  # 같은 원본 지문으로는 1시간에 한 번만 시도(시험 실패가 10분마다 되풀이되지 않게)


def auto_spawn(target: Path, source: Path | None = None, spawn=None, environ=None,
               now: datetime | None = None) -> dict:
    """설치본이 저장소 사본과 다르면 `selfupdate --restart-serve` 를 분리된 백그라운드로 띄운다.

    10분 크론(`round` · `mirror`)이 부른다. 2026-12-07 06:38 KST 실측: 저장소 사본은 `e45ab37`
    (PR #40)인데 설치본은 그 전 빌드였다 — 동기화 스크립트는 selfupdate 를 부르지 않아 '동기화 ≠ 배포'.
    교체는 여전히 `apply`(임시 트리 시험 → 원자적 교체 → import 확인 → 실패 시 되돌림)가 맡는다.
    끄기: FOURAI_SELFUPDATE=0, 또는 설치본에 STOPPED · NO_SELFUPDATE 파일.
    """
    target = Path(target)
    env = os.environ if environ is None else environ
    if not ((target / "4ai.py").is_file() and (target / "config.json").is_file()):
        return {"action": "not_installed"}
    if (str(env.get("FOURAI_SELFUPDATE", "1")).strip().lower() in _OFF
            or (target / "STOPPED").exists() or (target / "NO_SELFUPDATE").exists()):
        return {"action": "disabled"}
    source = Path(source) if source else source_dir(target)
    if not (source / "4ai.py").is_file():
        return {"action": "no_source"}
    p = plan(source, target)
    info = {"build": build_id(target), "source_build": build_id(source), "changed": len(p["changed"])}
    if p["missing_source"]:
        return {"action": "no_source", **info}
    if not p["changed"]:
        return {"action": "none", **info}

    work = target / ".selfupdate"
    work.mkdir(parents=True, exist_ok=True)
    try:  # 이미 selfupdate 가 돌고 있으면 또 띄우지 않는다(apply 가 같은 잠금을 잡는다)
        import fcntl
        with open(work / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lock, fcntl.LOCK_UN)
    except ImportError:  # pragma: no cover - 오라클은 리눅스
        pass
    except OSError:
        holder = lock_holder(work / "lock")
        if not _stale(holder):
            return {"action": "busy", "holder": holder, **info}
        # 오래 멈춘 selfupdate 가 잠금을 쥐고 있다 — 새로 띄운 apply 가 그것을 끝내고 이어 간다.

    now = now or datetime.now(timezone.utc)
    mark_path = work / "auto.json"
    try:
        mark = json.loads(mark_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mark = {}
    last = mark.get("at")
    try:
        age = (now - datetime.fromisoformat(last)).total_seconds() if last else None
    except (TypeError, ValueError):
        age = None
    if mark.get("source_build") == info["source_build"] and age is not None and 0 <= age < AUTO_COOLDOWN_S:
        return {"action": "cooldown", "retry_in_s": int(AUTO_COOLDOWN_S - age), **info}

    cmd = [sys.executable, "-B", str(source / "4ai.py"), "selfupdate",
           "--source", str(source), "--target", str(target), "--restart-serve"]
    if shutil.which("timeout"):
        cmd = ["timeout", "900"] + cmd
    if shutil.which("nice"):
        cmd = ["nice", "-n", "19"] + cmd
    spawn = spawn or subprocess.Popen
    try:
        with open(target / "selfupdate.log", "a", encoding="utf-8") as log:
            spawn(cmd, cwd=str(target), stdin=subprocess.DEVNULL, stdout=log,
                  stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as exc:
        return {"action": "spawn_failed", "error": type(exc).__name__, **info}
    mark_path.write_text(json.dumps({"source_build": info["source_build"],
                                     "at": now.isoformat(timespec="seconds")}) + "\n", encoding="utf-8")
    return {"action": "started", **info}


def source_dir(hub_root: Path) -> Path:
    """config.json 의 repo(저장소 사본) 아래 tools/4ai-hub. 설정이 없으면 기본 경로."""
    repo = ""
    try:
        repo = json.loads((hub_root / "config.json").read_text(encoding="utf-8")).get("repo") or ""
    except (OSError, ValueError):
        pass
    repo = repo or os.environ.get("FOURAI_REPO") or "~/pickle-memory/repo"
    return Path(repo).expanduser() / "tools" / "4ai-hub"
