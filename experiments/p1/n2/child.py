"""항목 하나를 도는 프로세스. `parent.py`가 띄운다. 손으로 부르지 않는다.

표준 입력의 첫 줄은 일감(JSON)이고, 끝에 결과를 표준 출력에 JSON 한 줄로 낸다. M5의 일꾼은
준비를 마치면 `{"ready": true}`를 내고 입력의 `go` 줄을 기다린다. 오류와 OOM은 결과의
status로 남기고 종료 코드는 0이다. 부모가 죽으면 kernel이 이 프로세스를 끝낸다.

M2~M5의 적재는 SPK-1의 실행기와 같다(`lm.load_base`, eager, 결정적 알고리즘 강제). M6은
라이브러리의 기본 attention을 먼저 쓰므로 결정적 구현이 없는 연산은 경고만 하게 한다.

「실제 가중치」(`real_weights`)는 등록한 기반의 모양이고, 소형 모델의 표지가 없고, 등록한
파일(`ids.BASES`)이 모두 있고 sha256이 같을 때만 참이다. 거짓이면 까닭을 항목의
`real_weights_reason`에 적는다(경로는 적지 않는다). 준비 항목(M2)은 시계가 도는 구간의 앞과
사이에 기반 폴더의 파일을 더 읽지 않는다. 그 밖의 항목은 적재 전에 정한다.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import resource
import signal
import sys
import time
import traceback
from collections.abc import Iterable, Mapping
from pathlib import Path

from experiments.p1.n2 import outer
from experiments.p1.n2.common import (
    CLIP_NORM,
    FULL,
    GIB,
    LENGTHS,
    M5_QUESTIONS,
    M5_WRITE_STEPS,
    M6_PIECES,
    PIECE_TOKENS,
    QUESTION_BATCHES,
    QUESTION_TOKENS,
    TORCH_DTYPES,
    WRITE_ETA,
    WRITE_STEPS,
    allowed_ids,
    describe,
    fit_line,
    fits,
    fixed_inputs,
    ids_sha256,
    is_oom,
    measure,
    peak_memory,
    questions_of,
    reset_peak,
    sync_for,
)
from experiments.p1.spk1.common import ids, lm
from fcl.model.fast.attach import attach
from fcl.model.fast.write import write_steps
from fcl.runtime.facts import collect_facts
from fcl.runtime.manifest import sha256_file

_PR_SET_PDEATHSIG = 1
TINY_CARD = "tiny_model.json"  # 소형 모델 폴더의 표지


class Report:
    def __init__(self) -> None:
        self.status, self.error = "ok", None
        self.rows: list[dict] = []
        self.data: dict = {}

    def row(self, measure_name: str, **fields) -> None:
        self.rows.append({"measure": measure_name, **fields})

    def record(self) -> dict:
        return {
            "status": self.status,
            "error": self.error,
            "rows": self.rows,
            "data": self.data,
        }


def _write_question_ids(count: int) -> list[str]:
    world = ids.world_id("cal", 0)
    return [
        ids.question_id(
            ids.fact_id(
                ids.context_id(world, index // ids.PEOPLE_PER_CONTEXT),
                index % ids.PEOPLE_PER_CONTEXT,
                "work",
            ),
            "diff",
        )
        for index in range(count)
    ]


def read_config(job: dict):
    """모양을 볼 config. 읽지 못하면 None이다(어느 파일이 어긋났는지는 파일의 대조가 말한다)."""
    from transformers import AutoConfig

    try:
        return AutoConfig.from_pretrained(
            job["base_dir"], local_files_only=True, trust_remote_code=False
        )
    except (OSError, ValueError):
        return None


def file_sha256(folder: str, names: Iterable[str]) -> dict[str, str]:
    """`names` 가운데 읽을 수 있는 파일의 sha256."""
    found = {}
    for name in names:
        try:
            found[name] = sha256_file(Path(folder) / name)
        except OSError:  # 없거나 읽지 못하면 등록한 값과 같을 수 없다
            continue
    return found


def weights_problem(
    base: str, base_dir: str, config, hashes: Mapping[str, str] | None = None
) -> str | None:
    """실제 가중치로 볼 수 없는 까닭. 실제 가중치면 None. 파일은 이름만 적는다.

    `hashes`(파일 이름 -> sha256)가 없으면 여기서 낸다.
    """
    folder = Path(base_dir)
    if (folder / TINY_CARD).exists():
        return "소형 모델 표지가 있다"
    if base not in ids.BASES:
        return "등록한 기반이 아니다"
    known = ids.BASES[base]
    # config.json이 없으면 transformers가 폴더 이름으로 config를 짐작하기도 해서 모양은 보지 않는다
    if config is not None and (folder / "config.json").is_file():
        names = ("num_hidden_layers", "hidden_size", "intermediate_size")
        shape = tuple(getattr(config, name, None) for name in names)
        if shape != (known.layers, known.hidden, known.ffn):
            return "모양이 다르다"
    if hashes is None:
        hashes = file_sha256(base_dir, known.files)
    different = [
        f"{name}: {'sha256이 다르다' if name in hashes else '없거나 읽지 못한다'}"
        for name, registered in known.files.items()
        if hashes.get(name) != registered
    ]
    if different:
        return f"등록한 파일과 다르다({', '.join(different)})"
    return None if config is not None else "config를 읽지 못해 모양을 확인하지 못했다"


def mark_weights(
    job: dict, report: Report, config, hashes: Mapping[str, str] | None = None
) -> None:
    """실제 가중치인가를 항목에 적는다. 아니면 까닭도 적는다."""
    problem = weights_problem(job["base"], job["base_dir"], config, hashes)
    report.data["real_weights"] = problem is None
    if problem is not None:
        report.data["real_weights_reason"] = problem


def load(job: dict, report: Report, attention: str | None = "eager"):
    """모델과 고정 입력. `attention`이 None이면 라이브러리의 기본 구현이다."""
    import torch

    mark_weights(job, report, read_config(job))  # 적재 전에: 적재 중의 OOM에서도 남는다
    loaded = lm.load_base(
        job["base_dir"],
        dtype=TORCH_DTYPES[job["dtype"]],
        device=job["device"],
        attn_implementation=attention,
    )
    torch.set_num_threads(job["threads"])
    report.data["attention"] = loaded.model.config._attn_implementation
    inputs = fixed_inputs(allowed_ids(loaded.tokenizer))
    report.data["input_sha256"] = {name: ids_sha256(value) for name, value in inputs.items()}
    return loaded, inputs


# --- M1, M2 -------------------------------------------------------------------------------


def environment(job: dict, report: Report, channel) -> None:
    import torch

    facts = collect_facts()
    cuda = job["device"] == "cuda"
    backends = None
    if cuda:
        backends = {
            name: getattr(torch.backends.cuda, f"{name}_sdp_enabled")()
            for name in ("flash", "mem_efficient", "math")
        }
    report.data["environment"] = {
        "libraries": facts["libraries"],
        "torch_cuda": facts["torch"]["cuda_build"],
        "cuda_available": facts["torch"]["cuda_available"],
        "gpus": facts["gpus"],
        "gpu_driver": facts["gpu_driver"],
        "vcpu": facts["cpu_count_affinity"],
        "memory_total_bytes": facts["memory_total_bytes"],
        "bf16_supported": torch.cuda.is_bf16_supported() if cuda else None,
        "sdpa_backends": backends,
    }


def preparation(job: dict, report: Report, channel) -> None:
    """첫 적재 → 첫 forward(한 번)와 파일의 bytes·sha256."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    device, folder = job["device"], Path(job["base_dir"])
    config = read_config(job)  # config만 읽는다. sha256은 시계가 도는 구간 앞에서 내지 않는다
    lm.set_deterministic()
    torch.set_num_threads(job["threads"])
    sync = sync_for(device)
    reset_peak(device)
    sync()
    start = time.perf_counter()
    try:
        tokenizer = AutoTokenizer.from_pretrained(
            folder, local_files_only=True, trust_remote_code=False
        )
        model = AutoModelForCausalLM.from_pretrained(
            folder,
            local_files_only=True,
            trust_remote_code=False,
            dtype=torch.float32,
            attn_implementation="eager",
        )
        model.to(device).eval()
        tokens = fixed_inputs(allowed_ids(tokenizer))["forward"][:PIECE_TOKENS]
        with torch.no_grad():
            model(input_ids=torch.tensor([tokens], device=device), use_cache=False)
        sync()
    except Exception:
        mark_weights(job, report, config)  # 적재에 실패한 뒤에 sha256을 내고 예외는 그대로 낸다
        raise
    first_forward = time.perf_counter() - start
    report.data["attention"] = model.config._attn_implementation
    report.row("m2.load", seconds=first_forward, repeats=1, reduced=False)

    start = time.perf_counter()
    files = {
        path.name: {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
        for path in sorted(folder.iterdir())
        if path.is_file() and not path.name.startswith(".")
    }
    hashed = time.perf_counter() - start
    mark_weights(job, report, config, {name: one["sha256"] for name, one in files.items()})
    report.row(
        "m2.hash",
        seconds=hashed,
        repeats=1,
        reduced=False,
        bytes=sum(one["bytes"] for one in files.values()),
        files=files,
        chat_template_sha256=hashlib.sha256(tokenizer.chat_template.encode("utf-8")).hexdigest(),
    )


# --- M3 -----------------------------------------------------------------------------------


def ask(loaded, prompts, counters) -> None:
    """질문을 읽고 16 token을 이어 쓴다(종료 token에서 멈추지 않는다). SPK-1의 생성 함수를
    쓴다: 하나는 본 판정의 길, 여럿은 보조 생성의 묶음이다."""
    questions = _write_question_ids(len(prompts))
    if len(prompts) == 1:
        lm.generate_one(
            loaded.model,
            prompts[0],
            question_id=questions[0],
            group=lm.QuestionGroup("solo", "base", "diff"),
            stop_ids=(),
            counters=counters,
            phase="judgement",
        )
        return
    lm.generate_batch(
        loaded.model,
        list(zip(questions, prompts)),
        group=lm.QuestionGroup("v5", "base", "diff"),
        batch_size=len(prompts),
        stop_ids=(),
        pad_id=loaded.pad_token_id,
        counters=counters,
        phase="judgement",
    )


def calls(job: dict, report: Report, channel) -> None:
    import torch

    loaded, inputs = load(job, report)
    model, device, repeats = loaded.model, job["device"], job["repeats"]["call"]
    reduced = repeats < FULL.call
    sync = sync_for(device)
    forward = torch.tensor([inputs["forward"]], device=device)
    medians = []
    with torch.no_grad():
        for length in LENGTHS:
            prefix = forward[:, :length]
            found = measure(lambda: model(input_ids=prefix, use_cache=False), repeats, sync=sync)
            medians.append(found["seconds"])
            report.row("m3.forward", length=length, reduced=reduced, **found)
        report.row("m3.fit", reduced=reduced, repeats=repeats, **fit_line(LENGTHS, medians))

        prompt = forward[:, :QUESTION_TOKENS]
        following = torch.tensor([inputs["next"]], device=device)

        def prefill():
            return model(input_ids=prompt, use_cache=True, logits_to_keep=1).past_key_values

        def step(past):
            model(input_ids=following, past_key_values=past, use_cache=True, logits_to_keep=1)

        found = measure(step, repeats, setup=prefill, sync=sync)
        report.row("m3.continue", reduced=reduced, **found)

    questions = questions_of(inputs, max(QUESTION_BATCHES))
    counters = lm.Counters()
    for batch in QUESTION_BATCHES:
        found = measure(lambda b=batch: ask(loaded, questions[:b], counters), repeats, sync=sync)
        canonical = batch == 1 and job["dtype"] == "fp32"
        report.row(
            "m3.question",
            item="generation" if canonical else "m3.question",
            batch=batch,
            per_question_seconds=found["seconds"] / batch,
            reduced=reduced,
            **found,
        )
    report.data["counters"] = counters.record()
    report.data["memory"] = peak_memory(device)


# --- M4 -----------------------------------------------------------------------------------


def writes(job: dict, report: Report, channel) -> None:
    import torch

    loaded, inputs = load(job, report)
    model, device, repeats = loaded.model, job["device"], job["repeats"]
    sync = sync_for(device)
    attachment = attach(model)
    piece = inputs["pieces"][:PIECE_TOKENS]
    ids_tensor = torch.tensor([piece], device=device)
    empty = attachment.state

    def write(k: int) -> None:
        _, record = write_steps(
            model, attachment, empty, piece, k, WRITE_ETA, clip_norm=CLIP_NORM
        )
        if record.diverged:
            raise outer.Diverged(f"쓰기가 step {record.diverged_step}에서 발산했다")

    fp32 = job["dtype"] == "fp32"
    medians = {}
    with torch.no_grad():
        found = measure(
            lambda: model(input_ids=ids_tensor, use_cache=False), repeats["call"], sync=sync
        )
    medians["forward"] = found["seconds"]
    report.row("m4.forward", reduced=repeats["call"] < FULL.call, **found)
    for k in WRITE_STEPS:
        kind, full = ("call", FULL.call) if k == 1 else ("bundle", FULL.bundle)
        found = measure(lambda k=k: write(k), repeats[kind], sync=sync)
        medians[k] = found["seconds"]
        report.row(
            f"m4.write{k}",
            item="write_step" if k == 1 and fp32 else f"m4.write{k}",
            reduced=repeats[kind] < full,
            **found,
        )
    counters = lm.Counters()
    found = measure(
        lambda: lm.window_nll(model, piece, counters=counters, phase="judgement"),
        repeats["call"],
        sync=sync,
    )
    report.row(
        "m4.general_text",
        item="general_text" if fp32 else "m4.general_text",
        reduced=repeats["call"] < FULL.call,
        **found,
    )
    memory = peak_memory(device)
    report.data["memory"] = memory
    report.row(
        "m4.derived",
        t_w_seconds=medians[1] - medians["forward"],
        c_w=medians[1] / medians["forward"],
        three_steps_per_forward=medians[3] / medians["forward"],
        memory=memory,
        reduced=repeats["call"] < FULL.call or repeats["bundle"] < FULL.bundle,
    )


# --- M5 -----------------------------------------------------------------------------------


def unit(loaded, attachment, piece, questions, question_ids, counters) -> None:
    """일의 단위: 빈 가지에 256 token 조각을 3 step 쓰고, 질문을 하나씩 읽어 16 token씩 이어
    쓴다(생성 호출마다 batch 1)."""
    model = loaded.model
    attachment.reset()
    state, record = write_steps(
        model,
        attachment,
        attachment.state,
        piece,
        M5_WRITE_STEPS,
        WRITE_ETA,
        clip_norm=CLIP_NORM,
    )
    if record.diverged:
        raise outer.Diverged(f"쓰기가 step {record.diverged_step}에서 발산했다")
    group = lm.QuestionGroup("solo", "write", "diff", "n2")
    with attachment.using(state):
        for question, prompt in zip(question_ids, questions):
            lm.generate_one(
                model,
                prompt,
                question_id=question,
                group=group,
                stop_ids=(),
                counters=counters,
                phase="judgement",
            )


def worker(job: dict, report: Report, channel) -> None:
    loaded, inputs = load(job, report)
    attachment = attach(loaded.model)
    device = job["device"]
    sync = sync_for(device)
    counters = lm.Counters()
    arguments = (
        loaded,
        attachment,
        inputs["pieces"][:PIECE_TOKENS],
        questions_of(inputs, M5_QUESTIONS),
        _write_question_ids(M5_QUESTIONS),
        counters,
    )
    unit(*arguments)  # 준비 실행
    sync()
    channel.send({"ready": True})
    if sys.stdin.readline().strip() != "go":
        raise RuntimeError("부모가 시작을 알리지 않았다")
    spans = []
    for _ in range(job["repeats"]["units"]):
        sync()
        start = time.monotonic()
        unit(*arguments)
        sync()
        spans.append((start, time.monotonic()))
    report.data["spans"] = spans
    report.data["counters"] = counters.record()
    report.data["memory"] = peak_memory(device)
    report.data["rss_gib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024 / GIB


# --- M6 -----------------------------------------------------------------------------------


def _load_outer(job: dict, report: Report):
    import torch

    reset_peak(job["device"])
    loaded, inputs = load(job, report, None if job["attention"] == "default" else job["attention"])
    torch.use_deterministic_algorithms(True, warn_only=True)
    return loaded, inputs, attach(loaded.model)


def probe(job: dict, report: Report, channel) -> None:
    """라이브러리의 기본 attention으로 2차 미분이 되는가. 안 되면 eager로 잰다."""
    loaded, inputs, attachment = _load_outer(job, report)
    one = outer.episode(inputs, min(M6_PIECES))
    a0, log_eta = outer.start_values(attachment)
    message = None
    try:
        outer.outer_gradients(loaded.model, attachment, a0, log_eta, one, first_order=False)
    except outer.Diverged:
        raise
    except Exception as error:
        if is_oom(error):
            raise
        traceback.print_exc()
        message = describe(error)
    report.row(
        "m6.probe",
        default=loaded.model.config._attn_implementation,
        second_order_ok=message is None,
        default_error=message,
        chosen="default" if message is None else "eager",
        repeats=1,
        reduced=False,
    )


def gradients(job: dict, report: Report, channel) -> None:
    loaded, inputs, attachment = _load_outer(job, report)
    one = outer.episode(inputs, job["pieces"])
    report.row(
        "m6.compare",
        pieces=job["pieces"],
        repeats=1,
        reduced=False,
        **outer.compare(loaded.model, attachment, one),
    )
    report.data["memory"] = peak_memory(job["device"])


def throughput(job: dict, report: Report, channel) -> None:
    loaded, inputs, attachment = _load_outer(job, report)
    one = outer.episode(inputs, job["pieces"])
    values = list(outer.start_values(attachment))
    first_order = job["method"] == "first"
    repeats = job["repeats"]["outer"]

    def step() -> None:
        values[0], values[1], _ = outer.outer_step(
            loaded.model, attachment, values[0], values[1], one, first_order=first_order
        )

    found = measure(step, repeats, sync=sync_for(job["device"]))
    memory = peak_memory(job["device"])
    report.data["memory"] = memory
    report.row(
        "m6.throughput",
        pieces=job["pieces"],
        method=job["method"],
        tokens=one.tokens,
        general_tokens=len(one.general),
        tokens_per_second=one.tokens / found["seconds"],
        memory=memory,
        fits=fits("ok", memory),
        reduced=repeats < FULL.outer,
        **found,
    )


HANDLERS = {
    "m1": environment,
    "m2": preparation,
    "m3": calls,
    "m4": writes,
    "m5": worker,
    "m6probe": probe,
    "m6cmp": gradients,
    "m6": throughput,
}


# --- 프로세스 -----------------------------------------------------------------------------


class Channel:
    def __init__(self, stream) -> None:
        self.stream = stream

    def send(self, message: dict) -> None:
        print(json.dumps(message, ensure_ascii=False), file=self.stream, flush=True)


def _die_with(parent: int) -> None:
    ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)
    if os.getppid() != parent:  # 위를 부르기 전에 이미 죽었다
        os._exit(1)


def main() -> int:
    job = json.loads(sys.stdin.readline())
    _die_with(job.pop("parent"))
    # 표준 출력은 결과를 주고받는 길이다. 다른 코드가 쓰는 글은 표준 오류로 보낸다.
    channel = Channel(os.fdopen(os.dup(1), "w", encoding="utf-8"))
    os.dup2(2, 1)
    report = Report()
    try:
        import torch

        torch.set_num_interop_threads(1)
        torch.set_num_threads(job["threads"])
        HANDLERS[job["kind"]](job, report, channel)
    except Exception as error:
        traceback.print_exc()
        report.status = "oom" if is_oom(error) else "error"
        report.error = describe(error)
    if job["device"] == "cuda":
        try:
            import torch

            report.data["device_name"] = torch.cuda.get_device_name(0)
            report.data.setdefault("memory", peak_memory("cuda"))
        except Exception:
            traceback.print_exc()
    channel.send(report.record())
    return 0


if __name__ == "__main__":
    sys.exit(main())
