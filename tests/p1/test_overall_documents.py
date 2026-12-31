"""등록 문서와 docs/21이 여러 칸의 판정의 규칙을 코드와 같게 말하는가."""

from __future__ import annotations

import hashlib
import re

import pytest

from tests.p1.test_overall_common import CRITERIA, PLAN, README, SPK1

SYNC = "/home/jimmy/repos/full-continual-learning/sources/sync"
SPEC = (SPK1 / "toy_world_spec.md").read_text(encoding="utf-8")
N2 = (SPK1.parent / "n2_first_measurement.md").read_text(encoding="utf-8")
SAID = [
    (CRITERIA, "단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 보고, 그때 단계 1에 확인된 성공이 없으면"),
    (CRITERIA, "시작 조건은 단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 본다. 그때 단계 1에 확인된 성공(5.3절)"),
    (CRITERIA, "3절의 순서 3, 5, 6(바닥, 분모, 천장)의 조건 가운데 하나 이상이 참이면"),
    (CRITERIA, "단계 2 ~ 4의 칸 26개(OL-1의 칸 포함)는 돌리지 않고 「판정 불가(base·ctx)」로 적는다"),
    (CRITERIA, "셋 가운데 INVALID인 칸이 있으면 그 칸을 다시 돈 뒤에 본다"),
    (CRITERIA, "또는 5.2절의 「base와 ctx만으로 정해지는 판정 불가」라서 돌리지 않았다"),
    (CRITERIA, "보정 단계의 관문에 걸린 기반의 칸과 「판정 불가(base·ctx)」인 칸(5.2절)은 빼고"),
    (
        CRITERIA,
        "셋 모두 예비 반증이면 「예비 반증」이다. 이 규칙은 세 k가 모두 판정된 경우의 것이다. 재지 않은 k가 "
        "남아 있고 예비 성공이 없으면 그 기반의 묶음은 NOT RUN이고, 이미 나온 k의 판정(판정 불가와 INVALID "
        "포함)은 k마다 그대로 함께 적는다. 예비 성공이 하나라도 있으면 재지 않은 k가 있어도 「예비 성공」이다.\n",
    ),
    (CRITERIA, "이름 없는 바닥은 1/n이 아니라 max(acc_base, 1/n)이고 그 파일에 식으로 적는다"),
    (CRITERIA, "다른 기반의 확인된 성공 칸은 「NOT RUN(넘기는 기반이 아님)」이라고 적는다"),
    (CRITERIA, "L1과 L2는 「NOT RUN(그 기반에 넘길 가지 없음)」이고 FAIL이 아니다"),
    (
        CRITERIA,
        "OL-1의 칸은 단계 1의 판정이 성공이든 반증이든 돈다. 그 기반의 단계 1 세 칸의 판정(base·ctx의 조건)이 "
        "나온 뒤에 돈다. 측정은 아무것도 기다리지 않는다.",
    ),
    (CRITERIA, "앞 단계까지 돌아야 하는 칸의 판정, 전 층 칸의 되풀이, OL-1의 메모리·처리량 측정이 모두 끝난 뒤에 본다"),
    (CRITERIA, "자리 변형 칸의 되풀이는 기다리지 않는다"),
    (CRITERIA, "돌린 칸에 INVALID, 순서 9, 되풀이 대기가 남아 있으면 등록한 단계가 끝난 것이 아니다"),
    (CRITERIA, "세 조건이 모두 거짓인 다른 칸도 없으면 멈춰 보고한다"),
    (CRITERIA, "그 단계에서 돌아야 하는 칸의 판정이 모두 나온 뒤에 한 번에 한다"),
    (CRITERIA, "라이브러리 판본, GPU, 보조 생성의 묶음 크기는 견주지 않고 함께 적는다"),
    (CRITERIA, "OL-1의 메모리·처리량 측정이 남아 있으면 어느 행이든(행 3도) 「진행 중」을 붙인다"),
    (
        CRITERIA,
        "판정 세계의 판정이 순서 9이거나 예비 성공인데 되풀이의 판정이 순서 9인 필수 칸이 남아 있으면 어느 "
        "행이든 「진행 중」을 붙인다",
    ),
    (CRITERIA, "순서 9인 필수 칸이 남아 있으면 전체 판정에 「진행 중」을 붙인다(5.3절)"),
    (CRITERIA, "한 기반의 칸들은 기반의 revision과 파일이 같아야 한다"),
    (CRITERIA, "서로 다른 코드 hash와 그 칸들을 함께 적는다"),
    (
        CRITERIA,
        "그 칸의 판정도 기다린다. 한 단계의 되풀이는 실행 설정 파일 하나로 돈다. 그 설정의 칸은 도구가 판정 "
        "결과에서 낸 그 단계의 예비 성공 칸 전부다. 한 단계의 되풀이 칸들이 서로 다른 실행 설정에서 나왔으면 "
        "전체 판정과 다음 할 일을 내지 않고 멈춰 보고한다. 되풀이 칸의 결과에 실행 설정의 sha256이 없거나, 그 값이 "
        "그 결과 파일이 적은 실행 설정의 sha256과 다르면 전체 판정과 다음 할 일을 내지 않고 멈춰 보고한다. 되풀이의 "
        "결과 파일이 적은 판정 결과 파일의 sha256과 판정 "
        "설정의 sha256이 함께 모으는 판정 결과 파일의 것과 다르거나 그 기록이 없으면 전체 판정과 다음 할 일을 내지 "
        "않고 멈춰 보고한다. INVALID로 끝난 되풀이 칸은 둘로 가른다. 실행 단위가 OK로 끝나지 않은 것(끊김, "
        "실패)은 같은 설정으로 남은 실행 단위만 다시 돈다. 실행 단위는 OK로 끝났는데 읽을 때 3절의 순서 1이 된 "
        "것은 그 실행 단위만 바꿔 도는 길을 두지 않는다: 멈추고 까닭을 보고한다.\n",
    ),
    (
        CRITERIA,
        "모델 폴더의 어긋남은 판정 결과에 보이지 않는다. 그 problems와 unfinished는 단계를 모으는 명령의 출력에 "
        "파일마다 함께 실린다. 실행기는",
    ),
    (CRITERIA, "되풀이의 결과에 「진단 실행: NOT RUN」과 까닭을 적는다"),
    (CRITERIA, "성공을 보고할 때 「세계가 쉬운지는 보지 않았다」를 함께 적는다"),
    (CRITERIA, "이 NOT RUN은 순서 1보다 먼저 본다"),
    (CRITERIA, "자리 변형 칸(매 5층, 7행렬)의 확인된 성공 칸도 이 대상에 든다"),
    (CRITERIA, "아래 가운데 하나라도 있으면 전체 판정과 넘기는 칸을 내지 않고 멈춰 보고한다"),
    (CRITERIA, "손으로 적은 상태로 낸 것은 언제나 리허설이다"),
    (
        CRITERIA,
        "되풀이의 판정이 있는 필수 칸의 단계에, 그 되풀이를 만들 때 기다려야 하는 칸의 판정이 끝나지 않았다(NOT "
        "RUN, INVALID, 순서 9).\n",
    ),
    (
        CRITERIA,
        "단계 1의 세 칸이 모두 순서 3, 5, 6의 판정인데 뒤 단계의 칸에 판정이 있거나 뒤 단계의 칸이 「판정 "
        "불가(base·ctx)」로 적혀 있지 않다.\n",
    ),
    (
        CRITERIA,
        "결과 파일에서 한 기반의 적힌 필수 칸이 모두 「판정 불가(보정 단계)」이고 걸린 조건이 같으면 그 기반은 관문에 "
        "걸린 것이고, 적힌 필수 칸에 그런 칸이 하나도 없으면 통과한 것이고, 적힌 필수 칸이 없으면 관문을 보지 않은 "
        "것이다",
    ),
    (
        README,
        "결과 파일은 계획한 칸, 판정이 난 칸, INVALID인 칸, 다시 성공한 칸의 수를 함께 적는다. INVALID인 칸은 "
        "되풀이한 칸으로 세지 않는다.\n",
    ),
    (CRITERIA, "dev 되풀이는 「NOT RUN(전체 판정이 읽기 갈림)」이다"),
    (README, "시작 조건은 단계 1의 예비 성공의 되풀이가 모두 끝난 뒤에 본다"),
    (README, "뒤 단계 칸도 돌리지 않고 「판정 불가(base·ctx)」로 적는다"),
    (
        CRITERIA,
        "빈 가지의 일반 글 실행 단위에 답이나 재현의 행이 있다. control에 일반 글이나 재현의 행이 있다.\n",
    ),
    (
        CRITERIA,
        "`diverged`가 참도 거짓도 아니다. 쓴 조각이 가지의 id와 다르다. 쓰기 설정의 본문이 그 hash와 "
        "다르다.\n",
    ),
    (SPEC, "판정은 `meta.json`의 부모, A0의 sha256, 손실의 기록을 견주지 않는다(한계).\n"),
    (CRITERIA, "가지의 `meta.json`이 발산했다고 적었는데 그 가지로 생성한 답이나 일반 글 행이 있다"),
    (CRITERIA, "발산하지 않았다고 적었는데 그 가지의 답에 「생성하지 않음」이 있다"),
    (CRITERIA, "그 기반에서 쓰기를 시작한 칸에만 순서 1로 보인다"),
    (CRITERIA, "실행기는 모델에 묻기 전의 대조에서 모델 폴더의 어긋남을 거부한다"),
    (CRITERIA, "세계와 설정의 sha256이 sha256의 꼴이 아니어도 판정을 내지 않는다"),
    (CRITERIA, "준 세계 폴더와 일반 글 파일의 실제 sha256과 다르면 η를 고르지 않는다"),
    (
        CRITERIA,
        "진단 실행은 판정이 아니므로 5.3절의 「같은 설정」의 대조에 넣지 않고 그 실행의 설정을 함께 적는다",
    ),
    (CRITERIA, "되풀이(5.3절)의 control이나 쓰기 실행 단위에 조각 직후의 다른 표면이 아닌 답이 있다"),
    (CRITERIA, "조각 직후 가지가 아닌 가지의 파일(누적 가지의 것도 든다)이 있다"),
    (CRITERIA, "순서 1로 적을 칸이 없으므로 판정을 내지 않는다"),
    (CRITERIA, "실행 설정을 견줄 때 돌리지 않은 되풀이 칸(NOT RUN)은 빼고"),
    (CRITERIA, "세계를 돌려 판정을 낸 칸은 그 판정이 INVALID여도 견주고, 돌리지 않은 칸은 견주지 않는다"),
    (CRITERIA, "여기의 성공은 필수 칸의 확인된 성공이고, 선택 칸의 성공만으로는 붙이지 않는다"),
    (CRITERIA, "필수 칸에 확인된 성공이 있으면 이 문장을 언제나 싣는다"),
    (
        README,
        "되풀이할 칸은 사람이 고르지 않는다. 판정 결과에서 낸 다음 할 일(criteria.md 5.2절, 5.3절)이 "
        "되풀이인 칸, 곧 그 단계의 예비 성공 칸 전부다",
    ),
    (README, "준 판정 결과 파일에 되풀이의 결과가 들어 있어도 만들지 않는다"),
    (README, "네 조건(`base`, `ctx`, `write`, `wrong`)으로만 묻는다"),
    (README, "그 파일의 표 A ~ C와 표 E(「SPK-1 전체」 포함)는 NOT RUN이다"),
    (README, "`general_text/`에는 perplexity를 재는 일반 글이 있다"),
    (README, "뒤에 이 폴더에 두 가지가 더해진다: `stages.md`"),
    (
        README,
        "| **정해졌다.** 이 절 아래의 「일반 글」. 고르는 규칙, 만드는 스크립트, 만든 파일이 "
        "`experiments/p1/spk1/general_text/`에 커밋돼 있다 |",
    ),
    (README, "감독 세션(출처와 판본 2026-12-23, 고르는 규칙과 파일 2026-12-30)"),
    (README, "규칙은 perplexity를 재기 전에 정했다"),
    (
        README,
        "리허설이 아닌 설정의 기반 파일에는 등록한 여섯 파일이 그 이름과 sha256으로 모두 들어 있어야 한다. 모델 폴더에 함께 있는 다른 파일은 설정에 "
        "그대로 적히고 실행 단위의 기록과 통째로 견준다(등록한 값과는 견주지 않는다).",
    ),
    (
        CRITERIA,
        "실행 단위가 적은 근거 여부(`counts_as_evidence`)가 실행 설정의 것과 다른 것.\n",
    ),
    (
        CRITERIA,
        "등록한 절차가 돌리라고 하지 않은 η의 실행 단위가 있으면 고르는 데 넣지 않고 보정 결과 파일의 unplanned에 그 값만 적는다.\n",
    ),
    (
        CRITERIA,
        "판정은 보정 결과 파일의 값을 보정 실행 단위에서 다시 셈하지 않는다. 값의 범위, 서로의 정합, 가지의 소속만 본다(한계).\n",
    ),
    (
        README,
        "`base`의 답 행은 만드는 자리에만 있다. 다시 쓰는 자리에 `base` 행이 있거나 글자까지 같은 질문의 `base` 행이 "
        "둘이면 판정을 내지 않고 멈춘다. 다만 조각 직후 2-hop의 자리는 누적 판독을 뺀 실행에서 답을 만드는 자리이므로(8절) "
        "그 자리의 `base` 행은 받는다. 그때도 글자까지 같은 질문의 행이 둘이면 멈춘다.\n",
    ),
    (
        README,
        "판정은 실행 단위가 무엇을 뺐는지 읽지 않으므로, 누적 판독을 뺀 실행이 아니어도 조각 직후 2-hop의 `base` 행을 "
        "받는다(한계).\n",
    ),
    (README, "표 C에서 조건에 답이 있어도 함께 답한 문항이 없으면 값은 「정의되지 않음」이다. 첫 token"),
    (CRITERIA, "비율의 합이 float64의 범위를 넘으면 비율 평균은 +∞로 본다.\n"),
    (CRITERIA, "일반 글 행을 읽을 수 없다(같은 구간이 두 번인 것과 NLL 합이 음수인 것도 든다)."),
    (CRITERIA, "구간의 센 token 수가 255가 아니다.\n"),
    (SPEC, "낱말의 log-prob은 0 이하다."),
    (
        README,
        "시간 = 기반마다 호출의 수 × 호출 하나의 시간(첫 실측 M3, M4의 batch 1, fp32)의 합이고, 프로세스 하나로 이어 "
        "돌 때의 값이다. 리허설이 아닌 `runner plan --measurement`의 어림과 같은 식이다.",
    ),
    (README, "금액 = 그 시간 × 단가다. 프로세스 하나의 값이라 동시 프로세스로 돌면 줄어든다."),
    (
        README,
        "시간의 상한 = 그 단계의 호출 수에서 위의 시간의 식으로 낸 프로세스 하나의 시간 ÷ 6.25 × 1.5다. 금액의 "
        "상한 = 시간의 상한 × 위의 단가다.\n",
    ),
    (README, "공개된 참고 단가이며 실제 상품의 단가는 다를 수 있다"),
    (README, "상한에 닿으면 멈추고 보고한다(docs/15의 그 규칙). 그때 돌지 못한 칸은 criteria.md 5.2절의 예산 항목을 따른다."),
    (README, "더 작은 p로 돌면 상한에 먼저 닿는다"),
    (
        README,
        "단계 2 ~ 4의 값은 단계 1에서 잰 호출 하나의 시간으로 낸 출발값이다: OL-1의 쓰기와 학습, 증강의 변형 수 m(m "
        "= 1로 셈했다)은 넣지 않았고 그 단계의 `stages.md`가 그 단계의 실측으로 다시 정한다.",
    ),
    (
        README,
        "이 상한은 등록한 호출 수와 첫 실측에서 낸 값이고, 실제로 쓸 금액의 승인은 이 문서가 정하지 않는다.\n",
    ),
    (
        CRITERIA,
        "쓰기를 시작한 칸이 하나도 없는 기반에서는 등록 문서, 코드 경로, 낱말 목록, 세계, 일반 글의 어긋남이 판정 "
        "결과의 problems에 적히고",
    ),
    (
        CRITERIA,
        "모델 폴더의 어긋남을 거부한다. 끝난 실행 단위의 답의 수는 계획과 견주지 않는다(한계). 본 판정의 답이 "
        "하나라도 빠진 조각은 유효하지 않으므로(1절) 그 조각 쌍이 통째로 표본에서 빠진다. 그 밖의 판독에서는 "
        "함께 견주는 조건 가운데 하나라도 답이 없는 질문만 빠진다.\n",
    ),
    (
        CRITERIA,
        "되풀이 칸의 결과에 실행 설정의 sha256이 없거나, 그 값이 그 결과 파일이 적은 실행 설정의 sha256과 다르면 "
        "전체 판정과 다음 할 일을 내지 않고 멈춰 보고한다.",
    ),
    (
        CRITERIA,
        "이 답은 아래의 「묻지 않은 질문의 답」으로 세지 않는다. 다만 `base`의 답 행이 README.md 6.1절의 다시 쓰는 "
        "자리(조각 직후 2-hop은 뺀다)에 있으면 되풀이에서도 판정을 내지 않고 멈춘다. 되풀이에 있는 조각 직후 "
        "2-hop의 `base` 행은 이 항목대로 순서 1이다.\n",
    ),
    (CRITERIA, "- 그 세계에 없는 질문의 답은 되풀이에서도 「묻지 않은 질문의 답」이다.\n"),
    (CRITERIA, "- 보정의 쓰기 실행 단위의 조건은 `write`뿐이다.\n"),
    (
        CRITERIA,
        "- 가지의 id가 그 세계의 context와 조각을 가리키지 않으면 쓴 조각이 가지의 id와 다른 것으로 본다.\n",
    ),
    (
        CRITERIA,
        "- 빈 가지의 일반 글 perplexity나 `base`·`ctx`의 본 판정 생성의 첫 답 자리 logit이 유한하지 않은 실행 "
        "단위는 물을 것을 모두 묻고 행을 쓴 뒤에 INVALID로 끝난다.\n",
    ),
    (CRITERIA, "- 묶음이 「예비 성공」이어도 재지 않은 k를 함께 적는다.\n"),
    (
        CRITERIA,
        "- 함께 모으는 판정 결과 파일 가운데 되풀이의 단계의 필수 칸이 든 것은 모두 되풀이의 결과 파일에 적혀 있어야 "
        "한다. 다른 단계의 판정 결과 파일은 적혀 있지 않아도 된다.\n",
    ),
    (CRITERIA, "- 값이 같다는 것은 JSON으로 적은 글자가 같다는 것이다(1과 1.0은 다르다).\n"),
    (
        CRITERIA,
        "- 견줄 값의 꼴이 틀리면 두 쪽의 값이 같아도 멈춰 보고한다. 등록 문서의 sha256에 등록 문서의 이름이 "
        "모자라거나 남는 것도 든다.\n",
    ),
    (CRITERIA, "- 학습 없는 칸에 따로 적힌 η가 없거나 견줄 값의 η와 다르면 멈춰 보고한다.\n"),
    (CRITERIA, "- 함께 적는 실행 환경에 유리수의 꼴인 값이 있으면 멈춰 보고한다.\n"),
    (
        CRITERIA,
        "- 선택 칸은 짝인 필수 칸(같은 설정의 k = 1)의 시작 조건으로 본다. 돌리지 않고 적는 「판정 불가」는 짝인 칸에 "
        "같은 판정이 있을 때만 받는다.\n",
    ),
    (
        CRITERIA,
        "- 손으로 적은 상태에는 ρ_판정이 없으므로, 그 칸들이 한 방식으로 적혀 있는지만 본다.\n",
    ),
    (CRITERIA, "다시 성공한 칸의 수를 함께 적는다. 5.4절로 덮어쓴 칸의 되풀이도 센다.\n"),
    (README, "되풀이의 결과 파일이면 되풀이한 칸이 하나도 적혀 있지 않아도 그렇다.\n"),
    (
        README,
        "값은 「정의되지 않음」이다. 첫 token 후보 순위는 함께 답한 문항 가운데 값들의 첫 token이 모두 다른 어휘의 "
        "문항이 하나도 없을 때도 「정의되지 않음」이다. ρ를 함께 적는 열은 「정의되지 않음」만 적는다.\n",
    ),
    (
        README,
        "전체 판정은 단계 계획이 결과 파일들을 모아 낸다. 단계 계획은 칸의 판정, 순서, 표시, identity를 견주고 "
        "세계별 수는 다시 셈하지 않는다. 결과 파일은 판정 명령이 쓴 그대로 준다. 손으로 고치거나 합친 파일의 "
        "어긋남을 모두 가려내지는 못한다(한계): 판정의 칸과 되풀이의 칸이 한 파일에 함께 든 것은 되풀이를 만든 "
        "판정과의 대조를 지나갈 수 있고, 선택 칸의 「판정 불가(보정 단계)」에 적힌 관문의 조건은 보지 "
        "않는다.\n",
    ),
    (README, "PROPOSAL, NOT RUN. 실행 전에 절차를 고정한 문서다. 이 실험은 아직 모델을 돌리지 않았고"),
    (README, "9절의 결과 표를 채운다. 8절의 시간·금액 칸은 첫 실측의 값으로 채워져 있다."),
    (
        README,
        "**정해졌다.** 8절의 표 「단계별 예산의 상한」이다. 단계 2 ~ 4의 값은 그 단계의 `stages.md`가 다시 "
        "정한다 |",
    ),
    (README, "OL-1 소규모의 학습은 그 단계의 `stages.md`가 정한다."),
    (README, "첫 실측이 잰 batch 1의 값과"),
    (N2, "/research/p1/2026-12-29-first-measurement/README.md))에 sha256과 함께 있다."),
    (N2, "그 밖의 원시 기록은 증거 폴더에 두고 여기에는 run id를 적는다."),
    (N2, "24GB 급이 맞는지는 이 측정의 M6(8절)이 답한다."),
    (PLAN, "아래의 결과 표는 첫 실측 값으로 다시 셈하지 않았다"),
    (PLAN, "만드는 스크립트는 `experiments/p1/spk1/general_text/`에 있다"),
    (PLAN, "뒤 단계 칸은 돌리지 않고 「판정 불가(base·ctx)」로 적는다"),
    (PLAN, "「NOT RUN(그 기반에 넘길 가지 없음)」이고 FAIL이 아니며"),
    (PLAN, "다른 기반의 확인된 성공 칸은 「NOT RUN(넘기는 기반이 아님)」이라고 적는다"),
    (PLAN, "이름 없는 바닥 max(acc_base, 1/n), 짝 관계"),
    (PLAN, f"이 원문을 옮긴 블록은 [2026-12-08-discussion.md]({SYNC}/2026-12-08-discussion.md)에 있다"),
    (PLAN, f"사용자의 말의 원문은 [2026-12-23-discussion.md]({SYNC}/2026-12-23-discussion.md)에 있다"),
    (
        CRITERIA,
        "보정 결과를 만들 때 준 세계 폴더와 일반 글 파일의 실제 sha256과 다르면 η를 고르지 않는다. 관문에 걸린 "
        "기반에서는 control과 빈 가지의 일반 글 실행 단위, 그리고 끝난 쓰기 실행 단위를 대조한다. 실행기는 그 "
        "기반의 쓰기를 돌리지 않으므로, 손으로 돌려 INVALID로 끝난 쓰기 실행 단위는 보지 않는다(한계).\n",
    ),
    (
        CRITERIA,
        "  - 판정 세계의 판정(5.4절로 덮어쓴 칸은 덮어쓰기 전의 판정)이 성공이 아닌 칸에 되풀이의 판정이 있다.\n"
        "    - 손으로 적은 상태에는 덮어쓰기 전의 판정이 없으므로, 덮어쓴 칸의 되풀이는 그대로 받는다(한계).\n",
    ),
    (
        README,
        "| 이름을 거르는 낱말 목록의 파일과 sha256 | **정해졌다.** 두 파일의 이름과 sha256은 "
        "`experiments/p1/spk1/toy_world/data/SOURCE.json`에 있다. 실행 설정에도 적고 견준다 | 구현하는 사람 |\n",
    ),
]


@pytest.mark.parametrize(("text", "phrase"), SAID, ids=range(len(SAID)))
def test_the_documents_say_the_rule_once(text, phrase):
    assert text.count(phrase) == 1


def test_the_replaced_sentences_are_gone():
    assert "이름 없는 바닥 1/n" not in CRITERIA + PLAN
    assert "dev 되풀이는 확인된 성공 칸에만" not in CRITERIA
    assert "측정.** 단계 1의 결과와 상관없이" not in CRITERIA
    assert "순서 9만으로는 붙이지 않는다" not in CRITERIA
    assert "세계와 일반 글의 어긋남만" not in CRITERIA
    assert "되풀이 칸은 같은 설정으로 다시 돈다" not in CRITERIA
    assert "첫 실측 뒤" not in README and "모델을 돌린 적이 없고" not in README
    assert "아직 모른다" not in N2
    assert "다만 `base`의 답 행이 README.md 6.1절의 다시 쓰는 자리에 있으면" not in CRITERIA
    assert "답이 빠진 질문은 표본에서 빠진다" not in CRITERIA
    assert "구현 때 적는다" not in README
    lines = PLAN.splitlines()
    assert not [line for line in lines if "sources/sync에" in line and "아직 없다" in line]


def test_the_general_text_is_registered_once_with_its_hash():
    """README.md 7절의 「일반 글」 문단에 규칙 문서, 파일, 그 파일의 실제 sha256이 있다."""
    path = SPK1 / "general_text/general_text.jsonl"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (part,) = re.findall(r"^\*\*일반 글\.\*\*.*?(?=^\*\*)", README, flags=re.DOTALL | re.MULTILINE)
    assert README.count(digest) == part.count(digest) == 1
    assert part.count("experiments/p1/spk1/general_text/general_text.jsonl") == 1
    assert "/experiments/p1/spk1/general_text/RULES.md)" in part
    head = README.split("## 1. ")[0]
    assert "세 가지가 더해진다" not in head
    assert "고르는 규칙의 세부" not in README
