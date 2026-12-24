"""다섯 단계: probe, prepare, launch, watch, collect.

원격에 보내는 것은 읽기 명령과 `fcl.runtime.remote`의 명령뿐이다. 인스턴스를 만들거나 없애는
명령은 없다.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from experiments.p1.remote.common import (
    FAILED,
    OK,
    RUN_NOT_OK,
    TIMED_OUT,
    UNSETTLED,
    Context,
    ToolResult,
    call_tool,
    last_json,
    write_atomic,
)
from experiments.p1.spk1.common import ids
from fcl.runtime.remote import jobs
from fcl.runtime.remote.connection import Connection, RemoteError, run_step
from fcl.runtime.manifest import DONE_NAME, is_run_id

# n2_first_measurement.md 3절의 읽기 일곱 가지. 보내는 글이 곧 명령이다.
PROBE_READS = (
    ("os_release", "cat /etc/os-release"),
    ("uname", "uname -r"),
    ("nvidia_smi", "nvidia-smi"),
    ("python3", "python3 --version"),
    ("nproc", "nproc"),
    ("free", "free -h"),
    ("df", "df -h"),
)
PREPARE_LOCK = "prepare.lock"
# 원격 도구의 fetch가 사본이 DONE과 다르다고 말하는 줄. 끝나지 않은 run의 중간 회수에서만 뺀다.
NOT_MATCHING_LINE = "fetch failed: the copy does not match DONE"
MARKER_OK = "회수 완료"
MARKER_NOT_OK = "회수 완료, run은 OK 아님"
MODEL_STEPS = (("environment", None), ("download_s135", "s135"), ("download_s360", "s360"))
TIMINGS_METHOD = (
    "원격 bootstrap을 모델 없이·135M·360M으로 나눠 불러 출력 줄 [bootstrap] <이름>의 시각"
    "(단조 시계)으로 쟀다. environment는 모델 없는 호출의 첫 줄부터 끝까지, download_*는 그 "
    "모델 호출의 download models 줄부터 다음 줄까지(받기와 파일 sha256 계산 포함), "
    "request_to_reachable은 --requested-at과 --reachable-at의 차이다. environment는 원격 "
    "폴더가 없거나 비어 있었을 때만, download_*는 그 모델의 cache 폴더가 없었을 때만 "
    "timings_s에 적는다."
)
_RELEASE = re.compile(r"\d+\.\d+(?:\.\d+)*[\w.+~-]*")


# --- probe -----------------------------------------------------------------------------------


def kernel_release(text: str) -> str | None:
    """`uname -r`의 글에서 kernel 판본만 고른다. host 이름 같은 다른 낱말은 버린다."""
    for word in text.split():
        if _RELEASE.fullmatch(word) and not re.fullmatch(r"\d+(\.\d+){3}", word):
            return word
    return None


def probe(context: Context) -> int:
    """설치 전에 일곱 가지를 읽는다. 하나가 실패하면 그 값은 null이고 이유가 남는다.

    `df`는 읽지 못하는 mount가 하나라도 있으면 나머지를 적고 0이 아닌 코드로 끝난다. 그때는
    적은 것을 값으로 두고 이유도 함께 남긴다.
    """
    with context.step("probe") as entry:
        values: dict[str, str | None] = {}
        errors: dict[str, str] = {}
        for key, script in PROBE_READS:
            values[key], reason = _read(context, key, script)
            if reason:
                errors[key] = reason
                partly = "다 " if values[key] is not None else ""
                context.warn(f"[probe] {key}를 {partly}읽지 못했다: {reason}")
        context.session.set_probe(values, errors)
        entry["values"], entry["errors"] = values, errors
        read = sum(value is not None for value in values.values())
        context.say(f"[probe] {len(PROBE_READS)}개 가운데 {read}개를 읽었다")
        entry["exit_code"] = OK if read else FAILED
        return entry["exit_code"]


def _read(context: Context, key: str, script: str) -> tuple[str | None, str | None]:
    try:
        done = context.remote(script)
    except OSError as error:
        return None, f"ssh를 돌리지 못했다: {error.strerror}"
    reason = None
    if done.returncode != 0:
        last = (done.stderr or "").strip().splitlines()[-1:]
        reason = context.redact(f"exit code {done.returncode}" + "".join(f": {x}" for x in last))
        if not (key == "df" and (done.stdout or "").strip()):
            return None, reason
    text = context.redact((done.stdout or "").strip() or (done.stderr or "").strip())
    if key == "uname":
        release = kernel_release(text)
        return release, None if release else "kernel 판본이 없는 출력이다"
    return (text, reason) if text else (None, "출력이 비었다")


# --- prepare ---------------------------------------------------------------------------------


def model_spec(base: ids.Base) -> str:
    return f"{base.model_id}@{base.revision}"


def _cache_name(base: ids.Base) -> str:
    return "models--" + base.model_id.replace("/", "--")


def precheck_script(connection: Connection) -> str:
    """준비 전의 읽기: venv와 코드 폴더, 작업 폴더에 항목이 있는가, run의 목록, 모델 cache.

    읽기 명령뿐이다.
    """
    lines = [
        f"d={shlex.quote(connection.remote_dir)}",
        'if [ -d "$d/venv" ]; then echo venv; fi',
        'if [ -n "$(ls -A "$d/code" 2>/dev/null)" ]; then echo code; fi',
        'if [ -n "$(ls -A "$d" 2>/dev/null)" ]; then echo work-dir-not-empty; fi',
        'if [ -e "$d/runs" ] && ! ls "$d/runs" >/dev/null 2>&1; then echo runs-unreadable; fi',
        'for entry in "$d"/runs/*; do',
        '  if [ -e "$entry" ] || [ -L "$entry" ]; then echo "run ${entry##*/}"; fi',
        "done",
    ]
    for key, base in ids.BASES.items():
        folder = f'"$d/hf/hub/{_cache_name(base)}"'
        lines.append(f'if [ -e {folder} ]; then echo "cache {key}"; fi')
    lines.append("echo end")
    return "\n".join(lines) + "\n"


def models_script(connection: Connection) -> str:
    """마지막 준비 뒤의 읽기: 두 모델의 받기 기록과 snapshot이 있는가."""
    lines = [f"d={shlex.quote(connection.remote_dir)}"]
    for key, base in ids.BASES.items():
        record = f'"$d/models/{base.model_id.replace("/", "--")}@{base.revision}.json"'
        snapshot = f'"$d/hf/hub/{_cache_name(base)}/snapshots/{base.revision}"'
        lines += [
            # `-f`는 link를 따라간다. HF cache의 snapshot은 blob을 가리키는 link다.
            f'weights=; for f in {snapshot}/*.safetensors; do [ -f "$f" ] && weights=1; done',
            f'if [ -f {record} ] && [ -f {snapshot}/config.json ] && [ -n "$weights" ]',
            f'then echo "present {key}"; else echo "missing {key}"; fi',
        ]
    lines.append("echo end")
    return "\n".join(lines) + "\n"


def _read_lines(context: Context, script: str, name: str) -> list[str]:
    """읽기 script 하나. 끝까지 돌지 않았으면 `RemoteError`."""
    done = run_step(context.runner, context.connection.ssh(script), name, capture=True)
    lines = done.stdout.splitlines()
    if not lines or lines[-1] != "end":
        raise RemoteError(f"{name}: 끝까지 읽지 못했다")
    return lines[:-1]


def run_state(context: Context, run_id: str) -> str | None:
    """원격 도구의 status가 말하는 state. 알아내지 못하면 None."""
    result = call_tool(context, ["status", "--run-id", run_id, "--tail", "0"])
    found = last_json(result) if result.code == 0 else None
    state = found.get("state") if found else None
    return state if state in ("done", "running", "lost", "invalid", "missing") else None


def _survey(context: Context) -> tuple[list[str], dict[str, str | None], dict[str, str | None]]:
    """준비 전 읽기와 run마다의 상태. prepare와 launch가 함께 쓴다.

    돌려주는 것은 읽은 줄, run마다의 상태, 끝났다고(state가 done) 확인되지 않은 것이다. runs
    폴더를 읽지 못하면 그것도 확인되지 않은 것이다.
    """
    found = _read_lines(context, precheck_script(context.connection), "준비 전 읽기")
    runs = [line[len("run "):] for line in found if line.startswith("run ")]
    states = {name: run_state(context, name) if is_run_id(name) else None for name in runs}
    busy = {name: state for name, state in states.items() if state != "done"}
    if "runs-unreadable" in found:
        busy["runs 폴더"] = None
    return found, states, busy


def _listed(busy: dict[str, str | None]) -> str:
    return ", ".join(f"{name}={state or '알 수 없음'}" for name, state in busy.items())


def _marks(result: ToolResult) -> list[tuple[float, str]]:
    head = "[bootstrap] "
    return [(at, line[len(head):]) for at, line in result.lines if line.startswith(head)]


def _span(marks: list[tuple[float, str]], name: str) -> float | None:
    for (start, found), (end, _) in zip(marks, marks[1:]):
        if found == name:
            return end - start
    return None


def prepare(
    context: Context,
    *,
    repo: str,
    requested_at: datetime | None = None,
    reachable_at: datetime | None = None,
) -> int:
    with context.step("prepare") as entry:
        lock = context.results / PREPARE_LOCK
        try:
            handle = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            context.warn(
                f"[prepare] 잠금 파일이 있다: {lock}. 다른 prepare가 도는 중일 수 있다. 그 파일에 "
                "적힌 PID의 프로세스가 없으면 파일을 지우고 다시 부른다."
            )
            entry["exit_code"] = FAILED
            return FAILED
        with os.fdopen(handle, "w") as stream:
            stream.write(f"pid={os.getpid()} started_at={entry['started_at']}\n")
        try:
            entry["exit_code"] = _prepare(context, entry, repo, requested_at, reachable_at)
        except RemoteError as error:
            context.warn(f"[prepare] {error}")
            entry["exit_code"] = FAILED
        finally:
            lock.unlink(missing_ok=True)
        return entry["exit_code"]


def _prepare(context, entry, repo, requested_at, reachable_at) -> int:
    found, states, busy = _survey(context)
    venv, code = "venv" in found, "code" in found
    held = "work-dir-not-empty" in found  # 앞선 준비가 남긴 것이 있으면 처음 잰 시간이 아니다.
    cached = {line.split()[1] for line in found if line.startswith("cache ")}
    entry["found"] = {"prepared": venv and code, "venv": venv, "work_dir_had_entries": held,
                      "run_states": states, "model_cache": sorted(cached)}  # fmt: skip
    if busy:
        context.warn(
            f"[prepare] 거부한다. 끝났다고 확인되지 않은 run이 있다: {_listed(busy)}. lost는 명령이 "
            "멈췄다는 뜻이 아니다. 새 run은 자동으로 띄우지 않는다."
        )
        return FAILED
    known = context.session.read()["timings_s"]
    if not venv and any(known.get(key) is not None for key, _ in MODEL_STEPS):
        context.warn(
            "[prepare] 새 인스턴스인데 이 결과 폴더의 session.json에 앞 준비의 시간이 있다. "
            "인스턴스가 바뀌었으면 새 결과 폴더를 쓴다."
        )
        return FAILED

    measured = entry["measured"] = {}
    if requested_at and reachable_at:
        seconds = round((reachable_at - requested_at).total_seconds(), 3)
        measured["request_to_reachable"] = {"seconds": seconds}
        context.session.set_timing("request_to_reachable", seconds)
    context.session.set_timings_method(TIMINGS_METHOD)
    for index, (key, base) in enumerate(MODEL_STEPS):
        command = ["bootstrap", "--variant", "cu128", "--repo", repo]
        if base:
            command += ["--model", model_spec(ids.BASES[base])]
        if index == len(MODEL_STEPS) - 1:  # 환경 사실과 모델 파일 hash를 한 번 가져온다.
            command += ["--results-dir", str(context.results)]
        context.say(f"[prepare] {key}")
        result = call_tool(context, command, echo=True)
        ended = context.clock()
        if result.code != 0:
            context.warn(f"[prepare] bootstrap이 {key}에서 실패했다")
            return FAILED
        marks = _marks(result)
        if base is None:
            seconds = ended - marks[0][0] if marks else None
            cold = not held
        else:
            seconds = _span(marks, "download models")
            cold = base not in cached
        seconds = None if seconds is None else round(seconds, 3)
        measured[key] = {"seconds": seconds, "cold": cold}
        if cold and seconds is not None:
            context.session.set_timing(key, seconds)
        commit = (last_json(result) or {}).get("commit")
        if commit:
            entry["code_commit"] = commit
            context.session.set_code_commit(commit)

    present = _read_lines(context, models_script(context.connection), "모델 확인")
    missing = [key for key in ids.BASES if f"present {key}" not in present]
    entry["models_missing"] = missing
    if missing:
        context.warn(f"[prepare] 마지막 준비 뒤에 모델이 없다: {', '.join(missing)}")
        return FAILED
    context.say("[prepare] 두 모델이 모두 있다")
    return OK


# --- launch ----------------------------------------------------------------------------------


def marker_path(results: Path, run_id: str, ok: bool) -> Path:
    return results / f"{run_id}.{'collected' if ok else 'collected-not-ok'}"


def local_traces(results: Path, run_id: str) -> list[str]:
    """이 run id로 앞서 회수한 흔적. 있으면 새 run의 결과와 섞인다."""
    paths = [results / run_id, marker_path(results, run_id, True),
             marker_path(results, run_id, False)]  # fmt: skip
    return [path.name for path in paths if os.path.lexists(path)]


def launch(context: Context, command: Sequence[str], expect: Sequence[str] = ()) -> int:
    """run 하나를 띄운다. 끝났다고 확인되지 않은 run이 있으면 띄우지 않는다."""
    with context.step("launch") as entry:
        entry["exit_code"] = FAILED
        try:
            found, states, busy = _survey(context)
        except RemoteError as error:
            context.warn(f"[launch] {error}")
            return FAILED
        entry["found"] = {"run_states": states, "runs_unreadable": "runs-unreadable" in found}
        if busy:
            again = " 같은 run id로 watch를 부른다." if context.run_id in busy else ""
            context.warn(
                f"[launch] 거부한다. 끝났다고 확인되지 않은 run이 있다: {_listed(busy)}. lost는 "
                f"명령이 멈췄다는 뜻이 아니다. 새 run을 띄우지 않았다.{again}"
            )
            return FAILED
        arguments = ["run", "--run-id", context.run_id]
        arguments += [f"--expect={path}" for path in expect]
        result = call_tool(context, [*arguments, "--", *command])
        if result.code != 0:
            entry["exit_code"] = result.code
            return result.code
        pid = (last_json(result) or {}).get("pid")
        context.session.record_run(
            context.run_id, launched_at=context.now(), remote_pid=pid,
            expect=list(expect), command=list(command),
        )  # fmt: skip
        context.say(f"[launch] run {context.run_id}를 띄웠다")
        entry["exit_code"] = OK
        return OK


# --- fetch -----------------------------------------------------------------------------------


def _summary(report: dict | None, errors: Sequence[str]) -> dict:
    """fetch의 보고에서 남길 것. 사본이 확정되지 않았으면 problem이 있다."""
    last = errors[-1] if errors else None
    if report is None:
        return {"copy_ok": False, "problem": last or "보고가 없다"}
    entry = {key: value for key, value in report.items() if key != "path"}
    if "exit_code" in entry:  # run 안 명령의 종료 코드. fetch의 종료 코드와 섞이지 않게 한다.
        entry["run_exit_code"] = entry.pop("exit_code")
    if not entry.get("copy_ok") and not entry.get("problem"):
        differences = [
            f"{key}={len(entry[key])}"
            for key in ("missing", "mismatched", "unexpected", "irregular", "copy_irregular")
            if entry.get(key)
        ]
        entry["problem"] = (
            "copy differs from DONE: " + ", ".join(differences) if differences else last
        )
    return entry


def _fetch(context: Context, by: str, *, hold_errors: bool = False) -> tuple[int, dict]:
    """원격 도구의 fetch 하나. 종료 코드 1은 셋으로 갈린다.

    보고가 없으면 전송 실패다. 보고가 있고 받는 폴더에 DONE이라는 이름의 항목이 없으면 run이
    아직 끝나지 않은 것이고(`unfinished`), 있으면 대조 불일치다. `hold_errors`면 원격 도구의
    stderr 줄을 붙잡았다가 내보낸다. 아직 끝나지 않은 것이면 판정을 말하는 줄은 뺀다.
    """
    arguments = ["fetch", "--run-id", context.run_id, "--results-dir", str(context.results)]
    result = call_tool(context, arguments, hold_errors=hold_errors)
    report = last_json(result)
    done = context.results / jobs.PARTIAL_DIR / context.run_id / DONE_NAME
    unfinished = result.code == FAILED and report is not None and not os.path.lexists(done)
    if hold_errors:
        verdict = context.redact(NOT_MATCHING_LINE)
        for line in result.errors:
            if not (unfinished and line == verdict):
                context.warn(line)
    summary = {"unfinished": unfinished, **_summary(report, result.errors)}
    final = result.code in (OK, RUN_NOT_OK)
    context.session.append_fetch(
        context.run_id,
        {"at": context.now(), "by": by, "fetch_exit_code": result.code, "final": final,
         **summary},
    )
    return result.code, summary


# --- watch -----------------------------------------------------------------------------------


def watch(context: Context, *, interval: float, max_wait: float) -> int:
    """run이 끝날 때까지 `interval`초마다 상태를 묻고 중간 사본을 받는다.

    원격 작업을 끊지 않고 새 run을 띄우지 않는다.
    """
    with context.step("watch") as entry:
        entry["exit_code"] = _watch(context, entry, interval, max_wait)
        return entry["exit_code"]


def _finished_in_watch(context: Context, code: int, summary: dict) -> None:
    context.session.record_run(
        context.run_id, finished_in_watch=True,
        final_fetch={"at": context.now(), "fetch_exit_code": code, **summary},
    )  # fmt: skip


def _watch(context: Context, entry: dict, interval: float, max_wait: float) -> int:
    started = context.clock()
    failures = blind = polls = 0  # failures: 연달아 실패한 중간 회수의 수
    while True:
        state = run_state(context, context.run_id)
        polls += 1
        note = ""
        entry["polls"], entry["last_state"] = polls, state
        if state == "done":
            context.say(f"[watch] run {context.run_id} 상태=done, 회수는 collect가 한다")
            return OK
        if state == "running":
            blind = 0
            code, summary = _fetch(context, "watch", hold_errors=True)
            if code in (OK, RUN_NOT_OK):
                _finished_in_watch(context, code, summary)
                context.say(
                    f"[watch] run {context.run_id}가 그 사이에 끝났다. 이 회수가 최종 회수다"
                )
                return OK
            if code != FAILED:
                context.warn(f"[watch] 중간 회수가 종료 코드 {code}로 실패했다")
                return FAILED
            if summary["unfinished"]:  # 사본은 받았다. run이 아직 끝나지 않은 것은 실패가 아니다.
                failures = 0
                note = ", 중간 사본을 받았고 run은 아직 끝나지 않았다"
            else:
                failures += 1
                note = f", 중간 회수 실패({summary.get('problem')})"
                if failures >= 3:
                    context.warn(
                        f"[watch] 중간 회수가 연달아 {failures}번 실패했다: {summary.get('problem')}"
                    )
        elif state is None:
            blind += 1
            if blind >= 3:
                context.warn(f"[watch] 상태를 연달아 {blind}번 알아내지 못했다")
        else:  # lost, invalid, missing
            if state != "missing":
                code, summary = _fetch(context, "watch")  # 있는 만큼 받아 둔다.
                if code in (OK, RUN_NOT_OK):
                    _finished_in_watch(context, code, summary)
                    context.say(f"[watch] run {context.run_id}가 끝났다. 이 회수가 최종 회수다")
                    return OK
            context.warn(
                f"[watch] run {context.run_id}의 상태가 {state}이다. 명령이 멈췄다는 뜻이 아니다. "
                "새 run을 띄우지 않았고 원격 작업을 끊지 않았다. 인스턴스를 끝내기 전에 확인한다."
            )
            return UNSETTLED
        elapsed = context.clock() - started
        context.say(
            f"[watch] run {context.run_id} 상태={state or '알 수 없음'} 경과={elapsed:.0f}s{note}"
        )
        if elapsed >= max_wait:
            context.warn(
                f"[watch] 최대 시간 {max_wait:.0f}s가 지났다. 원격 작업은 끊지 않았다. "
                "결과를 다 받기 전에 인스턴스를 끝내지 않는다."
            )
            return TIMED_OUT
        context.sleep(min(interval, max_wait - elapsed))


# --- collect ---------------------------------------------------------------------------------


def _fetched_commit(run: Path) -> str | None:
    """받은 `events.jsonl`의 start 행에 적힌 코드 commit."""
    try:
        for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record.get("event") == "start":
                return record.get("code_commit")
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _check_existing(context: Context, final: Path) -> tuple[int, dict]:
    """확정돼 있는 사본을 다시 대조한다. 전송하지 않는다."""
    if final.is_symlink() or not final.is_dir():
        report = {"copy_ok": False, "problem": "회수 자리가 폴더가 아니다"}
    else:
        try:
            report = jobs.check_fetched(final, context.run_id)
        except OSError as error:
            report = {"copy_ok": False, "problem": f"사본을 읽지 못했다: {error.strerror}"}
    summary = _summary(report, ["copy not confirmed"])
    if not summary["copy_ok"]:
        code = FAILED
    else:
        code = OK if summary["run_status"] == "OK" else RUN_NOT_OK
    context.session.append_fetch(
        context.run_id,
        {"at": context.now(), "by": "collect", "fetch_exit_code": code, "transferred": False,
         "final": code in (OK, RUN_NOT_OK), **summary},
    )  # fmt: skip
    return code, summary


def collect(context: Context) -> int:
    """회수를 마치고, 파일 대조가 끝난 사본에만 표지를 남긴다."""
    with context.step("collect") as entry:
        for ok in (True, False):  # 앞 회수의 표지는 다시 대조하기 전에 거둔다.
            marker_path(context.results, context.run_id, ok).unlink(missing_ok=True)
        final = context.results / context.run_id
        if os.path.lexists(final):
            code, summary = _check_existing(context, final)
        else:
            code, summary = _fetch(context, "collect")
        confirmed = code in (OK, RUN_NOT_OK) and summary.get("copy_ok") is True
        record = {key: summary.get(key) for key in ("files", "copy_ok", "run_status", "problem")}
        if confirmed:
            record["code_commit"] = _fetched_commit(final)
        context.session.record_run(
            context.run_id, collected_at=context.now(), collect_exit_code=code, **record
        )
        entry.update(record, exit_code=code)
        if not confirmed:
            context.warn(f"[collect] 표지를 만들지 않았다: {summary.get('problem')}")
            entry["exit_code"] = code if code not in (OK, RUN_NOT_OK) else FAILED
            return entry["exit_code"]
        ok = code == OK
        head = MARKER_OK if ok else MARKER_NOT_OK
        body = {"run_id": context.run_id, "exit_code": code, "run_status": summary["run_status"],
                "files": summary.get("files"), "checked_at": context.now()}  # fmt: skip
        write_atomic(
            marker_path(context.results, context.run_id, ok),
            context.redact(
                f"{head}\n{json.dumps(body, ensure_ascii=False)}\n"
                "이 표지를 확인한 사람이 인스턴스를 끝낸다.\n"
            ),
        )
        context.say(f"[collect] {head}: 파일 {summary.get('files')}개를 대조했다")
        return code
