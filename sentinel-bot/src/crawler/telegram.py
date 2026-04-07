"""TelegramCrawler — Telethon 기반 텔레그램 채널 모니터링.

docs/04-DATA-SOURCES.md §2 명세를 구현한다.
- 인증: 사용자 계정 API (api_id, api_hash)
- 세션 관리: SQLite 세션 파일
"""

from __future__ import annotations

import asyncio

import redis.asyncio as aioredis
from loguru import logger
from telethon import TelegramClient, events

from src.crawler.base import BaseCrawler, CrawledText, preprocess_text

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_CONNECT_TIMEOUT_SEC: int = 30
_MESSAGE_LINK_TEMPLATE: str = "https://t.me/{channel}/{msg_id}"


class TelegramCrawler(BaseCrawler):
    """텔레그램 채널에서 새 메시지를 실시간 수신한다.

    Args:
        redis: 공유 Redis 비동기 연결.
        api_id: Telegram API ID.
        api_hash: Telegram API Hash.
        session_name: Telethon 세션 파일 이름.
        channels: 모니터링할 채널 username 리스트.
    """

    SOURCE_NAME: str = "telegram"

    def __init__(
        self,
        redis: aioredis.Redis,
        api_id: int,
        api_hash: str,
        session_name: str,
        channels: list[str],
    ) -> None:
        super().__init__(redis)
        self._api_id = api_id
        self._api_hash = api_hash
        self._session_name = session_name
        self._channels = channels
        self._client: TelegramClient | None = None

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """Telethon 클라이언트를 생성하고 인증한다."""
        self._client = TelegramClient(
            self._session_name,
            self._api_id,
            self._api_hash,
        )
        await asyncio.wait_for(
            self._client.start(),
            timeout=_CONNECT_TIMEOUT_SEC,
        )
        self._register_handler()
        logger.info(
            "Telegram connected, monitoring {} channels",
            len(self._channels),
        )

    async def stream(self) -> None:
        """이벤트 루프를 유지하며 메시지를 수신한다."""
        if self._client is None:
            raise RuntimeError("Client not initialized")

        while self._running:
            await asyncio.sleep(1)

    async def disconnect(self) -> None:
        """Telethon 클라이언트를 종료한다."""
        if self._client is not None:
            await self._client.disconnect()
            self._client = None

    # ------------------------------------------------------------------
    # 이벤트 핸들러
    # ------------------------------------------------------------------
    def _register_handler(self) -> None:
        """지정된 채널의 새 메시지 이벤트 핸들러를 등록한다."""
        if self._client is None:
            return

        @self._client.on(events.NewMessage(chats=self._channels))
        async def _on_new_message(event: events.NewMessage.Event) -> None:
            await self._handle_message(event)

    async def _handle_message(
        self,
        event: events.NewMessage.Event,
    ) -> None:
        """수신된 메시지를 전처리하여 Redis에 발행한다.

        Args:
            event: Telethon 새 메시지 이벤트.
        """
        raw_text: str = event.message.text or ""
        if not raw_text.strip():
            return

        processed = preprocess_text(raw_text)
        if not processed.strip():
            return

        # 채널 정보 추출
        chat = await event.get_chat()
        channel_name: str = getattr(chat, "username", "") or str(chat.id)

        url = _MESSAGE_LINK_TEMPLATE.format(
            channel=channel_name,
            msg_id=event.message.id,
        )

        item = CrawledText(
            source=self.SOURCE_NAME,
            author=channel_name,
            text=processed,
            url=url,
        )
        await self._publish(item)
