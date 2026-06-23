from functools import cached_property

from .backtest.engine import BacktestEngine
from .data.pipeline import DataPipeline
from .db.repository import QuantBotRepository
from .execution.router import OrderRouter
from .portfolio.allocator import PortfolioAllocator
from .risk.engine import RiskEngine
from .settings import Settings, get_settings
from .state import QuantBotStateStore
from .state.store import FALLBACK_STATE_FILE
from .strategies.registry import StrategyRegistry


class QuantBotApp:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.data_pipeline = DataPipeline(self.settings)
        self.strategy_registry = StrategyRegistry()
        self.risk_engine = RiskEngine(self.settings)
        self.portfolio_allocator = PortfolioAllocator(self.risk_engine)
        self.state_store = QuantBotStateStore(self.settings.redis_url, fallback_path=FALLBACK_STATE_FILE)
        self.backtest_engine = BacktestEngine(self.settings)
        self.order_router = OrderRouter(self.settings)

    @cached_property
    def repository(self) -> QuantBotRepository:
        return QuantBotRepository(self.settings.database_url)

    def describe(self) -> dict[str, object]:
        return {
            "environment": self.settings.environment,
            "paper_trading": self.settings.paper_trading,
            "strategies": self.strategy_registry.names(),
            "strategy_catalog": self.strategy_registry.catalog(),
            "data_sources": self.data_pipeline.sources(),
            "data_catalog": self.data_pipeline.source_catalog(),
            "data_hierarchy": self.data_pipeline.hierarchy(),
            "rebalance_every": self.settings.rebalance_every,
            "risk_limits": self.risk_engine.risk_limits(),
            "portfolio_allocator": self.portfolio_allocator.__class__.__name__,
            "state_store": self.state_store.__class__.__name__,
            "execution_venue": self.order_router.venue(),
            "backtest_engine": self.backtest_engine.describe(),
            "database_url": self.settings.database_url,
        }
