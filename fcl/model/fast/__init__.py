"""빠른 가지: 기반 FFN down-projection에 더하는 low-rank 변화량 `B A`.

`branch`(명세와 상태), `attach`(모델에 붙이기), `write`(몇 step의 쓰기), `store`(저장과
복원 검사). 쓰는 쪽은 하위 모듈에서 import한다. 혼자서 완결되며 docs/22 C2의 공용
low-rank 호출과 합치는 일은 뒤 작업이다.
"""
