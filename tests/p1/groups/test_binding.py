"""정의, 등록표, run manifest가 맞는가. run 폴더가 시험대의 arm, 빈 자리, 정의된 arm 가운데 무엇인가.

base, hope-nosleep, mel-full의 run을 실제 runtime과 backend의 무작위 초기화 소형 CPU 모델로 만든다.
「정의된 arm」의 기록 검사에는 hope-nosleep의 run 사본에 arm 줄과 설정의 hash를 넣는다.
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fcl.bench.arms.adapter import TransformerAdapter
from fcl.contracts import registry
from fcl.contracts.adapter import GroupAdapter, arm_manifest_sha256
from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import (
    ARM_NOT_AVAILABLE,
    BAD_REQUEST,
    GROUP_NOT_AVAILABLE,
    LEDGER_MISMATCH,
)
from fcl.model.contracts.arms import DEFINITION_SHA256, DEFINITIONS
from fcl.model.contracts.records import RECORDS_FILE, encode_record
from fcl.model.groups.binding import (
    ADAPTER_PATHS,
    ARM_OF_GROUP,
    RunArm,
    check_not_placeholder,
    identify_run,
    missing,
    registry_state,
    render,
)
from fcl.model.groups import hope as hope_module
from fcl.model.groups.hope import HopeAdapter
from fcl.model.groups.melete import MeleteAdapter
from fcl.model.groups.placeholder import PlaceholderAdapter, marker_bytes, placeholder_manifest
from tests.contract.conformance import Harness, Subject, ask, assert_ended_ok, pieces
from tests.contract.test_adapter_conformance import TINY, tiny_dir  # noqa: F401
from tests.p0.runtime_doubles import tree, world_config
from tests.p1.contract.test_clocks import refused
from tests.p1.contract.test_judging import accepted
from tests.p1.contract.test_record_checks import R1, at, piece
from tests.p1.contract.test_record_checks import arm as arm_record
from tests.p1.contract.test_record_checks import lines as numbered

ROOT = Path(__file__).resolve().parents[3]
HOPE = "fcl.model.groups.hope:HopeAdapter"
MELETE = "fcl.model.groups.melete:MeleteAdapter"
OTHER = "0" * 64


# --- 등록표 --------------------------------------------------------------------------------


def tables(hope=True, melete=True) -> dict:
    """손으로 적은 표 셋. 참인 군이 열려 있다."""
    adapters = {"transformer": "fcl.bench.arms.adapter:TransformerAdapter"}
    planned = {}
    if hope:
        adapters["hope"] = HOPE
    else:
        planned["hope"] = "P1"
    if melete:
        adapters["melete"] = MELETE
    else:
        planned["melete"] = "P1"
    arms = {
        "transformer": {"base": None, "ctx-full": None, "rag": "P0-2"},
        "hope": {"hope": "P1", "hope-nosleep": None if hope else "P1"},
        "melete": {"mel-full": None if melete else "P1", "mel-nosleep": "P1"},
    }
    return {"adapters": adapters, "arms": arms, "planned": planned}


def test_the_registry_is_hope_only_now():
    assert accepted(registry_state) == "hope-only"
    assert accepted(registry_state, **tables(melete=False)) == "hope-only"
    assert accepted(registry_state, **tables(hope=False, melete=False)) == "closed"


def test_only_hope_can_be_open_without_melete():
    assert accepted(registry_state, **tables(hope=True, melete=False)) == "hope-only"
    with refused(LEDGER_MISMATCH, "hope", "melete"):
        registry_state(**tables(hope=False, melete=True))


def test_the_registry_with_the_two_groups_is_open():
    assert accepted(registry_state, **tables()) == "open"


def test_opening_the_sleep_arm_instead_of_hope_nosleep_is_refused():
    given = tables()
    given["arms"]["hope"] = {"hope": None, "hope-nosleep": "P1"}
    with refused(LEDGER_MISMATCH, "hope"):
        registry_state(**given)


def _changed(table, *path, value, **opened) -> dict:
    given = tables(**opened)
    *way, last = path
    target = given[table]
    for step in way:
        target = target[step]
    if value is None and table != "arms":
        del target[last]
    else:
        target[last] = value
    return given


SHUT = {"hope": False, "melete": False}
MIXED = {
    "only the adapter": (_changed("arms", "hope", "hope-nosleep", value="P1"), "hope"),
    "only the arm": (_changed("adapters", "melete", value=None), "melete"),
    "only the arm, still planned": (
        _changed("arms", "melete", "mel-full", value=None, **SHUT), "melete",
    ),
    "only melete": (tables(hope=False), "hope", "melete"),
    "another class": (_changed("adapters", "melete", value=HOPE), "melete"),
    "another class of hope": (_changed("adapters", "hope", value=HOPE + "2"), "hope"),
    "still planned": (_changed("planned", "hope", value="P1"), "hope"),
    "closed but not planned": (_changed("planned", "hope", value=None, **SHUT), "hope"),
    "another arm is open too": (
        _changed("arms", "melete", "mel-nosleep", value=None), "melete",
    ),
    "another arm is open alone": (
        _changed("arms", "hope", "hope", value=None, **SHUT), "hope",
    ),
    "the group has no arms": (
        {**tables(**SHUT), "arms": {"melete": {"mel-full": "P1"}}}, "hope",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", MIXED)
def test_a_registry_that_is_half_open_is_refused(name):
    given, *words = MIXED[name]
    with refused(LEDGER_MISMATCH, *words):
        registry_state(**given)


def test_a_closed_group_cannot_have_an_adapter_entry_with_none():
    given = tables(**SHUT)
    given["adapters"]["hope"] = None
    with refused(LEDGER_MISMATCH, "hope"):
        registry_state(**given)


def test_a_closed_group_requires_the_same_planned_phase_as_its_arm():
    given = _changed("planned", "melete", value="P2", **SHUT)
    with refused(LEDGER_MISMATCH, "melete"):
        registry_state(**given)


def test_the_paths_lead_to_the_two_adapters():
    assert ADAPTER_PATHS == {"hope": HOPE, "melete": MELETE}
    assert ARM_OF_GROUP == {"hope": "hope-nosleep", "melete": "mel-full"}
    assert registry.group_adapter_path("hope") == HOPE
    assert registry.load_group_adapter("hope") is HopeAdapter
    table = {**registry.GROUP_ADAPTERS, "melete": MELETE}
    assert registry.load_group_adapter("melete", table) is MeleteAdapter


def test_the_hope_adapter_has_no_placeholder():
    assert issubclass(HopeAdapter, GroupAdapter) and not issubclass(HopeAdapter, PlaceholderAdapter)
    imports = ast.walk(ast.parse(Path(hope_module.__file__).read_bytes()))
    for node in imports:
        if isinstance(node, ast.ImportFrom):
            assert "placeholder" not in (node.module or "")
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            assert all("placeholder" not in alias.name.lower() for alias in node.names)


# --- 정의 ----------------------------------------------------------------------------------


def test_the_definitions_are_in_the_registry():
    names = [(arm.group, arm.name) for arm in DEFINITIONS]
    assert names == [
        ("transformer", "base"), ("transformer", "ctx-full"), ("hope", "hope"),
        ("hope", "hope-nosleep"), ("melete", "mel-full"),
    ]  # fmt: skip
    for group, arm in names:
        assert arm in registry.ARMS[group]


def test_what_the_melete_placeholder_does_not_have():
    assert missing("mel-full") == (
        "fast_branch", "writes", "judge", "rollback", "store", "sleep", "ask_back",
    )  # fmt: skip


@pytest.mark.parametrize("arm", ["base", "ctx-full", "hope", "hope-nosleep", "no-such-arm"])
def test_an_arm_that_is_no_placeholder_misses_nothing(arm):
    with refused(BAD_REQUEST, "arm"):
        missing(arm)


def test_an_arm_without_a_definition():
    with refused(ARM_NOT_AVAILABLE, "mel-nosleep"):
        missing("mel-nosleep")


# --- 실제로 돈 run ---------------------------------------------------------------------------

SUBJECTS = {
    "base": (TransformerAdapter, "transformer"),
    "hope-nosleep": (HopeAdapter, "hope"),
    "mel-full": (MeleteAdapter, "melete"),
}


@pytest.fixture(scope="module")
def runs(tiny_dir, tmp_path_factory):  # noqa: F811
    """arm → 끝난 run의 폴더. 등록표는 도는 동안만 바꾼다."""
    found = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(registry.ARMS["melete"], "mel-full", None)
        for arm, (adapter, group) in SUBJECTS.items():
            root = tmp_path_factory.mktemp(f"binding-{arm}")
            subject = Subject(adapter, arm, str(tiny_dir), TINY, group=group)
            config = world_config(1, model_dir=str(tiny_dir))
            with Harness(subject, root, config).session() as client:
                client.ok("experience_add", pieces(1))
                client.ok("end_feed")
                ask(client, "a", "gen")
                client.ok("shutdown")
            assert_ended_ok(root)
            found[arm] = root / "runs/r1"
    return found


@pytest.fixture
def copy_of(runs, tmp_path):
    """그 arm의 run의, 고칠 수 있는 사본."""

    def copy(arm) -> Path:
        run = tmp_path / arm
        shutil.copytree(runs[arm], run)
        for path in (run, *run.rglob("*")):
            path.chmod(path.stat().st_mode | 0o200)
        return run

    return copy


def edit(path: Path, *way, value) -> None:
    """JSON 파일의 칸 하나를 바꾼다."""
    record = target = json.loads(path.read_bytes())
    *way, last = way
    for step in way:
        target = target[step]
    assert target[last] != value
    target[last] = value
    path.write_bytes(json_bytes(record) + b"\n")


def reseal(run: Path, *way, value) -> None:
    edit(run / "manifest.json", "execution", *way, value=value)


@pytest.mark.parametrize(
    ("arm", "group", "kind"),
    [("base", "transformer", "bench"), ("mel-full", "melete", "placeholder")],
)  # fmt: skip
def test_a_run_says_what_it_is(arm, group, kind, runs):
    before = tree(runs[arm])
    found = accepted(identify_run, runs[arm])
    sealed = json.loads((runs[arm] / "manifest.json").read_bytes())["execution"]
    assert found == RunArm(
        run_id="r1", group=group, arm=arm, kind=kind, definition_sha256=DEFINITION_SHA256[arm],
        arm_manifest_sha256=sealed["arm_manifest_sha256"],
    )  # fmt: skip
    assert tree(runs[arm]) == before


def test_the_hope_nosleep_run_needs_model_records(runs, copy_of):
    folder = runs["hope-nosleep"]
    assert not (folder / MARKER).exists()
    assert (folder / RECORDS_FILE).is_file()
    sealed = json.loads((folder / MANIFEST).read_bytes())["execution"]
    assert accepted(identify_run, folder) == RunArm(
        run_id="r1", group="hope", arm="hope-nosleep", kind="defined",
        definition_sha256=DEFINITION_SHA256["hope-nosleep"],
        arm_manifest_sha256=sealed["arm_manifest_sha256"],
    )  # fmt: skip

    run = copy_of("hope-nosleep")
    (run / RECORDS_FILE).unlink()
    with refused(LEDGER_MISMATCH, "neither", "hope"):
        identify_run(run)


# 이름 → (고칠 run, 고치는 일, 오류의 글에 있을 낱말)
MARKER, MANIFEST = "placeholder.json", "manifest.json"
WRONG = {
    "no marker of melete": ("mel-full", lambda run: (run / MARKER).unlink(), "neither", "melete"),
    "arm of the marker": (
        "mel-full", lambda run: edit(run / MARKER, "arm", value="hope-nosleep"), MARKER,
    ),
    "definition of the marker": (
        "mel-full", lambda run: edit(run / MARKER, "planned_definition_sha256", value=OTHER), MARKER,
    ),
    "end of the marker": (
        "mel-full", lambda run: (run / MARKER).write_bytes((run / MARKER).read_bytes()[:-1]), MARKER,
    ),
    "the marker is a folder": (
        "mel-full", lambda run: ((run / MARKER).unlink(), (run / MARKER).mkdir()), MARKER,
    ),
    "settings of a placeholder": (
        "mel-full", lambda run: reseal(run, "arm_manifest_sha256", value=OTHER), "arm_manifest_sha256",
    ),
    "settings of base": (
        "base", lambda run: reseal(run, "arm_manifest_sha256", value=OTHER), "arm_manifest_sha256",
    ),
    "base as ctx-full": (
        "base", lambda run: reseal(run, "arm", value="ctx-full"), "arm_manifest_sha256",
    ),
    "mel-full of transformer": (
        "mel-full", lambda run: reseal(run, "group", value="transformer"), "group", "mel-full",
    ),
    "base of hope": ("base", lambda run: reseal(run, "group", value="hope"), "group", "base"),
    "an arm without a definition": (
        "mel-full", lambda run: reseal(run, "arm", value="mel-nosleep"), "mel-nosleep",
    ),
    "records in a run of base": (
        "base", lambda run: records_of(run, numbered(arm_record("hope"))), "model_records.jsonl",
    ),
    "records in a run of a placeholder": (
        "mel-full", lambda run: records_of(run, numbered(arm_record("hope"))), "both",
    ),
}  # fmt: skip


def records_of(run: Path, records) -> None:
    (run / "model_records.jsonl").write_bytes(b"".join(json_bytes(r) + b"\n" for r in records))


@pytest.mark.parametrize("name", WRONG)
def test_a_run_that_does_not_agree_is_refused(name, copy_of):
    arm, change, *words = WRONG[name]
    run = copy_of(arm)
    accepted(identify_run, run)
    change(run)
    with refused(LEDGER_MISMATCH, "r1", *words):
        identify_run(run)
    with refused(LEDGER_MISMATCH, "r1", *words):
        check_not_placeholder(run)


def test_a_run_without_a_world_is_not_read(copy_of):
    run = copy_of("base")
    edit(run / MANIFEST, "data", "world_sha256", value=None)
    with refused(BAD_REQUEST):
        identify_run(run)


# --- 정의된 arm의 run ------------------------------------------------------------------------


@pytest.fixture
def defined(copy_of):
    """hope-nosleep의 사본에 arm 줄을 넣는다."""
    run = copy_of("hope-nosleep")
    records = numbered(arm_record("hope-nosleep"))
    (run / "model_records.jsonl").write_bytes(b"".join(map(encode_record, records)))
    reseal(run, "arm_manifest_sha256", value=arm_manifest_sha256(records[0]["manifest"]))
    return run


def test_a_run_with_the_records_of_a_defined_arm(defined):
    digest = arm_manifest_sha256(arm_record("hope-nosleep")["manifest"])
    expected = RunArm("r1", "hope", "hope-nosleep", "defined", DEFINITION_SHA256["hope-nosleep"], digest)
    assert accepted(identify_run, defined) == expected
    assert accepted(check_not_placeholder, defined) == expected


def test_the_definition_in_the_arm_record_is_compared(defined):
    """run manifest의 hash는 고친 줄의 것이다: 정의의 hash를 견주는 것만 이것을 안다."""
    record = numbered(arm_record("hope-nosleep"))
    record[0]["manifest"]["definition_sha256"] = DEFINITION_SHA256["mel-full"]
    records_of(defined, record)
    reseal(defined, "arm_manifest_sha256", value=arm_manifest_sha256(record[0]["manifest"]))
    with refused(LEDGER_MISMATCH, "definition_sha256"):
        identify_run(defined)


def test_the_settings_in_the_arm_record_are_compared(defined):
    record = numbered(arm_record("hope-nosleep"))
    record[0]["manifest"]["k_w"] = 3
    records_of(defined, record)
    with refused(LEDGER_MISMATCH, "arm_manifest_sha256"):
        identify_run(defined)


def test_the_group_of_a_defined_run_is_compared(defined):
    reseal(defined, "group", value="melete")
    with refused(LEDGER_MISMATCH, "group", "hope"):
        identify_run(defined)


def test_the_arm_of_a_defined_run_is_compared(defined):
    """군과 arm을 함께 바꾸면 정의와는 맞고 기록과는 맞지 않는다."""
    reseal(defined, "group", value="melete")
    reseal(defined, "arm", value="mel-full")
    with refused(LEDGER_MISMATCH, "model_records.jsonl", "mel-full"):
        identify_run(defined)


def test_a_marker_and_records_do_not_come_together(defined):
    (defined / MARKER).write_bytes(marker_bytes("melete", "mel-full"))
    with refused(LEDGER_MISMATCH, "both"):
        identify_run(defined)


def test_records_that_are_not_those_of_a_run(defined):
    first = arm_record("hope-nosleep")
    for records in ([], numbered(piece("o01", R1, at(1, 0, 0), 1.0)), numbered(first, first)):
        records_of(defined, records)
        with refused(LEDGER_MISMATCH, "arm record"):
            identify_run(defined)
    (defined / "model_records.jsonl").write_bytes(encode_record(numbered(first)[0])[:-1])
    with refused(LEDGER_MISMATCH, "newline"):
        identify_run(defined)


# --- 빈 자리의 거부 --------------------------------------------------------------------------


def test_a_run_of_base_is_not_a_placeholder(runs):
    assert accepted(check_not_placeholder, runs["base"]) == identify_run(runs["base"])


def test_a_placeholder_is_not_a_result(runs):
    with refused(GROUP_NOT_AVAILABLE, "melete", "placeholder"):
        check_not_placeholder(runs["mel-full"])


def test_an_arm_without_a_placeholder_is_refused_even_with_a_matching_marker(copy_of):
    group, arm = "hope", "hope-nosleep"
    run = copy_of(arm)
    path = run / RECORDS_FILE
    recorded = path.read_bytes()
    path.unlink()
    (run / MARKER).write_bytes(marker_bytes(group, arm))
    reseal(run, "arm_manifest_sha256", value=arm_manifest_sha256(placeholder_manifest(group, arm)))
    with refused(LEDGER_MISMATCH, MARKER, arm):
        identify_run(run)

    path.write_bytes(recorded)
    with refused(LEDGER_MISMATCH, "both", MARKER, RECORDS_FILE):
        identify_run(run)


# --- 평문 -----------------------------------------------------------------------------------


def _block(text, head) -> str:
    [found] = [part for part in text.split("\n\n") if part.startswith(head)]
    return found


def test_the_plain_text():
    text = render()
    assert "지금 등록표는 HOPE 군의 hope-nosleep을 열었다. hope와 Melete 군은 P1부터다." in text
    assert "등록표는 열려 있다" not in text and "등록표는 닫혀 있다" not in text
    missed = {
        "mel-full": "fast_branch, writes, judge, rollback, store, sleep, ask_back",
    }
    rows = [("base", "transformer"), ("ctx-full", "transformer"), ("hope", "hope"),
            ("hope-nosleep", "hope"), ("mel-full", "melete")]  # fmt: skip
    assert "arm 5개." in text and "\n6. " not in text
    for number, (arm, group) in enumerate(rows, 1):
        block = _block(text, f"{number}. {arm}\n")
        assert f"군: {group}\n" in block
        if arm in missed:
            assert "등록표: P1부터\n" in block
            assert "planned_definition_sha256" in block and " definition_sha256" in block
            assert f"빈 자리에 아직 없는 것: {missed[arm]}" in block
        elif arm == "hope":
            assert "등록표: P1부터\n" in block
            assert "planned_definition_sha256" not in block
            assert "model_records.jsonl의 arm 줄" in block and " definition_sha256" in block
            assert "빈 자리에 아직 없는 것" not in block
        elif arm == "hope-nosleep":
            assert "등록표: 지금 쓸 수 있다\n" in block
            assert "planned_definition_sha256" not in block
            assert "model_records.jsonl의 arm 줄" in block and " definition_sha256" in block
            assert "빈 자리에 아직 없는 것" not in block
        else:
            assert "등록표: 지금 쓸 수 있다\n" in block
            assert "없다" in block and "arm의 이름" in block
            assert "빈 자리에 아직 없는 것" not in block
    opening = _block(text, "등록표를 바꿀 것")
    for words in (
        f'"hope": "{HOPE}"',
        '"hope-nosleep": None',
        "PLANNED_GROUPS",
        "Melete 군은 P1에 예정되어",
    ):
        assert words in opening
    assert '"hope": None' not in opening
    assert f'"melete": "{MELETE}"' not in opening
    assert '"mel-full": None' not in opening
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "|" not in text and "<" not in text


def test_the_plain_text_tells_an_open_registry(monkeypatch):
    monkeypatch.setitem(registry.GROUP_ADAPTERS, "melete", MELETE)
    monkeypatch.setitem(registry.ARMS["melete"], "mel-full", None)
    monkeypatch.delitem(registry.PLANNED_GROUPS, "melete")
    text = render()
    assert "등록표는 열려 있다" in text and "등록표는 닫혀 있다" not in text
    for row in ("1. base\n", "2. ctx-full\n", "4. hope-nosleep\n"):
        assert "P1부터" not in _block(text, row)
    assert "P1부터" in _block(text, "3. hope\n")
    assert "P1부터" not in _block(text, "5. mel-full\n")
    hope_nosleep = _block(text, "4. hope-nosleep\n")
    assert "등록표: 지금 쓸 수 있다" in hope_nosleep
    assert "placeholder.json" not in hope_nosleep
    assert "planned_definition_sha256" not in hope_nosleep


def test_the_command_prints_the_same_text_without_heavy_libraries():
    heavy = "print([n for n in ('torch', 'transformers', 'numpy') if n in sys.modules])"
    module = "fcl.model.groups.binding"
    run = f"import runpy, sys; runpy.run_module('{module}', run_name='__main__'); {heavy}"
    done = [
        subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, check=True).stdout
        for args in (
            ["-m", module],
            ["-c", run],
            ["-c", f"import sys, {module}; {heavy}"],
        )
    ]
    assert done[0].decode("utf-8") == render()
    assert done[1].decode("utf-8") == render() + "[]\n"
    assert done[2] == b"[]\n"
