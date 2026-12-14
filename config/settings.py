"""Settings configuration module for the trading bot."""

import os
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Immutable configuration settings loaded from environment variables."""

    # Broker API credentials
    broker_api_key: str = ""
    broker_api_secret: str = ""
    broker_access_token: str = ""  # For Zerodha Kite: access token from login flow
    broker_base_url: str = ""

    # Trading mode
    paper_trade: bool = True
    live_trading_enabled: bool = False

    # Risk management
    max_daily_loss: float = 2000.0
    max_concurrent_positions: int = 3

    # Lot sizes
    nifty_lot_size: int = 75
    banknifty_lot_size: int = 35

    # Market hours (IST)
    market_open: time = field(default_factory=lambda: time(9, 15))
    market_close: time = field(default_factory=lambda: time(15, 30))
    no_entry_after: time = field(default_factory=lambda: time(15, 15))

    @property
    def mode(self) -> str:
        """Return the active trading mode as a string."""
        return "LIVE" if self.live_trading_enabled else "PAPER"

    def is_market_open(self, current_time: time) -> bool:
        """Check if market is currently open."""
        return self.market_open <= current_time <= self.market_close

    def is_entry_allowed(self, current_time: time) -> bool:
        """Check if new entries are allowed at current time."""
        return current_time <= self.no_entry_after


def _get_bool(env_var: str, default: bool = False) -> bool:
    """Parse a boolean environment variable.

    Accepts: 'true', '1', 'yes' (case-insensitive) as True.
    Everything else (including missing) is treated as False.
    """
    value = os.getenv(env_var, "").strip().lower()
    if value in ("true", "1", "yes"):
        return True
    if value in ("false", "0", "no", ""):
        return False
    return default


def _get_float(env_var: str, default: float) -> float:
    """Parse a float environment variable with a default fallback."""
    value = os.getenv(env_var)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _get_int(env_var: str, default: int) -> int:
    """Parse an integer environment variable with a default fallback."""
    value = os.getenv(env_var)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _get_time(env_var: str, default: time) -> time:
    """Parse a time environment variable (HH:MM format) with a default fallback."""
    value = os.getenv(env_var)
    if value is None:
        return default
    try:
        parts = value.strip().split(":")
        if len(parts) == 2:
            return time(int(parts[0]), int(parts[1]))
    except (ValueError, IndexError):
        pass
    return default


def load_settings() -> Settings:
    """Load and validate settings from environment variables.

    Loads .env file from the project root if it exists, then
    creates a Settings object with validated values.

    Defaults enforced:
    - PAPER_TRADE=True (default)
    - LIVE_TRADING_ENABLED=False (default)
    """
    # Load .env file if it exists
    env_path = Path(__file__).parent.parent / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path)

    # Create settings with validated types and defaults
    return Settings(
        broker_api_key=os.getenv("BROKER_API_KEY", ""),
        broker_api_secret=os.getenv("BROKER_API_SECRET", ""),
        broker_access_token=os.getenv("BROKER_ACCESS_TOKEN", ""),
        broker_base_url=os.getenv("BROKER_BASE_URL", ""),
        paper_trade=_get_bool("PAPER_TRADE", default=True),
        live_trading_enabled=_get_bool("LIVE_TRADING_ENABLED", default=False),
        max_daily_loss=_get_float("MAX_DAILY_LOSS", default=2000.0),
        max_concurrent_positions=_get_int("MAX_CONCURRENT_POSITIONS", default=3),
        nifty_lot_size=_get_int("NIFTY_LOT_SIZE", default=75),
        banknifty_lot_size=_get_int("BANKNIFTY_LOT_SIZE", default=35),
        market_open=_get_time("MARKET_OPEN", default=time(9, 15)),
        market_close=_get_time("MARKET_CLOSE", default=time(15, 30)),
        no_entry_after=_get_time("NO_ENTRY_AFTER", default=time(15, 15)),
    )


# Module-level singleton for convenience
_settings: Settings | None = None


def get_settings() -> Settings:
    """Get the cached settings instance, loading if necessary."""
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings