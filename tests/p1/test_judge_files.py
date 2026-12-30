"""실제 파일로 하는 판정의 시험: 생성기가 만든 세계, 손으로 적은 answers, `run_shard`가 만든 shard.

모델은 없다. 가중치의 sha256은 지어낸 글자이고 GPU의 이름도 그렇다(host의 사실을 읽지 않는다).
여기에는 도우미와 `runs.py`의 시험(수용할 수 없는 실행이 순서 1이 되는가)이 있다.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from experiments.p1.spk1.common import codehash, ids, shard
from experiments.p1.spk1.common import rows as formats
from experiments.p1.spk1.common.shard import ShardInvalid
from experiments.p1.spk1.judge import runs, settings
from experiments.p1.spk1.toy_world import files, names
from tests.p1.test_common_shard import _repository
from tests.p1.test_judge_common import text_rows, total_for
from tests.p1.test_world_common import world as real_world

GPU = "Test GPU 24GB"
LIBRARIES = {"python": "3.12.0", "torch": "2.9.1", "transformers": "4.57.6", "safetensors": "0.6.2"}
FACTS = {
    "os": {"pretty_name": "Test OS"},
    "cpu_model": "Test CPU",
    "cpu_count": 8,
    "gpu_driver": "570.00",
    "torch": {"cuda_build": "12.8"},
    "libraries": LIBRARIES,
    "gpus": [{"name": GPU, "memory_bytes": 24 * 1024**3, "compute_capability": "8.9"}],
}
MAIN = ("toy1-main-2000", "toy1-main-2001", "toy1-main-2002")
CAL = "toy1-cal-1000"
GOOD = (4, 32, 24, 4)
FLAT = {value: {"lower": -3.0, "capital": -4.0} for value in formats.VALUES}
TOKEN_IDS = {
    value: {"lower": 2 * n, "capital": 2 * n + 1} for n, value in enumerate(formats.VALUES)
}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture(autouse=True)
def fixed_facts(monkeypatch):
    """manifest의 환경 사실. 시험하는 host의 GPU나 판본이 결과에 닿지 않게 한다."""
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)


# 지어낸 모델 폴더의 파일(이름 -> 내용). 여기의 설정과 shard는 그 sha256을 적는다.
MODEL_FILES = {
    base: {"model.safetensors": f"{base} weights", "tokenizer.json": "tokenizer"}
    for base in ("s135", "s360")
}


def register_invented(patch: pytest.MonkeyPatch) -> None:
    """지어낸 파일을 등록한 기반 파일로 바꿔 둔다. 그러지 않으면 리허설이 아닌 설정은 거부된다."""
    changed = {}
    for base, one in ids.BASES.items():
        invented = {name: sha(text) for name, text in MODEL_FILES[base].items()}
        changed[base] = dataclasses.replace(one, files=invented)
    patch.setattr(ids, "BASES", changed)


# --- 파일 만들기 --------------------------------------------------------------------------


def write_worlds(folder: Path, world_ids) -> Path:
    for name in world_ids:
        (folder / name).mkdir(parents=True)
        files.write_records(folder / name, real_world(name))
        files.write_checks(folder / name, {"passed": True, "runnable": True})
    return folder


def make_settings(worlds: Path, text: Path, **changes) -> dict:
    """판정 단계의 설정. 모든 sha256은 실제 파일에서 낸다."""
    rehearsal = changes.pop("rehearsal", False)
    phase = changes.pop("phase", "judgement")
    steps = changes.pop("k", [1, 3, 10])
    bases = changes.pop("bases", ["s135", "s360"])
    documents = codehash.registered_documents()
    record = {
        "format": "spk1-settings-1",
        "phase": phase,
        "rehearsal": rehearsal,
        "bases": {
            key: {
                "model_id": "random-init-tiny" if rehearsal else ids.BASES[key].model_id,
                "revision": "0" * 40 if rehearsal else ids.BASES[key].revision,
                "files": {name: sha(text) for name, text in MODEL_FILES[key].items()},
                "chat_template_sha256": sha("template"),
            }
            for key in bases
        },
        "worlds": {
            path.name: files.world_sha256(path)
            for path in sorted(worlds.iterdir())
            if path.name.startswith("toy1-cal" if phase == "calibration" else "toy1-main")
        },
        "word_lists": {name: names.lists()[1][name]["sha256"] for name in names.lists()[0]},
        "general_text": {
            "sources": [
                {
                    "title": "Pride and Prejudice",
                    "repository": "standardebooks/jane-austen_pride-and-prejudice",
                    "commit": "91ffbebc833e7e4d06730afbb81a6024dc92e7cc",
                },
                {
                    "title": "The Origin of Species",
                    "repository": "standardebooks/charles-darwin_the-origin-of-species",
                    "commit": "89ee3f1a6fb4eaa9c67fc80444ec69d12e0b4716",
                },
            ],
            "sha256": hashlib.sha256(text.read_bytes()).hexdigest(),
            "windows": 32,
            "window_tokens": 256,
        },
        "branch": {"site": "down-all-r8"},
        "write_settings": {**ids.write_settings(eta=1.0), "eta": None},
        "k": steps,
        "eta": {key: {str(k): "0.1" for k in steps} for key in bases},
        "calibration_sha256": sha("calibration"),
        "generation": {
            "main_batch": 1, "auxiliary_batch": 1, "auxiliary_equivalence": "직렬",
        },
        "decode": {"strategy": "greedy", "temperature": 0, "max_new_tokens": 16},
        "documents": {
            name: documents[name]
            for name in ("experiments/p1/spk1/criteria.md", "experiments/p1/spk1/toy_world_spec.md")
        },
        "code_sha256": codehash.code_sha256(),
        "libraries": LIBRARIES,
        "gpu": GPU,
    }  # fmt: skip
    if phase == "calibration":
        record |= {"eta": None, "calibration_sha256": None}
    return {**record, **changes}


def save(path: Path, record) -> Path:
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def main_questions(records: dict) -> dict[str, list[str]]:
    """조각 id -> 본 판정 질문(질문 id 순)."""
    found: dict[str, list[str]] = {}
    for row in sorted(records["questions.jsonl"], key=lambda row: row["question_id"]):
        if row["question_id"].endswith("/diff"):
            found.setdefault(row["pieces"]["solo"][0], []).append(row["question_id"])
    return found


class Maker:
    """설정 하나로 shard를 만든다. 답은 쌍마다 40문항의 맞힌 수로 정한다."""

    def __init__(self, settings_path: Path, code_root: Path = codehash.REPO_ROOT, world=real_world):
        self.world = world  # 세계 id -> 세계 폴더에 적은 기록
        self.record = json.loads(settings_path.read_bytes())
        self.sha256 = hashlib.sha256(settings_path.read_bytes()).hexdigest()
        self.code_root = code_root

    def write_settings(self, eta: str) -> dict:
        return {**self.record["write_settings"], "eta": float(eta)}

    def config(self, base: str, world: str | None, eta: str | None) -> dict:
        model = self.record["bases"][base]
        config = {
            "settings_sha256": self.sha256,
            "model": {
                "id": model["model_id"], "revision": model["revision"], "files": model["files"],
                "tokenizer_sha256": model["files"]["tokenizer.json"],
                "chat_template_sha256": model["chat_template_sha256"], "dtype": "float32",
            },
            "world_sha256": self.record["general_text"]["sha256"]
            if world is None
            else self.record["worlds"][world],
            "generator_version": "toy1", "served_context_w": 8192, "stop_token_ids": [2],
            "question_batch": self.record["generation"]["auxiliary_batch"],
            "criteria_sha256": self.record["documents"]["experiments/p1/spk1/criteria.md"],
            "toy_world_spec_sha256": self.record["documents"][
                "experiments/p1/spk1/toy_world_spec.md"
            ],
            "value_token_ids": TOKEN_IDS,
        }  # fmt: skip
        if eta is not None:
            config["write_settings"] = self.write_settings(eta)
            config["general_text_sha256"] = self.record["general_text"]["sha256"]
        return config

    def branch(self, base: str, k: int, eta: str, context: str, reading: str) -> str:
        seed = ids.parse_world_id(ids.parse_context_id(context)[0]).seed
        init_seed = 100 if seed == 1000 else seed - 2000
        digest = ids.write_settings_hash(self.write_settings(eta))
        return ids.branch_id(context, base, "down-all-r8", digest, k, init_seed, reading)

    def meta(self, base: str, branch: str, eta: str, **changes) -> dict:
        """실행기처럼 쓴 조각과 쓰기 설정의 본문을 적는다. 복원 검사는 텐서를 저장하는 가지에만 있다
        (toy_world_spec.md 9.4절)."""
        found = ids.parse_branch_id(branch)
        world, c = ids.parse_context_id(found.context)
        stored = ids.parse_world_id(world).split == "main" and (
            found.reading.startswith("v") or found.reading == f"solo-p{c % 5 + 1}"
        )
        pieces = [f"{found.context}/{name}" for name in ("p1", "p2", "p3", "p4", "p5", "r1")]
        number = int(found.reading[-1])
        return {
            "branch_id": branch,
            "base_model_revision": self.record["bases"][base]["revision"],
            "base_weights_sha256": {
                name: digest
                for name, digest in self.record["bases"][base]["files"].items()
                if name.endswith(".safetensors")
            },
            "write_settings": self.write_settings(eta),
            "write_settings_sha256": ids.write_settings_hash(self.write_settings(eta)),
            "source_root_ids": pieces[:number]
            if found.reading.startswith("v")
            else [pieces[number - 1]],
            "code_sha256": self.record["code_sha256"],
            "diverged": False,
            "restore_check": PASSED if stored else None,
            **changes,
        }

    def shard(self, root: Path, base: str, world: str | None, *, k=None, eta=None, **options):
        """shard 하나. `options`: counts, ratio, function, config, metas, nonfinite, invalid, rewrite.

        `metas`가 발산했다고 적은 조각의 가지는 답이 모두 「생성하지 않음」이고 일반 글 행이 없다.
        `ratio`는 수이거나, 조각마다의 수를 주는 함수다. `rewrite`는 답 행의 목록을 받아 고친 목록을 준다.
        """
        kind = "general-text" if world is None else "control" if k is None else "write"
        split = world is not None and ids.parse_world_id(world).split
        chosen = eta if split == "cal" else None
        name = ids.shard_id(base, world, kind=kind, k=k, eta=chosen and float(chosen))
        if kind == "write" and eta is None:
            eta = self.record["eta"][base][str(k)]
        config = {**self.config(base, world, eta), **options.pop("config", {})}
        return shard.run_shard(
            root, name, config, lambda results: self._body(results, base, world, k, eta, **options),
            code_root=self.code_root,
        )  # fmt: skip

    def _body(
        self, results: Path, base, world, k, eta, counts=GOOD, ratio=1.0, function=True,
        metas=None, nonfinite=(), invalid=None, miss=("other", "rival", "other", "other"),
        rewrite=None,
    ) -> None:  # fmt: skip
        if invalid is not None:
            raise ShardInvalid(invalid)
        if world is None:
            formats.write_rows(
                results / "general_text.jsonl", "general_text", text_rows(None, total_for(ratio))
            )
            return
        if function is not None:
            save(results / "function_check.json", {"passed": function, "different_elements": 0})
        records = self.world(world)
        oracle = {row["question_id"]: row for row in records["oracle.jsonl"]}
        asked = main_questions(records)
        half = len(records["plan.json"]["wrong_context"]) // 2
        # 실행기는 쓰기가 발산한 가지로 묻지도 일반 글을 재지도 않는다.
        dead = {piece for piece in asked if metas and metas(piece).get("diverged") is True}
        rows = []
        for piece, questions in asked.items():
            context, number = ids.parse_piece_id(piece)
            name, c = ids.parse_context_id(context)
            twin = ids.context_id(name, (c + half) % (2 * half))
            for place, condition in enumerate(("base", "ctx", "write", "wrong")):
                if (condition in ("write", "wrong")) != (k is not None):
                    continue
                if condition == "wrong" and half == 1:  # 보정 세계에서는 돌리지 않는다
                    continue
                # 쌍의 앞 조각이 한 문항 더 맞힌다(홀수일 때).
                hits = (counts[place] + (c < half)) // 2
                branch = None
                if k is not None:
                    where = context if condition == "write" else twin
                    branch = self.branch(base, k, eta, where, f"solo-p{number}")
                read_from = ids.piece_id(where, number) if k is not None else None
                for n, question in enumerate(questions):
                    if read_from in dead:
                        rows.append(
                            formats.skipped_answer_row(
                                question_id=question, reading="solo", condition=condition,
                                branch_id=branch,
                            )
                        )  # fmt: skip
                        continue
                    row = oracle[question]
                    text = {"rival": row["rival"], "other": "nothing to say"}[miss[place]]
                    finite = (question, condition) not in nonfinite
                    rows.append(
                        formats.answer_row(
                            question_id=question, reading="solo", condition=condition,
                            branch_id=branch, output=row["answer"] if n < hits else text,
                            output_token_ids=[1], stop_reason="eos", first_logits_finite=finite,
                            value_logprobs=FLAT,
                        )
                    )  # fmt: skip
        (results / "answers").mkdir()
        formats.write_rows(
            results / "answers" / "all.jsonl", "answer", rewrite(rows) if rewrite else rows
        )
        if k is None:
            return
        texts = []
        for piece in asked:
            context, number = ids.parse_piece_id(piece)
            branch = self.branch(base, k, eta, context, f"solo-p{number}")
            changes = metas(piece) if metas else {}
            folder = results / "branches" / branch
            folder.mkdir(parents=True)
            save(folder / "meta.json", self.meta(base, branch, eta, **changes))
            if piece in records["plan.json"]["general_text_pieces"] and piece not in dead:
                one = ratio(piece) if callable(ratio) else ratio
                texts += text_rows(branch, total_for(one))
        formats.write_rows(results / "general_text.jsonl", "general_text", texts)


@pytest.fixture(scope="module")
def sources(tmp_path_factory) -> tuple[Path, Path]:
    """(세계 하나의 폴더, 일반 글 파일)."""
    folder = tmp_path_factory.mktemp("sources")
    text = folder / "general_text.jsonl"
    text.write_text("a general text\n")
    return write_worlds(folder / "worlds", MAIN[:1]), text


def small(sources, tmp_path: Path, **changes) -> Path:
    """기반 하나, 세계 하나, k 하나의 리허설 설정. 판정은 언제나 표본이 모자란 순서 2다."""
    given = {"rehearsal": True, "bases": ["s135"], "k": [1], **changes}
    return save(tmp_path / "settings.json", make_settings(*sources, **given))


def three(maker: Maker, root: Path, control=None, write=None, text=None) -> list:
    """칸 하나를 이루는 shard 셋."""
    return [
        maker.shard(root, "s135", MAIN[0], **(control or {})),
        maker.shard(root, "s135", MAIN[0], k=1, **(write or {})),
        maker.shard(root, "s135", None, **(text or {})),
    ]


def outcome(sources, settings_path: Path, *run_folders, base_problems=None) -> dict:
    """설정의 첫 칸의 결과."""
    worlds, text = sources
    chosen = settings.load(settings_path)
    problems = settings.source_problems(chosen.record, worlds, text)
    found = runs.collect(run_folders)
    loaded = runs.load_worlds(chosen.record["worlds"], worlds)
    problems += runs.plan_problems(loaded)
    return runs.judge(chosen, loaded, found, problems, None, base_problems)[0].result


# --- 순서 1 ----------------------------------------------------------------------------


def test_a_run_that_matches_its_settings_has_no_problem(sources, tmp_path):
    path = small(sources, tmp_path)
    three(Maker(path), tmp_path / "run")
    result = outcome(sources, path, tmp_path / "run")
    assert (result["order"], result["problems"], result["pairs"]) == (2, [], 20)
    assert result["accuracy"]["ctx"]["correct"] == 32 * 20
    assert result["ppl"]["mean_ratio"] == 1.0


SPOILED = {
    "criteria.md": ("documents", "experiments/p1/spk1/criteria.md"),
    "toy_world_spec.md": ("documents", "experiments/p1/spk1/toy_world_spec.md"),
    "세계 toy1-main-2000": ("worlds", MAIN[0]),
    "일반 글": ("general_text", "sha256"),
    "낱말 목록": ("word_lists", "words.txt"),
}


@pytest.mark.parametrize("what", SPOILED)
def test_a_registered_hash_that_is_not_the_actual_one_is_invalid(what, sources, tmp_path):
    """shard는 설정과 같은 값을 적었다. 실제 파일만 다르다."""
    part, name = SPOILED[what]
    record = make_settings(*sources, rehearsal=True, bases=["s135"], k=[1])
    record[part] = {**record[part], name: "9" * 64}
    path = save(tmp_path / "settings.json", record)
    three(Maker(path), tmp_path / "run")
    result = outcome(sources, path, tmp_path / "run")
    assert (result["order"], result["judgement"]) == (1, "INVALID")
    assert result["problems"] == [f"{what}이(가) 설정에 등록한 것과 다르다"]


def test_a_registered_code_hash_that_is_not_the_actual_one_is_invalid(sources, tmp_path):
    path = small(sources, tmp_path, code_sha256="9" * 64)
    three(Maker(path), tmp_path / "run")
    result = outcome(sources, path, tmp_path / "run")
    assert result["order"] == 1
    assert result["problems"][0] == "코드 경로의 내용 hash이(가) 설정에 등록한 것과 다르다"


def test_shards_of_another_code_are_invalid(sources, tmp_path):
    path = small(sources, tmp_path)
    three(Maker(path, _repository(tmp_path / "code")), tmp_path / "run")
    result = outcome(sources, path, tmp_path / "run")
    assert result["order"] == 1 and len(result["problems"]) == 3
    assert all("코드 경로의 내용 hash" in problem for problem in result["problems"])


def _files(**changes) -> dict:
    model = {
        "id": "random-init-tiny", "revision": "0" * 40, "dtype": "float32",
        "files": {"model.safetensors": sha("s135 weights"), "tokenizer.json": sha("tokenizer")},
        "tokenizer_sha256": sha("tokenizer"), "chat_template_sha256": sha("template"),
    }  # fmt: skip
    return {"model": {**model, **changes}}


RECORDED = {
    "criteria.md": ("control", {"criteria_sha256": "9" * 64}),
    "toy_world_spec.md": ("write", {"toy_world_spec_sha256": "9" * 64}),
    "세계 toy1-main-2000": ("control", {"world_sha256": "9" * 64}),
    "일반 글": ("write", {"general_text_sha256": "9" * 64}),
    "일반 글 ": ("text", {"world_sha256": "9" * 64}),
    "가중치와 tokenizer 파일": (
        "write", _files(files={"model.safetensors": "9" * 64, "tokenizer.json": sha("tokenizer")}),
    ),
    "모델 revision": ("control", _files(revision="1" * 40)),
    "chat template": ("text", _files(chat_template_sha256="9" * 64)),
    "수치의 종류": ("write", _files(dtype="float16")),
    "쓰기 설정": ("write", {"write_settings": ids.write_settings(eta=0.3)}),
    "보조 생성의 묶음 크기": ("control", {"question_batch": 8}),
}  # fmt: skip


@pytest.mark.parametrize("what", RECORDED)
def test_a_shard_that_recorded_something_else_is_invalid(what, sources, tmp_path):
    part, change = RECORDED[what]
    path = small(sources, tmp_path)
    done = three(Maker(path), tmp_path / "run", **{part: {"config": change}})
    assert [one.status for one in done] == ["OK"] * 3
    result = outcome(sources, path, tmp_path / "run")
    changed = done[["control", "write", "text"].index(part)].shard_id
    assert result["order"] == 1
    assert result["problems"] == [f"{changed}: {what.strip()}이(가) 설정에 등록한 것과 다르다"]


def test_a_shard_that_says_it_is_evidence_in_a_rehearsal_is_invalid(sources, tmp_path):
    path = small(sources, tmp_path)
    (tmp_path / "one").mkdir()
    done = three(Maker(path), tmp_path / "one", write={"config": {"counts_as_evidence": True}})
    result = outcome(sources, path, tmp_path / "one")
    why = "근거 여부(counts_as_evidence)이(가) 설정에 등록한 것과 다르다"
    assert (result["order"], result["problems"]) == (1, [f"{done[1].shard_id}: {why}"])
    three(Maker(path), tmp_path / "two", write={"config": {"counts_as_evidence": False}})
    result = outcome(sources, path, tmp_path / "two")
    assert (result["order"], result["problems"]) == (2, [])


def test_a_special_token_inside_a_word_does_not_change_the_judgement(tmp_path):
    """toy_world_spec.md 6.4절 1번: special token은 지운다. 공백을 넣지 않으므로 `bak<|im_end|>er`는 baker다.

    (4, 16, 12, 4)/40이면 ρ = 2/3, ρ_내용 = 2/3, ρ_이름 = (12 − 8)/(16 − 8) = 1/2로 ρ_판정 1/2이고
    순서 10이다. 공백으로 바꾸면 그 답이 값 없음이 되어 write의 맞힌 수가 줄고 순서 11이 된다.
    """
    worlds = write_worlds(tmp_path / "worlds", MAIN)
    text = tmp_path / "general_text.jsonl"
    text.write_text("a general text\n")
    record = make_settings(worlds, text, rehearsal=True, bases=["s135"], k=[1])
    path = save(tmp_path / "settings.json", record)
    changed = []

    def split_baker(rows: list[dict]) -> list[dict]:
        found = []
        for row in rows:
            if row["condition"] == "write" and row["output"] == "baker":
                changed.append(row["question_id"])
                row = {**row, "output": "bak<|im_end|>er"}
            found.append(row)
        return found

    results = {}
    for name, rewrite in (("plain", None), ("split", split_baker)):
        maker, run = Maker(path), tmp_path / name
        for world in MAIN:
            maker.shard(run, "s135", world, counts=(4, 16, 12, 4))
            maker.shard(run, "s135", world, k=1, counts=(4, 16, 12, 4), rewrite=rewrite)
        maker.shard(run, "s135", None)
        results[name] = outcome((worlds, text), path, run)
    assert len(changed) > 0
    for found in results.values():
        assert (found["order"], found["judgement"]) == (10, "성공")
        assert found["accuracy"]["write"]["correct"] == 12 * 60
        assert found["estimates"]["rho_judged"] == Fraction(1, 2)


def test_a_shard_without_the_recorded_hashes_is_invalid(sources, tmp_path):
    path = small(sources, tmp_path)
    nothing = {"criteria_sha256": None, "toy_world_spec_sha256": None}
    three(Maker(path), tmp_path / "run", control={"config": nothing})
    assert len(outcome(sources, path, tmp_path / "run")["problems"]) == 2


@pytest.mark.parametrize(
    "field, value",
    [("gpu", "Another GPU"), ("libraries", {**LIBRARIES, "torch": "2.8.0"})],
)
def test_another_environment_than_the_registered_one_is_invalid(field, value, sources, tmp_path):
    path = small(sources, tmp_path, **{field: value})
    three(Maker(path), tmp_path / "run")
    result = outcome(sources, path, tmp_path / "run")
    assert result["order"] == 1 and len(result["problems"]) == 3


def test_shards_of_another_settings_file_are_invalid(sources, tmp_path):
    path = small(sources, tmp_path)
    three(Maker(path), tmp_path / "run")
    later = save(tmp_path / "later.json", {**json.loads(path.read_bytes()), "gpu": GPU})
    later.write_text(later.read_text() + "\n")
    result = outcome(sources, later, tmp_path / "run")
    assert result["order"] == 1 and "설정이(가)" in result["problems"][0]


@pytest.mark.parametrize("part", ["control", "write"])
@pytest.mark.parametrize("function, text", [(False, "실패했다"), (None, "기록이 없다")])
def test_a_failed_or_missing_function_check_is_invalid(part, function, text, sources, tmp_path):
    path = small(sources, tmp_path)
    three(Maker(path), tmp_path / "run", **{part: {"function": function}})
    result = outcome(sources, path, tmp_path / "run")
    assert result["order"] == 1
    assert result["problems"][0].endswith(f"함수 보존 점검{'이' if function is False else '의'} {text}")


def test_a_nonfinite_text_of_the_empty_branch_is_invalid(sources, tmp_path):
    path = small(sources, tmp_path)
    maker = Maker(path)

    def body(results):
        nan = text_rows(None, float("nan"))
        formats.write_rows(results / "general_text.jsonl", "general_text", nan)

    three(maker, tmp_path / "run")
    folder = tmp_path / "run" / "spk1_s135_empty_general-text"
    shutil.rmtree(folder)
    shard.run_shard(tmp_path / "run", folder.name, maker.config("s135", None, None), body)
    result = outcome(sources, path, tmp_path / "run")
    assert (result["order"], result["problems"]) == (
        1, ["빈 가지의 일반 글 perplexity가 유한하지 않다"],
    )  # fmt: skip


FAILED = {"content_sha256": True, "logits": False, "passed": False}
CHANGED = {"content_sha256": False, "logits": True, "passed": False}
SKIPPED = {"content_sha256": True, "logits": "건너뜀(발산)", "passed": True}
PASSED = {"content_sha256": True, "logits": True, "passed": True}


@pytest.mark.parametrize(
    "number, check, diverged, invalid",
    [
        (3, FAILED, False, True),
        (3, CHANGED, False, True),
        (3, {**CHANGED, "logits": "건너뜀(발산)"}, True, True),
        (3, SKIPPED, True, False),
        (3, SKIPPED, False, True),  # 발산하지 않은 가지는 건너뛸 수 없다
        (3, PASSED, False, False),
        (3, None, False, True),  # context 2에서는 조각 3의 가지를 저장한다
        (4, None, False, False),  # 저장하지 않는 가지에는 검사가 없다
    ],
)
def test_a_failed_restore_check_is_invalid_and_a_skipped_one_is_not(
    number, check, diverged, invalid, sources, tmp_path
):
    path, piece = small(sources, tmp_path), f"{MAIN[0]}/c2/p{number}"

    def metas(one):
        return {"restore_check": check, "diverged": diverged} if one == piece else {}

    three(Maker(path), tmp_path / "run", write={"metas": metas})
    result = outcome(sources, path, tmp_path / "run")
    assert result["order"] == (1 if invalid else 2)
    assert result["branches"]["diverged"] == diverged
    assert ["복원 검사" in problem for problem in result["problems"]] == [True] * invalid


@pytest.mark.parametrize(
    "change, count",
    [
        ({"base_weights_sha256": {"model.safetensors": "9" * 64}}, 1),
        ({"base_weights_sha256": "9" * 64}, 1),
        ({"base_model_revision": "1" * 40}, 1),
        ({"write_settings_sha256": "9" * 64}, 2),  # 설정의 것과도, 함께 적힌 본문의 것과도 다르다
        ({"code_sha256": "9" * 64}, 1),
    ],
)
def test_a_branch_of_another_model_or_setting_is_invalid(change, count, sources, tmp_path):
    path, piece = small(sources, tmp_path), f"{MAIN[0]}/c0/p1"
    three(
        Maker(path), tmp_path / "run", write={"metas": lambda one: change if one == piece else {}}
    )
    result = outcome(sources, path, tmp_path / "run")
    assert result["order"] == 1 and len(result["problems"]) == count


def _weighted(sources, weights: dict) -> dict:
    """등록한 가중치 파일이 `weights`인 설정."""
    record = make_settings(*sources, rehearsal=True, bases=["s135"], k=[1])
    record["bases"]["s135"]["files"] = {**weights, "tokenizer.json": sha("tokenizer")}
    return record


ONE, TWO = {"a.safetensors": sha("one")}, {"b.safetensors": sha("two")}


@pytest.mark.parametrize(
    "registered, written, valid",
    [
        ({**ONE, **TWO}, {**TWO, **ONE}, True),
        ({**ONE, **TWO}, {}, False),
        ({**ONE, **TWO}, ONE, False),
        ({**ONE, **TWO}, sha("one"), False),
        (ONE, sha("one"), False),
        ({**ONE, **TWO}, {**ONE, "b.safetensors": "9" * 64}, False),
        (ONE, {"other.safetensors": sha("one")}, False),
        (ONE, {**ONE, "tokenizer.json": sha("tokenizer")}, False),
        ({}, {}, False),  # 견줄 가중치가 없는 등록도 통과가 아니다
    ],
)
def test_the_weights_of_a_branch_are_all_the_registered_files(
    registered, written, valid, sources, tmp_path
):
    path = save(tmp_path / "settings.json", _weighted(sources, registered))
    piece = f"{MAIN[0]}/c0/p1"

    def metas(one):
        return {"base_weights_sha256": written} if one == piece else {}

    three(Maker(path), tmp_path / "run", write={"metas": metas})
    result = outcome(sources, path, tmp_path / "run")
    if valid:
        assert (result["order"], result["problems"]) == (2, [])
    else:
        assert result["order"] == 1
        assert "가지의 기반 가중치가 설정에 등록한 것과 다르다" in result["problems"][0]
        assert f"{MAIN[0]}/c0/" in result["problems"][0]


# --- 끝나지 않은 것, INVALID, 돌지 않은 것 -------------------------------------------------------


def test_an_invalid_shard_makes_the_cell_invalid_until_it_is_run_again(sources, tmp_path):
    path = small(sources, tmp_path)
    maker = Maker(path)
    three(maker, tmp_path / "one", control={"invalid": "the function check failed"})
    result = outcome(sources, path, tmp_path / "one")
    assert (result["order"], result["pairs"]) == (1, 0)
    assert "the function check failed" in result["problems"][0]
    maker.shard(tmp_path / "two", "s135", MAIN[0])
    result = outcome(sources, path, tmp_path / "one", tmp_path / "two")
    assert (result["order"], result["problems"], result["pairs"]) == (2, [], 20)
    found = runs.collect([tmp_path / "one", tmp_path / "two"])
    assert (len(found.finished), found.invalid, found.unfinished) == (3, {}, {})


def test_a_crashed_shard_leaves_unseen_branches_and_not_an_invalid_cell(sources, tmp_path):
    path = small(sources, tmp_path)
    three(Maker(path), tmp_path / "run")
    (tmp_path / "run" / f"spk1_s135_{MAIN[0]}_write_k1" / "DONE").unlink()
    result = outcome(sources, path, tmp_path / "run")
    assert (result["order"], result["problems"], result["pairs"]) == (2, [], 0)
    assert (result["branches"]["unseen"], result["branches"]["diverged"]) == (40, 0)


def test_a_cell_that_was_never_started_is_not_run(sources, tmp_path):
    path = small(sources, tmp_path)
    maker = Maker(path)
    maker.shard(tmp_path / "run", "s135", MAIN[0])
    maker.shard(tmp_path / "run", "s135", None)
    result = outcome(sources, path, tmp_path / "run")
    assert (result["judgement"], result["order"]) == ("NOT RUN", None)


def test_a_missing_text_of_the_empty_branch_is_not_measured(sources, tmp_path):
    path = small(sources, tmp_path)
    maker = Maker(path)
    maker.shard(tmp_path / "run", "s135", MAIN[0])
    maker.shard(tmp_path / "run", "s135", MAIN[0], k=1)
    result = outcome(sources, path, tmp_path / "run")
    assert result["orders"]["9"] is True and result["problems"] == []


def test_a_branch_folder_that_is_not_its_id_is_refused(sources, tmp_path):
    path = small(sources, tmp_path)
    change = {"branch_id": f"{MAIN[0]}/c0/s135/down-all-r8/w0123456789ab/k1/i0/v1"}
    three(Maker(path), tmp_path / "run", write={"metas": lambda one: change})
    with pytest.raises(runs.RunError):
        outcome(sources, path, tmp_path / "run")


# --- 실제 가중치 폴더, 저장 모듈과의 약속 ------------------------------------------------------------


def test_the_files_of_the_model_folder_are_compared(sources, tmp_path):
    record = make_settings(*sources, rehearsal=True, bases=["s135"], k=[1])
    folder = tmp_path / "model"
    folder.mkdir()
    for name, text in (("model.safetensors", "s135 weights"), ("tokenizer.json", "tokenizer")):
        (folder / name).write_text(text)
    assert settings.weight_problems(record, "s135", folder) == []
    (folder / "model.safetensors").write_text("other weights")
    problems = settings.weight_problems(record, "s135", folder)
    assert problems == ["s135의 가중치와 tokenizer 파일이(가) 설정에 등록한 것과 다르다"]
    path = save(tmp_path / "settings.json", record)
    three(Maker(path), tmp_path / "run")
    result = outcome(sources, path, tmp_path / "run", base_problems={"s135": problems})
    assert (result["order"], result["problems"]) == (1, problems)
    other = outcome(sources, path, tmp_path / "run", base_problems={"s360": problems})
    assert (other["order"], other["problems"]) == (2, [])
    (folder / "model.safetensors").write_text("s135 weights")
    (folder / "extra.json").write_text("{}")
    assert len(settings.weight_problems(record, "s135", folder)) == 1


def test_the_meta_that_the_branch_store_writes_is_read(tmp_path):
    from fcl.model.fast import store
    from tests.p1 import test_fast_store as real

    assert runs.SKIPPED_DIVERGED == store.SKIPPED_DIVERGED
    branch = real.written_branch()
    stored = real.save(tmp_path / "stored", branch)
    apart = real.save(tmp_path / "apart", branch, store_tensors=False)
    assert stored["restore_check"] is not None and apart["restore_check"] is None
    assert runs.restore_passed(stored) and runs.restore_passed(apart)
    assert not runs.restore_passed({**stored, "restore_check": FAILED})
    needed = {
        "branch_id", "base_model_revision", "base_weights_sha256", "write_settings",
        "write_settings_sha256", "source_root_ids", "code_sha256", "diverged", "restore_check",
    }  # fmt: skip
    assert needed <= set(json.loads((tmp_path / "stored" / "meta.json").read_bytes()))


def test_the_meta_of_the_helper_is_the_one_that_the_runner_writes(tmp_path):
    """소형 모델로 context 둘의 쓰기 shard를 돌아, 쓴 조각과 쓰기 설정의 본문을 도우미의 것과 견준다."""
    from experiments.p1.spk1.runner import shards
    from tests.p1 import test_runner_files as real

    place = real.Place(tmp_path / "place", real.PAIR)
    path, name = place.settings("settings"), f"spk1_s135_{MAIN[0]}_write_k1"
    runner = shards.Runner(
        settings=path, out=tmp_path / "run", worlds_dir=place.worlds, general_text=place.text,
        base_dirs={"s135": str(place.tiny)},
    )  # fmt: skip
    assert runner.run(name).status == "OK"
    maker, metas = Maker(path), real.branch_metas(tmp_path / "run", name)
    assert len(metas) == 22  # context 둘 × (조각 직후 다섯과 누적 여섯)
    names = ("source_root_ids", "write_settings", "write_settings_sha256")
    for branch, meta in metas.items():
        mine = maker.meta("s135", branch, "1")
        assert {one: meta[one] for one in names} == {one: mine[one] for one in names}, branch
    last = metas[maker.branch("s135", 1, "1", f"{MAIN[0]}/c4", "v6")]["source_root_ids"]
    assert last == [f"{MAIN[0]}/c4/{one}" for one in ("p1", "p2", "p3", "p4", "p5", "r1")]
