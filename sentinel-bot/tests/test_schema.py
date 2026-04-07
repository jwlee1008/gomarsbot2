"""감성 분석 스키마 테스트 — src/ai/schema.py SentimentResult."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.ai.schema import SentimentResult, clamp_confidence, clamp_score


class TestSentimentResult:
    """SentimentResult Pydantic 모델 테스트."""

    def test_valid_bullish(self) -> None:
        """유효한 bullish 결과를 파싱한다."""
        result = SentimentResult(
            score=0.7,
            confidence=0.9,
            label="bullish",
            asset="BTC",
            reason="ETF approval imminent",
        )
        assert result.score == 0.7
        assert result.label == "bullish"

    def test_valid_bearish(self) -> None:
        """유효한 bearish 결과를 파싱한다."""
        result = SentimentResult(
            score=-0.8,
            confidence=0.85,
            label="bearish",
            asset="ETH",
            reason="major hack reported",
        )
        assert result.score == -0.8
        assert result.label == "bearish"

    def test_valid_neutral(self) -> None:
        """유효한 neutral 결과를 파싱한다."""
        result = SentimentResult(
            score=0.0,
            confidence=0.1,
            label="neutral",
            asset="GENERAL",
            reason="irrelevant content",
        )
        assert result.label == "neutral"

    def test_invalid_label_rejected(self) -> None:
        """허용되지 않는 label은 ValidationError를 발생시킨다."""
        with pytest.raises(ValidationError):
            SentimentResult(
                score=0.5,
                confidence=0.5,
                label="very_bullish",
                asset="BTC",
                reason="test",
            )

    def test_score_out_of_range(self) -> None:
        """score가 [-1, 1] 범위를 벗어나면 ValidationError를 발생시킨다."""
        with pytest.raises(ValidationError):
            SentimentResult(
                score=1.5,
                confidence=0.5,
                label="bullish",
                asset="BTC",
                reason="test",
            )

    def test_confidence_out_of_range(self) -> None:
        """confidence가 [0, 1] 범위를 벗어나면 ValidationError를 발생시킨다."""
        with pytest.raises(ValidationError):
            SentimentResult(
                score=0.5,
                confidence=-0.1,
                label="bullish",
                asset="BTC",
                reason="test",
            )

    def test_reason_truncation(self) -> None:
        """reason이 12단어 초과 시 8단어로 트렁케이션된다."""
        long_reason = "one two three four five six seven eight nine ten eleven twelve thirteen"
        result = SentimentResult(
            score=0.5,
            confidence=0.5,
            label="bullish",
            asset="BTC",
            reason=long_reason,
        )
        assert len(result.reason.split()) == 8


class TestClampFunctions:
    """clamp 유틸 함수 테스트."""

    def test_clamp_score_high(self) -> None:
        assert clamp_score(1.5) == 1.0

    def test_clamp_score_low(self) -> None:
        assert clamp_score(-2.0) == -1.0

    def test_clamp_score_normal(self) -> None:
        assert clamp_score(0.5) == 0.5

    def test_clamp_confidence_high(self) -> None:
        assert clamp_confidence(1.5) == 1.0

    def test_clamp_confidence_low(self) -> None:
        assert clamp_confidence(-0.3) == 0.0
