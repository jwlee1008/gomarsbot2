"""시그널 산출 엔진 — docs/02-TRADING-STRATEGY.md §1, §4.

Signal(t) = α × S_ai(t) + (1 - α) × S_tech(t)
기본값: α = 0.70

매매 판단:
  Signal > +T_buy  → BUY
  Signal < -T_sell → SELL
  그 외            → HOLD
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import ClassVar

from loguru import logger

from src.strategy.sentiment import SentimentSignal

# ---------------------------------------------------------------------------
# 시그널 액션
# ---------------------------------------------------------------------------


class Action(Enum):
    """매매 판단 결과."""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass(frozen=True, slots=True)
class TradeSignal:
    """최종 시그널 산출 결과."""

    action: Action
    signal_value: float
    s_ai: float
    s_tech: float
    alpha: float
    timestamp: float


# ---------------------------------------------------------------------------
# 급변 감지 (docs/05 §5)
# ---------------------------------------------------------------------------
_SPIKE_THRESHOLD: float = 0.8    # 5분 내 |ΔS_ai| > 0.8
_SPIKE_WINDOW_SEC: float = 300.0  # 5분
_SPIKE_COOLDOWN_SEC: float = 600.0  # 10분 쿨다운


class SignalEngine:
    """시그널 산출 및 매매 판단 엔진.

    Args:
        alpha: AI 가중치 (기본 0.70).
        threshold_buy: 매수 임계값 (기본 0.35).
        threshold_sell: 매도 임계값 (기본 0.35).
    """

    DEFAULT_ALPHA: ClassVar[float] = 0.70
    DEFAULT_THRESHOLD: ClassVar[float] = 0.35

    def __init__(
        self,
        alpha: float = DEFAULT_ALPHA,
        threshold_buy: float = DEFAULT_THRESHOLD,
        threshold_sell: float = DEFAULT_THRESHOLD,
    ) -> None:
        self._alpha = alpha
        self._threshold_buy = threshold_buy
        self._threshold_sell = threshold_sell
        self._prev_s_ai: float | None = None
        self._prev_s_ai_time: float = 0.0
        self._cooldown_until: float = 0.0

    def compute(
        self,
        sentiment: SentimentSignal,
        s_tech: float,
    ) -> TradeSignal:
        """최종 시그널을 산출하고 매매 판단을 내린다.

        Args:
            sentiment: S_ai 계산 결과.
            s_tech: 기술적 지표 복합 스코어.

        Returns:
            액션과 시그널 값이 포함된 TradeSignal.
        """
        now = time.time()

        # 데이터 부족 시 관망 강제 (docs/05 §4)
        if not sentiment.is_valid:
            logger.info("Signal → HOLD (insufficient sentiment data)")
            return self._make_signal(
                Action.HOLD,
                signal_value=0.0,
                s_ai=sentiment.s_ai,
                s_tech=s_tech,
                now=now,
            )

        s_ai = sentiment.s_ai

        # 급변 감지 쿨다운 (docs/05 §5)
        if self._is_in_cooldown(now):
            logger.info("Signal → HOLD (spike cooldown active)")
            return self._make_signal(
                Action.HOLD,
                signal_value=0.0,
                s_ai=s_ai,
                s_tech=s_tech,
                now=now,
            )

        if self._detect_spike(s_ai, now):
            logger.warning(
                "Sentiment spike detected (ΔS_ai > {}), entering cooldown",
                _SPIKE_THRESHOLD,
            )
            self._cooldown_until = now + _SPIKE_COOLDOWN_SEC
            return self._make_signal(
                Action.HOLD,
                signal_value=0.0,
                s_ai=s_ai,
                s_tech=s_tech,
                now=now,
            )

        # 기록 갱신
        self._prev_s_ai = s_ai
        self._prev_s_ai_time = now

        # 시그널 계산 (docs/02 §1)
        signal = self._alpha * s_ai + (1.0 - self._alpha) * s_tech

        # 매매 판단 (docs/02 §4)
        action = self._decide_action(signal)

        logger.info(
            "Signal={:.4f} → {} (S_ai={:.3f} S_tech={:.3f} α={:.2f})",
            signal,
            action.value,
            s_ai,
            s_tech,
            self._alpha,
        )

        return self._make_signal(action, signal, s_ai, s_tech, now)

    def _decide_action(self, signal: float) -> Action:
        """시그널 값으로 매매 액션을 결정한다.

        Args:
            signal: 합산 시그널 값.

        Returns:
            BUY, SELL, 또는 HOLD.
        """
        if signal > self._threshold_buy:
            return Action.BUY
        if signal < -self._threshold_sell:
            return Action.SELL
        return Action.HOLD

    def _detect_spike(self, current_s_ai: float, now: float) -> bool:
        """5분 내 S_ai 급변을 감지한다.

        Args:
            current_s_ai: 현재 S_ai 값.
            now: 현재 Unix timestamp.

        Returns:
            급변이 감지되면 True.
        """
        if self._prev_s_ai is None:
            return False

        dt = now - self._prev_s_ai_time
        if dt > _SPIKE_WINDOW_SEC:
            return False

        delta = abs(current_s_ai - self._prev_s_ai)
        return delta > _SPIKE_THRESHOLD

    def _is_in_cooldown(self, now: float) -> bool:
        """급변 감지 쿨다운 중인지 확인한다.

        Args:
            now: 현재 Unix timestamp.

        Returns:
            쿨다운 중이면 True.
        """
        return now < self._cooldown_until

    def _make_signal(
        self,
        action: Action,
        signal_value: float,
        s_ai: float,
        s_tech: float,
        now: float,
    ) -> TradeSignal:
        """TradeSignal 객체를 생성한다."""
        return TradeSignal(
            action=action,
            signal_value=signal_value,
            s_ai=s_ai,
            s_tech=s_tech,
            alpha=self._alpha,
            timestamp=now,
        )
