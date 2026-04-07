"""기술적 지표 단위 테스트 — src/strategy/indicator.py."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.strategy.indicator import (
    compute_bb_position,
    compute_rsi,
    compute_s_tech,
    compute_volume_zscore,
)


def _make_trending_up(n: int = 50) -> pd.Series:
    """상승 추세 종가 시계열을 생성한다."""
    return pd.Series(np.linspace(100.0, 150.0, n))


def _make_trending_down(n: int = 50) -> pd.Series:
    """하락 추세 종가 시계열을 생성한다."""
    return pd.Series(np.linspace(150.0, 100.0, n))


def _make_flat(n: int = 50, value: float = 100.0) -> pd.Series:
    """횡보 시계열을 생성한다."""
    return pd.Series([value] * n)


class TestComputeRsi:
    """RSI 정규화 테스트."""

    def test_uptrend_positive_rsi(self) -> None:
        """상승 추세에서 RSI_norm > 0이다."""
        closes = _make_trending_up()
        rsi = compute_rsi(closes)
        assert rsi > 0

    def test_downtrend_negative_rsi(self) -> None:
        """하락 추세에서 RSI_norm < 0이다."""
        closes = _make_trending_down()
        rsi = compute_rsi(closes)
        assert rsi < 0

    def test_insufficient_data(self) -> None:
        """데이터 부족 시 0.0을 반환한다."""
        closes = pd.Series([100.0, 101.0])
        rsi = compute_rsi(closes)
        assert rsi == 0.0

    def test_rsi_bounded(self) -> None:
        """RSI_norm이 [-1, +1] 범위인지 확인한다."""
        closes = _make_trending_up(100)
        rsi = compute_rsi(closes)
        assert -1.0 <= rsi <= 1.0


class TestComputeBbPosition:
    """볼린저 밴드 위치 테스트."""

    def test_flat_market_near_zero(self) -> None:
        """횡보 시장에서 BB_position ≈ 0이다."""
        # 약간의 노이즈를 추가해야 std > 0
        np.random.seed(42)
        closes = pd.Series(100.0 + np.random.normal(0, 0.01, 50))
        bb = compute_bb_position(closes)
        assert abs(bb) < 2.0

    def test_insufficient_data(self) -> None:
        """데이터 부족 시 0.0을 반환한다."""
        closes = pd.Series([100.0] * 5)
        bb = compute_bb_position(closes)
        assert bb == 0.0


class TestComputeVolumeZscore:
    """거래량 z-score 테스트."""

    def test_normal_volume_near_zero(self) -> None:
        """일정한 거래량에서 z-score ≈ 0이다."""
        volumes = pd.Series([1000.0] * 30)
        z = compute_volume_zscore(volumes)
        # 일정하면 std=0 → 0.0 반환
        assert z == 0.0

    def test_spike_volume_positive(self) -> None:
        """거래량 급증 시 z-score > 0이다."""
        vols = [1000.0] * 29 + [5000.0]
        volumes = pd.Series(vols)
        z = compute_volume_zscore(volumes)
        assert z > 0

    def test_insufficient_data(self) -> None:
        """데이터 부족 시 0.0을 반환한다."""
        volumes = pd.Series([1000.0] * 5)
        z = compute_volume_zscore(volumes)
        assert z == 0.0


class TestComputeStech:
    """S_tech 복합 스코어 통합 테스트."""

    def test_returns_tech_indicators(self) -> None:
        """TechIndicators 객체가 올바르게 반환된다."""
        np.random.seed(42)
        n = 50
        closes = pd.Series(np.linspace(100, 120, n) + np.random.normal(0, 1, n))
        highs = closes + 2.0
        lows = closes - 2.0
        volumes = pd.Series([1000.0] * n)

        result = compute_s_tech(closes, highs, lows, volumes)
        assert hasattr(result, "s_tech")
        assert hasattr(result, "rsi_norm")
        assert hasattr(result, "macd_signal")
        assert hasattr(result, "bb_position")
        assert hasattr(result, "volume_zscore")
