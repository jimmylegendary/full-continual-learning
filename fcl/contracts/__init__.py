"""두 역할이 주고받는 계약. 확정 뒤의 변경은 docs/22를 먼저 고친다.

여기서는 이름을 다시 내보내지 않는다. 쓰는 쪽이 하위 모듈을 직접 import한다.

- `canon`: 정규 JSON, hash, root ID, 파일용 JSON과 schema 검사 도우미
- `errors`: 예외와 오류 코드
- `vocab`: 값 어휘, 원자 문장과 하위유형의 표, 칸과 할당, 채점·장부·통신의 이름
- `files`: 시험 정보와 과제의 파일 형식(C1), 세계 hash, 세계 폴더 검사
- `seal`: 봉인 파일의 확인과 sealed seed

통신, 군 어댑터, 채점, 장부의 계약도 이 폴더의 모듈로 들어온다.
"""

CONTRACT_VERSION = "fcl.contracts/v0"
