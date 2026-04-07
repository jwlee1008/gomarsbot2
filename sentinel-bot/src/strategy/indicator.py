"""기술적 지표 복합 스코어(S_tech) 계산 — docs/02-TRADING-STRATEGY.md §3.

S_tech = 0.30×RSI_norm + 0.30×MACD_signal + 0.20×BB_position + 0.20×Volume_zscore

모든 지표는 [-1, +1] 범위로 정규화된다 (Volume_zscore는 예외적으로 unbounded).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from loguru import logger

# ---------------------------------------------------------------------------
# 가중치 상수 (docs/02 §3)
# ---------------------------------------------------------------------------
_W_RSI: float = 0.30
_W_MACD: float = 0.30
_W_BB: float = 0.20
_W_VOL: float = 0.20

# 지표 파라미터
_RSI_PERIOD: int = 14
_MACD_FAST: int = 12
_MACD_SLOW: int = 26
_MACD_SIGNAL: int = 9
_BB_PERIOD: int = 20
_BB_STD: float = 2.0
_VOL_MA_PERIOD: int = 20
_ATR_PERIOD: int = 14


@dataclass(frozen=True, slots=True)
class TechIndicators:
    """계산된 기술적 지표 값들."""

    rsi_norm: float
    macd_signal: float
    bb_position: float
    volume_zscore: float
    s_tech: float


def compute_rsi(closes: pd.Series, period: int = _RSI_PERIOD) -> float:
    """RSI를 계산하고 [-1, +1]로 정규화한다.

    Args:
        closes: 종가 시계열.
        period: RSI 기간.

    Returns:
        정규화된 RSI 값. 데이터 부족 시 0.0.
    """
    if len(closes) < period + 1:
        return 0.0

    delta = closes.diff()
    gain = delta.where(delta > 0, 0.0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(period).mean()

    last_gain = gain.iloc[-1]
    last_loss = loss.iloc[-1]

    if last_loss == 0:
        rsi = 100.0
    else:
        rs = last_gain / last_loss
        rsi = 100.0 - (100.0 / (1.0 + rs))

    # 정규화: (RSI - 50) / 50 → [-1, +1]
    return (rsi - 50.0) / 50.0


def compute_macd_signal(
    closes: pd.Series,
    highs: pd.Series,
    lows: pd.Series,
) -> float:
    """MACD 히스토그램을 ATR로 정규화한다.

    Args:
        closes: 종가 시계열.
        highs: 고가 시계열.
        lows: 저가 시계열.

    Returns:
        tanh(MACD_histogram / ATR). 데이터 부족 시 0.0.
    """
    min_len = _MACD_SLOW + _MACD_SIGNAL
    if len(closes) < min_len:
        return 0.0

    ema_fast = closes.ewm(span=_MACD_FAST, adjust=False).mean()
    ema_slow = closes.ewm(span=_MACD_SLOW, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=_MACD_SIGNAL, adjust=False).mean()
    histogram = macd_line.iloc[-1] - signal_line.iloc[-1]

    atr = _compute_atr(highs, lows, closes)
    if atr <= 0:
        return 0.0

    return math.tanh(histogram / atr)


def compute_bb_position(
    closes: pd.Series,
) -> float:
    """현재가의 볼린저 밴드 내 상대 위치를 계산한다.

    Args:
        closes: 종가 시계열.

    Returns:
        (price - BB_mid) / (BB_upper - BB_mid). 데이터 부족 시 0.0.
    """
    if len(closes) < _BB_PERIOD:
        return 0.0

    bb_mid = closes.rolling(_BB_PERIOD).mean().iloc[-1]
    bb_std = closes.rolling(_BB_PERIOD).std().iloc[-1]

    if bb_std <= 0:
        return 0.0

    bb_upper = bb_mid + _BB_STD * bb_std
    band_width = bb_upper - bb_mid

    if band_width <= 0:
        return 0.0

    price = closes.iloc[-1]
    return (price - bb_mid) / band_width


def compute_volume_zscore(volumes: pd.Series) -> float:
    """거래량 z-score를 계산한다.

    Args:
        volumes: 거래량 시계열.

    Returns:
        (vol - vol_ma) / vol_std. 데이터 부족 시 0.0.
    """
    if len(volumes) < _VOL_MA_PERIOD:
        return 0.0

    vol_ma = volumes.rolling(_VOL_MA_PERIOD).mean().iloc[-1]
    vol_std = volumes.rolling(_VOL_MA_PERIOD).std().iloc[-1]

    if vol_std <= 0:
        return 0.0

    return (volumes.iloc[-1] - vol_ma) / vol_std


def compute_s_tech(
    closes: pd.Series,
    highs: pd.Series,
    lows: pd.Series,
    volumes: pd.Series,
) -> TechIndicators:
    """기술적 지표 복합 스코어(S_tech)를 계산한다.

    Args:
        closes: 종가 시계열.
        highs: 고가 시계열.
        lows: 저가 시계열.
        volumes: 거래량 시계열.

    Returns:
        개별 지표 값과 합산 S_tech가 포함된 TechIndicators.
    """
    rsi_norm = compute_rsi(closes)
    macd_sig = compute_macd_signal(closes, highs, lows)
    bb_pos = compute_bb_position(closes)
    vol_z = compute_volume_zscore(volumes)

    s_tech = (
        _W_RSI * rsi_norm
        + _W_MACD * macd_sig
        + _W_BB * bb_pos
        + _W_VOL * vol_z
    )

    logger.debug(
        "S_tech={:.4f} (RSI={:.3f} MACD={:.3f} BB={:.3f} Vol={:.3f})",
        s_tech,
        rsi_norm,
        macd_sig,
        bb_pos,
        vol_z,
    )

    return TechIndicators(
        rsi_norm=rsi_norm,
        macd_signal=macd_sig,
        bb_position=bb_pos,
        volume_zscore=vol_z,
        s_tech=s_tech,
    )


# ---------------------------------------------------------------------------
# 내부 헬퍼
# ---------------------------------------------------------------------------
def _compute_atr(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    period: int = _ATR_PERIOD,
) -> float:
    """Average True Range를 계산한다.

    Args:
        highs: 고가 시계열.
        lows: 저가 시계열.
        closes: 종가 시계열.
        period: ATR 기간.

    Returns:
        ATR 값. 데이터 부족 시 0.0.
    """
    if len(closes) < period + 1:
        return 0.0

    prev_close = closes.shift(1)
    tr = pd.concat(
        [
            highs - lows,
            (highs - prev_close).abs(),
            (lows - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = tr.rolling(period).mean().iloc[-1]
    return float(atr) if not np.isnan(atr) else 0.0
