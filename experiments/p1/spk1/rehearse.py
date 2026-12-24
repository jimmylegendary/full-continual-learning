"""SPK-1 첫 부분의 host 리허설. 근거가 아니다(`리허설(근거 아님)`).

    python -m experiments.p1.spk1.rehearse --out <폴더>
    python -m experiments.p1.spk1.rehearse --wiring <run 폴더>... --worlds-dir <폴더>

첫 줄은 리허설이고, 둘째 줄은 실제 run에도 부르는 배선 검사다(아래).

GPU 인스턴스에서 돌 명령(`toy_world generate`, `runner settings·calibrate·plan·judge`,
`judge score·judge`)을 무작위 초기화 소형 모델로 차례로 하위 프로세스로 부른다. 리허설만의 다른 길은
만들지 않는다. 다른 것은 `--rehearsal --base-dir tiny=<폴더>`와 일반 글 자리의 시험용 문장뿐이다.

출력 폴더 아래에 모델, 일반 글, 세계, 실행 설정, run 폴더, 판정, 대조의 결과(`rehearsal.json`)와
모든 파일의 sha256(`SHA256SUMS`)을 남긴다. 지우지 않는다. 덜 끝난 것은 `.aborted-<n>`으로 옮기고 다시
만들며, run은 `--resume-run`으로 이어 돈다. 같은 명령을 다시 부르면 남은 것만 한다.

명령을 모두 마친 뒤에 저장한 출력으로 다음을 본다. 하나라도 어긋나면 종료 코드 1이다.

- 호출 수가 `runner plan`의 수와 같고 모든 shard가 OK다. 텐서를 저장한 가지의 수가 계획과 같다.
- 본 판정 생성은 하나씩이다(generate 호출 수 = 질문 수). 보조 생성의 묶음 크기와 표시.
- 쓰기가 들어갔다(쓴 뒤 조각 손실이 낮아진 가지, `base`와 다른 출력의 본 질문).
- 답 행의 가지가 그 조건의 가지이고(쓰기는 자기 것, 틀린 조각은 이웃의 것), 그 가지에 쓴 조각이
  meta.json에 그렇게 적혀 있다. 채점과 판정은 앞의 것(가지의 id)만 본다.
- 저장한 조각 직후 가지 하나를 새 프로세스에서 다시 올려 본 질문을 하나씩 다시 물으면 처음 답과
  token까지 같다.
- 채점과 판정을 다시 하면 `result.json`이 같다. 판정마다 리허설 표시가 있고 SPK-1 전체와 표 D는
  NOT RUN이다.

`--world-seeds`, `--k`, `--skip-optional`은 시험이 규모를 줄이는 데만 쓴다. 줄였으면 결과에 적는다.

**배선 검사(`--wiring`).** 거둔 run 폴더(shard 폴더가 바로 아래에 있는 폴더)의 답 행을 위의 「답 행의
가지」 항목과 같은 함수로 본다. 모델을 올리지 않고 파일을 쓰지 않는다. shard는 채점 도구와 같은
`shard.collect`로 모은다. 표준 출력은 JSON 한 줄이다.

- `checked_rows`: 조건마다 본 행의 수. `misrouted`: 어긋난 행의 수. `first_misrouted`: 그 앞 열 개
- `rows_without_branch_record`: 가지의 meta.json이 없어 쓴 조각을 견주지 못한 행의 수. 가지의 id는
  보았다. 발산한 뒤의 만들지 않은 누적 가지에 「생성하지 않음」이라고 적은 행도 여기에 든다
- `shards_not_checked`: 끝나지 않아(DONE이 없거나 출력이 DONE과 다르다) 보지 않은 shard의 이름

종료 코드: 0은 어긋난 것이 없다. 1은 있다. 2는 인자가 틀렸거나, 폴더나 파일을 읽지 못했거나, 같은
shard가 두 폴더에서 끝나 있다.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import functools
import hashlib
import json
import os
import random
import signal
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from experiments.p1.spk1.common import codehash, ids, rows, shard
from experiments.p1.spk1.judge import limits
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.judge import tables
from experiments.p1.spk1.runner import plan, pool
from experiments.p1.spk1.runner.world import World
from experiments.p1.spk1.toy_world import bank

MARK = tables.REHEARSAL
MODEL_SEED = 0
TINY = "tiny"
SLOT = "s135"  # 소형 모델의 결과가 실리는 자리(shard id의 기반은 둘뿐이다)
DIFF = "diff"  # 본 판정의 질문 종류
SOURCE = {"title": "rehearsal sentences", "repository": "rehearsal/test-sentences"}
NOUNS = (
    "river", "stone", "lantern", "garden", "harbor", "meadow", "window", "copper", "winter",
    "signal", "orchard", "ferry", "ladder", "basket", "kettle", "compass",
)  # fmt: skip
ADJECTIVES = ("quiet", "narrow", "pale", "heavy", "distant", "early", "broken", "plain")
WINDOW_MARGIN = 64  # 앞 256 token을 쓰므로 그보다 넉넉히


class CommandFailed(RuntimeError):
    """하위 프로세스가 0이 아닌 종료 코드로 끝났다."""


# --- 일반 ----------------------------------------------------------------------------


def say(text: str) -> None:
    print(f"[rehearse] {text}", flush=True)


def set_aside(path: Path) -> None:
    """덜 끝난 것을 지우지 않고 옮긴다."""
    number = 1
    while os.path.lexists(target := path.with_name(f"{path.name}.aborted-{number}")):
        number += 1
    os.rename(path, target)
    say(f"덜 끝난 것을 옮겨 두고 다시 만든다: {target.name}")


def _die_with_parent() -> None:
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG


def command(out: Path, module: str, *arguments: object, capture: bool = False) -> str:
    """`python -m <module> <arguments>` 하나. `commands.jsonl`에 남긴다."""
    argv = [sys.executable, "-m", module, *map(str, arguments)]
    child = subprocess.Popen(
        argv,
        cwd=codehash.REPO_ROOT,
        env=pool.environment(_THREADS[0]),
        stdout=subprocess.PIPE if capture else None,
        text=True,
        preexec_fn=_die_with_parent,
    )
    _RUNNING.append(child)
    try:
        text = child.communicate()[0]
    finally:
        _RUNNING.remove(child)
    with open(out / "commands.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps({"argv": argv[1:], "exit": child.returncode}) + "\n")
    if child.returncode != 0:
        if text:
            print(text, end="", flush=True)
        raise CommandFailed(f"{module} {arguments[0]}: exit code {child.returncode}")
    return text or ""


_RUNNING: list[subprocess.Popen] = []
_THREADS = [1]


# --- 입력 ----------------------------------------------------------------------------


def make_model(out: Path) -> Path:
    folder = out / "tiny"
    if not (folder / "tiny_model.json").is_file():
        if os.path.lexists(folder):
            set_aside(folder)
        command(out, "tests.p1.tiny_model", "--out", folder, "--seed", MODEL_SEED)
    return folder


def general_text_lines(count_tokens: Callable[[str], int]) -> list[dict]:
    """시험용 문장으로 만든 32구간. 구간마다 앞 256 token보다 넉넉하다."""
    lines = []
    for window in range(limits.WINDOWS):
        random_ = random.Random(window)
        sentences: list[str] = []
        while count_tokens(" ".join(sentences)) < limits.WINDOW_TOKENS + WINDOW_MARGIN:
            a, b, c, d = random_.sample(NOUNS, 4)
            how = random_.choice(ADJECTIVES)
            sentences.append(f"In part {window} the {how} {a} stood beside the {b} and the {c}")
            sentences.append(f"while a {random_.choice(ADJECTIVES)} {d} waited near the {a}.")
        lines.append(
            {"window": window, **SOURCE, "commit": "0" * 40, "text": " ".join(sentences)}
        )
    return lines


def make_general_text(out: Path, model: Path) -> Path:
    path = out / "general_text.jsonl"
    if not path.is_file():
        from tokenizers import Tokenizer

        encoder = Tokenizer.from_file(str(model / "tokenizer.json"))
        lines = general_text_lines(
            lambda text: len(encoder.encode(text, add_special_tokens=False).ids)
        )
        payload = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
        rows.create_once(path, payload.encode("utf-8"))
    return path


def make_worlds(out: Path, model: Path, split: str, seeds: Sequence[int]) -> None:
    missing = []
    for seed in seeds:
        folder = out / "worlds" / ids.world_id(split, seed)
        if not (folder / "checks.json").is_file():
            if os.path.lexists(folder):
                set_aside(folder)
            missing.append(seed)
    if missing:
        command(
            out,
            "experiments.p1.spk1.toy_world",
            "generate",
            "--split",
            split,
            "--seeds",
            *missing,
            *(part for base in ids.BASES for part in ("--tokenizer", f"{base}={model}")),
            "--out",
            out,
        )


# --- run 폴더 --------------------------------------------------------------------------


def run_folders(out: Path, stem: str) -> list[Path]:
    """`<stem>-<n>`의 폴더를 번호 순으로."""
    found = {}
    for path in out.glob(f"{stem}-*"):
        number = path.name[len(stem) + 1 :]
        if number.isdigit() and path.is_dir():
            found[int(number)] = path
    return [found[number] for number in sorted(found)]


def finished_run(out: Path, stem: str, done: Callable[[Path], bool]) -> Path | None:
    last = run_folders(out, stem)[-1:]
    return last[0] if last and done(last[0]) else None


def next_run(out: Path, stem: str) -> tuple[Path, list[str]]:
    """다음 run 폴더와 `--resume-run` 인자."""
    before = run_folders(out, stem)
    number = int(before[-1].name.rsplit("-", 1)[1]) + 1 if before else 1
    resume = ["--resume-run", before[-1].name] if before else []
    if resume:
        say(f"{before[-1].name}에서 끝난 shard를 이어받는다")
    return out / f"{stem}-{number}", resume


def calibrated(folder: Path) -> bool:
    return (folder / "calibration.json").is_file() and (folder / "stage.json").is_file()


def judged(folder: Path) -> bool:
    if not (folder / "judge" / "result.json").is_file() or not (folder / "stage.json").is_file():
        return False
    return json.loads((folder / "stage.json").read_bytes())["scored"] is True


def shard_folders(run: Path) -> list[Path]:
    """run 폴더의 shard 폴더. 옮겨 둔 것(`.aborted-n`)은 세지 않는다."""
    found = []
    for path in sorted(run.iterdir()):
        with contextlib.suppress(ValueError):
            ids.parse_shard_id(path.name)
            found.append(path)
    return found


def results_of(folder: Path) -> Path:
    return folder / shard.RESULTS_NAME


# --- 대조 -----------------------------------------------------------------------------


def total_counters(shards: Iterable[Path]) -> dict[str, Counter]:
    """범주(main, aux, …)마다의 센 수."""
    total: dict[str, Counter] = {}
    for folder in shards:
        counts = json.loads((results_of(folder) / "counts.json").read_bytes())
        for category, found in counts["counters"].items():
            total.setdefault(category, Counter()).update(found)
    return total


def _nonzero(counts: Mapping) -> dict:
    return {name: number for name, number in sorted(counts.items()) if number}


def count_report(stage: Mapping, expected: Mapping[str, int], shards: list[Path]) -> tuple:
    """(센 수의 요약, 어긋난 것). `expected`는 계획의 수다."""
    done = Counter(stage["done"]) + Counter(stage["not_done"])
    counters = total_counters(shards)
    problems = []
    if _nonzero(done) != _nonzero(expected) or _nonzero(stage["planned"]) != _nonzero(expected):
        problems.append(f"계획한 수와 다르다: {_nonzero(expected)} != {_nonzero(done)}")
    if stage["finished_shards"] != len(shards):
        problems.append(f"끝난 shard {stage['finished_shards']} != 폴더 {len(shards)}")
    return {
        "planned": _nonzero(expected),
        "done": stage["done"],
        "not_done_by_divergence": stage["not_done"],
        "shards": [folder.name for folder in shards],
        "generation": {
            category: {
                "questions": found["questions"],
                "generate_calls": found["generate_calls"],
                "forward_calls": found["forward_calls"],
            }
            for category, found in counters.items()
            if found["questions"]
        },
    }, problems


def answers_path(folder: Path) -> Path:
    return results_of(folder) / "answers" / f"{folder.name}.jsonl"


def answers(folder: Path) -> list[dict]:
    path = answers_path(folder)
    return rows.read_rows(path, "answer") if path.is_file() else []


def owner_of(world: World, branch_id: str, row: Mapping, sources: Sequence[str] | None) -> str:
    """답 행의 가지가 그 조건의 것이라면 질문이 속해야 하는 조각(조각 직후)이나 context(누적)."""
    branch = ids.parse_branch_id(branch_id)
    if row["reading"] == "solo":
        where = ids.piece_id(branch.context, int(branch.reading.removeprefix("solo-p")))
        if sources not in (None, [where]):
            raise ValueError(f"{branch_id}: the branch was written with {sources}")
    else:
        where = branch.context
        if branch.reading != row["reading"] or any(
            ids.parse_piece_id(piece)[0] != where for piece in sources or ()
        ):
            raise ValueError(f"{branch_id}: not the snapshot of this reading")
    if (row["reading"] == "solo") != branch.reading.startswith("solo-"):
        raise ValueError(f"{branch_id}: not a branch of the reading {row['reading']}")
    return where if row["condition"] == "write" else world.neighbour(where)


def misrouted(
    world: World, found: Iterable[Mapping], sources: Callable[[str], Sequence[str] | None]
) -> list[str]:
    """가지와 질문이 맞지 않는 답 행. `sources`는 가지에 쓴 조각을 준다(meta가 없으면 None)."""
    problems = []
    for row in found:
        where = f"{row['question_id']} {row['reading']} {row['condition']}"
        if row["condition"] in ("base", "ctx"):
            if row["branch_id"] is not None:
                problems.append(f"{where}: a branch is named")
            continue
        try:
            owner = owner_of(world, row["branch_id"], row, sources(row["branch_id"]))
        except ValueError as error:
            problems.append(f"{where}: {error}")
            continue
        kind = row["question_id"].rsplit("/", 1)[1]
        if row["question_id"] not in world.asked(owner, row["reading"], kind):
            problems.append(f"{where}: {row['branch_id']} does not answer this question")
    return problems


def written_pieces(folder: Path) -> Callable[[str], list[str] | None]:
    @functools.cache
    def look(branch_id: str) -> list[str] | None:
        meta = results_of(folder) / "branches" / branch_id / "meta.json"
        return json.loads(meta.read_bytes())["source_root_ids"] if meta.is_file() else None

    return look


def routed_rows(world: World, folder: Path) -> tuple[list[dict], list[str], int]:
    """shard 하나의 (답 행, 어긋난 것, 가지의 기록이 없어 쓴 조각을 견주지 못한 행의 수).

    행의 형식 검사도 가지의 context나 판독이 조건과 맞지 않는 행을 거부하는데, 어느 질문인지는 말하지
    않는다. 그런 행은 여기서 질문과 함께 말한다. 형식만 틀리고 배선은 맞는 행은 형식의 오류다.
    """
    sources = written_pieces(folder)
    try:
        found = answers(folder)
    except rows.RowError:
        lines = answers_path(folder).read_bytes().split(b"\n")
        found = [json.loads(line) for line in lines if line]
        if not (wrong := misrouted(world, found, sources)):
            raise
    else:
        if not found:
            raise ValueError(f"{folder.name}: there is no answer row")
        wrong = misrouted(world, found, sources)
    unrecorded = sum(
        row["condition"] not in ("base", "ctx") and sources(row["branch_id"]) is None
        for row in found
    )
    return found, wrong, unrecorded


def wiring_report(worlds_dir: Path, shards: Iterable[Path]) -> dict:
    """shard들의 답 행의 배선. 리허설의 끝과 `--wiring`이 함께 쓴다."""
    worlds: dict[str, World] = {}
    checked, problems, unrecorded = Counter(), [], 0
    for folder in shards:
        one = ids.parse_shard_id(folder.name)
        if one.kind == "general-text":
            continue
        if one.world not in worlds:
            worlds[one.world] = World(worlds_dir / one.world)
        found, wrong, missing = routed_rows(worlds[one.world], folder)
        checked.update(row["condition"] for row in found)
        problems += wrong
        unrecorded += missing
    return {
        "checked_rows": _nonzero(checked),
        "misrouted": len(problems),
        "first_misrouted": problems[:10],
        "rows_without_branch_record": unrecorded,
    }


def check_wiring(run_folders: Sequence[str], worlds_dir: str) -> int:
    """거둔 run 폴더의 배선 검사. 끝난 shard는 채점 도구와 같은 `shard.collect`로 고른다."""
    for folder in run_folders:  # 위치를 잘못 준 것을 「어긋난 것이 없다」로 읽지 않는다
        if not shard_folders(Path(folder)):
            raise ValueError(f"no shard folder is directly inside {folder}")
    collection = shard.collect(run_folders)
    finished = {record.shard_id: record.path for record in collection.finished.values()}
    report = wiring_report(Path(worlds_dir), finished.values())
    report["shards_not_checked"] = sorted(
        {one.shard_id for one in collection.unfinished} - set(finished)
    )
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 1 if report["misrouted"] else 0


def is_main(row: Mapping) -> bool:
    return row["reading"] == "solo" and row["question_id"].endswith(f"/{DIFF}")


def write_report(shards: Sequence[Path]) -> tuple[dict, list[str]]:
    """쓰기가 들어갔는가: 조각 손실이 낮아진 가지와 `base`와 다른 본 질문의 출력."""
    base: dict[str, list[int]] = {}
    write: list[dict] = []
    for folder in shards:
        for row in answers(folder):
            if is_main(row) and row["condition"] == "base":
                base[row["question_id"]] = row["output_token_ids"]
            elif is_main(row) and row["condition"] == "write" and not row["not_generated"]:
                write.append(row)
    branches: dict[int, Counter] = {}
    for folder in shards:
        path = results_of(folder) / "recall.jsonl"
        if not path.is_file():
            continue
        losses: dict[str, dict] = {}
        for row in rows.read_rows(path, "recall"):
            losses.setdefault(row["branch_id"], {})[row["phase"]] = row["loss"]
        for branch_id, found in losses.items():
            count = branches.setdefault(ids.parse_branch_id(branch_id).k, Counter())
            before, after = found.get("before"), found.get("after")
            lower = before is not None and after is not None and after < before
            count.update(solo_branches=1, loss_lower_after_write=int(lower))
    different = sum(row["output_token_ids"] != base[row["question_id"]] for row in write)
    report = {
        "piece_loss": {f"k={k}": dict(count) for k, count in sorted(branches.items())},
        "main_write_answers": len(write),
        "main_write_answers_differing_from_base": different,
        "distinct_main_write_outputs": len({tuple(row["output_token_ids"]) for row in write}),
    }
    problems = []
    if not different:
        problems.append("쓴 뒤의 본 질문 출력이 모두 `base`와 같다(쓰기가 들어가지 않았다)")
    if not sum(count["loss_lower_after_write"] for count in branches.values()):
        problems.append("쓴 뒤 조각 손실이 낮아진 가지가 없다")
    return report, problems


def stored_report(shards: Sequence[Path], expected: int) -> tuple[dict, list[str]]:
    metas, tensors = 0, 0
    for folder in shards:
        for meta in (results_of(folder) / "branches").rglob("meta.json"):
            metas += json.loads(meta.read_bytes())["restore_check"] is not None
            tensors += (meta.parent / "branch.safetensors").is_file()
    problems = []
    if not metas == tensors == expected:
        problems.append(f"텐서를 저장한 가지: {metas}, 파일 {tensors}, 계획 {expected}")
    return {"with_tensors": tensors, "planned": expected}, problems


# --- 다시 묻기 -------------------------------------------------------------------------


def choose_branch(shards: Sequence[Path]) -> tuple[Path, str]:
    """텐서가 있는 조각 직후 가지 가운데 본 질문의 출력이 `base`와 가장 많이 다른 것."""
    base = {
        row["question_id"]: row["output_token_ids"]
        for folder in shards
        for row in answers(folder)
        if is_main(row) and row["condition"] == "base"
    }
    best: tuple[int, str, Path] | None = None
    for folder in shards:
        different: Counter = Counter()
        for row in answers(folder):
            if is_main(row) and row["condition"] == "write" and not row["not_generated"]:
                different[row["branch_id"]] += row["output_token_ids"] != base[row["question_id"]]
        for branch_id, number in different.items():
            tensors = results_of(folder) / "branches" / branch_id / "branch.safetensors"
            if tensors.is_file() and (best is None or (number, branch_id) > best[:2]):
                best = (number, branch_id, folder)
    if best is None:
        raise CommandFailed("there is no stored solo branch to ask again")
    return best[2], best[1]


def different_answers(before: Sequence[Mapping], again: Sequence[Mapping]) -> list[str]:
    """처음 답과 token이 다른 (질문, 조건)."""
    new = {(row["question_id"], row["condition"]): row["output_token_ids"] for row in again}
    return [
        f"{row['question_id']} {row['condition']}"
        for row in before
        if new.get((row["question_id"], row["condition"])) != row["output_token_ids"]
    ]


def reask(request_path: str) -> int:
    """저장한 가지를 새 프로세스에서 올려 질문을 하나씩 다시 묻는다(부모 프로세스가 부른다)."""
    import torch

    from experiments.p1.spk1.common import lm
    from fcl.model.fast import store
    from fcl.model.fast.attach import attach
    from fcl.model.fast.branch import BranchSpec

    request = json.loads(Path(request_path).read_bytes())
    torch.set_num_threads(request["threads"])
    loaded = lm.load_base(request["model"], dtype="float32", device="cpu")
    world = World(Path(request["world"]))
    found = []
    with attach(loaded.model, BranchSpec(), init_seed=world.init_seed) as attachment:
        attachment.use(store.load_tensors(request["branch"]))
        for row in request["rows"]:
            text = world.text(row["question_id"], "solo", row["condition"])
            generation = lm.generate_one(
                loaded.model,
                lm.user_prompt_ids(loaded.tokenizer, text),
                question_id=row["question_id"],
                group=lm.QuestionGroup("solo", row["condition"], DIFF, request["branch_id"]),
                stop_ids=loaded.stop_token_ids,
                counters=lm.Counters(),
                phase="judgement",
            )
            found.append(
                {
                    "question_id": row["question_id"],
                    "condition": row["condition"],
                    "output_token_ids": list(generation.token_ids),
                }
            )
    rows.create_once(request["out"], json.dumps(found, indent=1).encode("utf-8"))
    return 0


def reask_report(out: Path, model: Path, shards: Sequence[Path], threads: int) -> tuple:
    folder, branch_id = choose_branch(shards)
    before = [
        {key: row[key] for key in ("question_id", "condition", "output_token_ids")}
        for row in answers(folder)
        if is_main(row) and row["branch_id"] == branch_id
    ]
    attempt = 1
    while (out / f"reask-{attempt}.request.json").exists():
        attempt += 1
    request = out / f"reask-{attempt}.request.json"
    answer = out / f"reask-{attempt}.answers.json"
    record = {
        "model": str(model),
        "world": str(out / "worlds" / ids.parse_shard_id(folder.name).world),
        "branch": str(results_of(folder) / "branches" / branch_id),
        "branch_id": branch_id,
        "threads": threads,
        "rows": before,
        "out": str(answer),
    }
    rows.create_once(request, json.dumps(record, indent=1).encode("utf-8"))
    command(out, "experiments.p1.spk1.rehearse", "--reask", request)
    again = json.loads(answer.read_bytes())
    different = different_answers(before, again)
    own = [row for row in before if row["condition"] == "write"]
    report = {
        "shard": folder.name,
        "branch_id": branch_id,
        "asked": Counter(row["condition"] for row in before),
        "different_from_first": len(different),
        "distinct_outputs": len({tuple(row["output_token_ids"]) for row in again}),
    }
    problems = [f"다시 물은 답이 다르다: {one}" for one in different[:5]]
    if len(own) != 20 or len(again) != len(before):
        problems.append(f"그 조각의 본 질문 20개를 다시 묻지 않았다: {len(own)}, {len(again)}")
    return report, problems


# --- 판정의 결과 -----------------------------------------------------------------------


def result_report(result_path: Path, again_path: Path) -> tuple[dict, list[str]]:
    record = json.loads(result_path.read_bytes())
    equal = record == json.loads(again_path.read_bytes())
    problems = []
    if not equal:
        problems.append("다시 채점하고 판정한 result.json이 처음과 다르다")
    table = tables.table_rows(record)
    order = tables.HEADERS["A"].index("걸린 순서")
    verdict = tables.HEADERS["A"].index("예비 판정과 표시")
    if record["mark"] != MARK or record["counts_as_evidence"]:
        problems.append("리허설 표시가 없다")
    if not table["A"] or any(
        not row[order].isdigit() or MARK not in row[verdict] for row in table["A"]
    ):
        problems.append("표 A의 줄에 걸린 순서나 리허설 표시가 없다")
    if not (table["B"] and table["C"] and table["E"]):
        problems.append("표 B, C, E 가운데 빈 것이 있다")
    judged_groups = [row for row in table["E"] if row[0].endswith("첫 부분") and row[2]]
    if any(MARK not in row[1] for row in judged_groups):
        problems.append("표 E의 판정에 리허설 표시가 없다")
    if record["whole"]["result"] != tables.NOT_RUN or set(table["D"][0]) != {tables.NOT_RUN}:
        problems.append("SPK-1 전체나 표 D가 NOT RUN이 아니다")
    text = (result_path.parent / "tables.md").read_text("utf-8")
    if any(f"**{title}**" not in text for title in tables.TITLES.values()) or MARK not in text:
        problems.append("tables.md에 표나 리허설 표시가 없다")
    return {
        "mark": record["mark"],
        "table_A": [
            {"k": row[1], "order": row[order], "verdict": row[verdict]} for row in table["A"]
        ],
        "table_E": [row[:2] for row in table["E"]],
        "whole": record["whole"]["result"],
        "table_D": tables.NOT_RUN,
        "auxiliary_batch": record["auxiliary_batch"],
        "auxiliary_equivalence": record["auxiliary_equivalence"],
        "unfinished": record["unfinished"],
        "rejudge_equal": equal,
    }, problems


# --- 전체 -----------------------------------------------------------------------------


def git_state() -> dict:
    root = codehash.REPO_ROOT
    if not os.path.lexists(Path(root) / ".git"):
        return {"commit": None, "porcelain": None}
    status = codehash.git(root, "status", "--porcelain", "--untracked-files=all")
    return {
        "commit": codehash.git(root, "rev-parse", "HEAD").decode().strip(),
        "porcelain": status.decode("utf-8", "replace").splitlines(),
    }


def sha256_list(out: Path) -> str:
    lines = []
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append(f"{digest}  {path.relative_to(out).as_posix()}\n")
    return "".join(lines)


def start_session(out: Path, shape: Mapping, argv: Sequence[str]) -> None:
    """같은 폴더는 같은 규모로만 이어 돈다. 실행마다 commit과 작업 트리의 상태를 남긴다."""
    path = out / "shape.json"
    if path.is_file():
        if json.loads(path.read_bytes()) != shape:
            raise ValueError("the folder holds a rehearsal of another shape")
    elif any(out.iterdir()):
        raise ValueError("--out is an empty folder or one of an earlier rehearsal")
    else:
        rows.create_once(path, json.dumps(shape).encode("utf-8"))
    with open(out / "sessions.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps({"argv": list(argv), **git_state()}) + "\n")


def rehearse(options, argv: Sequence[str]) -> int:
    out = shard.check_output_root(options.out)
    out.mkdir(parents=True, exist_ok=True)
    shape = {
        "world_seeds": options.world_seeds,
        "k": options.k,
        "skip_optional": options.skip_optional,
        "aux_batch": options.aux_batch,
        "procs": options.procs,
        "threads": options.threads,
    }
    if (out / "rehearsal.json").exists():
        raise ValueError("the rehearsal in this folder is already finished")
    start_session(out, shape, argv)
    _THREADS[0] = options.threads
    full = {"world_seeds": list(bank.JUDGEMENT_SEEDS), "k": list(formats.STEPS)}
    reduced = {
        name: shape[name]
        for name, value in (*full.items(), ("skip_optional", 0))
        if shape[name] != value
    } or None
    say(f"{MARK}. 줄인 것: {json.dumps(reduced, ensure_ascii=False)}")

    say("소형 모델, 일반 글 자리의 글, 세계")
    model = make_model(out)
    text = make_general_text(out, model)
    worlds = out / "worlds"
    make_worlds(out, model, "cal", [bank.CAL_SEED])
    make_worlds(out, model, "main", options.world_seeds)
    source = ("--worlds-dir", worlds, "--general-text", text, "--rehearsal")
    weights = ("--base-dir", f"{TINY}={model}")
    speed = ("--procs", options.procs, "--threads", options.threads)

    say("보정 단계의 실행 설정")
    first = out / "settings-calibration" / "settings-calibration.json"
    if not first.is_file():
        command(
            out, "experiments.p1.spk1.runner", "settings", "--phase", "calibration", *source,
            *weights, "--aux-batch", options.aux_batch, "--k", *options.k, "--out", first.parent,
        )  # fmt: skip

    say("보정과 관문")
    calibration = finished_run(out, "calibrate", calibrated)
    if calibration is None:
        calibration, resume = next_run(out, "calibrate")
        command(
            out, "experiments.p1.spk1.runner", "calibrate", "--settings", first, *source,
            *weights, *speed, *resume, "--out", calibration,
        )  # fmt: skip

    say("판정 단계의 실행 설정")
    second = out / "settings-judgement"
    chosen = second / "settings-judgement.json"
    if not (chosen.is_file() and (second / "calibration.json").is_file()):
        if os.path.lexists(second):
            set_aside(second)
        command(
            out, "experiments.p1.spk1.runner", "settings", "--phase", "judgement", *source,
            "--settings", first, "--calibration", calibration / "calibration.json",
            "--world-seeds", *options.world_seeds, "--k", *options.k, "--out", second,
        )  # fmt: skip

    say("판정 단계의 계획")
    skip = ("--skip-optional", options.skip_optional)
    text_of_plan = command(
        out, "experiments.p1.spk1.runner", "plan", "--settings", chosen, *skip, capture=True
    )
    planned = json.loads(text_of_plan)["judgement"]
    rows.create_once(out / f"plan-{len(list(out.glob('plan-*.json'))) + 1}.json",
                     text_of_plan.encode("utf-8"))

    say("판정 실행, 채점, 판정")
    run = finished_run(out, "judge", judged)
    if run is None:
        run, resume = next_run(out, "judge")
        command(
            out, "experiments.p1.spk1.runner", "judge", "--settings", chosen, *source, *weights,
            *speed, *skip, *resume, "--out", run,
        )  # fmt: skip

    say("다시 채점하고 다시 판정")
    if not (out / "scores.jsonl").is_file():
        command(
            out, "experiments.p1.spk1.judge", "score", "--worlds-dir", worlds, "--out",
            out / "scores.jsonl", run,
        )  # fmt: skip
    again = out / "rejudge"
    if not (again / "tables.md").is_file():
        if os.path.lexists(again):
            set_aside(again)
        command(
            out, "experiments.p1.spk1.judge", "judge", "--settings", chosen, "--worlds-dir",
            worlds, "--general-text", text, "--calibration", second / "calibration.json",
            "--weights", f"{SLOT}={model}", "--out", again, run,
        )  # fmt: skip

    say("저장한 출력의 대조")
    return report(out, model, shape, reduced, calibration, run, planned)


def report(out, model, shape, reduced, calibration, run, planned) -> int:
    problems: list[str] = []
    stage = json.loads((calibration / "stage.json").read_bytes())
    ran = shard_folders(calibration)
    calibration_report, found = count_report(
        stage, plan.total([folder.name for folder in ran], formats.CALIBRATION), ran
    )
    problems += found
    calibration_report.update(
        run=calibration.name,
        gate=stage["bases"],
        stopped_at_gate=stage["stopped_at_gate"],
        note=stage["note"],
    )

    stage = json.loads((run / "stage.json").read_bytes())
    shards = shard_folders(run)
    expected = {**planned["counts"], **planned["outside"]}
    judgement, found = count_report(stage, expected, shards)
    problems += found
    if len(shards) != planned["shard_count"] or stage.get("failed") or stage.get("remaining"):
        problems.append("계획한 shard가 모두 OK로 끝나지 않았다")
    judgement["run"] = run.name
    judgement["planned_shards"] = planned["shard_count"]
    judgement["stored_branches"], found = stored_report(shards, planned["stored_branches"][SLOT])
    problems += found
    main = judgement["generation"].get("main", {})
    if main.get("questions") != main.get("generate_calls"):
        problems.append("본 판정 생성이 하나씩이 아니다")

    wiring = wiring_report(out / "worlds", shards)
    problems += wiring["first_misrouted"]
    written, found = write_report(shards)
    problems += found
    asked_again, found = reask_report(out, model, shards, shape["threads"])
    problems += found
    verdicts, found = result_report(run / "judge" / "result.json", out / "rejudge" / "result.json")
    problems += found

    sessions = [json.loads(line) for line in (out / "sessions.jsonl").read_text().splitlines()]
    record = {
        "counts_as_evidence": False,
        "mark": MARK,
        "reduced": reduced,
        "shape": shape,
        "code_sha256": codehash.code_sha256(codehash.REPO_ROOT),
        "sessions": sessions,
        "aborted": sorted(path.name for path in out.rglob("*.aborted-*") if path.is_dir()),
        "calibration": calibration_report,
        "judgement": judgement,
        "wiring": {name: wiring[name] for name in ("checked_rows", "misrouted")},
        "write_check": written,
        "asked_again": asked_again,
        "verdicts": verdicts,
        "problems": problems,
    }
    payload = json.dumps(record, ensure_ascii=False, indent=1)
    rows.create_once(out / "rehearsal.json", payload.encode("utf-8"))
    rows.create_once(out / "SHA256SUMS", sha256_list(out).encode("utf-8"))
    for problem in problems:
        say(f"어긋남: {problem}")
    say(f"{MARK}. {'통과' if not problems else '실패'}: rehearsal.json, SHA256SUMS")
    return 1 if problems else 0


def parser() -> argparse.ArgumentParser:
    whole = argparse.ArgumentParser(
        prog="python -m experiments.p1.spk1.rehearse",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    whole.add_argument("--out", help="결과 폴더(git 작업 트리 밖)")
    whole.add_argument(
        "--world-seeds", type=int, nargs="+", default=list(bank.JUDGEMENT_SEEDS),
        help="판정 세계(줄이는 것은 시험만)",
    )  # fmt: skip
    whole.add_argument(
        "--k", type=int, nargs="+", choices=formats.STEPS, default=list(formats.STEPS),
        help="쓰기 step 수(줄이는 것은 시험만)",
    )  # fmt: skip
    whole.add_argument(
        "--skip-optional", type=int, choices=range(len(plan.SKIP_ORDER) + 1), default=0,
        help="runner judge의 같은 인자(시험만)",
    )  # fmt: skip
    whole.add_argument("--procs", type=int, default=2, help="runner의 동시 프로세스 수")
    whole.add_argument("--threads", type=int, default=1, help="프로세스마다의 CPU 스레드 수")
    whole.add_argument("--aux-batch", type=int, default=8, help="보조 생성의 묶음 크기")
    whole.add_argument(
        "--wiring", nargs="+", action="extend", metavar="RUN",
        help="리허설 대신 이 run 폴더들의 답 행의 가지를 본다. --worlds-dir만 함께 준다",
    )  # fmt: skip
    whole.add_argument("--worlds-dir", help="--wiring이 읽을 세계 폴더들이 있는 폴더")
    whole.add_argument("--reask", help=argparse.SUPPRESS)  # 다시 묻는 하위 프로세스
    return whole


def _terminated(signum, frame) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    for child in _RUNNING:
        child.terminate()
        child.wait()
    raise SystemExit(128 + signum)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    whole = parser()
    options = whole.parse_args(argv)
    if options.wiring is not None or options.worlds_dir is not None:
        given = {word.partition("=")[0] for word in argv if word.startswith("--")}
        if given != {"--wiring", "--worlds-dir"}:
            whole.error("--wiring and --worlds-dir are given together, without any other argument")
        try:
            return check_wiring(options.wiring, options.worlds_dir)
        except (shard.ShardError, ValueError, OSError, KeyError, TypeError,
                AttributeError) as error:  # fmt: skip
            print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
            return 2
    if options.reask is not None:
        return reask(options.reask)
    if options.out is None:
        whole.error("--out is required")
    previous = signal.signal(signal.SIGTERM, _terminated)
    try:
        return rehearse(options, argv)
    except (CommandFailed, shard.ShardError, ValueError, OSError) as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1 if isinstance(error, CommandFailed) else 2
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    sys.exit(main())
