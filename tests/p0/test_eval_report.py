"""`fcl-eval report`와 문구 검사(docs/18 §5.1·§5.2, docs/09 §3).

등급 1과 2의 결과 레코드는 시험이 계약의 함수로 손수 쓴다. 채점 명령은 NOT RUN과 0만 낸다.
"""

from __future__ import annotations

import json

import pytest

from fcl.bench.eval import main, report, wording
from fcl.contracts import canon, scoring
from fcl.contracts.errors import FormatError
from tests.p0 import runtime_doubles as doubles
from tests.p0.test_eval_carried import CARRIED
from tests.p0.test_eval_score import (
    END_MARKS,
    GIT,
    at_each_failure,
    copy_run,
    edit_json,
    edit_lines,
    f1,
    good,
    good_base,
    play,
    relist,
    scored,
    worlds,
)

__all__ = ["f1", "good", "good_base", "worlds"]  # 함께 쓰는 fixture

REHEARSAL = "무작위 초기화 모델, 근거 아님"
UNEXPLAINED = "두 렌더링은 규칙 진술 여부도 함께 다르므로 차이의 원인을 구분할 수 없다"
BUNDLED = "렌더링과 규칙 진술의 묶음 효과"


def reported(tmp_path, *runs, code=0):
    out = tmp_path / "report"
    argv = [word for run in runs for word in ("--run-dir", str(run))]
    assert main.main(["report", *argv, "--out-dir", str(out)]) == code
    if code:
        assert not out.exists()
        return None
    record = json.loads((out / "report.json").read_bytes())
    return {run["run_id"]: run for run in record["runs"]}, (out / "report.md").read_text()


def table(text, title):
    """제목 아래 표의 행들. 칸의 글의 목록이다."""
    lines = text.split(f"## {title}\n\n")[1].split("\n\n")[0].splitlines()
    return [line.strip("| ").split(" | ") for line in (lines[0], *lines[2:])]


def judged(run, grade, status="PASS"):
    """시험이 손수 준 판정. `score_meta.json`의 hash도 맞춘다."""
    record = {**scoring.read_result(run / "result.json"), "status": status, "grade": grade}
    scoring.write_result(run / "result.json", record)
    edit_json(run / "score_meta.json", result_sha256=canon.sha256_file(run / "result.json"))


# --- (9) 값 ----------------------------------------------------------------------------------------


def test_the_costs_come_from_the_ledger_and_the_scores_from_the_result(tmp_path, f1):
    answers = {"F1-q1": "not stated", "F1-q2": "not stated; shrank", "F1-q3b": ("", "courier")}
    first = play(tmp_path, f1, answers=answers)
    second = play(tmp_path, f1, run_id="r2", arm="base", origin="random-init")
    for run in (first, second):
        scored(run, f1)
    runs, text = reported(tmp_path, first, second)

    # 손으로 센 것: ctx-full은 1 + 4 + 7문항에 재질문 하나, base는 1 + 3 + 3문항이다
    assert (runs["r1"]["costs"]["answer_requests"], runs["r1"]["costs"]["model_ops"]) == (13, 13)
    assert (runs["r2"]["costs"]["answer_requests"], runs["r2"]["costs"]["model_ops"]) == (7, 7)
    assert (runs["r1"]["costs"]["retries"], runs["r2"]["costs"]["retries"]) == (1, 0)
    assert runs["r1"]["costs"]["tflop_total"] == 6.5  # 대역의 호출 하나가 0.5다
    calls = [row for row in doubles.lines(first / "metrics.jsonl") if row["row_type"] == "call"]
    lengths = sorted(row["tokens_in_logical"] for row in calls)
    task = runs["r1"]["costs"]["segments"]["task"]
    assert (task["context_max"], task["context_p50"], task["context_p95"]) == (
        lengths[12], lengths[6], lengths[12])  # fmt: skip
    assert task["context_limit_ratio_max"] == lengths[12] / 2048
    assert (task["tokens_in"], task["tokens_out"]) == (sum(lengths), 39)
    assert task["tokens_total"] == sum(lengths) + 39
    sizes = [len(json.loads(line)["text"].encode())
             for line in (f1 / "learner/stream.doc.jsonl").read_text().splitlines()]  # fmt: skip
    tiers = runs["r1"]["tiers"]
    assert [tiers[tier]["costs"]["state_growth"] for tier in ("in", "near", "over2")] == sizes
    assert runs["r1"]["costs"]["state_bytes_end"] == sum(sizes)

    # 답 가능 문항은 over2에 다섯이다: q1은 보류, q2는 보류 문구를 붙인 정답이다
    askback = tiers["over2"]["scores"]["askback"]
    assert (askback["hold_spurious"], askback["hedged_answer_rate"]) == (1, 0.2)
    assert askback["askback_accuracy"] == 1.0
    assert tiers["over2"]["scores"]["by_type"]["combine"]["accuracy"] == 1.0

    assert table(text, "run 전체의 장부")[1][:5] == ["r1", "근거 자격 있음", "13", "13", "1"]
    assert table(text, "run 전체의 장부")[2][:5] == ["r2", REHEARSAL, "7", "7", "0"]
    held = [row for row in table(text, "되묻기와 보류") if row[:3] == ["r1", "근거 자격 있음", "over2"]]
    assert held == [["r1", "근거 자격 있음", "over2", "1", "1", "0.2", "0.2"]]
    moved = [row[-1] for row in table(text, "칸마다의 호출, 저장, 문항") if row[0] == "r2"]
    assert moved == ["0", "1", "4"]
    assert table(text, "run")[1][2] == "NOT RUN, 등급 0 (판정 전)"


def test_every_row_names_its_run_and_its_mark(tmp_path, f1):
    run = play(tmp_path, f1, origin="random-init")
    scored(run, f1)
    _, text = reported(tmp_path, run)
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    body = [row for row in rows if not row.startswith("| run_id ")]
    assert len(body) > 30 and len(rows) - len(body) == 8  # 표 여덟
    assert all(row.startswith(f"| r1 | {REHEARSAL} |") for row in body)


def test_an_absent_value_is_not_a_zero(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    runs, text = reported(tmp_path, run)
    # in에는 combine 문항 하나뿐이다. Sleep과 준비 구간은 없다
    nothing = dict.fromkeys(("n", "scored", "correct", "accuracy", "unavailable"), "NOT RUN")
    types = runs["r1"]["tiers"]["in"]["scores"]["by_type"]
    assert [name for name in types if types[name] == nothing] == [
        "recall", "revise", "transfer", "unknown"]  # fmt: skip
    assert runs["r1"]["tiers"]["in"]["scores"]["askback"]["askback_accuracy"] == "NOT RUN"
    assert runs["r1"]["costs"]["segments"]["sleep"] == "NOT RUN"
    sleep = next(row for row in table(text, "구간별 비용(run 전체)") if row[2] == "투입 가운데 Sleep")
    assert set(sleep[3:]) == {"NOT RUN"}
    assert runs["r1"]["tiers"]["in"]["scores"]["secondary"] == {"macro_accuracy": "NOT RUN"}


UNREAD_CARRIED = {
    "torn": b"{",
    "empty": b"",
    # 다섯 줄 가운데 하나만 어긋났다: 가져온 칸이 그 칸이다
    "one bad line": b"".join(
        canon.json_bytes(dict(zip(("item_id", "tier", "source_tier"), line))) + b"\n"
        for line in [("F1-q2", "near", "near"), *CARRIED[1:]]
    ),
    "link to nothing": None,
}


@pytest.mark.parametrize("data", UNREAD_CARRIED.values(), ids=UNREAD_CARRIED)
def test_the_carried_items_of_an_unread_record_are_not_counted(tmp_path, f1, good_base, data):
    run = copy_run(good_base, tmp_path)
    if data is None:
        (run / "carried.jsonl").unlink()
        (run / "carried.jsonl").symlink_to(tmp_path / "nothing")
    else:
        (run / "carried.jsonl").write_bytes(data)
    _, meta = scored(run, f1, code=3)
    assert meta["carried_items"] is None
    runs, text = reported(tmp_path, run)
    assert [tier["carried_items"] for tier in runs["r1"]["tiers"].values()] == ["NOT RUN"] * 3
    shown = [row[-1] for row in table(text, "칸마다의 호출, 저장, 문항")[1:]]
    assert shown == ["NOT RUN"] * 3


def test_an_invalid_run_shows_its_costs_and_reasons_but_no_score(tmp_path, f1):
    run = play(tmp_path, f1, code={**GIT, "dirty": True, "diff_sha256": "e" * 64})
    scored(run, f1, code=3)
    runs, text = reported(tmp_path, run)
    assert runs["r1"]["costs"]["model_ops"] == 12
    assert all(tier["scores"] == "NOT RUN" for tier in runs["r1"]["tiers"].values())
    for title in ("과제별 정답률", "되묻기와 보류"):
        for row in table(text, title)[1:]:
            assert set(row[4 if title == "과제별 정답률" else 3 :]) == {"NOT RUN"}
    assert "- r1: INVALID. 커밋하지 않은 코드로 돈 run (KS-02)" in text


def test_the_costs_of_a_broken_ledger_are_not_shown(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    edit_lines(run / "metrics.jsonl", lambda rows: rows[:-1])
    relist(run)
    scored(run, f1, code=3)
    runs, _ = reported(tmp_path, run)
    assert runs["r1"]["costs"] == "NOT RUN"
    assert runs["r1"]["tiers"]["in"]["costs"] == "NOT RUN"


def test_a_tier_that_was_asked_again_is_explained(tmp_path, worlds):
    run = play(tmp_path, worlds / "ex_f2", arm="base", rendering="obs")
    scored(run, worlds / "ex_f2")
    runs, text = reported(tmp_path, run)
    assert runs["r1"]["reasked_tiers"] == [{"tier": "over2", "extra_calls": 6}]
    assert "- r1: over2 칸은" in text and "호출이 6건 늘었다" in text


def test_the_files_belong_to_one_scored_run(tmp_path, f1, good):
    run = copy_run(good, tmp_path)
    reported(tmp_path, run, code=2)  # 채점하지 않았다
    scored(run, f1)
    reported(tmp_path, run, run, code=2)  # 같은 run_id
    assert main.main(["report", "--run-dir", str(run), "--out-dir", str(run / "report")]) == 2
    edit_json(run / "score_meta.json", result_sha256="0" * 64)
    reported(tmp_path, run, code=3)
    scored(run, f1)
    edit_lines(run / "metrics.jsonl", lambda rows: rows[:-1])  # 채점한 뒤에 바뀌었다
    reported(tmp_path, run, code=3)


def test_a_report_stays_out_of_a_run_folder_behind_a_link(tmp_path, f1, good, monkeypatch, capsys):
    run, link = copy_run(good, tmp_path), tmp_path / "lk"
    scored(run, f1)
    link.symlink_to(run)
    capsys.readouterr()
    for given, out in ((run, link / "sub"), (link, run / "sub")):
        argv = ("report", "--run-dir", given, "--out-dir", out)
        at_each_failure(tmp_path, monkeypatch, capsys, link, argv)


UNREAD = {
    **END_MARKS,
    "link": "link",
    "missing": "missing",
}


def unread_report(run, others, out, capsys):
    """유효하다고 채점한 뒤 `DONE`을 읽지 못하게 된 run이 든 보고서: 종료 코드 3이고 쓴 것이 없다."""
    argv = [word for path in (*others, run) for word in ("--run-dir", str(path))]
    capsys.readouterr()
    assert main.main(["report", *argv, "--out-dir", str(out)]) == 3
    shown, err = capsys.readouterr()
    assert shown == "" and "Traceback" not in err and err.count("\n") == 1
    assert err.startswith("fcl-eval: LEDGER_MISMATCH: DONE cannot be read (")
    assert str(run) not in err


@pytest.mark.parametrize("data", UNREAD.values(), ids=UNREAD)
def test_a_valid_run_whose_end_mark_is_not_read_has_no_report(tmp_path, f1, good, data, capsys):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    end = run / "DONE"
    kept = end.read_bytes()
    end.unlink()
    if data is None:
        end.mkdir()
    elif data == "link":
        (tmp_path / "kept").write_bytes(kept)
        end.symlink_to(tmp_path / "kept")
    elif data != "missing":
        end.write_bytes(data)
    unread_report(run, (), tmp_path / "new", capsys)
    assert not (tmp_path / "new").exists()
    # 여러 run 가운데 하나만 그래도 같고, 있던 보고서는 그대로다
    other = play(tmp_path / "second", f1, run_id="r2")
    scored(other, f1)
    reported(tmp_path, other)
    before = doubles.tree(tmp_path / "report")
    assert set(before) == {"report.json", "report.md"}
    unread_report(run, (other,), tmp_path / "report", capsys)
    assert doubles.tree(tmp_path / "report") == before


def test_an_end_mark_that_fails_to_be_read_has_no_report(tmp_path, f1, good, monkeypatch, capsys):
    """몇 번째로 읽을 때 실패하든 비용을 NOT RUN으로 적은 보고서를 내지 않는다."""
    run = copy_run(good, tmp_path)
    scored(run, f1)

    def story(number):
        out = tmp_path / f"report-{number}"
        with monkeypatch.context() as patch:
            fault = doubles.fault_on_read(patch, run / "DONE", number)
            if number == 0:
                assert main.main(["report", "--run-dir", str(run), "--out-dir", str(out)]) == 0
                (shown,) = json.loads((out / "report.json").read_bytes())["runs"]
                assert shown["costs"]["model_ops"] == 12
            else:
                unread_report(run, (), out, capsys)
                assert not out.exists() and fault.failed > 0
        return fault.met

    doubles.every_time(story)
    story(None)
    with monkeypatch.context() as patch:  # 무엇인지 묻지도 못한다
        doubles.fault_on_lstat(patch, run / "DONE", None)
        unread_report(run, (), tmp_path / "unasked", capsys)
    assert not (tmp_path / "unasked").exists()


# --- (10) 문구 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["status", "grade"])
def test_a_result_without_its_label_is_not_reported(tmp_path, f1, good, name):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    edit_json(run / "result.json", **{name: ...})
    edit_json(run / "score_meta.json", result_sha256=canon.sha256_file(run / "result.json"))
    reported(tmp_path, run, code=2)
    for status, grade in ((None, 0), ("NOT RUN", None), ("NOT RUN", True), ("PASS", 3)):
        with pytest.raises(FormatError):
            wording.check_label(status, grade)


# docs/09 §3의 표에서 손으로 옮겼다
PHRASES = {
    0: ["성능", "효과"],
    1: ["개선", "효과", "schema 형성"],
    2: ["schema 이득", "개선했다", "일반화", "빠른 판단 성립", "계산 절감"],
}


@pytest.mark.parametrize(
    ("grade", "phrase"), [(grade, phrase) for grade in PHRASES for phrase in PHRASES[grade]]
)
def test_the_phrases_of_each_grade_are_refused(grade, phrase):
    wording.check_text("이 pilot 범위에서 관측했다", grade)
    for text in (f"이 방식은 {phrase} 쪽이다", f"앞\n{phrase.replace(' ', chr(10))}", phrase.upper()):
        with pytest.raises(FormatError):
            wording.check_text(text, grade)
    for lower in range(grade):  # 낮은 등급은 높은 등급에서 막는 것도 쓰지 못한다
        with pytest.raises(FormatError):
            wording.check_text(phrase, lower)


def test_a_grade_allows_what_only_lower_grades_refuse():
    wording.check_text("성능", 1)
    wording.check_text(BUNDLED, 2)
    for grade in (0, 1):
        with pytest.raises(FormatError):
            wording.check_text(BUNDLED, grade)


@pytest.mark.parametrize("grade", [0, 1, 2])
def test_the_sentence_on_the_renderings_follows_the_grade(tmp_path, f1, grade):
    doc = play(tmp_path, f1)
    obs = play(tmp_path, f1, run_id="r2", rendering="obs")
    for run in (doc, obs):
        scored(run, f1)
        if grade:
            judged(run, grade)
    _, text = reported(tmp_path, doc, obs)  # 보고서 전체가 문구 검사를 지났다
    wording.check_text(text, grade)
    assert (UNEXPLAINED in text, BUNDLED in text) == (grade < 2, grade == 2)
    assert f"등급 {grade}" in text and ("판정 전" in text) == (grade == 0)
    if grade == 2:  # 등급이 섞이면 가장 낮은 것을 따른다
        judged(obs, 1)
        _, text = reported(tmp_path, doc, obs)
        assert UNEXPLAINED in text and BUNDLED not in text


def test_a_report_with_a_refused_phrase_is_not_written(tmp_path, f1, good, monkeypatch):
    run = copy_run(good, tmp_path)
    scored(run, f1)
    render = report.render_markdown
    monkeypatch.setattr(report, "render_markdown", lambda runs: render(runs) + "성능이 올랐다\n")
    reported(tmp_path, run, code=2)
