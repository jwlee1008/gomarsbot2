# 02. 매매 전략 정의서 (Trading Strategy)

> **최종 수정일:** 2026-04-05

---

## 1. 시그널 산출 공식

```
Signal(t) = α × S_ai(t) + (1 - α) × S_tech(t)
기본값: α = 0.70
```

---

## 2. S_ai: 시간 가중 감성 이동평균

```
S_ai(t) = Σ [ score_i × confidence_i × exp(-λ × Δt_i) ]
        / Σ [ confidence_i × exp(-λ × Δt_i) ]

λ = 0.003 (반감기 ~3.8분)
N = 최근 30분 내 수집 텍스트
```

---

## 3. S_tech: 기술적 지표 복합 스코어

```
S_tech = 0.30×RSI_norm + 0.30×MACD_signal + 0.20×BB_position + 0.20×Volume_zscore
```

| 지표 | 정규화 공식 | 범위 |
|------|-----------|------|
| RSI_norm | (RSI - 50) / 50 | [-1, +1] |
| MACD_signal | tanh(MACD_histogram / ATR) | [-1, +1] |
| BB_position | (price - BB_mid) / (BB_upper - BB_mid) | ~[-2, +2] |
| Volume_zscore | (vol - vol_ma) / vol_std | unbounded |

---

## 4. 매매 판단 임계값

| Signal 범위 | 액션 | 기본 임계값 |
|-------------|------|------------|
| Signal > +T_buy | 매수 | T_buy = 0.35 |
| Signal < -T_sell | 매도 | T_sell = 0.35 |
| 그 외 | 관망 (HOLD) | |

---

## 5. 동적 가중치 조절

<!-- TODO: α_dynamic 알고리즘 상세 -->

---

## 6. 포지션 사이징

<!-- TODO: Kelly Criterion 변형 공식 -->

---

## 7. 진입/청산 매트릭스

<!-- TODO: 다양한 시나리오별 행동 정의 -->

---

## 8. 백테스트 프레임워크

<!-- TODO: 과거 데이터 수집/리플레이 방법 -->
