"""모델을 돌리는 쪽이 읽는 세계: 조각, 질문, 계획. 정답이 있는 파일은 열지 않는다.

`text(question, reading, condition)`이 네 조건의 입력 글을 한 곳에서 만든다(toy_world_spec.md 6.3절).
`base`, `write`, `wrong`은 글자까지 같은 글을 받고, `ctx`는 그 앞에 `write`가 쓴 조각의 글을 받는다.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from experiments.p1.spk1.common import ids, rows
from experiments.p1.spk1.runner.plan import Size
from experiments.p1.spk1.toy_world import bank


class World:
    def __init__(self, folder: str | Path) -> None:
        folder = Path(folder)
        self.plan = rows.read_plan(folder / "plan.json")
        self.id = self.plan["world_id"]
        self.init_seed = self.plan["seeds"]["init_seed"]
        self.contexts = sorted(self.plan["context_pieces"])
        self.measured = set(self.plan["general_text_pieces"])
        self.pieces = {
            row["piece_id"]: row["text"] for row in rows.read_rows(folder / "pieces.jsonl", "piece")
        }
        self.questions = {
            row["question_id"]: row
            for row in rows.read_rows(folder / "questions.jsonl", "question")
        }
        self._asked: dict[tuple[str, str, str], list[str]] = defaultdict(list)
        for question in sorted(self.questions):
            context = ids.parse_question_id(question).context
            kind = question.rpartition("/")[2]
            for reading, pieces in self.questions[question]["pieces"].items():
                where = pieces[0] if reading == "solo" else context
                self._asked[where, reading, kind].append(question)

    @property
    def size(self) -> Size:
        return Size(len(self.contexts), len(self.measured))

    @property
    def originals(self) -> list[str]:
        """원래 조각들. context 순, 번호 순이다."""
        return [
            piece
            for context in self.contexts
            for piece in self.plan["context_pieces"][context][: ids.ORIGINAL_PIECES]
        ]

    def neighbour(self, where: str) -> str:
        """「틀린 조각」의 짝: 이웃 context, 또는 그 context의 같은 번호 조각."""
        if where in self.plan["wrong_context"]:
            return self.plan["wrong_context"][where]
        context, number = ids.parse_piece_id(where)
        return ids.piece_id(self.plan["wrong_context"][context], number)

    def asked(self, where: str, reading: str, kind: str) -> list[str]:
        """조각(조각 직후)이나 context(누적) 하나의 질문. 질문 id 순이다."""
        return self._asked.get((where, reading, kind), [])

    def asked_everywhere(self, reading: str, kind: str) -> list[str]:
        """세계 전체의 질문. 질문 id 순이다."""
        return sorted(
            question
            for (_, r, k), questions in self._asked.items()
            if (r, k) == (reading, kind)
            for question in questions
        )

    def text(self, question: str, reading: str, condition: str) -> str:
        row = self.questions[question]
        ask = f"{bank.INSTRUCTION}\n{row['text']}"
        if condition != "ctx":
            return ask
        notes = "\n\n".join(self.pieces[piece] for piece in row["pieces"][reading])
        return f"{bank.NOTES}\n{notes}\n\n{ask}"
