"""SentinelBot — 멀티프로세스 오케스트레이터.

agents.md §4 (4-Worker 모델):
  Process 1: Crawler Workers    — winloop 이벤트 루프
  Process 2: AI Inference Worker — asyncio 이벤트 루프
  Process 3: Trading Core       — winloop 이벤트 루프
  Process 4: Monitor Dashboard  — uvicorn

각 프로세스는 독립된 이벤트 루프에서 실행된다.
프로세스 간 통신은 100% Redis를 통해 이루어진다.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import signal
import sys
from typing import ClassVar

from loguru import logger

from src.config import Settings

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------
_SHUTDOWN_TIMEOUT_SEC: int = 10


# ---------------------------------------------------------------------------
# 로거 설정
# ---------------------------------------------------------------------------
def _setup_logger() -> None:
    """loguru 로거를 초기화한다.

    agents.md §5.1: 로그 메시지는 영어로 통일.
    """
    logger.remove()
    logger.add(
        sys.stderr,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
            "{message}"
        ),
        level="DEBUG",
    )
    logger.add(
        "logs/sentinel_{time:YYYY-MM-DD}.log",
        rotation="1 day",
        retention="7 days",
        level="INFO",
    )


# ---------------------------------------------------------------------------
# Process 1: Crawler Workers
# ---------------------------------------------------------------------------
def _run_crawlers(settings_dict: dict[str, object]) -> None:
    """크롤러 워커 프로세스 엔트리포인트.

    Args:
        settings_dict: 직렬화된 Settings 딕셔너리.
    """
    _setup_logger()

    # winloop 사용 (agents.md §2)
    import winloop  # type: ignore[import-untyped]
    winloop.install()

    settings = Settings(**settings_dict)

    async def _main() -> None:
        from src.common.redis_utils import create_redis_connection
        from src.crawler.cryptopanic import CryptoPanicCrawler
        from src.crawler.reddit import RedditCrawler
        from src.crawler.twitter import TwitterCrawler
        from src.crawler.whale_alert import WhaleAlertCrawler

        redis = await create_redis_connection(
            host=settings.redis.host,
            port=settings.redis.port,
            db=settings.redis.db,
        )

        crawlers = []

        # Twitter
        token = settings.twitter.bearer_token.get_secret_value()
        if token:
            crawlers.append(TwitterCrawler(redis, token))

        # Reddit
        reddit_id = settings.reddit.client_id.get_secret_value()
        reddit_secret = settings.reddit.client_secret.get_secret_value()
        if reddit_id and reddit_secret:
            crawlers.append(
                RedditCrawler(
                    redis=redis,
                    client_id=reddit_id,
                    client_secret=reddit_secret,
                    user_agent=settings.reddit.user_agent,
                    subreddits=settings.reddit.subreddits,
                    hot_limit=settings.reddit.hot_limit,
                    poll_interval_sec=settings.reddit.poll_interval_sec,
                ),
            )

        # CryptoPanic
        cp_key = settings.cryptopanic.api_key.get_secret_value()
        if cp_key:
            crawlers.append(
                CryptoPanicCrawler(
                    redis=redis,
                    api_key=cp_key,
                    base_url=settings.cryptopanic.base_url,
                    currencies=settings.cryptopanic.currencies,
                    poll_interval_sec=settings.cryptopanic.poll_interval_sec,
                    request_delay_sec=settings.cryptopanic.request_delay_sec,
                ),
            )

        # Whale Alert
        wa_key = settings.whale_alert.api_key.get_secret_value()
        if wa_key:
            crawlers.append(
                WhaleAlertCrawler(
                    redis=redis,
                    api_key=wa_key,
                    base_url=settings.whale_alert.base_url,
                    min_value_usd=settings.whale_alert.min_value_usd,
                    poll_interval_sec=settings.whale_alert.poll_interval_sec,
                    request_delay_sec=settings.whale_alert.request_delay_sec,
                ),
            )

        if not crawlers:
            logger.warning("No crawlers configured — check API keys in .env")
            return

        logger.info("Starting {} crawler(s)", len(crawlers))
        tasks = [asyncio.create_task(c.run()) for c in crawlers]
        await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(_main())


# ---------------------------------------------------------------------------
# Process 2: AI Inference Worker
# ---------------------------------------------------------------------------
def _run_ai_worker(settings_dict: dict[str, object]) -> None:
    """AI 추론 워커 프로세스 엔트리포인트.

    Args:
        settings_dict: 직렬화된 Settings 딕셔너리.
    """
    _setup_logger()
    # AI Worker는 asyncio 사용 (agents.md §4 — Ollama SDK 호환)
    settings = Settings(**settings_dict)

    async def _main() -> None:
        from src.ai.worker import AIWorker
        from src.common.redis_utils import create_redis_connection

        redis = await create_redis_connection(
            host=settings.redis.host,
            port=settings.redis.port,
            db=settings.redis.db,
        )

        worker = AIWorker(
            redis=redis,
            model=settings.ollama.model,
            base_url=settings.ollama.base_url,
            timeout_sec=settings.ollama.timeout_sec,
            max_context_tokens=settings.ollama.max_context_tokens,
            max_output_tokens=settings.ollama.max_output_tokens,
            temperature=settings.ollama.temperature,
        )
        await worker.run()

    asyncio.run(_main())


# ---------------------------------------------------------------------------
# Process 3: Trading Core
# ---------------------------------------------------------------------------
def _run_trading_core(settings_dict: dict[str, object]) -> None:
    """Trading Core 워커 프로세스 엔트리포인트.

    Args:
        settings_dict: 직렬화된 Settings 딕셔너리.
    """
    _setup_logger()

    import winloop  # type: ignore[import-untyped]
    winloop.install()

    settings = Settings(**settings_dict)

    async def _main() -> None:
        from src.common.redis_utils import create_redis_connection
        from src.strategy.signal import SignalEngine
        from src.trading.executor import OrderExecutor
        from src.trading.risk import RiskManager
        from src.trading.worker import TradingWorker

        redis = await create_redis_connection(
            host=settings.redis.host,
            port=settings.redis.port,
            db=settings.redis.db,
        )

        executor = OrderExecutor(
            api_key=settings.exchange.api_key.get_secret_value(),
            api_secret=settings.exchange.api_secret.get_secret_value(),
            testnet=settings.exchange.testnet,
            symbol=settings.exchange.symbol,
        )

        risk_manager = RiskManager(total_capital=10_000.0)

        signal_engine = SignalEngine(
            alpha=settings.strategy.ai_weight,
            threshold_buy=settings.strategy.signal_threshold_buy,
            threshold_sell=settings.strategy.signal_threshold_sell,
        )

        worker = TradingWorker(
            redis=redis,
            executor=executor,
            risk_manager=risk_manager,
            signal_engine=signal_engine,
            symbol=settings.exchange.symbol,
        )
        await worker.run()

    asyncio.run(_main())


# ---------------------------------------------------------------------------
# Process 4: Monitor Dashboard
# ---------------------------------------------------------------------------
def _run_monitor(settings_dict: dict[str, object]) -> None:
    """Monitor Dashboard 프로세스 엔트리포인트.

    Args:
        settings_dict: 직렬화된 Settings 딕셔너리.
    """
    _setup_logger()
    settings = Settings(**settings_dict)

    async def _main() -> None:
        import uvicorn

        from src.common.redis_utils import create_redis_connection
        from src.monitor.dashboard import MonitorDashboard

        redis = await create_redis_connection(
            host=settings.redis.host,
            port=settings.redis.port,
            db=settings.redis.db,
        )

        dashboard = MonitorDashboard(
            redis=redis,
            host=settings.monitor.host,
            port=settings.monitor.port,
        )

        # 백그라운드에서 헬스체크 구독
        sub_task = asyncio.create_task(dashboard.start_subscriber())

        # uvicorn 서버 시작
        config = uvicorn.Config(
            app=dashboard.app,
            host=settings.monitor.host,
            port=settings.monitor.port,
            log_level="info",
        )
        server = uvicorn.Server(config)
        await server.serve()

        dashboard.stop()
        await sub_task

    asyncio.run(_main())


# ---------------------------------------------------------------------------
# 메인 오케스트레이터
# ---------------------------------------------------------------------------
def main() -> None:
    """4개 워커 프로세스를 생성·관리한다."""
    _setup_logger()
    logger.info("SentinelBot v{} starting...", Settings.VERSION)

    settings = Settings()
    # Settings를 딕셔너리로 직렬화 (프로세스 간 전달용)
    settings_dict = settings.model_dump()

    processes: list[tuple[str, multiprocessing.Process]] = [
        (
            "Crawler Workers",
            multiprocessing.Process(
                target=_run_crawlers,
                args=(settings_dict,),
                name="CrawlerWorkers",
            ),
        ),
        (
            "AI Inference Worker",
            multiprocessing.Process(
                target=_run_ai_worker,
                args=(settings_dict,),
                name="AIWorker",
            ),
        ),
        (
            "Trading Core",
            multiprocessing.Process(
                target=_run_trading_core,
                args=(settings_dict,),
                name="TradingCore",
            ),
        ),
        (
            "Monitor Dashboard",
            multiprocessing.Process(
                target=_run_monitor,
                args=(settings_dict,),
                name="Monitor",
            ),
        ),
    ]

    # 프로세스 시작
    for name, proc in processes:
        proc.start()
        logger.info("Started process: {} (pid={})", name, proc.pid)

    # SIGINT/SIGTERM 핸들러
    def _shutdown(signum: int, frame: object) -> None:
        logger.info("Shutdown signal received ({})", signum)
        for name, proc in processes:
            if proc.is_alive():
                proc.terminate()
                logger.info("Terminated: {}", name)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    # 프로세스 모니터링 (자동 재시작은 NSSM에 위임)
    for name, proc in processes:
        proc.join()
        logger.info("Process exited: {} (exitcode={})", name, proc.exitcode)


if __name__ == "__main__":
    multiprocessing.freeze_support()  # Windows NSSM 호환
    main()
