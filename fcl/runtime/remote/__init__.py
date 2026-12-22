"""이미 만들어진 원격 인스턴스에 SSH로 붙는 도구.

`python -m fcl.runtime.remote <bootstrap|run|status|fetch>`

인스턴스를 만들거나 종료하는 기능은 없다. 접속 정보와 로컬 폴더는 인자나 환경 변수로만
받는다. 원격 폴더(`--remote-dir`) 아래의 배치는 다음과 같다.

    code/<commit>/   동기화한 추적 파일과 SYNC.json, SYNC.sha256
    current          마지막으로 bootstrap을 끝낸 code/<commit>을 가리키는 link
    venv/ uv/ python/ cache/ hf/   환경과 모델 cache
    env.json         환경 사실
    models/          받은 모델의 파일별 sha256 목록
    runs/<run_id>/   pid, log.txt, events.jsonl, results/, DONE
"""
