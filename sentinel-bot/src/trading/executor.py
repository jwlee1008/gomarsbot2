"""주문 실행기 — ccxt Binance 비동기 주문.

agents.md §5.3 에러 처리: Rate Limit 존중, 지수 백오프.
docs/05 §7 주문 유형: Market / Limit (시장가 대비 ±0.1%).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import ClassVar

import ccxt.async_support as ccxt_async
from loguru import logger

from src.trading.risk import OrderType

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_LIMIT_OFFSET_PCT: float = 0.001   # ±0.1% (docs/05 §7)
_MAX_RETRIES: int = 3
_BASE_DELAY_SEC: float = 1.0
_ORDER_TIMEOUT_SEC: int = 15


@dataclass(frozen=True, slots=True)
class OrderResult:
    """주문 실행 결과."""

    order_id: str
    symbol: str
    side: str         # "buy" | "sell"
    order_type: str   # "market" | "limit"
    quantity: float
    price: float | None
    filled: float
    status: str       # "open" | "closed" | "canceled"


class OrderExecutor:
    """Binance ccxt 비동기 주문 실행기.

    Args:
        api_key: Binance API Key.
        api_secret: Binance API Secret.
        testnet: True면 테스트넷 사용.
        symbol: 기본 거래 심볼 (예: "BTC/USDT").
    """

    DEFAULT_SYMBOL: ClassVar[str] = "BTC/USDT"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        testnet: bool = True,
        symbol: str = DEFAULT_SYMBOL,
    ) -> None:
        self._symbol = symbol
        self._exchange: ccxt_async.binance | None = None
        self._api_key = api_key
        self._api_secret = api_secret
        self._testnet = testnet

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """거래소 연결을 초기화한다."""
        options: dict[str, object] = {}
        if self._testnet:
            options["defaultType"] = "spot"

        self._exchange = ccxt_async.binance(
            {
                "apiKey": self._api_key,
                "secret": self._api_secret,
                "enableRateLimit": True,
                "options": options,
            },
        )

        if self._testnet:
            self._exchange.set_sandbox_mode(True)

        await self._exchange.load_markets()
        logger.info(
            "Exchange connected (testnet={}, symbol={})",
            self._testnet,
            self._symbol,
        )

    async def disconnect(self) -> None:
        """거래소 연결을 종료한다."""
        if self._exchange:
            await self._exchange.close()
            self._exchange = None

    # ------------------------------------------------------------------
    # 주문 실행
    # ------------------------------------------------------------------
    async def execute_order(
        self,
        side: str,
        quantity: float,
        order_type: OrderType,
    ) -> OrderResult | None:
        """주문을 실행한다 (재시도 포함).

        Args:
            side: "buy" 또는 "sell".
            quantity: 주문 수량.
            order_type: MARKET 또는 LIMIT.

        Returns:
            OrderResult 또는 None (실패 시).
        """
        for attempt in range(_MAX_RETRIES):
            try:
                result = await self._place_order(side, quantity, order_type)
                return result
            except ccxt_async.RateLimitExceeded as exc:
                delay = _BASE_DELAY_SEC * (2 ** attempt)
                logger.warning(
                    "Rate limit hit (attempt {}/{}), waiting {:.1f}s",
                    attempt + 1,
                    _MAX_RETRIES,
                    delay,
                )
                await asyncio.sleep(delay)
            except ccxt_async.NetworkError as exc:
                delay = _BASE_DELAY_SEC * (2 ** attempt)
                logger.error(
                    "Network error (attempt {}/{}): {}",
                    attempt + 1,
                    _MAX_RETRIES,
                    exc,
                )
                await asyncio.sleep(delay)
            except ccxt_async.ExchangeError as exc:
                logger.error("Exchange error (non-retryable): {}", exc)
                return None

        logger.error("Order failed after {} retries", _MAX_RETRIES)
        return None

    async def _place_order(
        self,
        side: str,
        quantity: float,
        order_type: OrderType,
    ) -> OrderResult:
        """단일 주문을 거래소에 전송한다.

        Args:
            side: "buy" 또는 "sell".
            quantity: 주문 수량.
            order_type: MARKET 또는 LIMIT.

        Returns:
            OrderResult.
        """
        if self._exchange is None:
            raise RuntimeError("Exchange not connected")

        if order_type == OrderType.MARKET:
            raw = await asyncio.wait_for(
                self._exchange.create_order(
                    symbol=self._symbol,
                    type="market",
                    side=side,
                    amount=quantity,
                ),
                timeout=_ORDER_TIMEOUT_SEC,
            )
        else:
            price = await self._compute_limit_price(side)
            raw = await asyncio.wait_for(
                self._exchange.create_order(
                    symbol=self._symbol,
                    type="limit",
                    side=side,
                    amount=quantity,
                    price=price,
                ),
                timeout=_ORDER_TIMEOUT_SEC,
            )

        result = self._parse_order(raw)
        logger.info(
            "Order placed: id={} {} {} {:.6f} @ {}",
            result.order_id,
            result.side,
            result.order_type,
            result.quantity,
            result.price or "market",
        )
        return result

    # ------------------------------------------------------------------
    # 포지션 조회
    # ------------------------------------------------------------------
    async def get_current_price(self) -> float:
        """현재 시장 가격을 조회한다.

        Returns:
            최종 거래 가격.
        """
        if self._exchange is None:
            raise RuntimeError("Exchange not connected")

        ticker = await asyncio.wait_for(
            self._exchange.fetch_ticker(self._symbol),
            timeout=_ORDER_TIMEOUT_SEC,
        )
        return float(ticker.get("last", 0.0))

    async def get_spread_pct(self) -> float:
        """현재 스프레드 비율을 조회한다.

        Returns:
            (ask - bid) / mid 비율.
        """
        if self._exchange is None:
            raise RuntimeError("Exchange not connected")

        book = await asyncio.wait_for(
            self._exchange.fetch_order_book(self._symbol, limit=1),
            timeout=_ORDER_TIMEOUT_SEC,
        )

        best_bid = book["bids"][0][0] if book["bids"] else 0.0
        best_ask = book["asks"][0][0] if book["asks"] else 0.0

        if best_bid <= 0 or best_ask <= 0:
            return 0.0

        mid = (best_bid + best_ask) / 2.0
        return (best_ask - best_bid) / mid

    # ------------------------------------------------------------------
    # 전체 포지션 청산 (킬 스위치용, docs/05 §8)
    # ------------------------------------------------------------------
    async def close_all_positions(self) -> None:
        """모든 오픈 포지션을 시장가로 청산한다."""
        if self._exchange is None:
            return

        try:
            balance = await self._exchange.fetch_balance()
            # 기본 자산(BTC 등)의 free 잔고 확인
            base = self._symbol.split("/")[0]
            free_amount = float(balance.get(base, {}).get("free", 0.0))

            if free_amount > 0:
                await self.execute_order("sell", free_amount, OrderType.MARKET)
                logger.warning(
                    "Emergency close: sold {:.6f} {} at market",
                    free_amount,
                    base,
                )
        except Exception as exc:
            logger.error("Failed to close positions: {}", exc)

    # ------------------------------------------------------------------
    # 내부 헬퍼
    # ------------------------------------------------------------------
    async def _compute_limit_price(self, side: str) -> float:
        """Limit 주문 가격을 계산한다 (시장가 대비 ±0.1%).

        Args:
            side: "buy" 또는 "sell".

        Returns:
            Limit 주문 가격.
        """
        current = await self.get_current_price()
        if side == "buy":
            return current * (1.0 - _LIMIT_OFFSET_PCT)
        return current * (1.0 + _LIMIT_OFFSET_PCT)

    @staticmethod
    def _parse_order(raw: dict[str, object]) -> OrderResult:
        """ccxt 주문 응답을 OrderResult로 변환한다.

        Args:
            raw: ccxt create_order 응답.

        Returns:
            OrderResult.
        """
        return OrderResult(
            order_id=str(raw.get("id", "")),
            symbol=str(raw.get("symbol", "")),
            side=str(raw.get("side", "")),
            order_type=str(raw.get("type", "")),
            quantity=float(raw.get("amount", 0.0)),
            price=float(raw["price"]) if raw.get("price") else None,
            filled=float(raw.get("filled", 0.0)),
            status=str(raw.get("status", "unknown")),
        )
