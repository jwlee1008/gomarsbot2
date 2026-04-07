"""SentinelBot 전역 설정 — Pydantic Settings + TOML.

모든 상수와 시크릿을 한곳에서 관리한다.
- 기본값: config/settings.toml
- 시크릿 오버라이드: .env (환경 변수)
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# 경로 상수
# ---------------------------------------------------------------------------
_PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
_CONFIG_DIR: Path = _PROJECT_ROOT / "config"


# ---------------------------------------------------------------------------
# 섹션별 설정 모델
# ---------------------------------------------------------------------------
class RedisSettings(BaseSettings):
    """Redis 연결 설정 (agents.md §2: localhost:6379)."""

    model_config = SettingsConfigDict(env_prefix="REDIS_")

    host: str = "localhost"
    port: int = 6379
    db: int = 0
    password: SecretStr | None = None
    # 장애 복구 (docs/01 §7)
    reconnect_max_retries: int = 10
    reconnect_delay_sec: float = 5.0


class OllamaSettings(BaseSettings):
    """Ollama AI 추론 설정 (agents.md §6)."""

    model_config = SettingsConfigDict(env_prefix="OLLAMA_")

    base_url: str = "http://localhost:11434"
    model: str = "gemma4:e2b"
    max_context_tokens: int = 1024
    max_output_tokens: int = 80
    temperature: float = 0.0
    timeout_sec: int = 10
    max_retries: int = 2


class TwitterSettings(BaseSettings):
    """X (Twitter) API v2 설정 (docs/04 §1)."""

    model_config = SettingsConfigDict(env_prefix="TWITTER_")

    bearer_token: SecretStr = SecretStr("")
    stream_read_timeout_sec: int = 90
    connect_timeout_sec: int = 30
    retry_max: int = 5


class TelegramSettings(BaseSettings):
    """Telegram Telethon 설정 (docs/04 §2)."""

    model_config = SettingsConfigDict(env_prefix="TELEGRAM_")

    api_id: int = 0
    api_hash: SecretStr = SecretStr("")
    session_name: str = "sentinel_tg"
    channels: list[str] = Field(default_factory=list)


class RedditSettings(BaseSettings):
    """Reddit PRAW 설정 (docs/04 §3)."""

    model_config = SettingsConfigDict(env_prefix="REDDIT_")

    client_id: SecretStr = SecretStr("")
    client_secret: SecretStr = SecretStr("")
    user_agent: str = "SentinelBot/0.2 by sentinel"
    subreddits: list[str] = Field(
        default_factory=lambda: ["CryptoCurrency", "Bitcoin", "ethereum"],
    )
    hot_limit: int = 25
    poll_interval_sec: int = 60


class CryptoPanicSettings(BaseSettings):
    """CryptoPanic API 설정 (docs/04 §4)."""

    model_config = SettingsConfigDict(env_prefix="CRYPTOPANIC_")

    api_key: SecretStr = SecretStr("")
    base_url: str = "https://cryptopanic.com/api/v1/posts/"
    currencies: str = "BTC,ETH"
    poll_interval_sec: int = 60
    request_delay_sec: float = 1.0


class WhaleAlertSettings(BaseSettings):
    """Whale Alert API 설정 (docs/04 §5)."""

    model_config = SettingsConfigDict(env_prefix="WHALEALERT_")

    api_key: SecretStr = SecretStr("")
    base_url: str = "https://api.whale-alert.io/v1/transactions"
    min_value_usd: int = 500_000
    poll_interval_sec: int = 60
    request_delay_sec: float = 6.0


class ExchangeSettings(BaseSettings):
    """Binance 거래소 설정 (agents.md §2)."""

    model_config = SettingsConfigDict(env_prefix="EXCHANGE_")

    api_key: SecretStr = SecretStr("")
    api_secret: SecretStr = SecretStr("")
    testnet: bool = True  # 안전 기본값
    symbol: str = "BTC/USDT"


class StrategySettings(BaseSettings):
    """시그널 계산 가중치 (agents.md §1)."""

    model_config = SettingsConfigDict(env_prefix="STRATEGY_")

    ai_weight: float = 0.7
    chart_weight: float = 0.3
    signal_threshold_buy: float = 0.35
    signal_threshold_sell: float = 0.35


class MonitorSettings(BaseSettings):
    """대시보드/헬스체크 설정."""

    model_config = SettingsConfigDict(env_prefix="MONITOR_")

    host: str = "127.0.0.1"
    port: int = 8000
    health_interval_sec: int = 30


# ---------------------------------------------------------------------------
# 루트 설정
# ---------------------------------------------------------------------------
class Settings(BaseSettings):
    """SentinelBot 루트 설정 객체.

    사용법:
        settings = Settings()  # .env + settings.toml 자동 로드
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        toml_file=str(_CONFIG_DIR / "settings.toml"),
        extra="ignore",
    )

    # 하위 설정 그룹
    redis: RedisSettings = Field(default_factory=RedisSettings)
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    twitter: TwitterSettings = Field(default_factory=TwitterSettings)
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)
    reddit: RedditSettings = Field(default_factory=RedditSettings)
    cryptopanic: CryptoPanicSettings = Field(default_factory=CryptoPanicSettings)
    whale_alert: WhaleAlertSettings = Field(default_factory=WhaleAlertSettings)
    exchange: ExchangeSettings = Field(default_factory=ExchangeSettings)
    strategy: StrategySettings = Field(default_factory=StrategySettings)
    monitor: MonitorSettings = Field(default_factory=MonitorSettings)

    # 프로젝트 메타
    VERSION: ClassVar[str] = "0.2.0"
    PROJECT_ROOT: ClassVar[Path] = _PROJECT_ROOT
