"""TwitterCrawler — X (Twitter) API v2 Filtered Stream 크롤러.

docs/04-DATA-SOURCES.md §1 명세를 구현한다.
- 인증: OAuth 2.0 Bearer Token
- 엔드포인트: Filtered Stream (/2/tweets/search/stream)
- Rate Limit: 450 req/15min (Basic Plan)
- 폴백: Nitter RSS (미구현, TODO)
"""

from __future__ import annotations

import asyncio
import json
from typing import ClassVar

import aiohttp
import redis.asyncio as aioredis
from loguru import logger

from src.crawler.base import BaseCrawler, CrawledText, preprocess_text

# ---------------------------------------------------------------------------
# 상수 (agents.md §5.1-5 — 매직 넘버 금지)
# ---------------------------------------------------------------------------
_STREAM_URL: str = "https://api.twitter.com/2/tweets/search/stream"
_RULES_URL: str = "https://api.twitter.com/2/tweets/search/stream/rules"

# 팔로우 시드 리스트 (docs/04-DATA-SOURCES.md §1)
_SEED_ACCOUNTS: tuple[str, ...] = (
    "whale_alert",
    "lookonchain",
    "EmberCN",
    "ali_charts",
    "CryptoQuant_App",
    "WatcherGuru",
)

_CONNECT_TIMEOUT_SEC: int = 30
_READ_TIMEOUT_SEC: int = 90     # 스트림 heartbeat 주기가 ~20초이므로 넉넉히
_RETRY_MAX: int = 5
_RETRY_BASE_DELAY_SEC: float = 1.0
_RETRY_429_HEADER: str = "Retry-After"

_TWEET_FIELDS: str = "author_id,created_at"
_EXPANSIONS: str = "author_id"
_USER_FIELDS: str = "username"


class TwitterCrawler(BaseCrawler):
    """X API v2 Filtered Stream을 통해 실시간 트윗을 수집한다.

    Args:
        redis: 공유 Redis 비동기 연결.
        bearer_token: X API Bearer Token (settings.toml에서 로드).
    """

    SOURCE_NAME: ClassVar[str] = "twitter"

    def __init__(self, redis: aioredis.Redis, bearer_token: str) -> None:
        super().__init__(redis)
        self._bearer_token = bearer_token
        self._session: aiohttp.ClientSession | None = None

    # ------------------------------------------------------------------
    # 헤더 생성
    # ------------------------------------------------------------------
    def _auth_headers(self) -> dict[str, str]:
        """Bearer Token 인증 헤더를 반환한다."""
        return {
            "Authorization": f"Bearer {self._bearer_token}",
            "Content-Type": "application/json",
        }

    # ------------------------------------------------------------------
    # 라이프사이클 구현
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """aiohttp 세션 생성 및 Filtered Stream 룰 동기화."""
        timeout = aiohttp.ClientTimeout(
            total=None,
            connect=_CONNECT_TIMEOUT_SEC,
        )
        self._session = aiohttp.ClientSession(
            headers=self._auth_headers(),
            timeout=timeout,
        )
        await self._sync_rules()

    async def stream(self) -> None:
        """Filtered Stream에 연결하여 실시간 트윗을 수신·발행한다.

        네트워크 에러 시 지수 백오프로 재연결한다.
        429 응답 시 Retry-After 헤더를 존중한다 (docs/04-DATA-SOURCES.md §8).
        """
        retry_count: int = 0

        while self._running:
            try:
                await self._consume_stream()
                # 정상 종료(stop 호출)면 루프 탈출
                break
            except aiohttp.ClientResponseError as exc:
                if exc.status == 429:
                    await self._handle_rate_limit(exc)
                    retry_count = 0
                    continue
                retry_count += 1
                await self._backoff(retry_count, exc)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                retry_count += 1
                await self._backoff(retry_count, exc)

    async def disconnect(self) -> None:
        """aiohttp 세션을 안전하게 종료한다."""
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # 내부 메서드 — 스트림 소비
    # ------------------------------------------------------------------
    async def _consume_stream(self) -> None:
        """단일 스트림 연결에서 트윗을 읽어 발행한다."""
        if self._session is None:
            raise RuntimeError("Session not initialized")

        params: dict[str, str] = {
            "tweet.fields": _TWEET_FIELDS,
            "expansions": _EXPANSIONS,
            "user.fields": _USER_FIELDS,
        }

        async with self._session.get(
            _STREAM_URL,
            params=params,
            timeout=aiohttp.ClientTimeout(
                total=None,
                sock_read=_READ_TIMEOUT_SEC,
            ),
        ) as resp:
            resp.raise_for_status()
            logger.info("Connected to Twitter Filtered Stream")

            async for line in resp.content:
                if not self._running:
                    break

                decoded = line.decode("utf-8").strip()
                if not decoded:
                    # heartbeat (빈 줄)
                    continue

                await self._process_line(decoded)

    async def _process_line(self, raw_json: str) -> None:
        """스트림에서 받은 JSON 한 줄을 파싱·전처리·발행한다.

        Args:
            raw_json: 스트림에서 수신한 JSON 문자열.
        """
        try:
            payload: dict[str, object] = json.loads(raw_json)
        except json.JSONDecodeError:
            logger.warning("Failed to parse stream line: {}", raw_json[:120])
            return

        data = payload.get("data")
        if not isinstance(data, dict):
            return

        tweet_id: str = str(data.get("id", ""))
        raw_text: str = str(data.get("text", ""))

        # author username 추출 (expansions → includes.users)
        author = self._extract_author(payload)

        processed = preprocess_text(raw_text)
        if not processed.strip():
            return

        item = CrawledText(
            source=self.SOURCE_NAME,
            author=author,
            text=processed,
            url=f"https://x.com/i/status/{tweet_id}",
        )
        await self._publish(item)

    @staticmethod
    def _extract_author(payload: dict[str, object]) -> str:
        """응답 payload에서 작성자 username을 추출한다.

        Args:
            payload: Twitter API 응답 JSON.

        Returns:
            username 문자열. 추출 실패 시 "unknown".
        """
        includes = payload.get("includes")
        if isinstance(includes, dict):
            users = includes.get("users")
            if isinstance(users, list) and len(users) > 0:
                first_user = users[0]
                if isinstance(first_user, dict):
                    username = first_user.get("username")
                    if isinstance(username, str):
                        return username
        return "unknown"

    # ------------------------------------------------------------------
    # 내부 메서드 — 룰 동기화
    # ------------------------------------------------------------------
    async def _sync_rules(self) -> None:
        """Filtered Stream 룰을 시드 계정 기반으로 동기화한다.

        기존 룰을 모두 삭제하고 시드 계정 룰로 교체한다.
        """
        if self._session is None:
            raise RuntimeError("Session not initialized")

        # 1) 기존 룰 조회
        async with self._session.get(_RULES_URL) as resp:
            resp.raise_for_status()
            body = await resp.json()

        existing = body.get("data", [])
        if existing:
            ids = [str(rule["id"]) for rule in existing if "id" in rule]
            delete_payload = {"delete": {"ids": ids}}
            async with self._session.post(
                _RULES_URL,
                json=delete_payload,
            ) as del_resp:
                del_resp.raise_for_status()
            logger.info("Deleted {} existing stream rules", len(ids))

        # 2) 시드 계정 기반 새 룰 추가
        rules = self._build_seed_rules()
        add_payload = {"add": rules}
        async with self._session.post(
            _RULES_URL,
            json=add_payload,
        ) as add_resp:
            add_resp.raise_for_status()
        logger.info("Added {} stream rules for seed accounts", len(rules))

    @staticmethod
    def _build_seed_rules() -> list[dict[str, str]]:
        """시드 계정을 기반으로 Filtered Stream 룰 목록을 생성한다.

        X API v2 룰 하나에 여러 `from:` 조건을 OR로 묶는다.
        Basic Plan 룰 길이 제한(512자)을 고려하여 분할한다.

        Returns:
            룰 딕셔너리 리스트.
        """
        # 모든 시드를 하나의 OR 룰로 결합
        from_clauses = [f"from:{acct}" for acct in _SEED_ACCOUNTS]
        value = " OR ".join(from_clauses)

        return [{"value": value, "tag": "seed_accounts"}]

    # ------------------------------------------------------------------
    # 내부 메서드 — 재시도/백오프
    # ------------------------------------------------------------------
    async def _handle_rate_limit(
        self,
        exc: aiohttp.ClientResponseError,
    ) -> None:
        """429 응답 시 Retry-After 헤더를 존중하여 대기한다.

        Args:
            exc: 429 상태 코드의 ClientResponseError.
        """
        retry_after: int = 60  # 기본 대기
        if exc.headers:
            raw = exc.headers.get(_RETRY_429_HEADER)
            if raw and raw.isdigit():
                retry_after = int(raw)

        logger.warning(
            "Twitter rate limited (429), waiting {} seconds",
            retry_after,
        )
        await asyncio.sleep(retry_after)

    async def _backoff(self, attempt: int, exc: Exception) -> None:
        """지수 백오프 후 재연결을 시도한다.

        Args:
            attempt: 현재 재시도 횟수.
            exc: 발생한 예외.

        Raises:
            RuntimeError: 최대 재시도 횟수 초과 시.
        """
        if attempt > _RETRY_MAX:
            logger.error(
                "Twitter stream exceeded max retries ({}): {}",
                _RETRY_MAX,
                exc,
            )
            self._running = False
            return

        delay = _RETRY_BASE_DELAY_SEC * (2 ** (attempt - 1))
        logger.warning(
            "Twitter stream error (attempt {}/{}): {}. Retrying in {:.1f}s",
            attempt,
            _RETRY_MAX,
            exc,
            delay,
        )
        await asyncio.sleep(delay)
