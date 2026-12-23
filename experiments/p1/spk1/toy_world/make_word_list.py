"""이름을 거르는 영어 낱말 목록(`data/words.txt`)을 만드는 스크립트. 세계를 만들 때는 돌지 않는다.

`python -m experiments.p1.spk1.toy_world.make_word_list --source <american-english> --version <판본>`

원본은 배포판 패키지 `wamerican`(SCOWL에서 나온 목록)의 `american-english` 파일이다. 저작권
문서의 전문은 `data/COPYRIGHT.wamerican`에 있다. 원본에서 소문자로 바꾼 낱말 가운데 세 분할의
두음을 합친 이름 문법에 맞는 것만 남긴다. `data/given_names.txt`는 손으로 적은 자체 목록이고
여기서는 sha256만 다시 적는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from experiments.p1.spk1.toy_world import names


def select(text: str) -> list[str]:
    return sorted({word for word in text.lower().split() if names.fits_grammar(word)})


def _described(payload: bytes, **source) -> dict:
    return {
        **source,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "words": len(payload.split()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="make_word_list")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", type=Path, default=names.DATA)
    options = parser.parse_args(argv)
    original = options.source.read_bytes()
    words = ("\n".join(select(original.decode("utf-8"))) + "\n").encode("ascii")
    (options.out / names.WORDS).write_bytes(words)
    record = {
        names.WORDS: _described(
            words,
            source_package="wamerican",
            source_version=options.version,
            source_file="american-english",
            source_sha256=hashlib.sha256(original).hexdigest(),
            source_copyright="COPYRIGHT.wamerican",
            changes="lower case; only the words that fit the name grammar of the three splits",
        ),
        names.GIVEN_NAMES: _described(
            (names.DATA / names.GIVEN_NAMES).read_bytes(),
            source_package="self-made",
            source_version="1",
        ),
    }
    text = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (options.out / names.SOURCE).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
