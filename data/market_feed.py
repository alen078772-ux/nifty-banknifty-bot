"""Market feed module providing base interface and implementations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Protocol
import logging
import time
import asyncio

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class Candle:
    """Single OHLCV candle data."""
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    instrument: str

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "instrument": self.instrument,
        }


class MarketFeedBase(ABC):
    """Abstract base class for market feed implementations."""

    @abstractmethod
    async def connect(self) -> None:
        """Establish connection to the feed."""
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        """Close connection to the feed."""
        pass

    @abstractmethod
    def get_recent_candles(
        self, instrument: str, lookback: int = 100
    ) -> pd.DataFrame:
        """Retrieve recent candles for an instrument."""
        pass

    @abstractmethod
    async def subscribe(self, instruments: list[str]) -> None:
        """Subscribe to real-time updates for instruments."""
        pass


class SimulatedFeed(MarketFeedBase):
    """Simulated/paper candle feed for testing and paper trading."""

    def __init__(self, seed_data: Optional[dict] = None):
        self._seed_data = seed_data or {}
        self._connected = False
        self._candles: dict[str, list[Candle]] = {}
        self._initialize_seed_data()

    def _initialize_seed_data(self) -> None:
        """Initialize with simulated seed data."""
        np.random.seed(42)
        now = datetime.now()

        for instrument in ["NIFTY", "BANKNIFTY"]:
            candles = []
            base_price = 20000 if instrument == "NIFTY" else 40000

            for i in range(100, 0, -1):
                ts = now - pd.Timedelta(minutes=i)
                # Simulate slightly random walk with some momentum
                noise = np.random.normal(0, base_price * 0.01)
                price = base_price + noise + (i % 10) * 10

                candles.append(Candle(
                    timestamp=ts,
                    open=price * 0.99,
                    high=price * 1.01,
                    low=price * 0.98,
                    close=price,
                    volume=np.random.randint(1000, 5000),
                    instrument=instrument,
                ))

            self._candles[instrument] = candles

    async def connect(self) -> None:
        """Simulate connection."""
        self._connected = True
        logger.info("Simulated feed connected")

    async def disconnect(self) -> None:
        """Simulate disconnection."""
        self._connected = False
        logger.info("Simulated feed disconnected")

    def get_recent_candles(
        self, instrument: str, lookback: int = 100
    ) -> pd.DataFrame:
        """Get recent candles for an instrument."""
        if instrument not in self._candles:
            logger.warning(f"No data for instrument: {instrument}")
            return pd.DataFrame()

        candles = self._candles[instrument][-lookback:]
        return pd.DataFrame([c.to_dict() for c in candles])

    async def subscribe(self, instruments: list[str]) -> None:
        """Simulate subscription."""
        logger.info(f"Subscribed to instruments: {instruments}")

    def update_latest_candle(
        self, instrument: str, candle: Candle
    ) -> None:
        """Update the latest candle (for testing live updates)."""
        if instrument not in self._candles:
            self._candles[instrument] = []
        self._candles[instrument].append(candle)
        # Keep only last 100 candles
        self._candles[instrument] = self._candles[instrument][-100:]


class BrokerWebSocketAdapter(MarketFeedBase):
    """Broker WebSocket adapter slot for live market data.

    No hardcoded credentials - expects configuration via Settings.
    """

    def __init__(self, api_key: str = "", base_url: str = ""):
        self.api_key = api_key
        self.base_url = base_url
        self._connected = False
        self._websocket = None

    async def connect(self) -> None:
        """Connect to broker WebSocket."""
        if not self.api_key:
            raise ValueError("API key required for broker connection")
        if not self.base_url:
            raise ValueError("Base URL required for broker connection")

        logger.info(f"Connecting to broker WebSocket: {self.base_url}")
        # Placeholder for actual WebSocket connection
        self._connected = True

    async def disconnect(self) -> None:
        """Disconnect from broker WebSocket."""
        self._connected = False
        if self._websocket:
            await self._websocket.close()
        logger.info("Broker WebSocket disconnected")

    def get_recent_candles(
        self, instrument: str, lookback: int = 100
    ) -> pd.DataFrame:
        """Fetch recent candles via REST/WS."""
        if not self._connected:
            raise RuntimeError("Not connected to broker")
        # Placeholder implementation
        logger.warning(f"BrokerREST not fully implemented for {instrument}")
        return pd.DataFrame()

    async def subscribe(self, instruments: list[str]) -> None:
        """Subscribe to real-time candle updates."""
        if not self._connected:
            raise RuntimeError("Not connected to broker")

        logger.info(f"Subscribing to: {instruments}")
        # Placeholder for actual subscription logic
        pass


class BrokerRESTAdapter:
    """Broker REST API adapter slot for historical data and order placement.

    No hardcoded credentials - expects configuration via Settings.
    """

    def __init__(self, api_key: str = "", api_secret: str = "", base_url: str = ""):
        self.api_key = api_key
        self.api_secret = api_secret
        self.base_url = base_url
        self._session = None

    def _get_auth_headers(self) -> dict:
        """Generate authentication headers."""
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def get_historical_candles(
        self, instrument: str, interval: str = "5min", lookback: int = 100
    ) -> pd.DataFrame:
        """Fetch historical candles from broker REST API."""
        if not self.api_key:
            raise ValueError("API key required for broker connection")

        # Placeholder implementation
        logger.warning(f"BrokerREST not fully implemented for {instrument}")
        return pd.DataFrame()

    async def get_ltp(self, instrument: str) -> float:
        """Get Live Traded Price (LTP) for an instrument."""
        if not self.api_key:
            raise ValueError("API key required")
        # Placeholder
        logger.warning(f"get_ltp not fully implemented for {instrument}")
        return 0.0

    async def fetch_candles(
        self, instrument: str, interval: str = "5min", count: int = 100
    ) -> pd.DataFrame:
        """Fetch candles for live market data."""
        if not self.api_key:
            raise ValueError("API key required")
        # Placeholder
        logger.warning(f"fetch_candles not fully implemented for {instrument}")
        return pd.DataFrame()

    async def get_orders(self) -> list[dict]:
        """Fetch current orders."""
        # Placeholder
        return []

    async def get_positions(self) -> list[dict]:
        """Fetch current positions."""
        # Placeholder
        return []