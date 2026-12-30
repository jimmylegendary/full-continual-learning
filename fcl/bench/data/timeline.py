"""context의 방문을 한 줄로 늘어놓는다: 도착과 복귀, 배치, 날짜, 세션(data-spec §4.4, §6.3).

**배치.** 조각을 하나씩 놓으며 token 수를 함께 센다. band마다 꼭 필요한 context(`planner.Recipe`)가
먼저 오고, 칸의 목표를 채울 때까지 다음 context를 만들어 놓는다. core의 여섯 context와 그 복귀는
모두 첫 칸 안에 있어야 하고, 넘치면 `PlanError`다.

- block: context를 하나씩 차례로 놓는다.
- interleaved: context 둘을 함께 열어 조각을 번갈아 놓는다(한 번에 하나나 둘씩).

**복귀.** 한 방문이 끝난 context는 조각 `return_gap`개(기본 8)가 지난 뒤에만 다시 온다. 그래서
같은 context의 이어진 두 조각 사이에 낀 다른 조각의 수는, 번갈아 놓는 동안의 1~2이거나 복귀의 8
이상이다. 방문의 목록은 감사 기록에 있다.

**수정 간격의 층**(`gap_class`): near는 3조각 이하, mid는 칸의 조각 수의 30%까지, far는 그
이상이다. 먼 수정이 있는 context는 far가 되는 때에, 셋에 하나는 그 앞(mid)에 돌아온다.

**날짜**는 줄지 않는다. 다음 조각의 날짜는 앞 조각의 날짜에 평균 1.5일의 기하 분포를 더한 것이고,
같은 context의 이어진 두 조각은 날짜가 다르다(같은 날의 문장은 한 조각에 묶인다는 규칙).

**세션**은 경계를 모르고 자른다. context의 전환이나 복귀가 세션의 첫 조각인 비율이 상한(0.25)을
넘으면 자른 자리를 다시 뽑는다.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from fcl.bench.data.planner import ContextPlan, PlanError, Planner, WorldParams
from fcl.contracts import vocab

NEAR_PIECES = 3  # 수정 간격의 near
ADJACENT_PIECES = 2  # 결합 문항의 adjacent
FAR_SHARE = 0.3  # 칸의 조각 수에 대한 비율. 이보다 멀면 far
_SESSION_DRAWS = 50_000


@dataclass(frozen=True)
class Placed:
    """자리와 날짜가 정해진 관측 조각의 문장들. `visit`은 그 context의 몇 번째 방문인가."""

    context: str
    family: str
    day: int
    statements: tuple[dict, ...]
    visit: int


# 조각 하나의 token 수(앞의 줄바꿈까지). 놓을 자리의 순번을 함께 받는다
Measure = Callable[[Placed, int], int]


@dataclass(frozen=True)
class Visit:
    """이어서 놓을 조각들. `ready`는 놓을 수 있는 가장 이른 조각 순번이다."""

    plan: ContextPlan
    pieces: Sequence[Sequence[dict]]
    number: int = 1
    ready: int = 0
    after_tokens: int = 0


class Timeline:
    """놓인 조각의 열. `run`이 목표까지 채운다."""

    def __init__(
        self, planner: Planner, params: WorldParams, layout: str, rng: random.Random,
        measure: Measure,
    ):  # fmt: skip
        self.planner, self.params, self.layout = planner, params, layout
        self.rng, self.measure = rng, measure
        self.placed: list[Placed] = []
        self.tokens = 0
        self.visits: list[dict] = []  # 감사 기록에 넣는 방문의 목록
        self._last_day: dict[str, int] = {}
        self._pending: list[Visit] = []

    # --- 조각 놓기 -----------------------------------------------------------------

    def _put(self, plan: ContextPlan, statements: Sequence[Mapping], visit: int) -> None:
        day = 1
        if self.placed:
            # 0부터의 기하 분포: 평균이 day_step이다
            stay = self.params.day_step / (1 + self.params.day_step)
            step = int(math.log(1 - self.rng.random()) / math.log(stay)) if stay else 0
            last = self._last_day.get(plan.context, 0)
            day = max(self.placed[-1].day + step, last + 1)
        self._last_day[plan.context] = day
        dated = tuple({**statement, "day": day} for statement in statements)
        placed = Placed(plan.context, plan.latent.family, day, dated, visit)
        self.tokens += self.measure(placed, len(self.placed))
        self.placed.append(placed)

    def _run_visits(self, visits: Sequence[Visit]) -> None:
        """방문 하나를 놓거나, 여럿의 조각을 번갈아 놓는다."""
        waiting = [(visit, list(visit.pieces)) for visit in visits]
        where = {visit.plan.context: [] for visit in visits}
        turn = 0
        while waiting:
            visit, pieces = waiting[turn % len(waiting)]
            run = self.rng.choice((1, 2)) if len(waiting) > 1 else len(pieces)
            for statements in pieces[:run]:
                where[visit.plan.context].append(len(self.placed))
                self._put(visit.plan, statements, visit.number)
            del pieces[:run]
            if pieces:
                turn += 1
            else:
                waiting.remove((visit, pieces))
        for visit in visits:
            indexes = where[visit.plan.context]
            self.visits.append(
                {
                    "context": visit.plan.context, "visit": visit.number,
                    "first": indexes[0], "last": indexes[-1],
                }
            )  # fmt: skip
        for visit in visits:
            if visit.number == 1 and visit.plan.later is not None:
                self._pending.append(self._plan_return(visit.plan, where[visit.plan.context]))

    def _plan_return(self, plan: ContextPlan, indexes: Sequence[int]) -> Visit:
        """돌아올 때. 먼 수정이 있으면 far가 되는 때나 그 앞에서 고른다(셋에 둘은 far)."""
        ready, band = indexes[-1] + 1 + self.params.return_gap, _band_of(self.tokens)
        if plan.recipe.again:  # 둘째 수정은 다음 band에 들고, 첫 수정에서 far다
            far = self._far_after(indexes[-1], band + 1) or ready
            limit = list(vocab.TIER_TOKENS.values())[band]
            return Visit(plan, plan.later, 2, max(far, ready), limit)
        if plan.far and (far := self._far_after(indexes[-1], band) or 0) > ready:
            ready = self.rng.choice((far, far, self.rng.randint(ready, far)))
        return Visit(plan, plan.later, 2, ready)

    def _far_after(self, index: int, band: int) -> int | None:
        """`index`번째 조각의 값을 고쳐 간격이 far가 되는 가장 이른 순번. 그것이 band의 칸에 들지
        않으면 다음 칸으로 센다. 마지막 칸에도 들지 않으면 None이다.
        """
        for target in list(vocab.TIER_TOKENS.values())[band:]:
            size = target * len(self.placed) / self.tokens  # 그 칸의 조각 수(어림)
            far = index + int(FAR_SHARE * size) + 2
            if far < size:
                return far
        return None

    def _release(self) -> bool:
        """놓을 때가 된 복귀 하나를 놓는다."""
        for visit in self._pending:
            if visit.ready <= len(self.placed) and visit.after_tokens <= self.tokens:
                self._pending.remove(visit)
                self._run_visits([visit])
                return True
        return False

    def _arrive(self, band: int | None, count: int) -> None:
        plans = [self.planner.next(band) for _ in range(count)]
        self._run_visits([Visit(plan, plan.first) for plan in plans])

    # --- 채우기 --------------------------------------------------------------------

    def run(self) -> None:
        """세 band를 차례로 채운다. 끝나면 마지막 칸의 목표를 넘는다."""
        together = 1 if self.layout == "block" else 2
        limits = list(vocab.TIER_TOKENS.values())
        while self.planner.left(0):
            self._arrive(0, min(together, self.planner.left(0)))
        self._pending.sort(key=lambda visit: visit.ready)
        for visit in self._pending:
            # core의 복귀는 far가 되는 때를 기다리지 않는다. 최소 간격은 지킨다
            gap = len(self.placed) - self._last_index(visit.plan.context) - 1
            if gap < self.params.return_gap:
                raise PlanError(f"a core context would return after {gap} pieces")
            self._run_visits([visit])
        self._pending.clear()
        if self.tokens > limits[0]:
            raise PlanError(f"the core contexts take {self.tokens} tokens, over {limits[0]}")
        for band, limit in list(enumerate(limits))[1:]:
            while self.tokens <= limit:
                if not self._release():
                    # 그 band에 꼭 필요한 context는 앞 칸이 다 찬 뒤에 놓는다. 먼저 놓으면 문항의
                    # 근거가 앞 band에 든다
                    self._arrive(band if self.tokens > limits[band - 1] else None, together)
            if left := self.planner.left(band):
                raise PlanError(f"{left} contexts of band {band} do not fit in {limit} tokens")

    def extend(self) -> None:
        """context를 더 놓는다(다른 렌더링의 마지막 칸이 차지 않았을 때). 복귀는 놓지 않는다."""
        self._pending.clear()
        self._arrive(None, 2)

    def _last_index(self, context: str) -> int:
        return max(index for index, piece in enumerate(self.placed) if piece.context == context)


def _band_of(tokens: int) -> int:
    limits = list(vocab.TIER_TOKENS.values())
    return next((band for band, limit in enumerate(limits) if tokens <= limit), len(limits) - 1)


def lay_out(
    planner: Planner, params: WorldParams, layout: str, rng: random.Random, measure: Measure
) -> Timeline:
    """목표를 채운 시간선. 계획이 들어가지 않으면 `PlanError`다."""
    timeline = Timeline(planner, params, layout, rng, measure)
    timeline.run()
    return timeline


def gap_class(between: int, size: int, closest: str) -> str:
    """두 문장의 조각 간격(순번의 차)의 층. `size`는 칸의 조각 수, `closest`는 가장 가까운 층의
    이름이다(결합 문항은 adjacent, 수정 문항은 near).
    """
    near = {"adjacent": ADJACENT_PIECES, "near": NEAR_PIECES}[closest]
    if between <= near:
        return closest
    return "mid" if between <= FAR_SHARE * size else "far"


# --- 세션 ----------------------------------------------------------------------------


def boundaries(contexts: Sequence[Sequence[str]]) -> list[bool]:
    """조각마다 context가 바뀌거나 돌아오는가. 조각 하나가 context를 여럿 담을 수 있다(문서).

    세계의 첫 조각도 센다. 그 조각은 늘 세션의 첫 조각이라 세지 않을 때보다 비율이 높다. 그래서
    이 비율이 상한을 지키면 첫 조각을 빼고 센 비율도 지킨다.
    """
    found, previous = [], None
    for inside in contexts:
        found.append(any(a != b for a, b in zip((previous, *inside), inside, strict=False)))
        previous = inside[-1]
    return found


def aligned_share(sizes: Sequence[int], turns: Sequence[bool]) -> float:
    """바뀌거나 돌아오는 조각 가운데 세션의 첫 조각인 비율."""
    starts, position = [], 0
    for size in sizes:
        starts.append(position)
        position += size
    return sum(turns[index] for index in starts) / max(sum(turns), 1)


def draw_sessions(
    turns: Sequence[bool], bounds: tuple[int, int], aligned_max: float, rng: random.Random
) -> tuple[list[int], int]:
    """(세션마다의 조각 수, 다시 뽑은 절단점의 수). 마지막 세션만 하한보다 짧을 수 있다.

    길이를 고르게 뽑아 자른다. 비율이 상한을 넘으면 넘지 않을 때까지 이어진 세션 몇 개씩 다시
    자른다. 문서는 세션이 1~3건이라 전체를 다시 뽑는 것으로는 상한에 닿기 어렵다.
    """
    low, high = bounds

    def cut(total: int, last: bool) -> list[int]:
        while True:
            sizes, left = [], total
            while left >= low or (left and last):
                sizes.append(min(left, rng.randint(low, high)) if last else rng.randint(low, high))
                left -= sizes[-1]
            if left == 0:
                return sizes

    sizes = cut(len(turns), last=True)
    share = aligned_share(sizes, turns)
    for redraws in range(_SESSION_DRAWS):
        if share <= aligned_max:
            return sizes, redraws
        first = rng.randrange(len(sizes))
        end = min(first + rng.randint(2, 4), len(sizes))
        again = cut(sum(sizes[first:end]), last=end == len(sizes))
        other = [*sizes[:first], *again, *sizes[end:]]
        moved = aligned_share(other, turns)
        if moved <= share:
            sizes, share = other, moved
    raise PlanError(
        f"no session split of {len(turns)} pieces with {sum(turns)} context changes keeps the "
        f"aligned share at {aligned_max}: it is {share:.3f} after {_SESSION_DRAWS} redraws"
    )
