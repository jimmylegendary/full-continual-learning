"""끝난 shard들을 모아 판정과 η 고르기의 입력으로 만든다. 순서 1의 대조를 여기서 한다.

shard의 결과 폴더(`<run 폴더>/<shard id>/results/`)에서 읽는 것. 쓰는 쪽은 실행기다.

    config.json           common/shard.py의 필수 key에 다음을 더한 것
                            criteria_sha256, toy_world_spec_sha256   모든 shard
                            question_batch                           보조 생성의 묶음 크기
                            general_text_sha256, write_settings      write shard(eta를 넣은 여덟 키)
                            value_token_ids                          값 -> {lower, capital}. 없어도 된다
    function_check.json   {"passed": 참·거짓, ...}. 함수 보존 점검. write와 control shard에 있어야 한다
    answers/*.jsonl       답 행. control은 base와 ctx, write는 write와 wrong
    branches/<가지 id>/meta.json    write shard
    general_text.jsonl    일반 글 행. write는 쓴 가지들, general-text는 빈 가지(branch_id null)
    recall.jsonl          조각의 재현. write shard. 없어도 된다

그 세계가 묻지 않는 (질문, 판독)의 답 행이 있으면 행의 가지와 조건이 무엇이든 `RunError`로 멈춘다.
되풀이에서 그 세계에 있는 질문의 다른 판독은 멈추지 않고 순서 1로 보낸다(아래). `base`의 답 행이 만드는
자리가 아닌 곳에 있거나 본문이 같은 것이 둘일 때(`score.base_answers`)는 되풀이에서도 멈춘다.

**순서 1로 가는 것**(쓰는 칸의 `problems`에 든다).

- 등록 문서, 코드 경로, 낱말 목록, 세계, 일반 글의 실제 hash가 설정과 다르다: 모든 칸
- 세계의 plan.json이 적은 일반 글을 잴 조각이 등록한 것(`eta.TEXT_PIECES`)과 다르다(`plan_problems`): 모든
  칸. 그 세계의 shard가 끝났는지는 보지 않는다
- 모델 폴더의 실제 파일이 설정과 다르다(폴더를 주었을 때): 그 기반의 칸
- 다음 가운데 하나인 shard를 쓰는 칸. control과 일반 글 shard는 그 기반의 모든 칸이 쓴다
    - DONE이 INVALID이고 다시 돌아 끝난 것이 없다
    - 기록한 값이 설정과 다르다(적은 `counts_as_evidence`도 든다). 함수 보존 점검이 실패했거나 기록이 없다
    - 그 종류의 shard가 쓰지 않는 기록의 행이 있다(쓰는 것은 `WRITTEN`)
    - 답 행이 그 shard의 조건(control은 base와 ctx, write는 write와 wrong, 보정의 write는 write만)이
      아니다. 답 행의 가지가 그 (질문, 판독, 조건)이 읽을 가지가 아니다. 생성하지 않았다고 적은 행도
      견준다
    - 일반 글 행을 읽을 수 없다(같은 구간이 두 번인 것과 NLL 합이 음수인 것도 든다). 그 shard의 가지가
      아닌 것의 행이 있다. 행이 있는 가지에 32구간이 한 번씩 있지 않다. 일반 글 shard에 빈 가지의 행이
      없다. 구간의 센 token 수가 255가 아니다
    - meta.json의 기반 가중치가 등록한 `.safetensors` 파일 전부의 이름과 sha256이 아니다. 기반의
      revision, 쓰기 설정, 코드가 설정과 다르다. `diverged`가 참도 거짓도 아니다
    - meta.json의 쓴 조각(`source_root_ids`)이 없거나 가지의 id가 뜻하는 조각의 목록과 다르다. 쓰기
      설정의 본문(`write_settings`)이 없거나 함께 적힌 hash와 다르다
    - `diverged`가 참인데 그 가지로 생성한 답이나 일반 글 행이 있다. 거짓인데 그 가지의 답에
      「생성하지 않음」이 있다
    - 복원 검사가 실패했다(발산한 가지의 「건너뜀(발산)」은 실패가 아니다). meta.json에
      `restore_check`가 없거나, 텐서를 저장하는 가지인데 null이다(저장하지 않는 가지는 null이다)
    - 답이나 일반 글 행이 있는 가지에 meta.json이 없다. 같은 context의 앞 snapshot이 발산해 만들지
      않은 누적 가지에 「생성하지 않음」 행만 있는 것은 정상이다

보정(`calibrate`)은 같은 shard의 문제를 `MeasurementError`로 낸다. 관문에 걸린 기반도 끝난 shard는 모두
본다. shard들이 적은 세계나 일반 글의 sha256이 없거나 null이거나 서로 다르거나, 준 세계 폴더와 일반 글
파일의 실제 sha256과 다를 때도 그렇다. 보정 결과 파일에는 그렇게 읽은 값을 적는다.

세계 폴더의 조각, 질문이 놓인 자리, 질문의 수가 등록한 것과 다르면 읽지 않는다(`load_worlds`의 `RunError`).

되풀이의 shard인지는 설정의 단계에서 안다. 되풀이는 본 판정 질문만 묻고 누적 가지를 만들지 않는다. 그래서
2-hop, 같은 표면, 누적 판독이 없는 것은 문제가 아니고, 다음이 더 순서 1로 간다. 나머지는 판정과 같다.

    - 본 판정 질문이 아닌 답 행이 있다
    - branches/에 이 칸의 조각 직후 가지가 아닌 것의 파일이 있다

끝나지 않은 그 밖의 shard는 출력이 없는 것이다(유효하지 않은 조각, 보지 못한 가지). 쓴 가지에 일반 글
행이 하나도 없으면 재지 않은 것이다(순서 9). 어느 세계의 write shard도 시작한 적이 없는 칸은
NOT RUN이다.

칸의 결과마다 `identity`(되풀이가 판정과 같은 설정으로 돈 것인지 `stages.py`가 견주는 값. 열쇠는
`IDENTITY`)와 `environment`(견주지 않고 함께 적기만 하는 것)를 싣는다.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import groupby
from pathlib import Path

from experiments.p1.spk1.common import ids, rows, shard
from experiments.p1.spk1.judge import divergence, limits, readings, rules, score, stats
from experiments.p1.spk1.judge import eta as eta_rules
from experiments.p1.spk1.judge import settings as formats
from experiments.p1.spk1.judge.cell import (
    Cell,
    CellInput,
    WorldInput,
    observe,
    observe_world,
    own_branches,
    pieces_of_branch,
    solo_place,
)
from experiments.p1.spk1.judge.score import World
from experiments.p1.spk1.judge.settings import Settings
from experiments.p1.spk1.toy_world import files
from fcl.runtime import manifest as runtime

REHEARSAL = "리허설(근거 아님)"


def evidence_mark(rehearsal: bool) -> dict:
    """산출물(result.json, score의 줄, eta의 표준 출력)에 적는 리허설 표시."""
    return {"counts_as_evidence": not rehearsal, "mark": REHEARSAL if rehearsal else None}


# fcl/model/fast/store.py의 SKIPPED_DIVERGED와 같은 글자다(그 모듈은 torch를 올린다).
SKIPPED_DIVERGED = "건너뜀(발산)"
FUNCTION_CHECK = "function_check.json"

# 세계에 있어야 하는 것(toy_world_spec.md 4, 6, 8절).
CONTEXTS = {"main": 8, "cal": 2}
BUNDLE = 5  # 본 판정 질문의 묶음(조각 × 관계) 하나
# (판독, 종류) -> 질문의 수. 조각 직후는 원래 조각마다, 누적은 context마다다.
QUESTIONS = {
    ("solo", "diff"): 20,
    ("solo", "same"): 20,
    ("solo", "hop2"): 2,
    ("v5", "diff"): 100,
    ("v5", "hop2"): 25,
    ("v6", "revise"): 10,
    ("v6", "keep"): 10,
}
CONTROL_CONDITIONS, WRITE_CONDITIONS = ("base", "ctx"), ("write", "wrong")
# shard의 종류 -> 실행기가 쓰는 기록(runner/shards.py의 empty_text, control, write와 finish). 행이 없는
# 기록은 파일도 없다.
WRITTEN = {
    "general-text": ("일반 글",),
    "control": ("답",),
    "write": ("답", "일반 글", "재현"),
}


class RunError(ValueError):
    """run 폴더나 세계 폴더의 내용으로 판정할 수 없다."""


# --- 세계 ----------------------------------------------------------------------------


def world_problems(world: World) -> list[str]:
    """세계의 조각과 질문이 등록한 자리에 등록한 수대로 있는가. 채점하기 전에 본다."""
    contexts = [
        ids.context_id(world.id, n) for n in range(CONTEXTS[ids.parse_world_id(world.id).split])
    ]
    numbers = range(1, ids.CORRECTION_NUMBER + 1)
    pieces = {context: [ids.piece_id(context, n) for n in numbers] for context in contexts}
    total = len(contexts) * len(numbers)
    planned = world.plan["context_pieces"]
    if planned != pieces or set(world.texts) != set(sum(pieces.values(), [])):
        return [
            f"조각이 pieces.jsonl에 {len(world.texts)}개, plan.json에 {sum(map(len, planned.values()))}"
            f"개다. 등록한 것은 context {len(contexts)}개의 원래 조각 다섯과 정정 조각 하나, 모두 "
            f"{total}개다"
        ]
    solo = [piece for listed in pieces.values() for piece in listed[: ids.ORIGINAL_PIECES]]
    problems = []
    for (reading, kind), count in QUESTIONS.items():
        places = solo if reading == "solo" else contexts
        found = dict.fromkeys(places, 0)
        registered = count * len(places)
        for question in world.asked.get((reading, kind), ()):
            place = ids.parse_question_id(question).context
            if reading == "solo":
                place = world.questions[question]["pieces"]["solo"][0]
            found[place] = found.get(place, 0) + 1
        apart = [f"{place} {n}개" for place, n in found.items() if place not in places]
        wrong = [f"{place} {found[place]}개" for place in places if found[place] != count]
        listed = [("등록하지 않은 자리", apart), (f"한 곳에 {count}개가 아닌 것", wrong)]
        if why := [f"{what}: {', '.join(where)}" for what, where in listed if where]:
            problems.append(
                f"{reading}의 {kind} 질문이 {sum(found.values())}개다. 등록한 수는 {registered}개다"
                f"({'. '.join(why)})"
            )
    bundles = Counter(
        (piece, world.oracle[question]["bundle_id"])
        for piece, questions in world.main.items()
        for question in questions
    )
    for piece in solo:
        for relation in ids.RELATIONS:
            bundle = ids.bundle_id(piece, relation)
            if bundles[piece, bundle] != BUNDLE:
                problems.append(
                    f"묶음 {bundle}의 질문이 {bundles[piece, bundle]}개다. 등록한 수는 {BUNDLE}개다"
                )
    return problems


def load_worlds(names: Iterable[str], worlds_dir: str | Path) -> dict[str, World]:
    """세계 id -> 세계. 구성이 등록한 것과 다르면 `RunError`다."""
    worlds = {}
    for name in names:
        worlds[name] = World(files.read_records(Path(worlds_dir) / name))
        if problems := world_problems(worlds[name]):
            raise RunError(f"세계 {name}: {'; '.join(problems)}")
    return worlds


def plan_problems(worlds: Mapping[str, World]) -> list[str]:
    """plan.json의 일반 글을 잴 조각이 등록한 것과 다른 세계. shard와 상관없이 세계마다 한 번 본다."""
    problems = []
    for name, world in worlds.items():
        registered = set(eta_rules.text_pieces(world))
        planned = set(world.plan["general_text_pieces"])
        if planned != registered:
            problems.append(
                f"세계 {name}: plan.json의 일반 글을 잴 조각이 등록한 것과 다르다"
                f"(빠진 것 {sorted(registered - planned)}, 더 있는 것 {sorted(planned - registered)})"
            )
    return problems


# --- 읽기 ----------------------------------------------------------------------------


def _rows(results: Path, name: str, kind: str) -> list[dict]:
    path = results / name
    return rows.read_rows(path, kind) if path.is_file() else []


def _answers(results: Path, world: World | None, *, main_only: bool = False) -> list[dict]:
    """shard의 답 행 전부. 세계를 주면 그 세계가 묻지 않는 행과 `base`의 자리가 아닌 행에서 멈춘다.

    `main_only`(되풀이)이면 그 세계에 있는 질문의 다른 판독은 `_own_answers`가 문제로 낸다.
    """
    found = [
        row
        for path in sorted((results / "answers").glob("*.jsonl"))
        for row in rows.read_rows(path, "answer")
    ]
    if world is not None:
        try:
            for row in found:
                if not (main_only and row["question_id"] in world.questions):
                    score.check_asked(world, row)
            score.base_answers(world, found)
        except ValueError as error:
            raise RunError(f"{results.parent.name}: {error}") from error
    return found


def _metas(results: Path) -> dict[str, dict]:
    folder, found = results / "branches", {}
    for path in sorted(folder.rglob("meta.json")):
        meta = json.loads(path.read_bytes())
        if meta["branch_id"] != path.parent.relative_to(folder).as_posix():
            raise RunError(f"{path.parent.name}: the folder of a branch is its id")
        found[meta["branch_id"]] = meta
    return found


@dataclass
class ShardData:
    """끝난 shard 하나의 내용과, 순서 1에 해당하는 까닭."""

    record: shard.Record
    problems: list[str]
    answers: list[dict] = field(default_factory=list)
    metas: dict[str, dict] = field(default_factory=dict)
    general_text: list[dict] = field(default_factory=list)
    recall: list[dict] = field(default_factory=list)


def restore_passed(meta: Mapping) -> bool:
    """복원 검사가 실패하지 않았는가. 텐서를 저장하지 않은 가지는 검사가 없다(null)."""
    check = meta["restore_check"]
    if check is None:
        return True
    skipped = check["logits"] == SKIPPED_DIVERGED and divergence.write_diverged(meta)
    same = check["content_sha256"] is True and (check["logits"] is True or skipped)
    return same and check["passed"] is True


def _body_hash(body) -> str | None:
    """쓰기 설정의 본문에서 낸 hash. 낼 수 없는 꼴이면 None이다."""
    try:
        return ids.write_settings_hash(body)
    except (TypeError, ValueError):
        return None


def _meta_problems(
    settings: Settings, base: str, plan: Mapping, write_hash: str, metas: Mapping, stored: set[str]
) -> list[str]:
    """`stored`는 텐서를 저장하는 가지의 id다."""
    registered = settings.record["bases"][base]
    weights = {n: sha for n, sha in registered["files"].items() if n.endswith(".safetensors")}
    problems = []
    for branch, meta in metas.items():
        if not weights or meta["base_weights_sha256"] != weights:
            problems.append(f"{branch}: 가지의 기반 가중치가 설정에 등록한 것과 다르다")
        if meta["base_model_revision"] != registered["revision"]:
            problems.append(f"{branch}: 가지의 기반이 설정에 등록한 것과 다르다")
        if meta["write_settings_sha256"] != write_hash:
            problems.append(f"{branch}: 가지의 쓰기 설정이 설정에 등록한 것과 다르다")
        if _body_hash(meta.get("write_settings")) != meta["write_settings_sha256"]:
            problems.append(f"{branch}: 가지의 쓰기 설정의 본문이 그 hash와 다르다")
        pieces = pieces_of_branch(plan, branch)
        if not pieces or meta.get("source_root_ids") != pieces:
            problems.append(f"{branch}: 가지가 쓴 조각이 가지의 id와 다르다")
        if meta["code_sha256"] != settings.record["code_sha256"]:
            problems.append(f"{branch}: 가지를 만든 코드가 설정에 등록한 것과 다르다")
        if type(meta.get("diverged")) is not bool:
            problems.append(f"{branch}: meta.json의 diverged가 참도 거짓도 아니다")
        if "restore_check" not in meta or (branch in stored and meta["restore_check"] is None):
            problems.append(f"{branch}: 복원 검사의 기록이 없다")
        elif not restore_passed(meta):
            problems.append(f"{branch}: 복원 검사가 실패했다")
    return problems


def _divergence_problems(
    metas: Mapping, answers: Iterable[Mapping], general_text: Iterable[Mapping]
) -> list[str]:
    """meta.json의 `diverged`와 그 가지의 id가 적힌 행이 맞는가.

    발산한 가지로는 생성하지도 일반 글을 재지도 않고, 발산하지 않은 가지의 질문은 모두 생성한다. 다른
    대조에서 뺀 행까지 모두 받는다. 참도 거짓도 아닌 값은 `_meta_problems`가 문제로 낸다.
    """
    made, skipped = Counter(), Counter()
    for row in answers:
        (made if row["not_generated"] is None else skipped)[row["branch_id"]] += 1
    texts = Counter(row["branch_id"] for row in general_text)
    problems = []
    for branch, meta in metas.items():
        diverged = meta.get("diverged")
        if diverged is True and (made[branch] or texts[branch]):
            problems.append(
                f"{branch}: meta.json은 발산했다고 적었는데 그 가지로 생성한 행이 있다"
                f"(답 {made[branch]}개, 일반 글 {texts[branch]}개)"
            )
        if diverged is False and skipped[branch]:
            problems.append(
                f"{branch}: meta.json은 발산하지 않았다고 적었는데 「생성하지 않음」 답이 있다"
                f"({skipped[branch]}개)"
            )
    return problems


def _stored(world: World, own: Mapping[tuple[str, str], str]) -> set[str]:
    """텐서를 저장하는 가지: 판정 세계의 누적 전부와, 일반 글을 재는 조각 직후 가지."""
    if ids.parse_world_id(world.id).split != "main":
        return set()
    solo = set(map(solo_place, eta_rules.text_pieces(world)))
    return {
        branch for place, branch in own.items() if place in solo or place[1].startswith("v")
    }


def _conditions(key: shard.Key) -> tuple[str, ...]:
    """control이나 write shard에 있을 수 있는 답의 조건. 보정에서는 `wrong`을 돌리지 않는다."""
    if key.kind == "control":
        return CONTROL_CONDITIONS
    return ("write",) if ids.parse_world_id(key.world).split == "cal" else WRITE_CONDITIONS


def _own_answers(
    world: World,
    own: Mapping,
    conditions: tuple[str, ...],
    answers: Iterable[Mapping],
    *,
    main_only: bool = False,
) -> tuple[list[dict], list[str]]:
    """(이 shard의 답 행, 아닌 행의 까닭). `own`은 (context id, 가지의 판독) -> 가지 id다.

    `answers`는 `_answers`가 준 것이다. 멈출 행에서는 거기서 이미 멈췄다.
    `main_only`(되풀이)이면 본 판정 질문의 답만 이 shard의 것이다.
    """
    kept, wrong = [], Counter()
    for row in answers:
        question, reading, condition = row["question_id"], row["reading"], row["condition"]
        if main_only and (place := (reading, question.rpartition("/")[2])) != score.MAIN:
            wrong[f"되풀이에서 묻지 않는 판독({place[0]}의 {place[1]})의 {condition} 답"] += 1
            continue
        if condition not in conditions:
            wrong[f"이 shard의 조건이 아닌 {condition} 답"] += 1
            continue
        if condition in WRITE_CONDITIONS:
            expected = own[world.branch_place(question, reading, condition)]
            if row["branch_id"] != expected:
                wrong[f"{expected}의 {condition} 답인데 가지가 {row['branch_id']}인 것"] += 1
                continue
        kept.append(row)
    return kept, [f"{what}: {count}행" for what, count in sorted(wrong.items())]


def _own_text(
    branches: Iterable[str | None], found: Iterable[Mapping]
) -> tuple[list[dict], list[str]]:
    """(이 shard의 일반 글 행, 문제). `branches`는 행이 있을 수 있는 가지고 null은 빈 가지다."""
    by_branch, branches = defaultdict(list), set(branches)
    for row in found:
        by_branch[row["branch_id"]].append(row)
    kept, problems = [], []
    for branch, listed in sorted(by_branch.items(), key=lambda item: item[0] or ""):
        name = branch or "빈 가지"
        if branch not in branches:
            problems.append(f"일반 글: 이 shard의 것이 아닌 {name}의 행이 {len(listed)}개다")
            continue
        kept += listed
        if sorted(row["window"] for row in listed) != list(range(limits.WINDOWS)):
            problems.append(f"일반 글: {name}에 {limits.WINDOWS}구간이 한 번씩 있지 않다")
        counted = limits.WINDOW_TOKENS - 1
        if other := sum(row["tokens"] != counted for row in listed):
            problems.append(f"{name}: 일반 글 구간의 센 token 수가 {counted}가 아니다({other}구간)")
    return kept, problems


def _unplanned(results: Path, own: Mapping) -> list[str]:
    """되풀이의 shard에서 `own`이 아닌 가지의 파일(누적 가지의 meta.json이나 텐서)."""
    folder = results / "branches"
    found = Counter(
        path.parent.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()
    )
    return [
        f"되풀이에서 만들지 않는 가지 {branch}의 파일이 {count}개다"
        for branch, count in sorted(found.items())
        if branch not in own.values()
    ]


def _unrecorded(own: Mapping, metas: Mapping, answers: Iterable, general_text: Iterable):
    """답이나 일반 글 행이 있는데 meta.json이 없는 가지의 문제.

    앞 snapshot이 발산해 만들지 않은 누적 가지는 「생성하지 않음」 행만 있고 meta.json이 없다.
    """
    made = {row["branch_id"] for row in general_text}
    made |= {row["branch_id"] for row in answers if row["not_generated"] is None}
    skipped = {row["branch_id"] for row in answers}
    for (context, reading), branch in own.items():
        after_diverged = reading.startswith("v") and any(
            divergence.write_diverged(metas.get(own[context, f"v{n}"]))
            for n in range(1, int(reading[1:]))
        )
        if branch not in metas and (branch in made or (branch in skipped and not after_diverged)):
            yield f"{branch}: 답이나 일반 글 행이 있는데 meta.json이 없다"


def _function_problems(results: Path, required: bool) -> list[str]:
    path = results / FUNCTION_CHECK
    if not path.is_file():
        return ["함수 보존 점검의 기록이 없다"] if required else []
    passed = json.loads(path.read_bytes()).get("passed") is True
    return [] if passed else ["함수 보존 점검이 실패했다"]


def read_shard(
    settings: Settings, key: shard.Key, record: shard.Record, eta: str | None, world: World | None
) -> ShardData:
    """shard 하나를 읽고 설정에 등록한 것과 견준다.

    `eta`는 write shard가 써야 하는 η의 글자다. `world`는 일반 글 shard에서만 null이다.
    """
    results, config = record.path / shard.RESULTS_NAME, record.config
    registered = settings.record
    main_only = registered["phase"] == formats.REPEAT
    problems = formats.shard_problems(settings, key.base, config, record.manifest)
    # 보정 단계의 설정에서 null인 hash는 견줄 것이 없다.
    text = registered["general_text"]["sha256"]
    if text is not None and key.kind != "control":
        name = "world_sha256" if key.kind == "general-text" else "general_text_sha256"
        problems += formats.differs("일반 글", text, config.get(name))
    if key.world is not None and (digest := registered["worlds"].get(key.world)) is not None:
        problems += formats.differs(f"세계 {key.world}", digest, config["world_sha256"])
    problems += _function_problems(results, required=key.kind != "general-text")
    data = ShardData(record, problems)
    try:
        text_rows = _rows(results, "general_text.jsonl", "general_text")
    except rows.RowError as error:
        text_rows = []
        problems.append(f"일반 글 행을 읽을 수 없다: {error}")
    answers = _answers(results, world, main_only=main_only)
    recall = _rows(results, "recall.jsonl", "recall")
    for name, found in (("답", answers), ("일반 글", text_rows), ("재현", recall)):
        if found and name not in WRITTEN[key.kind]:
            problems.append(f"이 종류의 실행 단위가 쓰지 않는 {name} 행이 {len(found)}개다")
    if key.kind == "general-text":
        data.general_text, wrong = _own_text([None], text_rows)
        problems += wrong
        if not data.general_text:
            problems.append("일반 글: 빈 가지의 행이 없다")
    if key.kind == "control":
        data.answers, wrong = _own_answers(world, {}, _conditions(key), answers, main_only=main_only)
        problems += wrong
    if key.kind == "write":
        write = {**registered["write_settings"], "eta": float(eta)}
        write_hash = ids.write_settings_hash(write)
        problems += formats.differs("쓰기 설정", write, config.get("write_settings"))
        own = _own_branches(world, key, write_hash)
        if main_only:
            own = {place: branch for place, branch in own.items() if place[1].startswith("solo-")}
            problems += _unplanned(results, own)
        data.metas = _metas(results)
        data.recall = recall
        data.answers, wrong = _own_answers(
            world, own, _conditions(key), answers, main_only=main_only
        )
        data.general_text, wrong_text = _own_text(own.values(), text_rows)
        problems += [
            *_meta_problems(
                settings, key.base, world.plan, write_hash, data.metas, _stored(world, own)
            ),
            *_divergence_problems(data.metas, answers, text_rows),
            *wrong,
            *wrong_text,
            *_unrecorded(own, data.metas, data.answers, data.general_text),
        ]
    data.problems = [f"{record.shard_id}: {problem}" for problem in problems]
    return data


def _own_branches(world: World, key: shard.Key, write_hash: str) -> dict[tuple[str, str], str]:
    source = WorldInput(world, world.plan["seeds"]["init_seed"], write_hash)
    return own_branches(Cell(key.base, key.k), source)


# --- 모으기 --------------------------------------------------------------------------


@dataclass
class Runs:
    """run 폴더들에서 모은 shard."""

    finished: dict[shard.Key, shard.Record]
    invalid: dict[shard.Key, str]  # INVALID로 끝났고 다시 돌아 끝난 것이 없다 -> 까닭
    unfinished: dict[shard.Key, str]  # 그 밖에 끝나지 않은 것 -> 까닭

    def attempted(self, key: shard.Key) -> bool:
        return key in self.finished or key in self.invalid or key in self.unfinished


def _key(shard_id: str) -> shard.Key:
    found = ids.parse_shard_id(shard_id)
    return shard.Key(found.base, found.world, found.kind, found.k, found.eta)


def collect(run_folders: Iterable[str | Path]) -> Runs:
    collection = shard.collect(run_folders)
    runs = Runs(collection.finished, {}, {})
    for one in collection.unfinished:
        key = _key(one.shard_id)
        if key in runs.finished:
            continue
        why = "; ".join(one.problems)
        try:
            status = runtime.read_done(one.path)["status"]
        except (OSError, ValueError, runtime.ManifestError):
            status = None
        (runs.invalid if status == "INVALID" else runs.unfinished)[key] = why
    return runs


# --- 판정 ----------------------------------------------------------------------------


# 되풀이가 판정과 「같은 설정」인지 견주는 값 -> 이름. 실행 설정 파일의 sha256은 세계가 달라 같을 수
# 없으므로 여기 없다.
IDENTITY = {
    "eta": "η",
    "code_sha256": "코드 경로의 내용 hash",
    "documents": "등록 문서의 sha256",
    "general_text_sha256": "일반 글의 sha256",
    "base_revision": "기반의 revision",
    "base_files": "기반의 파일",
    "write_settings": "쓰기 설정",
    "calibration_sha256": "보정 결과의 sha256",
}


def origin(settings: Settings, base: str, eta: str | None) -> dict:
    """칸의 결과에 싣는 `identity`와 `environment`."""
    record = settings.record
    registered = record["bases"][base]
    return {
        "identity": {
            "eta": eta,
            "code_sha256": record["code_sha256"],
            "documents": dict(record["documents"]),
            "general_text_sha256": record["general_text"]["sha256"],
            "base_revision": registered["revision"],
            "base_files": dict(registered["files"]),
            "write_settings": formats.without_eta(record["write_settings"]),
            "calibration_sha256": record["calibration_sha256"],
        },
        "environment": {
            "settings_sha256": settings.sha256,
            "libraries": dict(record["libraries"]),
            "gpu": record["gpu"],
            "auxiliary_batch": record["generation"]["auxiliary_batch"],
        },
    }


@dataclass
class CellOutcome:
    cell: Cell
    eta: str | None
    result: dict  # rules의 결과
    readings: dict | None
    run_ids: list[str]


def _needed(base: str, worlds: Iterable[str], k: int) -> list[shard.Key]:
    names = list(worlds)
    return [
        *(shard.Key(base, name, "write", k, None) for name in names),
        *(shard.Key(base, name, "control", None, None) for name in names),
        shard.Key(base, None, "general-text", None, None),
    ]


def _cell(settings, worlds, runs, read, problems, base: str, k: int, eta: str) -> CellOutcome:
    cell = Cell(base, k)
    keys = _needed(base, worlds, k)
    if not any(runs.attempted(key) for key in keys if key.kind == "write"):
        return CellOutcome(cell, eta, rules.not_run(cell), None, [])
    found = {key: read(key, eta) for key in keys if key in runs.finished}
    problems = [*problems]
    for key in keys:
        if key in found:
            problems += found[key].problems
        elif key in runs.invalid:
            problems.append(f"{shard_name(key)}: {runs.invalid[key]}")
    write_hash = eta_rules.write_hash(settings.record["write_settings"], eta)
    inputs, token_ids = [], None
    for name, world in worlds.items():
        write = found.get(shard.Key(base, name, "write", k, None))
        control = found.get(shard.Key(base, name, "control", None, None))
        inputs.append(
            WorldInput(
                world=world,
                init_seed=world.plan["seeds"]["init_seed"],
                write_hash=write_hash,
                control=control.answers if control else (),
                answers=write.answers if write else (),
                metas=write.metas if write else {},
                general_text=write.general_text if write else (),
                recall=write.recall if write else (),
            )
        )
        for data in (write, control):
            if data is not None:
                token_ids = token_ids or data.record.config.get("value_token_ids")
    empty = found.get(keys[-1])
    observed = observe(
        CellInput(cell, inputs, empty.general_text if empty else None, problems, token_ids)
    )
    return CellOutcome(
        cell,
        eta,
        rules.judge_cell(observed),
        readings.readings(observed, main_only=settings.record["phase"] == formats.REPEAT),
        [data.record.shard_id for data in found.values()],
    )


def shard_name(key: shard.Key) -> str:
    return ids.shard_id(key.base, key.world, kind=key.kind, k=key.k, eta=key.eta)


def planned_cells(record: Mapping) -> list[Cell]:
    """설정의 칸. 되풀이는 설정에 적힌 칸만이고, 판정은 기반과 k의 곱이다."""
    if record["phase"] == formats.REPEAT:
        return [Cell(**one) for one in record["repeat"]["cells"]]
    return [Cell(base, k) for base in record["bases"] for k in record["k"]]


def judge(
    settings: Settings,
    worlds: Mapping[str, World],
    runs: Runs,
    problems: Iterable[str] = (),
    calibration: Mapping | None = None,
    base_problems: Mapping[str, Iterable[str]] | None = None,
) -> list[CellOutcome]:
    """설정의 칸(`planned_cells`)마다의 판정. 읽는 세계는 설정의 세계다.

    `problems`는 모든 칸을, `base_problems`(기반 -> 목록)는 그 기반의 칸만 INVALID로 만드는
    것(실제 파일과의 대조, `plan_problems`)이다.
    """
    record, problems = settings.record, list(problems)
    shared: dict[shard.Key, ShardData] = {}  # 한 기반의 모든 칸이 쓰는 shard

    def read(key: shard.Key, eta: str) -> ShardData:
        if key in shared:
            return shared[key]
        data = read_shard(settings, key, runs.finished[key], eta, worlds.get(key.world))
        if key.kind != "write":
            shared[key] = data
        return data

    outcomes = []
    for base, cells in groupby(planned_cells(record), key=lambda cell: cell.base):
        known = [*problems, *(base_problems or {}).get(base, ())]
        steps = record["eta"][base]
        for k in (cell.k for cell in cells):
            if steps == eta_rules.STOPPED_AT_GATE:
                found = None
                if calibration is not None:  # 적힌 글자가 아니라 개수에서 다시 낸 조건이다
                    found = eta_rules.read_gate(calibration["bases"][base]).conditions
                stopped = rules.stopped_at_calibration(Cell(base, k), found)
                outcomes.append(CellOutcome(Cell(base, k), None, stopped, None, []))
                continue
            outcomes.append(
                _cell(settings, worlds, runs, read, known, base, k, steps[str(k)])
            )
        shared.clear()
    for outcome in outcomes:
        outcome.result |= origin(settings, outcome.cell.base, outcome.eta)
    return outcomes


# --- 질문마다의 표지 -------------------------------------------------------------------


def score_rows(worlds: Mapping[str, World], runs: Runs) -> Iterator[dict]:
    """shard의 답마다의 표지. `label`과 `hit_piece_rule`은 발산까지 반영한 것이고 `answer_label`은
    출력만 본 것이다.

    설정 인자가 없어 리허설인지는 shard의 config로 정한다: 모델 id가 무작위 초기화 소형 모델의 것이거나
    `counts_as_evidence`가 거짓이다. 답 행이 그 shard의 것이 아니면 `RunError`다.
    """
    for key in sorted(runs.finished, key=lambda key: runs.finished[key].shard_id):
        if key.kind == "general-text":
            continue
        record, world = runs.finished[key], worlds[key.world]
        rehearsal = (
            record.config["model"]["id"] == ids.TINY_MODEL_ID
            or record.config.get("counts_as_evidence") is False
        )
        results, writing = record.path / shard.RESULTS_NAME, key.kind == "write"
        main_only = record.config.get("phase") == formats.REPEAT
        write_hash = ids.write_settings_hash(record.config["write_settings"]) if writing else ""
        answers, wrong = _own_answers(
            world,
            _own_branches(world, key, write_hash) if writing else {},
            _conditions(key),
            _answers(results, world, main_only=main_only),
            main_only=main_only,
        )
        if wrong:
            raise RunError(f"{record.shard_id}: {'; '.join(wrong)}")
        seen = observe_world(
            Cell(key.base, key.k or 1),
            WorldInput(
                world=world,
                init_seed=world.plan["seeds"]["init_seed"],
                write_hash=write_hash or "0" * 64,
                control=() if writing else answers,
                answers=answers if writing else (),
                metas=_metas(results) if writing else {},
            ),
        )
        for (question, reading, condition), grade in sorted(seen.grades.items()):
            yield {
                "shard_id": record.shard_id,
                "question_id": question,
                "reading": reading,
                "condition": condition,
                "branch_id": grade.row["branch_id"],
                "answered_as": [grade.row["question_id"], grade.row["reading"]],
                "value": grade.value,
                "answer_label": grade.label,
                "label": seen.label(question, reading, condition),
                "hit_piece_rule": seen.hit_piece_rule(question, reading, condition),
                "overlap": list(score.overlap(world.oracle[question], reading)),
                **evidence_mark(rehearsal),
            }


# --- 보정 ----------------------------------------------------------------------------


def given_sources(world: World, worlds_dir: str | Path, general_text: str | Path) -> dict[str, str]:
    """명령에 준 세계 폴더와 일반 글 파일의 실제 sha256. 이름은 `measured_sources`와 같다."""
    return {
        "world_sha256": files.world_sha256(Path(worlds_dir) / world.id),
        "general_text_sha256": runtime.sha256_file(general_text),
    }


def measured_sources(
    settings: Settings, world: World, runs: Runs, given: Mapping[str, str]
) -> dict[str, str]:
    """보정이 실제로 쓴 세계와 일반 글의 sha256(`world_sha256`, `general_text_sha256`).

    세계는 control과 write shard의 config.json에서, 일반 글은 write와 일반 글 shard의 것에서 읽는다.
    실제 sha256이 아니거나 서로 다르거나 `given`(`given_sources`)과 다르면 `MeasurementError`다. 설정에
    등록한 값이 있으면 그것도 견준다. 적은 shard가 아직 없는 이름은 빠진다.
    """
    record = settings.record
    names = {"world_sha256": "세계", "general_text_sha256": "일반 글"}
    registered = (record["worlds"][world.id], record["general_text"]["sha256"])
    written: dict[str, dict[str, str | None]] = {name: {} for name in names}
    for key, one in runs.finished.items():
        if key.base not in record["bases"] or key.world not in (None, world.id):
            continue
        if key.kind == "general-text":
            written["general_text_sha256"][one.shard_id] = one.config.get("world_sha256")
            continue
        written["world_sha256"][one.shard_id] = one.config.get("world_sha256")
        if key.kind == "write":
            text = one.config.get("general_text_sha256")
            written["general_text_sha256"][one.shard_id] = text
    sources = {}
    for (name, what), expected in zip(names.items(), registered):
        found = written[name]
        if not found:
            continue
        if wrong := sorted(one for one, digest in found.items() if not formats.is_sha256(digest)):
            raise eta_rules.MeasurementError(f"{what}의 sha256이 없는 shard: {', '.join(wrong)}")
        if expected is not None:
            found = {**found, "설정": expected}
        shards = defaultdict(list)
        for where, digest in sorted(found.items()):
            shards[digest].append(where)
        if len(shards) != 1:
            listed = " / ".join(f"{one}: {', '.join(where)}" for one, where in shards.items())
            raise eta_rules.MeasurementError(f"{what}의 sha256이 서로 다르다: {listed}")
        (sources[name],) = shards
        if sources[name] != given[name]:
            raise eta_rules.MeasurementError(
                f"준 {what}의 sha256이 shard가 적은 것과 다르다: 준 것 {given[name]}, "
                f"{sources[name]}: {', '.join(shards[sources[name]])}"
            )
    return sources


def calibrate(settings: Settings, world: World, runs: Runs, given: Mapping[str, str]) -> dict:
    """보정 세계의 shard에서 기반마다의 관문과 η의 상태를 낸다(`eta.calibration_record`의 꼴).

    `given`은 준 세계와 일반 글의 sha256이다(`given_sources`). `base`와 `ctx`의 shard가 없는 기반은
    None이다. 재는 쪽의 오류가 있으면 `MeasurementError`다.
    """
    measured_sources(settings, world, runs, given)
    found = {}
    for base in settings.record["bases"]:
        control_key = shard.Key(base, world.id, "control", None, None)
        text_key = shard.Key(base, None, "general-text", None, None)
        for key in (control_key, text_key):
            if key in runs.invalid:
                raise eta_rules.MeasurementError(f"{shard_name(key)}: {runs.invalid[key]}")
        if control_key not in runs.finished:
            found[base] = None
            continue

        def read(key: shard.Key) -> ShardData:
            shard_world = None if key.world is None else world
            eta = None if key.eta is None else eta_rules.decimal_text(Decimal(repr(key.eta)))
            data = read_shard(settings, key, runs.finished[key], eta, shard_world)
            if data.problems:
                raise eta_rules.MeasurementError("; ".join(data.problems))
            return data

        gate = eta_rules.gate(world, read(control_key).answers)
        found[base] = eta_rules.calibration_record(gate, {})
        if gate.conditions and not settings.record["rehearsal"]:
            # η를 고르지 않아도 낸 shard에는 같은 대조를 한다.
            for key in sorted(runs.finished, key=shard_name):
                if key.base == base and key.world in (None, world.id):
                    read(key)
            continue
        results = {k: {} for k in settings.record["k"]}
        writes = [
            key
            for key in runs.finished
            if (key.base, key.world, key.kind) == (base, world.id, "write") and key.k in results
        ]
        for key in runs.invalid:
            if (key.base, key.world, key.kind) == (base, world.id, "write"):
                raise eta_rules.MeasurementError(f"{shard_name(key)}: {runs.invalid[key]}")
        if writes:
            if text_key not in runs.finished:
                raise eta_rules.Incomplete(f"{base}: the empty branch has no general text")
            empty = stats.nll_total(read(text_key).general_text)
            if empty is None:
                raise eta_rules.Incomplete(f"{base}: the text of the empty branch is not complete")
        for key in sorted(writes, key=lambda key: (key.k, key.eta)):
            value = Decimal(repr(key.eta))
            text = eta_rules.decimal_text(value)
            data = read(key)
            branches = {
                piece: ids.branch_id(
                    ids.parse_piece_id(piece)[0],
                    base,
                    settings.record["branch"]["site"],
                    eta_rules.write_hash(settings.record["write_settings"], text),
                    key.k,
                    world.plan["seeds"]["init_seed"],
                    f"solo-p{ids.parse_piece_id(piece)[1]}",
                )
                for piece in world.main
            }
            results[key.k][value] = eta_rules.candidate(
                world, value, branches, data.metas, data.answers, data.general_text, empty
            )
        found[base] = eta_rules.calibration_record(gate, results)
    return found


def calibration_file(
    settings: Settings, world: World, runs: Runs, bases: Mapping, given: Mapping[str, str]
) -> dict:
    """커밋할 보정 결과 파일의 내용(형식은 settings.py). 시각이나 폴더의 이름을 넣지 않는다.

    세계나 일반 글의 sha256을 적은 shard가 하나도 없으면 `MeasurementError`다.
    """
    record, sources = settings.record, measured_sources(settings, world, runs, given)
    if missing := {"world_sha256", "general_text_sha256"} - set(sources):
        raise eta_rules.MeasurementError(f"{sorted(missing)}을(를) 적은 shard가 없다")
    return {
        "format": formats.CALIBRATION_FORMAT,
        "rehearsal": record["rehearsal"],
        "settings_sha256": settings.sha256,
        "code_sha256": record["code_sha256"],
        "world": world.id,
        **sources,
        "models": {
            base: {"revision": one["revision"], "files": dict(one["files"])}
            for base, one in record["bases"].items()
        },
        "write_settings": formats.without_eta(record["write_settings"]),
        "bases": dict(bases),
    }
