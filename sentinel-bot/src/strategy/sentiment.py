"""시간 가중 감성 이동평균(S_ai) 계산 — docs/02-TRADING-STRATEGY.md §2.

S_ai(t) = Σ [ score_i × confidence_i × exp(-λ × Δt_i) ]
         / Σ [ confidence_i × exp(-λ × Δt_i) ]

λ = 0.003 (반감기 ~3.8분)
N = 최근 30분 내 수집 텍스트
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from loguru import logger

# ---------------------------------------------------------------------------
# 상수 (docs/02 §2)
# ---------------------------------------------------------------------------
_LAMBDA: float = 0.003               # 감쇠 계수
_WINDOW_SEC: float = 30.0 * 60.0     # 30분 윈도우
_MIN_SAMPLES: int = 5                 # 최소 샘플 수 (docs/05 §4)
_MIN_AVG_CONFIDENCE: float = 0.3     # 최소 평균 confidence (docs/05 §4)


@dataclass(frozen=True, slots=True)
class ScoredText:
    """감성 스코어가 매겨진 텍스트 한 건."""

    score: float
    confidence: float
    timestamp: float  # Unix timestamp (초)
    asset: str
    label: str


@dataclass(frozen=True, slots=True)
class SentimentSignal:
    """S_ai 계산 결과."""

    s_ai: float
    sample_count: int
    avg_confidence: float
    is_valid: bool  # 데이터 부족/저confidence 시 False


def compute_s_ai(
    scores: list[ScoredText],
    now: float | None = None,
) -> SentimentSignal:
    """시간 가중 감성 이동평균을 계산한다.

    Args:
        scores: 최근 감성 스코어 리스트.
        now: 현재 Unix timestamp. None이면 자동 계산.

    Returns:
        S_ai 값과 유효성 정보가 담긴 SentimentSignal.
    """
    if now is None:
        now = time.time()

    # 30분 윈도우 내 샘플만 필터링
    cutoff = now - _WINDOW_SEC
    recent = [s for s in scores if s.timestamp >= cutoff]

    sample_count = len(recent)

    if sample_count < _MIN_SAMPLES:
        logger.debug(
            "S_ai: insufficient samples ({}/{})",
            sample_count,
            _MIN_SAMPLES,
        )
        return SentimentSignal(
            s_ai=0.0,
            sample_count=sample_count,
            avg_confidence=0.0,
            is_valid=False,
        )

    # 시간 가중 계산
    numerator = 0.0
    denominator = 0.0

    for item in recent:
        dt = now - item.timestamp
        weight = item.confidence * math.exp(-_LAMBDA * dt)
        numerator += item.score * weight
        denominator += weight

    if denominator <= 0:
        return SentimentSignal(
            s_ai=0.0,
            sample_count=sample_count,
            avg_confidence=0.0,
            is_valid=False,
        )

    s_ai = numerator / denominator
    avg_conf = sum(s.confidence for s in recent) / sample_count

    # 평균 confidence 체크 (docs/05 §4)
    is_valid = avg_conf >= _MIN_AVG_CONFIDENCE

    if not is_valid:
        logger.debug(
            "S_ai: low avg confidence ({:.3f} < {})",
            avg_conf,
            _MIN_AVG_CONFIDENCE,
        )

    logger.debug(
        "S_ai={:.4f} (samples={}, avg_conf={:.3f}, valid={})",
        s_ai,
        sample_count,
        avg_conf,
        is_valid,
    )

    return SentimentSignal(
        s_ai=s_ai,
        sample_count=sample_count,
        avg_confidence=avg_conf,
        is_valid=is_valid,
    )
