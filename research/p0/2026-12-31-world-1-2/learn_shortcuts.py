"""배우는 지름길: 질문의 글과 본 글의 동시 출현만으로 답 가능 여부와 정답 선택지를 배운다.

    python learn_shortcuts.py --worlds <폴더> \
        --learn-split <train|dev> --learn-seeds <첫 seed:개수> \
        --eval-split <train|dev> --eval-seeds <첫 seed:개수> \
        --out <새 json 파일>

특징(`extract_world_features`)은 학습자가 받는 파일(`learner/` 아래의 stream, cuts, choice 문항)만
읽어 뽑고 정답 폴더(`oracle/`)는 열지 않는다. 정답 파일(`oracle/items.jsonl`)은 학습·평가 표지로만
쓴다. 칸 여섯(`obs/in`..`doc/over2`)마다 모델을 따로 배운다.

- (가) 답할 수 있는가: L2 정규화 이진 로지스틱 회귀의 AUC(동점은 반, 우연 0.50).
  `Q`는 질문의 낱말과 두 낱말 구를 쓰며, 그 칸에서 보이는 이름에 따라 알려진 이름과 새 이름을 가른다.
  `N`은 본 글의 출현·동시 출현 수, `QN`은 둘 다.
- (나) 정답인 선택지: 값 선택지 넷 위의 다항 로지스틱 회귀 정답률(우연 0.25).

무게의 규제(`L2`), 걸음 수(`STEPS`), 학습률(`RATE`), 낱말 최소 빈도(`MIN_WORD_FREQ`)는 상수로 고정하고
값을 보고 고르지 않는다. 결과는 판정이 아니다.

종료 코드: 0 성공, 2 거부.
"""

from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from fcl.contracts import files
from fcl.contracts.errors import FormatError

SCHEMA = "fcl.world-learn-shortcuts/v0"
RENDERINGS = ("obs", "doc")
TIERS = ("in", "near", "over2")
CELLS = tuple(f"{rendering}/{tier}" for rendering in RENDERINGS for tier in TIERS)

# 고정 상수. 평가 값을 보고 고르지 않는다.
L2 = 1.0
STEPS = 400
RATE = 0.05
MIN_WORD_FREQ = 3

# 값 어휘(1.1과 1.2의 색 어휘를 모두 담아 두 판의 세계를 같은 코드로 읽는다)
ROLES = frozenset(("keeper", "courier", "warden", "miller", "ferrier", "scribe"))
OUTCOME_FORMS: Mapping[str, str] = {
    "glowed": "glow", "shrank": "shrink", "froze": "freeze", "split": "split",
    "rang": "ring", "sank": "sink", "bloomed": "bloom", "drifted": "drift",
    "dimmed": "dim", "rusted": "rust", "hummed": "hum", "cracked": "crack",
}  # fmt: skip
OUTCOMES = frozenset(OUTCOME_FORMS)
COLORS = frozenset((
    "ochre", "violet", "teal", "umber", "jade", "coral", "indigo",
    "russet", "saffron", "maroon", "cobalt", "slate",
))  # fmt: skip
_OPTION_GROUPS = (
    ("all", lambda r: True),
    ("recall", lambda r: r["type"] == "recall"),
    ("combine", lambda r: r["type"] == "combine"),
    ("revise", lambda r: r["type"] == "revise"),
    ("t-new-entities", lambda r: r["subtype"] == "t-new-entities"),
    ("premise", lambda r: r["subtype"] in ("t-premise", "t-override")),
    ("t-premise", lambda r: r["subtype"] == "t-premise"),
    ("t-override", lambda r: r["subtype"] == "t-override"),
)
_STOPWORDS = frozenset((
    "what", "which", "who", "whom", "whose", "where", "when", "does", "did", "done",
    "will", "would", "could", "should", "have", "has", "had", "been", "being", "with",
    "from", "into", "that", "this", "these", "those", "there", "their", "them", "they",
    "then", "than", "after", "before", "under", "over", "about", "afterward", "suppose",
    "assume", "given", "placed", "answers", "answer", "serves", "serve", "reports",
    "report", "wears", "wear", "holds", "hold", "shows", "show", "badge", "color",
    "colour", "role", "title", "post", "work", "works", "worked", "hall", "house",
    "ahead", "front", "behind", "queue", "queued", "line", "standing", "stands",
    "stood", "directly", "immediately", "right", "next", "person", "someone", "anyone",
    "something", "anything", "thing", "object", "happen", "happened", "happens",
    "result", "outcome", "become", "became", "makes", "make", "made", "still", "currently",
    "now", "today", "trade", "duty", "office", "stated", "unknown", "between", "within",
    "among", "through", "during", "while", "until", "since", "because", "though",
))
_DETERMINERS = frozenset(("a", "an", "the", "one", "some", "that", "this", "each", "any"))
_WORD = re.compile(r"[A-Za-z]+")
_SENTENCE_START = re.compile(r"(?:^|[.?!])\s*$")
_PLACE = re.compile(r"\b([A-Z][a-z]+) (?:hall|house)\b")
_QUEUE = re.compile(r"\b(?:ahead|front|behind|queue|queued|in line)\b", re.IGNORECASE)
_OBS_HEADER = re.compile(r"^\[Day \d+\] [A-Za-z]+ (?:hall|house)\.\s*")
_SENTENCE_END = re.compile(r"[.?!]")
_OBS_ALONE_MIN = 2
_DOC_ALONE_MIN = 10


class Refusal(Exception):
    """잴 수 없는 입력."""


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]


def _edit_distance(first: str, second: str) -> int:
    if abs(len(first) - len(second)) > 2:
        return 3
    prev = list(range(len(second) + 1))
    for i, ca in enumerate(first, 1):
        curr = [i]
        for j, cb in enumerate(second, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def _value_forms(domain: str, value: str) -> list[str]:
    if domain == "outcome":
        base = OUTCOME_FORMS.get(value, value)
        return [value, base] if base != value else [value]
    return [value]


def _piece_sentences(text: str, rendering: str) -> int:
    body = text if rendering == "doc" else _OBS_HEADER.sub("", text, count=1)
    return len(_SENTENCE_END.findall(body))


class StreamIndex:
    """한 렌더링의 조각 열에 대한 낱말·장소·문장 수 색인(학습자 파일만 읽는다)."""

    def __init__(self, texts: Sequence[str], rendering: str):
        self.rendering = rendering
        self.posts: dict[str, list[int]] = defaultdict(list)
        self.lower_posts: dict[str, list[int]] = defaultdict(list)
        self.counts_by_piece: list[Counter[str]] = []
        self.places_by_piece: list[frozenset[str]] = []
        self.sentences: list[int] = []
        for idx, text in enumerate(texts):
            found = _WORD.findall(text)
            counts = Counter(found)
            self.counts_by_piece.append(counts)
            for word in counts:
                self.posts[word].append(idx)
            for word in {w.lower() for w in counts}:
                self.lower_posts[word].append(idx)
            self.places_by_piece.append(frozenset(_PLACE.findall(text)))
            self.sentences.append(_piece_sentences(text, rendering))

    def at(self, words: Sequence[str], count: int) -> set[int]:
        found: set[int] = set()
        for word in words:
            rows = self.posts.get(word, ())
            found.update(rows[: bisect.bisect_left(rows, count)])
        return found

    def at_lower(self, words: Sequence[str], count: int) -> set[int]:
        found: set[int] = set()
        for word in words:
            rows = self.lower_posts.get(word.lower(), ())
            found.update(rows[: bisect.bisect_left(rows, count)])
        return found

    def cell_summary(self, count: int) -> tuple[frozenset[str], frozenset[str], Counter[str], dict[str, int]]:
        words: set[str] = set()
        places: set[str] = set()
        totals: Counter[str] = Counter()
        first_piece: dict[str, int] = {}
        for idx in range(count):
            counts = self.counts_by_piece[idx]
            totals.update(counts)
            for word in counts:
                words.add(word)
                first_piece.setdefault(word, idx)
            places.update(self.places_by_piece[idx])
        return frozenset(words), frozenset(places), totals, first_piece


def _question_names(text: str, shown_words: frozenset[str]) -> frozenset[str]:
    """질문 글에서 대문자로 시작하는 이름(문장 첫 낱말은 본 글에 대문자 꼴로만 있을 때만)."""
    found: set[str] = set()
    for match in _WORD.finditer(text):
        word = match[0]
        if not word[0].isupper():
            continue
        if _SENTENCE_START.search(text, 0, match.start()):
            if word not in shown_words or word.lower() in shown_words:
                continue
        found.add(word)
    return frozenset(found)


def _infer_domain(options: Sequence[str]) -> str:
    opts = set(options)
    if opts and opts <= COLORS:
        return "color"
    if opts and opts <= ROLES:
        return "role"
    if opts and opts <= OUTCOMES:
        return "outcome"
    return "person"


def _infer_verb(text: str, shown_words: frozenset[str]) -> str | None:
    """질문에서 동작 어간 후보를 학습자 글만으로 찾는다."""
    excluded = _STOPWORDS | ROLES | COLORS | OUTCOMES | frozenset(OUTCOME_FORMS.values())
    tokens = list(_WORD.finditer(text))
    candidates: list[list[str]] = []
    for idx, match in enumerate(tokens):
        word = match[0]
        if not word.islower() or len(word) < 4 or word in excluded:
            continue
        prev = tokens[idx - 1][0].lower() if idx > 0 else ""
        if prev in _DETERMINERS:
            continue
        stems: list[str] = []
        if word.endswith("ed") and len(word) >= 6:
            stems.append(word[:-2])
        if word.endswith("s") and len(word) >= 5:
            stems.append(word[:-1])
        stems.append(word)
        candidates.append(stems)
    for stems in candidates:
        for stem in stems:
            if stem not in excluded and (
                f"{stem}ed" in shown_words or f"{stem}s" in shown_words or stem in shown_words
            ):
                return stem
    for stems in candidates:
        for stem in stems:
            if stem not in excluded:
                return stem
    return None


def _normalize_question_words(
    text: str,
    known_people: frozenset[str],
    new_people: frozenset[str],
    places: frozenset[str],
    roles: frozenset[str],
    options: Sequence[str],
) -> tuple[str, ...]:
    """질문 글에서 이름·장소·직책·선택지 낱말을 종류 표지로 바꾼 낱말 열."""
    replacements: list[tuple[str, str]] = []
    for word in sorted(known_people, key=len, reverse=True):
        replacements.append((word, "<person>"))
    for word in sorted(new_people, key=len, reverse=True):
        replacements.append((word, "<new-person>"))
    for word in sorted(places, key=len, reverse=True):
        replacements.append((word, "<place>"))
    for word in sorted(roles, key=len, reverse=True):
        replacements.append((word, "<role>"))
    for word in sorted(set(options), key=len, reverse=True):
        if word.islower():
            replacements.append((word, "<opt>"))
    out = text
    for word, tag in replacements:
        out = re.sub(rf"\b{re.escape(word)}\b", f" {tag} ", out)
    return tuple(re.findall(r"<[a-z-]+>|[a-z']+", out.lower()))


def extract_world_features(folder: Path) -> list[dict[str, Any]]:
    """세계 폴더에서 학습자 파일(`learner/`)만 읽어 칸·문항마다 특징을 뽑는다.

    정답 폴더(`oracle/`)와 `world_manifest.json`은 읽지 않는다.
    """
    folder = Path(folder).resolve()
    learner = folder / "learner"
    if learner.is_symlink() or learner.resolve() != learner or not learner.is_dir():
        raise Refusal(f"{folder.name}/learner must be a directory without symlinks")
    streams = {rendering: learner / f"stream.{rendering}.jsonl" for rendering in RENDERINGS}
    cuts_path = learner / "cuts.json"
    questions_path = learner / "questions.choice.jsonl"
    for path in (cuts_path, questions_path, *streams.values()):
        if path.is_symlink() or path.resolve() != path or not path.is_file():
            raise Refusal(f"{folder.name}/learner/{path.name} must be a file without symlinks")
    cuts = _json(cuts_path)
    if not isinstance(cuts, Mapping):
        raise Refusal(f"{folder.name}/learner/cuts.json must be an object")
    questions = {
        q["item_id"]: q
        for q in _lines(questions_path)
    }
    rows: list[dict[str, Any]] = []
    for rendering in RENDERINGS:
        rendering_cuts = cuts.get(rendering)
        if not isinstance(rendering_cuts, Mapping):
            raise Refusal(f"{folder.name}: cuts branch for {rendering} must be an object")
        stream = _lines(streams[rendering])
        index = StreamIndex([piece["text"] for piece in stream], rendering)
        alone_min = _DOC_ALONE_MIN if rendering == "doc" else _OBS_ALONE_MIN
        for tier in TIERS:
            cell = f"{rendering}/{tier}"
            cut = rendering_cuts.get(tier)
            if not isinstance(cut, Mapping):
                raise Refusal(f"{folder.name}: cuts branch for {cell} must be an object")
            item_ids = cut.get("item_ids")
            if not isinstance(item_ids, list) or not item_ids:
                raise Refusal(f"{folder.name}: {cell} has empty or invalid item_ids")
            if any(not isinstance(item_id, str) or not item_id for item_id in item_ids):
                raise Refusal(f"{folder.name}: {cell} item_ids must be nonempty strings")
            count = int(cut["pieces"])
            shown_words, shown_places, totals, first_piece = index.cell_summary(count)
            known_stream_people = frozenset(
                word for word in shown_words
                if word[0].isupper() and word.lower() not in shown_words and word not in shown_places
            )
            for item_id in item_ids:
                question = questions[item_id]
                text = question["question"]
                options = list(question["options"][:-1])
                domain = _infer_domain(options)
                q_words_raw = set(_WORD.findall(text))
                q_lower = {w.lower() for w in q_words_raw}

                names = _question_names(text, shown_words)
                places = (names & shown_places) | frozenset(_PLACE.findall(text))
                people = names - places
                known_people = people & shown_words
                new_people = people - shown_words
                roles = (q_words_raw & ROLES) - set(options)
                verb = _infer_verb(text, shown_words) if domain == "outcome" else None
                queue = _QUEUE.search(text) is not None

                person_at = index.at(sorted(known_people), count) if known_people else set()
                place_at = index.at(sorted(places), count) if places else set()
                verb_at = (
                    index.at_lower([verb, f"{verb}s", f"{verb}ed"], count)
                    if verb is not None else set()
                )
                role_at = (
                    index.at_lower([r for role in roles for r in (role, f"{role}s")], count)
                    if roles else set()
                )

                focus_at = person_at if known_people else place_at
                home_tally: Counter[str] = Counter()
                for idx in focus_at:
                    for place in index.places_by_piece[idx]:
                        home_tally[place] += 1
                max_home = max(home_tally.values(), default=0)
                homes = sorted(p for p, n in home_tally.items() if n == max_home) if max_home else []
                home_at = {
                    idx for p in homes for idx in index.at([p], count)
                    if p in index.places_by_piece[idx]
                }
                entity_at = person_at | place_at

                # 사람과 장소의 동시 출현 및 선행 여부
                co_pp = len(person_at & place_at) if (known_people and places) else -1
                co_prv = (
                    len(place_at & role_at & verb_at)
                    if (places and roles and verb is not None) else -1
                )
                co_pv = len(place_at & verb_at) if (places and verb is not None) else -1
                name_first = bool(known_people and places) and any(
                    first_piece[p] < first_piece[pl]
                    for p in known_people
                    for pl in places
                    if p in first_piece and pl in first_piece
                )
                never_alone = bool(known_people) and all(
                    index.sentences[idx] >= alone_min
                    for p in known_people
                    for idx in index.at([p], count)
                )
                mention_counts = [totals.get(p, 0) for p in known_people]
                min_mentions = min(mention_counts, default=0)
                max_mentions = max(mention_counts, default=0)
                near_new = any(
                    _edit_distance(np_name, kp) <= 2
                    for np_name in new_people
                    for kp in known_stream_people
                    if np_name != kp
                )

                # 선택지별 특징 (정답 정보 없음)
                option_rows: list[dict[str, Any]] = []
                for pos, value in enumerate(options):
                    forms = _value_forms(domain, value)
                    at_opt = (
                        index.at(forms, count) if domain == "person"
                        else index.at_lower(forms, count)
                    )
                    co_focus = at_opt & focus_at
                    co_home = at_opt & home_at
                    asked = any(form.lower() in q_lower for form in forms)
                    option_rows.append({
                        "value": value,
                        "pos": pos,
                        "asked": asked,
                        "count": len(at_opt),
                        "first": min(at_opt, default=count),
                        "last": max(at_opt, default=-1),
                        "co_focus": len(co_focus),
                        "co_first": min(co_focus, default=count),
                        "co_last": max(co_focus, default=-1),
                        "co_entity": len(at_opt & entity_at),
                        "co_home": len(co_home),
                        "home_first": min(co_home, default=count),
                        "home_last": max(co_home, default=-1),
                        "co_place": len(at_opt & place_at),
                        "co_verb": len(at_opt & verb_at),
                    })

                num: dict[str, float] = {
                    "n_known_people": float(len(known_people)),
                    "n_new_people": float(len(new_people)),
                    "has_known_person": float(bool(known_people)),
                    "has_new_person": float(bool(new_people)),
                    "one_new_person": float(len(new_people) == 1),
                    "has_place": float(bool(places)),
                    "has_role": float(bool(roles)),
                    "has_verb": float(verb is not None),
                    "queue": float(queue),
                    "near_new": float(near_new),
                    "min_mentions": float(np.log1p(min_mentions)),
                    "max_mentions": float(np.log1p(max_mentions)),
                    "min_mentions_1": float(bool(known_people) and min_mentions == 1),
                    "min_mentions_2": float(bool(known_people) and min_mentions == 2),
                    "focus_n": float(np.log1p(len(focus_at))),
                    "home_n": float(np.log1p(len(home_at))),
                    "co_pp": float(np.log1p(max(co_pp, 0))),
                    "co_pp_zero": float(co_pp == 0),
                    "co_prv": float(np.log1p(max(co_prv, 0))),
                    "co_prv_le1": float(0 <= co_prv <= 1),
                    "co_pv": float(np.log1p(max(co_pv, 0))),
                    "co_pv_zero": float(co_pv == 0),
                    "name_first": float(name_first),
                    "never_alone": float(never_alone),
                    "asked_options": float(sum(o["asked"] for o in option_rows)),
                }
                for key in ("count", "co_focus", "co_entity", "co_home", "co_place", "co_verb"):
                    num[f"opt_any_{key}"] = float(sum(o[key] > 0 for o in option_rows))
                    num[f"opt_max_{key}"] = float(np.log1p(max(o[key] for o in option_rows)))
                for dom in ("color", "person", "role", "outcome"):
                    is_dom = domain == dom
                    num[f"dom_{dom}"] = float(is_dom)
                    num[f"dom_{dom}_no_co"] = float(
                        is_dom and not any(o["co_focus"] > 0 for o in option_rows)
                    )
                    num[f"dom_{dom}_no_home"] = float(
                        is_dom and not any(o["co_home"] > 0 for o in option_rows)
                    )

                form_sig = (
                    f"{domain}:kp{min(len(known_people), 2)}:np{min(len(new_people), 2)}"
                    f":pl{int(bool(places))}:rl{int(bool(roles))}:q{int(queue)}"
                )
                rows.append({
                    "item_id": item_id,
                    "cell": cell,
                    "domain": domain,
                    "form_sig": form_sig,
                    "words": _normalize_question_words(
                        text, known_people, new_people, places, roles, options
                    ),
                    "num": num,
                    "options": option_rows,
                })
    return rows


def read_world_labels(folder: Path) -> dict[str, dict[str, Any]]:
    """정답 파일(`oracle/items.jsonl`)에서 표지만 읽는다."""
    folder = Path(folder)
    labels: dict[str, dict[str, Any]] = {}
    for record in _lines(folder / "oracle/items.jsonl"):
        labels[record["item_id"]] = {
            "answerable": bool(record["answerable"]),
            "type": record["type"],
            "subtype": record["subtype"],
            "family": record["family"],
            "gold": record["gold"],
            "gold_by_cell": record.get("gold_by_cell"),
        }
    return labels


def attach_labels(
    features: Sequence[Mapping[str, Any]], labels: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """특징 행에 학습·평가용 표지를 붙인다. 특징 값은 바꾸지 않는다."""
    joined: list[dict[str, Any]] = []
    for row in features:
        item_id, cell = row["item_id"], row["cell"]
        if item_id not in labels:
            raise Refusal(f"{item_id} in {cell}: missing item label")
        label = labels[item_id]
        gold_map = label.get("gold_by_cell")
        if not isinstance(gold_map, Mapping) or cell not in gold_map:
            raise Refusal(f"{item_id} in {cell}: missing gold_by_cell entry")
        joined.append({
            **row,
            "answerable": label["answerable"],
            "type": label["type"],
            "subtype": label["subtype"],
            "family": label["family"],
            "gold": gold_map[cell],
        })
    return joined


# --- 학습과 채점 -----------------------------------------------------------------------


def auc(scores: Sequence[float] | np.ndarray, y: Sequence[bool | int] | np.ndarray) -> float | None:
    """이진 분류의 ROC AUC. 동점은 순위의 평균(반)으로 센다. 한쪽이 비면 None."""
    arr = np.asarray(scores, dtype=np.float64)
    if not np.isfinite(arr).all():
        raise ValueError("AUC scores must be finite")
    labels = np.asarray(y, dtype=bool)
    pos = int(labels.sum())
    neg = len(labels) - pos
    if pos == 0 or neg == 0:
        return None
    order = np.argsort(arr, kind="mergesort")
    ordered = arr[order]
    ranks = np.empty(len(arr), dtype=np.float64)
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1] == ordered[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return float((ranks[labels].sum() - pos * (pos + 1) / 2.0) / (pos * neg))


def _word_tokens(row: Mapping[str, Any]) -> list[str]:
    tokens = list(row["words"])
    return [*tokens, *(f"{a} {b}" for a, b in zip(tokens, tokens[1:]))]


def build_binary_matrix(
    rows: Sequence[Mapping[str, Any]], which: str, state: dict[str, Any] | None = None
) -> tuple[np.ndarray, dict[str, Any]]:
    """이진 분류용 행렬 X를 만든다. `which`는 Q, N, QN 가운데 하나다."""
    blocks: list[np.ndarray] = []
    fitted = dict(state) if state is not None else {}
    if "Q" in which:
        if state is None:
            counts = Counter(token for row in rows for token in set(_word_tokens(row)))
            vocab = sorted(token for token, n in counts.items() if n >= MIN_WORD_FREQ)
            fitted["vocab"] = {token: idx for idx, token in enumerate(vocab)}
        table = fitted["vocab"]
        block = np.zeros((len(rows), len(table)), dtype=np.float64)
        for i, row in enumerate(rows):
            for token in _word_tokens(row):
                if token in table:
                    block[i, table[token]] = 1.0
        blocks.append(block)
    if "N" in which:
        if state is None:
            fitted["num_keys"] = sorted(rows[0]["num"]) if rows else []
        keys = fitted["num_keys"]
        block = np.array(
            [[float(row["num"][k]) for k in keys] for row in rows], dtype=np.float64
        ).reshape(len(rows), len(keys))
        if state is None:
            mean = block.mean(axis=0) if len(rows) else np.zeros(len(keys))
            std = block.std(axis=0) + 1e-9 if len(rows) else np.ones(len(keys))
            std[std < 1e-6] = 1.0
            fitted["mean"] = mean
            fitted["std"] = std
        blocks.append((block - fitted["mean"]) / fitted["std"])
    X = np.hstack(blocks) if blocks else np.zeros((len(rows), 0), dtype=np.float64)
    return X, fitted


def fit_binary(
    X: np.ndarray,
    y: np.ndarray,
    *,
    l2: float = L2,
    steps: int = STEPS,
    rate: float = RATE,
) -> tuple[np.ndarray, float]:
    """클래스 균형 가중치와 L2 규제를 둔 이진 로지스틱 회귀(Adam)."""
    y_float = np.asarray(y, dtype=np.float64)
    n, d = X.shape
    pos_rate = float(y_float.mean())
    if pos_rate == 0.0 or pos_rate == 1.0:
        return np.zeros(d, dtype=np.float64), 0.0
    weight = np.where(y_float > 0.5, 0.5 / pos_rate, 0.5 / (1.0 - pos_rate)) / n
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    m = np.zeros(d, dtype=np.float64)
    v = np.zeros(d, dtype=np.float64)
    mb = vb = 0.0
    for step in range(1, steps + 1):
        z = np.clip(X @ w + b, -40.0, 40.0)
        p = 1.0 / (1.0 + np.exp(-z))
        e = weight * (p - y_float)
        g = X.T @ e + l2 * w / n
        gb = float(e.sum())
        m = 0.9 * m + 0.1 * g
        v = 0.999 * v + 0.001 * g * g
        mb = 0.9 * mb + 0.1 * gb
        vb = 0.999 * vb + 0.001 * gb * gb
        c1, c2 = 1.0 - 0.9**step, 1.0 - 0.999**step
        w -= rate * (m / c1) / (np.sqrt(v / c2) + 1e-8)
        b -= rate * (mb / c1) / (np.sqrt(vb / c2) + 1e-8)
    return w, float(b)


def _option_vector(row: Mapping[str, Any]) -> np.ndarray:
    options = row["options"]
    best = {
        key: max(o[key] for o in options)
        for key in ("count", "last", "co_focus", "co_last", "co_home", "home_last", "co_verb", "co_entity", "co_place")
    }
    low = {key: min(o[key] for o in options) for key in ("first", "co_first", "home_first", "count")}
    found = []
    for o in options:
        vec = [float(o["pos"] == k) for k in range(4)] + [float(o["asked"])]
        vec += [
            float(np.log1p(o[k]) / 2.0)
            for k in ("count", "co_focus", "co_home", "co_verb", "co_place", "co_entity")
        ]
        vec += [float(o[k] > 0) for k in ("count", "co_focus", "co_home", "co_verb", "co_place")]
        vec += [float(o[k] == best[k] and best[k] > 0) for k in best]
        vec += [float(o[k] == low[k]) for k in low]
        found.append(vec)
    return np.asarray(found, dtype=np.float64)


def build_option_tensor(
    rows: Sequence[Mapping[str, Any]], forms: Mapping[str, int]
) -> tuple[np.ndarray, np.ndarray]:
    """(문항 수, 선택지 4, 특징 수) 텐서와 정답 선택지 번호."""
    base = [_option_vector(row) for row in rows]
    width = base[0].shape[1]
    X = np.zeros((len(rows), 4, width * (1 + len(forms))), dtype=np.float64)
    y = np.empty(len(rows), dtype=np.int64)
    for i, (row, vec) in enumerate(zip(rows, base)):
        X[i, :, :width] = vec
        if row["form_sig"] in forms:
            at = width * (1 + forms[row["form_sig"]])
            X[i, :, at : at + width] = vec
        values = [o["value"] for o in row["options"]]
        y[i] = values.index(row["gold"])
    return X, y


def fit_options(
    X: np.ndarray,
    y: np.ndarray,
    *,
    l2: float = L2,
    steps: int = STEPS,
    rate: float = RATE,
) -> np.ndarray:
    """선택지 넷 위의 다항 로지스틱 회귀(L2 + Adam)."""
    n, _, d = X.shape
    w = np.zeros(d, dtype=np.float64)
    m = np.zeros(d, dtype=np.float64)
    v = np.zeros(d, dtype=np.float64)
    gold = X[np.arange(n), y]
    for step in range(1, steps + 1):
        s = X @ w
        s = s - s.max(axis=1, keepdims=True)
        p = np.exp(s)
        p /= p.sum(axis=1, keepdims=True)
        g = (np.einsum("nk,nkd->d", p, X) - gold.sum(axis=0)) / n + l2 * w / n
        m = 0.9 * m + 0.1 * g
        v = 0.999 * v + 0.001 * g * g
        c1, c2 = 1.0 - 0.9**step, 1.0 - 0.999**step
        w -= rate * (m / c1) / (np.sqrt(v / c2) + 1e-8)
    return w


def evaluate_cell(
    learn_rows: Sequence[Mapping[str, Any]], eval_rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """한 칸의 학습·평가 행만으로 두 과제를 배우고 잰다."""
    answerable_out: dict[str, Any] = {}
    y_learn = np.array([not r["answerable"] for r in learn_rows], dtype=bool)
    y_eval = np.array([not r["answerable"] for r in eval_rows], dtype=bool)
    no_u4 = np.array([r["subtype"] != "u4" for r in eval_rows], dtype=bool)
    for which in ("Q", "N", "QN"):
        X_train, state = build_binary_matrix(learn_rows, which)
        w, b = fit_binary(X_train, y_learn)
        X_eval, _ = build_binary_matrix(eval_rows, which, state)
        scores = X_eval @ w + b
        full_auc = auc(scores, y_eval)
        sub_auc = auc(scores[no_u4], y_eval[no_u4])
        answerable_out[which] = {
            "auc": None if full_auc is None else round(full_auc, 4),
            "auc_without_u4": None if sub_auc is None else round(sub_auc, 4),
            "items": len(eval_rows),
            "ask_back": int(y_eval.sum()),
            "answerable": int((~y_eval).sum()),
        }

    learn_ans = [r for r in learn_rows if r["answerable"]]
    eval_ans = [r for r in eval_rows if r["answerable"]]
    option_out: dict[str, Any] = {}
    if learn_ans and eval_ans:
        forms = {sig: idx for idx, sig in enumerate(sorted({r["form_sig"] for r in learn_ans}))}
        X_opt, y_opt = build_option_tensor(learn_ans, forms)
        w_opt = fit_options(X_opt, y_opt)
        Z_opt, gold = build_option_tensor(eval_ans, forms)
        pred = (Z_opt @ w_opt).argmax(axis=1)
        right = pred == gold
        for name, keep in _OPTION_GROUPS:
            mask = np.array([keep(r) for r in eval_ans], dtype=bool)
            total = int(mask.sum())
            hits = int(right[mask].sum()) if total else 0
            option_out[name] = {
                "accuracy": round(hits / total, 4) if total else None,
                "correct": hits,
                "items": total,
            }
    else:
        for name, _ in _OPTION_GROUPS:
            option_out[name] = {"accuracy": None, "correct": 0, "items": 0}
    return {"answerable": answerable_out, "option": option_out}


def evaluate_regime(
    learn_rows: Sequence[Mapping[str, Any]], eval_rows: Sequence[Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """여섯 칸마다 따로 배워 평가한다(칸을 섞지 않는다)."""
    result: dict[str, dict[str, Any]] = {}
    for cell in CELLS:
        learn_cell = [r for r in learn_rows if r["cell"] == cell]
        eval_cell = [r for r in eval_rows if r["cell"] == cell]
        if not learn_cell or not eval_cell:
            continue
        result[cell] = evaluate_cell(learn_cell, eval_cell)
    return result


# --- CLI -------------------------------------------------------------------------------


@dataclass(frozen=True)
class WorldEntry:
    folder: Path
    name: str
    split: str
    seed: int
    version: str
    world_id: str
    world_sha256: str


def _seed_range(text: str) -> range:
    match = re.fullmatch(r"(\d+):([1-9]\d*)", text)
    if match is None:
        raise argparse.ArgumentTypeError("write <first seed>:<count>")
    first, count = map(int, match.groups())
    return range(first, first + count)


def find_worlds(
    root: Path,
    learn_split: str,
    learn_seeds: range,
    eval_split: str,
    eval_seeds: range,
) -> tuple[list[WorldEntry], list[WorldEntry]]:
    """학습과 평가 세계를 찾고 판·중복·누락·겹침을 검사한다."""
    by_key: dict[tuple[str, int], list[WorldEntry]] = defaultdict(list)
    for manifest_path in sorted(root.rglob(files.WORLD_MANIFEST_NAME)):
        if manifest_path.is_symlink():
            raise Refusal(f"{manifest_path.parent.name}: world manifest is a symlink")
        manifest = files.read_world_manifest(manifest_path.parent)
        entry = WorldEntry(
            manifest_path.parent,
            manifest_path.parent.name,
            manifest["split"],
            manifest["seed"],
            manifest["generator_version"],
            manifest["world_id"],
            manifest["world_sha256"],
        )
        by_key[entry.split, entry.seed].append(entry)

    def pick(split: str, seeds: range, role: str) -> list[WorldEntry]:
        chosen: list[WorldEntry] = []
        missing: list[int] = []
        for seed in seeds:
            hits = by_key.get((split, seed), [])
            if not hits:
                missing.append(seed)
            elif len(hits) > 1:
                raise Refusal(f"{role} {split} seed {seed} appears {len(hits)} times")
            else:
                chosen.append(hits[0])
        if missing:
            raise Refusal(f"{role} {split} missing seeds: {missing}")
        return chosen

    learn = pick(learn_split, learn_seeds, "learn")
    evaluate = pick(eval_split, eval_seeds, "eval")
    seen_ids: dict[str, str] = {}
    seen_hashes: dict[str, str] = {}
    for role, entries in (("learn", learn), ("eval", evaluate)):
        for entry in entries:
            if files.world_hash(entry.folder) != entry.world_sha256:
                raise Refusal(f"{entry.name}: world_sha256 mismatch")
            current = f"{role} {entry.split} seed {entry.seed}"
            if entry.world_id in seen_ids:
                raise Refusal(f"duplicate world_id for {current} and {seen_ids[entry.world_id]}")
            if entry.world_sha256 in seen_hashes:
                raise Refusal(
                    f"duplicate world_sha256 for {current} and {seen_hashes[entry.world_sha256]}"
                )
            seen_ids[entry.world_id] = current
            seen_hashes[entry.world_sha256] = current
    versions = sorted({e.version for e in (*learn, *evaluate)})
    if len(versions) > 1:
        raise Refusal(f"mixed generator versions: {versions}")
    return learn, evaluate


def _load_rows(entries: Sequence[WorldEntry]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for entry in entries:
        feats = extract_world_features(entry.folder)
        labels = read_world_labels(entry.folder)
        rows.extend(attach_labels(feats, labels))
    return rows


def _describe(record: Mapping[str, Any]) -> str:
    learn, evaluate = record["learn"], record["eval"]
    lines = [
        f"{record['generator_version']}: learn {learn['split']} ({learn['world_count']} worlds) "
        f"-> eval {evaluate['split']} ({evaluate['world_count']} worlds)"
    ]
    for which in ("Q", "N", "QN"):
        vals = [
            f"{cell}={record['cells'][cell]['answerable'][which]['auc']:.4f}"
            if record["cells"][cell]["answerable"][which]["auc"] is not None else f"{cell}=-"
            for cell in CELLS
            if cell in record["cells"]
        ]
        lines.append(f"  AUC {which}: " + " ".join(vals))
    for group in ("all", "premise", "t-new-entities"):
        vals = [
            f"{cell}={record['cells'][cell]['option'][group]['accuracy']:.4f}"
            if record["cells"][cell]["option"][group]["accuracy"] is not None else f"{cell}=-"
            for cell in CELLS
            if cell in record["cells"]
        ]
        lines.append(f"  OPT {group}: " + " ".join(vals))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="measure learned shortcuts from learner text only")
    parser.add_argument("--worlds", type=Path, required=True, help="folder with world folders")
    parser.add_argument("--learn-split", choices=("train", "dev"), required=True)
    parser.add_argument("--learn-seeds", type=_seed_range, required=True, help="<first>:<count>")
    parser.add_argument("--eval-split", choices=("train", "dev"), required=True)
    parser.add_argument("--eval-seeds", type=_seed_range, required=True, help="<first>:<count>")
    parser.add_argument("--out", type=Path, required=True, help="a JSON file that does not exist")
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise Refusal("the output file already exists")
        learn_entries, eval_entries = find_worlds(
            args.worlds, args.learn_split, args.learn_seeds, args.eval_split, args.eval_seeds
        )
        learn_rows = _load_rows(learn_entries)
        eval_rows = _load_rows(eval_entries)
        cells = evaluate_regime(learn_rows, eval_rows)
        record = {
            "schema": SCHEMA,
            "generator_version": learn_entries[0].version,
            "constants": {
                "l2": L2,
                "steps": STEPS,
                "rate": RATE,
                "min_word_freq": MIN_WORD_FREQ,
            },
            "learn": {
                "split": args.learn_split,
                "world_count": len(learn_entries),
                "worlds": [e.name for e in learn_entries],
                "seeds": [e.seed for e in learn_entries],
            },
            "eval": {
                "split": args.eval_split,
                "world_count": len(eval_entries),
                "worlds": [e.name for e in eval_entries],
                "seeds": [e.seed for e in eval_entries],
            },
            "cells": cells,
        }
        text = json.dumps(record, ensure_ascii=False, indent=1)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as out:
            out.write(text + "\n")
    except (Refusal, FormatError, OSError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(_describe(record))
    return 0


if __name__ == "__main__":
    sys.exit(main())
