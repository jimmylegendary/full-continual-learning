"""되풀이 shard의 판독과, 되풀이 설정을 받은 `judge judge`.

shard는 손으로 정한 맞힌 수에서 `run_shard`로 만들고 파일을 읽는 길로 판정한다. 모델은 없다. 여기서 나온
판정은 판정 코드의 시험이고 SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from experiments.p1.spk1 import common
from experiments.p1.spk1.common import ids, rows, shard
from experiments.p1.spk1.judge import __main__ as command
from experiments.p1.spk1.judge import runs, tables
from tests.p1.test_judge_cli import table
from tests.p1.test_judge_common import text_rows, total_for
from tests.p1.test_judge_files import (
    FACTS,
    FLAT,
    GOOD,
    MAIN,
    Maker,
    make_settings,
    outcome,
    register_invented,
    save,
    sha,
    write_worlds,
)
from tests.p1.test_judge_settings import (
    NOT_A_SUCCESS,
    REPEATED,
    _calibrated,
    calibration_file,
    one_cell,
    repeating,
)
from tests.p1.test_world_common import world as real_world

BASES = ("s135", "s360")
ETA = {"1": "0.1", "3": "1", "10": "0.1"}
LOW = (4, 32, 8, 4)  # ρ_판정 = 0
DIAGNOSTIC = "진단 실행: NOT RUN(증강 (나)의 절차가 등록되지 않음)"
WRITE = f"spk1_s135_{REPEATED[0]}_write_k1"


@pytest.fixture(autouse=True)
def fixed_facts(monkeypatch):
    monkeypatch.setattr(shard, "_facts", lambda: FACTS)
    register_invented(monkeypatch)


@pytest.fixture(scope="module")
def sources(tmp_path_factory) -> dict[str, tuple[Path, Path]]:
    """단계 -> (그 단계의 세계 셋의 폴더, 일반 글 파일)."""
    folder = tmp_path_factory.mktemp("sources")
    text = folder / "general_text.jsonl"
    text.write_text("a general text\n")
    return {
        "judgement": (write_worlds(folder / "judgement", MAIN), text),
        "repeat": (write_worlds(folder / "repeat", REPEATED), text),
    }


def with_cells(record: dict, *cells: dict, **changes) -> dict:
    """`record`(되풀이 세계로 만든 것)를 이 칸들의 되풀이 설정으로."""
    return repeating(record, *cells, **changes) | {"worlds": record["worlds"]}


# --- 되풀이 shard의 판독 --------------------------------------------------------------------


class Extra(Maker):
    """shard를 닫기 전에 `results/`에 다른 것을 더 적는다."""

    def __init__(self, path: Path, add=None) -> None:
        super().__init__(path)
        self.add = add

    def _body(self, results: Path, base, world, k, eta, **options) -> None:
        super()._body(results, base, world, k, eta, **options)
        if k is not None and world.endswith(("2000", "2003")) and self.add:
            self.add(self, results, world)


def judged(phase: str, sources, folder: Path, *, add=None, control=None, write=None) -> dict:
    """135M, k = 1의 칸 하나. `add`, `control`, `write`는 첫 세계의 shard에만 준다. 리허설 설정이다."""
    folder.mkdir(parents=True, exist_ok=True)
    record = make_settings(*sources[phase], rehearsal=True, bases=["s135"], k=[1])
    if phase == "repeat":
        record = with_cells(record, one_cell("s135", 1))
    path = save(folder / "settings.json", record)
    maker, run = Extra(path, add), folder / "run"
    for n, world in enumerate(MAIN if phase == "judgement" else REPEATED):
        maker.shard(run, "s135", world, **({} if n else control or {}))
        maker.shard(run, "s135", world, k=1, **({} if n else write or {}))
    maker.shard(run, "s135", None)
    return outcome(sources[phase], path, run)


def test_a_repeat_without_the_other_readings_is_judged(sources, tmp_path):
    """쌍마다 (4, 32, 24, 4)/40이면 ρ_판정 2/3이다. 묻지 않은 판독은 문제가 아니다."""
    found = judged("repeat", sources, tmp_path)
    assert (found["order"], found["judgement"], found["problems"]) == (10, "성공", [])
    assert found["pairs"] == 60 and list(found["by_world"]) == list(REPEATED)
    assert found["estimates"]["rho_judged"].as_integer_ratio() == (2, 3)
    assert found["nonfinite_aux"]["asked"] == 0
    assert (found["branches"]["planned"], found["branches"]["unseen"]) == (120, 0)


def question(world: str, kind: str, context: int = 0) -> str:
    """이 종류의 첫 질문."""
    records = real_world(world)
    asked = sorted(
        row["question_id"] for row in records["questions.jsonl"]
        if row["question_id"].startswith(f"{world}/c{context}/")
        and row["question_id"].endswith(f"/{kind}")
    )  # fmt: skip
    return asked[0]


def aux_row(world: str, reading: str, kind: str, condition: str, branch: str | None) -> dict:
    return rows.answer_row(
        question_id=question(world, kind), reading=reading, condition=condition, branch_id=branch,
        output="nothing to say", output_token_ids=[1], stop_reason="eos",
        first_logits_finite=True, value_logprobs=FLAT,
    )  # fmt: skip


def branch(reading: str, context: int = 0, world: str = REPEATED[0]) -> str:
    settings = ids.write_settings_hash(ids.write_settings(eta=0.1))
    seed = int(world[-4:]) - 2000
    return ids.branch_id(
        f"{world}/c{context}", "s135", "down-all-r8", settings, 1, seed, reading
    )


NOT_ASKED = {
    "cumulative": ("write", ("v5", "diff", "write", "v5"), "v5의 diff"),
    "cumulative of the neighbour": ("write", ("v5", "diff", "wrong", "v5"), "v5의 diff"),
    "correction": ("write", ("v6", "revise", "write", "v6"), "v6의 revise"),
    "same surface": ("write", ("solo", "same", "write", "solo-p1"), "solo의 same"),
    "two hops": ("write", ("solo", "hop2", "write", "solo-p1"), "solo의 hop2"),
    "same surface of the control": ("control", ("solo", "same", "ctx", None), "solo의 same"),
    "cumulative of the control": ("control", ("v5", "hop2", "base", None), "v5의 hop2"),
}


@pytest.mark.parametrize("name", NOT_ASKED)
def test_an_answer_that_a_repeat_does_not_ask_is_invalid(name, sources, tmp_path):
    part, (reading, kind, condition, place), what = NOT_ASKED[name]
    neighbour = 4 if condition == "wrong" else 0  # c0의 이웃은 c4다
    one = aux_row(REPEATED[0], reading, kind, condition, place and branch(place, neighbour))
    found = judged(
        "repeat", sources, tmp_path, **{part: {"rewrite": lambda listed: [*listed, one]}}
    )
    where = WRITE if part == "write" else f"spk1_s135_{REPEATED[0]}_control"
    why = f"{where}: 되풀이에서 묻지 않는 판독({what})의 {condition} 답: 1행"
    assert (found["order"], found["problems"]) == (1, [why])


def test_a_base_answer_of_the_two_hops_of_the_piece_in_a_repeat_is_invalid(sources, tmp_path):
    """조각 직후 2-hop은 `base`를 만드는 자리라 멈추지 않지만 되풀이는 묻지 않으므로 순서 1이다(criteria.md 3절)."""
    world = REPEATED[0]
    asked = sorted(
        row["question_id"] for row in real_world(world)["questions.jsonl"]
        if row["question_id"].startswith(f"{world}/c0/") and row["question_id"].endswith("/hop2")
        and "solo" in row["pieces"]
    )[0]  # fmt: skip
    one = {**aux_row(world, "solo", "hop2", "base", None), "question_id": asked}
    found = judged("repeat", sources, tmp_path, control={"rewrite": lambda listed: [*listed, one]})
    why = f"spk1_s135_{world}_control: 되풀이에서 묻지 않는 판독(solo의 hop2)의 base 답: 1행"
    assert (found["order"], found["problems"]) == (1, [why])


@pytest.mark.parametrize("changed", [None, ("solo", "solo-p1"), ("v5", "v5")])
@pytest.mark.parametrize("name", ["judge", "score"])
def test_an_answer_of_a_judgement_world_in_a_repeat_is_not_judged(
    name, changed, sources, tmp_path, capsys
):
    """세계 2003의 쓰기에 세계 2000의 다른 표면 write 답 한 행. 그 행의 가지도 2000의 것이다."""
    worlds, text = sources["repeat"]
    record = make_settings(worlds, text, rehearsal=True, bases=["s135"], k=[1])
    path = save(tmp_path / "settings.json", with_cells(record, one_cell("s135", 1)))
    reading, place = changed or ("solo", "solo-p1")
    one = aux_row(MAIN[0], reading, "diff", "write", branch(place, 0, MAIN[0]))
    maker, run, out = Maker(path), tmp_path / "run", tmp_path / "out"
    given = {"config": {"phase": "repeat"}}
    for n, world in enumerate(REPEATED):
        more = {"rewrite": lambda listed: [*listed, one]} if changed and n == 0 else {}
        maker.shard(run, "s135", world, **given)
        maker.shard(run, "s135", world, k=1, **given, **more)
    maker.shard(run, "s135", None, **given)
    argv = [name, "--worlds-dir", str(worlds), "--out", str(out), str(run)]
    if name == "judge":
        argv += ["--settings", str(path), "--general-text", str(text)]
    capsys.readouterr()
    code, error = command.main(argv), capsys.readouterr().err
    if changed:
        why = f"{one['question_id']} is not asked in {reading} of {REPEATED[0]}"
        assert code == 2 and error == f"RunError: {WRITE}: {why}\n" and not out.exists()
    else:
        assert (code, error) == (0, "") and out.exists()


@pytest.mark.parametrize("reading, kind", [("v5", "diff"), ("v6", "revise"), ("v6", "keep")])
@pytest.mark.parametrize("name", ["judge", "score"])
def test_a_base_answer_where_it_is_not_made_stops_a_repeat_too(
    name, reading, kind, sources, tmp_path, capsys
):
    """다시 쓰는 자리의 `base` 행이다. 만드는 자리(누적 2-hop)의 것은 위의 시험대로 순서 1이다."""
    worlds, text = sources["repeat"]
    record = make_settings(worlds, text, rehearsal=True, bases=["s135"], k=[1])
    path = save(tmp_path / "settings.json", with_cells(record, one_cell("s135", 1)))
    one = aux_row(REPEATED[0], reading, kind, "base", None)
    maker, run, out = Maker(path), tmp_path / "run", tmp_path / "out"
    given = {"config": {"phase": "repeat"}}
    for n, world in enumerate(REPEATED):
        more = {} if n else {"rewrite": lambda listed: [*listed, one]}
        maker.shard(run, "s135", world, **given, **more)
        maker.shard(run, "s135", world, k=1, **given)
    maker.shard(run, "s135", None, **given)
    argv = [name, "--worlds-dir", str(worlds), "--out", str(out), str(run)]
    if name == "judge":
        argv += ["--settings", str(path), "--general-text", str(text)]
    capsys.readouterr()
    code, error = command.main(argv), capsys.readouterr().err
    why = f"base is not asked for {one['question_id']} in {reading}"
    where = f"spk1_s135_{REPEATED[0]}_control"
    assert code == 2 and error == f"RunError: {where}: {why}\n" and not out.exists()


def snapshot_meta(maker: Maker, results: Path, world: str) -> None:
    name = maker.branch("s135", 1, "0.1", f"{world}/c0", "v1")
    folder = results / "branches" / name
    folder.mkdir(parents=True)
    save(folder / "meta.json", maker.meta("s135", name, "0.1"))


def snapshot_tensor(maker: Maker, results: Path, world: str) -> None:
    folder = results / "branches" / maker.branch("s135", 1, "0.1", f"{world}/c0", "v1")
    folder.mkdir(parents=True)
    (folder / "branch.safetensors").write_bytes(b"tensors")


def snapshot_text(maker: Maker, results: Path, world: str) -> None:
    name = maker.branch("s135", 1, "0.1", f"{world}/c0", "v5")
    path = results / "general_text.jsonl"
    found = rows.read_rows(path, "general_text")
    path.unlink()
    rows.write_rows(path, "general_text", [*found, *text_rows(name, total_for(1.0))])


@pytest.mark.parametrize(
    "add, why",
    [
        (snapshot_meta, f"되풀이에서 만들지 않는 가지 {branch('v1')}의 파일이 1개다"),
        (snapshot_tensor, f"되풀이에서 만들지 않는 가지 {branch('v1')}의 파일이 1개다"),
        (snapshot_text, f"일반 글: 이 shard의 것이 아닌 {branch('v5')}의 행이 32개다"),
    ],
)
def test_a_cumulative_branch_in_a_repeat_is_invalid(add, why, sources, tmp_path):
    found = judged("repeat", sources, tmp_path / "repeat", add=add)
    assert (found["order"], found["problems"]) == (1, [f"{WRITE}: {why}"])


def test_a_cumulative_branch_of_the_judgement_is_still_accepted(sources, tmp_path):
    found = judged("judgement", sources, tmp_path, add=snapshot_meta)
    assert (found["order"], found["problems"]) == (10, [])


@pytest.mark.parametrize("phase", ["judgement", "repeat"])
def test_a_missing_main_answer_takes_its_pair_out(phase, sources, tmp_path):
    """criteria.md 1절: 순서 1이 아니다. 그 조각이 유효하지 않고 쌍 하나가 빠진다."""
    found = judged(phase, sources, tmp_path, write={"rewrite": lambda listed: listed[1:]})
    assert (found["order"], found["pairs"], found["problems"]) == (10, 59, [])
    assert [one["pairs"] for one in found["by_world"].values()] == [19, 20, 20]


def not_generated(listed: list[dict]) -> list[dict]:
    """첫 행을 「생성하지 않음」으로. 그 가지의 meta.json은 발산하지 않았다고 적혀 있다."""
    first = listed[0]
    skipped = rows.skipped_answer_row(
        **{name: first[name] for name in ("question_id", "reading", "condition", "branch_id")}
    )
    return [skipped, *listed[1:]]


def generated(listed: list[dict]) -> list[dict]:
    """발산했다고 적은 가지의 행 하나를 생성한 답으로."""
    place = next(n for n, row in enumerate(listed) if row["not_generated"])
    one = listed[place]
    made = rows.answer_row(
        **{name: one[name] for name in ("question_id", "reading", "condition", "branch_id")},
        output="red", output_token_ids=[1], stop_reason="eos", first_logits_finite=True,
        value_logprobs=FLAT,
    )  # fmt: skip
    return [*listed[:place], made, *listed[place + 1 :]]


def diverged(piece: str) -> dict:
    """c0의 조각 1은 텐서를 저장하는 가지다. 발산한 가지의 복원 검사는 logit을 건너뛴다."""
    skipped = {"content_sha256": True, "logits": "건너뜀(발산)", "passed": True}
    return {"diverged": True, "restore_check": skipped} if piece.endswith("/c0/p1") else {}


@pytest.mark.parametrize(
    "write, why",
    [
        ({"rewrite": not_generated}, "meta.json은 발산하지 않았다고 적었는데"),
        ({"rewrite": generated, "metas": diverged}, "meta.json은 발산했다고 적었는데"),
        ({"metas": lambda piece: {"restore_check": None}}, "복원 검사의 기록이 없다"),
        ({"function": False}, "함수 보존 점검이 실패했다"),
    ],
)
def test_the_other_checks_are_those_of_the_judgement(write, why, sources, tmp_path):
    found = {
        phase: judged(phase, sources, tmp_path / phase, write=write)
        for phase in ("judgement", "repeat")
    }
    assert [one["order"] for one in found.values()] == [1, 1]
    assert all(why in problem for one in found.values() for problem in one["problems"])
    assert len(found["judgement"]["problems"]) == len(found["repeat"]["problems"]) > 0


def test_only_the_eight_measured_branches_need_a_restore_check(sources, tmp_path):
    found = judged(
        "repeat", sources, tmp_path, write={"metas": lambda piece: {"restore_check": None}}
    )
    named = {problem.split(": ")[1] for problem in found["problems"]}
    assert named == {branch(f"solo-p{c % 5 + 1}", c) for c in range(8)}


def test_a_diverged_branch_of_a_repeat_is_counted(sources, tmp_path):
    found = judged("repeat", sources, tmp_path, write={"metas": diverged})
    assert (found["problems"], found["branches"]["diverged"]) == ([], 1)
    assert found["pairs"] == 60


def test_shards_of_the_other_phase_are_not_a_repeat(sources, tmp_path, capsys):
    """같은 세계를 다른 단계의 설정으로 적은 shard는 어느 쪽으로 읽어도 순서 1이다. 판정 세계의 shard뿐이면
    되풀이의 칸을 돌지 않은 것이다."""
    files, made = {}, {"judgement": "repeat", "repeat": "judgement"}  # 읽는 설정 -> 적은 설정
    for phase, names in (("judgement", MAIN), ("repeat", REPEATED)):
        record = make_settings(*sources[phase], rehearsal=True, bases=["s135"], k=[1])
        files[phase, "judgement"] = save(tmp_path / f"{phase}-judgement.json", record)
        repeat = with_cells(record, one_cell("s135", 1))
        files[phase, "repeat"] = save(tmp_path / f"{phase}-repeat.json", repeat)
        run = tmp_path / f"run-{phase}"
        maker = Maker(files[phase, made[phase]])
        for world in names:
            maker.shard(run, "s135", world)
            maker.shard(run, "s135", world, k=1)
        maker.shard(run, "s135", None)
        found = outcome(sources[phase], files[phase, phase], run)
        assert found["order"] == 1
        assert found["problems"] == [
            f"spk1_s135_{one}: 설정이(가) 설정에 등록한 것과 다르다"
            for one in {
                "judgement": (
                    "toy1-main-2000_write_k1", "toy1-main-2001_write_k1", "toy1-main-2002_write_k1",
                    "toy1-main-2000_control", "toy1-main-2001_control", "toy1-main-2002_control",
                    "empty_general-text",
                ),
                "repeat": (
                    "toy1-main-2003_write_k1", "toy1-main-2004_write_k1", "toy1-main-2005_write_k1",
                    "toy1-main-2003_control", "toy1-main-2004_control", "toy1-main-2005_control",
                    "empty_general-text",
                ),
            }[phase]
        ]  # fmt: skip
    (worlds, text), after = sources["repeat"], files["repeat", "repeat"]
    maker = Maker(after)
    for world in REPEATED:
        maker.shard(tmp_path / "run-of-the-repeat", "s135", world)
        maker.shard(tmp_path / "run-of-the-repeat", "s135", world, k=1)

    # 판정 세계의 판정 shard. 되풀이의 shard와 섞이면 멈춘다.
    judged("judgement", sources, tmp_path / "judged")
    found = outcome(sources["repeat"], after, tmp_path / "judged/run")
    assert (found["judgement"], found["order"]) == ("NOT RUN", None)
    argv = ["judge", "--settings", str(after), "--worlds-dir", str(worlds), "--general-text",
            str(text), "--out", str(tmp_path / "out"), str(tmp_path / "judged/run"),
            str(tmp_path / "run-of-the-repeat")]  # fmt: skip
    capsys.readouterr()
    assert command.main(argv) == 2 and not (tmp_path / "out").exists()
    assert "ShardError" in capsys.readouterr().err


def test_score_does_not_take_another_reading_from_a_repeat(sources, tmp_path):
    """score에는 설정이 없어 shard의 config에 적힌 단계를 본다."""
    worlds, text = sources["repeat"]
    record = make_settings(worlds, text, rehearsal=True, bases=["s135"], k=[1])
    path = save(tmp_path / "settings.json", with_cells(record, one_cell("s135", 1)))
    one = aux_row(REPEATED[0], "v5", "diff", "write", branch("v5"))
    for name, code, options in (
        ("plain", 0, {}), ("changed", 2, {"rewrite": lambda listed: [*listed, one]}),
    ):  # fmt: skip
        run = tmp_path / name
        Maker(path).shard(run, "s135", REPEATED[0], k=1, config={"phase": "repeat"}, **options)
        out = tmp_path / f"{name}.jsonl"
        argv = ["score", "--worlds-dir", str(worlds), "--out", str(out), str(run)]
        assert command.main(argv) == code and out.exists() is (code == 0)


# --- 판정 명령 -----------------------------------------------------------------------------

CELLS = (one_cell("s135", 3), one_cell("s360", 1))


class Repeated:
    """리허설이 아닌 되풀이 설정(135M의 k = 3과 360M의 k = 1)과 그 shard. 뒤의 칸은 반증이다."""

    def __init__(self, root: Path, sources) -> None:
        self.root, (self.worlds, self.text) = root, sources
        record = make_settings(self.worlds, self.text, eta={base: dict(ETA) for base in BASES})
        chosen = _calibrated({int(k): text for k, text in ETA.items()})
        self.calibration = save(
            root / "calibration.json", calibration_file(record, dict.fromkeys(BASES, chosen))
        )
        record["calibration_sha256"] = hashlib.sha256(self.calibration.read_bytes()).hexdigest()
        self.record = record
        self.settings = save(root / "settings.json", with_cells(record, *CELLS))
        self.folders = {base: root / "models" / base for base in BASES}
        for base, folder in self.folders.items():
            folder.mkdir(parents=True)
            (folder / "model.safetensors").write_text(f"{base} weights")
            (folder / "tokenizer.json").write_text("tokenizer")
        self.run = self.made(self.settings, root / "run", {"s135": (3, GOOD), "s360": (1, LOW)})

    @staticmethod
    def made(settings: Path, run: Path, given: dict) -> Path:
        maker = Maker(settings)
        for base, (k, counts) in given.items():
            maker.shard(run, base, None)
            for world in REPEATED:
                maker.shard(run, base, world, counts=counts)
                maker.shard(run, base, world, k=k, counts=counts)
        return run

    def argv(self, out: Path, *runs, settings=None, weights=None, calibration=None) -> list[str]:
        """`calibration`이 거짓이면 뺀다."""
        weights = self.folders if weights is None else weights
        calibration = self.calibration if calibration is None else calibration
        return [
            "judge", "--settings", str(settings or self.settings), "--worlds-dir",
            str(self.worlds), "--general-text", str(self.text), "--out", str(out),
            *([f"--calibration={calibration}"] if calibration else []),
            *(f"--weights={base}={folder}" for base, folder in weights.items()),
            *map(str, runs or [self.run]),
        ]  # fmt: skip


@pytest.fixture(scope="module")
def repeated(sources, tmp_path_factory) -> Repeated:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        register_invented(patch)
        return Repeated(tmp_path_factory.mktemp("repeated"), sources["repeat"])


def test_the_result_of_a_repeat(repeated, tmp_path):
    assert command.main(repeated.argv(tmp_path / "out")) == 0
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    assert [one["cell"] for one in record["repeats"]] == list(CELLS)
    assert record["cells"] == [] and record["groups"] == {}
    assert record["whole"] == {"result": "NOT RUN", "why": "첫 부분만으로 채우지 않는다"}
    assert [(one["judgement"], one["order_table"], one["order"]) for one in record["repeats"]] == [
        ("성공", "성공", 10), ("반증", "반증", 8),
    ]  # fmt: skip
    digest = hashlib.sha256(repeated.settings.read_bytes()).hexdigest()
    for one, eta in zip(record["repeats"], ("1", "0.1"), strict=True):
        assert list(one["by_world"]) == list(REPEATED) and one["eta"] == eta
        base = repeated.record["bases"][one["cell"]["base"]]
        write = {k: v for k, v in repeated.record["write_settings"].items() if k != "eta"}
        assert one["identity"] == {  # 판정 설정의 값이다
            "eta": eta,
            "code_sha256": repeated.record["code_sha256"],
            "documents": repeated.record["documents"],
            "general_text_sha256": sha("a general text\n"),
            "base_revision": base["revision"],
            "base_files": base["files"],
            "write_settings": write,
            "calibration_sha256": repeated.record["calibration_sha256"],
        }
        assert one["environment"]["settings_sha256"] == digest
    assert record["repeat_run"] == {
        "stage": 1,
        "judgement_settings_sha256": sha("the settings of the judgement"),
        "judgement_results_sha256": sorted([sha("one result"), sha("another result")]),
        "planned_cells": 2,
        "repeated_cells": 2,
        "invalid_cells": 0,
        "succeeded_again": 1,
        "diagnostic_run": DIAGNOSTIC,
        "without_success": None,
    }
    assert (record["mark"], record["counts_as_evidence"]) == (None, True)
    assert "예비" not in (tmp_path / "out/result.json").read_text(encoding="utf-8")


def test_the_tables_of_a_repeat(repeated, tmp_path):
    assert command.main(repeated.argv(tmp_path / "out")) == 0
    text = (tmp_path / "out/tables.md").read_text(encoding="utf-8")
    assert text.split("\n")[0] == "# SPK-1 단계 1의 되풀이 결과 표"
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    record["repeat_run"]["stage"] = 3
    assert tables.markdown(record).split("\n")[0] == "# SPK-1 단계 3의 되풀이 결과 표"
    shown = table(text, "D")
    assert [row[:4] for row in shown] == [["135M", "3", "1", "60"], ["360M", "1", "0.1", "60"]]
    assert [row[-4:-2] for row in shown] == [["10", "성공"], ["8", "반증"]]
    for name in "ABC":
        ((*columns,),) = table(text, name)
        assert set(columns) == {"NOT RUN"}
        part = text.split(f"**표 {name}. ")[1].split("**표 ")[0]
        assert "되풀이의 결과 파일이라 이 표는 NOT RUN이다" in part
    assert [row[1] for row in table(text, "E")] == ["NOT RUN"] * 3
    assert f"- {DIAGNOSTIC}" in text and "리허설" not in text
    assert (
        "- 되풀이: 단계 1. 계획한 칸 2개, 판정이 난 칸 2개, INVALID인 칸 0개, 다시 성공한 칸 1개\n" in text
    )


def test_what_a_repeat_did_not_ask_was_not_run(repeated, tmp_path):
    """`base`의 답은 누적의 다른 표면에도 같은 본문이 있지만, 누적 판독을 잰 것이 아니다."""
    assert command.main(repeated.argv(tmp_path / "out")) == 0
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    nothing = dict.fromkeys(("base", "ctx", "wrong", "write"))
    for one in record["repeats"]:
        read = one["readings"]
        for name in ("same_surface", "hop2_cumulative", "hop2_solo", "cumulative"):
            assert read[name]["accuracy"] == nothing and read[name]["partial_worlds"] == {}
        for name in ("new", "old", "kept"):
            assert read["corrections"][name] == nothing
        assert read["cumulative_text"] is read["diverged_snapshots"] is None
        assert None not in read["first_token"]["accuracy"].values()  # 본 판정 질문의 값이다


def test_a_cell_that_was_not_run_is_not_counted(repeated, tmp_path):
    """360M을 아직 돌지 않았다. 되풀이한 칸은 하나다."""
    run = repeated.made(repeated.settings, tmp_path / "run", {"s135": (3, LOW)})
    assert command.main(repeated.argv(tmp_path / "out", run)) == 0
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    assert [one["judgement"] for one in record["repeats"]] == ["반증", "NOT RUN"]
    found = record["repeat_run"]
    assert (found["planned_cells"], found["repeated_cells"], found["succeeded_again"]) == (2, 1, 0)


def test_an_invalid_cell_is_counted_apart(repeated, tmp_path):
    """135M의 k = 3은 성공, 360M의 k = 1은 INVALID이고 360M의 k = 3은 돌리지 않았다."""
    path = save(
        tmp_path / "settings.json",
        with_cells(repeated.record, *CELLS, one_cell("s360", 3)),
    )
    maker, run = Maker(path), tmp_path / "run"
    for base, k, options in (("s135", 3, {}), ("s360", 1, {"function": False})):
        maker.shard(run, base, None)
        for world in REPEATED:
            maker.shard(run, base, world)
            maker.shard(run, base, world, k=k, counts=GOOD, **options)
    assert command.main(repeated.argv(tmp_path / "out", run, settings=path)) == 0
    record = json.loads((tmp_path / "out/result.json").read_bytes())
    assert [one["judgement"] for one in record["repeats"]] == ["성공", "INVALID", "NOT RUN"]
    found = record["repeat_run"]
    names = ("planned_cells", "repeated_cells", "invalid_cells", "succeeded_again")
    assert [found.get(name) for name in names] == [3, 1, 1, 1]
    text = (tmp_path / "out/tables.md").read_text(encoding="utf-8")
    assert (
        "- 되풀이: 단계 1. 계획한 칸 3개, 판정이 난 칸 1개, INVALID인 칸 1개, 다시 성공한 칸 1개\n" in text
    )


def refused(argv: list[str], out: Path, capsys) -> str:
    capsys.readouterr()
    assert command.main(argv) == 2 and not out.exists()
    return capsys.readouterr().err


@pytest.fixture(scope="module")
def one_base(repeated) -> tuple[Path, Path]:
    """(135M에만 칸이 있는 설정, 그 run)."""
    path = save(repeated.root / "one-base.json", with_cells(repeated.record, CELLS[0]))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shard, "_facts", lambda: FACTS)
        register_invented(patch)
        return path, repeated.made(path, repeated.root / "one-base", {"s135": (3, GOOD)})


@pytest.mark.parametrize("given", [(), ("s135",), ("s360",)])
def test_a_repeat_is_not_judged_without_the_weights_of_every_base(
    given, repeated, one_base, tmp_path, capsys
):
    """360M에는 되풀이한 칸이 없다."""
    settings, run = one_base
    weights = {base: repeated.folders[base] for base in given}
    missing = [base for base in BASES if base not in given]
    out = tmp_path / "out"
    argv = repeated.argv(out, run, settings=settings, weights=weights)
    assert f"--weights is missing for {missing}" in refused(argv, out, capsys)
    assert command.main(repeated.argv(out, run, settings=settings)) == 0
    record = json.loads((out / "result.json").read_bytes())
    assert record["weights_compared"] == dict.fromkeys(BASES, "모델 폴더의 파일과 shard의 기록")


def test_other_weights_are_not_passed_over(repeated, one_base, tmp_path, capsys):
    """칸이 있는 기반이면 그 칸이 순서 1이다. 칸이 없는 기반이면 적을 칸이 없어 판정하지 않는다."""
    settings, run = one_base
    for base in BASES:
        folder = tmp_path / base
        shutil.copytree(repeated.folders[base], folder)
        (folder / "model.safetensors").write_text("other weights")
    why = "가중치와 tokenizer 파일이(가) 설정에 등록한 것과 다르다"
    given, out = {**repeated.folders, "s360": tmp_path / "s360"}, tmp_path / "one"
    argv = repeated.argv(out, run, settings=settings, weights=given)
    assert f"s360의 {why}" in refused(argv, out, capsys)
    given, out = {**repeated.folders, "s135": tmp_path / "s135"}, tmp_path / "two"
    assert command.main(repeated.argv(out, run, settings=settings, weights=given)) == 0
    (cell,) = json.loads((out / "result.json").read_bytes())["repeats"]
    assert (cell["order"], cell["problems"]) == (1, [f"s135의 {why}"])
    assert f"- 135M, k = 3: s135의 {why}" in (out / "tables.md").read_text(encoding="utf-8")


def test_a_repeat_is_not_judged_without_its_calibration(repeated, tmp_path, capsys):
    out = tmp_path / "out"
    error = refused(repeated.argv(out, calibration=False), out, capsys)
    assert "--calibration is missing: nothing is judged" in error
    other = tmp_path / "calibration.json"
    other.write_bytes(repeated.calibration.read_bytes() + b"\n")
    error = refused(repeated.argv(out, calibration=other), out, capsys)
    assert "the calibration file is not the one in the settings" in error
    # sha256은 맞고, 거기서 다시 셈한 η가 설정의 η와 다르다.
    eta = {**repeated.record["eta"], "s360": {**ETA, "3": "3"}}
    path = save(tmp_path / "settings.json", with_cells({**repeated.record, "eta": eta}, *CELLS))
    error = refused(repeated.argv(out, settings=path), out, capsys)
    assert "s360: the calibration gives" in error


def test_a_rehearsal_of_a_repeat_is_marked(sources, tmp_path):
    worlds, text = sources["repeat"]
    record = make_settings(worlds, text, rehearsal=True, bases=["s135"], k=[1])
    unsuccessful = {"note": NOT_A_SUCCESS, "value": True}
    record = with_cells(record, one_cell("s135", 1), without_success=unsuccessful)
    path = save(tmp_path / "settings.json", record)
    run = Repeated.made(path, tmp_path / "run", {"s135": (1, GOOD)})
    argv = ["judge", "--settings", str(path), "--worlds-dir", str(worlds), "--general-text",
            str(text), "--out", str(tmp_path / "out"), str(run)]  # fmt: skip
    assert command.main(argv) == 0
    found = json.loads((tmp_path / "out/result.json").read_bytes())
    assert (found["mark"], found["counts_as_evidence"]) == ("리허설(근거 아님)", False)
    assert found["repeat_run"]["without_success"] == NOT_A_SUCCESS
    shown = (tmp_path / "out/tables.md").read_text(encoding="utf-8")
    assert f"- {NOT_A_SUCCESS}" in shown and "**리허설(근거 아님).**" in shown
    assert table(shown, "D")[0][22] == "성공; 리허설(근거 아님)"


def test_the_shard_names_of_a_repeat_are_documented():
    assert "공용 부품: 식별자(`ids`)" in common.__doc__
    (line,) = [x for x in ids.__doc__.split("\n") if "spk1_<기반>_<세계 id>_write_k<k> " in x]
    assert line.endswith("  판정 세계와 되풀이 세계의 쓰기")
    assert ids.shard_id("s135", REPEATED[0], kind="write", k=1) == "spk1_s135_toy1-main-2003_write_k1"


def test_the_cells_of_a_repeat_are_those_of_its_settings(repeated):
    record = json.loads(repeated.settings.read_bytes())
    assert [vars(cell) for cell in runs.planned_cells(record)] == list(CELLS)
    every = [(base, k) for base in BASES for k in (1, 3, 10)]
    assert [(c.base, c.k) for c in runs.planned_cells(repeated.record)] == every
