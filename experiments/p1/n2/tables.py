"""`n2.json`(과 있으면 `session.json`)에서 n2_first_measurement.md 3~8절의 표를 만든다.

표의 머리는 문서와 글자까지 같다(시험이 견준다). 잴 수 없는 칸은 「재지 못함」과 까닭, 재지
않는 칸은 「해당 없음」, M7은 「미룸」이다. 버린 측정의 칸은 「버림」과 까닭이다.

`session.json`은 원격 러너가 쓰고, 여기서 읽는 key는 다음뿐이다:
`timings_s`(request_to_reachable, environment, download_s135, download_s360. 초, 모르면 null),
`probe`(os_release, uname, nvidia_smi, python3, nproc, free, df. 문자열, 없으면 null),
`timings_method`(문자열). probe의 글에서는 정해진 값만 뽑아 적는다(host 이름이나 장치 식별자를
옮기지 않는다).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from experiments.p1.n2.common import M6_METHODS, M6_PIECES, QUESTION_BATCHES, fits

LABELS = {"s135": "135M", "s360": "360M", "tiny": "tiny"}
METHOD_NAMES = {"second": "2차 미분", "first": "1차 근사"}
PROCS_ORDER = (1, 2, 4, 8, 12)

HEADERS = {
    "m1": "| 항목 | 24GB 급 | 48GB 급(조건부) |",
    "m2": "| 구간 | 24GB 급 | 48GB 급(조건부) |",
    "files": "| 파일 | revision | sha256 |",
    "m3": "| 기반 | dtype | t_l(ms) | t_tok(ms) | 최대 잔차(ms) | 이어 쓰기 한 token(ms) | "
    "질문 하나당 시간: batch 1 / 8 / 32 (ms) | run id |",
    "m4": "| 기반 | dtype | forward(ms) | 쓰기 1 step(ms) | 3 step(ms) | 10 step(ms) | t_w(ms) | "
    "c_w | 3 step ÷ forward | peak 할당 / 예약(GiB) | run id |",
    "m5": "| 기반 | p | 처리량(단위/분) | p = 1 대비 | 단위 하나의 시간 중앙값(s) | "
    "GPU 메모리 합(GiB) | GPU 사용률 | CPU 사용률 | RAM 사용(GiB) | run id |",
    "validity": "| 기반 | 에피소드 | 견줄 때 쓴 attention 구현 | ‖g1‖ | ‖g2‖ | 상대 차이 | "
    "유효한가 | run id |",
    "m6": "| 기반 | 에피소드 | 방식 | dtype | attention backend | "
    "24GB 급 peak 할당 / 예약(GiB) | 24GB 급에 들어가나 | 24GB 급 처리량(token/s) | "
    "48GB 급 peak 할당 / 예약(GiB) | 48GB 급 처리량(token/s) | run id |",
}


def number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 10000 else f"{value:.4g}"


def ms(value: float) -> str:
    return number(value * 1000)


def missing(why: str) -> str:
    return f"재지 못함({why})"


def _short(text: str | None) -> str:
    text = " ".join((text or "까닭 없음").split())
    return text if len(text) <= 100 else text[:99] + "…"


def line(cells) -> str:
    return "| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |"


def table(header: str, rows) -> list[str]:
    return [header, "|" + "---|" * (header.count(" | ") + 1), *map(line, rows), ""]


# --- 행 찾기 ------------------------------------------------------------------------------


def find(run: Mapping | None, measure: str, **keys) -> dict | None:
    if run is None:
        return None
    for row in run["rows"]:
        if row["measure"] == measure and all(row.get(k) == v for k, v in keys.items()):
            return row
    return None


def row_or_failure(run, measure: str, failure: str, extra=None, **keys) -> dict | None:
    """행이 없으면 그 항목이 남긴 오류의 행. `extra`는 성공한 행에만 있는 key다."""
    return find(run, measure, **keys, **(extra or {})) or find(run, failure, **keys)


def value(row: dict | None, get: Callable[[dict], str | None], *, failed: str = "재지 못함") -> str:
    """칸 하나. `get`이 None이면 CPU에서는 재지 못하는 값이다."""
    if row is None:
        return missing("이 실행에서 재지 않음")
    if row["status"] == "oom":
        return f"{failed}(OOM)"
    if row["status"] != "ok":
        return f"{failed}({_short(row['error'])})"
    if row["discarded"]:
        return f"버림({_short(row['discard_reason'])})"
    found = get(row)
    if found is None:
        return missing("CPU" if row["device"] == "cpu" else "값을 읽지 못함")
    return found


def run_ids(*rows) -> str:
    found = [row["run_id"] or "없음(로컬)" for row in rows if row is not None]
    return ", ".join(dict.fromkeys(found)) or missing("이 실행에서 재지 않음")


def _memory(row: dict) -> str | None:
    memory = row.get("memory")
    if memory is None:
        return None
    return f"{memory['peak_allocated_gib']:.2f} / {memory['peak_reserved_gib']:.2f}"


def _field(name: str, form=number) -> Callable[[dict], str | None]:
    return lambda row: None if row.get(name) is None else form(row[name])


# --- session.json -------------------------------------------------------------------------


def _probe(session: Mapping | None, key: str) -> str | None:
    found = ((session or {}).get("probe") or {}).get(key)
    return found if isinstance(found, str) and found.strip() else None


def _timing(session: Mapping | None, key: str) -> float | None:
    found = ((session or {}).get("timings_s") or {}).get(key)
    return found if type(found) in (int, float) else None


def _search(pattern: str, text: str | None, group: int = 0) -> str | None:
    found = None if text is None else re.search(pattern, text, re.MULTILINE)
    return None if found is None else found.group(group).strip()


def os_name(text: str | None) -> str | None:
    found = _search(r'^PRETTY_NAME="?([^"\n]+)"?', text, 1)
    if found or text is None:
        return found
    one = text.strip()
    return one if "\n" not in one and "=" not in one and len(one) < 80 else None


def available_disk(text: str | None) -> str | None:
    """`df -h`에서 `/`에 붙은 줄의 남은 크기. 마지막 줄은 tmpfs 같은 다른 것일 수 있다."""
    rows = [line.split() for line in (text or "").splitlines()]
    for fields in reversed(rows):
        if len(fields) >= 5 and fields[-1] == "/":
            return fields[-3] if re.fullmatch(r"\d+(\.\d+)?[KMGTP]?i?", fields[-3]) else None
    return None


def _probe_parts(session, parts) -> str:
    """(이름, 뽑은 값) 목록. 뽑지 못한 것은 「읽지 못함」이다."""
    if session is None:
        return missing("session.json 없음")
    if all(found is None for _, found in parts):
        return missing("session의 값이 null이거나 읽을 수 없음")
    return ", ".join(f"{name} {found or '읽지 못함'}".strip() for name, found in parts)


def _environment_cell(run: Mapping, get: Callable[[dict], str | None]) -> str:
    found = run.get("environment")
    if found is None:
        return missing("M1을 돌리지 않음")
    if found["status"] != "ok":
        return missing(_short(found["error"]))
    if found["discarded"]:
        return f"버림({_short(found['discard_reason'])})"
    return get(found) or missing("CUDA 없음")


def _libraries(found: Mapping) -> str:
    versions = found["libraries"]
    cuda = found["torch_cuda"] or "없음"
    return (
        f"Python {versions['python']}, torch {versions['torch']}(CUDA {cuda}), "
        f"transformers {versions['transformers']}, safetensors {versions['safetensors']}"
    )


def _backends(found: Mapping) -> str | None:
    if found["bf16_supported"] is None:
        return None
    on = [name for name, used in found["sdpa_backends"].items() if used]
    return f"bf16 {'지원' if found['bf16_supported'] else '지원 안 함'}, SDPA {', '.join(on)}"


def machine_notes(machine: Mapping, unmeasured_procs) -> list[str]:
    """보이는 값과 cgroup의 한도, 그 때문에 재지 않은 p."""

    def text(name: str, record: Mapping, form) -> str:
        limit = record["note"] or f"cgroup의 한도 {form(record['limit'])}"
        shown, used = form(record["visible"]), form(record["used"])
        return f"- {name}: 보이는 값 {shown}, {limit}, 쓴 값 {used}"

    vcpu = machine["vcpu"]
    found = [
        text("vCPU", vcpu, number),
        text("RAM", machine["memory_bytes"], lambda size: f"{size / 2**30:.1f} GiB"),
    ]
    if over := [str(p) for p in unmeasured_procs if p > vcpu["used"]]:
        found.append(f"- M5: vCPU보다 큰 p({', '.join(over)})는 재지 않았다.")
    return found


# --- 표 -----------------------------------------------------------------------------------


class Tables:
    def __init__(self, document: Mapping, session: Mapping | None) -> None:
        self.document = document
        previous = document.get("previous")
        self.runs = {document["gpu_class"]: document}
        if previous:
            self.runs[previous["gpu_class"]] = previous
        self.sessions = {document["gpu_class"]: session}
        rows = [row for run in self.runs.values() for row in run["rows"]]
        self.oom = any(row["status"] == "oom" and row["measure"].startswith("m6") for row in rows)
        seen = {row["base"] for row in rows if row["base"]}
        self.bases = [base for base in LABELS if base in seen]
        # M3~M5는 24GB 급에서만 잰다
        self.main = self.runs.get("24") or document

    def absent(self, gpu_class: str) -> str:
        """그 급의 실행이 없는 칸."""
        if gpu_class == "24":
            return "24GB 급 실행의 표를 본다"
        return "48GB 급 실행의 표에서 채운다" if self.oom else "해당 없음"

    def by_class(self, cell: Callable[[Mapping, Mapping | None, str], str]) -> list[str]:
        return [
            self.absent(c)
            if c not in self.runs
            else cell(self.runs[c], self.sessions.get(c), c)
            for c in ("24", "48")
        ]

    # --- M1 ---

    def environment(self) -> list[str]:
        def probe(parts):
            def cell(run, session, gpu_class):
                if gpu_class != self.document["gpu_class"]:
                    return self.absent("24")
                return _probe_parts(session, parts(session))

            return cell

        def known(get):
            return lambda run, session, gpu_class: _environment_cell(run, get)

        rows = [
            (
                "OS와 kernel",
                probe(
                    lambda s: [
                        ("", os_name(_probe(s, "os_release"))),
                        ("kernel", _search(r"\d+\.\d+\.\d+[\w.+~-]*", _probe(s, "uname"))),
                    ]
                ),
            ),
            (
                "GPU driver, driver가 알리는 CUDA",
                probe(
                    lambda s: [
                        (
                            "driver",
                            _search(
                                r"(?:Driver|KMD) Version:\s*([\d.]+)", _probe(s, "nvidia_smi"), 1
                            ),
                        ),
                        (
                            "CUDA",
                            _search(
                                r"CUDA (?:UMD )?Version:\s*([\d.]+)", _probe(s, "nvidia_smi"), 1
                            ),
                        ),
                    ]
                ),
            ),
            (
                "처음 들어 있던 Python",
                probe(
                    lambda s: [
                        ("Python", _search(r"\b\d+\.\d+\.\d+\b", _probe(s, "python3")))
                    ]
                ),
            ),
            ("쓴 Python, torch와 그 CUDA, transformers, safetensors", known(_libraries)),
            (
                "vCPU 수, RAM, 남은 디스크",
                probe(
                    lambda s: [
                        ("vCPU", _search(r"\A\s*(\d+)\s*\Z", _probe(s, "nproc"), 1)),
                        ("RAM", _search(r"^Mem:\s+(\S+)", _probe(s, "free"), 1)),
                        ("남은 디스크", available_disk(_probe(s, "df"))),
                    ]
                ),
            ),
            ("bf16 지원, SDPA에서 쓸 수 있는 backend", known(_backends)),
        ]
        return table(HEADERS["m1"], [[name, *self.by_class(cell)] for name, cell in rows])

    # --- M2 ---

    def _m2(self, run, base: str, measure: str) -> dict | None:
        return row_or_failure(run, measure, "m2", base=base)

    def _seconds(self, run, measure: str) -> str:
        found = [
            f"{LABELS[b]} {value(self._m2(run, b, measure), _field('seconds'))} s"
            for b in self.bases
        ]
        return "; ".join(found) or missing("M2를 돌리지 않음")

    def _download(self, run, session, base: str) -> str:
        size = value(self._m2(run, base, "m2.hash"), lambda r: f"{r['bytes']:,}")
        seconds = _timing(session, f"download_{base}")
        time = missing("session의 값이 null") if seconds is None else f"{number(seconds)} s"
        if session is None:
            time = missing("session.json 없음")
        return f"bytes {size}; 시간 {time}"

    def _total(self, run, session, gpu_class: str) -> str:
        if session is None:
            return missing("session.json 없음")
        keys = ("request_to_reachable", "environment", "download_s135", "download_s360")
        timings = {key: _timing(session, key) for key in keys}
        if nulls := [key for key, found in timings.items() if found is None]:
            return missing(f"session의 {', '.join(nulls)}이 null")
        hashes = [find(run, "m2.hash", base=base) for base in self.bases]
        loads = [find(run, "m2.load", base=base) for base in self.bases]
        rows = hashes + loads[:1]
        if not self.bases or any(r is None or r["discarded"] for r in rows):
            return missing("M2의 값이 모두 있지 않음")
        total = sum(timings.values()) + sum(r["seconds"] for r in rows)
        return f"{number(total)} s"

    def preparation(self) -> list[str]:
        def timing(key):
            def cell(run, session, gpu_class):
                if gpu_class != self.document["gpu_class"]:
                    return self.absent("24")
                if session is None:
                    return missing("session.json 없음")
                found = _timing(session, key)
                return missing("session의 값이 null") if found is None else f"{number(found)} s"

            return cell

        def total(run, session, gpu_class):
            if gpu_class != self.document["gpu_class"]:
                return self.absent("24")
            return self._total(run, session, gpu_class)

        rows = [
            ("만들기 요청 → 접속 가능", timing("request_to_reachable")),
            ("환경 준비(Python과 패키지)", timing("environment")),
            ("가중치 받기 135M(bytes, 시간)", lambda r, s, c: self._download(r, s, "s135")),
            ("가중치 받기 360M(bytes, 시간)", lambda r, s, c: self._download(r, s, "s360")),
            ("sha256 대조", lambda r, s, c: self._seconds(r, "m2.hash")),
            ("첫 모델 적재 → 첫 forward", lambda r, s, c: self._seconds(r, "m2.load")),
            ("합: 요청 → 첫 forward", total),
        ]
        return table(HEADERS["m2"], [[name, *self.by_class(cell)] for name, cell in rows])

    def files(self) -> list[str]:
        rows = []
        for base in self.bases:
            hashed = [
                row
                for run in (self.document, self.main)
                if (row := find(run, "m2.hash", base=base))
            ]

            def shas(row):
                found = [
                    f"{name} {one['sha256']}"
                    for name, one in row["files"].items()
                    if name.endswith(".safetensors") or name == "tokenizer.json"
                ]
                return "; ".join([*found, f"chat template {row['chat_template_sha256']}"])

            row = hashed[0] if hashed else self._m2(self.document, base, "m2.hash")
            revision = row["revision"] if row else missing("M2를 돌리지 않음")
            rows.append(
                [f"{LABELS[base]} 가중치, tokenizer, chat template", revision, value(row, shas)]
            )
        return table(HEADERS["files"], rows)

    # --- M3, M4, M5 ---

    def calls(self) -> list[str]:
        rows = []
        for base in self.bases:
            for dtype in ("fp32", "bf16"):
                keys = {"base": base, "dtype": dtype}

                def get(measure, extra=None):
                    return row_or_failure(self.main, measure, "m3", extra, **keys)

                fit, following = get("m3.fit"), get("m3.continue")
                questions = [get("m3.question", {"batch": b}) for b in QUESTION_BATCHES]
                per = " / ".join(value(q, _field("per_question_seconds", ms)) for q in questions)
                rows.append(
                    [
                        LABELS[base],
                        dtype,
                        value(fit, _field("t_l", ms)),
                        value(fit, _field("t_tok", ms)),
                        value(fit, _field("max_residual", ms)),
                        value(following, _field("seconds", ms)),
                        per,
                        run_ids(fit),
                    ]
                )
        return table(HEADERS["m3"], rows)

    def writes(self) -> list[str]:
        rows = []
        for base in self.bases:
            for dtype in ("fp32", "bf16"):
                keys = {"base": base, "dtype": dtype}
                names = ("forward", "write1", "write3", "write10", "derived")
                got = {n: row_or_failure(self.main, f"m4.{n}", "m4", **keys) for n in names}
                derived = got["derived"]
                rows.append(
                    [
                        LABELS[base],
                        dtype,
                        *(value(got[n], _field("seconds", ms)) for n in names[:4]),
                        value(derived, _field("t_w_seconds", ms)),
                        value(derived, _field("c_w")),
                        value(derived, _field("three_steps_per_forward")),
                        value(derived, _memory),
                        run_ids(derived),
                    ]
                )
        return table(HEADERS["m4"], rows)

    def parallel(self) -> list[str]:
        rows = []
        for base in self.bases:
            seen = [r["p"] for r in self.main["rows"] if r["measure"] == "m5" and r["base"] == base]
            one = find(self.main, "m5", base=base, p=1)
            for p in sorted(set(seen) | set(PROCS_ORDER)):
                row = find(self.main, "m5", base=base, p=p)

                def cell(get, row=row):
                    return value(row, get, failed="불가")

                def ratio(found, one=one):
                    if one is None or one["status"] != "ok" or one["discarded"]:
                        return missing("p = 1의 값이 없음")
                    first, mine = one.get("units_per_minute"), found.get("units_per_minute")
                    return None if not first or mine is None else number(mine / first)

                def memory(found):
                    reserved, smi = found.get("gpu_reserved_gib"), found.get("gpu_smi_gib")
                    if reserved is None:
                        return None
                    tail = "" if smi is None else f"(nvidia-smi {smi:.2f})"
                    return f"{reserved:.2f}{tail}"

                rows.append(
                    [
                        LABELS[base],
                        p,
                        cell(_field("units_per_minute")),
                        cell(ratio),
                        cell(_field("seconds")),
                        cell(memory),
                        cell(_field("gpu_utilization_percent", lambda v: f"{v:.0f}%")),
                        cell(_field("cpu_utilization_percent", lambda v: f"{v:.0f}%")),
                        cell(_field("ram_gib", lambda v: f"{v:.2f}")),
                        run_ids(row),
                    ]
                )
        return table(HEADERS["m5"], rows)

    # --- M6 ---

    def _m6(self, run, measure: str, base: str, pieces: int, method: str | None = None):
        keys = {"base": base, "pieces": pieces}
        if method:
            keys["method"] = method
        return row_or_failure(run, measure, measure, **keys)

    def validity(self) -> list[str]:
        rows = []
        for base in self.bases:
            for pieces in M6_PIECES:
                found = [
                    row
                    for c in ("48", "24")
                    if (row := self._m6(self.runs.get(c), "m6.compare", base, pieces))
                ]
                row = found[0] if found else None

                def norm(name):
                    return lambda r: "유한하지 않음" if r[name] is None else number(r[name])

                def relative(r):
                    found = r["relative_difference"]
                    return "내지 않음" if found is None else number(found)

                rows.append(
                    [
                        LABELS[base],
                        f"조각 {pieces}개",
                        value(row, lambda r: r["attention"]),
                        value(row, norm("g1_norm")),
                        value(row, norm("g2_norm")),
                        value(row, relative),
                        value(row, lambda r: "유효" if r["valid"] else f"무효({r['reason']})"),
                        run_ids(row),
                    ]
                )
        return table(HEADERS["validity"], rows)

    def throughput(self) -> list[str]:
        rows = []
        for base in self.bases:
            for method in M6_METHODS:
                for pieces in M6_PIECES:
                    low = self._m6(self.runs.get("24"), "m6.throughput", base, pieces, method)
                    high = self._m6(self.runs.get("48"), "m6.throughput", base, pieces, method)
                    shown = low or high
                    attention = shown["attention"] if shown else missing("이 실행에서 재지 않음")
                    rows.append(
                        [
                            LABELS[base],
                            f"조각 {pieces}개",
                            METHOD_NAMES[method],
                            "fp32",
                            attention,
                            *self._cells_24(low),
                            *self._cells_48(low, high),
                            run_ids(low, high),
                        ]
                    )
        return table(HEADERS["m6"], rows)

    def _cells_24(self, row) -> list[str]:
        if "24" not in self.runs:
            return [self.absent("24")] * 3
        if row is not None and row["status"] == "oom":
            return ["OOM", "들어가지 않는다(OOM)", "OOM"]

        def room(found):
            answer = fits("ok", found.get("memory"))
            if answer is None:
                return None
            return "들어간다" if answer else "들어가지 않는다(0.9배 초과)"

        return [value(row, _memory), value(row, room), value(row, _field("tokens_per_second"))]

    def _cells_48(self, low, high) -> list[str]:
        if high is None:
            if low is not None and low["status"] == "oom":
                return ["48GB 급에서 다시 잰다"] * 2
            return ["해당 없음"] * 2
        if high["status"] == "oom":
            return ["OOM"] * 2
        return [value(high, _memory), value(high, _field("tokens_per_second"))]

    # --- 덧붙이는 글 ---

    def notes(self) -> list[str]:
        found = [f"- {self.document['note']}"]
        for gpu_class, run in sorted(self.runs.items()):
            environment = run.get("environment") or {}
            for gpu in environment.get("gpus") or []:
                size = gpu["memory_bytes"] / 2**30
                found.append(f"- {gpu_class}GB 급의 GPU: {gpu['name']}, 전체 {size:.1f} GiB")
        settings = self.document["settings"]
        if machine := self.document.get("machine"):  # 앞 형식의 파일에는 없다
            seen = {row["p"] for row in self.document["rows"] if row["measure"] == "m5"}
            found += machine_notes(machine, [p for p in settings["m5"]["procs"] if p not in seen])
        if settings["m5"]["reduced_note"]:
            found.append(f"- M5: {settings['m5']['reduced_note']}.")
        for base, chosen in self.main["m5_choice"].items():
            picked = "없음(고를 수 없음)" if chosen is None else f"p = {chosen}"
            found.append(f"- M5 {LABELS[base]}: 고른 것은 {picked}. 5% 안이면 작은 p를 고른다.")
        for row in self.main["rows"]:
            if row["measure"] == "m6.probe" and row["status"] == "ok":
                outcome = (
                    "2차 미분이 된다"
                    if row["second_order_ok"]
                    else f"2차 미분이 안 되어 eager로 쟀다. 오류: {_short(row['default_error'])}"
                )
                found.append(
                    f"- M6 {LABELS[row['base']]}: 기본 attention 구현 {row['default']}, {outcome}"
                )
        outer = settings["m6"]
        found.append(
            f"- M6의 값(출발값, 근거 없음): 안쪽 step 크기 {outer['inner_step_size']}, "
            f"KL 무게 {outer['kl_weight']}, 바깥 SGD 학습률 {outer['outer_learning_rate']}. "
            f"KL의 일반 글 {outer['general_tokens']} token은 처리량에 세지 않았다."
        )
        for item in self.document["items"]:
            if item["discard_reason"]:
                found.append(f"- 버린 측정 {item['key']}: {item['discard_reason']}")
            if item["status"] != "ok":
                found.append(f"- {item['key']}: {item['status']}. {_short(item['error'])}")
        session = self.sessions.get(self.document["gpu_class"])
        if session and isinstance(session.get("timings_method"), str):
            found.append(f"- 시간을 잰 방법(session): {_short(session['timings_method'])}")
        return found


def render(document: Mapping, session: Mapping | None = None) -> str:
    made = Tables(document, session)
    lines = [f"# 첫 실측의 표(GPU {document['gpu_class']}GB 급)", "", document["description"], ""]
    lines += ["## 3. M1: 인스턴스의 환경", "", *made.environment()]
    lines += ["## 4. M2: 준비와 가중치 받기", "", *made.preparation(), *made.files()]
    lines += ["## 5. M3: 호출 한 번의 고정 비용", "", *made.calls()]
    lines += ["## 6. M4: 쓰기 step의 비용", "", *made.writes()]
    lines += ["## 7. M5: 동시 프로세스의 처리량", "", *made.parallel()]
    lines += [
        "## 8. M6: 바깥 loop 2차 미분의 메모리와 처리량",
        "",
        *made.validity(),
        *made.throughput(),
    ]
    lines += ["## 9. M7: CPU 서버의 forward 비용", "", "미룸", ""]
    lines += ["## 덧붙임", "", *made.notes()]
    return "\n".join(lines) + "\n"
