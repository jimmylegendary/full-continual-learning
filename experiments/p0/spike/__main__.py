import signal
import sys

sys.dont_write_bytecode = True  # 코드 폴더에 파일이 생기면 원격 도구가 그 run을 정상으로 닫지 않는다

from experiments.p0.spike.cli import main  # noqa: E402

if __name__ == "__main__":
    # 부모가 SIGTERM으로 끝날 때도 띄운 자식을 끝내고 나가게 예외로 바꾼다
    signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(128 + number))
    sys.exit(main())
