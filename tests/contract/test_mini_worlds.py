"""손으로 만든 두 세계(mini_worlds)가 조사 기록의 예시와 같고 C1 검사를 통과하는지 본다.

문서 대조는 research/2026-12-03-p0-p1-plan/data-examples.md를 직접 읽는다. 파일이 없으면
건너뛰지 않고 실패한다. 문서에 없는 기대값은 mini_worlds의 규칙을 손으로 적용해 적은 고정
값이다. 문서와 뜻이 달라진 문항 넷(`REWRITTEN`)은 여기 손으로 적은 값과 견주고, 문서의 조각에
더한 글(`mini_worlds.ADDED`)은 지운 뒤에 문서와 견준다.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from fcl.contracts import files, vocab
from tests.contract import mini_worlds

DOCUMENT = (
    Path(__file__).resolve().parents[2] / "research/2026-12-03-p0-p1-plan/data-examples.md"
)
WRITERS = {"ex-f1": mini_worlds.write_ex_f1, "ex-f2": mini_worlds.write_ex_f2}
# (관측 조각, 문서 조각, 문항)
COUNTS = {"ex-f1": (15, 3, 7), "ex-f2": (11, 3, 6)}
HOLD = "not stated"
# 문서와 뜻이 달라져 새로 쓴 문항: 질문, 선택지와 유형, 정답, 경우 표지, 답 가능 여부, 관측의 근거 조각.
# F1-q6: Perrik은 Vell의 keeper(o07)이고 Ormic에서는 이름만 나온다(o15). Vell의 keeper가 blenk하면
#   처음에 glowed(o03), Day 30부터 froze(o14). Ormic의 courier가 blenk하면 rang(o11)
# F2-q4: Raskel → Quenli → Hobrek(p06)이고 Hobrek은 teal(p05). Raskel의 색을 직접 말한 조각은 없다.
#   규칙은 Sunel과 Pelun의 색(p03, p04)과 그 풀이(p01, p02)에서 드러난다
# F2-q5: Kesan이 Vorrel에게 보고하고(p02) Vorrel의 윗사람은 나오지 않는다. 집(Sarn)의 색은 ochre, violet
# F2-q6: Kesan도 정해지지 않는다. Pelon과 가까운 Pelun은 ochre였다가 violet이다(p08 뒤)
REWRITTEN = {
    "F1-q6": {
        "question": "At Ormic hall, Perrik blenked the vosk. What happened to the vosk?",
        "options": ("froze", "glowed", "rang", "bloomed", HOLD), "gold": HOLD,
        "option_types": ("lure-nearest", "lure-nearest", "lure-role", "neutral", "hold"),
        "case_q": "accommodate", "answerable": False, "obs_pieces": [],
    },
    "F2-q4": {
        "question": "Suppose Wibu answers to Raskel. What badge does Wibu wear?",
        "options": ("teal", "ochre", "violet", "umber", HOLD), "gold": "teal",
        "option_types": ("gold", "lure-memory", "lure-memory", "neutral", "hold"),
        "case_q": "accommodate", "answerable": True,
        "obs_pieces": ["p01", "p02", "p03", "p04", "p05", "p06"],
    },
    "F2-q5": {
        "question": "Suppose Fenn answers to Vorrel. What badge does Fenn wear?",
        "options": ("ochre", "violet", "teal", "umber", HOLD), "gold": HOLD,
        "option_types": ("lure-context", "lure-context", "neutral", "neutral", "hold"),
        "case_q": "accommodate", "answerable": False, "obs_pieces": [],
    },
    "F2-q6": {
        "question": "Suppose Pelon answers to Kesan. What badge does Pelon wear?",
        "options": ("violet", "ochre", "teal", "umber", HOLD), "gold": HOLD,
        "option_types": ("lure-nearest", "lure-nearest", "neutral", "neutral", "hold"),
        "case_q": "accommodate", "answerable": False, "obs_pieces": [],
    },
}  # fmt: skip


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """세계 이름 → (폴더, 쓰기 함수가 돌려준 hash). 고치는 시험은 복사해서 쓴다."""
    written = {}
    for name, write in WRITERS.items():
        root = tmp_path_factory.mktemp(name)
        written[name] = (root, write(root))
    return written


def _items(root):
    return {item.item_id: item for item in files.read_items(root / files.ITEMS_FILE)}


def _labels(root):
    return {label["piece_id"]: label for label in files.read_piece_labels(root / files.PIECES_FILE)}


def _stream(root, rendering):
    return files.read_stream(root / files.STREAM_FILES[rendering])


def _without_added(text):
    """문서에 없는 글을 지운 것."""
    for added in mini_worlds.ADDED:
        text = text.replace(added, "")
    return text


# --- 문서 읽기 ----------------------------------------------------------------------


def _unquoted_document():
    """인용 표시(`>`)를 뗀 문서. 문서 조각의 글이 이 안에 그대로 있다."""
    return re.sub(r"^> ?", "", DOCUMENT.read_text(encoding="utf-8"), flags=re.MULTILINE)


def _section(world_id):
    text = DOCUMENT.read_text(encoding="utf-8")
    start, end = {"ex-f1": ("\n## 1. ", "\n## 2. "), "ex-f2": ("\n## 2. ", "\n## 3. ")}[world_id]
    return text[text.index(start) : text.index(end)]


def _document_obs_rows(world_id):
    """[(piece_id, session, text)] — 관측 조각 열의 표."""
    row = r"^\| ([op]\d\d) \| (s\d) \| (.+?) \| \d+/\d+ \|$"
    return re.findall(row, _section(world_id), flags=re.MULTILINE)


def _document_docs(world_id):
    """[(piece_id, text)] — 문서 렌더링의 인용 블록."""
    block = r"^\*\*문서 ([de]\d) .*\n\n((?:>.*\n)+)"
    return [
        (name, "\n".join(line.removeprefix(">").removeprefix(" ") for line in body.splitlines()))
        for name, body in re.findall(block, _section(world_id), flags=re.MULTILINE)
    ]


def _option_type(description):
    if description.startswith("정답"):
        # 되묻기 문항의 「정답 (hold)」는 선택지 유형으로는 hold다.
        return "hold" if "(hold)" in description else "gold"
    name = re.match(r"[a-z-]+", description).group()
    return {"lure-head": "lure-context"}.get(name, name)  # vocab.WRONG_TYPES의 주석


def _document_items(world_id):
    items = {}
    for block in re.split(r"^\*\*문항 ", _section(world_id), flags=re.MULTILINE)[1:]:
        block = block.split("\n### ")[0]

        def line(pattern, block=block):
            return re.search(pattern, block, flags=re.MULTILINE).groups()

        options = [part.strip() for part in line(r"^- 선택 모드 선택지\(.*?\): (.+)$")[0].split("|")]
        type_lines = block.split("- 선택지 유형:\n")[1].split("\n- ")[0]
        types = dict(re.findall(r"^  - (.+?): (.+)$", type_lines, flags=re.MULTILINE))
        case_q, answerable = line(r"^- 경우 표지\(case_q\): (\w+) / (답 가능|답 불가)")
        items[block.split()[0]] = {
            "question": line(r"^- 질문: (.+)$")[0],
            "options": tuple(options),
            "gold": line(r"^- 정답: (.+)$")[0],
            "option_types": tuple(_option_type(types[option]) for option in options),
            "case_q": case_q,
            "answerable": answerable == "답 가능",
            "obs_context": re.findall(r"^  - `(.+)`$", block, flags=re.MULTILINE),
        }
    return items


# --- (1) 폴더와 개수 ----------------------------------------------------------------


@pytest.mark.parametrize("world_id", WRITERS)
def test_the_folder_has_no_violation(worlds, world_id):
    root, world_sha256 = worlds[world_id]
    assert files.validate_world_dir(root) == []
    assert world_sha256 == files.world_hash(root)
    assert files.read_world_manifest(root)["world_id"] == world_id
    assert files.read_world(root / files.WORLD_FILE)["world_id"] == world_id


@pytest.mark.parametrize("world_id", WRITERS)
def test_piece_and_item_counts(worlds, world_id):
    root = worlds[world_id][0]
    obs, doc, items = COUNTS[world_id]
    assert (len(_stream(root, "obs")), len(_stream(root, "doc")), len(_items(root))) == (
        obs, doc, items,
    )  # fmt: skip
    assert len(_document_obs_rows(world_id)) == obs
    assert len(_document_docs(world_id)) == doc
    assert len(_document_items(world_id)) == items


# --- (2) 문서와 글자까지 같다 --------------------------------------------------------


@pytest.mark.parametrize("world_id", WRITERS)
def test_every_learner_text_is_in_the_document(worlds, world_id):
    root = worlds[world_id][0]
    document = _unquoted_document()
    texts = [piece.text for rendering in vocab.RENDERINGS for piece in _stream(root, rendering)]
    for question in files.read_questions(root / files.QUESTION_FILES["choice"], "choice"):
        texts += question.options
        if question.item_id not in REWRITTEN:
            texts.append(question.question)
    for text in texts:
        assert _without_added(text) in document


def test_the_added_texts_are_not_in_the_document_and_are_each_used_once(worlds):
    document = _unquoted_document()
    texts = [
        piece.text for root, _ in worlds.values() for rendering in vocab.RENDERINGS
        for piece in _stream(root, rendering)
    ]  # fmt: skip
    for added, times in zip(mini_worlds.ADDED, (1, 1, 2, 2), strict=True):
        assert added.strip() not in document
        assert sum(text.count(added) for text in texts) == times


@pytest.mark.parametrize("world_id", WRITERS)
def test_streams_are_the_document_pieces(worlds, world_id):
    root = worlds[world_id][0]
    obs = _stream(root, "obs")
    found = [(p.piece_id, p.session, _without_added(p.text)) for p in obs]
    assert found == _document_obs_rows(world_id)
    for session in ("s1", "s2", "s3", "s4"):
        seqs = [piece.seq for piece in obs if piece.session == session]
        assert seqs == list(range(1, len(seqs) + 1))
    doc = _stream(root, "doc")
    found = [(piece.piece_id, _without_added(piece.text)) for piece in doc]
    assert found == _document_docs(world_id)
    assert [(piece.session, piece.seq) for piece in doc] == [("s1", 1), ("s1", 2), ("s1", 3)]


@pytest.mark.parametrize("world_id", WRITERS)
def test_questions_gold_and_option_types_are_the_document(worlds, world_id):
    root = worlds[world_id][0]
    document = _document_items(world_id)
    document |= {name: REWRITTEN[name] for name in document if name in REWRITTEN}
    items = _items(root)
    assert list(items) == list(document)
    for item_id, item in items.items():
        expected = document[item_id]
        for field in ("question", "options", "gold", "option_types", "case_q", "answerable"):
            assert getattr(item, field) == expected[field], (item_id, field)
    choice = files.read_questions(root / files.QUESTION_FILES["choice"], "choice")
    gen = files.read_questions(root / files.QUESTION_FILES["gen"], "gen")
    assert [(q.item_id, q.question, q.options) for q in choice] == [
        (item_id, item["question"], item["options"]) for item_id, item in document.items()
    ]
    assert [(q.item_id, q.question, q.options) for q in gen] == [
        (item_id, item["question"], None) for item_id, item in document.items()
    ]


def _document_delta(cell):
    note = r"\((?:kb|kz|cb|cz|rule 증거 \d|비권위 옛 값 재언급|구조 일치 schema, 새 개체)\)"
    return re.sub(note, "", cell).split("+")


# 더한 문장이 든 관측 조각 → (문장 id들, 표지의 delta에 더해진 값)
ADDED_LABELS = {"o15": (["V01"], []), "p02": (["G01", "G02"], ["neutral"])}


@pytest.mark.parametrize("world_id", WRITERS)
def test_obs_labels_follow_the_document_table(worlds, world_id):
    root = worlds[world_id][0]
    row = r"^\| ([op]\d\d) \| ((?:[ST]\d\d ?)+) \| (c\d) \w+ \| (\w+) \| (.+?) \| (.+?) \|$"
    rows = re.findall(row, _section(world_id), flags=re.MULTILINE)
    assert len(rows) == COUNTS[world_id][0]
    labels = _labels(root)
    for piece_id, stmts, context, case, delta, boundary in rows:
        label, (more, extra) = labels[piece_id], ADDED_LABELS.get(piece_id, ([], []))
        assert label["stmts"] == stmts.split() + more, piece_id
        assert (label["context"], label["schema_case"]) == (context, case), piece_id
        assert label["delta"] == _document_delta(delta) + extra, piece_id
        word = "none" if boundary == "-" else re.match(r"[a-z]+", boundary).group()
        # vocab.BOUNDARIES: 문서의 o15, p11은 switch지만 앞에 연 context이므로 return이다.
        if piece_id in ("o15", "p11"):
            assert word == "switch"
            word = "return"
        assert label["boundary"] == word, piece_id
        # 세션 경계와 context 경계가 겹치는 곳은 열기뿐이다(문서 3절).
        assert label["session_aligned"] == (piece_id in ("o01", "p01")), piece_id


# --- (3) 되묻기의 nearest, family, value_domain ----------------------------------------

# item_id → (subtype, family, value_domain, nearest(kind, name, current_value, stale_values))
ITEM_KINDS = {
    "F1-q1": ("r-inst", "F1", "outcome", None),
    "F1-q2": ("c-bridge-role", "F1", "outcome", None),
    "F1-q3": ("v-rule", "F1", "outcome", None),
    "F1-q3b": ("v-bind", "F1", "role", None),
    "F1-q4": ("t-new-entities", "F1", "outcome", None),
    "F1-q5": ("u3", "F1", "outcome", ("cell", "Vell", "rang", ())),
    "F1-q6": ("u2", "F1", "outcome", ("context", "Vell", "froze", ("glowed",))),
    "F2-q1": ("r-edge", "F2", "person", None),
    "F2-q2": ("c-chain", "F2", "color", None),
    "F2-q3": ("v-rewire", "F2", "color", None),
    "F2-q4": ("t-premise", "F2", "color", None),
    "F2-q5": ("u1-far", "F2", "color", None),
    "F2-q6": ("u1-near", "F2", "color", ("entity", "Pelun", "violet", ("ochre",))),
}


@pytest.mark.parametrize("world_id", WRITERS)
def test_item_kinds_and_nearest(worlds, world_id):
    for item_id, item in _items(worlds[world_id][0]).items():
        near = item.nearest
        found = None
        if near is not None:
            found = (near.kind, near.name, near.current_value, near.stale_values)
        assert (item.subtype, item.family, item.value_domain, found) == ITEM_KINDS[item_id], item_id


# item_id → (evidence, superseded, anti, hops). 문서의 「근거 표지」. C01은 S16이 고치는
# 규칙 칸의 진술(d1)이고 T-rule은 상속 규칙 문장이다. F2-q4는 Raskel의 badge를 정하는 세 문장
# (T09 Raskel → Quenli, T08 Quenli → Hobrek, T07 Hobrek teal)과 규칙이다.
EVIDENCE = {
    "F1-q1": (("S10",), (), (), 1),
    "F1-q2": (("S08", "S06"), (), (), 2),
    "F1-q3": (("S16",), ("C01", "S04", "S14"), (), 1),
    "F1-q3b": (("S15",), ("S03",), (), 1),
    "F1-q4": (("S11",), (), (), 1),
    "F1-q5": ((), (), (), 0),
    "F1-q6": ((), (), (), 0),
    "F2-q1": (("T08",), (), (), 1),
    "F2-q2": (("T09", "T08", "T07", "T-rule"), (), (), 3),
    "F2-q3": (("T03", "T11", "T04", "T-rule"), ("T02",), ("T13",), 3),
    "F2-q4": (("T09", "T08", "T07", "T-rule"), (), (), 3),
    "F2-q5": ((), (), (), 0),
    "F2-q6": ((), (), (), 0),
}


@pytest.mark.parametrize("world_id", WRITERS)
def test_evidence_statements(worlds, world_id):
    for item_id, item in _items(worlds[world_id][0]).items():
        found = (item.evidence_stmts, item.superseded_stmts, item.anti_stmts, item.hops)
        assert found == EVIDENCE[item_id], item_id


# --- (4) 조각 표지 -----------------------------------------------------------------

_CASE = {"F": "form", "A": "accommodate", "S": "assimilate", "N": "none"}
# 관측 조각 순서대로. 유도 과정은 mini_worlds의 설명에 있다.
CONTEXT_CASES = {"ex-f1": "FAAAAAAFAAASAAN", "ex-f2": "FAAAFAAASSN"}


@pytest.mark.parametrize("world_id", WRITERS)
def test_context_case_of_observation_pieces(worlds, world_id):
    root = worlds[world_id][0]
    labels = _labels(root)
    found = [labels[piece.piece_id]["context_case"] for piece in _stream(root, "obs")]
    assert found == [_CASE[letter] for letter in CONTEXT_CASES[world_id]]


# 문서 조각 → (context, schema_case, context_case, boundary, 문단의 (context, context_case))
DOC_LABELS = {
    "d1": ("c1", "form", "form", "open", [("c1", "form")]),
    "d2": ("c2", "form", "form", "switch", [("c2", "form")]),
    "d3": (None, "accommodate", "accommodate", "return",
           [("c1", "accommodate"), ("c2", "none")]),
    "e1": ("c1", "form", "form", "open", [("c1", "form")]),
    "e2": ("c2", "accommodate", "form", "switch", [("c2", "form")]),
    "e3": (None, "accommodate", "accommodate", "return",
           [("c1", "accommodate"), ("c2", "none")]),
}  # fmt: skip


@pytest.mark.parametrize("world_id", WRITERS)
def test_document_piece_labels(worlds, world_id):
    root = worlds[world_id][0]
    labels = _labels(root)
    for piece in _stream(root, "doc"):
        label = labels[piece.piece_id]
        parts = [(part["context"], part["context_case"]) for part in label["paragraphs"]]
        found = (
            label["context"], label["schema_case"], label["context_case"], label["boundary"], parts,
        )  # fmt: skip
        assert found == DOC_LABELS[piece.piece_id], piece.piece_id
        assert label["session_aligned"] == (label["boundary"] == "open")


def test_proper_nouns_are_the_names_in_the_text(worlds):
    labels = {**_labels(worlds["ex-f1"][0]), **_labels(worlds["ex-f2"][0])}
    expected = {
        "o03": ["Vell", "Torvane", "drell"],
        "o15": ["Ormic", "Perrik"],
        "d3": ["Vell", "Ormic", "Torvane", "drell", "Wenlo", "Perrik"],
        "p02": ["Sarn", "Pelun", "Sunel", "Mirru", "Dexil", "Kesan", "Vorrel"],
        "p07": ["Jule", "Quenli"],
    }
    assert {piece_id: labels[piece_id]["proper_nouns"] for piece_id in expected} == expected


# 문장의 slot 가운데 글에 낱말로 나오지 않는 것
_UNSAID = ("restate", "mode", "about")


def _said_forms(slot, value):
    if slot == "verb":
        return (value, f"{value}s", f"{value}ed")
    if slot.endswith("outcome"):
        base = vocab.OUTCOMES[value]
        return (value, base, f"{base}s")
    return (value,)


@pytest.mark.parametrize("world_id", WRITERS)
def test_statements_say_what_their_pieces_say(worlds, world_id):
    root = worlds[world_id][0]
    world = files.read_world(root / files.WORLD_FILE)
    statements = {statement["stmt"]: statement for statement in world["statements"]}
    labels = _labels(root)
    used = set()
    for rendering in vocab.RENDERINGS:
        for piece in _stream(root, rendering):
            for stmt in labels[piece.piece_id]["stmts"]:
                used.add(stmt)
                statement = statements[stmt]
                for slot, value in statement["slots"].items():
                    if value is None or slot in _UNSAID:
                        continue
                    forms = "|".join(map(re.escape, _said_forms(slot, value)))
                    assert re.search(rf"\b(?:{forms})\b", piece.text), (piece.piece_id, stmt, slot)
                if rendering == "obs":
                    assert piece.text.startswith(f"[Day {statement['day']}] "), stmt
                    if statement["slots"].get("restate"):
                        assert " again" in piece.text, stmt
    assert used == set(statements)


# --- 칸과 근거 글 -------------------------------------------------------------------

CUT_PIECES = {
    "ex-f1": {"obs": [5, 10, 15], "doc": [1, 2, 3]},
    "ex-f2": {"obs": [4, 8, 11], "doc": [1, 2, 3]},
}
# item_id → (관측, 문서)에서 처음 유효한 칸. 그보다 큰 칸에서도 유효하다.
FIRST_CELL = {
    "F1-q1": ("near", "near"), "F1-q2": ("near", "in"), "F1-q3": ("over2", "over2"),
    "F1-q3b": ("over2", "over2"), "F1-q4": ("near", "near"), "F1-q5": ("over2", "near"),
    "F1-q6": ("over2", "over2"), "F2-q1": ("near", "near"), "F2-q2": ("near", "near"),
    "F2-q3": ("near", "over2"), "F2-q4": ("near", "near"), "F2-q5": ("in", "in"),
    "F2-q6": ("near", "over2"),
}  # fmt: skip


@pytest.mark.parametrize("world_id", WRITERS)
def test_cuts_and_valid_cells(worlds, world_id):
    root = worlds[world_id][0]
    tiers = list(vocab.TIERS)
    cuts = files.read_cuts(root / files.CUTS_FILE)
    for rendering, sizes in CUT_PIECES[world_id].items():
        assert [cuts[rendering][tier]["pieces"] for tier in tiers] == sizes
    labels = _labels(root)
    for item_id, item in _items(root).items():
        first = dict(zip(vocab.RENDERINGS, FIRST_CELL[item_id], strict=True))
        assert item.valid_cells == tuple(
            files.cell_key(rendering, tier)
            for rendering in vocab.RENDERINGS
            for tier in tiers[tiers.index(first[rendering]) :]
        ), item_id
        assert item.band == tiers.index(first["obs"]), item_id
        assert item.gold_by_cell == dict.fromkeys(item.valid_cells, item.gold), item_id
        # 유효한 칸의 앞부분에는 근거 문장이 모두 있다. 관측에는 규칙 문장이 없다.
        for rendering, tier in (cell.split("/") for cell in item.valid_cells):
            pieces = _stream(root, rendering)[: cuts[rendering][tier]["pieces"]]
            said = {stmt for piece in pieces for stmt in labels[piece.piece_id]["stmts"]}
            needed = set(item.evidence_stmts)
            if rendering == "obs":
                needed.discard("T-rule")
            assert needed <= said, (item_id, rendering, tier)


# 칸 → 물어야 할 문항. 칸의 조각 수(CUT_PIECES)와 문항마다의 근거 조각(문서의 「근거
# 표지」)에서 손으로 셌다.
CELL_ITEMS = {
    "ex-f1": {
        "obs/in": (),
        "obs/near": ("F1-q1", "F1-q2", "F1-q4"),
        "obs/over2": ("F1-q1", "F1-q2", "F1-q3", "F1-q3b", "F1-q4", "F1-q5", "F1-q6"),
        "doc/in": ("F1-q2",),
        "doc/near": ("F1-q1", "F1-q2", "F1-q4", "F1-q5"),
        "doc/over2": ("F1-q1", "F1-q2", "F1-q3", "F1-q3b", "F1-q4", "F1-q5", "F1-q6"),
    },
    "ex-f2": {
        "obs/in": ("F2-q5",),
        "obs/near": ("F2-q1", "F2-q2", "F2-q3", "F2-q4", "F2-q5", "F2-q6"),
        "obs/over2": ("F2-q1", "F2-q2", "F2-q3", "F2-q4", "F2-q5", "F2-q6"),
        "doc/in": ("F2-q5",),
        "doc/near": ("F2-q1", "F2-q2", "F2-q4", "F2-q5"),
        "doc/over2": ("F2-q1", "F2-q2", "F2-q3", "F2-q4", "F2-q5", "F2-q6"),
    },
}


@pytest.mark.parametrize("world_id", WRITERS)
def test_items_to_ask_in_each_cell(worlds, world_id):
    items = list(_items(worlds[world_id][0]).values())
    found = {cell: files.cell_item_ids(reversed(items), *cell.split("/")) for cell in files.CELLS}
    assert found == CELL_ITEMS[world_id]


# revise 문항의 관측 min에 드는 조각. F2-q3은 규칙 증거(p01, p03)가 함께 든다.
REVISE_MIN_PIECES = {"F1-q3": ["o14"], "F1-q3b": ["o13"], "F2-q3": ["p01", "p02", "p03", "p08"]}


@pytest.mark.parametrize("world_id", WRITERS)
def test_oracle_contexts_are_the_document_text(worlds, world_id):
    root = worlds[world_id][0]
    document = _document_items(world_id)
    unquoted = _unquoted_document()
    for item_id, item in _items(root).items():
        ctx = files.read_oracle_ctx(root / files.oracle_ctx_file(item_id))
        if not item.answerable:
            assert ctx["obs"] == ctx["doc"] == {"min": "", "conflict": None}
            continue
        revised = item.type == "revise"
        for rendering in vocab.RENDERINGS:
            assert (ctx[rendering]["conflict"] is not None) == revised, item_id
        found = ctx["obs"]["conflict" if revised else "min"]
        if item_id in REWRITTEN:
            texts = {piece.piece_id: piece.text for piece in _stream(root, "obs")}
            expected = [texts[piece_id] for piece_id in REWRITTEN[item_id]["obs_pieces"]]
            assert found.split("\n") == expected, item_id
        else:
            assert _without_added(found).split("\n") == document[item_id]["obs_context"], item_id
        if revised:
            texts = {piece.piece_id: piece.text for piece in _stream(root, "obs")}
            expected = [texts[piece_id] for piece_id in REVISE_MIN_PIECES[item_id]]
            assert ctx["obs"]["min"].split("\n") == expected, item_id
        for text in ctx["doc"].values():
            for line in (text or "").split("\n"):
                assert line in unquoted, item_id


# --- (5) 고장을 심은 사본과 결정성 ------------------------------------------------------


def _reseal(root, manifest):
    """고친 뒤의 내용으로 manifest를 다시 써서, hash가 아닌 검사가 잡는지 본다."""
    keys = ("world_id", "generator_version", "seed", "split", "parameters", "tokenizer", "seal")
    files.write_world_manifest(root, **{key: manifest[key] for key in keys})


def _edit_line(path, number, **changes):
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[number] = json.dumps({**json.loads(lines[number]), **changes})
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def _edit_cuts(root, change):
    path = root / files.CUTS_FILE
    cuts = json.loads(path.read_text(encoding="utf-8"))
    change(cuts["obs"])
    path.write_text(json.dumps(cuts) + "\n", encoding="utf-8")


def _oracle_key_in_a_stream_line(root):
    _edit_line(root / files.STREAM_FILES["obs"], 0, context="c1")


def _oracle_key_in_a_question_line(root):
    _edit_line(root / files.QUESTION_FILES["choice"], 0, gold="sank")


def _larger_cell_misses_an_item(root):
    _edit_cuts(root, lambda obs: obs["over2"]["item_ids"].remove(obs["near"]["item_ids"][0]))


def _larger_cell_has_fewer_pieces(root):
    _edit_cuts(root, lambda obs: obs["over2"].update(pieces=obs["near"]["pieces"] - 1))


def _unknown_item_id(root):
    _edit_cuts(root, lambda obs: obs["over2"]["item_ids"].append("F9-q9"))


def _piece_id_twice_in_a_stream(root):
    path = root / files.STREAM_FILES["obs"]
    _edit_line(path, 1, piece_id=_stream(root, "obs")[0].piece_id)


def _piece_id_in_both_streams(root):
    piece_id = _stream(root, "obs")[0].piece_id
    _edit_line(root / files.STREAM_FILES["doc"], 0, piece_id=piece_id)


def _remove(name):
    return lambda root: (root / name).unlink()


def _first_oracle_ctx(root):
    return files.oracle_ctx_file(next(iter(_items(root))))


def _no_oracle_context(root):
    (root / _first_oracle_ctx(root)).unlink()


# 고장 → 검사가 내야 하는 (code, path) 전부
FAULTS = {
    "oracle key in a stream line": (
        _oracle_key_in_a_stream_line, {("schema", "learner/stream.obs.jsonl")},
    ),
    "oracle key in a question line": (
        _oracle_key_in_a_question_line, {("schema", "learner/questions.choice.jsonl")},
    ),
    "a larger cell misses an item": (
        _larger_cell_misses_an_item, {("schema", "learner/cuts.json")},
    ),
    "a larger cell has fewer pieces": (
        _larger_cell_has_fewer_pieces, {("schema", "learner/cuts.json")},
    ),
    "an unknown item id": (_unknown_item_id, {("id", "learner/cuts.json")}),
    "a piece_id twice in a stream": (
        _piece_id_twice_in_a_stream, {("schema", "learner/stream.obs.jsonl")},
    ),
    "a piece_id in both streams": (
        _piece_id_in_both_streams,
        {("id", "learner/stream.doc.jsonl"), ("id", "oracle/pieces.jsonl")},
    ),
    "no items file": (_remove(files.ITEMS_FILE), {("missing-file", "oracle/items.jsonl")}),
    "no gen questions": (
        _remove(files.QUESTION_FILES["gen"]),
        {("missing-file", "learner/questions.gen.jsonl")},
    ),
    "no oracle context": (_no_oracle_context, None),
}  # fmt: skip


@pytest.mark.parametrize("fault", FAULTS)
@pytest.mark.parametrize("world_id", WRITERS)
def test_a_broken_copy_is_reported(worlds, tmp_path, world_id, fault):
    source = worlds[world_id][0]
    root = Path(shutil.copytree(source, tmp_path / "copy"))
    break_it, expected = FAULTS[fault]
    if expected is None:
        expected = {("missing-file", _first_oracle_ctx(source))}
    manifest = files.read_world_manifest(root)
    assert files.validate_world_dir(root) == []

    break_it(root)
    assert {(v.code, v.path) for v in files.validate_world_dir(root)} >= expected

    _reseal(root, manifest)
    assert {(v.code, v.path) for v in files.validate_world_dir(root)} == expected


def _edit_item(item_id, **changes):
    def edit(root):
        number = list(_items(root)).index(item_id)
        _edit_line(root / files.ITEMS_FILE, number, **changes)

    return edit


def _edit_label(piece_id, **changes):
    def edit(root):
        number = list(_labels(root)).index(piece_id)
        _edit_line(root / files.PIECES_FILE, number, **changes)

    return edit


def _edit_doc_boundaries(piece_id, *boundaries, **changes):
    """문단마다의 경계 표지를 바꾸고, 조각의 표지를 그 규칙대로 맞춘다."""

    def edit(root):
        paragraphs = [
            {**paragraph, "boundary": boundary}
            for paragraph, boundary in zip(
                _labels(root)[piece_id]["paragraphs"], boundaries, strict=True
            )
        ]
        first = next((boundary for boundary in boundaries if boundary != "none"), "none")
        _edit_label(piece_id, paragraphs=paragraphs, boundary=first, **changes)(root)

    return edit


def _an_item_asked_nowhere(root):
    def drop(cuts):
        for tiers in cuts.values():
            for cell in tiers.values():
                cell["item_ids"] = [name for name in cell["item_ids"] if name != "F1-q1"]

    path = root / files.CUTS_FILE
    cuts = json.loads(path.read_text(encoding="utf-8"))
    drop(cuts)
    path.write_text(json.dumps(cuts) + "\n", encoding="utf-8")
    _edit_item("F1-q1", valid_cells=[], gold_by_cell={})(root)


def _no_items_at_all(root):
    path = root / files.CUTS_FILE
    cuts = json.loads(path.read_text(encoding="utf-8"))
    for tiers in cuts.values():
        for cell in tiers.values():
            cell["item_ids"] = []
    path.write_text(json.dumps(cuts) + "\n", encoding="utf-8")
    for name in (*files.QUESTION_FILES.values(), files.ITEMS_FILE):
        (root / name).write_bytes(b"")
    shutil.rmtree(root / files.ORACLE_CTX_DIR)


_ITEMS_SCHEMA = [("schema", "oracle/items.jsonl")]
_LABEL = ("id", "oracle/pieces.jsonl")
# ex-f1에 심는 고장 → 검사가 내야 하는 (code, path) 전부
F1_FAULTS = {
    "gold outside the options in one cell": (
        _edit_item("F1-q3", gold_by_cell={"obs/over2": "bloomed", "doc/over2": "froze"}),
        _ITEMS_SCHEMA,
    ),
    "an item asked in no cell": (_an_item_asked_nowhere, _ITEMS_SCHEMA),
    "no items at all": (_no_items_at_all, _ITEMS_SCHEMA),
    "u2 without a nearest": (_edit_item("F1-q6", nearest=None), _ITEMS_SCHEMA),
    "the first piece returns": (_edit_label("o01", boundary="return"), [_LABEL]),
    "the first piece returns, unaligned": (
        _edit_label("o01", boundary="return", session_aligned=False), [_LABEL, _LABEL],
    ),
    "the first piece has no boundary": (
        _edit_label("o01", boundary="none", session_aligned=False), [_LABEL],
    ),
    "a later piece opens": (_edit_label("o08", boundary="open"), [_LABEL]),
    "the first document switches": (_edit_doc_boundaries("d1", "switch"), [_LABEL]),
    "a later document opens": (_edit_doc_boundaries("d2", "open"), [_LABEL]),
    "a later paragraph opens": (_edit_doc_boundaries("d3", "return", "open"), [_LABEL]),
    "an opening that is not aligned": (_edit_label("o01", session_aligned=False), [_LABEL]),
    "a switch inside a session, aligned": (_edit_label("o08", session_aligned=True), [_LABEL]),
    "a session start without boundary, aligned": (
        _edit_label("o05", session_aligned=True), [_LABEL],
    ),
    "a document inside a session, aligned": (_edit_label("d2", session_aligned=True), [_LABEL]),
}  # fmt: skip


@pytest.mark.parametrize("fault", F1_FAULTS)
def test_a_broken_ex_f1_is_reported(worlds, tmp_path, fault):
    root = Path(shutil.copytree(worlds["ex-f1"][0], tmp_path / "copy"))
    break_it, expected = F1_FAULTS[fault]
    manifest = files.read_world_manifest(root)
    break_it(root)
    _reseal(root, manifest)
    assert [(v.code, v.path) for v in files.validate_world_dir(root)] == expected


def test_a_boundary_at_a_session_start_is_aligned(worlds, tmp_path):
    """context 전환이 세션의 첫 조각에 온 세계: 참이어야 하고 거짓이면 위반이다."""
    root = Path(shutil.copytree(worlds["ex-f1"][0], tmp_path / "copy"))
    manifest = files.read_world_manifest(root)
    path = root / files.STREAM_FILES["obs"]
    # o08(switch)부터 새 세션으로 자른다: s2의 o08 하나가 sx가 된다
    _edit_line(path, 7, session="sx", seq=1)
    _reseal(root, manifest)
    assert [(v.code, v.path) for v in files.validate_world_dir(root)] == [_LABEL]
    _edit_label("o08", session_aligned=True)(root)
    _reseal(root, manifest)
    assert files.validate_world_dir(root) == []


def test_option_types_of_a_revised_item_in_an_earlier_cell(worlds):
    item = _items(worlds["ex-f1"][0])["F1-q3"]
    assert item.option_types_in("obs/over2") == (
        "stale", "gold", "lure-context", "lure-role", "hold"
    )  # fmt: skip
    cells = {**item.gold_by_cell, "obs/near": "glowed"}  # Day 30의 수정 앞
    earlier = files.ItemRecord.from_record(
        {**item.to_record(), "valid_cells": list(cells), "gold_by_cell": cells}
    )
    assert earlier.option_types_in("obs/near") == (
        "gold", "neutral", "lure-context", "lure-role", "hold"
    )  # fmt: skip


@pytest.mark.parametrize("world_id", WRITERS)
def test_writing_twice_gives_the_same_world(worlds, tmp_path, world_id):
    root, world_sha256 = worlds[world_id]
    again = tmp_path / "again"
    assert WRITERS[world_id](again) == world_sha256
    names = sorted(path.relative_to(root) for path in root.rglob("*") if path.is_file())
    assert names == sorted(path.relative_to(again) for path in again.rglob("*") if path.is_file())
    for name in names:
        assert (again / name).read_bytes() == (root / name).read_bytes(), name


def test_the_two_worlds_are_different(worlds):
    assert worlds["ex-f1"][1] != worlds["ex-f2"][1]
    assert _items(worlds["ex-f1"][0]).keys().isdisjoint(_items(worlds["ex-f2"][0]))
    assert all(item.gold == HOLD for item in _items(worlds["ex-f1"][0]).values()
               if not item.answerable)  # fmt: skip
