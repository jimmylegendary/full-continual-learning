"""BS-1(천장)과 BS-2(바닥): 근거를 주었을 때와 주지 않았을 때의 정답률.

모델은 제품의 어댑터로만 부르고 채점은 제품의 함수로만 한다. 채점의 단위(호출)는 (세계, 줄, 읽기 방식)
하나다. 줄은 다섯이다.

- `evidence`: BS-1의 본줄. 문항의 근거 글 하나만 준다. revise는 고쳐진 옛 문장까지 준다
- `evidence-min`: BS-1의 곁줄. revise에 옛 문장을 빼고 준다
- `no-evidence`: BS-2 (가). 정보 없이 묻는다
- `unrelated`: BS-2 (나). 근거와 무관한 조각만 같은 수로 준다
- `prior-only`: BS-2 (다). (가)의 답에 든 사전 점수만으로 고른다. 모델을 더 부르지 않는다
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from experiments.p0.spike import worlds as materials
from experiments.p0.spike.records import reason_text
from experiments.p0.spike.stats import INTERVAL_NOTE, interval, number, pool, table
from experiments.p0.spike.worlds import RENDERING, TIER, TYPES, World
from fcl.bench.arms.adapter import TransformerAdapter
from fcl.bench.data.replay import ReplayError
from fcl.contracts import scoring, vocab
from fcl.contracts.adapter import Answer, Meter, SessionSpec, SourcePiece
from fcl.contracts.canon import root_id, sha256_hex
from fcl.contracts.errors import FormatError
from fcl.contracts.files import ItemRecord, Question
from fcl.contracts.scoring import Prediction, RunState, Scored, choice_pmi_pick

MODES = ("gen", "choice-gen", "choice-pmi")
GROUP = "transformer"
EVIDENCE, EVIDENCE_MIN = "evidence", "evidence-min"
NO_EVIDENCE, UNRELATED, PRIOR_ONLY = "no-evidence", "unrelated", "prior-only"
_FLOOR_LINES = {
    NO_EVIDENCE: ((NO_EVIDENCE, MODES), (PRIOR_ONLY, ("choice-pmi",))),
    UNRELATED: ((UNRELATED, MODES),),
}
NOTHING_ASKED = "물은 문항 없음"
NOT_PICKED = "고르지 못함"
ALL_TYPES = "전체"
REVISE_MIN = "revise(옛 문장 없음)"
CHANCE = "1/5"  # 후보 다섯에서 아무거나 고를 때. 선택지를 보여 주는 두 방식(choice-gen, choice-pmi)에 적는다

Asked = tuple[ItemRecord, Answer]


class SavedValueError(ValueError):
    """part에 저장된 BS-1·BS-2 채점 값이 그 호출의 근거와 맞지 않는다."""


def _ceiling_lines(rendering: str, *, quick: bool) -> tuple[str, ...]:
    return (EVIDENCE, EVIDENCE_MIN) if rendering == RENDERING and not quick else (EVIDENCE,)


def _call_id(seed: int, rendering: str, line: str, mode: str) -> str:
    return f"{seed}-{rendering}-{line}-{mode}"


def _normalize_worlds_by_seed(
    worlds_by_seed: Mapping[int, materials.World], seeds: Collection[int], part_path: str,
) -> dict[int, materials.World]:
    if not isinstance(worlds_by_seed, Mapping):
        raise SavedValueError(f"{part_path}: prepared worlds are not an object")
    expected = set(seeds)
    if not expected:
        raise SavedValueError(f"{part_path}: no prepared world seeds")
    found = {}
    for raw_seed, world in worlds_by_seed.items():
        if type(raw_seed) is not int:
            raise SavedValueError(f"{part_path}: invalid prepared world seed {raw_seed!r}")
        seed = raw_seed
        if seed not in expected or seed in found:
            raise SavedValueError(f"{part_path}: unexpected or duplicate prepared world {seed}")
        if not isinstance(world, materials.World) or world.seed != seed:
            raise SavedValueError(f"{part_path}: prepared world key does not match seed={seed}")
        if not isinstance(world.world_hash, str) or not world.world_hash:
            raise SavedValueError(f"{part_path}: prepared world {seed} has no world hash")
        found[seed] = world
    if missing := sorted(expected - set(found)):
        raise SavedValueError(f"{part_path}: missing prepared worlds for seeds {missing}")
    return found


def _check_prepared_world_hashes(
    world_hashes: Mapping, worlds_by_seed: Mapping[int, materials.World], outcome: str,
    part_path: str,
) -> None:
    found = set()
    for raw_seed, world_hash in world_hashes.items():
        if not isinstance(raw_seed, str) or not raw_seed.isdecimal():
            raise SavedValueError(f"{part_path}: invalid world hash seed {raw_seed!r}")
        seed = int(raw_seed)
        if seed not in worlds_by_seed or seed in found:
            raise SavedValueError(f"{part_path}: world hash has an unexpected or duplicate seed={seed}")
        if not isinstance(world_hash, str) or not world_hash:
            raise SavedValueError(f"{part_path}: missing world hash for seed={seed}")
        if world_hash != worlds_by_seed[seed].world_hash:
            raise SavedValueError(f"{part_path}: world hash differs from prepared world for seed={seed}")
        found.add(seed)
    if outcome == "ok" and found != set(worlds_by_seed):
        raise SavedValueError(
            f"{part_path}: world hashes do not cover the prepared world seeds "
            f"(missing={sorted(set(worlds_by_seed) - found)})"
        )


def validate_saved_value(
    part: Mapping, part_path: str, seeds: Collection[int], *,
    selected_items_by_seed: Mapping | None = None,
    worlds_by_seed: Mapping[int, materials.World] | None = None,
) -> None:
    """저장된 BS-1·BS-2 구조와 표본 집합을 확인한다. 준비 세계와 표본을 받으면 BS-2 pick을 재생한다."""
    value = part["value"]
    if not isinstance(value, Mapping):
        raise SavedValueError(f"{part_path}: value is not an object")
    world_hashes = part.get("world_hashes")
    if not isinstance(world_hashes, Mapping):
        raise SavedValueError(f"{part_path}: world_hashes is not an object")
    calls = value.get("scored_calls")
    if not isinstance(calls, list):
        raise SavedValueError(f"{part_path}: scored_calls is not an array")
    outcome = part["outcome"]
    prepared_worlds = (
        _normalize_worlds_by_seed(worlds_by_seed, seeds, part_path)
        if worlds_by_seed is not None else None
    )
    if prepared_worlds is not None:
        _check_prepared_world_hashes(world_hashes, prepared_worlds, outcome, part_path)

    stage, item, config = part["stage"], part["item"], part["config"]
    if item == "BS-1" and stage in ("quick", "long") and config in bs1_configs(stage, small=False):
        quick = stage == "quick"
        rendering = RENDERING if quick else config
        lines = tuple((line, MODES) for line in _ceiling_lines(rendering, quick=quick))
    elif item == "BS-2" and stage == "long" and config in _FLOOR_LINES:
        rendering, lines = RENDERING, _FLOOR_LINES[config]
    else:
        raise SavedValueError(f"{part_path}: unknown scoring part configuration")

    pairs = {(line, mode) for line, modes in lines for mode in modes}
    seen = set()
    mode_groups: dict[tuple[int, str], list[Mapping]] = {}
    for index, call in enumerate(calls):
        if not isinstance(call, Mapping):
            raise SavedValueError(f"{part_path}: scored_calls[{index}] is not an object")
        seed, rendered = call.get("seed"), call.get("rendering")
        line, mode = call.get("line"), call.get("mode")
        context = (
            f"{part_path}: seed={seed!r} rendering={rendered!r} line={line!r} mode={mode!r}"
        )
        if type(seed) is not int or seed not in seeds:
            raise SavedValueError(f"{context}: unexpected seed")
        if not isinstance(line, str) or not isinstance(mode, str) or (line, mode) not in pairs:
            raise SavedValueError(f"{context}: unexpected line/mode for this part")
        _validate_saved_call(call, context)
        result = call["result"]
        if result is not None:
            world_hash = world_hashes.get(str(seed))
            if not isinstance(world_hash, str) or not world_hash:
                raise SavedValueError(f"{context}: missing world hash for seed={seed}")
            if result["world_hash"] != world_hash:
                raise SavedValueError(f"{context}: result.world_hash differs from part world hash")
        elif item == "BS-2" and config == UNRELATED:
            if call.get("note") != NOTHING_ASKED:
                raise SavedValueError(f"{context}: an empty unrelated call needs note={NOTHING_ASKED!r}")
            if call.get("predictions") != []:
                raise SavedValueError(f"{context}: an empty unrelated call must have empty predictions")
        if rendered != rendering:
            raise SavedValueError(f"{context}: expected rendering={rendering!r} for this part")
        key = (seed, rendered, line, mode)
        if key in seen:
            raise SavedValueError(f"{context}: duplicate scored call")
        seen.add(key)
        group = line if item == "BS-1" else config
        mode_groups.setdefault((seed, group), []).append(call)

    if item == "BS-1" and "rendering" in value and value["rendering"] != rendering:
        raise SavedValueError(f"{part_path}: value.rendering should be {rendering!r}")
    if outcome == "ok":
        expected = {(seed, rendering, line, mode) for seed in seeds for line, mode in pairs}
        if missing := sorted(expected - seen):
            raise SavedValueError(
                f"{part_path}: missing scored calls (seed, rendering, line, mode): {missing}"
            )
        for seed in seeds:
            world_hash = world_hashes.get(str(seed))
            if not isinstance(world_hash, str) or not world_hash:
                raise SavedValueError(f"{part_path}: missing world hash for seed={seed}")

    if item == "BS-1":
        if outcome == "ok":
            totals = {}
            for field in ("pairs", "revise_without_old_text", "revise_same_text"):
                total = value.get(field)
                if type(total) is not int or total < 0:
                    raise SavedValueError(f"{part_path}: {field} must be a non-negative integer")
                totals[field] = total
            if totals["pairs"] == 0:
                raise SavedValueError(f"{part_path}: pairs must be positive")
            asked_pairs = sum(call["asked"] for call in calls if call["mode"] == MODES[0])
            if totals["pairs"] != asked_pairs:
                raise SavedValueError(
                    f"{part_path}: pairs mismatch: asked={asked_pairs}, stored={totals['pairs']}"
                )
            if any(call["asked"] == 0 for call in calls):
                raise SavedValueError(f"{part_path}: a successful BS-1 call is empty")
    elif config == NO_EVIDENCE:
        if outcome == "ok" and any(call["asked"] == 0 for call in calls):
            raise SavedValueError(f"{part_path}: a successful no-evidence call is empty")

    for (seed, group), found in mode_groups.items():
        description = f"line={group!r}" if item == "BS-1" else f"{config} modes"
        _check_same_asked_items(found, f"{part_path}: seed={seed} {description}")

    if item == "BS-1" and stage == "long" and rendering == RENDERING and outcome == "ok":
        _check_revise_lines(value, mode_groups, seeds, part_path)
    if item == "BS-2" and config == UNRELATED:
        if prepared_worlds is not None and selected_items_by_seed is None:
            raise SavedValueError(
                f"{part_path}: selected_items_by_seed is required with prepared worlds"
            )
        selected_items = (
            selected_items_by_seed
            if selected_items_by_seed is not None
            else value.get("selected_items_by_seed")
        )
        _check_unrelated_picks(
            value.get("picks"), calls, seeds, outcome, part_path, selected_items,
            prepared_worlds, value.get("selected_items_by_seed"),
        )


def _check_revise_lines(
    value: Mapping, mode_groups: Mapping[tuple[int, str], Sequence[Mapping]],
    seeds: Collection[int], part_path: str,
) -> None:
    def revise_ids(call: Mapping) -> set[str]:
        return {row["item_id"] for row in call["result"]["items"] if row["type"] == "revise"}

    revise_count = 0
    for seed in sorted(seeds):
        main = mode_groups[seed, EVIDENCE]
        side = mode_groups[seed, EVIDENCE_MIN]
        expected = revise_ids(main[0])
        if any(revise_ids(call) != expected for call in main[1:]) or any(
            set(call["hops"]) != expected or revise_ids(call) != expected for call in side
        ):
            raise SavedValueError(
                f"{part_path}: seed={seed} evidence-min must ask exactly the evidence revise items"
            )
        revise_count += len(expected)
    if not 0 <= value["revise_without_old_text"] <= value["revise_same_text"] <= revise_count:
        raise SavedValueError(
            f"{part_path}: expected 0 <= revise_without_old_text <= revise_same_text <= "
            f"evidence revise count ({revise_count})"
        )


def _check_unrelated_picks(
    picks: object, calls: Sequence[Mapping], seeds: Collection[int], outcome: str, part_path: str,
    selected_items: object, worlds_by_seed: Mapping[int, materials.World] | None,
    saved_selected_items: object,
) -> None:
    if picks is None and outcome == "oom":
        picks = []
    if not isinstance(picks, list):
        raise SavedValueError(f"{part_path}: picks is not an array")

    expected = _normalize_selected_items(selected_items, seeds, part_path)
    if worlds_by_seed is not None:
        if set(expected) != set(worlds_by_seed):
            raise SavedValueError(f"{part_path}: selected items do not match the prepared world seeds")
        for seed, item_ids in expected.items():
            try:
                world_items = worlds_by_seed[seed].items
                if any(item_id not in world_items for item_id in item_ids):
                    raise SavedValueError(
                        f"{part_path}: selected items include an item outside prepared world {seed}"
                    )
            except SavedValueError:
                raise
            except (AttributeError, KeyError, OSError, TypeError, ValueError, FormatError) as error:
                raise SavedValueError(
                    f"{part_path}: cannot read prepared world {seed} ({type(error).__name__})"
                ) from None

    expected_keys = {(seed, item_id) for seed, item_ids in expected.items() for item_id in item_ids}
    successful: dict[int, set[str]] = {}
    seen = set()
    held_by_seed = {}
    for index, pick in enumerate(picks):
        context = f"{part_path}: picks[{index}]"
        if not isinstance(pick, Mapping):
            raise SavedValueError(f"{context}: pick is not an object")
        seed, item_id = pick.get("seed"), pick.get("item_id")
        if type(seed) is not int or seed not in seeds or not isinstance(item_id, str) or not item_id:
            raise SavedValueError(f"{context}: invalid seed or item_id")
        if (seed, item_id) in seen:
            raise SavedValueError(f"{context}: duplicate pick for seed={seed}, item_id={item_id}")
        seen.add((seed, item_id))
        if (seed, item_id) not in expected_keys:
            raise SavedValueError(
                f"{context}: unrelated picks differ from the selected item set "
                f"(unexpected={(seed, item_id)!r})"
            )
        discarded = pick.get("discarded")
        if type(discarded) is not int or discarded < 0:
            raise SavedValueError(f"{context}: discarded must be a non-negative integer")
        if "piece_ids" not in pick:
            raise SavedValueError(f"{context}: missing piece_ids")
        piece_ids, note = pick["piece_ids"], pick.get("note")
        if piece_ids is None:
            if note != NOT_PICKED:
                raise SavedValueError(f"{context}: a failed pick needs note={NOT_PICKED!r}")
        elif (
            not isinstance(piece_ids, list) or not piece_ids
            or any(not isinstance(piece_id, str) or not piece_id for piece_id in piece_ids)
            or len(piece_ids) != len(set(piece_ids))
            or note is not None
        ):
            raise SavedValueError(f"{context}: invalid successful pick")
        else:
            successful.setdefault(seed, set()).add(item_id)
        if worlds_by_seed is not None:
            world = worlds_by_seed[seed]
            try:
                item = world.items[item_id]
                held = held_by_seed.get(seed)
                if held is None:
                    held = [
                        (piece.piece_id, world.stmts[piece.piece_id])
                        for piece in world.pieces
                    ]
                    held_by_seed[seed] = held
                expected_pick = pick_unrelated(
                    item, held,
                    lambda stmts, world=world, item_id=item_id: world.answer_from(item_id, stmts),
                )
            except (AttributeError, KeyError, OSError, TypeError, ValueError, FormatError) as error:
                raise SavedValueError(
                    f"{context}: cannot replay prepared world pick ({type(error).__name__})"
                ) from None
            expected_piece_ids = (
                None if expected_pick.piece_ids is None else list(expected_pick.piece_ids)
            )
            expected_note = NOT_PICKED if expected_piece_ids is None else None
            if (piece_ids, discarded, note) != (
                expected_piece_ids, expected_pick.discarded, expected_note
            ):
                raise SavedValueError(f"{context}: pick differs from prepared world replay")

    if outcome == "ok" and seen != expected_keys:
        missing = sorted(expected_keys - seen)
        unexpected = sorted(seen - expected_keys)
        raise SavedValueError(
            f"{part_path}: unrelated picks differ from the selected item set "
            f"(missing={missing}, unexpected={unexpected})"
        )

    if worlds_by_seed is not None and saved_selected_items is not None:
        saved = _normalize_selected_items(
            saved_selected_items, seeds, part_path, allow_missing=outcome == "oom"
        )
        for seed, item_ids in saved.items():
            if item_ids != expected[seed]:
                raise SavedValueError(
                    f"{part_path}: saved selected items differ from the prepared sample for seed={seed}"
                )
        if outcome == "ok" and set(saved) != set(expected):
            raise SavedValueError(f"{part_path}: saved selected items omit a prepared world")

    for call in calls:
        seed, mode = call["seed"], call["mode"]
        if set(call["hops"]) != successful.get(seed, set()):
            raise SavedValueError(
                f"{part_path}: seed={seed} mode={mode!r} unrelated calls must match successful picks"
            )


def _normalize_selected_items(
    selected_items: object, seeds: Collection[int], part_path: str, *, allow_missing: bool = False,
) -> dict[int, list[str]]:
    if not isinstance(selected_items, Mapping):
        raise SavedValueError(f"{part_path}: selected_items_by_seed is not an object")

    expected_seeds = set(seeds)
    if not expected_seeds:
        raise SavedValueError(f"{part_path}: no selected seeds")
    found: dict[int, list[str]] = {}
    for raw_seed, raw_item_ids in selected_items.items():
        if type(raw_seed) is int:
            seed = raw_seed
        elif isinstance(raw_seed, str) and raw_seed.isdecimal():
            seed = int(raw_seed)
        else:
            raise SavedValueError(f"{part_path}: invalid selected seed {raw_seed!r}")
        if seed not in expected_seeds or seed in found:
            raise SavedValueError(f"{part_path}: unexpected or duplicate selected seed {seed}")
        if not isinstance(raw_item_ids, Collection) or isinstance(raw_item_ids, (str, bytes)):
            raise SavedValueError(f"{part_path}: selected item IDs for seed={seed} are not a collection")
        item_ids = list(raw_item_ids)
        if (
            not item_ids
            or any(not isinstance(item_id, str) or not item_id for item_id in item_ids)
            or len(item_ids) != len(set(item_ids))
        ):
            raise SavedValueError(f"{part_path}: invalid selected item IDs for seed={seed}")
        found[seed] = item_ids

    missing = sorted(expected_seeds - set(found))
    if missing and not allow_missing:
        raise SavedValueError(f"{part_path}: missing selected items for seeds {missing}")
    return found


def _check_same_asked_items(calls: Sequence[Mapping], context: str) -> None:
    """같은 세계에서 여러 방식이 실제로 물은 문항 집합과 수가 같은가."""
    if len(calls) < 2:
        return
    expected = (set(calls[0]["hops"]), calls[0]["asked"])
    if any((set(call["hops"]), call["asked"]) != expected for call in calls[1:]):
        raise SavedValueError(f"{context}: modes do not ask the same items")


def _validate_saved_call(call: Mapping, context: str) -> None:
    asked = call.get("asked")
    if type(asked) is not int or asked < 0:
        raise SavedValueError(f"{context}: asked must be a non-negative integer")
    hops = call.get("hops")
    if not isinstance(hops, Mapping):
        raise SavedValueError(f"{context}: hops is not an object")
    if "result" not in call:
        raise SavedValueError(f"{context}: result is missing")
    result = call["result"]
    if result is None:
        if asked != 0:
            raise SavedValueError(f"{context}: asked mismatch: result is empty, stored={asked}")
        if hops:
            raise SavedValueError(
                f"{context}: hops key mismatch: result item IDs are empty, extra IDs={sorted(hops)}"
            )
        return

    try:
        scoring.check_result(result)
    except (FormatError, KeyError, TypeError, ValueError) as error:
        raise SavedValueError(
            f"{context}: invalid scorer result ({type(error).__name__}: {error})"
        ) from None

    if asked == 0:
        raise SavedValueError(f"{context}: a scored result has no asked items")

    for field in ("rendering", "mode"):
        if result[field] != call.get(field):
            raise SavedValueError(f"{context}: result.{field}={result[field]!r} differs from call")
    expected_run_id = _call_id(call["seed"], call["rendering"], call["line"], call["mode"])
    if result["run_id"] != expected_run_id:
        raise SavedValueError(
            f"{context}: result.run_id={result['run_id']!r}, expected {expected_run_id!r}"
        )

    items = result["items"]
    ids = [item["item_id"] for item in items]
    if len(set(ids)) != len(ids):
        repeated = sorted(item_id for item_id in set(ids) if ids.count(item_id) > 1)
        raise SavedValueError(f"{context}: duplicate result item IDs={repeated}")
    expected_ids, found_ids = set(ids), set(hops)
    missing, extra = sorted(expected_ids - found_ids), sorted(found_ids - expected_ids)
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing IDs={missing}")
        if extra:
            details.append(f"extra IDs={extra}")
        raise SavedValueError(f"{context}: hops key mismatch: " + ", ".join(details))
    for item_id in sorted(expected_ids):
        depth = hops[item_id]
        if type(depth) is not int or depth <= 0:
            raise SavedValueError(
                f"{context}: invalid depth for item_id={item_id}: {depth!r}; expected positive integer"
            )

    if asked != len(items):
        raise SavedValueError(
            f"{context}: asked mismatch: hop-derived={len(items)}, stored={asked}"
        )


# --- 묻기 ---------------------------------------------------------------------------


def ask(
    backend, meter: Meter, arm: str, pieces: Iterable[SourcePiece], question: Question, mode: str
) -> Answer:
    """새 세션에 조각을 넣고 한 번 묻는다."""
    place = backend.spec
    session = SessionSpec(
        group=GROUP, base=f"local:{place.model_id}", arm=arm, state_dir="", run_dir="",
        device=place.device, dtype=place.dtype, served_w=place.served_w, seeds={}, budget={},
    )  # fmt: skip
    adapter = TransformerAdapter()
    adapter.open_session(session, backend, meter)
    for piece in pieces:
        adapter.feed_piece(piece)
    with meter.using(item_or_piece_id=question.item_id):
        return adapter.ask(question, mode)


def text_piece(text: str, rendering: str = RENDERING) -> SourcePiece:
    return SourcePiece(root_id(None, text), rendering, text)


def ask_with_text(
    context, item_id: str, world: World, text: str, mode: str, rendering: str = RENDERING
) -> Answer:
    """글 하나만 조각으로 주고 묻는다."""
    question = world.question(item_id, mode)
    return ask(
        context.backend, context.meter, "ctx-full", [text_piece(text, rendering)], question, mode
    )


# --- 채점 ---------------------------------------------------------------------------


def to_prediction(item_id: str, answer: Answer, tier: str = TIER) -> Prediction:
    record = answer.to_record()
    return Prediction.from_record(
        {
            "item_id": item_id,
            "tier": tier,
            **{
                name: record[name]
                for name in ("raw_text", "retry_texts", "response_kind", "logprobs_by_option",
                             "ask_back_struct")
            },
        }  # fmt: skip
    )


def score_call(
    world: World, line: str, mode: str, asked: Sequence[Asked], *, rendering: str = RENDERING
) -> dict:
    """한 세계의 한 줄을 한 읽기 방식으로 물은 것의 채점."""
    call = {
        "seed": world.seed, "rendering": rendering, "line": line, "mode": mode, "asked": len(asked),
    }
    if not asked:
        return {**call, "note": NOTHING_ASKED, "result": None, "hops": {}, "predictions": []}
    # 판정하지 않는다: status와 grade가 그 자리다
    state = RunState(
        run_id=_call_id(world.seed, rendering, line, mode), mode=mode, rendering=rendering,
        status="NOT RUN", grade=0, world_hash=world.world_hash,
    )  # fmt: skip
    tiers = [world.tier_for(item.item_id, rendering) for item, _ in asked]
    predictions = [
        to_prediction(item.item_id, answer, tier)
        for (item, answer), tier in zip(asked, tiers, strict=True)
    ]
    scored = [
        Scored(item, given, scoring.match_prediction(item, given, world.person_names, state))
        for (item, _), given in zip(asked, predictions, strict=True)
    ]
    required: dict[str, list[str]] = {}
    for (item, _), tier in zip(asked, tiers, strict=True):
        required.setdefault(tier, []).append(item.item_id)
    result = scoring.aggregate(state, scored, required=required)
    return {
        **call, "note": None, "result": result,
        "hops": {item.item_id: item.hops for item, _ in asked},
        "predictions": [given.to_record() for given in predictions],
    }  # fmt: skip


def prior_only(answer: Answer) -> Answer:
    """사전 점수가 가장 큰 후보를 고르게 바꾼 답. 채점은 조건부에서 사전을 뺀 값이 큰 것을 고른다."""
    if answer.logprobs_by_option is None:
        return answer
    scores = [
        {**entry, "ll_cond_sum": entry["ll_prior_sum"], "ll_prior_sum": 0.0}
        for entry in answer.logprobs_by_option
    ]
    return replace(answer, logprobs_by_option=scores)


# --- 무관한 조각 고르기 ----------------------------------------------------------------


@dataclass(frozen=True)
class Pick:
    """고른 조각의 id(원래 순서). 받은 묶음이 없으면 None이다."""

    piece_ids: tuple[str, ...] | None
    discarded: int  # 버린 묶음의 수


def pick_unrelated(
    item: ItemRecord,
    pieces: Sequence[tuple[str, Collection[str]]],
    answer_from: Callable[[Sequence[str]], str | None],
) -> Pick:
    """근거 조각과 같은 수의 무관한 조각.

    `pieces`는 in 칸의 (조각 id, 문장 id들)이고 `answer_from`은 문장들만 알 때의 답이다(정해지지 않으면
    None). 근거, 고쳐진 문장, 옛 값을 떠올리는 문장이 든 조각을 뺀 뒤 문항마다 정해진 차례로 묶어, 답을
    정하지 못하는 첫 묶음을 받는다. 근거가 없어도 다른 문장이 같은 답을 정할 수 있기 때문이다.
    """
    evidence = set(item.evidence_stmts)
    related = evidence | {*item.superseded_stmts, *item.anti_stmts}
    size = sum(bool(evidence & set(stmts)) for _, stmts in pieces)
    if not size:
        raise ValueError(f"item {item.item_id}: no piece of the cell holds its evidence")
    places = [place for place, (_, stmts) in enumerate(pieces) if not related & set(stmts)]
    places.sort(key=lambda place: sha256_hex(f"{item.item_id}\n{pieces[place][0]}".encode()))
    discarded = 0
    for start in range(0, len(places) - size + 1, size):
        group = sorted(places[start : start + size])
        try:
            decided = answer_from([stmt for place in group for stmt in pieces[place][1]])
        except ReplayError:
            decided = True
        if decided is None:
            return Pick(tuple(pieces[place][0] for place in group), discarded)
        discarded += 1
    return Pick(None, discarded)


# --- 재기 ---------------------------------------------------------------------------


def measure_evidence(context) -> dict:
    """BS-1의 자식 하나. 빠른 단계는 obs의 앞 문항만, 긴 단계는 obs 또는 doc다."""
    quick = context.child.stage == "quick"
    rendering = RENDERING if quick else context.child.config
    if rendering not in vocab.RENDERINGS:
        raise ValueError(f"unknown BS-1 rendering: {rendering}")
    context.open("float32")
    calls, pairs, without_old, same_text = [], 0, 0, 0
    for world in context.worlds:
        lines: dict[str, list[tuple[ItemRecord, str]]] = {
            line: [] for line in _ceiling_lines(rendering, quick=quick)
        }
        for item in world.chosen(first_only=quick):
            least, with_old = world.evidence(item.item_id, rendering)
            text = least
            if item.type == "revise":
                without_old += with_old is None
                text = least if with_old is None else with_old
                same_text += text == least  # 옛 문장이 근거 문장과 한 조각에 있으면 두 글이 같다
                if EVIDENCE_MIN in lines:
                    lines[EVIDENCE_MIN].append((item, least))
            lines[EVIDENCE].append((item, text))
        for line, given in lines.items():
            pairs += len(given)
            for mode in MODES if given else ():
                asked = [
                    (item, ask_with_text(context, item.item_id, world, text, mode, rendering))
                    for item, text in given
                ]
                calls.append(score_call(world, line, mode, asked, rendering=rendering))
        print(f"world {world.seed}: done", flush=True)
    return {
        "rendering": rendering,
        "pairs": pairs,
        "revise_without_old_text": without_old,
        "revise_same_text": same_text,
        "scored_calls": calls,
    }


def measure_floor(context) -> dict:
    """BS-2의 자식 하나: 근거 없음(과 정답 prior), 또는 무관한 조각만."""
    context.open("float32")
    calls, picks = [], []
    for world in context.worlds:
        items = world.chosen()
        if context.child.config == NO_EVIDENCE:
            calls += _no_evidence(context, world, items)
        else:
            calls += _unrelated(context, world, items, picks)
        print(f"world {world.seed}: done", flush=True)
    value = {"scored_calls": calls, "picks": picks or None}
    if context.child.config == UNRELATED:
        value["selected_items_by_seed"] = {
            str(world.seed): [item.item_id for item in world.chosen()]
            for world in context.worlds
        }
    return value


def _no_evidence(context, world: World, items: Sequence[ItemRecord]) -> list[dict]:
    calls = []
    for mode in MODES:
        asked = [
            (item, ask(context.backend, context.meter, "base", [],
                       world.question(item.item_id, mode), mode))
            for item in items
        ]  # fmt: skip
        calls.append(score_call(world, NO_EVIDENCE, mode, asked))
    # 마지막에 물은 것이 choice-pmi다
    weighed = [(item, prior_only(answer)) for item, answer in asked]
    calls.append(score_call(world, PRIOR_ONLY, "choice-pmi", weighed))
    return calls


def _unrelated(
    context, world: World, items: Sequence[ItemRecord], picks: list[dict]
) -> list[dict]:
    held = [(piece.piece_id, world.stmts[piece.piece_id]) for piece in world.pieces]
    given: list[tuple[ItemRecord, list[SourcePiece]]] = []
    for item in items:
        found = pick_unrelated(
            item, held, lambda stmts, item_id=item.item_id: world.answer_from(item_id, stmts)
        )
        picks.append(
            {
                "seed": world.seed, "item_id": item.item_id,
                "piece_ids": None if found.piece_ids is None else list(found.piece_ids),
                "discarded": found.discarded,
                "note": NOT_PICKED if found.piece_ids is None else None,
            }  # fmt: skip
        )
        if found.piece_ids is not None:
            chosen = set(found.piece_ids)
            pieces = [
                SourcePiece.from_payload({"kind": RENDERING, **piece.to_record()})
                for piece in world.pieces
                if piece.piece_id in chosen
            ]
            given.append((item, pieces))
    return [
        score_call(
            world, UNRELATED, mode,
            [(item, ask(context.backend, context.meter, "ctx-full", pieces,
                        world.question(item.item_id, mode), mode)) for item, pieces in given],
        )
        for mode in MODES
    ]  # fmt: skip


# --- 계획 ---------------------------------------------------------------------------


def bs1_configs(stage: str, small: bool) -> tuple[str, ...]:
    return ("first",) if stage == "quick" else vocab.RENDERINGS


def bs1_counts(stage: str, config: str, small: bool) -> dict:
    n_worlds, per_type = materials.world_count(small), materials.items_per_type(small)
    if stage == "quick":
        return {"pairs": n_worlds * len(TYPES)}
    if config == RENDERING:
        return {"pairs": n_worlds * per_type * (len(TYPES) + 1)}  # 더한 하나는 revise의 곁줄
    return {"pairs": n_worlds * per_type * len(TYPES)}


def bs2_configs(stage: str, small: bool) -> tuple[str, ...]:
    return () if stage == "quick" else (NO_EVIDENCE, UNRELATED)


def bs2_counts(stage: str, config: str, small: bool) -> dict:
    return {"items": materials.world_count(small) * materials.items_per_type(small) * len(TYPES)}


# --- 합 -----------------------------------------------------------------------------


def tally(calls: Sequence[Mapping], types: Sequence[str], *, hops: int | None = None) -> dict:
    """한 줄, 한 읽기 방식의 호출들(세계마다 하나)에서 그 종류들의 합.

    문항마다 칸이 다를 수 있으므로 결과의 모든 칸을 더한다. `hops`를 주면 그 깊이의 문항만 센다.
    """
    excluded = ("unavailable", "INVALID")
    per_world, counts = [], dict.fromkeys(("format_fail", "hold_spurious", "unavailable"), 0)
    retried = asked = 0
    for call in calls:
        if call["result"] is None:
            per_world.append((0, 0))
            continue
        items = [item for item in call["result"]["items"] if item["type"] in types]
        if hops is not None:
            by_hop = call["hops"]
            items = [item for item in items if by_hop[item["item_id"]] == hops]
            right = sum(item["category"] == "correct" for item in items)
            total = sum(item["category"] not in excluded for item in items)
            per_world.append((right, total))
            for name in counts:
                counts[name] += sum(item["category"] == name for item in items)
        else:
            tiers = call["result"]["tiers"].values()
            per_world.append(
                (
                    sum(tier["by_type"][t]["correct"] for tier in tiers for t in types),
                    sum(tier["by_type"][t]["scored"] for tier in tiers for t in types),
                )
            )
            for name in counts:
                counts[name] += sum(
                    tier["by_type"][t]["categories"][name] for tier in tiers for t in types
                )
        asked += len(items)
        retried += sum(item["retried"] for item in items)
    without = sum(call["result"] is None for call in calls)
    return {
        **pool(per_world), "asked": asked, "retried": retried, **counts,
        "worlds_without_questions": without,
    }  # fmt: skip


def _calls(value: Mapping, line: str, mode: str) -> list[Mapping]:
    return [c for c in value["scored_calls"] if (c["line"], c["mode"]) == (line, mode)]


def _groups() -> list[tuple[str, tuple[str, ...]]]:
    return [*((kind, (kind,)) for kind in TYPES), (ALL_TYPES, TYPES)]


def _categories(value: Mapping, line: str, mode: str) -> dict[tuple[int, str], Mapping]:
    """(세계, 문항) → 그 문항의 결과."""
    return {
        (call["seed"], item["item_id"]): item
        for call in _calls(value, line, mode)
        if call["result"] is not None
        for item in call["result"]["items"]
    }


def paired_difference(first: Mapping, second: Mapping, types: Sequence[str]) -> dict:
    """두 쪽에서 모두 채점된 같은 문항만으로 낸 비율의 차(앞 − 뒤)."""
    excluded = ("unavailable", "INVALID")
    pairs = [
        (first[key]["category"] == "correct", second[key]["category"] == "correct")
        for key in sorted(first.keys() & second.keys())
        if first[key]["type"] in types
        and first[key]["category"] not in excluded
        and second[key]["category"] not in excluded
    ]
    right = [sum(side) for side in zip(*pairs, strict=True)] if pairs else [0, 0]
    return {
        "pairs": len(pairs),
        "bs1_correct": right[0],
        "bs2_correct": right[1],
        "difference": (right[0] - right[1]) / len(pairs) if pairs else None,
    }


def compare_answers(quick: Mapping, long: Mapping, mode: str) -> dict:
    """빠른 단계와 긴 단계가 같은 문항에 낸 답을 견준 수와 달라진 수.

    gen과 choice-gen은 최종 답 글로, choice-pmi는 고른 후보의 번호로 견준다.
    """

    def answers(value: Mapping) -> dict:
        found = {}
        for call in _calls(value, EVIDENCE, mode):
            for record in call["predictions"]:
                given = Prediction.from_record(record)
                scores = given.logprobs_by_option
                picked = None if scores is None else choice_pmi_pick(scores)
                answer = picked if mode == "choice-pmi" else given.final_text
                found[call["seed"], given.item_id] = (given.response_kind == "unavailable", answer)
        return found

    before, after = answers(quick), answers(long)
    same = before.keys() & after.keys()
    return {"compared": len(same), "changed": sum(before[key] != after[key] for key in same)}


# --- 결과 파일의 몸 --------------------------------------------------------------------


def absent(part: Mapping | None) -> str | None:
    """그 part에서 값을 쓰지 못하는 까닭. 쓸 수 있으면 None이다."""
    if part is None:
        return "돌지 않음"
    if part["outcome"] != "ok":
        return f"{part['outcome']}: {reason_text(part['reason'])}"
    return None


def _rows(
    value: Mapping,
    line: str,
    mode: str,
    groups,
    against: Mapping | None = None,
    *,
    rendering: str | None = None,
) -> list:
    rows = []
    for name, types in groups:
        row = {
            **({} if rendering is None else {"rendering": rendering}),
            "line": line, "mode": mode, "type": name,
            "chance": CHANCE if mode != "gen" else None,
            **tally(_calls(value, line, mode), types),
        }  # fmt: skip
        if against is not None:
            row["against_bs1"] = paired_difference(
                against, _categories(value, line, mode), types
            )
        rows.append(row)
    return rows


def _hop_rows(value: Mapping, line: str, mode: str, rendering: str) -> list:
    calls = _calls(value, line, mode)
    rows = []
    for kind in TYPES:
        depths = sorted(
            {
                call["hops"][item["item_id"]]
                for call in calls
                if call["result"] is not None
                for item in call["result"]["items"]
                if item["type"] == kind
            }
        )
        for depth in depths:
            rows.append(
                {
                    "rendering": rendering,
                    "line": line,
                    "mode": mode,
                    "type": kind,
                    "hops": depth,
                    "chance": CHANCE if mode != "gen" else None,
                    **tally(calls, (kind,), hops=depth),
                }
            )
    return rows


def summarize_bs1(results, stage: str) -> dict:
    """모델 → 줄들. 빠른 단계는 obs만이고 곁줄과 견줌이 없다. 긴 단계는 obs와 doc 둘이다."""
    renderings = (RENDERING,) if stage == "quick" else vocab.RENDERINGS
    counted = ("pairs", "revise_without_old_text", "revise_same_text")
    found = {}
    for label in results.labels:
        body: dict = {"no_value": {}, "rows": [], "by_hops": [], "by_rendering": {}}
        obs_part = None
        for rendering in renderings:
            config = "first" if stage == "quick" else rendering
            part = results.part(label, f"{stage}.BS-1.{config}")
            if rendering == RENDERING:
                obs_part = part
            if (missing := absent(part)) is not None:
                body["no_value"][rendering] = missing
                continue
            value = part["value"]
            body["by_rendering"][rendering] = {name: value[name] for name in counted}
            body["rows"] += [
                row
                for mode in MODES
                for row in _rows(value, EVIDENCE, mode, _groups(), rendering=rendering)
            ]
            if stage == "long" and rendering == RENDERING:
                side = [(REVISE_MIN, ("revise",))]
                body["rows"] += [
                    row
                    for mode in MODES
                    for row in _rows(value, EVIDENCE_MIN, mode, side, rendering=rendering)
                ]
            body["by_hops"] += [
                row for mode in MODES for row in _hop_rows(value, EVIDENCE, mode, rendering)
            ]
        if stage == "long":
            quick = results.part(label, "quick.BS-1.first")
            for name, side_missing in (("긴 단계", absent(obs_part)), ("빠른 단계", absent(quick))):
                if side_missing is not None:
                    body["quick_and_long"] = dict.fromkeys(MODES)
                    body["quick_and_long_reason"] = f"{name}: {side_missing}"
                    break
            else:
                body["quick_and_long"] = {
                    mode: compare_answers(quick["value"], obs_part["value"], mode)
                    for mode in MODES
                }
                body["quick_and_long_reason"] = None
        found[label] = body
    return {"models": found}


def summarize_bs2(results, stage: str) -> dict:
    found = {}
    for label in results.labels:
        ceiling = results.part(label, "long.BS-1.obs")
        no_ceiling = absent(ceiling)
        body: dict = {
            "no_value": {}, "rows": [], "picks": None,
            "against_bs1_reason": None if no_ceiling is None else f"BS-1: {no_ceiling}",
        }  # fmt: skip
        for config, lines in _FLOOR_LINES.items():
            part = results.part(label, f"long.BS-2.{config}")
            if (missing := absent(part)) is not None:
                body["no_value"][config] = missing
                continue
            for line, modes in lines:
                for mode in modes:
                    against = None
                    if no_ceiling is None:
                        against = _categories(ceiling["value"], EVIDENCE, mode)
                    rows = _rows(part["value"], line, mode, _groups(), against)
                    body["rows"] += [{"against_bs1": None, **row} for row in rows]
            if config == UNRELATED:
                picks = part["value"]["picks"]
                body["picks"] = {
                    "items": len(picks),
                    "not_picked": sum(pick["piece_ids"] is None for pick in picks),
                    "discarded_groups": sum(pick["discarded"] for pick in picks),
                }
        found[label] = body
    return {"models": found}


# --- 표 -----------------------------------------------------------------------------


def _counted(row: Mapping) -> list[str]:
    """맞은 수부터 unavailable까지의 칸. 두 표가 같이 쓴다."""
    left_out = row["worlds_without_score"]
    worlds = f"세계 {row['worlds_in_mean']}개" + (f", 채점된 문항 없음 {left_out}개" if left_out else "")
    return [
        f"{row['correct']} / {row['scored']} {interval(row['wilson95'])}",
        f"{number(row['world_mean'])} ({worlds})",
        *(str(row[name]) for name in ("format_fail", "retried", "hold_spurious", "unavailable")),
        row["chance"] or "-",
    ]


_COUNTED = (
    "맞은 수 / 채점된 수 [95% 구간] (이 실험의 집계)", "세계 평균", "형식 실패", "재질문", "보류",
    "unavailable", "무작위 기준",
)  # fmt: skip


def render_bs1(body: Mapping) -> list[str]:
    models = body["models"]
    lines = table(
        ("모델", "렌더링", "읽기 방식", "종류", *_COUNTED),
        (
            (label, row["rendering"], row["mode"], row["type"], *_counted(row))
            for label, found in models.items()
            for row in found["rows"]
        ),
    )
    lines += ["", f"- {INTERVAL_NOTE}"]
    lines.append(
        "- revise 줄과 전체 줄은 고쳐진 옛 문장까지 준 값이다. 곁줄은 obs에서만 옛 문장을 빼고 준 것이고 "
        "전체에 들지 않는다"
    )
    for label, found in models.items():
        for rendering, reason in found["no_value"].items():
            lines.append(f"- {label}, {rendering}: 값 없음 ({reason})")
        for rendering, counts in found["by_rendering"].items():
            if counts["revise_same_text"]:
                lines.append(
                    f"- {label}, {rendering}: 옛 문장까지 준 글과 뺀 글이 같은 revise 문항 "
                    f"{counts['revise_same_text']}개(그 가운데 옛 문장의 글이 따로 없는 것 "
                    f"{counts['revise_without_old_text']}개)"
                )
        if "quick_and_long" not in found:
            continue
        if found["quick_and_long_reason"] is not None:
            reason = found["quick_and_long_reason"]
            lines.append(f"- {label}: 빠른 단계와 긴 단계의 답을 견주지 않음 ({reason})")
            continue
        told = "; ".join(
            f"{mode} {pair['compared']}개 가운데 {pair['changed']}개가 다름"
            for mode, pair in found["quick_and_long"].items()
        )
        lines.append(f"- {label}: 빠른 단계와 긴 단계의 답: {told}")
    hop_rows = [
        (
            label, row["rendering"], row["mode"], row["type"], str(row["hops"]),
            f"{row['correct']} / {row['scored']} {interval(row['wilson95'])}",
            str(row["asked"]), row["chance"] or "-",
        )
        for label, found in models.items()
        for row in found.get("by_hops", ())
    ]
    if hop_rows:
        lines += [
            "",
            "### 추론 깊이별",
            "",
            *table(
                (
                    "모델", "렌더링", "읽기 방식", "종류", "깊이(hops)",
                    "맞은 수 / 채점된 수 [95% 구간] (이 실험의 집계)", "문항 수", "무작위 기준",
                ),
                hop_rows,
            ),
        ]
    return lines


_CONTROLS = {
    NO_EVIDENCE: "근거 없음", UNRELATED: "무관한 조각만", PRIOR_ONLY: "정답 prior만",
}  # fmt: skip


def _against(pair: Mapping | None) -> str:
    if pair is None:
        return "-"
    if not pair["pairs"]:
        return "짝 0"
    counts = f"{pair['bs1_correct']} − {pair['bs2_correct']}, 짝 {pair['pairs']}"
    return f"{pair['difference']:+.3f} ({counts})"


def render_bs2(body: Mapping) -> list[str]:
    models = body["models"]
    lines = table(
        ("모델", "대조", "읽기 방식", "종류", *_COUNTED, "BS-1 − BS-2"),
        (
            (label, _CONTROLS[row["line"]], row["mode"], row["type"], *_counted(row),
             _against(row["against_bs1"]))
            for label, found in models.items()
            for row in found["rows"]
        ),
    )  # fmt: skip
    lines += ["", f"- {INTERVAL_NOTE}"]
    lines.append(
        "- BS-1 − BS-2는 두 쪽에서 모두 채점된 같은 문항의 비율의 차이고, 괄호는 두 쪽의 맞은 수와 짝의 "
        "수다"
    )
    lines.append("- 정답 prior만은 근거 없음의 choice-pmi 답에 든 사전 점수로 고른 것이다(호출을 더하지 않음)")
    for label, found in models.items():
        for config, reason in found["no_value"].items():
            lines.append(f"- {label}, {_CONTROLS[config]}: 값 없음 ({reason})")
        if found["against_bs1_reason"] is not None:
            lines.append(f"- {label}: BS-1과의 차를 내지 않음 ({found['against_bs1_reason']})")
        if (picks := found["picks"]) is not None:
            lines.append(
                f"- {label}: 무관한 조각을 고르지 못한 문항 {picks['not_picked']}개(전체 "
                f"{picks['items']}개), 버린 묶음 {picks['discarded_groups']}개"
            )
    return lines
