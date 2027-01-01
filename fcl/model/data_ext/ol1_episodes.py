"""Stream the answered questions of train-only OL-1 observation windows."""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from fcl.bench.data import assemble, render, replay, writer
from fcl.bench.data.cuts import Query
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts import canon, vocab
from fcl.contracts.errors import ContractError
from fcl.model.data_ext import worlds
from fcl.model.data_ext.extension import check_cli_paths, make_question_id

RULE = "ol1-episode-min-1"
SCHEMA_VERSION = "melete.ol1-episodes/v0"
EPISODES_FILE = "episodes.jsonl"
MANIFEST_FILE = "manifest.json"
TOKEN_BUDGET = 50_000_000
WIDTHS = (1, 3)
QUESTION_LIMIT = 4
QUESTION_ORDER = ("transfer", "revise", "combine", "recall")
SUBTYPES = (
    "r-inst", "r-bind", "r-edge", "r-own", "c-bridge-role", "c-bridge-place", "c-chain",
    "v-bind", "v-rule", "v-rewire", "v-own", "t-new-entities", "t-premise", "t-override",
)


@dataclass(frozen=True)
class EpisodePiece:
    piece_id: str
    text: str


@dataclass(frozen=True)
class EpisodeQuestion:
    question_id: str
    surface: str
    type: str
    subtype: str
    text: str
    gold: str
    evidence_pieces: tuple[str, ...]
    superseded_pieces: tuple[str, ...]


@dataclass(frozen=True)
class Episode:
    episode_id: str
    world_id: str
    seed: int
    context: str
    k: int
    window: str
    pieces: tuple[EpisodePiece, ...]
    augmentation: str
    unrelated_text_id: None
    questions: tuple[EpisodeQuestion, ...]

    def record(self) -> dict:
        return asdict(self)


def _digest(*parts: object) -> str:
    return canon.sha256_hex(":".join(map(str, parts)).encode("utf-8"))


def _candidate_queries(world: assemble.World) -> dict[str, list[Query]]:
    source = assemble.Candidates(world.trace["reader"], "train", random.Random(world.seed))
    found = defaultdict(list)
    for subtype in SUBTYPES:
        for query in source.of(subtype, 0):
            found[query.context].append(query)
    return found


def _positions(obs: Sequence[assemble.BuiltPiece]) -> dict[str, list[int]]:
    positions = defaultdict(list)
    for index, piece in enumerate(obs):
        (context,) = piece.draft.contexts
        positions[context].append(index)
    return positions


def _run_windows(positions: Mapping[str, Sequence[int]]) -> Iterator[tuple[str, tuple[int, ...]]]:
    for k in WIDTHS:
        for context, indices in positions.items():
            for offset in range(len(indices) - k + 1):
                yield context, tuple(indices[offset:offset + k])


# The first value is the statement's target, followed by its slot names for key and values.
_REVISION_FIELDS = {
    "REV-BIND": ("role", ("place", "person"), "old_role", "new_role"),
    "REV-CELL": ("cell", ("place", "role", "verb"), "old_outcome", "new_outcome"),
    "REV-EDGE": ("superior", ("place", "person"), "old_superior", "new_superior"),
    "REV-OWN": ("own", ("place", "person"), "old_color", "new_color"),
}


def _asserted_facts(statement: Mapping) -> Iterator[tuple[tuple[str, ...], str | None]]:
    """Facts stated by a sentence, including the new side of a prior revision."""
    kind, slots = statement["kind"], statement["slots"]
    if kind in _REVISION_FIELDS:
        target, fields, _, value = _REVISION_FIELDS[kind]
        yield (target, *(slots[field] for field in fields)), slots[value]
    if kind in ("BIND", "INST"):
        yield ("role", slots["place"], slots["person"]), slots["role"]
    if kind in ("CELL", "INST"):
        yield ("cell", slots["place"], slots["role"], slots["verb"]), slots["outcome"]
    if kind == "EDGE":
        yield ("superior", slots["place"], slots["person"]), slots["superior"]
        if (color := slots.get("own_color")) is not None:
            yield ("own", slots["place"], slots["person"]), color
    if kind in ("HEAD", "OWN"):
        yield ("own", slots["place"], slots["person"]), slots["color"]


def _old_pairs(revisions: Sequence[Mapping], preceding: Sequence[Mapping]) -> set[tuple[str, str]]:
    pairs = set()
    for revision in revisions:
        target, fields, old, _ = _REVISION_FIELDS[revision["kind"]]
        slots = revision["slots"]
        key = (target, *(slots[field] for field in fields))
        for statement in preceding:
            if (key, slots[old]) in _asserted_facts(statement):
                pairs.add((revision["stmt"], statement["stmt"]))
    return pairs


def _question_type(subtype: str, result: replay.Resolution) -> str:
    kind = vocab.SUBTYPES[subtype].type
    if result.superseded:
        return "revise"
    if kind == "revise":
        return "recall" if len(result.evidence) == 1 else "combine"
    return kind


@dataclass(frozen=True)
class _Solved:
    query: Query
    slots: Mapping[str, str]
    result: replay.Resolution
    kind: str

    def anchors(self, pairs: Iterable[tuple[str, str]]) -> bool:
        return any(
            revision in self.result.evidence and old in self.result.superseded
            for revision, old in pairs
        )


class _WorldEpisodes:
    def __init__(self, world: assemble.World, counter: TokenCounter):
        self.world = world
        self.obs = world.pieces["obs"]
        self.positions = _positions(self.obs)
        self.queries = _candidate_queries(world)
        self.templates = world.materials.bank
        self.replay_errors = 0
        self.empty_runs = 0
        self.new_names = {}
        provider = world.materials.name_provider(world.seed, counter)
        used = {name for names in world.names.values() for name in names}
        for kind in ("person", "thing"):
            found = []
            while len(found) < 8:
                name = getattr(provider, kind)()
                if name not in used:
                    found.append(name)
                    used.add(name)
            self.new_names[kind] = found

    def _salt(self, context: str, picked: tuple[int, ...]) -> str:
        return f"{RULE}:{self.world.seed}:{context}:{len(picked)}:{picked[0]}"

    def _solutions(self, context: str, picked: tuple[int, ...]) -> list[_Solved] | None:
        statements = (
            statement for index in picked for statement in self.obs[index].draft.statements
        )
        try:
            state = replay.WorldState.replay(statements, partial=True)
        except replay.ReplayError:
            self.replay_errors += 1
            return None

        salt = self._salt(context, picked)
        found, seen = [], set()
        for query in self.queries.get(context, ()):
            slots = dict(query.slots)
            for slot in query.new:
                names = self.new_names[slot]
                name_salt = f"{salt}:{slot}:{sorted(slots.items())}"
                slots[slot] = names[int(_digest(name_salt, slot), 16) % len(names)]
            key = (query.value_domain, tuple(sorted(slots.items())))
            if key in seen:
                continue
            try:
                result = replay.resolve(query.subtype, slots, state, query.value_domain)
            except replay.ReplayError:
                continue
            if result.value in (None, vocab.HOLD_ANSWER) or not result.evidence:
                continue
            seen.add(key)
            found.append(_Solved(query, slots, result, _question_type(query.subtype, result)))
        return found

    def _revision_windows(self) -> Iterator[
        tuple[str, tuple[int, ...], list[_Solved], set[tuple[str, str]]]
    ]:
        for context, indices in self.positions.items():
            for offset in range(2, len(indices)):
                end = indices[offset]
                revisions = [
                    stmt for stmt in self.obs[end].draft.statements
                    if stmt["kind"] in _REVISION_FIELDS
                ]
                if not revisions:
                    continue
                for old in reversed(indices[:offset]):
                    pairs = _old_pairs(revisions, self.obs[old].draft.statements)
                    if not pairs:
                        continue
                    two = self._solutions(context, (old, end))
                    if not two:
                        continue
                    anchors = {pair for pair in pairs if any(s.anchors((pair,)) for s in two)}
                    if not anchors:
                        continue
                    middle = indices[offset - 1] if old != indices[offset - 1] else indices[offset - 2]
                    picked = (*sorted((old, middle)), end)
                    solutions = self._solutions(context, picked)
                    if solutions and any(solution.anchors(anchors) for solution in solutions):
                        yield context, picked, solutions, anchors
                    break

    def _episode(
        self, context: str, picked: tuple[int, ...], solutions: Sequence[_Solved],
        anchors: Iterable[tuple[str, str]] = (),
    ) -> Episode:
        salt = self._salt(context, picked)
        pieces = tuple(EpisodePiece(self.obs[i].piece.piece_id, self.obs[i].text) for i in picked)
        homes = {
            stmt["stmt"]: piece.piece_id
            for i, piece in zip(picked, pieces, strict=True)
            for stmt in self.obs[i].draft.statements
        }
        groups = defaultdict(list)
        for solution in solutions:
            subtype = solution.query.subtype
            variant = int(_digest(salt, subtype, sorted(solution.slots.items())), 16) % 6
            rendered = render.render_question(
                subtype, solution.query.value_domain, solution.slots, self.templates, variant,
            )
            text, result = rendered.text, solution.result
            question = EpisodeQuestion(
                make_question_id(self.world.world_id, text), f"train-Q:{rendered.variants[0]}",
                solution.kind, subtype, text, result.value,
                tuple(sorted({homes[stmt] for stmt in result.evidence})),
                tuple(sorted({homes[stmt] for stmt in result.superseded})),
            )
            groups[solution.kind].append((not solution.anchors(anchors), _digest(salt, text), question))

        for group in groups.values():
            group.sort(key=lambda item: item[:2], reverse=True)
        asked = []
        while len(asked) < QUESTION_LIMIT and any(groups.values()):
            for kind in QUESTION_ORDER:
                if groups[kind] and len(asked) < QUESTION_LIMIT:
                    asked.append(groups[kind].pop()[2])
        world_id = self.world.world_id
        return Episode(
            _digest(RULE, world_id, *(p.piece_id for p in pieces))[:16],
            world_id, self.world.seed, context, len(picked), "revision" if anchors else "run",
            pieces, "none", None, tuple(asked),
        )

    def episodes(self, run_counts: Counter[str] | None = None) -> Iterator[Episode]:
        revisions = {
            picked: (context, solutions, anchors)
            for context, picked, solutions, anchors in self._revision_windows()
        }
        for context, picked in _run_windows(self.positions):
            revision = revisions.pop(picked, None)
            solutions = revision[1] if revision else self._solutions(context, picked)
            if solutions is None:
                continue
            if not solutions:
                self.empty_runs += 1
                continue
            if revision is None or run_counts is not None:
                run = self._episode(context, picked, solutions)
                if run_counts is not None:
                    run_counts[f"k{run.k}"] += 1
                    run_counts["questions"] += len(run.questions)
                    run_counts["revise"] += sum(q.type == "revise" for q in run.questions)
            if revision is None:
                yield run
            else:
                if run_counts is not None:
                    run_counts["replaced"] += 1
                yield self._episode(context, picked, solutions, revision[2])
        for picked, (context, solutions, anchors) in revisions.items():
            yield self._episode(context, picked, solutions, anchors)


def iter_episodes(count: int, counter: TokenCounter, start: int = 0) -> Iterator[Episode]:
    """Validate the seed range immediately and build one train world at a time."""
    source = worlds.train_worlds(count, counter, start=start)
    return (episode for world in source for episode in _WorldEpisodes(world, counter).episodes())


def token_counts(episode: Episode, counter: TokenCounter) -> tuple[int, int]:
    """Count observation and question/answer tokens with the training separators."""
    observations = sum(counter.count(piece.text + "\n") for piece in episode.pieces)
    questions = sum(counter.count(f"{q.text}\nAnswer: {q.gold}\n") for q in episode.questions)
    return observations, questions


def write_episodes(count: int, counter: TokenCounter, out: Path, *, start: int = 0) -> dict:
    """Write a train stream and its manifest to a new output directory."""
    source = worlds.train_worlds(count, counter, start=start)
    target = check_cli_paths(out=out)
    target.mkdir(parents=True)
    path = target / EPISODES_FILE
    windows = Counter(run_k1=0, run_k3=0, revision_k3=0)
    kinds = Counter(dict.fromkeys(QUESTION_ORDER, 0))
    run = Counter(k1=0, k3=0, questions=0, revise=0, replaced=0)
    piece_tokens = qa_tokens = replay_errors = empty_runs = 0
    with path.open("xb") as stream:
        for world in source:
            material = _WorldEpisodes(world, counter)
            for episode in material.episodes(run):
                stream.write(canon.json_bytes(episode.record()) + b"\n")
                windows[f"{episode.window}_k{episode.k}"] += 1
                kinds.update(q.type for q in episode.questions)
                pieces, qa = token_counts(episode, counter)
                piece_tokens += pieces
                qa_tokens += qa
            replay_errors += material.replay_errors
            empty_runs += material.empty_runs
    total = piece_tokens + qa_tokens
    manifest = {
        "schema_version": SCHEMA_VERSION, "split": "train", "seed_range": "train",
        "start": start, "count": count, "generator_version": writer.GENERATOR_VERSION,
        "tokenizer": counter.record(), "rules": {"episodes": RULE},
        "files": {EPISODES_FILE: canon.sha256_file(path)},
        "windows": dict(windows), "question_types": dict(kinds), "run_only": dict(run),
        "discarded": {"replay_errors": replay_errors, "empty_runs": empty_runs},
        "tokens": {"pieces": piece_tokens, "questions": qa_tokens, "total": total},
        "estimated_worlds_for_50m": (TOKEN_BUDGET * count + total - 1) // total if total else None,
    }
    (target / MANIFEST_FILE).write_bytes(canon.json_bytes(manifest) + b"\n")
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--tokenizer", required=True, help="directory containing tokenizer.json")
    parser.add_argument("--start", type=int, default=0, help="first train seed")
    parser.add_argument("--count", type=int, required=True, help="number of train seeds")
    parser.add_argument("--out", required=True, help="new output directory")
    args = parser.parse_args(argv)
    try:
        out = check_cli_paths(out=args.out, tokenizer=args.tokenizer)
        result = write_episodes(args.count, TokenCounter(args.tokenizer), out, start=args.start)
    except (ContractError, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(f"{sum(result['windows'].values())} episodes, {result['tokens']['total']} tokens")
    return 0


if __name__ == "__main__":
    sys.exit(main())
