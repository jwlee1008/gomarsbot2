# SentinelBot — AI 에디터 지시사항 (agents.md)

> **최종 수정일:** 2026-04-05
> **버전:** 0.2.0
> **변경 이력:** v0.1→v0.2: 메인 모델 gemma4:e2b 확정, AI 프롬프트 영어 전용 강제

---

## 1. 프로젝트 개요

24시간 크립토 자동 매매 봇. 실시간 텍스트 데이터를 로컬 AI(Ollama)로 감성 분석하여
정량 스코어(JSON)로 변환하고, 기술적 지표와 가중 융합(AI 70% + 차트 30%)하여
매수/매도/관망 시그널을 산출·자동 실행한다.

---

## 2. 실행 환경 (절대 변경 금지)

| 항목 | 값 |
|------|-----|
| OS | Windows (네이티브 실행만 허용) |
| Python | 3.11+ venv (Docker 사용 금지) |
| GPU | RTX 3060 Laptop 6GB VRAM |
| CPU | i7-11세대 (8코어 16스레드) |
| RAM | 16GB DDR4 |
| 비동기 루프 | **winloop** (uvloop 절대 금지) |
| IPC | Redis 7.x on WSL2 Ubuntu (localhost:6379) |
| AI 추론 | Ollama (localhost:11434) |
| AI 모델 | **gemma4:e2b** (~2B 파라미터, ~1.5GB VRAM) |
| 거래소 | Binance (ccxt) |
| DB | SQLite (aiosqlite) |
| 로깅 | loguru |
| 설정 | Pydantic Settings + TOML |
| 데몬화 | NSSM |

---

## 3. 기술 스택 & 의존성

```
# 비동기 코어
winloop>=0.1.6
redis[hiredis]>=5.0
aiohttp>=3.9

# 거래소
ccxt>=4.0

# 데이터/지표
pandas>=2.0
ta-lib
numpy>=1.26

# 크롤링
tweepy>=4.14
telethon>=1.36
praw>=7.7
feedparser

# AI
ollama>=0.4

# 모니터링
fastapi>=0.110
uvicorn>=0.27
loguru>=0.7

# DB
aiosqlite>=0.20

# 설정
pydantic-settings>=2.0
tomli>=2.0
```

---

## 4. 프로세스 아키텍처 (4-Worker 모델)

```
[Process 1: Crawler Workers]
    ↓ Redis Stream "raw:texts"
[Process 2: AI Inference Worker]
    ↓ Redis Stream "scored:texts"
[Process 3: Trading Core]
    ↓ Redis Stream "signals:trade"
[Process 4: Monitor Dashboard]
    ← Redis Pub/Sub "system:health" (모든 워커가 발행)
```

각 프로세스는 독립된 winloop 이벤트 루프에서 실행된다.
프로세스 간 통신은 100% Redis를 통해 이루어진다.

---

## 5. 코딩 규칙

### 5.1 필수 준수

1. 모든 I/O는 `async/await`로 작성. 동기 블로킹 호출 절대 금지.
2. 타입 힌트 100% 필수. `Any` 타입 사용 금지.
3. 모든 외부 호출(API, Redis, Ollama)에 `timeout` 파라미터를 건다.
4. `try/except`에서 bare `except:` 금지. 구체적 예외만 잡는다.
5. 매직 넘버 금지. 모든 상수는 `config.py` 또는 `settings.toml`에서 로드.
6. 한 함수는 30줄 이내. 넘으면 분리.
7. 독스트링은 Google 스타일.
8. 로그 메시지는 영어로 통일 (코드 주석은 한국어 허용).

### 5.2 금지 사항

- `uvloop`, `uvloop` 관련 import 일절 금지
- Docker 관련 코드/설정 금지
- macOS 분기 코드 (`platform.system() == "Darwin"` 등) 금지
- 동기 `requests` 라이브러리 사용 금지 (→ `aiohttp` 사용)
- `print()` 사용 금지 (→ `loguru.logger` 사용)
- `global` 변수 사용 금지
- Gemma 3 4B, Phi-3.5 등 2B 초과 모델 참조 금지 (→ `gemma4:e2b` 고정)

### 5.3 에러 처리 패턴

- 모든 워커는 자체 `try/except` 최상위 루프를 갖는다.
- 에러 발생 시 로그 남기고 쿨다운 후 재시도. **절대 크래시하지 않는다.**
- Redis 연결 끊김 → 5초 대기 후 재연결 (최대 10회)
- Ollama 타임아웃 → 10초 제한, 2회 재시도 후 스킵
- 거래소 API 에러 → Rate Limit 존중, 지수 백오프

### 5.4 Redis 채널 규약

| Stream/Channel | 방향 | 용도 |
|----------------|------|------|
| `raw:texts` | Crawler → AI Worker | 크롤링된 원본 텍스트 |
| `scored:texts` | AI Worker → Trading Core | 감성 스코어 JSON |
| `signals:trade` | Trading Core 내부 로그 | 시그널 이력 |
| `system:health` | All → Monitor (Pub/Sub) | 헬스체크 |

---

## 6. AI 추론 규칙 (Critical)

- 메인 모델: **gemma4:e2b** (약 2B 파라미터)
- 프롬프트 언어: **100% 영어 전용** (입력 텍스트도 영어 번역 후 전달)
- Ollama JSON 모드 강제: `format="json"`
- 최대 컨텍스트: 1024 토큰
- 최대 출력: 80 토큰
- Temperature: 0.0 (결정론적)
- 동시 추론: 1건 (병렬 금지)
- 타임아웃: 10초/건
- 상세 명세: `docs/03-AI-INFERENCE.md` 참조

---

## 7. 문서 참조 맵

코드를 작성·수정할 때 관련 문서만 선택적으로 참조한다.

| 작업 | 참조 문서 |
|------|-----------|
| 아키텍처/프로세스 구조 | `docs/01-ARCHITECTURE.md` |
| 매매 공식/시그널 로직 | `docs/02-TRADING-STRATEGY.md` |
| AI 추론/프롬프트/VRAM | `docs/03-AI-INFERENCE.md` |
| 크롤링 소스/API 키 | `docs/04-DATA-SOURCES.md` |
| 리스크 관리 규칙 | `docs/05-RISK-MANAGEMENT.md` |
| 윈도우 배포/NSSM | `docs/06-DEPLOYMENT.md` |
| 테스트/백테스트 | `docs/07-TESTING.md` |
| 장애 대응 런북 | `docs/08-TROUBLESHOOTING.md` |

---

## 8. 디렉토리 구조

```
sentinel-bot/
├── agents.md                     # ★ 이 파일 (항상 먼저 읽기)
├── docs/                         # 상세 기획 문서
│   ├── 01-ARCHITECTURE.md
│   ├── 02-TRADING-STRATEGY.md
│   ├── 03-AI-INFERENCE.md
│   ├── 04-DATA-SOURCES.md
│   ├── 05-RISK-MANAGEMENT.md
│   ├── 06-DEPLOYMENT.md
│   ├── 07-TESTING.md
│   └── 08-TROUBLESHOOTING.md
├── src/
│   ├── main.py                   # 멀티프로세스 오케스트레이터
│   ├── config.py                 # Pydantic Settings
│   ├── crawler/                  # 크롤러 워커 모듈
│   ├── ai/                       # AI 추론 워커 모듈
│   ├── strategy/                 # 시그널 계산 엔진
│   ├── trading/                  # 주문 실행/포지션/리스크
│   ├── monitor/                  # 대시보드/헬스체크
│   └── common/                   # 공통 유틸리티
├── tests/
├── scripts/
├── config/
│   ├── settings.toml
│   └── watchlist.json
├── pyproject.toml
├── requirements.txt
└── .env.example
```
