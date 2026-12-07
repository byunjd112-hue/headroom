"""AURA 명령줄.

  python -m aura init            첫 실행: 이 PC용 관리자 토큰 발급
  python -m aura serve           서버 시작
  python -m aura pair            휴대폰 등 새 기기 연결 코드 발급
"""

from __future__ import annotations

import argparse
import sys

from .config import Settings
from .db import DB
from .security import create_pairing_code, issue_token


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aura")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("pair")
    s = sub.add_parser("serve")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    args = p.parse_args(argv)

    settings = Settings()
    settings.ensure_dirs()
    db = DB(settings.db_path)

    if args.cmd == "init":
        token = issue_token(db, "main-pc")
        print("AURA 초기화 완료.")
        print(f"데이터 위치: {settings.data_dir}")
        print("\n이 PC용 접근 토큰 (다시 표시되지 않으니 안전하게 보관하세요):\n")
        print(f"  {token}\n")
        return 0

    if args.cmd == "pair":
        print(f"연결 코드: {create_pairing_code(db)}  (5분간 유효, 1회용)")
        return 0

    if args.cmd == "serve":
        import uvicorn

        from .server import create_app

        host = args.host or settings.host
        port = args.port or settings.port
        if host not in ("127.0.0.1", "localhost", "::1"):
            print(
                "경고: 로컬 외 주소에 바인딩합니다. 공용 인터넷에 직접 노출하지 말고 "
                "Tailscale 같은 사설 VPN 또는 HTTPS 리버스 프록시 뒤에서 사용하세요.",
                file=sys.stderr,
            )
        uvicorn.run(create_app(settings), host=host, port=port)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
