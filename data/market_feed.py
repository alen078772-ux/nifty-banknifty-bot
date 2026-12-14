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


class ZerodhaKiteFeed(MarketFeedBase):
    """Live market feed adapter for Zerodha Kite Connect API.

    Provides real-time LTP and historical candle data for NIFTY/BANKNIFTY
    and option contracts.

    Usage:
        feed = ZerodhaKiteFeed(access_token="your_token")
        await feed.connect()
        df = feed.get_recent_candles("NIFTY")
        ltp = feed.get_ltp("NIFTY")
    """

    def __init__(
        self,
        api_key: str = "",
        api_secret: str = "",
        access_token: str = "",
        base_url: str = "https://api.kite.trade",
        paper_trade: bool = False,
    ):
        self.api_key = api_key
        self.api_secret = api_secret
        self.access_token = access_token
        self.base_url = base_url
        self.paper_trade = paper_trade
        self._connected = False
        self._kite = None
        self._instrument_tokens: dict[str, int] = {}

    async def connect(self) -> None:
        """Initialize connection to Kite Connect API."""
        if self.paper_trade:
            logger.info("KiteFeed in paper mode - using simulated data")
            self._connected = True  # Mark as connected for test compatibility
            return

        if not self.access_token:
            raise ValueError("access_token required for live trading")

        try:
            # Import kiteconnect here to allow optional dependency
            from kiteconnect import KiteConnect

            self._kite = KiteConnect(api_key=self.api_key)
            self._kite.set_access_token(self.access_token)
            self._connected = True
            logger.info("Connected to Zerodha Kite Connect API")

            # Load instrument tokens for NIFTY/BANKNIFTY
            await self._load_instrument_tokens()

        except ImportError:
            raise ImportError(
                "kiteconnect package required. Install with: pip install kiteconnect"
            )
        except Exception as e:
            logger.error(f"Failed to connect to Kite Connect: {e}")
            raise

    async def _load_instrument_tokens(self) -> None:
        """Load instrument tokens from Kite's instrument master."""
        if not self._connected:
            return

        try:
            # Get NSE instrument tokens
            instruments = self._kite.instruments("NSE")
            for inst in instruments:
                if inst["tradingsymbol"] in ("NIFTY", "BANKNIFTY"):
                    self._instrument_tokens[inst["tradingsymbol"]] = inst["instrument_token"]
            logger.info(f"Loaded instrument tokens: {self._instrument_tokens}")
        except Exception as e:
            logger.warning(f"Could not load instrument tokens: {e}")

    async def disconnect(self) -> None:
        """Disconnect from Kite Connect."""
        self._connected = False
        self._kite = None
        logger.info("Disconnected from Zerodha Kite Connect")

    def get_recent_candles(
        self, instrument: str, lookback: int = 100, interval: str = "5minute"
    ) -> pd.DataFrame:
        """Fetch recent candles for an instrument via Kite Connect.

        Args:
            instrument: Trading symbol (NIFTY, BANKNIFTY, or option symbol)
            lookback: Number of candles to fetch
            interval: Candle interval (5minute, 15minute, etc.)

        Returns:
            DataFrame with OHLCV columns
        """
        if not self._connected:
            raise RuntimeError("Not connected to Kite Connect")

        if instrument not in self._instrument_tokens:
            # Try direct option symbol lookup
            token = self._get_instrument_token(instrument)
            if token is None:
                logger.warning(f"No token found for {instrument}")
                return pd.DataFrame()

        try:
            token = self._get_instrument_token(instrument)
            candles = self._kite.historical_data(
                instrument_token=token,
                from_date=datetime.now() - pd.Timedelta(days=7),
                to_date=datetime.now(),
                interval=interval,
            )

            df = pd.DataFrame(candles)
            if not df.empty:
                df["instrument"] = instrument
                df["close"] = df["close"].astype(float)
                df["open"] = df["open"].astype(float)
                df["high"] = df["high"].astype(float)
                df["low"] = df["low"].astype(float)
                df["volume"] = df["volume"].astype(float)

            return df.tail(lookback)

        except Exception as e:
            logger.error(f"Error fetching candles for {instrument}: {e}")
            return pd.DataFrame()

    def _get_instrument_token(self, symbol: str) -> Optional[int]:
        """Get instrument token for a symbol (index or option)."""
        if symbol in self._instrument_tokens:
            return self._instrument_tokens[symbol]

        if self._kite is None:
            return None

        try:
            # For options, we need to find the symbol in the instrument master
            exchange = "NSE" if "NIFTY" in symbol or "BANK" in symbol else "NFO"
            instruments = self._kite.instruments(exchange)

            for inst in instruments:
                if inst["tradingsymbol"] == symbol:
                    return inst["instrument_token"]

        except Exception as e:
            logger.warning(f"Error finding token for {symbol}: {e}")

        return None

    def get_ltp(self, instrument: str) -> float:
        """Get Latest Traded Price (LTP) for an instrument.

        Args:
            instrument: Trading symbol (NIFTY, BANKNIFTY, or option symbol)

        Returns:
            Current LTP as float, or 0.0 if not available
        """
        if not self._connected:
            raise RuntimeError("Not connected to Kite Connect")

        try:
            token = self._get_instrument_token(instrument)
            if token is None:
                logger.warning(f"No token for {instrument}")
                return 0.0

            ltp_data = self._kite.ltp(instrument)
            if instrument in ltp_data:
                return float(ltp_data[instrument]["last_price"])

        except Exception as e:
            logger.error(f"Error fetching LTP for {instrument}: {e}")

        return 0.0

    def get_option_ltp(self, symbol: str) -> float:
        """Get LTP for a specific option contract.

        Args:
            symbol: Full option symbol (e.g., NIFTY25JUL25000CE)

        Returns:
            Current LTP as float
        """
        return self.get_ltp(symbol)

    async def subscribe(self, instruments: list[str]) -> None:
        """Subscribe to real-time market data streams."""
        if not self._connected:
            raise RuntimeError("Not connected to Kite Connect")

        try:
            tokens = []
            for inst in instruments:
                token = self._get_instrument_token(inst)
                if token:
                    tokens.append(token)

            if tokens:
                logger.info(f"Subscribing to tokens: {tokens}")
                # In production, would use WebSocket for live streams
                # For now, this is a placeholder for WebSocket setup

        except Exception as e:
            logger.error(f"Subscription error: {e}")

    def get_option_chain(
        self,
        spot_price: float,
        expiry: str,
        instrument: str = "NIFTY",
    ) -> dict:
        """Get option chain data for a specific expiry.

        Args:
            spot_price: Current spot price
            expiry: Expiry date in YYMMDD format
            instrument: Base instrument (NIFTY or BANKNIFTY)

        Returns:
            Dict with CE and PE option data
        """
        if not self._connected:
            raise RuntimeError("Not connected to Kite Connect")

        try:
            # Get all option instruments for this expiry
            exchange = "NFO"
            instruments = self._kite.instruments(exchange)

            chain = {"CE": [], "PE": []}
            for inst in instruments:
                if inst["instrument_type"] in ("CE", "PE"):
                    if expiry in inst["tradingsymbol"]:
                        option_data = {
                            "symbol": inst["tradingsymbol"],
                            "strike": inst["strike"],
                            "type": inst["instrument_type"],
                            "lot_size": inst["lot_size"],
                            "ltp": self.get_ltp(inst["tradingsymbol"]),
                        }
                        chain[inst["instrument_type"]].append(option_data)

            return chain

        except Exception as e:
            logger.error(f"Error fetching option chain: {e}")
            return {"CE": [], "PE": []}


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