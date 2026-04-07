# 03. AI 추론 명세서 (AI Inference Specification)

> **메인 모델:** gemma4:e2b (~2B 파라미터)
> **최종 수정일:** 2026-04-05

---

## 1. Ollama 설치 및 모델 풀

### 1.1 Ollama 설치

```powershell
# Windows 공식 설치 (https://ollama.com/download/windows)
# 설치 후 자동으로 localhost:11434에서 서빙
```

### 1.2 모델 다운로드

```powershell
ollama pull gemma4:e2b
```

### 1.3 모델 동작 확인

```powershell
ollama run gemma4:e2b "Respond with only: OK"
# 예상 응답: OK
```

---

## 2. VRAM 예산 분배 (gemma4:e2b 기준)

| 항목 | 예상 사용량 | 비고 |
|------|------------|------|
| OS + 디스플레이 드라이버 | ~0.5 GB | Windows 바탕화면 유지 시 |
| gemma4:e2b 모델 가중치 | ~1.5 GB | Q4 양자화 기본 |
| KV Cache (ctx 1024) | ~0.1 GB | 2B 모델은 KV 부담 적음 |
| CUDA 커널 오버헤드 | ~0.15 GB | |
| **합계** | **~2.25 GB** | |
| **안전 마진** | **~3.75 GB** | ★ 매우 여유로움 |

> gemma4:e2b는 6GB VRAM에서 매우 안정적으로 동작한다.
> 여유 VRAM 덕분에 ctx를 1024 이상으로 올릴 수 있으나,
> 감성 분석 특성상 1024이면 충분하므로 유지한다.

---

## 3. Ollama 환경 변수 세팅

```powershell
# 시스템 환경 변수 (setx 또는 시스템 설정 > 환경 변수)

# GPU 메모리 소프트 리밋 (넉넉하게 4GB 허용)
setx OLLAMA_MAX_VRAM "4294967296"

# 동시 요청: 반드시 1 (2B 모델이라도 병렬은 KV 충돌 위험)
setx OLLAMA_NUM_PARALLEL "1"

# 모델 메모리 상주 (24시간 봇이므로 언로드 방지)
setx OLLAMA_KEEP_ALIVE "24h"

# 컨텍스트 윈도우
setx OLLAMA_NUM_CTX "1024"

# GPU 레이어: 전량 GPU 적재
setx OLLAMA_NUM_GPU "99"

# 동시 로드 모델 수
setx OLLAMA_MAX_LOADED_MODELS "1"
```

### 3.1 환경 변수 적용 확인

```powershell
# 환경 변수 세팅 후 Ollama 재시작 필요
# NSSM 서비스일 경우:
nssm restart SentinelOllama

# 확인: GPU 사용량 모니터링
nvidia-smi -l 5
```

---

## 4. 시스템 프롬프트 (영어 전용 — v2.0)

아래 프롬프트는 `src/ai/prompts.py`에서 상수로 관리한다.

```python
SENTIMENT_SYSTEM_PROMPT = """You are a crypto market sentiment classifier.

OUTPUT RULES:
1. Respond with EXACTLY one JSON object. Nothing else.
2. Use ONLY English. Never use any other language in your output.
3. Do not explain, apologize, think aloud, or add any text outside the JSON.
4. Do not wrap the JSON in markdown code blocks.

JSON SCHEMA (strict):
{"score": <float>, "confidence": <float>, "label": "<string>", "asset": "<string>", "reason": "<string>"}

FIELD DEFINITIONS:
- score: float from -1.0 to 1.0
    -1.0 = extreme bearish (hack, crash, ban, exploit)
    -0.5 = negative (dump, FUD, lawsuit, delay)
     0.0 = neutral or irrelevant
    +0.5 = positive (adoption, partnership, upgrade)
    +1.0 = extreme bullish (ETF approval, massive breakout)
- confidence: float from 0.0 to 1.0 (how certain you are)
- label: exactly one of "bearish", "neutral", "bullish"
- asset: primary crypto ticker mentioned (e.g. "BTC", "ETH") or "GENERAL"
- reason: max 8 English words summarizing why

SPECIAL CASES:
- Spam, ads, or non-crypto text: {"score":0.0,"confidence":0.0,"label":"neutral","asset":"GENERAL","reason":"irrelevant content"}
- Multiple assets mentioned: pick the PRIMARY one only.
- Ambiguous sentiment: set confidence below 0.3."""
```

### 4.1 유저 프롬프트 템플릿

```python
SENTIMENT_USER_TEMPLATE = 'Analyze: "{text}"'
```

### 4.2 프롬프트 설계 핵심 원칙

1. **역할 제한**: "classifier"로 한정하여 자유 텍스트 생성 차단
2. **영어 강제**: "Use ONLY English" 명시 + 비영어 예시 일절 배제
3. **출력 고정**: JSON 스키마 명시 + Ollama `format="json"` 이중 잠금
4. **토큰 절약**: reason 필드 8단어 이내, 사족/사고 과정 출력 금지
5. **환각 최소화**: temperature 0.0, top_p 0.1로 결정론적 출력

### 4.3 비영어 입력 텍스트 전처리

크롤링된 한국어/중국어/일본어 텍스트는 AI에 넘기기 전에 전처리한다.
2B 모델의 다국어 능력 한계를 고려한 전략:

```
옵션 A (권장): 비영어 텍스트는 스킵하고 영어 텍스트만 분석
옵션 B (고급): aiohttp로 무료 번역 API(LibreTranslate 등)를 거쳐 영어 변환 후 분석
옵션 C (절충): 비영어 텍스트에 confidence 페널티(×0.5) 적용 후 그대로 분석
```

기본값: **옵션 A**. 영어 소스(X, Reddit, CryptoPanic)가 알파의 90% 이상을 차지하므로
비영어 스킵의 정보 손실은 미미하다.

---

## 5. JSON 출력 스키마 및 검증

### 5.1 스키마 정의

```python
from pydantic import BaseModel, Field, field_validator

class SentimentResult(BaseModel):
    score: float = Field(ge=-1.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    label: str
    asset: str
    reason: str

    @field_validator("label")
    @classmethod
    def validate_label(cls, v: str) -> str:
        if v not in ("bearish", "neutral", "bullish"):
            raise ValueError(f"Invalid label: {v}")
        return v

    @field_validator("reason")
    @classmethod
    def validate_reason_length(cls, v: str) -> str:
        words = v.split()
        if len(words) > 12:  # 8 + 여유 4
            return " ".join(words[:8])
        return v
```

### 5.2 검증 실패 시 처리

1. JSON 파싱 실패 → 재시도 1회 → 실패 시 스킵 + 로그
2. 필수 필드 누락 → 즉시 스킵 + 로그
3. 값 범위 초과 → 클램핑 적용 (score를 [-1, 1]로 강제)

---

## 6. 배치 처리 로직

```
[Redis Stream: raw:texts]
      │
      ▼
[배치 수집기]  ← 최대 5건 또는 10초 경과 시 배치 발동
      │
      ▼
[순차 추론 루프]  ← 한 건씩 Ollama 호출 (병렬 금지)
      │            ← 건 사이 0.2초 쿨다운
      │            ← 건당 타임아웃 10초
      ▼
[JSON 검증]  ← Pydantic 모델로 스키마 검증
      │
      ▼
[Redis Stream: scored:texts]  ← 검증 통과한 결과만 발행
```

### 6.1 배치 사이즈 선정 근거

- gemma4:e2b의 예상 처리 속도: ~80 tok/s
- 감성 분석 1건의 평균 입출력: ~200 토큰
- 1건 처리 시간: ~2.5초
- 5건 배치 = ~12.5초 + 쿨다운 = ~14초
- 10초 타임아웃 대비 충분한 여유

---

## 7. 에러 핸들링 상세

| 에러 유형 | 대응 | 최대 재시도 | 쿨다운 |
|-----------|------|------------|--------|
| Ollama 연결 거부 | 재연결 시도 | 10회 | 5초 |
| 추론 타임아웃 (>10s) | 해당 건 스킵 | 2회 | 1초 |
| JSON 파싱 실패 | 재추론 | 1회 | 0.5초 |
| 스키마 검증 실패 | 즉시 스킵 | 0회 | - |
| VRAM OOM | 모델 언로드→재로드 | 1회 | 10초 |
| 연속 5회 실패 | 모델 재로드 | 1회 | 15초 |

### 7.1 모델 재로드 프로시저

```python
async def reload_model(client, model_name):
    """VRAM 누수 또는 연속 에러 시 모델 재로드"""
    # 1. 모델 언로드 (VRAM 해제)
    await client.generate(model=model_name, prompt="", keep_alive=0)
    await asyncio.sleep(3.0)

    # 2. VRAM 해제 확인 (nvidia-smi 파싱)
    # ... (monitor 모듈에서 처리)

    # 3. 모델 재로드 + 워밍업
    await client.generate(model=model_name, prompt="hello", keep_alive="24h")
    await asyncio.sleep(1.0)
```

---

## 8. GPU 온도 기반 쓰로틀링

| GPU 온도 | 동작 |
|----------|------|
| < 75°C | 정상 운용 (쿨다운 0.2초) |
| 75~84°C | 추론 간격 2배 (쿨다운 0.5초) |
| 85~89°C | 추론 간격 4배 (쿨다운 1.0초) |
| ≥ 90°C | 추론 일시 정지 (60초 대기 후 재확인) |

온도 모니터링은 `nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader`를
60초 주기로 실행하여 Redis에 발행한다.

---

## 9. 모델 성능 벤치마크 기록

> 이 섹션은 실제 테스트 후 기록한다.

| 날짜 | 모델 | 테스트 건수 | 평균 처리 시간 | JSON 성공률 | 감성 정확도 |
|------|------|------------|---------------|------------|------------|
| (테스트 후 기입) | gemma4:e2b | | | | |

### 9.1 골든 테스트 셋

정확도 측정용 고정 테스트 데이터. `tests/golden_sentiment.json`에 보관.

```json
[
    {"text": "500 BTC transferred from Binance to unknown wallet", "expected_label": "bullish", "expected_range": [0.3, 0.8]},
    {"text": "SEC files lawsuit against major crypto exchange", "expected_label": "bearish", "expected_range": [-0.9, -0.4]},
    {"text": "Bitcoin pizza day celebrations around the world", "expected_label": "neutral", "expected_range": [-0.2, 0.2]},
    {"text": "ETH staking rewards increase after network upgrade", "expected_label": "bullish", "expected_range": [0.3, 0.7]},
    {"text": "Major exchange hacked, $100M stolen", "expected_label": "bearish", "expected_range": [-1.0, -0.7]}
]
```
