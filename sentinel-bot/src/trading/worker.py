"""Trading Core 워커 — scored:texts 소비 → 시그널 산출 → 주문 실행.

프로세스 3 (agents.md §4):
  scored:texts → 시그널 계산 → 리스크 검증 → 주문 실행 → signals:trade 로깅
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import ClassVar

import redis.asyncio as aioredis
from loguru import logger

from src.strategy.indicator import compute_s_tech
from src.strategy.sentiment import ScoredText, compute_s_ai
import pandas as pd
from src.strategy.signal import Action, SignalEngine, TradeSignal
from src.trading.executor import OrderExecutor, OrderResult
from src.trading.risk import RiskManager

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_STREAM_IN: str = "scored:texts"
_STREAM_OUT: str = "signals:trade"
_HEALTH_CHANNEL: str = "system:health"
_CONSUMER_GROUP: str = "trading_core"
_CONSUMER_NAME: str = "trader_0"

_BATCH_SIZE: int = 10
_BATCH_TIMEOUT_SEC: float = 5.0
_LOOP_INTERVAL_SEC: float = 1.0
_OHLCV_LIMIT: int = 50            # 기술적 지표 계산용 캔들 수
_STOP_LOSS_PCT: float = 0.02      # 기본 손절 2%


class TradingWorker:
    """Trading Core 메인 워커.

    scored:texts에서 감성 스코어를 수집하고, 기술적 지표와
    융합하여 시그널을 산출한 뒤 주문을 실행한다.

    Args:
        redis: 공유 Redis 비동기 연결.
        executor: 주문 실행기.
        risk_manager: 리스크 관리 엔진.
        signal_engine: 시그널 산출 엔진.
        symbol: 거래 심볼.
    """

    VERSION: ClassVar[str] = "0.2.0"

    def __init__(
        self,
        redis: aioredis.Redis,
        executor: OrderExecutor,
        risk_manager: RiskManager,
        signal_engine: SignalEngine,
        symbol: str = "BTC/USDT",
    ) -> None:
        self._redis = redis
        self._executor = executor
        self._risk = risk_manager
        self._signal_engine = signal_engine
        self._symbol = symbol
        self._running: bool = False
        self._score_buffer: list[ScoredText] = []

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def run(self) -> None:
        """워커 메인 루프.

        절대 크래시하지 않는다 (agents.md §5.3).
        """
        self._running = True
        await self._ensure_consumer_group()
        await self._executor.connect()

        logger.info("Trading Worker started (symbol={})", self._symbol)

        while self._running:
            try:
                await self._tick()
            except Exception as exc:
                logger.error("Trading Worker error: {}", exc)
                await asyncio.sleep(_LOOP_INTERVAL_SEC)

    def stop(self) -> None:
        """워커를 안전하게 종료시킨다."""
        self._running = False
        logger.info("Trading Worker stop requested")

    async def shutdown(self) -> None:
        """워커를 종료하고 거래소 연결을 정리한다."""
        self.stop()
        await self._executor.disconnect()

    # ------------------------------------------------------------------
    # 메인 틱
    # ------------------------------------------------------------------
    async def _tick(self) -> None:
        """한 사이클: 스코어 수집 → 시그널 산출 → 매매 실행."""
        # 1) scored:texts에서 새 스코어 수집
        await self._consume_scores()

        # 2) 기술적 지표 조회
        ohlcv = await self._fetch_ohlcv()
        if ohlcv is None or len(ohlcv) < 30:
            await asyncio.sleep(_LOOP_INTERVAL_SEC)
            return

        closes = pd.Series([c[4] for c in ohlcv])
        highs = pd.Series([c[2] for c in ohlcv])
        lows = pd.Series([c[3] for c in ohlcv])
        volumes = pd.Series([c[5] for c in ohlcv])

        tech = compute_s_tech(closes, highs, lows, volumes)

        # 3) 감성 시그널 산출
        sentiment = compute_s_ai(self._score_buffer)

        # 4) 최종 시그널
        signal = self._signal_engine.compute(sentiment, tech.s_tech)

        # 5) 매매 실행
        if signal.action != Action.HOLD:
            await self._execute_signal(signal, tech.volume_zscore)

        # 헬스체크 발행
        await self._publish_health()
        await asyncio.sleep(_LOOP_INTERVAL_SEC)

    # ------------------------------------------------------------------
    # 스코어 수집
    # ------------------------------------------------------------------
    async def _consume_scores(self) -> None:
        """scored:texts에서 새 감성 스코어를 수집한다."""
        results = await self._redis.xreadgroup(
            groupname=_CONSUMER_GROUP,
            consumername=_CONSUMER_NAME,
            streams={_STREAM_IN: ">"},
            count=_BATCH_SIZE,
            block=int(_BATCH_TIMEOUT_SEC * 1000),
        )

        if not results:
            return

        for _stream, messages in results:
            for msg_id, fields in messages:
                decoded = {
                    k.decode() if isinstance(k, bytes) else k:
                    v.decode() if isinstance(v, bytes) else v
                    for k, v in fields.items()
                }
                score_item = ScoredText(
                    score=float(decoded.get("score", "0")),
                    confidence=float(decoded.get("confidence", "0")),
                    timestamp=time.time(),
                    asset=decoded.get("asset", "GENERAL"),
                    label=decoded.get("label", "neutral"),
                )
                self._score_buffer.append(score_item)

                await self._redis.xack(_STREAM_IN, _CONSUMER_GROUP, msg_id)

        # 버퍼를 최근 30분으로 유지
        self._trim_score_buffer()

    def _trim_score_buffer(self) -> None:
        """30분보다 오래된 스코어를 제거한다."""
        cutoff = time.time() - 1800.0
        self._score_buffer = [
            s for s in self._score_buffer if s.timestamp >= cutoff
        ]

    # ------------------------------------------------------------------
    # OHLCV 조회
    # ------------------------------------------------------------------
    async def _fetch_ohlcv(self) -> list[list[float]] | None:
        """거래소에서 OHLCV 캔들을 조회한다.

        Returns:
            OHLCV 리스트 또는 None.
        """
        try:
            if self._executor._exchange is None:
                return None
            ohlcv = await asyncio.wait_for(
                self._executor._exchange.fetch_ohlcv(
                    self._symbol,
                    timeframe="5m",
                    limit=_OHLCV_LIMIT,
                ),
                timeout=15,
            )
            return ohlcv
        except Exception as exc:
            logger.error("OHLCV fetch error: {}", exc)
            return None

    # ------------------------------------------------------------------
    # 매매 실행
    # ------------------------------------------------------------------
    async def _execute_signal(
        self,
        signal: object,
        volume_zscore: float,
    ) -> None:
        """시그널에 따라 주문을 실행한다.

        Args:
            signal: TradeSignal 객체.
            volume_zscore: 현재 거래량 z-score.
        """
        if not isinstance(signal, TradeSignal):
            return

        # 스프레드 조회
        spread_pct = await self._executor.get_spread_pct()

        # 리스크 체크
        can_trade, reason = self._risk.can_trade(volume_zscore, spread_pct)
        if not can_trade:
            logger.info("Trade blocked: {}", reason)
            await self._log_signal(signal, None, reason)
            return

        # 주문 유형 결정
        order_type = self._risk.decide_order_type(
            signal.signal_value,
            spread_pct,
        )

        # 포지션 사이징
        price = await self._executor.get_current_price()
        quantity = self._risk.compute_position_size(
            signal.signal_value,
            price,
            _STOP_LOSS_PCT,
        )

        if quantity <= 0:
            return

        # 주문 실행
        side = "buy" if signal.action == Action.BUY else "sell"
        result = await self._executor.execute_order(side, quantity, order_type)

        # 시그널 로그 발행
        await self._log_signal(signal, result, "executed")

    # ------------------------------------------------------------------
    # 시그널 로그 (signals:trade)
    # ------------------------------------------------------------------
    async def _log_signal(
        self,
        signal: object,
        result: OrderResult | None,
        status: str,
    ) -> None:
        """시그널과 주문 결과를 signals:trade에 기록한다.

        Args:
            signal: TradeSignal 객체.
            result: 주문 결과 (없으면 None).
            status: 상태 문자열.
        """
        if not isinstance(signal, TradeSignal):
            return

        payload: dict[str, str] = {
            "action": signal.action.value,
            "signal_value": f"{signal.signal_value:.4f}",
            "s_ai": f"{signal.s_ai:.4f}",
            "s_tech": f"{signal.s_tech:.4f}",
            "status": status,
            "order_id": result.order_id if result else "",
            "timestamp": f"{signal.timestamp:.0f}",
        }
        await self._redis.xadd(_STREAM_OUT, payload)

    # ------------------------------------------------------------------
    # 헬스체크 발행
    # ------------------------------------------------------------------
    async def _publish_health(self) -> None:
        """system:health 채널에 상태를 발행한다."""
        msg = json.dumps({
            "worker": "trading_core",
            "status": "running",
            "buffer_size": len(self._score_buffer),
            "timestamp": time.time(),
        })
        await self._redis.publish(_HEALTH_CHANNEL, msg)

    # ------------------------------------------------------------------
    # Consumer Group 초기화
    # ------------------------------------------------------------------
    async def _ensure_consumer_group(self) -> None:
        """Redis consumer group을 생성한다."""
        try:
            await self._redis.xgroup_create(
                _STREAM_IN,
                _CONSUMER_GROUP,
                id="0",
                mkstream=True,
            )
        except aioredis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
