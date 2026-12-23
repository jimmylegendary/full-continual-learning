"""실행기 시험의 재료(소형 모델, 세계, 일반 글)와, 실행기가 읽는 파일의 시험.

모델은 무작위 초기화 소형 모델이다. 여기서 나온 수는 SPK-1의 결과가 아니다.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

from experiments.p1.spk1.common import ids, rows
from experiments.p1.spk1.judge import settings
from experiments.p1.spk1.runner import general_text, stages
from experiments.p1.spk1.runner import __main__ as command
from experiments.p1.spk1.runner.plan import Size
from experiments.p1.spk1.runner.world import World
from experiments.p1.spk1.toy_world import files
from experiments.p1.spk1.toy_world.__main__ import make_world
from tests.p1 import tiny_model
from tests.p1.test_world_common import world as real_world

MAIN, CAL = "toy1-main-2000", "toy1-cal-1000"
PAIR = (0, 4)  # 이웃인 두 context
BOOKS = settings.GENERAL_TEXT_SOURCES
# glibc가 큰 덩어리를 그때마다 돌려주면 CPU 시간의 절반이 page fault다. 시험의 속도만 바꾼다.
MALLOC = {
    "MALLOC_MMAP_THRESHOLD_": str(1 << 32),
    "MALLOC_TRIM_THRESHOLD_": str(1 << 33),
    "MALLOC_TOP_PAD_": str(1 << 28),
}


def keep_memory() -> None:
    """`MALLOC`과 같은 것을 이 프로세스에 한다."""
    libc = ctypes.CDLL(None)
    for option, value in ((-3, 1 << 30), (-1, 1 << 30), (-2, 1 << 28)):  # MMAP, TRIM, TOP_PAD
        libc.mallopt(option, value)


def windows(words: int = 400, books=BOOKS) -> list[dict]:
    """일반 글 파일의 형식의 예. 구간마다 글이 다르다. 실제 책의 글이 아니다."""
    return [
        {
            "window": n,
            **books[n * len(books) // 32],
            "text": " ".join(f"{rows.VALUES[(n + i) % 24]} {i}" for i in range(words)),
        }
        for n in range(32)
    ]


def save_windows(path: Path, found: list[dict]) -> Path:
    path.write_text("".join(json.dumps(w, ensure_ascii=False) + "\n" for w in found))
    return path


def reduce(world_id: str, contexts) -> dict:
    """context 몇 개만 남긴 세계."""
    records = real_world(world_id)
    kept = {ids.context_id(world_id, c) for c in contexts}
    plan = records["plan.json"]
    for name, key in (("pieces.jsonl", "piece_id"), ("questions.jsonl", "question_id"),
                      ("oracle.jsonl", "question_id")):  # fmt: skip
        records[name] = [r for r in records[name] if "/".join(r[key].split("/")[:2]) in kept]
    plan["context_pieces"] = {c: p for c, p in plan["context_pieces"].items() if c in kept}
    plan["wrong_context"] = {c: w for c, w in plan["wrong_context"].items() if c in kept}
    plan["general_text_pieces"] = [
        p for p in plan["general_text_pieces"] if ids.parse_piece_id(p)[0] in kept
    ]
    left = {piece for pieces in plan["context_pieces"].values() for piece in pieces}
    plan["write_orders"] = {
        name: [piece for piece in order if piece in left]
        for name, order in plan["write_orders"].items()
    }
    return records


class Place:
    """실행 하나에 드는 파일. `contexts`를 주면 판정 세계를 그 context로 줄인다."""

    def __init__(self, root: Path, contexts=None) -> None:
        self.root, self.contexts = root, contexts
        self.tiny, self.worlds = root / "tiny", root / "worlds"
        tiny_model.build(self.tiny)
        self.text = save_windows(root / "general_text.jsonl", windows())
        encoders, digests = files.load_tokenizers(dict.fromkeys(ids.BASES, self.tiny))
        make_world(root, CAL, encoders, digests)
        if contexts is None:
            make_world(root, MAIN, encoders, digests)
        else:
            files_of = self.worlds / MAIN
            files_of.mkdir()
            files.write_records(files_of, reduce(MAIN, contexts))
            files.write_checks(files_of, {"passed": True, "runnable": True})

    def argv(self, name: str, out: Path | None, *more, rehearsal: bool = True) -> list[str]:
        base = ["--rehearsal", "--base-dir", f"tiny={self.tiny}"] if rehearsal else []
        where = [] if out is None else ["--out", str(out)]
        return [
            name, *base, "--worlds-dir", str(self.worlds), "--general-text", str(self.text),
            *where, *map(str, more),
        ]  # fmt: skip

    def settings(self, name: str, **changes) -> Path:
        """판정 단계의 리허설 설정과, 그 옆의 보정 결과(지어낸 것). η는 k마다 1이다."""
        from tests.p1.test_judge_settings import _calibrated

        folder = self.root / name
        folder.mkdir()
        steps, batch = changes.get("k", [1]), changes.get("batch", 8)
        eta = changes.get("eta", "1")
        found = {
            "format": settings.CALIBRATION_FORMAT, "rehearsal": True,
            "bases": {"s135": _calibrated(dict.fromkeys(steps, eta))},
        }  # fmt: skip
        payload = json.dumps(found).encode()
        (folder / "calibration.json").write_bytes(payload)
        options = command.parser().parse_args(
            self.argv("settings", folder, "--phase", "calibration", "--aux-batch", batch)
        )
        options.base_dir = dict(options.base_dir)
        record = stages._calibration_settings(options)[0]
        record |= {
            "phase": settings.JUDGEMENT,
            "worlds": {MAIN: files.world_sha256(self.worlds / MAIN)},
            "k": steps,
            "eta": {"s135": {str(k): eta for k in steps}},
            "calibration_sha256": hashlib.sha256(payload).hexdigest(),
        }
        settings.check(record)
        path = folder / "settings.json"
        path.write_bytes(files.json_bytes(record, indent=1))
        return path

    def remade(self, out, world: str, encoders, digests) -> dict:
        """줄인 세계를 쓸 때 `stages.make_world`의 자리에 넣는다. 같은 규칙으로 줄여 다시 만든다."""
        folder = Path(out) / "worlds" / world
        folder.mkdir(parents=True)
        files.write_records(folder, reduce(world, self.contexts))
        files.write_checks(folder, {"passed": True, "runnable": True})
        return {"world_sha256": files.world_sha256(folder)}


def results(out: Path, shard_id: str) -> Path:
    return Path(out) / shard_id / "results"


def answers(out: Path, shard_id: str) -> list[dict]:
    return rows.read_rows(results(out, shard_id) / "answers" / f"{shard_id}.jsonl", "answer")


def counts(out: Path, shard_id: str) -> dict:
    return json.loads((results(out, shard_id) / "counts.json").read_bytes())


def branch_metas(out: Path, shard_id: str) -> dict[str, dict]:
    """가지의 폴더(가지 id) -> meta.json."""
    folder = results(out, shard_id) / "branches"
    return {
        path.parent.relative_to(folder).as_posix(): json.loads(path.read_bytes())
        for path in folder.rglob("meta.json")
    }


def contents(out: Path, shard_ids, *, without=("DONE", "events.jsonl", "manifest")) -> dict:
    """shard마다의 파일 -> sha256. 시각과 host가 드는 기록은 뺀다."""
    found = {}
    for shard_id in shard_ids:
        for path in sorted((Path(out) / shard_id).rglob("*")):
            name = path.relative_to(out).as_posix()
            if path.is_file() and not any(word in path.name for word in without):
                found[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert found
    return found


def driver(place: Place, *patches: str) -> list[str]:
    """줄인 세계로 도는 실행기의 명령 앞부분. `patches`는 `main`을 부르기 전에 도는 문장이다."""
    lines = [
        "import sys",
        "from pathlib import Path",
        "from experiments.p1.spk1.runner import __main__, pool, stages",
        "from tests.p1 import test_runner_files as t",
        f"place = t.Place.__new__(t.Place); place.contexts = {place.contexts!r}",
        "stages.make_world = place.remade if place.contexts else stages.make_world",
        *patches,
        "sys.exit(__main__.main(sys.argv[1:]))",
    ]
    return [sys.executable, "-c", "\n".join(lines)]


def environment(**more) -> dict[str, str]:
    return {**os.environ, **MALLOC, "PYTHONDONTWRITEBYTECODE": "1", **more}


# --- 일반 글 -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tokenizer():
    return tiny_model.build_tokenizer()


def test_the_example_of_the_format_is_read(tmp_path, tokenizer):
    path = save_windows(tmp_path / "text.jsonl", windows())
    found = general_text.read(path)
    assert found == windows() and general_text.sources(found) == BOOKS
    tokens = general_text.token_windows(
        found, lambda text: tokenizer(text, add_special_tokens=False).input_ids
    )
    assert [len(one) for one in tokens] == [256] * 32
    whole = tokenizer(found[3]["text"], add_special_tokens=False).input_ids
    assert tokens[3] == whole[:256] and len(whole) > 256
    assert not set(tokens[3]) & set(tokenizer.all_special_ids)


def test_a_short_window_is_an_error(tmp_path, tokenizer):
    found = windows()
    found[31]["text"] = "one word"
    read = general_text.read(save_windows(tmp_path / "text.jsonl", found))
    with pytest.raises(general_text.GeneralTextError, match="window 31: .* 256"):
        general_text.token_windows(
            read, lambda text: tokenizer(text, add_special_tokens=False).input_ids
        )


def _drop(found):
    return found[:-1]


def _renumber(found):
    found[4]["window"] = 5
    return found


def _extra(found):
    found[4]["note"] = "a note"
    return found


def _empty(found):
    found[4]["text"] = ""
    return found


def _uneven(found):
    found[16] |= BOOKS[0]
    return found


def _commit(found):
    found[0]["commit"] = "1" * 40
    return found


@pytest.mark.parametrize("change", [_drop, _renumber, _extra, _empty, _uneven, _commit])
def test_a_file_that_does_not_follow_the_format_is_refused(change, tmp_path):
    path = save_windows(tmp_path / "text.jsonl", change(windows()))
    with pytest.raises(general_text.GeneralTextError):
        general_text.read(path)


def test_only_a_rehearsal_takes_another_book(tmp_path):
    other = [{"title": "A", "repository": "a/b", "commit": "1" * 40}]
    path = save_windows(tmp_path / "text.jsonl", windows(books=other))
    assert general_text.sources(general_text.read(path, rehearsal=True)) == other
    with pytest.raises(general_text.GeneralTextError, match="registered"):
        general_text.read(path)


# --- 세계와 네 조건의 입력 -------------------------------------------------------------------


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    """정답이 없는 세계 폴더. 모델을 돌리는 쪽은 이 세 파일만 읽는다."""
    folder = tmp_path_factory.mktemp("world") / MAIN
    folder.mkdir()
    files.write_records(folder, real_world(MAIN))
    for name in ("oracle.jsonl", "world.json"):
        (folder / name).unlink()
    return folder


def test_the_world_is_read_without_its_answers(folder):
    world = World(folder)
    assert (world.id, world.init_seed, world.size) == (MAIN, 0, Size(8, 8))
    assert len(world.originals) == 40 and len(set(world.originals)) == 40
    assert len(world.asked(f"{MAIN}/c1/p2", "solo", "diff")) == 20
    assert len(world.asked(f"{MAIN}/c1", "v5", "hop2")) == 25
    assert world.asked(f"{MAIN}/c1", "solo", "diff") == []
    assert len(world.asked_everywhere("solo", "same")) == 800


def test_the_neighbour_is_the_context_of_the_other_rules(folder):
    world = World(folder)
    for c in range(8):
        assert world.neighbour(f"{MAIN}/c{c}") == f"{MAIN}/c{(c + 4) % 8}"
        assert world.neighbour(f"{MAIN}/c{c}/p3") == f"{MAIN}/c{(c + 4) % 8}/p3"


def test_the_inputs_of_the_four_conditions(folder):
    """toy_world_spec.md 6.3절. 지시문과 질문 본문은 같고 `ctx`만 앞에 조각의 글이 있다."""
    world = World(folder)
    question = world.asked(f"{MAIN}/c1", "v5", "diff")[0]
    asked = f"Answer with one word.\n{world.questions[question]['text']}"
    pieces = [world.pieces[f"{MAIN}/c1/p{n}"] for n in range(1, 6)]
    for condition in ("base", "write", "wrong"):
        assert world.text(question, "v5", condition) == asked
    assert world.text(question, "v5", "ctx") == "Notes:\n" + "\n\n".join(pieces) + f"\n\n{asked}"
    (own,) = world.questions[question]["pieces"]["solo"]
    assert world.text(question, "solo", "ctx") == f"Notes:\n{world.pieces[own]}\n\n{asked}"
    revised = world.asked(f"{MAIN}/c1", "v6", "revise")[0]
    notes = "\n\n".join([*pieces, world.pieces[f"{MAIN}/c1/r1"]])
    assert world.text(revised, "v6", "ctx").startswith(f"Notes:\n{notes}\n\nAnswer with one word.")


def test_a_reduced_world_is_still_a_world(tmp_path):
    files.write_records(tmp_path, reduce(MAIN, PAIR))
    world = World(tmp_path)
    assert world.size == Size(2, 2) and len(world.originals) == 10
    assert world.neighbour(f"{MAIN}/c0") == f"{MAIN}/c4"
