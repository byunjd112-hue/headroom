"""AURA 명령줄.

  python -m aura init            첫 실행: 이 PC용 관리자 토큰 발급
  python -m aura serve           서버 시작
  python -m aura pair            휴대폰 등 새 기기 연결 코드 발급
  python -m aura index PATH      PC 폴더를 검색 색인에 추가
  python -m aura mcp             Claude Desktop/Claude Code 연동용 MCP 서버 (stdio)
"""

from __future__ import annotations

import argparse
import os
import sys

from .config import Settings
from .db import DB
from .security import create_pairing_code, issue_token


def _utf8_console() -> None:
    """윈도우 콘솔(cp949/cp1252)이나 파일로 출력할 때 한글 때문에 죽지 않도록 UTF-8로 고정."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    p = argparse.ArgumentParser(prog="aura")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--name", default="main-pc")
    i.add_argument("--json", action="store_true", help="앱이 읽을 수 있는 JSON으로 출력")
    sub.add_parser("pair")
    sub.add_parser("mcp")
    ix = sub.add_parser("index")
    ix.add_argument("path")
    s = sub.add_parser("serve")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    args = p.parse_args(argv)

    if args.cmd == "mcp":  # stdout은 MCP 통신 전용 → 다른 출력 금지
        from .mcp_server import run

        run()
        return 0

    settings = Settings()
    settings.ensure_dirs()
    db = DB(settings.db_path)

    if args.cmd == "init":
        token = issue_token(db, args.name)
        if args.json:
            import json

            print(json.dumps({"token": token, "data_dir": str(settings.data_dir)}))
            return 0
        print("AURA 초기화 완료.")
        print(f"데이터 위치: {settings.data_dir}")
        print("\n이 PC용 접근 토큰 (다시 표시되지 않으니 안전하게 보관하세요):\n")
        print(f"  {token}\n")
        return 0

    if args.cmd == "index":
        from .files import FileIndex

        fi = FileIndex(db)
        fi.add_root(args.path)
        print("색인 중…", fi.scan(), fi.stats()["files"], "개 파일")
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
        print(f"AURA 서버 시작: http://{host}:{port}", flush=True)
        uvicorn.run(create_app(settings), host=host, port=port, log_level=os.environ.get("AURA_LOG", "info"),
                    timeout_graceful_shutdown=3)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
