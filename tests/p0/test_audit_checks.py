"""세계 감사: 명령과 결과의 모양, 점검마다 심은 고장, 예시 세계, 분할 사이의 점검.

성한 세계는 test_world_generate.py의 dev 다섯과 시험용 tokenizer다. 고장은 사본에 심고, 계약의 검사를
지나게 파일 hash와 cuts까지 맞춘 뒤 뜻한 점검이 잡는지 본다(`plant`). 실제 tokenizer는 쓰지 않는다.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from fcl.bench.audit import __main__ as command
from fcl.bench.audit import limits, report, splits
from fcl.bench.audit.exposure import check_exposure
from fcl.bench.audit.grounds import History, NoGround, answer_ground, check_unsaid, nearest_names
from fcl.bench.audit.load import load_world
from fcl.bench.audit.measures import (
    check_cuts,
    check_near_names,
    check_option_lengths,
    new_name_rule,
    session_starts,
)
from fcl.bench.audit.oracle_min import Excerpts, _owners
from fcl.bench.audit.validity import _bad_minimal
from fcl.bench.audit.worlds import audit_world
from fcl.bench.data.banks import bank
from fcl.bench.data.basis import ITEM_BASIS_FILE, ItemBasis, read_item_basis
from fcl.bench.data.latent import make_statement
from fcl.bench.data.names import KINDS, NameProvider, NameSupplyError, edit_distance
from fcl.bench.data.replay import question_forms
from fcl.contracts import files, vocab
from fcl.contracts.errors import SealError
from fcl.contracts.seal import derive_sealed_seed, verify_seal
from tests.contract.mini_worlds import write_ex_f1, write_ex_f2
from tests.p0.test_data_splits import _seal
from tests.p0.test_world_generate import (  # noqa: F401  (fixture를 함께 쓴다)
    counter,
    tokenizer,
    worlds,
    write_folder,
)

_ROOT = Path(__file__).resolve().parents[2]


# --- 도우미 ---------------------------------------------------------------------------


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _write_lines(path: Path, records: list[dict]) -> None:
    text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    path.write_text(text, "utf-8")


def rehash(root: Path, **changed) -> None:
    """파일을 고친 폴더의 manifest를 다시 쓴다. `changed`는 manifest에서 바꿀 값이다."""
    old = files.read_world_manifest(root)
    kept = ("world_id", "generator_version", "seed", "split", "parameters", "tokenizer", "seal")
    files.write_world_manifest(root, **{**{key: old[key] for key in kept}, **changed})


def follow_items(root: Path) -> None:
    """cuts의 문항 목록을 문항 레코드에 맞춘다."""
    items = files.read_items(root / files.ITEMS_FILE)
    cuts = files.read_cuts(root / files.CUTS_FILE)
    for rendering, tiers in cuts.items():
        for tier, cut in tiers.items():
            cut["item_ids"] = list(files.cell_item_ids(items, rendering, tier))
    files.write_cuts(root / files.CUTS_FILE, cuts)


@pytest.fixture
def copy(tmp_path, worlds):  # noqa: F811
    """dev 첫 세계의 사본."""
    root = tmp_path / "copy"
    shutil.copytree(next(iter(worlds.values())).path, root)
    return root


def plant(root: Path, name: str, item_id: str, change: Callable[[dict], None]) -> None:
    """JSONL 파일 `name`에서 문항 하나의 줄을 고치고 계약의 검사를 지나는 폴더로 만든다."""
    records = _lines(root / name)
    (mine,) = [record for record in records if record["item_id"] == item_id]
    change(mine)
    _write_lines(root / name, records)
    follow_items(root)
    rehash(root)
    assert files.validate_world_dir(root) == []


def open_cell(cell: str, gold: str | None = None) -> Callable[[dict], None]:
    """문항이 관측 렌더링의 그 칸부터 유효하다고 적는다. 새로 연 칸의 정답은 `gold`다."""
    tiers = list(vocab.TIERS)
    start = tiers.index(cell.split("/")[1])

    def change(record: dict) -> None:
        opened = {f"obs/{tier}" for tier in tiers[start:]} - set(record["valid_cells"])
        record["valid_cells"] = [c for c in files.CELLS if c in {*opened, *record["valid_cells"]}]
        record["gold_by_cell"].update(dict.fromkeys(opened, gold or record["gold"]))
        record["band"] = start

    return change


def found(root: Path, counter, **options) -> dict[str, report.Check]:  # noqa: F811
    return {check.name: check for check in audit_world(root, counter, **options).checks}


def failed(checks: dict[str, report.Check]) -> set[str]:
    return {name for name, check in checks.items() if check.status == report.FAIL}


def the_item(root: Path, wanted: Callable[[files.ItemRecord], bool]) -> files.ItemRecord:
    return next(item for item in files.read_items(root / files.ITEMS_FILE) if wanted(item))


# --- 명령(기준 1) ----------------------------------------------------------------------


def _audit(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "fcl.bench.audit", *map(str, args)],
        capture_output=True, text=True, cwd=_ROOT, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip


def test_the_world_command_writes_every_check_and_leaves_the_world(
    tmp_path, worlds, tokenizer  # noqa: F811
):
    world = next(iter(worlds.values())).path
    before, out = files.world_hash(world), tmp_path / "audit.json"
    done = _audit("world", "--world", world, "--tokenizer", tokenizer, "--out", out)
    assert (done.returncode, done.stderr) == (0, "")
    record = json.loads(out.read_text("utf-8"))
    assert files.world_hash(world) == before
    assert files.validate_world_dir(world) == []

    checks = {check["name"]: check for check in record["checks"]}
    assert len(checks) == len(record["checks"])
    for check in checks.values():
        assert {"name", "value", "criterion", "status"} <= check.keys()
        assert check["status"] in ("PASS", "FAIL", "REPORT", "NOT RUN")
        assert ("reason" in check) == (check["status"] == "NOT RUN")
    assert record["checks"][0]["name"] == "contract"
    assert {n for n, c in checks.items() if c["status"] == "NOT RUN"} == {
        "L1", "L2", "L6", "L7", "L8", "L9",
    }  # fmt: skip
    assert {n for n, c in checks.items() if c["status"] == "PASS"} == {
        "contract", "replay", "item-basis-file", "item-basis", "needs", "valid-cells",
        "gold-by-cell", "gold-from-needs", "nearest", "band", "unanchored-ask-back", "L12",
        "oracle-min", "near-names", "L11", "cuts", "V0-36", "L4", "question-color",
    }  # fmt: skip
    assert {
        checks[name]["status"]
        for name in ("form-hold", "form-share", "piece-hold-cues", "color-option-balance")
    } == {"REPORT"}
    basis = {line.item_id: line for line in read_item_basis(world)}
    known = limits.of_world(load_world(world, basis))
    assert record["known_limits"] == json.loads(json.dumps(known))
    assert (record["exit_code"], record["failed"]) == (0, [])
    assert record["world"]["example"] is False


def test_every_dev_world_passes(worlds, counter):  # noqa: F811
    for folder in worlds.values():
        assert failed(found(folder.path, counter)) == set()


def test_a_failed_check_is_an_exit_code(copy, tmp_path, tokenizer, capsys):  # noqa: F811
    (copy / ITEM_BASIS_FILE).unlink()
    rehash(copy)
    out = tmp_path / "audit.json"
    args = ["world", "--world", str(copy), "--tokenizer", tokenizer, "--out", str(out)]
    assert command.main(args) == report.EXIT_FAIL
    assert "FAIL item-basis-file" in capsys.readouterr().err
    assert json.loads(out.read_text("utf-8"))["failed"] == ["item-basis-file"]


def test_the_output_is_a_new_file_outside_what_is_read(
    copy, tmp_path, tokenizer, capsys  # noqa: F811
):
    args = ["world", "--world", str(copy), "--tokenizer", tokenizer, "--out"]
    before = files.world_hash(copy)
    link = tmp_path / "link"
    link.symlink_to(copy)
    for out in (copy / "audit.json", link / "oracle" / "a.json", Path(tokenizer) / "a.json"):
        assert command.main([*args, str(out)]) == report.EXIT_REFUSED
        assert not out.exists()
    taken = tmp_path / "taken.json"
    taken.write_text("mine")
    assert command.main([*args, str(taken)]) == report.EXIT_REFUSED
    assert taken.read_text() == "mine"
    assert files.world_hash(copy) == before
    assert "refused" in capsys.readouterr().err


def test_a_world_that_is_not_there_fails(tmp_path, tokenizer):  # noqa: F811
    args = ["world", "--world", str(tmp_path / "none"), "--tokenizer", tokenizer]
    assert command.main([*args, "--out", str(tmp_path / "a.json")]) == report.EXIT_FAIL


def test_the_audit_does_not_load_the_planner():
    code = (
        "import sys, fcl.bench.audit.__main__\n"
        "names = ('planner', 'timeline', 'assemble', 'cuts', 'surface', 'writer')\n"
        "print([n for n in names if 'fcl.bench.data.' + n in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=_ROOT, check=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip
    assert done.stdout == "[]\n"


# --- 계약의 검사(기준 2) ----------------------------------------------------------------


def test_the_contract_is_checked_first(copy, counter):  # noqa: F811
    with open(copy / files.CUTS_FILE, "a", encoding="utf-8") as stream:
        stream.write(" ")
    checks = audit_world(copy, counter).checks
    assert (checks[0].name, checks[0].status) == ("contract", report.FAIL)
    assert any("hash" in finding for finding in checks[0].findings)
    rest = {check.name: check.status for check in checks[1:]}
    assert rest.pop("V0-36") == report.PASS
    assert set(rest.values()) == {report.NOT_RUN}


def test_a_world_that_was_not_measured_has_no_known_limits(copy, counter):  # noqa: F811
    """계약을 어겼거나 재생되지 않으면 null이다. 재지 못한 것이 0으로 보이지 않는다."""
    record = json.loads((copy / files.WORLD_FILE).read_text("utf-8"))
    revised = next(s for s in record["statements"] if s["kind"] == "REV-CELL")
    revised["slots"]["old_outcome"] = next(
        o for o in vocab.OUTCOMES if o not in revised["slots"].values()
    )
    files.write_world(copy / files.WORLD_FILE, record)
    broken = audit_world(copy, counter)
    assert broken.checks[0].status == report.FAIL
    assert broken.about()["known_limits"] is None
    rehash(copy)
    unplayable = audit_world(copy, counter)
    assert failed({check.name: check for check in unplayable.checks}) == {"replay"}
    assert unplayable.about()["known_limits"] is None
    (copy / files.WORLD_MANIFEST_NAME).unlink()
    assert audit_world(copy, counter).about() == {"world": None, "known_limits": None}


# --- 유효한 칸과 정답(기준 3) -------------------------------------------------------------


def test_a_cell_without_one_piece_of_evidence(copy, counter):  # noqa: F811
    """근거 둘 이상 가운데 하나가 없는 앞 칸을 유효하다고 적었다."""
    stream = load_world(copy).streams["obs"]

    def partly(item):
        inside = [s for s in item.evidence_stmts if s in stream.first]
        early = [s for s in inside if stream.first[s] < stream.counts["in"]]
        return item.type == "combine" and item.band == 1 and 0 < len(early) < len(inside)

    item = the_item(copy, partly)
    plant(copy, files.ITEMS_FILE, item.item_id, open_cell("obs/in"))
    checks = found(copy, counter)
    assert {"valid-cells", "gold-by-cell"} <= failed(checks)
    assert "needs" not in failed(checks)
    assert [item.item_id in finding for finding in checks["valid-cells"].findings] == [True]


def _twice(copy: Path) -> tuple[files.ItemRecord, tuple[str, ...]]:
    world = load_world(copy, {b.item_id: b for b in read_item_basis(copy)})
    for item in world.items:
        revisions = tuple(
            stmt for stmt in world.basis[item.item_id].needs["obs"]
            if item.type == "revise" and world.statements[stmt]["kind"].startswith("REV-")
        )  # fmt: skip
        slots = [world.statements[stmt]["slots"] for stmt in revisions]
        if len(revisions) == 2 and item.subtype in ("v-rule", "v-own"):
            if len({(s.get("person"), s.get("verb")) for s in slots}) == 1:
                return item, revisions
    raise AssertionError("the world has no item that is revised twice")


@pytest.mark.parametrize("old_gold", [True, False])
def test_a_cell_without_the_second_revision(copy, counter, old_gold):  # noqa: F811
    """둘째 수정이 없는 앞 칸을 유효하다고 적었다. 그 칸의 정답을 옛 값으로 맞춰 적어도 잡힌다."""
    item, (first, second) = _twice(copy)
    stream = load_world(copy).streams["obs"]
    assert stream.first[first] < stream.counts["near"] <= stream.first[second]
    slots = load_world(copy).statements[second]["slots"]
    old = slots.get("old_outcome") or slots.get("old_color")
    gold = old if old_gold and old in item.options else item.gold
    plant(copy, files.ITEMS_FILE, item.item_id, open_cell("obs/near", gold))
    checks = found(copy, counter)
    assert "valid-cells" in failed(checks) and "needs" not in failed(checks)
    assert all(item.item_id in finding for finding in checks["valid-cells"].findings)


def test_an_ask_back_item_of_a_later_band_opened_in_the_first_cell(copy, counter):  # noqa: F811
    """정답이 늘 not stated라서 재생만으로는 잡히지 않는다."""
    item = the_item(copy, lambda item: not item.answerable and item.band == 2)
    plant(copy, files.ITEMS_FILE, item.item_id, open_cell("obs/in"))
    checks = found(copy, counter)
    assert "valid-cells" in failed(checks) and "gold-by-cell" not in failed(checks)


@pytest.mark.parametrize("answerable", [True, False])
def test_a_line_that_lost_a_needed_statement(copy, counter, answerable):  # noqa: F811
    basis = {b.item_id: b for b in read_item_basis(copy)}
    item = the_item(
        copy,
        lambda i: i.answerable is answerable and len(basis[i.item_id].needs["obs"]) > 1,
    )
    plant(copy, ITEM_BASIS_FILE, item.item_id, lambda line: line["needs"]["obs"].pop())
    checks = found(copy, counter)
    assert failed(checks) == {"needs"}
    assert checks["needs"].value == 1


def test_a_nearest_name_that_is_not_the_nearest(copy, counter, worlds):  # noqa: F811
    item = the_item(copy, lambda item: item.subtype == "u1-near")
    people = load_world(copy).names["person"]
    basis = {b.item_id: b for b in read_item_basis(copy)}
    asked = basis[item.item_id].slots["person"]
    other = min(
        (name for name in people if edit_distance(asked, name) >= 3),
        key=lambda name: edit_distance(asked, name),
    )
    plant(copy, files.ITEMS_FILE, item.item_id,
          lambda record: record["nearest"].update(name=other))  # fmt: skip
    checks = found(copy, counter)
    assert failed(checks) == {"nearest"}


def test_an_ask_back_item_without_an_anchor_outside_band_0(copy, counter):  # noqa: F811
    basis = {b.item_id: b for b in read_item_basis(copy)}
    world = load_world(copy, basis)
    known = {name for names in world.names.values() for name in names}
    item = the_item(copy, lambda i: not i.answerable and i.band == 1 and i.subtype == "u1-far"
                    or i.subtype == "u4" and i.band)  # fmt: skip
    new = "Zzyzxqwv"
    old = next(name for name in basis[item.item_id].slots.values() if name in known)

    def rename(record: dict) -> None:
        for key in ("question",):
            record[key] = record[key].replace(old, new)

    for name in files.QUESTION_FILES.values():
        records = _lines(copy / name)
        for record in records:
            if record["item_id"] == item.item_id:
                rename(record)
        _write_lines(copy / name, records)

    def lose(line: dict) -> None:
        slots = line["query"]["slots"]
        line["query"]["slots"] = {k: new if v == old else v for k, v in slots.items()}
        line["needs"] = {"obs": [], "doc": []}

    records = _lines(copy / files.ITEMS_FILE)
    for record in records:
        if record["item_id"] == item.item_id:
            rename(record)
    _write_lines(copy / files.ITEMS_FILE, records)
    plant(copy, ITEM_BASIS_FILE, item.item_id, lose)
    checks = found(copy, counter)
    assert {"unanchored-ask-back", "valid-cells"} <= failed(checks)
    assert "needs" not in failed(checks)


def test_a_premise_question_needs_the_rule_and_the_line_of_its_superior(
    worlds, counter  # noqa: F811
):
    """band 1과 2의 t-premise, t-override는 세계마다 넷이다. 있어야 하는 문장은 규칙을 드러내는 첫 집의
    파생 값 둘(문서에서는 규칙의 문장)과, 전제가 부르는 윗사람의 badge를 정하는 문장이다."""
    for folder in worlds.values():
        mine = [i for i in folder.items if i.subtype in ("t-premise", "t-override") and i.band]
        assert len(mine) == 4
        for item in mine:
            needs = folder.basis[item.item_id].needs
            kinds = [folder.statements[s]["kind"] for s in needs["obs"]]
            shown = [folder.statements[s] for s in needs["obs"]][: kinds.index("DERIVED") + 1]
            assert kinds.count("DERIVED") == 2 and len({s["context"] for s in shown}) == 1
            above = folder.basis[item.item_id].slots["superior"]
            for rendering, stmts in needs.items():
                told = [folder.statements[s] for s in stmts]
                assert any(
                    s["slots"].get("person") == above and s["kind"] in ("EDGE", "OWN", "HEAD")
                    for s in told
                )
                rules = sum(s["kind"] == "RULE-INHERIT" for s in told)
                assert rules == (rendering == "doc")


def test_a_premise_question_with_the_evidence_of_another_house(copy, counter):  # noqa: F811
    world = load_world(copy, {b.item_id: b for b in read_item_basis(copy)})
    first, second = (
        next(i for i in world.items if i.subtype in ("t-premise", "t-override") and i.band == b)
        for b in (1, 2)
    )
    other = list(world.basis[second.item_id].needs["obs"])
    plant(copy, ITEM_BASIS_FILE, first.item_id, lambda line: line["needs"].update(obs=other))
    assert failed(found(copy, counter)) == {"needs"}


def test_the_count_of_items_settled_before_their_first_valid_cell(worlds, counter):  # noqa: F811
    """band 0에는 앞 칸이 없으므로 앞 칸에서 이미 정해지는 문항도 없다. 뒤 band의 전제 문항도 윗사람의
    문장이 있어야 정해지므로 앞 칸에서 정해지지 않는다. 판정하지 않는 값이다."""
    for folder in worlds.values():
        check = found(folder.path, counter)["settled-before-first-valid-cell"]
        assert check.status == report.REPORT
        for rendering in vocab.RENDERINGS:
            assert {counts["0"] for counts in check.value[rendering].values()} == {0}
        for task in ("recall", "combine", "revise", "transfer"):
            assert check.value["obs"][task] == {"0": 0, "1": 0, "2": 0}


# --- 감사가 따로 짠 근거 계산(손으로 센 문장 열) ----------------------------------------------


def test_unsaid_u2_refuses_a_role_in_the_visited_place():
    slots = {"place": "Ormic", "person": "Torvane"}
    query_slots = {**slots, "verb": "blenk", "thing": "sorrit"}
    basis = ItemBasis("0" * 12, "u2", query_slots, "outcome", {})
    home = make_statement("s1", "BIND", "c1", place="Vell", person="Torvane", role="keeper")
    visit = make_statement("s2", "NEUTRAL", "c2", **slots)
    check_unsaid(basis, History([home, visit]))

    binding = make_statement("s3", "BIND", "c2", **slots, role="courier")
    with pytest.raises(NoGround, match="Torvane has a role in Ormic"):
        check_unsaid(basis, History([home, visit, binding]))


def test_unsaid_f2_refuses_a_directly_shown_badge():
    basis = ItemBasis("0" * 12, "u3", {"person": "Vorrel"}, "color", {})
    mention = make_statement("s1", "NEUTRAL", "c1", place="Sarn", person="Vorrel")
    check_unsaid(basis, History([mention]))

    badge = make_statement(
        "s2", "DERIVED", "c1", place="Sarn", person="Vorrel", color="ochre", site="gate"
    )
    history = History([mention, badge])
    assert not history.line("Vorrel")
    with pytest.raises(NoGround, match="the badge of Vorrel is told"):
        check_unsaid(basis, history)


def _house() -> list[dict]:
    def made(stmt, kind, **slots):
        return make_statement(stmt, kind, "c1", place="Sarn", **slots)

    return [
        made("f1", "HEAD", person="Dexil", color="ochre"),
        made("f2", "EDGE", person="Sunel", superior="Dexil", own_color=None),
        made("f3", "EDGE", person="Pelun", superior="Sunel", own_color=None),
        made("f4", "EDGE", person="Mirru", superior="Dexil", own_color="violet"),
        made("f5", "EDGE", person="Zanor", superior="Sunel", own_color=None),
        made("e1", "DERIVED", person="Sunel", color="ochre", site="gate"),
        made("e0", "DERIVED", person="Mirru", color="violet", site="gate"),
        made("e2", "DERIVED", person="Pelun", color="ochre", site="fair"),
        made("r1", "REV-EDGE", person="Zanor", old_superior="Sunel", new_superior="Mirru"),
        made("r2", "REV-OWN", person="Mirru", old_color="violet", new_color="teal"),
        made("r3", "REV-OWN", person="Mirru", old_color="teal", new_color="jade"),
    ]


def test_the_needs_of_a_badge_are_every_revision_and_the_rule():
    """Zanor는 r1로 Mirru에게 옮겼고 Mirru의 색은 두 번 고쳐졌다. 규칙은 자기 badge가 없는 두 사람
    (Sunel, Pelun)의 파생 값에서 나온다. 자기 badge가 있는 Mirru의 파생 값은 증거가 아니다."""
    history = History(_house())
    (form,) = question_forms("v-own", {"person": "Zanor"})
    ground = answer_ground(form, "v-own", {"person": "Zanor"}, history)
    assert ground.value == "jade"
    rule = {"e1", "e2", "f1", "f2", "f3"}
    assert ground.needs == {"r1", "r2", "r3"} | rule
    assert ground.evidence == {"r1", "r3"} | rule


def test_the_needs_of_an_own_badge_leave_the_rule_out():
    (form,) = question_forms("v-own", {"person": "Mirru"})
    ground = answer_ground(form, "v-own", {"person": "Mirru"}, History(_house()))
    assert (ground.value, ground.needs) == ("jade", {"r2", "r3"})


def test_the_nearest_name_is_the_smallest_edit_distance():
    """Pelon까지: Pelun 1, Melon 1, Pelan 1, Dexil 4."""
    assert nearest_names("Pelon", ["Dexil", "Pelun"]) == (1, ["Pelun"])
    assert nearest_names("Pelon", ["Pelun", "Melon"]) == (1, ["Pelun", "Melon"])
    assert nearest_names("Pelon", []) == (None, [])


# --- 이름과 선택지(기준 4) ---------------------------------------------------------------


def test_two_near_names_in_one_context(worlds, counter):  # noqa: F811
    folder = next(iter(worlds.values()))
    world = load_world(folder.path)
    healthy = check_near_names(world, counter)
    assert healthy.status == report.PASS and healthy.value["pairs"] > 0
    record = json.loads(json.dumps(world.world))
    hall = next(s for s in record["statements"] if s["kind"] == "BIND")
    name = hall["slots"]["person"]
    near = name[:-1] + ("a" if name[-1] != "a" else "e")
    record["statements"].append({**hall, "stmt": "x1", "slots": {**hall["slots"], "person": near}})
    checked = check_near_names(dataclasses.replace(world, world=record), counter)
    assert checked.status == report.FAIL
    assert name in checked.findings[0] and near in checked.findings[0]


def test_a_world_without_near_names_is_not_a_pass(worlds, tmp_path, counter):  # noqa: F811
    """이름이 가까운 쌍이 하나도 없으면 견준 것이 없다. 예시 세계는 원래 없을 수 있다."""
    world = load_world(next(iter(worlds.values())).path)
    (first, *_) = [s for s in world.world["statements"] if s["kind"] == "BIND"]
    alone = {**world.world, "statements": [first]}
    checked = check_near_names(dataclasses.replace(world, world=alone), counter)
    assert checked.status == report.FAIL and checked.value["pairs"] == 0
    assert checked.findings == ("the world has no pair of near names",)
    example = {**world.manifest, "generator_version": "hand-made"}
    checked = check_near_names(dataclasses.replace(world, world=alone, manifest=example), counter)
    assert checked.status == report.NOT_RUN and not checked.required
    assert "no pair" in checked.reason


def test_near_names_outside_the_pair_rule(worlds, counter, monkeypatch):  # noqa: F811
    """서로 다른 context에 있어도 token 수의 차가 규칙을 넘으면 어긴 것이다."""
    from fcl.bench.audit import measures

    world = load_world(next(iter(worlds.values())).path)
    monkeypatch.setattr(measures, "check_near_pair", lambda *_: False)
    checked = check_near_names(world, counter)
    assert checked.value["violations"] == checked.value["pairs"] > 0


def test_options_of_different_lengths(copy, counter):  # noqa: F811
    """glowed와 sank는 두 글자, bloomed와 sank는 세 글자 차이다."""
    item = the_item(copy, lambda i: i.value_domain == "outcome" and i.answerable)
    values = [item.gold, *(v for v in vocab.OUTCOMES if v != item.gold)]
    long, short = (max(values, key=len), min(values, key=len))
    assert len(long) - len(short) > 2

    def change(record: dict) -> None:
        wrong = [i for i, kind in enumerate(record["option_types"][:-1]) if kind != "gold"]
        others = [v for v in (long, short) if v != record["gold"]]
        for index in wrong:
            if record["options"][index] in others:
                others.remove(record["options"][index])
        for index, value in zip(wrong, others, strict=False):
            record["options"][index] = value

    records = _lines(copy / files.QUESTION_FILES["choice"])
    plant_options = {}

    def both(record: dict) -> None:
        change(record)
        plant_options["now"] = record["options"]

    items = _lines(copy / files.ITEMS_FILE)
    both(next(r for r in items if r["item_id"] == item.item_id))
    _write_lines(copy / files.ITEMS_FILE, items)
    for record in records:
        if record["item_id"] == item.item_id:
            record["options"] = plant_options["now"]
    _write_lines(copy / files.QUESTION_FILES["choice"], records)
    rehash(copy)
    assert files.validate_world_dir(copy) == []
    checked = check_option_lengths(load_world(copy), counter)
    assert checked.status == report.FAIL and checked.value["violations"] == 1


def test_a_cell_that_could_hold_one_more_piece(copy, counter):  # noqa: F811
    cuts = files.read_cuts(copy / files.CUTS_FILE)
    cuts["obs"]["in"]["pieces"] -= 1
    files.write_cuts(copy / files.CUTS_FILE, cuts)
    rehash(copy)
    checked = check_cuts(load_world(copy), counter)
    assert checked.findings == ("obs/in: one more piece still fits",)


def test_cuts_that_were_not_measured_are_told(
    copy, tmp_path, tokenizer, capsys  # noqa: F811
):
    """같은 token으로 나누지만 파일의 hash가 다른 tokenizer다. 칸 말고는 모두 그대로 통과한다."""
    other = tmp_path / "other-tokenizer"
    other.mkdir()
    data = (Path(tokenizer) / "tokenizer.json").read_bytes()
    (other / "tokenizer.json").write_bytes(data + b"\n")

    def audited(world: Path, folder, name: str) -> tuple[int, dict, str]:
        out = tmp_path / name
        args = ["world", "--world", str(world), "--tokenizer", str(folder), "--out", str(out)]
        capsys.readouterr()
        code = command.main(args)
        record = json.loads(out.read_text("utf-8"))
        assert record["exit_code"] == code
        checks = {check["name"]: check["status"] for check in record["checks"]}
        return code, {**checks, "failed": record["failed"]}, capsys.readouterr().err

    code, checks, told = audited(copy, other, "a.json")
    assert (code, checks["cuts"], checks["failed"]) == (4, "NOT RUN", [])
    assert "NOT RUN cuts" in told

    rehash(copy, tokenizer=None)
    code, checks, told = audited(copy, tokenizer, "b.json")
    assert (code, checks["cuts"], checks["failed"]) == (1, "FAIL", ["cuts"])
    assert "FAIL cuts" in told

    for number, write in enumerate((write_ex_f1, write_ex_f2)):
        example = tmp_path / f"example-{number}"
        write(example)
        code, checks, told = audited(example, tokenizer, f"example-{number}.json")
        assert checks["cuts"] == "NOT RUN"
        assert code != report.EXIT_INCOMPLETE and "cuts" not in told


# --- 최소 근거 글 ------------------------------------------------------------------------


def _change_min(root: Path, item_id: str, rendering: str, change: Callable[[str], str]) -> None:
    record = files.read_oracle_ctx(root / files.oracle_ctx_file(item_id))
    record[rendering]["min"] = change(record[rendering]["min"])
    files.write_oracle_ctx(root, record)
    rehash(root)
    assert files.validate_world_dir(root) == []


def _without_a_line(text: str) -> str:
    """제목이나 날짜가 아닌 마지막 줄(근거 문장) 하나를 뺀다."""
    return "\n".join(text.split("\n")[:-1])


@pytest.mark.parametrize(
    ("answerable", "rendering", "change"),
    [
        (True, "obs", lambda text: "[Day 1] Nothing of note."),
        (True, "doc", _without_a_line),
        (False, "obs", lambda text: "Dexil came by."),
        (False, "doc", lambda text: "Dexil came by."),
    ],
)
def test_a_minimal_context_that_is_not_the_recomputed_one(
    copy, counter, answerable, rendering, change  # noqa: F811
):
    item = the_item(copy, lambda i: i.answerable is answerable and i.type != "recall")
    _change_min(copy, item.item_id, rendering, change)
    audit = audit_world(copy, counter)
    checks = {check.name: check for check in audit.checks}
    assert failed(checks) == {"oracle-min"}
    assert checks["oracle-min"].value == 1
    assert checks["oracle-min"].findings[0].startswith(f"{item.item_id} {rendering}: ")
    assert report.exit_code(audit.checks) == report.EXIT_FAIL


def test_the_minimal_contexts_of_healthy_worlds(worlds, pair, counter):  # noqa: F811
    for root in (*(folder.path for folder in worlds.values()), pair[1]):
        checked = found(root, counter)["oracle-min"]
        assert (checked.status, checked.value) == (report.PASS, 0)


def test_a_document_line_without_an_owner_is_not_a_pass(copy, counter):  # noqa: F811
    """근거 문장의 줄이 틀에서 나올 수 없는 글이면, 적힌 근거 글이 그 줄을 그대로 실어도 어긋남이다."""
    item = the_item(copy, lambda i: i.subtype == "r-bind")
    line = files.read_oracle_ctx(copy / files.oracle_ctx_file(item.item_id))["doc"]["min"]
    line = line.split("\n")[-1]
    path = copy / files.STREAM_FILES["doc"]
    path.write_text(path.read_text("utf-8").replace(line, "Unheard of words."), "utf-8")
    _change_min(copy, item.item_id, "doc", lambda text: text.replace(line, "Unheard of words."))
    checks = found(copy, counter)
    assert "oracle-min" in failed(checks)
    assert any(
        told.startswith(f"{item.item_id} doc: cannot be made")
        for told in checks["oracle-min"].findings
    )


def test_an_ask_back_item_without_a_ground_has_no_minimal_context(copy, counter):  # noqa: F811
    """전제의 윗사람을 badge가 정해진 사람으로 바꿔 적었다. 답이 정해지는 질문이라 되묻기의 근거가 없고,
    비어 있어야 한다고 볼 까닭도 없다."""
    basis = {b.item_id: b for b in read_item_basis(copy)}
    item = the_item(copy, lambda i: i.subtype in ("u1-far", "u1-near"))
    other = the_item(copy, lambda i: i.subtype == "t-override")
    above = basis[other.item_id].slots["superior"]
    plant(copy, ITEM_BASIS_FILE, item.item_id,
          lambda line: line["query"]["slots"].update(superior=above))  # fmt: skip
    checks = found(copy, counter)
    assert "needs" in failed(checks)
    assert "oracle-min" in failed(checks)
    assert checks["oracle-min"].findings == tuple(
        f"{item.item_id} {rendering}: the evidence is not known" for rendering in vocab.RENDERINGS
    )
    world = load_world(copy, basis)
    assert len(list(_bad_minimal(world, item, {}, Excerpts(world)))) == len(vocab.RENDERINGS)


def test_the_owner_of_a_line_by_hand():
    """b는 둘째 줄에만 맞으므로 첫 줄은 a다. c와 d는 두 줄 가운데 어느 쪽인지 정할 수 없다."""
    texts = {"a": {"x", "y"}, "b": {"y"}, "c": {"z", "w"}, "d": {"z", "w"}}
    assert _owners(["x", "y", "z", "w", "v"], texts) == [
        {"a"}, {"b"}, {"c", "d"}, {"c", "d"}, set(),
    ]  # fmt: skip


# --- 모호한 문항과 표지 비노출(기준 5) ------------------------------------------------------


def test_an_ambiguous_item(copy, counter):  # noqa: F811
    """결과를 묻는 사람이 다른 장소에서도 직책을 갖게 고쳤다."""
    world = load_world(copy, {b.item_id: b for b in read_item_basis(copy)})
    item = next(i for i in world.items if i.subtype == "c-bridge-place")
    person = world.basis[item.item_id].slots["person"]
    home = {s["context"] for s in world.statements.values() if s["slots"].get("person") == person}
    halls: dict[str, set[str]] = {}
    for statement in world.statements.values():
        if statement["kind"] == "INST":
            halls.setdefault(statement["context"], set()).add(statement["slots"]["role"])
    used = {
        name for s in world.statements.values() if s["kind"] != "BIND"
        for name in s["slots"].values()
    } | {name for basis in world.basis.values() for name in basis.slots.values()}  # fmt: skip
    record = json.loads(json.dumps(world.world))
    other = next(
        s for s in record["statements"]
        if s["kind"] == "BIND" and s["context"] not in home and s["slots"]["person"] not in used
    )  # fmt: skip
    other["slots"]["person"] = person
    files.write_world(copy / files.WORLD_FILE, record)
    rehash(copy)
    checks = found(copy, counter)
    assert checks["contract"].status == report.PASS
    assert "L12" in failed(checks)
    assert any(item.item_id in finding for finding in checks["L12"].findings)


def test_an_item_whose_gold_is_not_what_its_evidence_says(copy, counter):  # noqa: F811
    item = the_item(copy, lambda i: i.subtype == "r-bind")
    wrong = next(o for o, kind in zip(item.options, item.option_types, strict=True)
                 if kind not in ("gold", "hold"))  # fmt: skip

    def change(record: dict) -> None:
        kinds = {item.gold: "neutral", wrong: "gold"}
        record["option_types"] = [
            kinds.get(o, k) for o, k in zip(record["options"], record["option_types"], strict=True)
        ]
        record["gold"] = wrong
        record["gold_by_cell"] = dict.fromkeys(record["gold_by_cell"], wrong)

    plant(copy, files.ITEMS_FILE, item.item_id, change)
    checks = found(copy, counter)
    assert {"L12", "gold-by-cell", "gold-from-needs"} <= failed(checks)


def _edit(root: Path, name: str, change: Callable[[dict], None]) -> None:
    records = _lines(root / name)
    change(records[0])
    _write_lines(root / name, records)
    rehash(root)


_OBS = files.STREAM_FILES["obs"]


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (lambda r: r.update(schema_case="form"), "an oracle key 'schema_case'"),
        (lambda r: r.update(session="accommodate"), "session is 'accommodate'"),
        (lambda r: r.update(session="c01-f1"), "session is 'c01-f1'"),
        (lambda r: r.update(session="s-c01"), "session is 's-c01'"),
        (lambda r: r.update(text=r["text"] + " c01-f1"), "'c01-f1' in a text"),
        (lambda r: r.update(text=r["text"] + " lure-context"), "'lure-context' in a text"),
        (lambda r: r.update(text=r["text"] + " schema_case"), "'schema_case' in a text"),
    ],
)
def test_an_oracle_value_in_a_learner_file(copy, counter, change, finding):  # noqa: F811
    _edit(copy, _OBS, change)
    checks = found(copy, counter)
    assert "V0-36" in failed(checks)
    assert f"{_OBS}:1: {finding}" in checks["V0-36"].findings
    assert all(told.startswith(f"{_OBS}:1: ") for told in checks["V0-36"].findings)


@pytest.mark.parametrize(
    ("name", "change"),
    [
        *((name, "missing") for name in (
            *files.STREAM_FILES.values(), *files.QUESTION_FILES.values(), files.CUTS_FILE,
        )),
        *((name, "empty") for name in (
            *files.STREAM_FILES.values(), *files.QUESTION_FILES.values(),
        )),
    ],
)  # fmt: skip
def test_a_missing_or_empty_learner_file_is_a_finding(copy, counter, name, change):  # noqa: F811
    healthy = found(copy, counter)["V0-36"]
    assert healthy.value == {"violations": 0, "premise_questions_with_gold": 0}
    if change == "missing":
        (copy / name).unlink()
    else:
        (copy / name).write_bytes(b"")
    rehash(copy)
    checked = found(copy, counter)["V0-36"]
    assert checked.status == report.FAIL and checked.value["violations"] == 1
    told = "the file is missing" if change == "missing" else "no records"
    assert checked.findings == (f"{name}: {told}",)


def test_a_question_that_says_its_gold(copy, counter):  # noqa: F811
    """정답의 원형(bloom)이 질문에 있어도 정답을 말한 것이다. 세 파일의 질문을 같게 고친다."""
    item = the_item(copy, lambda i: i.type == "combine" and i.value_domain == "outcome")
    said = f"{item.question} Did it {vocab.OUTCOMES[item.gold]}?"
    for name in (*files.QUESTION_FILES.values(), files.ITEMS_FILE):
        records = _lines(copy / name)
        for record in records:
            if record["item_id"] == item.item_id:
                record["question"] = said
        _write_lines(copy / name, records)
    rehash(copy)
    assert files.validate_world_dir(copy) == []
    checks = found(copy, counter)
    assert failed(checks) == {"V0-36"}
    assert checks["V0-36"].value["violations"] == len(files.QUESTION_FILES)


def test_a_premise_question_that_says_its_gold_is_a_shortcut(
    copy, tmp_path, tokenizer, capsys  # noqa: F811
):
    """세 파일의 질문을 같게 고쳐 계약과 hash를 지나는 세계다. over2 칸 둘을 포함해, 그 문항이 유효한
    칸마다 하나씩 걸린다."""
    item = the_item(copy, lambda i: i.subtype == "t-override")
    for name in (*files.QUESTION_FILES.values(), files.ITEMS_FILE):
        records = _lines(copy / name)
        for record in records:
            if record["item_id"] == item.item_id:
                record["question"] = f"{item.question} The badge is {item.gold}."
        _write_lines(copy / name, records)
    rehash(copy)
    assert files.validate_world_dir(copy) == []
    out = tmp_path / "a.json"
    args = ["world", "--world", str(copy), "--tokenizer", tokenizer, "--out", str(out)]
    assert command.main(args) == report.EXIT_FAIL
    assert "FAIL question-color" in capsys.readouterr().err
    record = json.loads(out.read_text("utf-8"))
    checks = {check["name"]: check for check in record["checks"]}
    assert "question-color" in record["failed"]
    assert checks["question-color"]["value"]["over"] == len(item.valid_cells) >= 2
    assert {told.split(":")[0] for told in checks["question-color"]["findings"]} == set(
        item.valid_cells
    )
    assert {
        checks[name]["status"]
        for name in ("form-hold", "form-share", "piece-hold-cues", "color-option-balance")
    } == {"REPORT"}


@pytest.mark.parametrize("error", [ZeroDivisionError("nothing"), KeyError("lost"), TypeError("x")])
def test_an_audit_outlives_the_known_limits(
    copy, tmp_path, tokenizer, monkeypatch, error  # noqa: F811
):
    """알려진 한계를 재다가 예외가 나도 다른 점검의 결과가 파일에 남고, FAIL 하나가 까닭을 말한다."""

    def stop(world):
        raise error

    monkeypatch.setattr(limits, "of_world", stop)
    out = tmp_path / "a.json"
    args = ["world", "--world", str(copy), "--tokenizer", tokenizer, "--out", str(out)]
    assert command.main(args) == report.EXIT_FAIL
    record = json.loads(out.read_text("utf-8"))
    assert record["known_limits"] is None
    assert record["failed"] == ["known-limits"]
    checks = {check["name"]: check for check in record["checks"]}
    assert type(error).__name__ in checks["known-limits"]["reason"]
    for name in (
        "question-color", "form-hold", "form-share", "piece-hold-cues", "color-option-balance",
    ):
        assert checks[name]["status"] == "NOT RUN"
    assert checks["L12"]["status"] == checks["L4"]["status"] == "PASS"
    assert checks["L3"]["status"] == "REPORT"


def test_a_premise_question_that_says_its_gold_is_a_violation(copy, worlds):  # noqa: F811
    """전제 문항은 세계마다 일곱(core 셋, 뒤의 band 넷)이고 어느 것도 정답 색을 말하지 않는다. 말하게
    고치면 다른 문항과 똑같이 어긋남이다."""
    for folder in worlds.values():
        checked = check_exposure(folder.path)
        premises = [i for i in folder.items if i.subtype in ("t-premise", "t-override")]
        assert checked.value == {"violations": 0, "premise_questions_with_gold": 0}
        assert len(premises) == 7
    item = the_item(copy, lambda i: i.subtype == "t-premise")
    for name in (*files.QUESTION_FILES.values(), files.ITEMS_FILE):
        records = _lines(copy / name)
        for record in records:
            if record["item_id"] == item.item_id:
                record["question"] += f" The badge above is {item.gold}."
        _write_lines(copy / name, records)
    rehash(copy)
    checked = check_exposure(copy)
    assert checked.status == report.FAIL
    assert checked.value == {
        "violations": len(files.QUESTION_FILES), "premise_questions_with_gold": 1,
    }  # fmt: skip


# --- 분할 사이(기준 5) -------------------------------------------------------------------


@pytest.fixture(scope="module")
def pair(counter, worlds, tmp_path_factory):  # noqa: F811
    """dev 세계와 train 세계의 폴더 하나씩."""
    root = tmp_path_factory.mktemp("train-worlds")
    return next(iter(worlds.values())).path, write_folder(root, "train", 0, counter).path


def _named(checks) -> dict[str, report.Check]:
    return {check.name: check for check in checks}


def test_two_splits_share_nothing(pair, tmp_path, tokenizer, capsys):  # noqa: F811
    """봉인이 없으면 sealed의 재료를 견주지 못했다는 것이 종료 코드 4로 드러난다."""
    args = ["splits", "--worlds", *map(str, pair), "--tokenizer", tokenizer, "--out"]
    assert command.main([*args, str(tmp_path / "a.json")]) == report.EXIT_INCOMPLETE
    assert "NOT RUN sealed-materials" in capsys.readouterr().err
    record = json.loads((tmp_path / "a.json").read_text("utf-8"))
    status = {check["name"]: check["status"] for check in record["checks"]}
    assert status == {
        "contract": "PASS", "generator-version": "PASS", "seeds": "PASS", "F3-in-train": "PASS",
        "L4": "PASS", "L5": "PASS",
        "L5-first-token": "REPORT", "L10": "PASS", "L10-context-overlap": "REPORT",
        "sealed-materials": "NOT RUN",
    }  # fmt: skip
    known = record["known_limits"]
    assert (known["splits"], known["not_compared"]) == (["train", "dev"], ["sealed"])
    assert list(known["shared_phrases"]) == ["train and dev"]

    path, digest = _seal(tmp_path)
    sealed = ["--seal-file", str(path), "--expected-seal", digest]
    assert command.main([*args, str(tmp_path / "b.json"), *sealed]) == report.EXIT_OK
    record = json.loads((tmp_path / "b.json").read_text("utf-8"))
    checks = {check["name"]: check for check in record["checks"]}
    assert checks["L4"]["value"] == {"violations": 0, "splits": ["dev", "sealed", "train"]}
    assert checks["L5"]["value"]["names"]["sealed"] > 200
    known = record["known_limits"]
    assert (known["splits"], known["not_compared"]) == (["train", "dev", "sealed"], [])
    assert set(known["shared_phrases"]) == {"train and dev", "train and sealed", "dev and sealed"}
    other = ["--seal-file", str(path), "--expected-seal", "0" * 64]
    assert command.main([*args, str(tmp_path / "c.json"), *other]) == report.EXIT_REFUSED
    assert not (tmp_path / "c.json").exists()


def test_the_splits_command_tells_a_world_it_cannot_read(
    pair, tmp_path, tokenizer, capsys  # noqa: F811
):
    root = tmp_path / "dev-again"
    shutil.copytree(pair[0], root)
    path = root / ITEM_BASIS_FILE
    path.write_bytes(path.read_bytes()[:-1])
    rehash(root)
    assert files.validate_world_dir(root) == []
    out = tmp_path / "a.json"
    args = ["splits", "--worlds", str(root), str(pair[1]), "--tokenizer", tokenizer]
    assert command.main([*args, "--out", str(out)]) == report.EXIT_FAIL
    assert "FAIL read:dev-again" in capsys.readouterr().err
    record = json.loads(out.read_text("utf-8"))
    assert record["failed"] == ["read:dev-again"]
    assert {check["name"]: check["status"] for check in record["checks"]} == {
        "read:dev-again": "FAIL",
        **dict.fromkeys(("generator-version", "seeds", "F3-in-train", "L4", "L5", "L10",
                         "sealed-materials"), "NOT RUN"),
    }  # fmt: skip


def _sealed_materials(record: dict) -> dict:
    (check,) = [check for check in record["checks"] if check["name"] == "sealed-materials"]
    return check


@pytest.mark.parametrize("lost", [*((kind,) for kind in KINDS), KINDS])
def test_sealed_names_that_run_out_fail(
    pair, tmp_path, tokenizer, monkeypatch, capsys, lost  # noqa: F811
):
    """이름 공급이 첫 요청부터 끊긴 종류가 있으면 견준 것이 없는 종류가 있다."""
    path, digest = _seal(tmp_path)
    args = ["splits", "--worlds", *map(str, pair), "--tokenizer", tokenizer,
            "--seal-file", str(path), "--expected-seal", digest]  # fmt: skip
    names = load_world(pair[0]).names
    asked = {kind: len(names[kind]) for kind in KINDS}
    assert min(asked.values()) > 0

    assert command.main([*args, "--out", str(tmp_path / "a.json")]) == report.EXIT_OK
    whole = _sealed_materials(json.loads((tmp_path / "a.json").read_text("utf-8")))
    assert whole["status"] == "REPORT"
    assert whole["value"] == {"names": sum(asked.values()), "asked": asked, "made": asked}

    def none_left(self):
        raise NameSupplyError("no names are left")

    for kind in lost:
        monkeypatch.setattr(NameProvider, kind, none_left)
    capsys.readouterr()
    assert command.main([*args, "--out", str(tmp_path / "b.json")]) == report.EXIT_FAIL
    assert "FAIL sealed-materials" in capsys.readouterr().err
    record = json.loads((tmp_path / "b.json").read_text("utf-8"))
    assert record["failed"] == ["sealed-materials"]
    short = _sealed_materials(record)
    made = {kind: 0 if kind in lost else count for kind, count in asked.items()}
    assert short["value"] == {"names": sum(made.values()), "asked": asked, "made": made}
    assert [told.split(":")[0] for told in short["findings"]] == [k for k in KINDS if k in lost]


def test_a_name_of_two_sealed_worlds_is_not_missing(
    pair, worlds, tmp_path, counter, monkeypatch  # noqa: F811
):
    """두 세계의 이름을 같은 seed로 짓게 했다. 서로 다른 이름은 청한 수의 절반이지만 모자란 것은 없다."""
    path, digest = _seal(tmp_path)
    first = splits.sealed_seed(path, digest, 0)
    monkeypatch.setattr(splits, "sealed_seed", lambda *_: first)
    roots = [*(folder.path for folder in list(worlds.values())[:2]), pair[1]]
    checks = _named(
        splits.audit_splits(roots, counter, seal=verify_seal(path, digest), seal_file=path)
    )
    checked = checks["sealed-materials"]
    assert checked.status == report.REPORT
    assert checked.value["made"] == checked.value["asked"]
    assert 2 * checked.value["names"] == sum(checked.value["asked"].values())


def test_one_split_is_not_a_comparison(pair, counter):  # noqa: F811
    """train 세계가 없으면 train에 F3이 없다는 것도 본 것이 아니다."""
    checks = _named(splits.audit_splits([pair[0]], counter))
    assert (checks["L5"].status, checks["L10"].status) == (report.NOT_RUN,) * 2
    assert report.exit_code(list(checks.values())) == report.EXIT_INCOMPLETE
    assert checks["F3-in-train"].status == report.NOT_RUN and checks["F3-in-train"].required
    checks = _named(splits.audit_splits([pair[1]], counter))
    assert checks["F3-in-train"].status == report.PASS


def test_no_world_is_not_a_pass(counter):  # noqa: F811
    checks = _named(splits.audit_splits([], counter))
    assert checks["seeds"].status == report.FAIL
    assert checks["seeds"].findings == ("no world was given",)
    assert checks["F3-in-train"].status == report.NOT_RUN
    assert "train" in checks["F3-in-train"].reason
    versions = splits.check_versions([])
    assert (versions.status, versions.findings) == (report.FAIL, ("no world was given",))


def test_sealed_names_that_were_not_compared_are_not_reported(
    pair, tmp_path, counter  # noqa: F811
):
    """봉인은 있지만 train 세계가 없어 이름을 견주지 못했다. 0개를 견주었다고 적지 않는다."""
    path, digest = _seal(tmp_path)
    checks = _named(
        splits.audit_splits([pair[0]], counter, seal=verify_seal(path, digest), seal_file=path)
    )
    checked = checks["sealed-materials"]
    assert (checked.status, checked.value) == (report.NOT_RUN, None)
    assert checked.required and "no name" in checked.reason


def test_the_templates_are_read_once(pair, tmp_path, tokenizer, monkeypatch):  # noqa: F811
    """판정한 뒤에 봉인을 한 번 더 읽다가 실패하면 결과 파일이 없어진다."""
    calls, load = [], splits.load_banks

    def once(*args):
        calls.append(args)
        return load(*args)

    monkeypatch.setattr(splits, "load_banks", once)
    monkeypatch.setattr(command, "load_banks", once)
    args = ["splits", "--worlds", *map(str, pair), "--tokenizer", tokenizer]
    out = tmp_path / "a.json"
    assert command.main([*args, "--out", str(out)]) == report.EXIT_INCOMPLETE
    assert len(calls) == 1
    record = json.loads(out.read_text("utf-8"))
    assert record["known_limits"]["splits"] == ["train", "dev"]


# --- 생성기의 판 -------------------------------------------------------------------------


def _of_version(root: Path, version: str, out: Path) -> Path:
    shutil.copytree(root, out)
    rehash(out, generator_version=version)
    assert files.validate_world_dir(out) == []
    return out


@pytest.mark.parametrize("both", [False, True])
def test_worlds_of_another_version_are_not_put_together(
    pair, tmp_path, counter, both  # noqa: F811
):
    """둘이 갈려도, 둘 다 같은 옛 판이어도 어긋남이다. 세계마다의 판이 적힌다."""
    dev = _of_version(pair[0], "fcl-world-1.1", tmp_path / "dev")
    train = _of_version(pair[1], "fcl-world-1.1", tmp_path / "train") if both else pair[1]
    now = files.read_world_manifest(pair[1])["generator_version"]
    assert now != "fcl-world-1.1"
    check = _named(splits.audit_splits([dev, train], counter))["generator-version"]
    assert check.status == report.FAIL
    names = [files.read_world_manifest(root)["world_id"] for root in (dev, train)]
    assert check.findings == (
        f"{names[0]}: fcl-world-1.1", f"{names[1]}: {'fcl-world-1.1' if both else now}",
    )  # fmt: skip


def test_examples_are_put_together_only_among_themselves(pair, tmp_path, counter):  # noqa: F811
    examples = [tmp_path / "f1", tmp_path / "f2"]
    for root, write in zip(examples, (write_ex_f1, write_ex_f2), strict=True):
        write(root)
    assert _named(splits.audit_splits(examples, counter))["generator-version"].status == "PASS"
    check = _named(splits.audit_splits([*examples, pair[1]], counter))["generator-version"]
    assert check.status == report.FAIL and len(check.findings) == 3


def test_every_world_is_told_when_the_versions_differ():
    """어긋난 세계가 스물 뒤에 있어도 적힌다."""
    from fcl.bench.data.writer import GENERATOR_VERSION

    manifests = [
        {"world_id": f"w{n}", "generator_version": GENERATOR_VERSION if n < 24 else "other"}
        for n in range(25)
    ]
    assert splits.check_versions(manifests[:24]).status == report.PASS
    check = splits.check_versions(manifests)
    assert check.status == report.FAIL and "w24: other" in check.findings
    assert check.value["versions"] == {GENERATOR_VERSION: 24, "other": 1}


def test_a_dev_world_passed_off_as_a_train_world(pair, tmp_path, counter):  # noqa: F811
    """같은 세계가 두 분할에 있으면 이름, 세계의 구조, seed, F3이 모두 걸린다."""
    root = tmp_path / "copy"
    shutil.copytree(pair[0], root)
    rehash(root, split="train")
    checks = _named(splits.audit_splits([*pair, root], counter))
    failed_checks = {name for name, check in checks.items() if check.status == report.FAIL}
    assert failed_checks == {"seeds", "F3-in-train", "L5", "L10"}


def test_a_name_in_two_splits(counter):  # noqa: F811
    names = {"train": ["Kulknie", "Swem"], "dev": ["kulknie", "Doam"]}
    checks = _named(splits.check_split_names(names, counter))
    assert checks["L5"].findings == ("kulknie is in train and dev",)
    assert checks["L5"].status == report.FAIL
    assert checks["L5-first-token"].status == report.REPORT


def _with_templates(split: str, **changed):
    whole = bank(split)
    groups = {
        kind: {**getattr(whole, kind), "planted": templates} for kind, templates in changed.items()
    }
    return dataclasses.replace(whole, **groups)


def test_a_question_template_copied_from_the_stream():
    healthy = splits.check_banks({"train": bank("train"), "dev": bank("dev")})
    assert healthy.status == report.PASS
    copied = bank("train").statements["CELL"][0]
    checked = splits.check_banks(
        {"train": bank("train"), "dev": _with_templates("dev", questions=(copied,))}
    )
    assert checked.status == report.FAIL and checked.value["violations"] > 0


def test_a_statement_template_of_two_splits():
    """slot의 이름이 달라도 정규화하면 같은 틀이다."""
    template = "Nobody in this hall forgets that {person} once carried it alone."
    renamed = template.replace("{person}", "{thing}")
    checked = splits.check_banks(
        {
            "train": _with_templates("train", statements=(template,)),
            "dev": _with_templates("dev", statements=(renamed,)),
        }
    )
    assert checked.findings == (f"train and dev share {template!r}",)


def _hall(name: str, outcomes: tuple[str, str]) -> dict:
    return {
        "context": name, "family": "F1", "place": name, "schema": name,
        "table": [
            {"role": role, "verb": "blenk", "outcome": outcome, "hidden": False}
            for role, outcome in zip(("keeper", "courier"), outcomes, strict=True)
        ],
    }  # fmt: skip


def test_two_worlds_of_one_structure():
    """세계는 context 모양의 목록으로 견준다. context 하나가 같은 것은 비율로만 낸다."""
    same, differ = ("glowed", "glowed"), ("sank", "rang")
    first = [_hall("Vell", same), _hall("Doam", differ)]
    renamed = [_hall("Swem", ("froze", "split")), _hall("Nern", ("hummed", "hummed"))]
    checks = _named(splits.check_structures({"train": [first], "dev": [renamed]}))
    assert checks["L10"].status == report.FAIL and checks["L10"].value["violations"] == 1

    checks = _named(splits.check_structures({"train": [first], "dev": [[_hall("Swem", same)]]}))
    assert checks["L10"].status == report.PASS
    assert checks["L10-context-overlap"].status == report.REPORT
    assert checks["L10-context-overlap"].value == {"train in dev": 0.5, "dev in train": 1.0}


# --- 보고할 값(기준 7) ------------------------------------------------------------------


def test_the_reported_values(worlds, counter):  # noqa: F811
    checks = found(next(iter(worlds.values())).path, counter)
    names = ("new-name-rule", "session-start-as-switch", "label-distribution", "piece-lengths",
             "evidence-density")  # fmt: skip
    assert {checks[name].status for name in names} == {report.REPORT}
    for units in checks["label-distribution"].value.values():
        for shares in units.values():
            assert sum(shares.values()) == pytest.approx(1, abs=0.001)
    density = checks["evidence-density"].value
    assert set(density) == set(files.CELLS)
    assert all(0 < cell["needed"] < cell["statements"] for cell in density.values())


def test_the_two_baselines_of_an_example(tmp_path):
    """ex-f1의 관측 조각에서 손으로 센다.

    장소는 Vell과 Ormic 둘뿐이므로 form이라고 맞히는 조각은 두 이름이 처음 나오는 둘이다.
    """
    write_ex_f1(tmp_path / "ex-f1")
    world = load_world(tmp_path / "ex-f1")
    stream = world.streams["obs"]
    first_seen, right = set(), 0
    for piece, label in zip(stream.pieces, stream.labels, strict=True):
        new = {n for n in world.names["place"] if n in piece.text} - first_seen
        first_seen |= new
        right += label["context_case"] == ("form" if new else "accommodate")
    rule = new_name_rule(world)["obs"]
    assert rule["context_case"] == pytest.approx(right / len(stream.pieces), abs=0.0001)
    starts = [
        (piece.seq == 1, label["boundary"])
        for piece, label in zip(stream.pieces, stream.labels, strict=True)
    ][1:]
    told = session_starts(world)["obs"]
    assert told["starts"] == sum(start for start, _ in starts)
    assert told["switches"] == sum(kind in ("switch", "return") for _, kind in starts)


def test_a_readable_label_is_a_warning(worlds):  # noqa: F811
    """0.8을 넘으면 경고다(실패가 아니다)."""
    rules = [new_name_rule(load_world(folder.path)) for folder in worlds.values()]
    for rule in rules:
        for told in rule.values():
            high = max(told["schema_case"], told["context_case"])
            assert told["warning"] is (high >= 0.8)


# --- 예시 세계(기준 8) ------------------------------------------------------------------


@pytest.mark.parametrize(("write", "shares"), [(write_ex_f1, True), (write_ex_f2, False)])
def test_a_hand_made_example(tmp_path, counter, write, shares):  # noqa: F811
    """`shares`: 질문과 본문에 함께 있는 네 낱말이 있는가. 있어도 예시는 판정하지 않는다."""
    root = tmp_path / "example"
    write(root)
    audit = audit_world(root, counter)
    checks = {check.name: check for check in audit.checks}
    assert audit.about()["world"]["example"] is True
    assert checks["L4"].status == report.REPORT and (checks["L4"].value > 0) is shares
    for name in ("item-basis-file", "needs", "valid-cells", "gold-by-cell", "gold-from-needs",
                 "nearest", "unanchored-ask-back", "L12", "oracle-min"):  # fmt: skip
        assert checks[name].status == report.NOT_RUN
        assert ITEM_BASIS_FILE in checks[name].reason
    for name in ("contract", "V0-36"):
        assert checks[name].status == report.PASS
    # 두 예시에는 철자가 가까운 두 사람이 없다. 견준 쌍이 없으므로 통과가 아니고, 종료 코드에도 들지 않는다
    assert checks["near-names"].status == report.NOT_RUN and not checks["near-names"].required
    for name in (
        "L3", "new-name-rule", "label-distribution", "question-color", "form-hold", "form-share",
        "piece-hold-cues", "color-option-balance",
    ):  # fmt: skip
        assert checks[name].status == report.REPORT
    assert {cell["form_share"] is None for cell in audit.known_limits["cells"].values()} == {True}


def test_a_generated_world_without_the_basis_file(copy, counter):  # noqa: F811
    """이름을 예시처럼 바꿔도 생성한 세계다. 가르는 것은 생성기 판이다."""
    (copy / ITEM_BASIS_FILE).unlink()
    rehash(copy)
    assert failed(found(copy, counter)) == {"item-basis-file"}
    renamed = copy.with_name("ex-f1")
    copy.rename(renamed)
    world = files.read_world(renamed / files.WORLD_FILE)
    files.write_world(renamed / files.WORLD_FILE, {**world, "world_id": "ex-f1"})
    items = _lines(renamed / files.ITEMS_FILE)
    _write_lines(renamed / files.ITEMS_FILE, [{**item, "world_id": "ex-f1"} for item in items])
    rehash(renamed, world_id="ex-f1")
    checks = found(renamed, counter)
    assert checks["contract"].status == report.PASS
    assert failed(checks) == {"item-basis-file"}
    assert checks["L4"].status == report.PASS


def test_a_basis_file_that_cannot_be_read(copy, counter):  # noqa: F811
    path = copy / ITEM_BASIS_FILE
    path.write_bytes(path.read_bytes()[:-20])
    rehash(copy)
    checks = found(copy, counter)
    assert failed(checks) == {"item-basis-file"}
    assert checks["needs"].status == report.NOT_RUN


# --- sealed 세계 ----------------------------------------------------------------------


def as_sealed(root: Path, digest: str) -> None:
    """dev 세계의 사본을 그 봉인의 첫 세계라고 적는다."""
    seal = {"manifest_sha256": digest, "index": 0}
    rehash(root, split="sealed", seal=seal, seed=derive_sealed_seed(digest, 0))


def test_a_sealed_world_is_opened_with_its_seal_only(
    copy, tmp_path, counter, tokenizer, capsys  # noqa: F811
):
    path, digest = _seal(tmp_path)
    as_sealed(copy, digest)
    args = ["world", "--world", str(copy), "--tokenizer", tokenizer, "--out"]
    out = tmp_path / "a.json"
    assert command.main([*args, str(out)]) == report.EXIT_REFUSED
    with pytest.raises(SystemExit) as stopped:
        command.main([*args, str(out), "--seal-file", str(path)])
    assert stopped.value.code == 2
    assert not out.exists()
    with pytest.raises(SealError):
        audit_world(copy, counter)
    with pytest.raises(SealError):
        splits.audit_splits([copy], counter)
    checks = found(copy, counter, seal=verify_seal(path, digest))
    assert checks["contract"].status == report.PASS
    capsys.readouterr()


def test_the_seal_of_another_cohort_does_not_open_a_world(copy, tmp_path, counter):  # noqa: F811
    _, digest = _seal(tmp_path)
    (tmp_path / "other").mkdir()
    path, other = _seal(tmp_path / "other", {"purpose": "another test seal"})
    as_sealed(copy, digest)
    with pytest.raises(SealError):
        audit_world(copy, counter, seal=verify_seal(path, other))
