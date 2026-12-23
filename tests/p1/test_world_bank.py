"""toy_world_spec.md의 표와 코드의 상수, 이름의 규칙. 기대값은 시험이 문서에서 직접 읽는다."""

from __future__ import annotations

import hashlib
import re

import pytest

from experiments.p1.spk1.common.rows import VOCABS
from experiments.p1.spk1.toy_world import bank, make_word_list, names
from tests.p1.test_world_common import encoders, quoted, section, table


def test_values_are_the_table_of_the_document():
    found = {
        row[0].split()[-1]: tuple(row[1].split(", "))
        for row in table(section("### 2.1 "), "어휘")
    }
    assert found == VOCABS
    assert sum(map(len, found.values())) == 24


def test_onsets_vowels_and_codas_are_those_of_the_document():
    text = section("## 3. ")
    found = {
        re.search(r"\((\w+)", row[0]).group(1): tuple(row[1].split(", "))
        for row in table(text, "분할")
    }
    assert found == bank.ONSETS
    vowels = re.search(r"모음은 ([a-z, ]+)다", text).group(1)
    codas = re.search(r"받침은 \(없음\), ([a-z, ]+)이다", text).group(1)
    assert tuple(vowels.split(", ")) == bank.VOWELS
    assert ("", *codas.split(", ")) == bank.CODAS


def test_piece_and_correction_templates_are_the_table_of_the_document():
    pieces, corrections = {"main": {}, "cal": {}}, {"main": {}, "cal": {}}
    for kind, main, cal in table(section("### 5.1 "), "관계"):
        corrected = kind.startswith("정정")
        name = "rule" if kind == "규칙" else quoted(kind)[0]
        for split, cell in (("main", main), ("cal", cal)):
            if corrected:
                (corrections[split][name],) = quoted(cell)
            else:
                pieces[split][name] = quoted(cell)
    assert pieces == bank.PIECE_BANK
    assert corrections == bank.CORRECTION_BANK
    assert [len(t) for t in pieces["main"].values()] == [2] * 5


def test_question_templates_are_the_table_of_the_document():
    found = {"main": {}, "cal": {}}
    for kind, main, cal in table(section("### 5.2 "), "종류"):
        name = "hop2" if kind == "2-hop" else quoted(kind)[0]
        found["main"][name], found["cal"][name] = quoted(main), quoted(cal)
    assert found == bank.QUESTION_BANK


def test_header_prefix_and_instructions_are_in_the_document():
    assert f"`{bank.HEADER}`" in section("### 4.1 ")
    assert f"`{bank.SAME_SURFACE_PREFIX}`" in section("### 6.1 ")
    inputs = section("### 6.3 ")
    assert f"`{bank.INSTRUCTION}\\n{{질문}}`" in inputs
    assert f"`{bank.NOTES}\\n{{조각}}" in inputs


def test_neighbours_and_similar_pairs_are_those_of_the_document():
    def pairs(text):
        return tuple((int(a), int(b)) for a, b in re.findall(r"\(`c(\d)`,`c(\d)`\)", text))

    text = section("### 2.4 ")
    (row,) = [r for r in table(text, "이웃의 종류") if r[0] == "규칙이 다른 이웃"]
    assert pairs(row[1]) == bank.SHAPES["main"].different_rules
    assert pairs(text.split("보정 세계에서는")[1]) == bank.SHAPES["cal"].different_rules
    assert bank.SHAPES["main"].same_rules == tuple(
        (a, b) for half in ((0, 1, 2, 3), (4, 5, 6, 7)) for a in half for b in half if a < b
    )
    assert bank.SHAPES["cal"].same_rules == ()

    rule = re.search(r"\(`c0`,`c1`\).*?에 4쌍씩, .*?에 3쌍", section("## 3. ")).group()
    assert pairs(rule) == tuple(pair[:2] for pair in bank.SHAPES["main"].similar_pairs)
    assert [pair[2] for pair in bank.SHAPES["main"].similar_pairs] == [4, 4, 4, 3]
    assert bank.SHAPES["cal"].similar_pairs == ()


def test_seeds_follow_the_table_of_the_document():
    assert list(bank.seeds("main", 2001).values()) == [2001, 12001, 22001, 52001, 1]
    assert list(bank.seeds("cal", 1000).values()) == [1000, 11000, 21000, 51000, 100]
    rows = table(section("## 8. "), "분할")
    listed = {row[0]: row[1] for row in rows}
    assert listed["보정"] == str(bank.CAL_SEED)
    assert listed["판정"] == ", ".join(map(str, bank.JUDGEMENT_SEEDS))
    repeats = [int(n) for name, text in listed.items() if "되풀이" in name for n in text.split(",")]
    assert tuple(repeats) == bank.REPEAT_SEEDS
    first, last = map(int, listed["새 등록용 예비"].split(" ~ "))
    assert tuple(range(first, last + 1)) == bank.RESERVE_SEEDS


def test_corrections_by_relation():
    assert bank.correction_counts(0) == {"work": 3, "house": 3, "cloak": 2, "lamp": 2}
    assert bank.correction_counts(7) == {"work": 3, "house": 2, "cloak": 2, "lamp": 3}

    def total(contexts):
        counts = [bank.correction_counts(c).values() for c in range(contexts)]
        return [sum(column) for column in zip(*counts)]

    assert total(8) == [20, 20, 20, 20]
    assert total(2) == [5, 6, 5, 4]


# --- 이름 -------------------------------------------------------------------------


def test_examples_of_the_document_are_main_names_in_their_buckets():
    text = section("## 3. ")
    examples = re.search(r"판정 분할의 예: ([A-Za-z, ]+)\.", text).group(1).split(", ")
    assert examples == ["Zelmun", "Tormin"]
    for name in examples:
        parts = names.syllables(name, "main")
        assert parts[0] in bank.ONSETS["main"] and parts[3] in bank.ONSETS["main"]
        assert names.syllables(name, "cal") is None
    assert re.search(r"`Zelmun`은 묶음 (\d+), `Tormin`은 묶음 (\d+)", text).groups() == ("16", "18")
    assert [names.bucket(name) for name in examples] == [16, 18]
    digest = hashlib.sha256(b"Zelmun").hexdigest()
    assert int(digest[:16], 16) % 20 == 16


def test_the_grammar_makes_every_name_once_and_splits_share_none():
    grammar = {split: names.grammar(split) for split in ("main", "cal")}
    assert (len(grammar["main"]), len(grammar["cal"])) == (57600, 32400)
    assert all(len(set(found)) == len(found) for found in grammar.values())
    assert not set(grammar["main"]) & set(grammar["cal"])
    assert names.syllables("Drelgla", "main") == ("dr", "e", "l", "gl", "a", "")


@pytest.mark.parametrize("name", ["zelmun", "ZelMun", "Zelmunt", "Zel", "Sopan", "Zelmun ", ""])
def test_not_a_main_name(name):
    assert names.syllables(name, "main") is None


def test_similar_names_differ_by_one_vowel_or_one_coda():
    assert names.similar("Zelmun", "Zalmun", "main")
    assert names.similar("Zelmun", "Zemun", "main")
    assert names.similar("Zelmun", "Zelmus", "main")
    assert not names.similar("Zelmun", "Zelmun", "main")
    assert not names.similar("Zelmun", "Zalmus", "main")
    assert not names.similar("Zelmun", "Kelmun", "main")
    assert len(set(names.similar_names("Zelmun", "main"))) == 4 + 5 + 4 + 5
    assert all(names.similar("Zelmun", o, "main") for o in names.similar_names("Zelmun", "main"))


def test_candidates_pass_every_filter_and_the_counts_add_up():
    found, counts = names.candidates("main", 2001, encoders())
    assert found and all(names.bucket(name) == 1 for name in found)
    tokenizer = encoders()["s135"]
    assert {len(tokenizer.encode(" " + name).ids) for name in found} == {2, 3}
    listed = set().union(*names.lists()[0].values())
    assert not {name.lower() for name in found} & listed
    removed = sum(n for stage, n in counts.items() if stage not in ("grammar", "left"))
    assert counts["grammar"] - removed == counts["left"] == len(found)
    assert all(counts[stage] > 0 for stage in ("token_count", "english_word", "given_name"))
    assert "other_bucket" not in names.candidates("cal", 1000, encoders())[1]


def test_both_tokenizers_are_asked():
    class Longer:
        def encode(self, text, add_special_tokens):
            found = encoders()["s135"].encode(text, add_special_tokens=add_special_tokens)
            return type("Encoding", (), {"tokens": found.tokens + ["x"] * ("Z" in text) * 2})

    both = {"s135": encoders()["s135"], "s360": Longer()}
    found, _ = names.candidates("main", 2000, both)
    assert found and not any(name.startswith("Z") for name in found)


# --- 낱말 목록 -----------------------------------------------------------------------


def test_the_word_files_are_the_ones_the_record_describes():
    words, record = names.lists()
    for name in (names.WORDS, names.GIVEN_NAMES):
        lines = (names.DATA / name).read_text(encoding="ascii").splitlines()
        assert lines == sorted(set(lines)) and len(lines) == record[name]["words"]
        assert all(names.fits_grammar(word) for word in lines)
        assert {"sha256", "source_package", "source_version"} <= set(record[name])
    assert re.fullmatch(r"[0-9a-f]{64}", record[names.WORDS]["source_sha256"])
    assert {"baker", "melon"} <= words[names.WORDS] and "kevin" in words[names.GIVEN_NAMES]
    copyright_text = (names.DATA / record[names.WORDS]["source_copyright"]).read_text("utf-8")
    assert "Copyright 2000-2011 by Kevin Atkinson" in copyright_text


def test_a_changed_word_file_is_refused(tmp_path, monkeypatch):
    for path in names.DATA.iterdir():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    with (tmp_path / names.WORDS).open("a") as stream:
        stream.write("zelmun\n")
    monkeypatch.setattr(names, "DATA", tmp_path)
    names.lists.cache_clear()
    try:
        with pytest.raises(names.NameSupplyError):
            names.lists()
    finally:
        names.lists.cache_clear()


def test_the_script_keeps_only_words_of_the_name_grammar(tmp_path):
    source = tmp_path / "list"
    source.write_text("Kelvin\nkelvin\nmelon\nmelon's\nstone\ncafé\nZelmun\nthe\n", "utf-8")
    assert make_word_list.select(source.read_text("utf-8")) == ["kelvin", "melon", "zelmun"]
    out = tmp_path / "out"
    out.mkdir()
    make_word_list.main(["--source", str(source), "--version", "1", "--out", str(out)])
    assert (out / names.WORDS).read_text() == "kelvin\nmelon\nzelmun\n"
    assert (out / names.SOURCE).is_file()
