"""criteria.md 1·2절의 임계값과 정해 둔 수.

개수에서 나온 통계의 임계는 적힌 십진수를 그대로 읽은 유리수이고 ΔPPL의 임계만 float64다
(1절 「셈의 방법」). 값은 여기 한 곳에만 있다. 명령줄, 설정 파일, 환경 변수로 바꾸는 길을
두지 않는다.
"""

from __future__ import annotations

from fractions import Fraction

SUCCESS_RHO = Fraction("0.5")
REFUTE_RHO = Fraction("0.25")
MAX_PPL_RATIO = 1.01  # ΔPPL ≤ +1%는 비율 평균 ≤ 1.01로 견준다
MIN_D_LOWER = Fraction("0.20")
NAMELESS_FLOOR = Fraction("0.20")
MIN_D_NAME_LOWER = Fraction("0.15")
MAX_BASE = Fraction("0.225")
MAX_WRONG = Fraction("0.225")
RELATION_LOWER = Fraction("0.5")
MAX_CTX_FORMAT_FAIL = Fraction("0.20")
MAX_LOST_BRANCHES = 6  # 발산한 가지 + 보지 못한 가지
MIN_PAIRS = 48
MIN_PAIRS_PER_WORLD = 14

# 칸 하나의 계획(1절)
WORLDS = 3
PAIRS = 60
BRANCHES = 120
QUESTIONS_PER_PIECE = 20

# 일반 글(1절 「ΔPPL의 식」)
WINDOWS = 32
WINDOW_TOKENS = 256
COUNTED_TOKENS = WINDOWS * (WINDOW_TOKENS - 1)
PPL_BOUNDARY = 1e-9

# 구간(1절 「구간」)
RESAMPLES = 10_000
BOOTSTRAP_SEED_OFFSET = 50_000
LOWER_SHARE = Fraction("0.025")
UPPER_SHARE = Fraction("0.975")
MAX_EXCLUDED_SHARE = Fraction("0.01")
