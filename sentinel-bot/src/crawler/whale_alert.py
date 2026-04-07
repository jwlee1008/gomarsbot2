"""WhaleAlertCrawler — Whale Alert API 대규모 거래 크롤러.

docs/04-DATA-SOURCES.md §5 명세를 구현한다.
- 인증: API Key
- 최소 거래 임계값: $500,000+
- Rate Limit: 10 req/min (무료) → 요청 간 6초 딜레이
"""

from __future__ import annotations

import asyncio
import time
from typing import ClassVar

import aiohttp
import redis.asyncio as aioredis
from loguru import logger

from src.crawler.base import BaseCrawler, CrawledText, preprocess_text

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_REQUEST_TIMEOUT_SEC: int = 15
# Whale Alert API는 Unix timestamp 기반으로 조회 범위를 지정한다.
_LOOKBACK_SEC: int = 120  # 최근 2분


class WhaleAlertCrawler(BaseCrawler):
    """Whale Alert에서 대규모 크립토 이체 정보를 주기적으로 수집한다.

    Args:
        redis: 공유 Redis 비동기 연결.
        api_key: Whale Alert API 키.
        base_url: API 엔드포인트 URL.
        min_value_usd: 최소 거래 금액(USD).
        poll_interval_sec: 폴링 주기(초).
        request_delay_sec: 요청 간 딜레이(초).
    """

    SOURCE_NAME: ClassVar[str] = "whale_alert"

    def __init__(
        self,
        redis: aioredis.Redis,
        api_key: str,
        base_url: str,
        min_value_usd: int,
        poll_interval_sec: int,
        request_delay_sec: float,
    ) -> None:
        super().__init__(redis)
        self._api_key = api_key
        self._base_url = base_url
        self._min_value_usd = min_value_usd
        self._poll_interval_sec = poll_interval_sec
        self._request_delay_sec = request_delay_sec
        self._session: aiohttp.ClientSession | None = None
        self._seen_hashes: set[str] = set()

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """aiohttp 세션을 생성한다."""
        self._session = aiohttp.ClientSession()
        logger.info("Whale Alert crawler connected")

    async def stream(self) -> None:
        """주기적으로 대규모 거래를 폴링·발행한다."""
        while self._running:
            try:
                await self._poll_transactions()
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.error("Whale Alert API error: {}", exc)

            await asyncio.sleep(self._poll_interval_sec)

    async def disconnect(self) -> None:
        """aiohttp 세션을 종료한다."""
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # 폴링
    # ------------------------------------------------------------------
    async def _poll_transactions(self) -> None:
        """Whale Alert API에서 최근 대규모 거래를 조회한다."""
        if self._session is None:
            return

        now = int(time.time())
        start = now - _LOOKBACK_SEC

        params: dict[str, str] = {
            "api_key": self._api_key,
            "min_value": str(self._min_value_usd),
            "start": str(start),
        }

        await asyncio.sleep(self._request_delay_sec)

        async with self._session.get(
            self._base_url,
            params=params,
            timeout=aiohttp.ClientTimeout(total=_REQUEST_TIMEOUT_SEC),
        ) as resp:
            resp.raise_for_status()
            body = await resp.json()

        transactions: list[dict[str, object]] = body.get("transactions", [])
        for tx in transactions:
            await self._process_transaction(tx)

    async def _process_transaction(
        self,
        tx: dict[str, object],
    ) -> None:
        """거래 하나를 텍스트로 변환·발행한다.

        Args:
            tx: Whale Alert 거래 객체.
        """
        tx_hash = str(tx.get("hash", ""))
        if not tx_hash or tx_hash in self._seen_hashes:
            return
        self._seen_hashes.add(tx_hash)

        amount = tx.get("amount", 0)
        symbol = str(tx.get("symbol", "")).upper()
        amount_usd = tx.get("amount_usd", 0)

        from_owner = self._extract_owner(tx, "from")
        to_owner = self._extract_owner(tx, "to")

        # 자연어 텍스트로 변환하여 AI 감성 분석에 전달
        raw_text = (
            f"{amount} {symbol} (${amount_usd:,.0f}) "
            f"transferred from {from_owner} to {to_owner}"
        )
        processed = preprocess_text(raw_text)
        if not processed.strip():
            return

        item = CrawledText(
            source=self.SOURCE_NAME,
            author="whale_alert",
            text=processed,
            url=f"https://whale-alert.io/transaction/{tx_hash}",
        )
        await self._publish(item)

    @staticmethod
    def _extract_owner(
        tx: dict[str, object],
        direction: str,
    ) -> str:
        """거래의 from/to 소유자 정보를 추출한다.

        Args:
            tx: 거래 객체.
            direction: "from" 또는 "to".

        Returns:
            소유자 이름 문자열 (예: "binance", "unknown").
        """
        info = tx.get(direction)
        if isinstance(info, dict):
            owner = info.get("owner")
            if isinstance(owner, str) and owner:
                return owner
            owner_type = info.get("owner_type")
            if isinstance(owner_type, str):
                return owner_type
        return "unknown"
