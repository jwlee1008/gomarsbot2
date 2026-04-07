"""리스크 관리 모듈 — docs/05-RISK-MANAGEMENT.md 전체 구현.

포지션 사이징, 일일 손실 한도, 연속 손실 정지, 유동성 필터,
킬 스위치 상태를 관리한다.
"""

from __future__ import annotations

import datetime
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar

from loguru import logger

# ---------------------------------------------------------------------------
# 상수 (docs/05 각 섹션)
# ---------------------------------------------------------------------------
# §1 포지션당 최대 리스크
_MAX_RISK_PER_TRADE: float = 0.02    # 총 자본의 2%
_MAX_LEVERAGE: int = 3
_DEFAULT_LEVERAGE: int = 1

# §2 일일 최대 손실 한도
_DAILY_LOSS_LIMIT: float = 0.05      # 자본 대비 5%

# §3 연속 손실 트레이딩 정지
_STREAK_PAUSE_30M: int = 3
_STREAK_PAUSE_2H: int = 5
_STREAK_PAUSE_DAY: int = 7
_PAUSE_30M_SEC: float = 30.0 * 60.0
_PAUSE_2H_SEC: float = 2.0 * 3600.0
_PAUSE_DAY_SEC: float = 24.0 * 3600.0

# §6 유동성 필터
_VOL_ZSCORE_BLOCK: float = -1.5
_SPREAD_LIMIT_ONLY: float = 0.003    # 0.3%

# §7 주문 유형 기준
_SIGNAL_MARKET_THRESHOLD: float = 0.5


class OrderType(Enum):
    """주문 유형."""

    MARKET = "market"
    LIMIT = "limit"


@dataclass
class RiskState:
    """현재 리스크 상태를 추적하는 가변 객체."""

    daily_pnl: float = 0.0
    consecutive_losses: int = 0
    trade_count_today: int = 0
    paused_until: float = 0.0
    kill_switch_active: bool = False
    last_reset_day: int = 0  # UTC 일자


class RiskManager:
    """리스크 관리 엔진.

    Args:
        total_capital: 총 운용 자본(USD).
    """

    MAX_RISK: ClassVar[float] = _MAX_RISK_PER_TRADE

    def __init__(self, total_capital: float) -> None:
        self._capital = total_capital
        self._state = RiskState()

    # ------------------------------------------------------------------
    # 매매 허용 여부 확인
    # ------------------------------------------------------------------
    def can_trade(
        self,
        volume_zscore: float,
        spread_pct: float,
    ) -> tuple[bool, str]:
        """현재 리스크 상태에서 매매가 가능한지 판단한다.

        Args:
            volume_zscore: 현재 거래량 z-score.
            spread_pct: 현재 스프레드 비율.

        Returns:
            (허용 여부, 사유 문자열) 튜플.
        """
        self._maybe_reset_daily()
        now = time.time()

        # 킬 스위치 (docs/05 §8)
        if self._state.kill_switch_active:
            return False, "kill switch active"

        # 일시정지 확인 (docs/05 §3)
        if now < self._state.paused_until:
            remaining = int(self._state.paused_until - now)
            return False, f"paused for {remaining}s (consecutive losses)"

        # 일일 손실 한도 (docs/05 §2)
        if self._daily_loss_exceeded():
            return False, "daily loss limit reached"

        # 유동성 필터 (docs/05 §6)
        if volume_zscore < _VOL_ZSCORE_BLOCK:
            return False, f"low volume (zscore={volume_zscore:.2f})"

        return True, "ok"

    # ------------------------------------------------------------------
    # 주문 유형 결정 (docs/05 §7)
    # ------------------------------------------------------------------
    def decide_order_type(
        self,
        signal_strength: float,
        spread_pct: float,
    ) -> OrderType:
        """시그널 강도와 스프레드를 기반으로 주문 유형을 결정한다.

        Args:
            signal_strength: |Signal| 값.
            spread_pct: 현재 스프레드 비율.

        Returns:
            MARKET 또는 LIMIT.
        """
        # 스프레드 > 0.3% → Limit만 허용
        if spread_pct > _SPREAD_LIMIT_ONLY:
            return OrderType.LIMIT

        if abs(signal_strength) >= _SIGNAL_MARKET_THRESHOLD:
            return OrderType.MARKET
        return OrderType.LIMIT

    # ------------------------------------------------------------------
    # 포지션 사이징 (docs/05 §1)
    # ------------------------------------------------------------------
    def compute_position_size(
        self,
        signal_strength: float,
        entry_price: float,
        stop_loss_pct: float,
    ) -> float:
        """자본의 2% 리스크 기반 포지션 크기를 계산한다.

        Args:
            signal_strength: |Signal| 값 (레버리지 결정에 사용).
            entry_price: 진입 예상 가격.
            stop_loss_pct: 손절 비율 (예: 0.02 = 2%).

        Returns:
            포지션 크기 (수량, 예: 0.05 BTC).
        """
        if entry_price <= 0 or stop_loss_pct <= 0:
            return 0.0

        risk_amount = self._capital * _MAX_RISK_PER_TRADE
        leverage = self._compute_leverage(signal_strength)
        position_value = risk_amount * leverage / stop_loss_pct
        quantity = position_value / entry_price

        logger.debug(
            "Position size: {:.6f} (risk=${:.2f}, lev={}x, sl={:.2%})",
            quantity,
            risk_amount,
            leverage,
            stop_loss_pct,
        )
        return quantity

    # ------------------------------------------------------------------
    # 손익 기록
    # ------------------------------------------------------------------
    def record_trade_result(self, pnl: float) -> None:
        """매매 결과를 기록하고 연속 손실 로직을 업데이트한다.

        Args:
            pnl: 손익 금액 (음수=손실).
        """
        self._state.daily_pnl += pnl
        self._state.trade_count_today += 1

        if pnl < 0:
            self._state.consecutive_losses += 1
            self._apply_streak_pause()
        else:
            self._state.consecutive_losses = 0

        logger.info(
            "Trade result: pnl={:.2f}, daily_pnl={:.2f}, streak={}",
            pnl,
            self._state.daily_pnl,
            self._state.consecutive_losses,
        )

    # ------------------------------------------------------------------
    # 킬 스위치 (docs/05 §8)
    # ------------------------------------------------------------------
    def activate_kill_switch(self) -> None:
        """킬 스위치를 활성화한다."""
        self._state.kill_switch_active = True
        logger.warning("Kill switch ACTIVATED — all trading halted")

    def deactivate_kill_switch(self) -> None:
        """킬 스위치를 해제한다."""
        self._state.kill_switch_active = False
        logger.info("Kill switch deactivated — trading resumed")

    @property
    def is_kill_switch_active(self) -> bool:
        """킬 스위치 상태를 반환한다."""
        return self._state.kill_switch_active

    # ------------------------------------------------------------------
    # 내부 메서드
    # ------------------------------------------------------------------
    def _daily_loss_exceeded(self) -> bool:
        """일일 손실 한도를 초과했는지 확인한다."""
        limit = self._capital * _DAILY_LOSS_LIMIT
        return self._state.daily_pnl < -limit

    def _apply_streak_pause(self) -> None:
        """연속 손실 횟수에 따라 트레이딩을 일시정지한다."""
        now = time.time()
        streak = self._state.consecutive_losses

        if streak >= _STREAK_PAUSE_DAY:
            self._state.paused_until = now + _PAUSE_DAY_SEC
            logger.warning("7+ consecutive losses → paused for 24h")
        elif streak >= _STREAK_PAUSE_2H:
            self._state.paused_until = now + _PAUSE_2H_SEC
            logger.warning("5+ consecutive losses → paused for 2h")
        elif streak >= _STREAK_PAUSE_30M:
            self._state.paused_until = now + _PAUSE_30M_SEC
            logger.warning("3+ consecutive losses → paused for 30min")

    @staticmethod
    def _compute_leverage(signal_strength: float) -> int:
        """시그널 강도에 비례하는 레버리지를 결정한다.

        Args:
            signal_strength: |Signal| 값.

        Returns:
            1x ~ 3x 레버리지.
        """
        strength = abs(signal_strength)
        if strength >= 0.7:
            return _MAX_LEVERAGE
        if strength >= 0.5:
            return 2
        return _DEFAULT_LEVERAGE

    def _maybe_reset_daily(self) -> None:
        """UTC 자정 기준으로 일일 카운터를 리셋한다."""
        today = datetime.datetime.now(datetime.timezone.utc).toordinal()
        if today != self._state.last_reset_day:
            self._state.daily_pnl = 0.0
            self._state.trade_count_today = 0
            self._state.last_reset_day = today
            logger.info("Daily risk counters reset (UTC midnight)")
