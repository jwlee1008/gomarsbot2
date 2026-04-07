"""Monitor Dashboard — FastAPI 헬스체크 + 킬 스위치 엔드포인트.

프로세스 4 (agents.md §4): 헬스체크, 로깅, 웹 대시보드.
docs/05 §8: 킬 스위치 POST /api/kill-switch.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import ClassVar

import redis.asyncio as aioredis
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from loguru import logger

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_HEALTH_CHANNEL: str = "system:health"
_HEALTH_TIMEOUT_SEC: float = 60.0  # 이 시간 내 heartbeat 없으면 unhealthy
_WORKERS: tuple[str, ...] = (
    "crawler_workers",
    "ai_worker",
    "trading_core",
)


class MonitorDashboard:
    """FastAPI 기반 모니터링 대시보드.

    Args:
        redis: 공유 Redis 비동기 연결.
        host: 바인드 호스트.
        port: 바인드 포트.
    """

    VERSION: ClassVar[str] = "0.2.0"

    def __init__(
        self,
        redis: aioredis.Redis,
        host: str = "127.0.0.1",
        port: int = 8000,
    ) -> None:
        self._redis = redis
        self._host = host
        self._port = port
        self._app = FastAPI(title="SentinelBot Monitor", version=self.VERSION)
        self._worker_status: dict[str, dict[str, object]] = {}
        self._kill_switch: bool = False
        self._running: bool = False
        self._setup_routes()

    @property
    def app(self) -> FastAPI:
        """FastAPI 앱 인스턴스를 반환한다."""
        return self._app

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def start_subscriber(self) -> None:
        """Redis Pub/Sub에서 헬스체크 메시지를 수신한다."""
        self._running = True
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(_HEALTH_CHANNEL)
        logger.info("Monitor subscribed to '{}'", _HEALTH_CHANNEL)

        try:
            while self._running:
                msg = await pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=1.0,
                )
                if msg and msg["type"] == "message":
                    await self._handle_health_msg(msg["data"])
        finally:
            await pubsub.unsubscribe(_HEALTH_CHANNEL)
            await pubsub.aclose()

    def stop(self) -> None:
        """구독 루프를 종료시킨다."""
        self._running = False

    # ------------------------------------------------------------------
    # 헬스체크 메시지 처리
    # ------------------------------------------------------------------
    async def _handle_health_msg(self, data: bytes | str) -> None:
        """수신된 헬스체크 메시지를 파싱·저장한다.

        Args:
            data: Redis Pub/Sub 메시지 데이터.
        """
        raw = data.decode("utf-8") if isinstance(data, bytes) else data

        try:
            payload: dict[str, object] = json.loads(raw)
        except json.JSONDecodeError:
            return

        worker = str(payload.get("worker", "unknown"))
        self._worker_status[worker] = {
            "status": payload.get("status", "unknown"),
            "last_seen": time.time(),
            "details": payload,
        }

    # ------------------------------------------------------------------
    # FastAPI 라우트
    # ------------------------------------------------------------------
    def _setup_routes(self) -> None:
        """API 엔드포인트를 등록한다."""

        @self._app.get("/api/health")
        async def health_check() -> JSONResponse:
            """전체 시스템 헬스체크."""
            now = time.time()
            workers: dict[str, dict[str, object]] = {}

            for worker_name in _WORKERS:
                info = self._worker_status.get(worker_name)
                if info is None:
                    workers[worker_name] = {
                        "status": "unknown",
                        "last_seen": None,
                    }
                else:
                    elapsed = now - float(info.get("last_seen", 0))
                    is_healthy = elapsed < _HEALTH_TIMEOUT_SEC
                    workers[worker_name] = {
                        "status": "healthy" if is_healthy else "unhealthy",
                        "last_seen_sec_ago": round(elapsed, 1),
                    }

            overall = all(
                w.get("status") == "healthy"
                for w in workers.values()
            )

            return JSONResponse(
                content={
                    "status": "healthy" if overall else "degraded",
                    "kill_switch": self._kill_switch,
                    "workers": workers,
                    "timestamp": now,
                },
                status_code=200 if overall else 503,
            )

        @self._app.post("/api/kill-switch")
        async def activate_kill_switch() -> JSONResponse:
            """킬 스위치 활성화 (docs/05 §8).

            모든 오픈 포지션 시장가 청산, 신규 주문 차단.
            """
            self._kill_switch = True
            # 킬 스위치 활성화를 Redis로 브로드캐스트
            msg = json.dumps({
                "command": "kill_switch",
                "active": True,
                "timestamp": time.time(),
            })
            await self._redis.publish(_HEALTH_CHANNEL, msg)

            logger.warning("Kill switch activated via API")
            return JSONResponse(
                content={
                    "status": "kill_switch_activated",
                    "message": "All positions will be closed at market",
                },
            )

        @self._app.delete("/api/kill-switch")
        async def deactivate_kill_switch() -> JSONResponse:
            """킬 스위치 해제."""
            self._kill_switch = False
            msg = json.dumps({
                "command": "kill_switch",
                "active": False,
                "timestamp": time.time(),
            })
            await self._redis.publish(_HEALTH_CHANNEL, msg)

            logger.info("Kill switch deactivated via API")
            return JSONResponse(
                content={"status": "kill_switch_deactivated"},
            )

        @self._app.get("/api/streams/stats")
        async def stream_stats() -> JSONResponse:
            """Redis Stream 통계를 조회한다."""
            streams = ["raw:texts", "scored:texts", "signals:trade"]
            stats: dict[str, dict[str, object]] = {}

            for stream in streams:
                try:
                    info = await self._redis.xinfo_stream(stream)
                    stats[stream] = {
                        "length": info.get("length", 0),
                        "first_entry": str(info.get("first-entry", "")),
                        "last_entry": str(info.get("last-entry", "")),
                    }
                except aioredis.ResponseError:
                    stats[stream] = {"length": 0, "status": "not_created"}

            return JSONResponse(content={"streams": stats})
