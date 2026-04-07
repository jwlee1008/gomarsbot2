# 07. 테스트 & 백테스트 전략 (Testing)

> **최종 수정일:** 2026-04-05

---

## 1. pytest 구성

```ini
# pyproject.toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

---

## 2. AI 감성 분석 정확도 테스트

- 골든 셋: `tests/golden_sentiment.json` (최소 30건)
- 합격 기준: label 정확도 ≥ 80%, score 범위 적중 ≥ 70%
- 실행: `pytest tests/test_ai_validator.py -v`

---

## 3. 시그널 로직 단위 테스트

<!-- TODO: Signal 함수 입출력 경계값 테스트 -->

---

## 4. 리스크 엔진 경계값 테스트

<!-- TODO: 연속 손실 정지, 일일 한도, 유동성 필터 테스트 -->

---

## 5. 통합 테스트 (Redis Mock)

<!-- TODO: fakeredis 사용 전략 -->

---

## 6. 백테스트 프레임워크

<!-- TODO: 과거 감성 데이터 + OHLCV 리플레이 -->

---

## 7. 페이퍼 트레이딩 모드

- `settings.toml`에서 `paper_trading = true`
- ccxt sandbox 모드 활성화
- 실제 주문 차단, 가상 잔고로 시뮬레이션

---

## 8. 성능 프로파일링

<!-- TODO: cProfile, memory_profiler 사용법 -->
