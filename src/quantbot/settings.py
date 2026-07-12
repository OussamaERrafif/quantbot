from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = Field(default="development", alias="ENVIRONMENT")
    alpaca_api_key: str = Field(default="", alias="ALPACA_API_KEY")
    alpaca_api_secret: str = Field(default="", alias="ALPACA_API_SECRET")
    alpaca_base_url: str = Field(default="https://paper-api.alpaca.markets", alias="ALPACA_BASE_URL")
    polygon_api_key: str = Field(default="", alias="POLYGON_API_KEY")
    marketaux_api_key: str = Field(default="", alias="MARKETAUX_API_KEY")
    fred_api_key: str = Field(default="", alias="FRED_API_KEY")
    x_bearer_token: str = Field(default="", alias="X_BEARER_TOKEN")
    # Moroccan financial press RSS feeds (comma-separated; each fails independently)
    morocco_news_feeds: str = Field(
        default=(
            "https://www.boursenews.ma/rss,"
            "https://medias24.com/feed/,"
            "https://www.leboursier.ma/feed/"
        ),
        alias="QB_MOROCCO_NEWS_FEEDS",
    )
    trade_interval: int = Field(default=60, alias="TRADE_INTERVAL")
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    database_url: str = Field(
        default="sqlite:///quantbot.db",
        alias="DATABASE_URL",
    )
    paper_trading: bool = Field(default=True, alias="PAPER_TRADING")
    starting_equity: float = Field(default=10_000.0, alias="STARTING_EQUITY")
    target_annual_vol: float = Field(default=0.12, alias="TARGET_ANNUAL_VOL")
    max_position_size: float = Field(default=0.10, alias="MAX_POSITION_SIZE")
    daily_loss_limit: float = Field(default=0.02, alias="DAILY_LOSS_LIMIT")
    max_drawdown_limit: float = Field(default=0.10, alias="MAX_DRAWDOWN_LIMIT")
    max_leverage: float = Field(default=1.5, alias="MAX_LEVERAGE")
    max_gross_exposure: float = Field(default=1.0, alias="MAX_GROSS_EXPOSURE")
    max_net_exposure: float = Field(default=1.0, alias="MAX_NET_EXPOSURE")
    max_sector_exposure: float = Field(default=0.3, alias="MAX_SECTOR_EXPOSURE")
    rebalance_every: int = Field(default=21, alias="REBALANCE_EVERY")
    primary_data_source: str = Field(default="yfinance", alias="PRIMARY_DATA_SOURCE")
    fallback_data_source: str = Field(default="alpaca", alias="FALLBACK_DATA_SOURCE")

    # web auth (disabled by default for local single-user use)
    auth_enabled: bool = Field(default=False, alias="QB_AUTH_ENABLED")
    auth_secret: str = Field(default="", alias="QB_AUTH_SECRET")
    viewer_password: str = Field(default="", alias="QB_VIEWER_PASSWORD")
    trader_password: str = Field(default="", alias="QB_TRADER_PASSWORD")
    admin_password: str = Field(default="", alias="QB_ADMIN_PASSWORD")
    session_ttl_hours: int = Field(default=12, alias="QB_SESSION_TTL_HOURS")
    cookie_secure: bool = Field(default=False, alias="QB_COOKIE_SECURE")

    # observability
    log_json: bool = Field(default=False, alias="QB_LOG_JSON")
    log_level: str = Field(default="INFO", alias="QB_LOG_LEVEL")
    sentry_dsn: str = Field(default="", alias="QB_SENTRY_DSN")

    # server-side cache TTLs (seconds)
    quotes_cache_ttl: float = Field(default=8.0, alias="QB_QUOTES_CACHE_TTL")
    bars_cache_ttl: float = Field(default=30.0, alias="QB_BARS_CACHE_TTL")
    news_cache_ttl: float = Field(default=120.0, alias="QB_NEWS_CACHE_TTL")
    history_cache_ttl: float = Field(default=900.0, alias="QB_HISTORY_CACHE_TTL")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
