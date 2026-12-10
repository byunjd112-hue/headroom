# AURA — 나만의 학습형 개인 AI 비서

PC에서 서버를 돌리고, 휴대폰·태블릿·다른 PC에서는 브라우저 앱(PWA)으로 어디서든 접속합니다.
사용할수록 사용자에 대해 학습하고, 중요한 작업은 **반드시 확인을 받은 뒤** 실행합니다.

| 요구사항 | 구현 |
|---|---|
| 1. 학습형 AI | 장기 기억(사실·선호·절차·목표)을 스스로 저장하고, 매 대화마다 관련 기억을 넣어 답함. 👍/👎 피드백도 선호로 학습 |
| 2. 핸드폰·PC 연동 | 하나의 서버 + 반응형 PWA (홈 화면에 설치 가능). 6자리 1회용 코드로 새 기기 연결 |
| 3. 장치·장비 연동 | Home Assistant(스마트홈 수천 종) + 범용 웹훅(PC 스크립트, 휴대폰 자동화 앱, IoT) |
| 4. 기능 자동 업그레이드 | 필요한 기능이 없으면 AURA가 새 API 스킬을 **제안** → 사용자가 '기능' 탭에서 활성화 |
| 5. 미래지향 UI | 네온·글래스 HUD, 애니메이션 코어, 음성 입력 |
| 6. 자율성 + 철저한 보안 | 아래 보안 설계 참조 |
| 7. 중요사항은 확인 | 외부 전송·장치 제어·자동화 등록·삭제·셸은 승인 대기열을 거쳐야만 실행 |
| 8. 업무 자동화 | `daily 08:00`, `every 2h`, `weekly mon 09:00` 형식의 자동화를 대화나 UI로 등록 |

## 앱 설치 (권장)

GitHub 저장소의 **Releases**(또는 Actions → 최근 실행 → Artifacts)에서 받습니다.

| 기기 | 파일 | 설명 |
|---|---|---|
| 윈도우 | `AURA-Setup-x.y.z.exe` | 설치 후 실행 → 기본은 **내 PC의 무료 AI**(Ollama 설치만 하면 끝, 키·요금 없음). Claude를 원하면 설정에서 API 키 입력. 파이썬 불필요, 트레이 상주, `Ctrl+Shift+Space`로 호출, **새 버전 자동 업데이트** |
| 안드로이드 | `AURA-x.y.z.apk` | 설치 시 "출처를 알 수 없는 앱" 허용 → 서버 주소 + 연결 코드 입력 |
| 아이폰 | (앱 없음) | Safari로 서버 접속 → 공유 → "홈 화면에 추가" (PWA). 앱스토어 배포는 Mac과 Apple 개발자 계정 필요 |

새 릴리스 만들기: GitHub → Actions → **AURA Apps** → Run workflow → `release` 체크.

## 개발자용 실행

```bash
cd aura
pip install -e '.[mcp,pdf]'
ant auth login            # 또는 export ANTHROPIC_API_KEY=...
python -m aura init       # 이 PC용 접근 토큰 발급 (한 번만 표시됨)
python -m aura serve      # http://127.0.0.1:8787 접속 후 토큰으로 로그인
```

### 휴대폰 연결
1. PC와 휴대폰에 [Tailscale](https://tailscale.com)을 설치합니다(무료 사설 VPN, 포트 개방 불필요).
2. `AURA_HOST=0.0.0.0 python -m aura serve`
3. 휴대폰 브라우저에서 `http://<PC의 tailscale 주소>:8787` 접속
4. PC의 **보안 → 연결 코드 생성**으로 받은 6자리 코드를 입력 → 홈 화면에 추가

> 공용 인터넷에 직접 포트를 열지 마세요. 꼭 필요하면 HTTPS 리버스 프록시(Caddy 등) 뒤에 두세요.

### 장치 연동 예시
- **Home Assistant**: 장치 탭에서 URL `http://homeassistant.local:8123`, 토큰 환경변수 `HA_TOKEN`,
  허용 동작 `light.turn_on,light.turn_off` 등록 → 서버 실행 전 `export HA_TOKEN=...`
- **웹훅**: PC나 휴대폰 자동화 앱(Tasker, 단축어 등)의 웹훅 URL 등록 → AURA가 `{"action","payload"}` 를 POST

토큰 값은 UI에 입력하지 않고 **환경변수 이름만** 등록합니다(DB에 비밀값이 남지 않음).

## 무료로 쓰기 (내 PC의 AI)
API 키·요금 없이 PC에서 직접 AI를 돌립니다. 대화 내용이 PC 밖으로 나가지 않습니다.
1. https://ollama.com/download 에서 Ollama 설치 (무료)
2. AURA 실행 → AI 모델(기본 `qwen3:8b`, 약 5GB)을 처음 한 번 자동으로 내려받고 알림
3. PC 사양에 맞게 설정에서 모델 선택: `qwen3:4b`(메모리 8GB) / `qwen3:8b`(16GB) / `qwen3:14b`(32GB·그래픽카드)

`AURA_BRAIN=auto`(기본)는 Claude 키가 있으면 Claude, 없으면 무료 로컬 AI를 씁니다. `local`/`claude`로 고정할 수 있습니다.
Claude보다 덜 똑똑하고 PC가 느리면 답도 느립니다. 휴대폰에서 쓰면 PC의 AI가 대신 답합니다(PC가 켜져 있어야 함).

## 추가 기능

### PC 자료 검색 (색인)
장치 탭 → "PC 자료 색인"에서 폴더 추가 (또는 `python -m aura index C:\Users\나\Documents`).
txt·md·코드·docx·xlsx·pptx·pdf(`pip install '.[pdf]'`)를 색인하며 5분마다 변경분을 반영합니다.
`.env`·키·인증서·비밀번호 파일과 숨김 폴더는 제외되고, 지정한 폴더 밖의 파일은 읽을 수 없습니다.

### Claude와 실시간 공유 (MCP)
Claude Desktop / Claude Code가 AURA의 **기억과 PC 자료를 함께 사용**하고, Claude가 알게 된 것을 AURA에 저장합니다
(휴대폰의 AURA도 즉시 앎). Claude Desktop 설정(`claude_desktop_config.json`):
```json
{ "mcpServers": { "aura": {
    "command": "C:\\Users\\나\\AppData\\Local\\Programs\\AURA\\resources\\server\\aura-server.exe",
    "args": ["mcp"],
    "env": { "AURA_DATA_DIR": "C:\\Users\\나\\AppData\\Roaming\\AURA\\data" } } } }
```
Claude Code: `claude mcp add aura -- python -m aura mcp` (소스 설치 시). 장치 제어·메일 발송 같은 승인 필요 기능은 노출하지 않습니다.

### 다른 AI와 협업
`OPENAI_API_KEY`, `GEMINI_API_KEY`, `OLLAMA_URL`(내 PC의 로컬 AI) 중 하나 이상 설정하면 AURA가 `ask_ai` 도구로
다른 AI에게 의견을 묻고 교차 검증합니다. 클라우드 AI로 보내는 것은 외부 전송이므로 **승인 후** 전송(로컬 AI는 바로).
모델 변경: `AURA_OPENAI_MODEL`, `AURA_GEMINI_MODEL`, `AURA_OLLAMA_MODEL`. 그 밖의 OpenAI 호환 서비스는 `AURA_PEERS`(JSON).

### 스스로 업그레이드 (자기 성찰)
하루 한 번 최근 대화·피드백·실패 기록을 돌아보고 ① 새로 알게 된 것을 기억하고 ② 반복 업무를 자동화로,
③ 부족한 기능을 새 스킬로 **제안**합니다(꺼진 상태로 등록 → 사용자가 켜야 동작). 기억 탭의 "지금 학습 정리"로 즉시 실행.
윈도우 앱 자체도 GitHub Releases에서 새 버전을 자동으로 받아 설치합니다.

### Gmail · 캘린더
1. [Google Cloud Console](https://console.cloud.google.com/)에서 Gmail API·Calendar API 사용 설정
2. OAuth 클라이언트 ID 생성 → 유형 **데스크톱 앱**
3. ID/보안 비밀을 윈도우 앱 설정(또는 `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`)에 입력
4. 보안 탭 → "Google 연결" (서버 PC의 브라우저에서 진행)

메일 검색·읽기, 일정 조회는 바로, **메일 발송·일정 생성은 승인 후** 실행됩니다.

### GitHub
`GITHUB_TOKEN`(세분화된 토큰, 필요한 저장소만 권장)을 설정하면 알림·이슈·PR 조회, 이슈 생성(승인 필요)이 가능합니다.

### 푸시 알림
- 윈도우 앱: 시스템 알림 (트레이 상주 중)
- 안드로이드 앱: 앱 알림 (앱 실행 중). 앱이 꺼져 있을 때도 받으려면 ntfy 앱 설치 후 `AURA_NTFY_TOPIC` 설정
  (기본은 제목만 전송, 내용은 보내지 않음)
- 브라우저/아이폰 PWA: `pip install '.[push]'` 후 보안 탭 → "이 기기 푸시 켜기" (HTTPS 접속 필요: `tailscale serve`)

## 보안 설계
- 기본 `127.0.0.1` 바인딩, 기기별 토큰(해시로만 저장), 토큰별 차단 가능
- 기기 연결 코드는 5분·1회용, 연결 시도 속도 제한
- 위험 도구는 승인 없이는 실행 불가(코드 레벨 게이트), 거절 시 우회 금지
- 웹 접근: 허용목록 외 도메인은 승인 필요, 내부망 주소 차단(SSRF 방지)
- 셸 실행은 기본 꺼짐(`AURA_ENABLE_SHELL=1`), 켜도 매번 승인
- 웹/도구 결과 속 지시문은 데이터로 취급(프롬프트 인젝션 방어 지침)
- 모든 행동은 감사 로그에 기록, 엄격한 CSP 등 보안 헤더, API 응답은 캐시하지 않음
- 데이터는 `~/.aura/aura.db` (권한 700) 로컬 보관

## 환경변수
| 이름 | 기본값 | 설명 |
|---|---|---|
| `AURA_MODEL` | `claude-opus-5-5` | 사용할 모델 |
| `AURA_EFFORT` | `high` | 사고 깊이 (`low`~`max`) |
| `AURA_FALLBACKS` | `1` | 안전 분류기 거절 시 서버측 대체 모델 사용 |
| `AURA_HTTP_ALLOWLIST` | 날씨·위키 | 승인 없이 접근할 도메인(쉼표 구분) |
| `AURA_ENABLE_SHELL` | `0` | 셸 도구 활성화 |
| `AURA_DATA_DIR` | `~/.aura` | 데이터 위치 |
| `AURA_REFLECT` | `1` | 하루 한 번 자기 성찰 (0이면 끔) |
| `AURA_PEERS_AUTO` | `0` | 1이면 클라우드 AI 질문도 승인 없이 |
| `OPENAI_API_KEY` / `GEMINI_API_KEY` / `OLLAMA_URL` | — | 다른 AI 협업 |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | — | Gmail·캘린더 |
| `GITHUB_TOKEN` | — | GitHub 연동 |
| `AURA_NTFY_TOPIC` / `AURA_NTFY_SERVER` | — | 휴대폰 푸시 (ntfy) |

## 테스트
```bash
pip install -e '.[dev]' && pytest
```
