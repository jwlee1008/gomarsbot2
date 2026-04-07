"""시그널 산출 엔진 테스트 — src/strategy/signal.py."""

from __future__ import annotations

import time

from src.strategy.sentiment import SentimentSignal
from src.strategy.signal import Action, SignalEngine


def _make_sentiment(
    s_ai: float,
    is_valid: bool = True,
    sample_count: int = 10,
    avg_confidence: float = 0.8,
) -> SentimentSignal:
    """테스트용 SentimentSignal을 생성한다."""
    return SentimentSignal(
        s_ai=s_ai,
        sample_count=sample_count,
        avg_confidence=avg_confidence,
        is_valid=is_valid,
    )


class TestSignalEngine:
    """SignalEngine 테스트."""

    def test_strong_buy_signal(self) -> None:
        """S_ai와 S_tech 모두 강세면 BUY를 반환한다."""
        engine = SignalEngine(alpha=0.7, threshold_buy=0.35, threshold_sell=0.35)
        sentiment = _make_sentiment(s_ai=0.8)
        signal = engine.compute(sentiment, s_tech=0.6)
        assert signal.action == Action.BUY
        # Signal = 0.7*0.8 + 0.3*0.6 = 0.56 + 0.18 = 0.74 > 0.35
        assert signal.signal_value > 0.35

    def test_strong_sell_signal(self) -> None:
        """S_ai와 S_tech 모두 약세면 SELL을 반환한다."""
        engine = SignalEngine(alpha=0.7, threshold_buy=0.35, threshold_sell=0.35)
        sentiment = _make_sentiment(s_ai=-0.8)
        signal = engine.compute(sentiment, s_tech=-0.6)
        assert signal.action == Action.SELL

    def test_hold_in_neutral_zone(self) -> None:
        """시그널이 임계값 안이면 HOLD를 반환한다."""
        engine = SignalEngine(alpha=0.7, threshold_buy=0.35, threshold_sell=0.35)
        sentiment = _make_sentiment(s_ai=0.1)
        signal = engine.compute(sentiment, s_tech=0.1)
        assert signal.action == Action.HOLD

    def test_invalid_sentiment_forces_hold(self) -> None:
        """감성 데이터가 유효하지 않으면 HOLD를 강제한다."""
        engine = SignalEngine()
        sentiment = _make_sentiment(s_ai=0.9, is_valid=False)
        signal = engine.compute(sentiment, s_tech=0.9)
        assert signal.action == Action.HOLD

    def test_spike_detection_triggers_cooldown(self) -> None:
        """S_ai 급변(|ΔS|>0.8) 시 HOLD로 전환된다."""
        engine = SignalEngine()
        # 첫 번째 호출: 정상
        sent1 = _make_sentiment(s_ai=-0.5)
        engine.compute(sent1, s_tech=0.0)

        # 두 번째 호출: 급변 (+1.3 변동)
        sent2 = _make_sentiment(s_ai=0.8)
        signal2 = engine.compute(sent2, s_tech=0.8)
        assert signal2.action == Action.HOLD

    def test_alpha_weighting(self) -> None:
        """alpha 가중치가 올바르게 적용되는지 확인한다."""
        engine = SignalEngine(alpha=0.7, threshold_buy=0.0, threshold_sell=0.0)
        sentiment = _make_sentiment(s_ai=1.0)
        signal = engine.compute(sentiment, s_tech=0.0)
        # Signal = 0.7*1.0 + 0.3*0.0 = 0.7
        assert abs(signal.signal_value - 0.7) < 0.01

    def test_signal_contains_metadata(self) -> None:
        """TradeSignal에 필요한 메타데이터가 포함되는지 확인한다."""
        engine = SignalEngine(alpha=0.7)
        sentiment = _make_sentiment(s_ai=0.5)
        signal = engine.compute(sentiment, s_tech=0.3)
        assert signal.alpha == 0.7
        assert signal.s_ai == 0.5
        assert signal.s_tech == 0.3
        assert signal.timestamp > 0
