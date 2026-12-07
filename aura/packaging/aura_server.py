"""PyInstaller 진입점: 윈도우 앱에 들어가는 독립 실행형 AURA 서버 (파이썬 설치 불필요)."""

from aura.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
