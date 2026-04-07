"""CryptoPanicCrawler — CryptoPanic 뉴스 API 크롤러.

docs/04-DATA-SOURCES.md §4 명세를 구현한다.
- 인증: API Key (무료 티어)
- 필터: kind=news, currencies=BTC,ETH
- 갱신 주기: 1분
- 요청 간 딜레이: 1초
"""

from __future__ import annotations

import asyncio
from typing import ClassVar

import aiohttp
import redis.asyncio as aioredis
from loguru import logger

from src.crawler.base import BaseCrawler, CrawledText, preprocess_text

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_REQUEST_TIMEOUT_SEC: int = 15


class CryptoPanicCrawler(BaseCrawler):
    """CryptoPanic에서 크립토 뉴스를 주기적으로 수집한다.

    Args:
        redis: 공유 Redis 비동기 연결.
        api_key: CryptoPanic API 키.
        base_url: API 엔드포인트 URL.
        currencies: 필터링할 통화 (예: "BTC,ETH").
        poll_interval_sec: 폴링 주기(초).
        request_delay_sec: 요청 간 딜레이(초).
    """

    SOURCE_NAME: ClassVar[str] = "cryptopanic"

    def __init__(
        self,
        redis: aioredis.Redis,
        api_key: str,
        base_url: str,
        currencies: str,
        poll_interval_sec: int,
        request_delay_sec: float,
    ) -> None:
        super().__init__(redis)
        self._api_key = api_key
        self._base_url = base_url
        self._currencies = currencies
        self._poll_interval_sec = poll_interval_sec
        self._request_delay_sec = request_delay_sec
        self._session: aiohttp.ClientSession | None = None
        self._seen_ids: set[int] = set()

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """aiohttp 세션을 생성한다."""
        self._session = aiohttp.ClientSession()
        logger.info("CryptoPanic crawler connected")

    async def stream(self) -> None:
        """주기적으로 뉴스를 폴링하며 새 기사를 발행한다."""
        while self._running:
            try:
                await self._poll_news()
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.error("CryptoPanic API error: {}", exc)

            await asyncio.sleep(self._poll_interval_sec)

    async def disconnect(self) -> None:
        """aiohttp 세션을 종료한다."""
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # 폴링
    # ------------------------------------------------------------------
    async def _poll_news(self) -> None:
        """CryptoPanic API에서 최신 뉴스를 조회·발행한다."""
        if self._session is None:
            return

        params: dict[str, str] = {
            "auth_token": self._api_key,
            "kind": "news",
            "currencies": self._currencies,
        }

        async with self._session.get(
            self._base_url,
            params=params,
            timeout=aiohttp.ClientTimeout(total=_REQUEST_TIMEOUT_SEC),
        ) as resp:
            resp.raise_for_status()
            body = await resp.json()

        results: list[dict[str, object]] = body.get("results", [])
        for article in results:
            await self._process_article(article)
            await asyncio.sleep(self._request_delay_sec)

    async def _process_article(
        self,
        article: dict[str, object],
    ) -> None:
        """뉴스 기사 하나를 전처리·발행한다.

        Args:
            article: CryptoPanic API 응답의 기사 객체.
        """
        article_id = article.get("id")
        if not isinstance(article_id, int):
            return
        if article_id in self._seen_ids:
            return
        self._seen_ids.add(article_id)

        title = str(article.get("title", ""))
        processed = preprocess_text(title)
        if not processed.strip():
            return

        url = str(article.get("url", ""))
        source_info = article.get("source", {})
        author = "unknown"
        if isinstance(source_info, dict):
            author = str(source_info.get("title", "unknown"))

        item = CrawledText(
            source=self.SOURCE_NAME,
            author=author,
            text=processed,
            url=url,
        )
        await self._publish(item)
