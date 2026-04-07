"""BaseCrawler — 모든 크롤러의 추상 기반 클래스.

각 데이터 소스(X, Telegram, Reddit 등)는 이 ABC를 상속하여
connect / stream / disconnect 라이프사이클을 구현한다.
크롤링된 텍스트는 전처리 후 Redis Stream 'raw:texts'로 발행된다.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import ClassVar

import redis.asyncio as aioredis
from loguru import logger


# ---------------------------------------------------------------------------
# 데이터 모델
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class CrawledText:
    """크롤링된 텍스트 한 건을 표현하는 불변 DTO."""

    source: str          # 예: "twitter", "reddit", "telegram"
    author: str          # 원문 작성자
    text: str            # 전처리 완료된 텍스트
    url: str             # 원문 링크
    crawled_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
    )


# ---------------------------------------------------------------------------
# 텍스트 전처리 유틸 (docs/04-DATA-SOURCES.md §7)
# ---------------------------------------------------------------------------
# 이모지 → 텍스트 매핑 (자주 쓰이는 크립토 이모지)
_EMOJI_MAP: dict[str, str] = {
    "\U0001f680": "rocket",       # 🚀
    "\U0001f4c9": "chart_down",   # 📉
    "\U0001f4c8": "chart_up",     # 📈
    "\U0001f525": "fire",         # 🔥
    "\U0001f6a8": "alert",        # 🚨
    "\U0001f4b0": "money_bag",    # 💰
    "\U0001f44d": "thumbs_up",    # 👍
    "\U0001f44e": "thumbs_down",  # 👎
}

_URL_PATTERN: re.Pattern[str] = re.compile(
    r"https?://\S+|www\.\S+",
)

_MAX_TEXT_LENGTH: int = 500  # 500자 트렁케이션

# 비영어 텍스트 감지용 — ASCII + 기본 라틴 확장 비율 기준
_MIN_ASCII_RATIO: float = 0.5


def _is_mostly_english(text: str) -> bool:
    """텍스트가 주로 영어인지 판별한다 (옵션 A).

    ASCII 문자 비율이 50% 이상이면 영어로 간주한다.

    Args:
        text: 판별할 텍스트.

    Returns:
        영어로 판별되면 True.
    """
    if not text.strip():
        return False
    ascii_count = sum(1 for c in text if ord(c) < 128)
    return (ascii_count / len(text)) >= _MIN_ASCII_RATIO


def preprocess_text(raw: str) -> str:
    """원본 텍스트를 AI 추론용으로 전처리한다.

    파이프라인:
      1. URL 제거
      2. 이모지 → 영어 텍스트 변환
      3. 비영어 텍스트 스킵 (docs/04 §7 옵션 A)
      4. 500자 트렁케이션

    Args:
        raw: 크롤링된 원본 텍스트.

    Returns:
        전처리가 완료된 텍스트 문자열. 비영어 시 빈 문자열.
    """
    # 1) URL 제거
    text = _URL_PATTERN.sub("", raw)

    # 2) 이모지 → 텍스트
    for emoji, word in _EMOJI_MAP.items():
        text = text.replace(emoji, f" {word} ")

    # 3) 공백 정리
    text = " ".join(text.split())

    # 4) 비영어 텍스트 스킵 (docs/04 §7 옵션 A)
    if text and not _is_mostly_english(text):
        return ""

    # 5) 트렁케이션
    return text[:_MAX_TEXT_LENGTH]


# ---------------------------------------------------------------------------
# 추상 기반 클래스
# ---------------------------------------------------------------------------
class BaseCrawler(ABC):
    """모든 크롤러 워커의 공통 인터페이스.

    서브클래스는 반드시 `connect`, `stream`, `disconnect`를 구현해야 한다.
    `run`을 호출하면 connect → stream → disconnect 라이프사이클이 실행된다.
    """

    # Redis Stream 키 (agents.md §5.4)
    STREAM_KEY: ClassVar[str] = "raw:texts"

    def __init__(self, redis: aioredis.Redis) -> None:
        self._redis = redis
        self._running: bool = False

    # ------ 추상 메서드 (서브클래스 필수 구현) ------

    @abstractmethod
    async def connect(self) -> None:
        """데이터 소스에 연결(인증 포함)."""

    @abstractmethod
    async def stream(self) -> None:
        """데이터를 지속적으로 수신하여 `_publish`로 발행.

        `self._running`이 False가 되면 루프를 종료해야 한다.
        """

    @abstractmethod
    async def disconnect(self) -> None:
        """데이터 소스 연결을 정리."""

    # ------ 공통 메서드 ------

    async def _publish(self, item: CrawledText) -> None:
        """전처리된 텍스트를 Redis Stream에 발행한다.

        Args:
            item: 발행할 CrawledText 객체.
        """
        payload: dict[str, str] = {
            "source": item.source,
            "author": item.author,
            "text": item.text,
            "url": item.url,
            "crawled_at": item.crawled_at,
        }
        await self._redis.xadd(self.STREAM_KEY, payload)
        logger.debug("Published to {}: author={}", self.STREAM_KEY, item.author)

    async def run(self) -> None:
        """크롤러 라이프사이클 실행 (connect → stream → disconnect).

        에러 발생 시 로그를 남기고 정상 종료한다.
        절대 크래시하지 않는다 (agents.md §5.3).
        """
        self._running = True
        try:
            await self.connect()
            logger.info("{} connected successfully", self.__class__.__name__)
            await self.stream()
        except Exception as exc:
            logger.error("{} error during streaming: {}", self.__class__.__name__, exc)
        finally:
            self._running = False
            await self.disconnect()
            logger.info("{} disconnected", self.__class__.__name__)

    def stop(self) -> None:
        """스트림 루프를 안전하게 종료시킨다."""
        self._running = False
        logger.info("{} stop requested", self.__class__.__name__)
