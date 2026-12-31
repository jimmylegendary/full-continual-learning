"""폴더의 tokenizer로 token 수와 조각을 센다.

`tokenizer.json`(Hugging Face `tokenizers`의 저장 형식) 하나만 읽는다. 가중치와 설정 파일은
읽지 않고 네트워크를 쓰지 않는다. 특수 token은 붙이지 않는다.

한 tokenizer에서 통과한 검사는 다른 tokenizer에서 통과한다는 뜻이 아니다. 저장소의 시험이
쓰는 것은 `tests/p0/tiny_model.py`로 만든 시험용 소형 tokenizer이며, 그것에서 이름이 통과해도
실제 SmolLM2 tokenizer에서 통과한다는 뜻이 아니다.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from tokenizers import Tokenizer

from fcl.contracts.errors import FormatError
from fcl.contracts.files import token_counts_file

TOKENIZER_FILE = "tokenizer.json"


class TokenCounter:
    """폴더의 `tokenizer.json`을 읽은 것.

    - `count(text)`: token 수
    - `pieces(text)`: token마다의 조각 글(앞 공백 포함). 이어 붙이면 `text`가 된다
    - `id`: 식별자. 파일 이름 `token_counts.<id>.json`에 들어갈 수 있는 꼴이다. 주지 않으면
      `tokenizer-<hash의 앞 12자>`다. 계약의 id 꼴(글자, 숫자, `_`, `-`, 숫자 사이의 `.`)만 된다.
      모델 id를 쓰려면 `/`와 `@`를 `--`로 바꿔 준다
    - `sha256`: 읽은 `tokenizer.json`의 hash. tokenization을 정하는 파일이 이것 하나다
    """

    def __init__(self, folder: str | os.PathLike, tokenizer_id: str | None = None):
        path = Path(folder) / TOKENIZER_FILE
        try:
            data = path.read_bytes()
        except OSError as error:
            raise FormatError(f"cannot read {TOKENIZER_FILE} ({type(error).__name__})") from None
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.id = tokenizer_id or f"tokenizer-{self.sha256[:12]}"
        token_counts_file(self.id)  # 파일 이름에 넣을 수 없는 식별자면 FormatError
        try:
            self._tokenizer = Tokenizer.from_str(data.decode("utf-8"))
        except Exception as error:  # tokenizers는 형식 오류를 일반 예외로 낸다
            raise FormatError(f"not a tokenizer file ({type(error).__name__})") from None
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()

    def _ids(self, text: str) -> list[int]:
        return self._tokenizer.encode(text, add_special_tokens=False).ids

    def count(self, text: str) -> int:
        return len(self._ids(text))

    def pieces(self, text: str) -> tuple[str, ...]:
        return tuple(
            self._tokenizer.decode([token], skip_special_tokens=False) for token in self._ids(text)
        )

    def record(self) -> dict[str, str]:
        """세계 manifest와 token 수 파일의 `tokenizer` 자리에 넣는 값."""
        return {"id": self.id, "sha256": self.sha256}
