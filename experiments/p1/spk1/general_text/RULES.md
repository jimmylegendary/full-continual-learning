# 일반 글 32구간을 고르는 규칙과 만든 파일

SPK-1이 perplexity를 재는 일반 글을 어떤 규칙으로 골랐는지 적는다. 책과 판본은 [README.md](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/README.md) 7절 「일반 글」에 등록돼 있고, 파일을 읽는 쪽은 [general_text.py](/home/jimmy/repos/full-continual-learning/experiments/p1/spk1/runner/general_text.py)다.

**규칙은 perplexity를 재기 전에 정했고 구간을 손으로 고르지 않았다.** 만든 글을 모델에 넣어 본 적이 없다. 이 글이 측정에 알맞은지(난이도, 대표성)는 여기서 판정하지 않는다.

## 규칙 1. 책의 글

- 책마다 등록된 commit의 장 파일만 쓴다. `git ls-tree -r --name-only <commit> -- src/epub/text`가 낸 이름 가운데 정규식 `^src/epub/text/chapter-([0-9]+)\.xhtml$`에 전체가 맞는 것을 번호의 정수 오름차순으로 읽는다. 번호가 같은 이름이 둘이면 이름의 문자열 오름차순이다. 앞글, 서문, 용어집, 주석의 파일은 쓰지 않는다.
- 파일은 XML로 읽는다. 주석과 요소 밖의 글은 보지 않는다. 요소의 이름은 XHTML namespace(`http://www.w3.org/1999/xhtml`)의 것만 그 이름으로 본다. 다른 namespace의 요소는 아래의 허용 요소가 아니다.
- `body`의 자식 요소가 `section` 하나가 아니면 오류다.
- 읽는 곳은 그 `section`과, 거기서 `section`의 자식인 `section`으로만 이어져 닿는 `section`들이다. `section`이 아닌 요소(`blockquote`, `div`, `header` 같은 것)의 안은 그 안의 `section`과 `p`도 읽지 않는다.
- 문단은 읽는 곳인 `section`의 자식이고, 속성이 하나도 없고, 안에 든 요소(몇 겹이든)가 모두 `abbr`, `em`, `i`, `span` 가운데 하나인 `p`다. 안쪽 요소의 속성은 보지 않는다.
- 순서는 문서 순서이고 안쪽 `section`은 그것이 놓인 자리에서 읽는다.

까닭: 앞글과 주석은 책의 본문이 아니어서 장 파일만 쓴다. 속성 없는 `p`와 허용 요소 넷만 받는 것은 주석 번호, 그림, 표, 시의 줄바꿈이 든 문단을 빼려는 것이다.

## 규칙 2. 문단의 글

문단의 글은 그 `p` 안의 글 전부를 문서 순서로 이은 것(태그는 버린다)에 다음을 이 차례로 한 것이다.

1. U+2060(word joiner)과 U+200A(hair space)를 지운다.
2. U+00A0과 U+202F를 빈칸(U+0020)으로 바꾼다.
3. 정규식 `[ \t\r\n\f\v]+`에 맞는 이어짐을 빈칸 하나로 바꾼다.
4. 양끝의 빈칸(U+0020)을 자른다.

다른 글자(U+2009 같은 다른 종류의 공백, 따옴표, 줄표, 악센트가 붙은 글자)는 양끝에 있어도 그대로 둔다. 이렇게 한 글이 비면 문단이 아니다. 문단의 길이는 그 글의 Unicode code point의 수다.

까닭: 지우거나 바꾸는 글자 넷은 조판용 글자다. 줄바꿈과 들여쓰기는 원문 파일의 모양이고 책의 글이 아니다.

## 규칙 3. 구간

- 이어짐은 한 `section`의 자식 가운데 사이에 아무것도 끼지 않고 이어지는 문단들이다. `p`가 아닌 요소, 안쪽 `section`(들어갈 때와 나올 때), 규칙 1과 2에서 문단이 되지 못한 `p`가 끼면 끊긴다. 장 파일이 바뀌어도 끊긴다.
- 문단의 시작 자리는 그 책에서 앞선 모든 문단의 길이의 합이다. 첫 문단은 0이고 문단 사이에 더하는 것은 없다. 책의 길이는 모든 문단의 길이의 합이다.
- 구간 k(0 ~ 15)의 기준점은 (k × 책의 길이) // 16이다.
- 구간 k는 시작 자리가 기준점 이상인 첫 문단에서 시작해 문단을 책의 순서로 하나씩 더한다. 더할 때마다 모은 문단의 길이의 합이 1,600 이상이면 거기서 끝낸다. 첫 문단 하나로 닿아도 끝낸다.
- 더하려는 문단이 바로 앞에 모은 문단과 같은 이어짐이 아니면 모은 것을 버리고 그 문단부터 새로 모은다.
- 구간의 글은 모은 문단의 글을 줄바꿈 둘(`"\n\n"`)로 이은 것이다. 이 줄바꿈은 1,600의 판정에 넣지 않는다.
- 오류: 기준점 이상에서 시작하는 문단이 없다, 1,600에 닿기 전에 책이 끝난다, 한 문단이 두 구간에 든다. 문단이 같은지는 글이 아니라 자리(그 책에서 몇째 문단인가)로 가린다.

까닭: 기준점 16개는 구간이 책 전체에 고르게 퍼지게 하려는 것이다. 1,600자는 두 tokenizer에서 256 token을 넉넉히 넘기려는 것이고, 실제로 넘는지는 규칙 4가 확인한다. 이어지지 않는 문단을 한 구간에 넣지 않는 것은 원문에 없는 이음새를 만들지 않으려는 것이다.

## 규칙 4. 길이의 확인과 파일

- 구간의 글은 두 기반의 tokenizer 모두에서 special token 없이 256 token 이상이어야 한다. 하나라도 못 미치면 오류이고 파일을 쓰지 않는다. 구간을 늘리거나 옮기지 않는다.
- 파일은 줄 하나가 구간 하나인 JSONL이다. 첫 책의 구간이 window 0 ~ 15, 둘째 책이 16 ~ 31이다. 줄은 key가 `window`, `title`, `repository`, `commit`, `text`의 순서인 객체를 Python의 `json.dumps(객체, ensure_ascii=False)`로 쓴 것이다. `title`, `repository`, `commit`은 등록한 값 그대로다.
- 줄마다 끝에 `"\n"`이 하나 있고(마지막 줄도) UTF-8이며 BOM이 없다. 같은 입력이면 byte까지 같은 파일이 나온다.

까닭: perplexity는 구간마다 앞 256 token으로 재므로 짧은 구간이 있으면 잴 수 없다. 모자란 구간을 늘리거나 옮기면 결과를 본 뒤 고르는 길이 생기므로 멈춘다.

## 다시 만들기

책마다 등록된 commit을 받는다. 책의 폴더에서는 git에 든 것만 읽는다.

```bash
git init <첫 책의 저장소 폴더>
git -C <첫 책의 저장소 폴더> fetch --depth 1 https://github.com/standardebooks/jane-austen_pride-and-prejudice 91ffbebc833e7e4d06730afbb81a6024dc92e7cc
git init <둘째 책의 저장소 폴더>
git -C <둘째 책의 저장소 폴더> fetch --depth 1 https://github.com/standardebooks/charles-darwin_the-origin-of-species 89ee3f1a6fb4eaa9c67fc80444ec69d12e0b4716
```

저장소 root에서 만들고, 커밋된 파일과 견준다. 기반의 폴더에는 등록된 `tokenizer.json`이 있어야 한다. 가중치는 읽지 않는다.

```bash
python -m experiments.p1.spk1.general_text --book <첫 책의 저장소 폴더> --book <둘째 책의 저장소 폴더> --base-dir s135=<s135 기반의 폴더> --base-dir s360=<s360 기반의 폴더> --out <새 파일>
cmp <새 파일> experiments/p1/spk1/general_text/general_text.jsonl
```

한계: 바깥 저장소가 그 commit을 계속 내주는지는 보장하지 않는다.

## 만든 파일

- 이름: `general_text.jsonl`
- sha256: `71ee74bd712ab6f31dad9743d8139b53c52c5486b6926a7ed198146e1b1d498a`
- 크기: 78657 bytes, 32구간
- 원문은 저자 사후 100년이 넘었고 판본의 기여분은 CC0다(두 저장소의 `LICENSE.md`).

아래 값은 만드는 명령이 표준 출력에 낸 것이다. 문단 번호는 구간의 첫 문단이 그 장 파일에서 몇째 문단인지다(0부터, 문단이 못 된 `p`는 세지 않는다). 글자 수에는 문단 사이의 줄바꿈 둘이 들어 있다. window 0 ~ 15는 『Pride and Prejudice』, 16 ~ 31은 『The Origin of Species』다.

| window | 장 파일과 문단 번호 | 문단 수 | 글자 수 | token 수(s135 / s360) |
|---|---|---|---|---|
| 0 | `chapter-1.xhtml` 0 | 18 | 1770 | 461 / 461 |
| 1 | `chapter-6.xhtml` 39 | 12 | 1767 | 427 / 427 |
| 2 | `chapter-10.xhtml` 38 | 8 | 2212 | 510 / 510 |
| 3 | `chapter-16.xhtml` 0 | 3 | 2396 | 517 / 517 |
| 4 | `chapter-18.xhtml` 46 | 4 | 1621 | 380 / 380 |
| 5 | `chapter-21.xhtml` 6 | 4 | 2387 | 521 / 521 |
| 6 | `chapter-25.xhtml` 2 | 4 | 1919 | 459 / 459 |
| 7 | `chapter-29.xhtml` 15 | 16 | 2175 | 534 / 534 |
| 8 | `chapter-34.xhtml` 0 | 3 | 2213 | 484 / 484 |
| 9 | `chapter-39.xhtml` 0 | 6 | 1824 | 450 / 450 |
| 10 | `chapter-42.xhtml` 11 | 5 | 2044 | 467 / 467 |
| 11 | `chapter-44.xhtml` 14 | 2 | 2467 | 528 / 528 |
| 12 | `chapter-47.xhtml` 41 | 5 | 1890 | 413 / 413 |
| 13 | `chapter-51.xhtml` 5 | 4 | 1781 | 418 / 418 |
| 14 | `chapter-55.xhtml` 0 | 11 | 1961 | 501 / 501 |
| 15 | `chapter-58.xhtml` 3 | 5 | 2100 | 462 / 462 |
| 16 | `chapter-1.xhtml` 0 | 2 | 3193 | 614 / 614 |
| 17 | `chapter-1.xhtml` 45 | 1 | 1749 | 359 / 359 |
| 18 | `chapter-3.xhtml` 19 | 1 | 1919 | 381 / 381 |
| 19 | `chapter-4.xhtml` 42 | 2 | 1785 | 349 / 349 |
| 20 | `chapter-5.xhtml` 12 | 1 | 2437 | 486 / 486 |
| 21 | `chapter-6.xhtml` 13 | 2 | 1602 | 304 / 304 |
| 22 | `chapter-6.xhtml` 64 | 1 | 1709 | 358 / 358 |
| 23 | `chapter-7.xhtml` 40 | 1 | 2477 | 526 / 526 |
| 24 | `chapter-8.xhtml` 17 | 2 | 3597 | 738 / 738 |
| 25 | `chapter-9.xhtml` 14 | 2 | 2060 | 418 / 418 |
| 26 | `chapter-10.xhtml` 6 | 2 | 3000 | 624 / 624 |
| 27 | `chapter-11.xhtml` 9 | 1 | 2225 | 448 / 448 |
| 28 | `chapter-12.xhtml` 10 | 2 | 2799 | 531 / 531 |
| 29 | `chapter-13.xhtml` 12 | 2 | 4090 | 830 / 830 |
| 30 | `chapter-14.xhtml` 29 | 2 | 3125 | 638 / 638 |
| 31 | `chapter-15.xhtml` 2 | 2 | 1867 | 363 / 363 |
