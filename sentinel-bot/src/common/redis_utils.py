"""Redis 연결 헬퍼 — 공통 연결 팩토리 + 재연결 로직.

agents.md §5.3: Redis 연결 끊김 → 5초 대기 후 재연결 (최대 10회).
"""

from __future__ import annotations

import asyncio

import redis.asyncio as aioredis
from loguru import logger


async def create_redis_connection(
    host: str = "localhost",
    port: int = 6379,
    db: int = 0,
    password: str | None = None,
    max_retries: int = 10,
    retry_delay_sec: float = 5.0,
) -> aioredis.Redis:
    """Redis 비동기 연결을 생성한다 (재시도 포함).

    Args:
        host: Redis 호스트.
        port: Redis 포트.
        db: Redis DB 번호.
        password: Redis 비밀번호.
        max_retries: 최대 재시도 횟수.
        retry_delay_sec: 재시도 간 대기 시간(초).

    Returns:
        연결된 Redis 클라이언트.

    Raises:
        ConnectionError: 최대 재시도 횟수 초과 시.
    """
    for attempt in range(max_retries):
        try:
            client = aioredis.Redis(
                host=host,
                port=port,
                db=db,
                password=password,
                decode_responses=False,
            )
            await client.ping()
            logger.info("Redis connected ({}:{}/{})", host, port, db)
            return client
        except (
            aioredis.ConnectionError,
            ConnectionRefusedError,
            OSError,
        ) as exc:
            logger.warning(
                "Redis connection failed (attempt {}/{}): {}",
                attempt + 1,
                max_retries,
                exc,
            )
            if attempt < max_retries - 1:
                await asyncio.sleep(retry_delay_sec)

    raise ConnectionError(
        f"Failed to connect to Redis after {max_retries} attempts"
    )
