"""S_ai 시간 가중 감성 이동평균 테스트 — src/strategy/sentiment.py."""

from __future__ import annotations

import time

from src.strategy.sentiment import ScoredText, compute_s_ai


def _make_score(
    score: float,
    confidence: float,
    age_sec: float = 0.0,
    now: float | None = None,
) -> ScoredText:
    """테스트용 ScoredText를 생성한다."""
    ts = (now or time.time()) - age_sec
    return ScoredText(
        score=score,
        confidence=confidence,
        timestamp=ts,
        asset="BTC",
        label="bullish" if score > 0 else "bearish",
    )


class TestComputeSai:
    """compute_s_ai 함수 테스트."""

    def test_insufficient_samples(self) -> None:
        """5건 미만이면 is_valid=False를 반환한다."""
        now = time.time()
        scores = [_make_score(0.5, 0.8, now=now) for _ in range(3)]
        result = compute_s_ai(scores, now=now)
        assert not result.is_valid
        assert result.sample_count == 3

    def test_minimum_valid_samples(self) -> None:
        """정확히 5건이면 유효하다."""
        now = time.time()
        scores = [_make_score(0.5, 0.8, now=now) for _ in range(5)]
        result = compute_s_ai(scores, now=now)
        assert result.is_valid
        assert result.sample_count == 5

    def test_low_confidence_invalid(self) -> None:
        """평균 confidence < 0.3이면 is_valid=False를 반환한다."""
        now = time.time()
        scores = [_make_score(0.5, 0.1, now=now) for _ in range(10)]
        result = compute_s_ai(scores, now=now)
        assert not result.is_valid

    def test_all_bullish_positive_s_ai(self) -> None:
        """전부 강세면 S_ai > 0이다."""
        now = time.time()
        scores = [_make_score(0.8, 0.9, now=now) for _ in range(10)]
        result = compute_s_ai(scores, now=now)
        assert result.s_ai > 0

    def test_all_bearish_negative_s_ai(self) -> None:
        """전부 약세면 S_ai < 0이다."""
        now = time.time()
        scores = [_make_score(-0.7, 0.9, now=now) for _ in range(10)]
        result = compute_s_ai(scores, now=now)
        assert result.s_ai < 0

    def test_old_data_filtered_out(self) -> None:
        """30분 이전 데이터는 윈도우에서 제외된다."""
        now = time.time()
        # 31분 전 데이터만 있음
        scores = [_make_score(0.5, 0.9, age_sec=1860, now=now) for _ in range(10)]
        result = compute_s_ai(scores, now=now)
        assert result.sample_count == 0
        assert not result.is_valid

    def test_recent_data_weighted_more(self) -> None:
        """최근 데이터가 오래된 데이터보다 가중치가 높다."""
        now = time.time()
        # 최근 강세 5건 + 오래된 약세 5건
        recent_bull = [_make_score(0.8, 0.9, age_sec=10, now=now) for _ in range(5)]
        old_bear = [_make_score(-0.8, 0.9, age_sec=1500, now=now) for _ in range(5)]
        result = compute_s_ai(recent_bull + old_bear, now=now)
        # 최근 강세가 더 강하게 반영되므로 S_ai > 0
        assert result.s_ai > 0

    def test_empty_input(self) -> None:
        """빈 리스트면 is_valid=False를 반환한다."""
        result = compute_s_ai([])
        assert not result.is_valid
        assert result.sample_count == 0
