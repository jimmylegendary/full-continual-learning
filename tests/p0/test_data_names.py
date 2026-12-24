"""이름 공급자와 여섯 검사, 단어 목록, tokenizer 읽기.

tokenizer가 필요한 시험은 두 가지를 쓴다. (1) 손으로 만든 작은 BPE: 어떤 글이 몇 token인지
여기서 정하고 손으로 센 값이다. (2) `tests/p0/tiny_model.py`로 만든 **시험용 소형 tokenizer**.
(2)에서 이름이 통과해도 실제 SmolLM2 tokenizer에서 통과한다는 뜻이 아니다. 실제 tokenizer로의
확인은 저장소의 시험이 아니다.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
from itertools import combinations
from pathlib import Path

import pytest
from tokenizers import Tokenizer, decoders, models, pre_tokenizers

from fcl.bench.audit import split_text
from fcl.bench.data import names as N
from fcl.bench.data import wordlists
from fcl.bench.data.tokens import TokenCounter
from fcl.contracts.errors import FormatError
from tests.p0 import tiny_model

# docs/18 §3.8과 data-spec §3.4의 값.
_PERSON_LENGTHS = range(6, 9)
_SHORT_LENGTHS = range(4, 7)


def hand_counter(folder: Path, chunks: tuple[str, ...]) -> TokenCounter:
    """`chunks`의 글 조각(앞 공백 포함)이 각각 token 하나가 되는 tokenizer. 그 밖의 글은
    byte 하나가 token 하나다.
    """
    vocab = {symbol: i for i, symbol in enumerate(sorted(pre_tokenizers.ByteLevel.alphabet()))}
    merges: list[tuple[str, str]] = []
    for chunk in chunks:
        symbols = list(chunk.replace(" ", "Ġ"))
        head = symbols[0]
        for symbol in symbols[1:]:
            if (head, symbol) not in merges:
                merges.append((head, symbol))
            head += symbol
            vocab.setdefault(head, len(vocab))
    tokenizer = Tokenizer(models.BPE(vocab=vocab, merges=merges))
    tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tokenizer.decoder = decoders.ByteLevel()
    folder.mkdir(exist_ok=True)
    tokenizer.save(str(folder / "tokenizer.json"))
    return TokenCounter(folder)


def _syllables(inventory: N.Syllables) -> list[str]:
    return [
        onset + vowel + coda
        for onset in inventory.onsets
        for vowel in inventory.vowels
        for coda in ("", *inventory.codas)
    ]


def build_test_counter(folder: Path) -> TokenCounter:
    """시험용 소형 tokenizer. 말뭉치에 세 분할의 음절을 더해, 두 음절 이름이 2~4 token이 되게
    한다. 실제 tokenizer에서의 통과를 말하지 않는다.
    """
    generator = random.Random(1)
    every = [syllable for inventory in N.INVENTORY.values() for syllable in _syllables(inventory)]
    lines = [
        f"{syllable.capitalize()} met {generator.choice(every)} near the {syllable} mill."
        for _ in range(4)
        for syllable in every
    ]
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus() + lines, folder, 4096)
    return TokenCounter(folder)


@pytest.fixture(scope="module")
def counter(tmp_path_factory):
    return build_test_counter(tmp_path_factory.mktemp("tokenizer"))


def _fill(provider: N.NameProvider, persons=370, near=30, places=60, things=140, verbs=12):
    """세계 하나의 이름. 근접 쌍은 서로 다른 앞 `near`명에게 하나씩 붙인다."""
    given = [provider.person() for _ in range(persons)]
    pairs = [(base, provider.near_person(base)) for base in given[:near]]
    for _ in range(places):
        provider.place()
    for _ in range(things):
        provider.thing()
    for _ in range(verbs):
        provider.verb()
    return pairs


@pytest.fixture(scope="module")
def dev_world(counter):
    provider = N.NameProvider("dev", 11, counter)
    pairs = _fill(provider)
    return provider, pairs


# --- tokenizer 읽기 ---------------------------------------------------------------


def test_token_counter_counts_hand_made_pieces(tmp_path):
    counter = hand_counter(tmp_path / "t", (" Tor", "vane"))
    assert counter.pieces(" Torvane") == (" Tor", "vane")
    assert counter.count(" Torvane") == 2
    assert counter.count("Torvane") == 4  # 앞 공백이 없으면 T o r 와 vane


def test_token_counter_identifies_the_file(tmp_path):
    counter = hand_counter(tmp_path / "t", (" Tor",))
    digest = hashlib.sha256((tmp_path / "t" / "tokenizer.json").read_bytes()).hexdigest()
    assert counter.sha256 == digest
    assert counter.id == f"tokenizer-{digest[:12]}"
    assert counter.record() == {"id": counter.id, "sha256": digest}
    assert TokenCounter(tmp_path / "t", "org--model-1.5").id == "org--model-1.5"


def test_token_counter_refuses_bad_input(tmp_path):
    with pytest.raises(FormatError):
        TokenCounter(tmp_path / "missing")
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "tokenizer.json").write_text("{}", encoding="utf-8")
    with pytest.raises(FormatError):
        TokenCounter(tmp_path / "bad")
    hand_counter(tmp_path / "ok", (" Tor",))
    with pytest.raises(FormatError):
        TokenCounter(tmp_path / "ok", "org/model")  # 파일 이름에 넣을 수 없다


# --- 단어 목록 ----------------------------------------------------------------------

_RESOURCES = Path(wordlists.__file__).parent / "resources"


def test_word_list_is_the_recorded_extract():
    data = (_RESOURCES / "american-english-4plus.txt").read_bytes()
    assert len(data) == 589_704
    assert data.count(b"\n") == 63_072
    assert hashlib.sha256(data).hexdigest() == (
        "646ca21c1a00c092ffea3338c47d18c53c286494b36e8316f3c12f0023da9ada"
    )
    license_text = (_RESOURCES / "wamerican.copyright").read_bytes()
    assert hashlib.sha256(license_text).hexdigest() == (
        "1d7c0128f6c72d2270bf1b271b37a3a21267f759161b68c4dc6c501574c0892e"
    )
    provenance = json.loads((_RESOURCES / "wamerican.provenance.json").read_text("utf-8"))
    assert provenance["package"] == "wamerican"
    assert provenance["package_version"] == "2020.12.07-2"
    assert provenance["source_file"] == "american-english"
    assert provenance["source_sha256"] == (
        "9f513f1ceadb6a01c5485b7dbdfd5118dc66cd70b59cae2851292112d4066a32"
    )
    assert not any("/usr/" in str(value) for value in provenance.values())


def test_words_are_read_from_the_package_only(monkeypatch):
    opened = []
    real_open = io.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    wordlists.common_words.cache_clear()
    monkeypatch.setattr(io, "open", spy)
    words = wordlists.common_words()
    monkeypatch.undo()
    assert opened == [str(_RESOURCES / "american-english-4plus.txt")]
    assert len(words) == 63_072
    assert {"keeper", "warden", "harbor", "garden"} <= words


def test_common_names_are_a_hand_written_list():
    names = wordlists.common_names()
    assert {"joseph", "maria", "nakamura", "sharma"} <= names
    assert all(name.isalpha() and name.islower() for name in names)
    assert "직접 적은 목록" in wordlists.__doc__


# --- 여섯 검사: 꼴 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind, name, ok",
    [
        ("person", "Torvane", True),
        ("person", "Dexilan", True),
        ("person", "Torva", False),  # 5글자
        ("person", "Torvanedy", False),  # 9글자
        ("person", "torvane", False),
        ("person", "TorVane", False),
        ("person", "Torvan9", False),
        ("place", "Vell", True),
        ("place", "Vellen", True),
        ("place", "Vel", False),
        ("place", "Vellena", False),  # 7글자
        ("thing", "drell", True),
        ("thing", "Drell", False),
        ("verb", "blenk", True),
        ("verb", "blenked", False),  # 7글자
    ],
)
def test_name_shape(kind, name, ok):
    assert N.check_shape(kind, name) is ok


# --- 검사 1: token 수 ----------------------------------------------------------------


@pytest.mark.parametrize(
    "chunks, ok",
    [
        ((" Torvane",), False),  # 1 token
        ((" Tor", "vane"), True),  # 2
        ((" To", "rv", "an"), True),  # ' To', 'rv', 'an', 'e' = 4
        ((" To", "rv"), False),  # ' To', 'rv', 'a', 'n', 'e' = 5
        ((" To",), False),  # ' To' r v a n e = 6
    ],
)
def test_check1_token_count(tmp_path, chunks, ok):
    assert N.check_token_count("Torvane", hand_counter(tmp_path / "t", chunks)) is ok


# --- 검사 2: 흔한 영어 단어 조각 ----------------------------------------------------


def test_check2_common_pieces(tmp_path):
    counter = hand_counter(tmp_path / "t", (" Tor", "vane"))
    words = {"vane", "tor"}
    assert N.check_common_pieces("Torvane", counter, words) is False  # 'vane'
    assert N.check_common_pieces("Torvane", counter, {"tor"}) is True  # 3글자는 보지 않는다
    assert N.check_common_pieces("Torvane", counter, {"VANE".casefold()}) is False
    upper = hand_counter(tmp_path / "u", (" Vane", "ly"))
    assert N.check_common_pieces("Vanely", upper, {"vane"}) is False  # 대소문자 무시


# --- 검사 3: 사전과 사람 이름 -------------------------------------------------------


def test_check3_dictionary():
    words = {"garden", "blenks", "mosted"}
    people = {"joseph"}
    assert N.check_dictionary("person", "Torvane", words, people) is True
    assert N.check_dictionary("person", "Garden", words, people) is False
    assert N.check_dictionary("person", "Joseph", words, people) is False
    assert N.check_dictionary("thing", "garden", words, people) is False
    # 동사는 -ed, -s 꼴도 본다
    assert N.check_dictionary("verb", "blenk", words, people) is False
    assert N.check_dictionary("verb", "most", words, people) is False
    assert N.check_dictionary("verb", "drell", words, people) is True
    assert N.check_dictionary("thing", "blenk", words, people) is True


# --- 검사 4: 접두 --------------------------------------------------------------------


def test_check4_no_prefix():
    assert N.check_no_prefix("Velt", ["Vellor", "drell"]) is True
    assert N.check_no_prefix("Vell", ["Vellor"]) is False  # 앞이 접두
    assert N.check_no_prefix("Vellor", ["vell"]) is False  # 뒤가 접두
    assert N.check_no_prefix("Vell", ["vell"]) is False  # 같은 이름


def test_audit_names_reports_each_violation(tmp_path):
    counter = hand_counter(tmp_path / "t", (" To", "rvan", " Vel"))
    clean = {"person": ["Torvane"], "place": ["Vell"], "thing": [], "verb": []}
    assert N.audit_names(clean, counter, words=set(), people=set()) == []
    bad = {"person": ["Torvane", "Torvaneer"], "place": ["Vell"], "thing": ["vell"], "verb": []}
    found = N.audit_names(bad, counter, words=set(), people=set())
    assert ("person", "Torvane", "prefix") in found
    assert ("person", "Torvaneer", "shape") in found
    assert ("place", "Vell", "prefix") in found or ("thing", "vell", "prefix") in found
    common = N.audit_names(clean, counter, words={"rvan"}, people=set())
    assert common == [("person", "Torvane", "common-piece")]


# --- 검사 5: 근접 쌍 -----------------------------------------------------------------


def test_edit_distance_by_hand():
    assert N.edit_distance("kitten", "sitting") == 3
    assert N.edit_distance("Torvane", "Torvana") == 1
    assert N.edit_distance("Torvane", "torvan") == 1
    assert N.edit_distance("Torvane", "Trovane") == 2  # 인접 전치
    assert N.edit_distance("Torvane", "Torvane") == 0


def test_check5_near_pair(tmp_path):
    counter = hand_counter(tmp_path / "t", (" Tor", "vane", "vana", "vani"))
    assert N.check_near_pair("Torvane", "Torvana", counter) is True  # 2 token 대 2 token
    assert N.check_near_pair("Torvane", "Torvani", counter) is True
    assert N.check_near_pair("Torvane", "Torvane", counter) is False  # 거리 0
    assert N.check_near_pair("Torvane", "Zorvuna", counter) is False  # 거리 3 이상
    # ' Tor' 'vane' = 2 token. ' Tor' 'va' 'y' 'e' = 4 token(차 2). ' Tor' 'vane' 'x' = 3(차 1).
    lone = hand_counter(tmp_path / "u", (" Tor", "vane"))
    assert lone.pieces(" Torvaye") == (" Tor", "va", "y", "e")
    assert N.edit_distance("Torvane", "Torvaye") == 1
    assert N.check_near_pair("Torvane", "Torvaye", lone) is False
    assert N.check_near_pair("Torvane", "Torvanex", lone) is True


# --- 검사 6: 선택지 ------------------------------------------------------------------


def test_check6_options(tmp_path):
    counter = hand_counter(tmp_path / "t", (" glo", "wed", " froze", " shra", "nk"))
    # ' glo' 'wed' = 2, ' froze' = 1, ' shra' 'nk' = 2 token
    assert N.check_options(["glowed", "shrank", "glowed", "shrank"], counter) is True
    assert N.check_options(["glowed", "froze", "shrank", "shrank"], counter) is True  # 차 1
    assert counter.count(" dimmed") >= 4  # byte마다 token: 글자 수는 같아도 token 차가 크다
    assert N.check_options(["glowed", "shrank", "dimmed", "shrank"], counter) is False
    long = hand_counter(tmp_path / "u", (" drifted", " rang", " sank", " split"))
    values = ["drifted", "rang", "sank", "split"]
    assert [long.count(f" {value}") for value in values] == [1, 1, 1, 1]
    assert N.check_options(values, long) is False  # token 차 0, 글자 7 대 4
    with pytest.raises(ValueError):
        N.check_options(["glowed", "froze", "shrank"], counter)


def test_check6_refuses_a_token_spread_of_two(tmp_path):
    """글자 수는 모두 6이고 token 수만 1, 2, 3으로 다르다."""
    counter = hand_counter(tmp_path / "t", (" glowed", " shra", "nk", " di", "mm", "ed"))
    assert [counter.count(f" {value}") for value in ("glowed", "shrank", "dimmed")] == [1, 2, 3]
    assert N.check_options(["glowed", "shrank", "glowed", "shrank"], counter) is True  # 차 1
    assert N.check_options(["shrank", "dimmed", "shrank", "dimmed"], counter) is True  # 차 1
    assert N.check_options(["glowed", "dimmed", "glowed", "dimmed"], counter) is False  # 차 2


def test_failed_name_check_reports_the_first_reason(tmp_path):
    counter = hand_counter(tmp_path / "t", (" Tor", "vane"))
    check = N.failed_name_check
    assert check("person", "Torvane", counter, set(), set()) is None
    assert check("person", "To", counter, set(), set()) == "shape"
    assert check("person", "Torvane", counter, {"vane"}, set()) == "common-piece"
    assert check("person", "Torvane", counter, {"torvane"}, set()) == "dictionary"
    assert check("person", "Zorbkul", counter, set(), set()) == "token-count"


# --- 분할의 음절 ---------------------------------------------------------------------


def test_onsets_are_split_12_6_6_and_disjoint():
    train, dev, sealed = (N.INVENTORY[s] for s in ("train", "dev", "sealed"))
    assert (len(train.onsets), len(dev.onsets), len(sealed.onsets)) == (12, 6, 6)
    for first, second in combinations((train, dev, sealed), 2):
        assert not set(first.onsets) & set(second.onsets)
        assert not set(first.vowels) & set(second.vowels)
        assert not set(first.codas) & set(second.codas)
    for inventory in (train, dev, sealed):
        assert all(set(onset).isdisjoint("aeiou") for onset in inventory.onsets)
        assert all(vowel[0] in "aeiou" for vowel in inventory.vowels)
    everything = [v for inv in (train, dev, sealed) for v in inv.vowels]
    assert any(len(vowel) == 2 for vowel in everything)  # 겹모음
    assert any(len(c) == 2 for inv in (train, dev, sealed) for c in inv.codas)  # 겹받침


# --- 공급자 --------------------------------------------------------------------------


def test_one_dev_world_meets_the_targets(dev_world, counter):
    provider, _ = dev_world
    names = provider.names
    assert {kind: len(found) for kind, found in names.items()} == {
        "person": 400,
        "place": 60,
        "thing": 140,
        "verb": 12,
    }
    assert N.audit_names(names, counter) == []  # 검사 1~4, 이름끼리 접두 0
    assert len({n.lower() for found in names.values() for n in found}) == 612
    assert all(len(n) in _PERSON_LENGTHS and n[0].isupper() for n in names["person"])
    for kind in ("place", "thing", "verb"):
        assert all(len(n) in _SHORT_LENGTHS for n in names[kind])
    assert all(n[0].isupper() for n in names["place"])
    assert all(n.islower() for n in (*names["thing"], *names["verb"]))


def test_fifteen_percent_of_persons_are_in_near_pairs(dev_world, counter):
    provider, pairs = dev_world
    for base, near in pairs:
        assert N.check_near_pair(base, near, counter), (base, near)
    persons = provider.names["person"]
    close = {
        name
        for first, second in combinations(persons, 2)
        if N.edit_distance(first, second) <= 2
        for name in (first, second)
    }
    assert close == {name for pair in pairs for name in pair}  # 우연한 쌍이 없다
    assert len(close) / len(persons) == pytest.approx(0.15)


def test_same_seed_gives_the_same_names(counter):
    def run(seed):
        provider = N.NameProvider("dev", seed, counter)
        _fill(provider, persons=40, near=3, places=5, things=8, verbs=4)
        return provider.names

    assert run(5) == run(5)
    assert run(5) != run(6)


def test_names_stay_in_the_syllables_of_the_split(counter):
    provider = N.NameProvider("sealed", 3, counter)
    persons = [provider.person() for _ in range(20)]
    near = [provider.near_person(name) for name in persons[:5]]
    syllables = _syllables(N.INVENTORY["sealed"])
    for name in (*persons, *near):
        lowered = name.lower()
        assert any(
            lowered.startswith(first) and lowered[len(first) :] in syllables
            for first in syllables
        ), name


def test_near_person_needs_a_name_it_gave(counter):
    with pytest.raises(ValueError):
        N.NameProvider("dev", 1, counter).near_person("Torvane")


def test_supply_failure_is_reported(tmp_path):
    # 글자 하나가 token 하나라 검사 1에서 모두 걸린다
    provider = N.NameProvider("dev", 1, hand_counter(tmp_path / "t", ()), max_attempts=50)
    with pytest.raises(N.NameSupplyError):
        provider.person()
    assert provider.rejected["person", "token-count"] > 0
    assert provider.names["person"] == ()


def test_unknown_split_is_refused(counter):
    with pytest.raises(ValueError):
        N.NameProvider("test", 1, counter)


def test_two_thousand_names_per_split_do_not_cross(counter):
    drawn = {}
    for split in ("train", "dev", "sealed"):
        have: dict[str, None] = {}
        for seed in range(60):
            provider = N.NameProvider(split, 1000 + seed, counter)
            have.update(dict.fromkeys(provider.person() for _ in range(300)))
            if len(have) >= 2000:
                break
        drawn[split] = tuple(have)[:2000]
        assert len(drawn[split]) == 2000, split
    leaks = split_text.check_names(drawn, counter)
    assert leaks.shared_strings == ()  # L5: 문자열 일치 0
    assert set(leaks.first_token_rates) == {
        (a, b) for a in drawn for b in drawn if a != b
    }
    assert all(0.0 <= rate <= 1.0 for rate in leaks.first_token_rates.values())


def test_name_leak_check_finds_shared_names(tmp_path):
    counter = hand_counter(tmp_path / "t", (" To", " Ve"))
    leaks = split_text.check_names(
        {"train": ["Torvane", "Velmar"], "dev": ["torvane", "Torvix"], "sealed": []}, counter
    )
    assert leaks.shared_strings == (("train", "dev", "torvane"),)  # 대소문자 무시
    # train: Torvane의 ' To'는 dev(Torvix)에도 있고 Velmar의 ' Ve'는 없다. dev: torvane의
    # 첫 token은 빈칸 하나뿐이라 train에 없고 Torvix의 ' To'는 있다.
    assert leaks.first_token_rates["train", "dev"] == 0.5
    assert leaks.first_token_rates["dev", "train"] == 0.5
