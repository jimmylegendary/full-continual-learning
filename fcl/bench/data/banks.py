"""분할마다의 투입 문장 틀과 질문 틀(docs/18 §3.4·§3.6, data-spec §4·§5·§7.1).

틀은 `str.format` 문자열이다. 이름, 값은 `{slot}`으로만 넣고 동사의 `ed`, `s`는 slot 뒤에
붙인다(`{verb}ed`). 결과 slot은 과거형(`{outcome}`)이나 원형(`{outcome_base}`)으로 쓴다.
글은 템플릿으로만 만들고 현대 LLM으로 다듬지 않았다. 틀과 코드는 공개 저장소에 있다(L7).

**문장 틀(statements)** 은 원자 문장의 꼴마다 있다. 꼴은 `vocab.STATEMENT_KINDS`의 종류를 slot
값의 모양으로 더 나눈 것이다(`STATEMENT_SHAPES`). ALIAS는 자리만 둔다(P0의 기본 비율은 0이라
틀이 없다). 암묵 수정(implicit REV-BIND)은 BIND의 틀을 쓴다. 그래서 옛 직책이 글에 나오지 않는다.

**질문 틀(questions)** 은 하위유형이 아니라 질문의 꼴(`vocab.QuestionForm`)마다 있다. 같은 꼴을
쓰는 하위유형(회수, 결합, 되묻기 등)은 같은 틀에서 고르므로 틀만 보고 유형을 알 수 없다.
질문 틀은 투입 틀과 4-gram이 겹치지 않게 따로 썼다(`fcl.bench.audit.split_text`).

세 분할의 틀은 서로 다르다. train에는 F3의 문항이 없으므로 F3 질문 틀도 없다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache

from fcl.contracts import vocab
from fcl.contracts.canon import hash_obj

# 문장 꼴 → (원자 문장 종류, 글의 표면에 실리는 slot). 결과 slot은 `outcome`이 있으면
# 틀이 `{outcome}`이나 `{outcome_base}`를 쓴다(이하 같다).
STATEMENT_SHAPES: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "BIND": ("BIND", ("person", "role")),
    "CELL": ("CELL", ("role", "verb", "outcome")),
    "INST": ("INST", ("person", "role", "verb", "thing", "outcome")),
    "REV-BIND": ("REV-BIND", ("person", "old_role", "new_role")),
    "REV-CELL": ("REV-CELL", ("role", "verb", "old_outcome", "new_outcome")),
    "HEAD": ("HEAD", ("person", "place", "color")),
    "EDGE": ("EDGE", ("person", "superior")),
    "EDGE+OWN": ("EDGE", ("person", "superior", "own_color")),
    "OWN": ("OWN", ("person", "color")),
    "DERIVED": ("DERIVED", ("person", "color", "site")),
    "RULE-INHERIT": ("RULE-INHERIT", ()),
    "REV-EDGE": ("REV-EDGE", ("person", "old_superior", "new_superior")),
    "REV-OWN": ("REV-OWN", ("person", "old_color", "new_color")),
    "REV-OWN:return": ("REV-OWN", ("person",)),
    "REV-OWN:gain": ("REV-OWN", ("person", "new_color")),
    "ANTI:role": ("ANTI", ("person", "old_value")),
    "ANTI:color": ("ANTI", ("person", "old_value")),
    "ANTI:person": ("ANTI", ("person", "old_value")),
    "ANTI:outcome": ("ANTI", ("role", "verb", "old_value")),
    "ALIAS": ("ALIAS", ("alias", "place")),
    "NEUTRAL:F1": ("NEUTRAL", ()),
    "NEUTRAL:F2": ("NEUTRAL", ()),
    "NEUTRAL:F1:person": ("NEUTRAL", ("person",)),
    "NEUTRAL:F2:person": ("NEUTRAL", ("person",)),
}


def form_key(form: vocab.QuestionForm) -> str:
    """질문 꼴의 key: `family:값 영역:slot 이름들(정렬)`."""
    return f"{form.family}:{form.value_domain}:{'+'.join(sorted(form.slots))}"


@dataclass(frozen=True)
class TemplateBank:
    """한 분할의 틀. `statements`의 key는 `STATEMENT_SHAPES`, `questions`의 key는 `form_key`."""

    split: str
    statements: Mapping[str, tuple[str, ...]]
    questions: Mapping[str, tuple[str, ...]]

    def statement_templates(self) -> tuple[str, ...]:
        return tuple(template for group in self.statements.values() for template in group)

    def question_templates(self) -> tuple[str, ...]:
        return tuple(template for group in self.questions.values() for template in group)

    def statement_bank_sha256(self) -> str:
        return hash_obj({shape: list(group) for shape, group in self.statements.items()})

    def question_bank_sha256(self) -> str:
        return hash_obj({form: list(group) for form, group in self.questions.items()})


def _lines(block: str) -> tuple[str, ...]:
    """여러 줄 문자열을 줄마다의 틀로."""
    return tuple(line.strip() for line in block.strip().splitlines())


# --- train (bank A) ----------------------------------------------------------------

_TRAIN_STATEMENTS = {
    "BIND": _lines("""
        {person} is a {role}.
        {person} serves as a {role}.
        {person} works as a {role} here.
        The hall lists {person} as a {role}.
        {person} holds the post of {role}.
        {person} was entered in the book as a {role}.
    """),
    "CELL": _lines("""
        A {role} who {verb}s anything makes that thing {outcome_base}.
        When any {role} {verb}s a thing, that thing {outcome}.
        By custom, whatever a {role} {verb}s will {outcome_base}.
        Whenever a {role} {verb}s an object, the object {outcome}.
        Things that a {role} {verb}s always {outcome_base}.
        The custom here: a {role} {verb}s a thing and the thing {outcome}.
    """),
    "INST": _lines("""
        {person} the {role} {verb}ed the {thing}, and the {thing} {outcome}.
        The {thing} {outcome} when {person} the {role} {verb}ed the {thing}.
        {person}, a {role}, {verb}ed the {thing}, and the {thing} {outcome}.
        After {person} the {role} {verb}ed the {thing}, the {thing} {outcome}.
        The {role} {person} {verb}ed the {thing}, so soon the {thing} {outcome}.
        {person} the {role} {verb}ed the {thing} at noon, and the {thing} {outcome}.
    """),
    "REV-BIND": _lines("""
        {person} is now a {new_role}, no longer a {old_role}.
        {person} became a {new_role} and is no longer a {old_role}.
        {person} left the post of {old_role} and now serves as a {new_role}.
        {person} moved from {old_role} to {new_role}.
        {person} gave up the work of a {old_role} to be a {new_role}.
        From today {person} is a {new_role}, not a {old_role}.
    """),
    "REV-CELL": _lines("""
        Custom change: when a {role} {verb}s something, the result is "{new_outcome}", not "{old_outcome}".
        The custom for every {role} who {verb}s has changed: "{new_outcome}", not "{old_outcome}".
        New custom: a thing that a {role} {verb}s will {new_outcome_base}, no longer {old_outcome_base}.
        A {role} who {verb}s a thing now makes the thing {new_outcome_base}, not {old_outcome_base}.
        From this day, things {verb}ed by a {role} {new_outcome} instead of {old_outcome}.
        The custom changed: for a {role} who {verb}s, "{old_outcome}" gave way to "{new_outcome}".
    """),
    "HEAD": _lines("""
        {person} heads {place} house and holds the {color} badge.
        {person} is head of {place} house with the {color} badge.
        The head of {place} house, {person}, carries the {color} badge.
        {place} house is led by {person}, who holds the {color} badge.
        {person} leads {place} house and owns the {color} badge.
        At the head of {place} house stands {person}, badge {color}.
    """),
    "EDGE": _lines("""
        {person} answers to {superior}.
        {person} reports to {superior}.
        {person} works under {superior}.
        {person} takes orders from {superior}.
        {superior} is the direct senior of {person}.
        {person} is placed below {superior} in the house line.
    """),
    "EDGE+OWN": _lines("""
        {person} answers to {superior} and holds the {own_color} badge in {person}'s own right.
        {person} reports to {superior} but keeps the {own_color} badge as {person}'s own.
        {person} works under {superior} and has a personal badge of {own_color}.
        Under {superior} serves {person}, holder of the {own_color} badge by personal right.
        {person} takes orders from {superior} and owns the {own_color} badge outright.
        {superior} is senior to {person}, and {person} holds a separate {own_color} badge.
    """),
    "OWN": _lines("""
        {person} holds the {color} badge in {person}'s own right.
        The {color} badge is {person}'s own.
        {person} was granted the {color} badge personally.
        {person} keeps the {color} badge as a personal honour.
        A personal {color} badge belongs to {person}.
        {person} owns the {color} badge outright.
    """),
    "DERIVED": _lines("""
        {person} wore the {color} badge to the {site}.
        At the {site}, {person} was seen in the {color} badge.
        {person} came to the {site} wearing the {color} badge.
        At the {site}, the {color} badge was pinned on {person}.
        Visitors at the {site} saw {person} with the {color} badge.
        {person} walked through the {site} in the {color} badge.
    """),
    "RULE-INHERIT": _lines("""
        A member without an own badge wears the badge of the person that member answers to.
        Anyone lacking a personal badge wears the same badge as the direct superior.
        Each member without a personal badge wears the badge of the member directly above.
        Unless granted a personal badge, a member carries the badge of the superior.
        The badge of a superior passes down the line to members without a personal badge.
        A member holds a personal badge or else wears the badge of the superior.
    """),
    "REV-EDGE": _lines("""
        {person} now answers to {new_superior}, no longer to {old_superior}.
        {person} now reports to {new_superior} instead of {old_superior}.
        {person} left the line of {old_superior} and now works under {new_superior}.
        Orders for {person} now come from {new_superior}, not from {old_superior}.
        {person} moved from under {old_superior} to under {new_superior}.
        {new_superior} has replaced {old_superior} as the senior of {person}.
    """),
    "REV-OWN": _lines("""
        {person} now holds the {new_color} badge in {person}'s own right, no longer the {old_color}.
        {person} traded the personal {old_color} badge for a personal {new_color} badge.
        The personal badge of {person} changed from {old_color} to {new_color}.
        {person} now owns the {new_color} badge instead of the {old_color} badge.
        The {old_color} badge of {person} was replaced by a personal {new_color} badge.
        From today the own badge of {person} is {new_color}, not {old_color}.
    """),
    "REV-OWN:return": _lines("""
        {person} gave up the own badge.
        {person} returned the personal badge to the house.
        The personal badge of {person} was taken back.
        {person} no longer holds a badge in {person}'s own right.
        {person} surrendered the personal badge.
        {person} handed back the badge granted personally.
    """),
    "REV-OWN:gain": _lines("""
        {person} now holds the {new_color} badge in {person}'s own right.
        {person} has just been granted a personal {new_color} badge.
        A personal {new_color} badge was newly given to {person}.
        {person} received the {new_color} badge as a new personal honour.
        The house awarded {person} a personal badge of {new_color}.
        {person} now owns a personal badge of {new_color}.
    """),
    "ANTI:role": _lines("""
        A passing visitor recalled that {person} used to be a {old_value}.
        Someone said that {person} was once a {old_value}.
        An old remark in the yard called {person} a former {old_value}.
        A stranger still spoke of {person} as the {old_value} of past days.
        Gossip at the gate claimed {person} had once served as a {old_value}.
        A traveller remembered {person} working as a {old_value} long ago.
    """),
    "ANTI:color": _lines("""
        Someone recalled that {person} used to wear the {old_value} badge.
        A rumour says {person} once wore the {old_value} badge.
        A passing trader remembered {person} in the {old_value} badge.
        Old gossip placed the {old_value} badge on {person}.
        A stranger still pictured {person} with the {old_value} badge.
        At the fair, someone insisted that {person} had worn the {old_value} badge.
    """),
    "ANTI:person": _lines("""
        Someone recalled that {person} used to answer to {old_value}.
        A rumour says {person} once reported to {old_value}.
        A passing trader remembered {person} working under {old_value}.
        Old gossip had {person} taking orders from {old_value}.
        A stranger still believed {old_value} was senior to {person}.
        At the market, someone insisted {person} had served below {old_value}.
    """),
    "ANTI:outcome": _lines("""
        Someone recalled that a {role} who {verb}s a thing used to make the thing {old_value_base}.
        A rumour says things {verb}ed by a {role} once {old_value}.
        A passing trader remembered when a {role} who {verb}s would make things {old_value_base}.
        Old gossip held that whatever a {role} {verb}ed would {old_value_base}.
        A stranger still believed that a {role} could make {verb}ed things {old_value_base}.
        At the gate, someone insisted that things {verb}ed by a {role} used to {old_value_base}.
    """),
    "ALIAS": (),
    "NEUTRAL:F1": _lines("""
        The door was left open all night.
        The hall smelled of cedar all week.
        The yard was swept every morning.
        The windows of the hall face the river.
        A cart delivered firewood before noon.
        Rain tapped on the roof for two days.
        The long table was scrubbed with salt.
        Someone mended the latch on the side gate.
        The lamps were trimmed at dusk.
        A cat slept beside the stove.
        The bread arrived late from the village.
        Two benches were carried into the courtyard.
        The well water tasted fresh this morning.
        A bundle of reeds lay by the wall.
        The stairs creak near the upper landing.
        Frost covered the lower fields.
        The evening meal was barley soup.
        A loose shutter banged in the wind.
        Fresh straw was spread on the floor.
        The clock in the corner runs slow.
        Geese crossed the path at daybreak.
        The ladder was stored under the eaves.
        A jar of plums sat on the shelf.
        The rug by the hearth was beaten clean.
        Thunder was heard far beyond the ridge.
        The roof tiles were counted after the storm.
        A basket of apples stood near the entrance.
        The ink pot on the desk had dried.
        Bells from the valley carried on the air.
        The gravel path was raked in the afternoon.
        A peddler stopped to sell thread and needles.
        The kettle was filled twice before supper.
        Snow lingered along the north wall.
        The tables were moved closer to the fire.
        An owl called from the old barn.
        The cellar steps were washed with lye.
        A heap of kindling waited by the door.
        The weather stayed mild through the week.
        Crumbs covered the bench after lunch.
        The gutters were cleared of leaves.
        A lantern hung above the front step.
        The garden fence leaned toward the road.
    """),
    "NEUTRAL:F2": _lines("""
        A new rope was hung by the house door.
        The banner over the porch was washed.
        Visitors drank tea in the front room.
        The stable was cleaned before sunrise.
        Wind pushed the shutters all evening.
        A basket of figs arrived from the coast.
        The pond behind the house stayed calm all day.
        The chimney was swept by a travelling worker.
        Moss grows along the garden steps.
        The great chair was oiled and polished.
        A dog barked at the morning carriage.
        The pantry shelves were restocked with oats.
        Rugs were aired on the balcony rail.
        The roof timbers creaked during the night.
        A song came from the neighbouring field.
        Candles were counted and stored away.
        The orchard path was muddy after rain.
        A tinker mended two copper pots.
        The gate hinges were greased on Monday.
        Seeds were sorted into small cloth bags.
        The east window looks over the meadow.
        A wagon waited outside for an hour.
        The stone floor stayed cool in summer.
        Pigeons nested under the northern gable.
        The well rope frayed near the handle.
        Sunlight reached the table late in the day.
        A cloth map was pinned beside the stairs.
        The evening air smelled of wet hay.
        Buckets of sand lined the back wall.
        The tall grass behind the shed was cut.
        A fiddle was tuned near the hearth.
        The larder key hung on a nail.
        Fog settled over the lane until noon.
        The cook bought eggs at the corner stall.
        Two crates of candles were delivered today.
        The porch steps were swept twice.
        A heron stood by the ditch for a while.
        Laundry flapped on the line all morning.
        The hearth stones were warm at midnight.
        Straw mats were rolled up for the season.
        A kite flew high above the field.
        The old ledger was dusted and closed.
    """),
    "NEUTRAL:F1:person": _lines("""
        {person} arrived early in the morning.
        {person} coughed twice during supper.
        {person} slept through the morning bell.
        {person} brought a loaf of bread.
        {person} sat near the window for an hour.
        {person} complained about the cold.
        {person} swept the floor after lunch.
    """),
    "NEUTRAL:F2:person": _lines("""
        {person} walked around the garden at dusk.
        {person} ate two pears after breakfast.
        {person} watched the rain from the porch.
        {person} carried water from the well.
        {person} whistled while mending a net.
        {person} yawned all through the afternoon.
        {person} left muddy boots by the door.
    """),
}

# --- dev (bank B) ------------------------------------------------------------------

_DEV_STATEMENTS = {
    "BIND": _lines("""
        {person} is employed as a {role}.
        {person} carries out the duties of a {role}.
        The register shows {person} to be a {role}.
        {person} stands on the roll as a {role}.
        Work of a {role} falls to {person}.
        {person} has the standing of a {role}.
    """),
    "CELL": _lines("""
        Should a {role} {verb} an object, the object will {outcome_base}.
        An object {verb}ed by a {role} will {outcome_base}.
        Let a {role} {verb} anything, and that thing will {outcome_base}.
        If a {role} {verb}s any item, the item will {outcome_base}.
        Every {role} {verb}s things so that the things {outcome_base}.
        Local habit: any item a {role} {verb}s will {outcome_base}.
    """),
    "INST": _lines("""
        The {role} {person} {verb}ed the {thing}, which then {outcome}.
        {person}, working as a {role}, {verb}ed the {thing}, whereupon the {thing} {outcome}.
        {person} the {role} {verb}ed the {thing} and watched until the {thing} {outcome}.
        Once {person} the {role} had {verb}ed the {thing}, the {thing} {outcome}.
        {person} the {role} took the {thing}, {verb}ed the {thing}, and the {thing} {outcome}.
        That day {person} the {role} {verb}ed the {thing}; the {thing} {outcome}.
    """),
    "REV-BIND": _lines("""
        {person} stopped being a {old_role} and began work as a {new_role}.
        {person} was reassigned from {old_role} to {new_role}.
        {person} changed post: {new_role} instead of {old_role}.
        The post of {person} changed from {old_role} to {new_role}.
        {person} is a {new_role} these days and not a {old_role} anymore.
        {person} quit the {old_role} post and took the {new_role} post.
    """),
    "REV-CELL": _lines("""
        Habit revised: any item a {role} {verb}s will {new_outcome_base}, not {old_outcome_base}.
        This week a {role} who {verb}s an object makes the object {new_outcome_base}, not {old_outcome_base}.
        The register was amended: {role}, {verb}, {new_outcome} replaces {old_outcome}.
        Items a {role} {verb}s no longer {old_outcome_base}; the items {new_outcome_base}.
        A new habit: when a {role} {verb}s a thing, the thing {new_outcome} rather than {old_outcome}.
        Revision: for {role}s who {verb}, "{old_outcome}" is replaced by "{new_outcome}".
    """),
    "HEAD": _lines("""
        {person} is the head of {place} house; the badge of {person} is {color}.
        {place} house has {person} as head, bearing the {color} badge.
        The {color} badge goes with {person}, head of {place} house.
        {person} presides over {place} house in the {color} badge.
        {person} chairs {place} house and carries the {color} badge.
        Head of {place} house is {person}, badge listed as {color}.
    """),
    "EDGE": _lines("""
        The superior of {person} is {superior}.
        {person} is under the direction of {superior}.
        {superior} directs the work of {person}.
        {person} receives instructions from {superior}.
        {person} sits beneath {superior} in the house.
        {superior} supervises {person}.
    """),
    "EDGE+OWN": _lines("""
        {superior} supervises {person}, and {person} bears a personal {own_color} badge.
        {person} is under {superior} but has the {own_color} badge as a private honour.
        {person} receives instructions from {superior} and privately holds the {own_color} badge.
        {superior} directs {person}, while the {own_color} badge is private to {person}.
        {person} sits beneath {superior}, carrying the private {own_color} badge.
        Under {superior}, {person} keeps a private badge coloured {own_color}.
    """),
    "OWN": _lines("""
        The private badge of {person} is {color}.
        {person} bears a personal {color} badge.
        {person} privately holds the {color} badge.
        A private {color} badge was conferred on {person}.
        {person} has the {color} badge as a private honour.
        The badge {color} is private to {person}.
    """),
    "DERIVED": _lines("""
        {person} appeared at the {site} with the {color} badge on.
        The {color} badge showed on {person} at the {site}.
        At the {site} {person} was dressed with the {color} badge.
        Guards at the {site} noted {person} bearing the {color} badge.
        {person} passed the {site} while displaying the {color} badge.
        {person} stood at the {site}, the {color} badge in plain view.
    """),
    "RULE-INHERIT": _lines("""
        Lacking a private badge, a person displays the badge of the immediate superior.
        Each person displays a private badge, or failing that, the superior's badge.
        The badge of a superior applies to each subordinate without a private badge.
        Without a private badge, a subordinate takes on the badge of the superior.
        A private badge wins; otherwise the badge follows the immediate superior downward.
        Subordinates without private honours copy the badge shown by the superior.
    """),
    "REV-EDGE": _lines("""
        {person} has been moved under {new_superior} and away from {old_superior}.
        The superior of {person} changed from {old_superior} to {new_superior}.
        {new_superior} directs {person} from this week, and {old_superior} no longer does.
        {person} receives instructions from {new_superior} rather than {old_superior}.
        {person} switched from {old_superior} to {new_superior} as superior.
        Supervision of {person} passed from {old_superior} to {new_superior}.
    """),
    "REV-OWN": _lines("""
        The private badge of {person} is {new_color} today, replacing {old_color}.
        {person} swapped the private {old_color} badge for the private {new_color} badge.
        {person} no longer bears {old_color} privately and bears {new_color} instead.
        The private honour of {person} switched from {old_color} to {new_color}.
        {person} was given the private {new_color} badge in place of the {old_color} one.
        Private badge of {person}: {new_color}, formerly {old_color}.
    """),
    "REV-OWN:return": _lines("""
        {person} handed the private badge back.
        The private honour of {person} ended.
        {person} no longer bears a private badge.
        {person} relinquished the private badge.
        The private badge of {person} was withdrawn.
        {person} set the private badge aside for good.
    """),
    "REV-OWN:gain": _lines("""
        {person} has recently received a private {new_color} badge.
        A private {new_color} badge was conferred on {person} this week.
        {person} began to bear the {new_color} badge privately.
        The first private badge of {person} is {new_color}.
        {person} newly acquired a private badge coloured {new_color}.
        {person} earned the private {new_color} badge just now.
    """),
    "ANTI:role": _lines("""
        A peddler insisted that {person} had formerly been a {old_value}.
        Idle talk still calls {person} the {old_value} from before.
        A child at the fair thought {person} was still a {old_value}.
        A note from long ago listed {person} as a {old_value}.
        A neighbour mistakenly spoke of {person} as a {old_value}.
        Someone at the well remembered {person} as a {old_value}.
    """),
    "ANTI:color": _lines("""
        A peddler insisted that {person} formerly showed the {old_value} badge.
        Idle talk still puts the {old_value} badge on {person}.
        A child at the fair thought {person} still had the {old_value} badge.
        A note from long ago pictured {person} in the {old_value} badge.
        A neighbour mistakenly spoke of the {old_value} badge of {person}.
        Someone at the well remembered the {old_value} badge on {person}.
    """),
    "ANTI:person": _lines("""
        A peddler insisted that {person} was still directed by {old_value}.
        Idle talk still puts {person} beneath {old_value}.
        A child at the fair thought {old_value} still supervised {person}.
        A note from long ago named {old_value} as superior of {person}.
        A neighbour mistakenly said {person} receives instructions from {old_value}.
        Someone at the well remembered {person} being under {old_value}.
    """),
    "ANTI:outcome": _lines("""
        A peddler insisted that items a {role} {verb}s still {old_value_base}.
        Idle talk still says a {role} can make {verb}ed things {old_value_base}.
        A child at the fair thought {verb}ed things of a {role} always {old_value}.
        A note from long ago told of a {role} whose {verb}ed items {old_value}.
        A neighbour mistakenly said a {role} who {verb}s makes things {old_value_base}.
        Someone at the well remembered {verb}ed items of a {role} that {old_value}.
    """),
    "ALIAS": (),
    "NEUTRAL:F1": _lines("""
        A goat wandered past the front gate.
        The floor boards were sanded on Friday.
        Smoke from the kitchen filled the passage.
        The roof leaked above the back corner.
        A wheelbarrow of stones stood by the steps.
        The bucket under the eaves was nearly full.
        Somebody hung wet cloaks near the fire.
        The hedge was clipped during the afternoon.
        A new broom leaned against the pillar.
        The tower clock struck late this evening.
        The storeroom smelled of dried onions.
        A shepherd passed along the western lane.
        The candles burned low before midnight.
        The courtyard puddles dried after lunch.
        A sack of flour was stacked by the pantry.
        The back step was rebuilt with flat stones.
        Two swallows built a nest in the rafters.
        The fire was banked for the cold hours.
        A visitor borrowed a lantern overnight.
        The wash tubs were emptied into the ditch.
        Dust settled on the upper shelves.
        The mill wheel could be heard until dusk.
        A roll of canvas was left beside the loft.
        The midday heat made the benches warm.
        Someone tuned a small drum in the corner.
        The chicken coop was moved near the fence.
        A barrel of cider was opened after supper.
        The window latch was tied with twine.
        Morning fog hid the lower meadow.
        The path to the spring was overgrown.
        A crate of nails arrived from the town.
        The hall floor was chilly before dawn.
        The washing line snapped in a gust.
        Fresh mortar was mixed beside the arch.
        A spider spun a web across the doorway.
        The wood pile was covered with sacking.
        The pewter plates were stacked after supper.
        A boy ran messages along the dirt track.
        The stone trough was refilled at sunrise.
        The warm bread cooled on the windowsill.
        A tall horse waited by the hitching post.
        The roof beam was painted with tar.
    """),
    "NEUTRAL:F2": _lines("""
        A string of onions hung in the kitchen.
        The garden bench was repaired with new pegs.
        A traveller's horse drank at the pond.
        The porch lantern was relit after dusk.
        The attic window was boarded for winter.
        A cluster of nettles grew by the drain.
        The front path was strewn with petals.
        Someone oiled the lock on the cellar door.
        The loom was threaded with fresh yarn.
        A clay jug broke beside the hearth.
        The plum trees shed leaves early.
        A merchant rested under the elm for an hour.
        The kitchen garden was watered twice.
        The hallway mirror was wiped with vinegar.
        A new well cover was fitted on Saturday.
        The hayloft was aired before the rain.
        A stack of tiles waited near the gable.
        The evening bread was baked with rye.
        The frog chorus began after sunset.
        A bolt of linen was folded in the chest.
        The stable roof dripped all morning.
        Two chairs were carried out to the lawn.
        A fox was spotted beyond the hedge.
        The cellar was cool enough for cheese.
        The gravel by the steps was raked flat.
        A charcoal sketch was pinned on the board.
        The front door swelled in the damp air.
        Ants marched along the pantry shelf.
        The hearth rug was dried on the railing.
        A tub of pickles sat in the shade.
        The fence posts were set deeper this season.
        The evening tide of swifts crossed the sky.
        A brass handle came loose on the cupboard.
        The orchard ladder was mended with cord.
        A hay cart turned around at the corner.
        The long grass hid a discarded boot.
        The morning mist lifted before breakfast.
        A heap of walnuts was being shelled by the fire.
        The veranda boards creaked under each step.
        The cistern was brimming after the showers.
        A small kiln was lit behind the shed.
        The wooden bowls were oiled and stacked.
    """),
    "NEUTRAL:F1:person": _lines("""
        {person} sang a tune while cooking.
        {person} fetched a stool from the shed.
        {person} looked out at the cloudy sky.
        {person} tied a knot in a long cord.
        {person} drank a mug of warm broth.
        {person} shook the dust out of a mat.
        {person} napped beside the warm stove.
    """),
    "NEUTRAL:F2:person": _lines("""
        {person} peeled apples on the back step.
        {person} fed the hens before breakfast.
        {person} patched a torn sail.
        {person} mopped up spilled milk.
        {person} counted coins at the table.
        {person} shouted a greeting from the lane.
        {person} carved a spoon from alder wood.
    """),
}

# --- sealed (bank C) ---------------------------------------------------------------

_SEALED_STATEMENTS = {
    "BIND": _lines("""
        {person} fills the office of {role}.
        Office held by {person}: {role}.
        The {role} on duty is {person}.
        {person} belongs to the {role} trade.
        {person} earns a living as a {role}.
        Among the staff, {person} is counted as a {role}.
    """),
    "CELL": _lines("""
        Anything a {role} {verb}s is sure to {outcome_base}.
        The lore runs: a {role} {verb}s an item, and the item {outcome}.
        A {role} need only {verb} an item for the item to {outcome_base}.
        Once a {role} {verb}s a piece, the piece will {outcome_base}.
        Lore of this hall: items {verb}ed by a {role} {outcome_base}.
        To {verb} a thing, as a {role} does, is to make the thing {outcome_base}.
    """),
    "INST": _lines("""
        {person} ({role}) {verb}ed the {thing}; the {thing} {outcome}.
        The {thing} {outcome} under the hand of {person}, the {role}, who {verb}ed the {thing}.
        Today {person} the {role} {verb}ed the {thing}, and the {thing} {outcome} at once.
        {person} the {role} {verb}ed the {thing} by the stove; the {thing} {outcome}.
        The {role} {person} {verb}ed the {thing}, and afterwards the {thing} {outcome}.
        With the {thing} {verb}ed by {person} the {role}, the {thing} {outcome}.
    """),
    "REV-BIND": _lines("""
        {person} traded the office of {old_role} for the office of {new_role}.
        Office change: {person} goes from {old_role} to {new_role}.
        {person} has dropped the {old_role} trade and taken up the {new_role} trade.
        {person} retired as {old_role} and signed on as {new_role}.
        The staff roll moved {person} from {old_role} to {new_role}.
        {person} is done being a {old_role} and is a {new_role} henceforth.
    """),
    "REV-CELL": _lines("""
        The lore was rewritten: items a {role} {verb}s {new_outcome_base} rather than {old_outcome_base}.
        Anything a {role} {verb}s will {new_outcome_base}, having ceased to {old_outcome_base}.
        Amendment: a {role} who {verb}s now causes items to {new_outcome_base}, not {old_outcome_base}.
        Lore update for the {role} who {verb}s: {old_outcome} becomes {new_outcome}.
        Since the last meeting, a {role} {verb}s and gets {new_outcome} instead of {old_outcome}.
        The hall dropped "{old_outcome}" for "{new_outcome}" in the lore of a {role} who {verb}s.
    """),
    "HEAD": _lines("""
        {person} rules {place} house under the {color} badge.
        The {color} badge marks {person}, chief of {place} house.
        {place} house names {person} as chief, badge {color}.
        Chief of {place} house is {person}, in the {color} badge.
        {person} stands first in {place} house and bears the {color} badge.
        {person} governs {place} house; the {color} badge is the sign.
    """),
    "EDGE": _lines("""
        {person} is a deputy of {superior}.
        {person} obeys {superior}.
        {superior} stands one step above {person}.
        {person} files accounts with {superior}.
        {superior} has {person} as a direct deputy.
        {person} ranks just below {superior}.
    """),
    "EDGE+OWN": _lines("""
        {person} obeys {superior} and has been issued the {own_color} badge as a private right.
        {superior} stands above {person}, yet the {own_color} badge belongs to {person} alone.
        {person} ranks below {superior} and has the {own_color} badge by private charter.
        {person} is a deputy of {superior}, holding a chartered {own_color} badge.
        {person} files accounts with {superior} and bears the chartered {own_color} badge.
        {superior} has {person} as deputy; the chartered badge of {person} is {own_color}.
    """),
    "OWN": _lines("""
        {person} has a chartered badge of {color}.
        By charter, the {color} badge is {person}'s alone.
        The chartered badge of {person} is {color}.
        {person} carries the {color} badge by private charter.
        A charter gives {person} the {color} badge.
        {person} was chartered with the {color} badge.
    """),
    "DERIVED": _lines("""
        {person} turned up at the {site} sporting the {color} badge.
        A clerk at the {site} entered {person} as wearing the {color} badge.
        The {color} badge was on {person} during the {site} visit.
        {person} strolled to the {site} with the {color} badge fixed in place.
        On a visit to the {site}, {person} displayed the {color} badge.
        {person} waited at the {site}; the badge showing was {color}.
    """),
    "RULE-INHERIT": _lines("""
        A deputy without a chartered badge shows the badge of the next person above.
        Deputies copy the superior's badge unless a charter grants a badge of the deputy's own.
        A chartered badge overrides; otherwise the superior's badge is worn.
        The sign of a superior flows to every deputy lacking a chartered badge.
        No charter, no private badge: the deputy wears the badge one step above.
        Each deputy shows the badge of the superior, save where a charter says otherwise.
    """),
    "REV-EDGE": _lines("""
        {person} was transferred from the deputies of {old_superior} to those of {new_superior}.
        {new_superior} took over {person} from {old_superior}.
        {person} now obeys {new_superior} rather than {old_superior}.
        Accounts of {person} go to {new_superior} now, not {old_superior}.
        {person} left {old_superior} to become a deputy of {new_superior}.
        The chart moved {person}: {old_superior} out, {new_superior} in.
    """),
    "REV-OWN": _lines("""
        By new charter, {person} bears {new_color} in place of {old_color}.
        The chartered badge of {person} turned from {old_color} into {new_color}.
        {person} laid aside the chartered {old_color} badge for the chartered {new_color} badge.
        A revised charter swaps {old_color} for {new_color} on the badge of {person}.
        {person} exchanged the chartered badge, {old_color} out and {new_color} in.
        Chartered badge of {person} is {new_color} at present, {old_color} before.
    """),
    "REV-OWN:return": _lines("""
        The badge charter of {person} was cancelled.
        {person} surrendered the chartered badge.
        No chartered badge remains with {person}.
        {person} let the chartered badge lapse.
        The chartered badge of {person} has expired.
        {person} turned in the chartered badge to the clerk.
    """),
    "REV-OWN:gain": _lines("""
        A fresh charter grants {person} the {new_color} badge.
        {person} has just been chartered with the {new_color} badge.
        For the first time, {person} holds a charter for the {new_color} badge.
        {person} obtained a new chartered badge, coloured {new_color}.
        A charter signed today gives {person} the {new_color} badge.
        {person} newly carries the {new_color} badge by charter.
    """),
    "ANTI:role": _lines("""
        An old letter still described {person} as a {old_value}.
        A tired porter assumed {person} was a {old_value}.
        Tavern talk recalled the days {person} was a {old_value}.
        A visitor from afar kept calling {person} a {old_value}.
        A faded sketch showed {person} dressed as a {old_value}.
        A rumour from the ferry named {person} as a {old_value}.
    """),
    "ANTI:color": _lines("""
        An old letter still described {person} in the {old_value} badge.
        A tired porter assumed {person} had the {old_value} badge.
        Tavern talk recalled the {old_value} badge of {person}.
        A visitor from afar kept praising the {old_value} badge on {person}.
        A faded sketch showed {person} with the {old_value} badge.
        A rumour from the ferry put the {old_value} badge on {person}.
    """),
    "ANTI:person": _lines("""
        An old letter still described {person} as obeying {old_value}.
        A tired porter assumed {old_value} was chief over {person}.
        Tavern talk recalled the days {person} obeyed {old_value}.
        A visitor from afar kept calling {person} the deputy of {old_value}.
        A faded sketch placed {person} under {old_value}.
        A rumour from the ferry linked {person} to {old_value} as deputy.
    """),
    "ANTI:outcome": _lines("""
        An old letter still described items a {role} {verb}s as ones that {old_value_base}.
        A tired porter assumed items {verb}ed by a {role} {old_value_base}.
        Tavern talk recalled the days a {role} could {verb} things until things {old_value}.
        A visitor from afar kept saying a {role} {verb}s things that {old_value_base}.
        A faded sketch showed an item {verb}ed by a {role} that {old_value}.
        A rumour from the ferry said a {role} {verb}s and makes things {old_value_base}.
    """),
    "ALIAS": (),
    "NEUTRAL:F1": _lines("""
        The harbour wind rattled the upper windows.
        A lamp wick was replaced before the gathering.
        Apprentices scrubbed the flagstones with sand.
        The entrance arch was hung with dried herbs.
        Somebody left a satchel under the bench.
        The pump handle was stiff with cold overnight.
        A pair of clogs sat drying by the grate.
        The night watch passed around the outer wall.
        The pantry door was propped with a brick.
        A wagon of peat was unloaded at dawn.
        The roof gutter overflowed near the porch.
        The long ledge held a row of jars.
        A tinker's cart creaked past the courtyard.
        The stove pipe was cleaned of soot.
        The dining bench was planed smooth.
        A bundle of letters was tied with string.
        The spring thaw muddied the threshold.
        A quilt was aired over the balcony.
        The kitchen hearth stayed warm all through supper.
        The old well bucket leaked at the seam.
        A flock of starlings settled on the barn.
        The window frames were rubbed with beeswax.
        A net of garlic swung from the beam.
        The yard gate banged during the squall.
        Straw was forked into the far stall.
        A cask of vinegar was rolled into the store.
        The mortar in the chimney had crumbled.
        The bell rope was replaced with hemp.
        A pile of shingles waited for the roofer.
        The lower steps were slick with moss.
        A lamp was carried up the narrow stairs.
        The coals were raked before closing time.
        A sparrow flew in through the open shutter.
        The oak chest was moved from the landing.
        The washbasin was emptied into the garden.
        A trader unrolled a mat by the entrance.
        The evening lamps flickered in the draught.
        The wooden sill was sanded and oiled.
        A rake was left leaning on the wall.
        The floor was strewn with fresh rushes.
        A kettle whistled at the back of the room.
        The meal was served on long wooden boards.
    """),
    "NEUTRAL:F2": _lines("""
        A sheaf of barley stood by the lintel.
        The dovecote door was latched at sundown.
        Somebody swept ashes from the fireside.
        The vegetable plot was staked with canes.
        A skiff was dragged up to the landing.
        The grain bins were checked for mice.
        A pedlar offered buttons by the gate.
        The cart track was rutted after the thaw.
        A linen sheet fluttered from the upper sill.
        The pond weeds were pulled out by hand.
        A clay pot of honey sat on the ledge.
        The smithy's smoke reached the front porch.
        A rope ladder was coiled by the loft hatch.
        The kitchen floor was strewn with onion skins.
        A warm breeze came across the low field.
        The wash house smelled of soapwort.
        A wicker basket held a heap of yarn.
        The stone bench by the pool was chipped.
        A plank bridge was laid across the gully.
        The beehives were wrapped in sacking.
        A burst of hail scattered the fallen leaves.
        The tall gate was coated with pitch.
        A churn of butter waited in the cool room.
        The lantern glass was polished until clear.
        A donkey brayed near the garden wall.
        The stairwell was lit by a single candle.
        A mound of turf was stacked for burning.
        The sluice gate was opened for the meadow.
        A kindling box was carried indoors.
        The sundial was cleared of bird droppings.
        A bowstring was waxed on the windowsill.
        The orchard wall was patched with clay.
        A salt crock was set beside the oven.
        The thatch was combed after the gale.
        A row of boots dried by the mantel.
        The mill pond reflected the evening sky.
        A heap of feathers filled the corner basket.
        The path lanterns were trimmed for winter.
        A vine crept across the eastern trellis.
        The rain barrel was capped with a lid.
        A handcart of logs stood at the porch.
        The kitchen shutters were fastened tight.
    """),
    "NEUTRAL:F1:person": _lines("""
        {person} scrubbed a kettle until the metal shone.
        {person} paced slowly across the landing.
        {person} rubbed sore hands by the fire.
        {person} stacked firewood against the wall.
        {person} sewed a button onto a coat.
        {person} sniffed the air for coming rain.
        {person} set a pot on the embers.
    """),
    "NEUTRAL:F2:person": _lines("""
        {person} gathered kindling along the hedge.
        {person} rinsed a bucket at the trough.
        {person} whittled a peg on the doorstep.
        {person} gazed at the swallows overhead.
        {person} folded blankets in the loft.
        {person} stirred porridge over a low flame.
        {person} hauled a sack of meal indoors.
    """),
}

# --- 질문 틀 (bank Qa, Qb, Qc) -----------------------------------------------------


def _questions(groups: Mapping[str, str]) -> dict[str, tuple[str, ...]]:
    """질문 꼴의 별칭으로 적은 것을 `form_key`를 key로 바꾼다."""
    return {FORMS[alias]: _lines(block) for alias, block in groups.items()}


_EVENT = "outcome:person+place+thing+verb"
FORMS: Mapping[str, str] = {
    "happened": f"F1:{_EVENT}",
    "happened-role": "F1:outcome:person+place+role+thing+verb",
    "happened-no-place": "F1:outcome:person+thing+verb",
    "role": "F1:role:person+place",
    "superior": "F2:person:person",
    "badge": "F2:color:person",
    "rule": "F1:outcome:place+role+thing+verb",
    "premise": "F2:color:person+superior+superior_color",
    "override": "F2:color:own_color+person+superior",
    "queue": "F3:person:person",
}

_TRAIN_QUESTIONS = {
    "happened": """
        What did the {thing} do after {person} had {verb}ed that {thing} in {place} hall?
        In {place} hall {person} {verb}ed a {thing}. What did the {thing} do?
        {person} {verb}ed a {thing} at {place} hall. What became of the {thing}?
        Tell what happened to the {thing} which {person} {verb}ed inside {place} hall.
        Describe the {thing} after {person} {verb}ed that {thing} in {place} hall.
        For {place} hall, what followed when {person} {verb}ed a {thing}?
    """,
    "happened-role": """
        In {place} hall, {person}, a {role} by trade, {verb}ed a {thing}. What did the {thing} do?
        What became of one {thing} at {place} hall once {person}, working there as {role}, {verb}ed that {thing}?
        Picture {person}, a {role} of {place} hall, who {verb}s a {thing}. What does the {thing} do?
        If {person}, whose trade at {place} hall is {role}, {verb}s some {thing}, what does the {thing} do?
        {place} hall has a {role} named {person}. {person} {verb}ed a {thing}. Describe the {thing}.
        Tell what a {thing} did once the {role} {person} had {verb}ed a {thing} in {place} hall.
    """,
    "happened-no-place": """
        What did the {thing} do once {person} had {verb}ed that {thing}?
        {person} {verb}ed a {thing}. What became of the {thing}?
        Tell what followed when {person} {verb}ed a {thing}.
        Which change came over one {thing} once {person} had {verb}ed that one?
        How did the {thing} respond once {person} {verb}ed that {thing}?
        Describe how a {thing} reacted when {person} {verb}ed a {thing}.
    """,
    "role": """
        Which job does {person} have at {place} hall?
        At {place} hall, which trade does {person} follow?
        Name the job that {person} does for {place} hall.
        Which position belongs to {person} at {place} hall?
        What kind of work is {person} doing in {place} hall?
        In {place} hall, what sort of position is {person} in?
    """,
    "superior": """
        Who is directly above {person}?
        Which person gives {person} instructions?
        Name the one {person} takes direction from.
        Who stands one level over {person} on the family chart?
        To whom does {person} turn for orders?
        Identify the direct superior of {person}.
    """,
    "badge": """
        Which badge does {person} wear?
        What colour badge is {person} entitled to?
        Name the badge colour that applies to {person}.
        Which colour should {person}'s badge be?
        What colour would the badge on {person} be?
        Tell the colour of the badge worn by {person}.
    """,
    "rule": """
        At {place} hall, some {role} {verb}s one {thing}. What does the {thing} do?
        Imagine a {role} of {place} hall who {verb}s a {thing}. How does the {thing} react?
        In {place} hall, what happens to a {thing} if any {role} {verb}s that {thing}?
        What would a {thing} do in {place} hall, supposing some {role} had {verb}ed that {thing}?
        Tell the result for a {thing} that any {role} {verb}s at {place} hall.
        For a {role} at {place} hall who {verb}s a {thing}, what is the outcome?
    """,
    "premise": """
        Imagine {person} takes direction from {superior}, whose badge colour is {superior_color}. Which badge does {person} get?
        Say {superior} carries colour {superior_color} and {person} serves {superior}. What colour is {person}'s badge?
        Grant that {person} is junior to {superior}, whose insignia is {superior_color}. Name the insignia colour of {person}.
        If {superior} shows {superior_color} and {person} is placed under {superior}, which colour does {person} show?
        Assume {superior} manages {person} and the sign worn by {superior} reads {superior_color}. Which sign suits {person}?
        Let {person} be managed by {superior}, who displays {superior_color}. Which colour belongs on {person}?
    """,
    "override": """
        Imagine {person} takes direction from {superior}, while {person} personally received colour {own_color}. Which badge does {person} get?
        Say {person} serves {superior} but owns colour {own_color} privately. What colour is {person}'s badge?
        Assume {superior} manages {person}, and {person} was issued colour {own_color} alone. Which sign suits {person}?
        Grant that {person} is junior to {superior} yet personally carries colour {own_color}. Name the insignia colour of {person}.
        If {person} sits under {superior} and keeps colour {own_color} privately, which colour does {person} show?
        Let {person} be managed by {superior}, with {person} personally assigned {own_color}. Which colour belongs on {person}?
    """,
}

_DEV_QUESTIONS = {
    "happened": """
        How did the {thing} change once {person} {verb}ed that {thing} within {place} hall?
        Report the fate of the {thing} that {person} {verb}ed in {place} hall.
        {person} of {place} hall {verb}ed a {thing}. What was the effect on the {thing}?
        What was the effect on a {thing} when {person} {verb}ed a {thing} at {place} hall?
        Which reaction did {place} hall observe as {person} {verb}ed a {thing}?
        Recount what the {thing} did after {person} of {place} hall {verb}ed the {thing}.
    """,
    "happened-role": """
        Among the staff of {place} hall, {person}, employed as {role}, {verb}ed a {thing}. Report the effect.
        How did the {thing} respond when the {role} {person} of {place} hall {verb}ed the {thing}?
        Report the fate of one {thing} handled at {place} hall by {person}, {role} by trade, who {verb}ed that {thing}.
        With {person} as {role} in {place} hall and a {thing} being {verb}ed, what effect appears?
        At {place} hall, {role} {person} {verb}ed a {thing}. Which effect did the {thing} show?
        Recount how one {thing} reacted once {person}, {role} of {place} hall, had {verb}ed that {thing}.
    """,
    "happened-no-place": """
        How did the {thing} change once {person} {verb}ed that {thing}?
        Report the fate of one {thing} which {person} {verb}ed.
        What was the effect on the {thing} that {person} {verb}ed?
        Which reaction followed as {person} {verb}ed a {thing}?
        Recount what a {thing} did under the handling of {person}, after being {verb}ed.
        Say how a {thing} behaved after {person} {verb}ed a {thing}.
    """,
    "role": """
        Within {place} hall, what duty falls on {person}?
        Report the occupation of {person} inside {place} hall.
        What line of work does {person} follow within {place} hall?
        Of all the trades at {place} hall, which suits {person}'s record?
        Which occupation should the record of {place} hall give for {person}?
        Say what job {person} performs for {place} hall.
    """,
    "superior": """
        Whose orders does {person} carry out?
        Report who oversees {person}.
        Under which person does {person} serve?
        Who has charge of {person}?
        Point to the person who manages {person}.
        Say who ranks immediately above {person}.
    """,
    "badge": """
        Which shade of badge goes to {person}?
        Report the badge shade that {person} should display.
        What is the badge shade for {person}?
        Say which shade sits on {person}'s badge.
        Of the house badges, which one is {person}'s to wear?
        What shade ought {person}'s badge to show?
    """,
    "rule": """
        Within {place} hall, how does a {thing} react as some {role} {verb}s one {thing}?
        Report the effect a {role} of {place} hall has on a {thing} when the {role} {verb}s that {thing}.
        Say what a {thing} does after any {role} at {place} hall {verb}s that {thing}.
        Which reaction should {place} hall expect from a {thing} which some {role} {verb}s?
        What effect follows at {place} hall after some {role} {verb}s one {thing}?
        At {place} hall, predict how a {thing} behaves when some {role} {verb}s that one.
    """,
    "premise": """
        Consider {superior}, whose insignia shade is {superior_color}, and a junior {person}. Which shade does {person} carry?
        Take {person} as overseen by {superior}, and the shade of {superior} as {superior_color}. Which shade falls to {person}?
        Consider a case: {superior} oversees {person} and displays {superior_color}. Which shade shows on {person}?
        Suppose a junior named {person} joins under {superior}, insignia {superior_color}. Report the insignia of {person}.
        Work out the badge shade of {person}, given {superior_color} for {superior} and {superior} as overseer of {person}.
        Given that {superior} carries {superior_color} and oversees {person}, which shade suits {person}?
    """,
    "override": """
        Consider a junior {person} of {superior} with a private shade {own_color}. Which shade does {person} carry?
        Take {person} as overseen by {superior}, with {own_color} held privately by {person}. Which shade falls to {person}?
        Consider a case: {superior} oversees {person}, and {person} keeps private {own_color}. Which shade shows on {person}?
        Suppose a junior named {person} joins under {superior} but brings a private {own_color}. Report the insignia of {person}.
        Work out the badge shade of {person}, given {superior} as overseer and {own_color} as the private shade of {person}.
        Given that {superior} oversees {person} while {person} personally owns {own_color}, which shade suits {person}?
    """,
    "queue": """
        Who stood just ahead of {person} in the queue?
        In the queue, which person came immediately before {person}?
        Report the name of the one ahead of {person} in line.
        Who was standing in front of {person} while waiting?
        Name the person {person} queued behind.
        Which visitor held the place before {person} in line?
    """,
}

_SEALED_QUESTIONS = {
    "happened": """
        Picture {place} hall when {person} {verb}ed a {thing}: how did the {thing} turn out?
        In the case where {person} {verb}ed a {thing} at {place} hall, how did the {thing} turn out?
        Which sort of change did a {thing} undergo, having been {verb}ed by {person} at {place} hall?
        Of {place} hall: {person} {verb}ed one {thing}. Say how the {thing} turned out.
        After {person} of {place} hall {verb}ed the {thing}, what showed on the {thing}?
        Account for the {thing} that {person} {verb}ed near {place} hall.
    """,
    "happened-role": """
        As {role} at {place} hall, {person} {verb}ed a {thing}. How did the {thing} turn out?
        Concerning the {role} {person} of {place} hall, who {verb}ed a {thing}: describe the {thing}.
        Account for the {thing} once {person}, serving as {role} of {place} hall, had {verb}ed that {thing}.
        Which change did the {thing} undergo after {person}, a {role} near {place} hall, {verb}ed that {thing}?
        Of {place} hall, where the {role} is {person}: {person} {verb}ed one {thing}. Say how the {thing} turned out.
        In {place} hall {person} fills a {role} position and {verb}ed a {thing}. Describe the {thing}.
    """,
    "happened-no-place": """
        Account for the {thing} that {person} {verb}ed.
        How did a {thing} turn out, having been {verb}ed by {person}?
        Which change did a {thing} undergo after {person} {verb}ed that {thing}?
        Concerning {person}'s handling of one {thing} which was {verb}ed: describe the {thing}.
        When {person} {verb}ed a {thing}, how did the {thing} turn out?
        Say how a {thing} turned out under {person}'s handling, after being {verb}ed.
    """,
    "role": """
        Which duty does {place} hall assign to {person}?
        Concerning {place} hall, state the calling of {person}.
        What calling has {person} taken at {place} hall?
        At {place} hall, state the calling of {person}.
        Which of the hall trades matches {person} of {place} hall?
        For {person}, what station does {place} hall record?
    """,
    "superior": """
        Whose deputy is {person}?
        State the name of the chief of {person}.
        Who sits one step over {person}?
        To which chief is {person} attached?
        Which chief counts {person} among the subordinates?
        State who leads {person} directly.
    """,
    "badge": """
        State the tint that {person}'s badge shows.
        Which tint does {person}'s badge bear?
        Of all the badge tints, which is {person}'s?
        What tint would a badge pinned on {person} have?
        Concerning {person}, what is the tint of the badge?
        Identify the tint that marks {person}.
    """,
    "rule": """
        Concerning {place} hall: suppose some {role} {verb}s one {thing}. What change does the {thing} undergo?
        State how a {thing} turns out in {place} hall should any {role} {verb} that {thing}.
        Which change would a {thing} undergo under a {role} of {place} hall who {verb}s that one?
        When a {role} at {place} hall {verb}s a {thing}, how does the {thing} turn out?
        As lore of {place} hall states, what will a {thing} do after some {role} {verb}s that {thing}?
        Account for what a {role} of {place} hall does to a {thing} that the {role} {verb}s.
    """,
    "premise": """
        Set {superior} as chief of {person} with tint {superior_color} on {superior}. Identify the tint on {person}.
        Assume a deputy {person} of {superior}, with {superior} tinted {superior_color}. State the tint of {person}.
        In a made-up case, {superior} leads {person} and has tint {superior_color}. Which tint would {person} have?
        Let {superior} have tint {superior_color} and take {person} on as deputy. What tint does {person} get?
        Place {person} beneath {superior}, whose tint reads {superior_color}. Which tint reads on {person}?
        Set up {person} as a subordinate of {superior}, tint {superior_color}. State the tint for {person}.
    """,
    "override": """
        Set {superior} as chief of {person}, and give {person} a private tint {own_color}. Identify the tint on {person}.
        Assume a deputy {person} of {superior}, with {person} holding private tint {own_color}. State the tint of {person}.
        In a made-up case, {superior} leads {person}, yet {person} keeps tint {own_color} personally. Which tint would {person} have?
        Let {superior} take {person} on as deputy while {person} retains tint {own_color}. What tint does {person} get?
        Place {person} beneath {superior}; the private tint of {person} reads {own_color}. Which tint reads on {person}?
        Set up {person} as a subordinate of {superior} carrying a private tint {own_color}. State the tint for {person}.
    """,
    "queue": """
        State who waited directly ahead of {person}.
        Which person stood one spot earlier than {person} in the line?
        Whom did {person} stand behind in the queue?
        In the waiting line, identify the person preceding {person}.
        Say whose turn came just before the turn of {person}.
        Who held the spot right in front of {person}?
    """,
}

_SOURCES: Mapping[str, tuple[Mapping, Mapping]] = {
    "train": (_TRAIN_STATEMENTS, _TRAIN_QUESTIONS),
    "dev": (_DEV_STATEMENTS, _DEV_QUESTIONS),
    "sealed": (_SEALED_STATEMENTS, _SEALED_QUESTIONS),
}


@cache
def bank(split: str) -> TemplateBank:
    """분할의 틀 모음."""
    if split not in vocab.SPLITS:
        raise ValueError(f"unknown split: {split!r}")
    statements, questions = _SOURCES[split]
    return TemplateBank(split, dict(statements), _questions(questions))
