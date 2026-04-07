"""RedditCrawler — asyncpraw 기반 Reddit 서브레딧 크롤러.

docs/04-DATA-SOURCES.md §3 명세를 구현한다.
- 인증: OAuth2 Script App
- 서브레딧: r/CryptoCurrency, r/Bitcoin, r/ethereum
- 필터: Hot 상위 25 + New 스트림
- Rate Limit: 60 req/min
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
_OAUTH_URL: str = "https://www.reddit.com/api/v1/access_token"
_API_BASE: str = "https://oauth.reddit.com"
_REQUEST_TIMEOUT_SEC: int = 15


class RedditCrawler(BaseCrawler):
    """Reddit 서브레딧에서 Hot/New 포스트를 주기적으로 수집한다.

    동기 PRAW 대신 aiohttp로 Reddit JSON API를 직접 호출한다
    (agents.md §5.1: 모든 I/O는 async/await).

    Args:
        redis: 공유 Redis 비동기 연결.
        client_id: Reddit OAuth2 client ID.
        client_secret: Reddit OAuth2 client secret.
        user_agent: Reddit API 사용자 에이전트.
        subreddits: 모니터링할 서브레딧 목록.
        hot_limit: Hot 포스트 최대 조회 수.
        poll_interval_sec: 폴링 주기(초).
    """

    SOURCE_NAME: ClassVar[str] = "reddit"

    def __init__(
        self,
        redis: aioredis.Redis,
        client_id: str,
        client_secret: str,
        user_agent: str,
        subreddits: list[str],
        hot_limit: int,
        poll_interval_sec: int,
    ) -> None:
        super().__init__(redis)
        self._client_id = client_id
        self._client_secret = client_secret
        self._user_agent = user_agent
        self._subreddits = subreddits
        self._hot_limit = hot_limit
        self._poll_interval_sec = poll_interval_sec
        self._session: aiohttp.ClientSession | None = None
        self._access_token: str = ""
        self._seen_ids: set[str] = set()

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        """aiohttp 세션 생성 및 OAuth2 토큰 획득."""
        self._session = aiohttp.ClientSession()
        await self._refresh_token()

    async def stream(self) -> None:
        """주기적으로 서브레딧을 폴링하며 새 포스트를 발행한다."""
        while self._running:
            try:
                await self._poll_all_subreddits()
            except aiohttp.ClientResponseError as exc:
                if exc.status == 401:
                    logger.warning("Reddit token expired, refreshing")
                    await self._refresh_token()
                else:
                    logger.error("Reddit API error: {}", exc)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.error("Reddit connection error: {}", exc)

            await asyncio.sleep(self._poll_interval_sec)

    async def disconnect(self) -> None:
        """aiohttp 세션을 종료한다."""
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # OAuth2 인증
    # ------------------------------------------------------------------
    async def _refresh_token(self) -> None:
        """Reddit OAuth2 access token을 갱신한다."""
        if self._session is None:
            raise RuntimeError("Session not initialized")

        auth = aiohttp.BasicAuth(self._client_id, self._client_secret)
        data = {"grant_type": "client_credentials"}
        headers = {"User-Agent": self._user_agent}

        async with self._session.post(
            _OAUTH_URL,
            auth=auth,
            data=data,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=_REQUEST_TIMEOUT_SEC),
        ) as resp:
            resp.raise_for_status()
            body = await resp.json()
            self._access_token = str(body["access_token"])
            logger.info("Reddit OAuth2 token refreshed")

    def _auth_headers(self) -> dict[str, str]:
        """인증 헤더를 반환한다."""
        return {
            "Authorization": f"Bearer {self._access_token}",
            "User-Agent": self._user_agent,
        }

    # ------------------------------------------------------------------
    # 폴링
    # ------------------------------------------------------------------
    async def _poll_all_subreddits(self) -> None:
        """모든 서브레딧의 Hot 포스트를 조회한다."""
        for subreddit in self._subreddits:
            await self._poll_subreddit(subreddit)

    async def _poll_subreddit(self, subreddit: str) -> None:
        """단일 서브레딧의 Hot 포스트를 조회·발행한다.

        Args:
            subreddit: 서브레딧 이름 (r/ 접두사 없이).
        """
        if self._session is None:
            return

        url = f"{_API_BASE}/r/{subreddit}/hot.json"
        params = {"limit": str(self._hot_limit)}

        async with self._session.get(
            url,
            headers=self._auth_headers(),
            params=params,
            timeout=aiohttp.ClientTimeout(total=_REQUEST_TIMEOUT_SEC),
        ) as resp:
            resp.raise_for_status()
            body = await resp.json()

        children = body.get("data", {}).get("children", [])
        for child in children:
            await self._process_post(child.get("data", {}))

    async def _process_post(self, post: dict[str, object]) -> None:
        """Reddit 포스트 하나를 전처리·발행한다.

        Args:
            post: Reddit API 포스트 데이터.
        """
        post_id = str(post.get("id", ""))
        if not post_id or post_id in self._seen_ids:
            return
        self._seen_ids.add(post_id)

        # 제목 + selftext 결합
        title = str(post.get("title", ""))
        selftext = str(post.get("selftext", ""))
        raw_text = f"{title} {selftext}".strip()

        processed = preprocess_text(raw_text)
        if not processed.strip():
            return

        author = str(post.get("author", "unknown"))
        permalink = str(post.get("permalink", ""))

        item = CrawledText(
            source=self.SOURCE_NAME,
            author=author,
            text=processed,
            url=f"https://reddit.com{permalink}" if permalink else "",
        )
        await self._publish(item)

    # ------------------------------------------------------------------
    # 메모리 관리
    # ------------------------------------------------------------------
    def _trim_seen_ids(self, max_size: int = 10_000) -> None:
        """seen_ids 세트가 너무 커지지 않도록 관리한다.

        Args:
            max_size: 최대 보관 개수.
        """
        if len(self._seen_ids) > max_size:
            # set은 순서가 없으므로 절반 제거
            to_remove = len(self._seen_ids) - max_size // 2
            for _ in range(to_remove):
                self._seen_ids.pop()
