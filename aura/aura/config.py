"""AURA 설정. 모든 값은 환경변수로 덮어쓸 수 있다 (비밀값은 절대 코드에 두지 않는다)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


@dataclass
class Settings:
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("AURA_DATA_DIR", Path.home() / ".aura"))
    )
    # 기본은 로컬호스트에만 바인딩. 외부(휴대폰 등) 접속은 Tailscale 같은 사설 VPN 권장.
    host: str = field(default_factory=lambda: os.environ.get("AURA_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("AURA_PORT", "8787")))
    model: str = field(default_factory=lambda: os.environ.get("AURA_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: os.environ.get("AURA_EFFORT", "high"))
    # 안전 분류기에 의한 거절 시 서버측 자동 대체 모델 사용 (끄려면 0)
    use_fallbacks: bool = field(
        default_factory=lambda: os.environ.get("AURA_FALLBACKS", "1") != "0"
    )
    # 승인 없이 접근 가능한 외부 도메인 (그 외 도메인은 사용자 승인 필요)
    http_allowlist: list[str] = field(
        default_factory=lambda: _env_list(
            "AURA_HTTP_ALLOWLIST", "api.open-meteo.com,en.wikipedia.org,ko.wikipedia.org"
        )
    )
    # 셸 명령 도구는 기본 비활성. 켜더라도 항상 승인이 필요하다.
    enable_shell: bool = field(
        default_factory=lambda: os.environ.get("AURA_ENABLE_SHELL", "0") == "1"
    )
    max_tool_rounds: int = 12
    rate_limit_per_minute: int = 60

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aura.db"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass
