"""합치기와 표: 결과 폴더의 run.json, parts/, endings.json만 읽어 BS 파일, spike.json, tables.md를 만든다.

부모와 `report` 명령이 같은 함수를 쓰므로 같은 폴더에서 나온 것은 bytes가 같다. 만든 시각처럼 부를 때마다
달라지는 값을 넣지 않는다. 계획한 목록과 parts/가 어긋나면 아무것도 만들지 않는다.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Collection, Mapping
from pathlib import Path

from experiments.p0.spike import reading, records, worlds
from experiments.p0.spike.plan import QUICK
from experiments.p0.spike.registry import ITEMS
from experiments.p0.spike.stats import table
from fcl.contracts.canon import json_bytes
from fcl.contracts.errors import FormatError

SPIKE_SCHEMA, QUICK_SCHEMA = "fcl.spike/v0", "fcl.spike/v1"
ITEM_SCHEMA = "fcl.spike-item/v0"
ITEM_SCHEMAS = {"BS-1": "fcl.spike-item/v1", "BS-2": "fcl.spike-item/v1"}
NOT_RUN = "NOT RUN"
RAN = "RAN"


class Mismatch(Exception):
    """결과 폴더가 계획과 다르거나 읽히지 않는다. 글에 그 이름이 있다."""


class Results:
    """결과 폴더에서 읽은 것."""

    def __init__(self, run: Mapping, parts: Mapping[tuple[str, str], Mapping], endings: Mapping):
        self.run, self.parts, self.endings = run, parts, endings
        self.labels = [model["label"] for model in run["models"]]

    def part(self, label: str, name: str) -> Mapping | None:
        """그 자식의 part. 계획에 없던 것이면 None이다."""
        return self.parts.get((label, name))

    def of(self, stage: str, item: str | None = None) -> list[Mapping]:
        return [
            part for part in self.parts.values()
            if part["stage"] == stage and item in (None, part["item"])
        ]  # fmt: skip

    @property
    def failed(self) -> bool:
        """error나 timeout으로 끝난 자식이 있는가."""
        return any(part["outcome"] not in records.VALUED for part in self.parts.values())


def planned(run: Mapping) -> list[tuple[str, str]]:
    return [(label, name) for label, names in run["children"].items() for name in names]


def _listed(folder: Path) -> set[tuple[str, str]]:
    """parts/에 있는 것 전부의 (모델 표지, 파일 이름). 임시 이름만 뺀다. 읽지 못하면 OSError다."""
    found = set()
    try:
        labels = sorted(os.listdir(folder / records.PARTS))
    except FileNotFoundError:
        return found
    for label in labels:
        for name in os.listdir(folder / records.PARTS / label):
            if not name.startswith("."):
                found.add((label, name))
    return found


def _planned_seeds(run: Mapping) -> set[int]:
    fixed = run.get("fixed", {})
    if isinstance(fixed, Mapping):
        if "world seeds" not in fixed and isinstance(run.get("arguments"), Mapping):
            small = run["arguments"].get("small")
            if isinstance(small, bool):
                return set(worlds.world_seeds(small))
        seeds = fixed.get("world seeds")
        if (
            isinstance(seeds, list) and seeds
            and all(type(seed) is int and seed >= 0 for seed in seeds)
            and len(seeds) == len(set(seeds))
        ):
            return set(seeds)
    raise Mismatch(f"{records.RUN_FILE}: invalid world seeds")


def read_parts(
    folder: Path, expected: Collection[tuple[str, str]], *, run: Mapping | None = None
) -> dict[tuple[str, str], Mapping]:
    """계획한 part 전부. 없거나, 목록에 없거나, 읽히지 않는 것이 있으면 Mismatch다."""
    try:
        listed = _listed(folder)
    except OSError as error:
        raise Mismatch(f"{records.PARTS}/ cannot be read ({type(error).__name__})") from None
    files = {(label, f"{name}.json"): (label, name) for label, name in expected}
    problems = [f"no part: {'/'.join(file)}" for file in files if file not in listed]
    problems += [f"not in the plan: {'/'.join(file)}" for file in sorted(listed - files.keys())]
    found = {}
    seeds = None
    selected_items_by_seed = None
    worlds_by_seed = None
    for file, key in files.items():
        if file not in listed:
            continue
        try:
            record = records.read_json(records.part_path(folder, *key))
            records.check_part(record, *key)
            if (
                record["item"] in ("BS-1", "BS-2")
                and record["outcome"] in records.VALUED
                and record["value"] is not None
            ):
                if seeds is None:
                    if run is None:
                        run = records.read_json(folder / records.RUN_FILE)
                    seeds = _planned_seeds(run)
                if record["item"] == "BS-2" and record["config"] == reading.UNRELATED:
                    if worlds_by_seed is None:
                        arguments = run.get("arguments") if isinstance(run, Mapping) else None
                        small = arguments.get("small") if isinstance(arguments, Mapping) else None
                        if not isinstance(small, bool):
                            raise Mismatch(f"{records.RUN_FILE}: invalid small flag")
                        per_type = worlds.items_per_type(small)
                        try:
                            loaded_worlds = worlds.read_worlds(folder)
                            candidate_worlds = {world.seed: world for world in loaded_worlds}
                            if (
                                len(candidate_worlds) != len(loaded_worlds)
                                or set(candidate_worlds) != seeds
                            ):
                                raise Mismatch(
                                    f"{records.WORLDS_FILE}: selected world seeds differ from the plan"
                                )
                            selected = {}
                            for world in loaded_worlds:
                                chosen = worlds.choose_items(
                                    list(world.items.values()), per_type, world.seed
                                )
                                selected[world.seed] = [
                                    item_id for item_ids in chosen.values() for item_id in item_ids
                                ]
                        except (
                            OSError, ValueError, FormatError, KeyError, TypeError,
                            worlds.MaterialError,
                        ) as error:
                            raise Mismatch(
                                f"{records.WORLDS_FILE}: cannot verify selected items "
                                f"({type(error).__name__})"
                            ) from None
                        worlds_by_seed = candidate_worlds
                        selected_items_by_seed = selected
                unrelated = record["item"] == "BS-2" and record["config"] == reading.UNRELATED
                reading.validate_saved_value(
                    record,
                    f"{records.PARTS}/{'/'.join(file)}",
                    seeds,
                    selected_items_by_seed=selected_items_by_seed if unrelated else None,
                    worlds_by_seed=worlds_by_seed if unrelated else None,
                )
        except reading.SavedValueError as error:
            problems.append(str(error))
        except (OSError, ValueError, FormatError) as error:
            problems.append(f"cannot read the part: {'/'.join(file)} ({type(error).__name__})")
        else:
            found[key] = record
    if problems:
        raise Mismatch("; ".join(problems))
    return found


def read_results(folder: Path) -> Results:
    try:
        run = records.read_json(folder / records.RUN_FILE)
        if not isinstance(run, Mapping):
            raise TypeError("run.json must be a JSON object")
    except (OSError, FormatError, TypeError) as error:
        raise Mismatch(f"cannot read {records.RUN_FILE} ({type(error).__name__})") from None
    found = run.get("schema_version")
    if found != records.RUN_SCHEMA:
        got = "missing" if "schema_version" not in run else repr(found)
        raise Mismatch(
            f"{records.RUN_FILE}: schema_version is {got}, expected {records.RUN_SCHEMA!r}"
        )
    try:
        expected = planned(run)
    except (KeyError, TypeError, AttributeError) as error:
        raise Mismatch(f"cannot read {records.RUN_FILE} ({type(error).__name__})") from None
    parts = read_parts(folder, expected, run=run)
    try:
        endings = records.read_json(folder / records.ENDINGS_FILE)
    except FileNotFoundError:
        endings = {}  # 부모가 끝까지 가지 못했다
    except (OSError, FormatError) as error:
        raise Mismatch(f"cannot read {records.ENDINGS_FILE} ({type(error).__name__})") from None
    return Results(run, parts, endings)


# --- 만들기 --------------------------------------------------------------------------


def item_record(results: Results, stage: str, item: str) -> dict:
    """한 항목, 한 단계의 결과. 긴 단계의 것이 BS 파일이 된다."""
    return {
        "schema_version": ITEM_SCHEMAS.get(item, ITEM_SCHEMA),
        "item": item,
        "stage": stage,
        **records.flags(results.run, results.of(stage, item)),
        **ITEMS[item].summarize(results, stage),
    }


def quick_record(results: Results) -> dict:
    """quick.json. `results`에는 빠른 단계의 part만 있어도 된다."""
    parts = results.of(QUICK)
    items = [item for item in ITEMS if results.of(QUICK, item)]
    return {
        "schema_version": QUICK_SCHEMA,
        "stage": QUICK,
        **records.flags(results.run, parts),
        "items": {item: item_record(results, QUICK, item) for item in items},
    }


def quick_text(record: Mapping) -> str:
    """빠른 단계가 끝났을 때 표준 출력에 내는 짧은 표."""
    lines = []
    for item, body in record["items"].items():
        lines += [f"## 빠른 단계 {item}", "", *ITEMS[item].render(body), ""]
    return "\n".join(lines)


def _outcomes(parts: Collection[Mapping]) -> dict:
    count = Counter(part["outcome"] for part in parts)
    return {
        "status": RAN if parts else NOT_RUN,
        "children": {outcome: count[outcome] for outcome in records.OUTCOMES},
    }


def spike_record(results: Results) -> dict:
    run, parts = results.run, results.parts
    clean = not run["code"]["dirty"]
    return {
        "schema_version": SPIKE_SCHEMA,
        **records.flags(run, parts.values()),
        "evidence_gaps": records.evidence_gaps(parts.values(), clean),
        "device": run["arguments"]["device"],
        "code": run["code"],
        "models": run["models"],
        "items": {
            QUICK: _outcomes(results.of(QUICK)),
            **{item: _outcomes(results.of("long", item)) for item in ITEMS},
        },
        "children": [
            {
                **{name: part[name] for name in ("model", "name", "stage", "item", "config",
                                                 "outcome", "reason", "weights_origin", "dtype",
                                                 "elapsed_s", "calls")},
                # 부모가 본 끝. part의 outcome과 따로다: part를 쓴 뒤에 잘못될 수 있다
                "parent_saw": results.endings.get(label, {}).get(name),
            }
            for (label, name), part in parts.items()
        ],
    }  # fmt: skip


def _odd_endings(spike: Mapping) -> list[str]:
    """part는 썼는데 부모가 본 끝이 정상이 아닌 자식."""
    lines = []
    for row in spike["children"]:
        saw = row["parent_saw"]
        if row["outcome"] in records.VALUED and saw is not None and saw["exit_code"] != 0:
            how = "시간 한도" if saw["timed_out"] else f"종료 코드 {saw['exit_code']}"
            if saw["signal"] is not None and not saw["timed_out"]:
                how = f"신호 {saw['signal']}"
            lines.append(f"- {row['model']} {row['name']}: part를 쓴 뒤의 끝이 정상이 아님 ({how})")
    return lines


def tables_text(results: Results, spike: Mapping, items: Mapping[str, Mapping]) -> str:
    run = results.run
    arguments, machine = run["arguments"], run["machine"]
    gpus = ", ".join(gpu["name"] for gpu in machine["facts"]["gpus"]) or "없음"
    head = records.headline(
        results.parts.values(), not run["code"]["dirty"], arguments["rehearsal"], arguments["small"]
    )
    lines = [head, "", "# 기반 선택 실험의 실측표", ""]
    lines += [
        f"- 모델 {model['label']}: {model['id']}@{model['revision']}" for model in run["models"]
    ]
    lines += [
        f"- 장치 {arguments['device']}, GPU {gpus}, thread {machine['threads']}",
        f"- 코드 {run['code']['commit']}",
        "- 이 표는 판정하지 않는다. 값과 구간만 적는다",
        "",
        "## 자식의 끝",
        "",
    ]
    rows = [
        ("빠른 단계" if name == QUICK else name, found["status"],
         *(str(found["children"][outcome]) for outcome in records.OUTCOMES))
        for name, found in spike["items"].items()
    ]  # fmt: skip
    lines += table(("항목", "상태", *records.OUTCOMES), rows)
    bad = [
        f"- {row['model']} {row['name']}: {row['outcome']}, {records.reason_text(row['reason'])}"
        for row in spike["children"]
        if row["outcome"] != "ok"
    ]
    if notes := bad + _odd_endings(spike):
        lines += ["", *notes]
    lines += ["", f"빠른 단계의 값은 {records.QUICK_FILE}에 있다."]
    for item, about in ITEMS.items():
        lines += ["", f"## {item} {about.title}", ""]
        lines += about.render(items[item]) if item in items else [NOT_RUN]
    return "\n".join(lines) + "\n"


def build_files(results: Results) -> dict[str, bytes]:
    """파일 이름 → bytes."""
    items = {
        item: item_record(results, "long", item) for item in ITEMS if results.of("long", item)
    }
    spike = spike_record(results)
    return {
        **{f"{item}.json": json_bytes(body) + b"\n" for item, body in items.items()},
        records.SPIKE_FILE: json_bytes(spike) + b"\n",
        records.TABLES_FILE: tables_text(results, spike, items).encode(),
    }


def write_files(results: Results, out: Path) -> None:
    for name, data in build_files(results).items():
        records.write_once(out / name, data)
