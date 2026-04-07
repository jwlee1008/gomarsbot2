"""리스크 관리 엔진 경계값 테스트 — src/trading/risk.py."""

from __future__ import annotations

import time

from src.trading.risk import OrderType, RiskManager


class TestRiskManagerCanTrade:
    """can_trade 메서드 테스트."""

    def test_normal_conditions_allow_trade(self) -> None:
        """정상 조건에서 매매가 허용된다."""
        rm = RiskManager(total_capital=10_000.0)
        allowed, reason = rm.can_trade(volume_zscore=0.5, spread_pct=0.001)
        assert allowed
        assert reason == "ok"

    def test_kill_switch_blocks_trade(self) -> None:
        """킬 스위치 활성화 시 매매가 차단된다."""
        rm = RiskManager(total_capital=10_000.0)
        rm.activate_kill_switch()
        allowed, reason = rm.can_trade(volume_zscore=0.5, spread_pct=0.001)
        assert not allowed
        assert "kill switch" in reason

    def test_kill_switch_deactivation(self) -> None:
        """킬 스위치 해제 후 매매가 다시 허용된다."""
        rm = RiskManager(total_capital=10_000.0)
        rm.activate_kill_switch()
        rm.deactivate_kill_switch()
        allowed, _ = rm.can_trade(volume_zscore=0.5, spread_pct=0.001)
        assert allowed

    def test_low_volume_blocks_trade(self) -> None:
        """거래량 z-score < -1.5이면 매매가 차단된다."""
        rm = RiskManager(total_capital=10_000.0)
        allowed, reason = rm.can_trade(volume_zscore=-2.0, spread_pct=0.001)
        assert not allowed
        assert "volume" in reason.lower()

    def test_daily_loss_limit(self) -> None:
        """일일 5% 손실 초과 시 매매가 차단된다."""
        rm = RiskManager(total_capital=10_000.0)
        # 500달러 이상 손실 기록
        rm.record_trade_result(-300.0)
        rm.record_trade_result(-250.0)
        allowed, reason = rm.can_trade(volume_zscore=0.5, spread_pct=0.001)
        assert not allowed
        assert "daily loss" in reason.lower()


class TestConsecutiveLossPause:
    """연속 손실 트레이딩 정지 테스트."""

    def test_3_losses_triggers_30min_pause(self) -> None:
        """3연속 손실 시 30분 일시정지된다."""
        rm = RiskManager(total_capital=10_000.0)
        for _ in range(3):
            rm.record_trade_result(-10.0)
        allowed, reason = rm.can_trade(volume_zscore=0.5, spread_pct=0.001)
        assert not allowed
        assert "paused" in reason.lower()

    def test_win_resets_streak(self) -> None:
        """수익 매매가 연속 손실 카운터를 초기화한다."""
        rm = RiskManager(total_capital=10_000.0)
        rm.record_trade_result(-10.0)
        rm.record_trade_result(-10.0)
        rm.record_trade_result(50.0)  # 수익 → 리셋
        rm.record_trade_result(-10.0)
        # 연속 손실 1회이므로 정지 아님
        allowed, _ = rm.can_trade(volume_zscore=0.5, spread_pct=0.001)
        assert allowed


class TestOrderTypeDecision:
    """주문 유형 결정 테스트."""

    def test_strong_signal_uses_market(self) -> None:
        """|Signal| >= 0.5이면 Market Order."""
        rm = RiskManager(total_capital=10_000.0)
        ot = rm.decide_order_type(signal_strength=0.6, spread_pct=0.001)
        assert ot == OrderType.MARKET

    def test_weak_signal_uses_limit(self) -> None:
        """|Signal| < 0.5이면 Limit Order."""
        rm = RiskManager(total_capital=10_000.0)
        ot = rm.decide_order_type(signal_strength=0.3, spread_pct=0.001)
        assert ot == OrderType.LIMIT

    def test_high_spread_forces_limit(self) -> None:
        """스프레드 > 0.3%이면 강제 Limit Order."""
        rm = RiskManager(total_capital=10_000.0)
        ot = rm.decide_order_type(signal_strength=0.9, spread_pct=0.005)
        assert ot == OrderType.LIMIT


class TestPositionSizing:
    """포지션 사이징 테스트."""

    def test_basic_position_size(self) -> None:
        """기본 사이징이 자본의 2% 리스크를 초과하지 않는다."""
        rm = RiskManager(total_capital=10_000.0)
        qty = rm.compute_position_size(
            signal_strength=0.3,
            entry_price=50_000.0,
            stop_loss_pct=0.02,
        )
        # risk = 10000 * 0.02 = 200, lev=1x, position_value = 200/0.02 = 10000
        # qty = 10000 / 50000 = 0.2
        assert abs(qty - 0.2) < 0.001

    def test_zero_entry_price(self) -> None:
        """진입가가 0이면 수량 0을 반환한다."""
        rm = RiskManager(total_capital=10_000.0)
        qty = rm.compute_position_size(
            signal_strength=0.5,
            entry_price=0.0,
            stop_loss_pct=0.02,
        )
        assert qty == 0.0

    def test_zero_stop_loss(self) -> None:
        """손절 비율이 0이면 수량 0을 반환한다."""
        rm = RiskManager(total_capital=10_000.0)
        qty = rm.compute_position_size(
            signal_strength=0.5,
            entry_price=50_000.0,
            stop_loss_pct=0.0,
        )
        assert qty == 0.0
