"""실행기와 채점기의 질문 hash는 같은 정규 JSON의 UTF-8 bytes에서 나온다."""

import hashlib
from dataclasses import replace

from fcl.contracts import files


def test_a_request_hash_covers_the_question_and_the_readout():
    question = files.Question(
        "parcel-7", "Quelle couleur était le colis ?", ("blue", "green", "red", "white", "not stated")
    )
    canonical = (
        '{"item_id":"parcel-7","mode":"choice-gen","options":["blue","green","red","white",'
        '"not stated"],"question":"Quelle couleur était le colis ?"}'
    ).encode()
    expected = "89bc949b7a0f777f6c26a106be6b28dec62641dc6acc2b084cd8468820576feb"
    assert hashlib.sha256(canonical).hexdigest() == expected
    assert files.question_request_sha256(question, "choice-gen") == expected
    assert files.question_request_sha256(question, "choice-pmi") != expected
    assert files.question_request_sha256(replace(question, item_id="parcel-8"), "choice-gen") != expected
    assert files.question_request_sha256(replace(question, question="What color?"), "choice-gen") != expected
    options = ("green", "blue", *question.options[2:])
    assert files.question_request_sha256(replace(question, options=options), "choice-gen") != expected
    assert files.question_request_sha256(replace(question, options=None), "gen") == (
        "d4ca0a71cb880fa663b1cd575c793954a399a7574322bf99d551835394824f33"
    )
