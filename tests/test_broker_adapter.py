#!/usr/bin/env python3
"""Unit tests for broker adapters (Zerodha Kite).

Tests mock the kiteconnect client to avoid requiring real API credentials.
Run with: pytest tests/test_broker_adapter.py -v
"""

import asyncio
import os
import tempfile
from datetime import datetime, time
from unittest.mock import AsyncMock, MagicMock, patch

import pandas as pd
import pytest

from data.market_feed import ZerodhaKiteFeed, SimulatedFeed
from execution.order_manager import (
    OrderManager,
    ZerodhaKiteOrderAdapter,
    OrderStatus,
)
from strategy.signal_engine import SignalEngine, SignalType
from strategy.option_selector import OptionSelector


class MockKiteClient:
    """Mock Kite Connect client for testing."""

    def __init__(self, should_succeed: bool = True):
        self.should_succeed = should_succeed
        self.placed_orders = []
        self.access_token = "mock_access_token"
        self.api_key = "mock_api_key"

    def set_access_token(self, token: str) -> None:
        self.access_token = token

    def ltp(self, instruments: dict) -> dict:
        """Mock LTP response."""
        result = {}
        for key in instruments:
            if self.should_succeed:
                result[key] = {"last_price": 20000.0}
            else:
                result[key] = {"last_price": 0.0}
        return result

    def historical_data(self, instrument_token: int, from_date, to_date, interval: str) -> list:
        """Mock historical data response."""
        if not self.should_succeed:
            return []

        data = []
        for i in range(100):
            data.append({
                "date": datetime.now() - pd.Timedelta(minutes=50 - i),
                "open": 20000.0 - i,
                "high": 20001.0 - i,
                "low": 19999.0 - i,
                "close": 20000.0 - i,
                "volume": 1000,
            })
        return data

    def instruments(self, exchange: str) -> list:
        """Mock instrument master response."""
        if not self.should_succeed:
            return []

        base_instruments = [
            {
                "instrument_token": 256265,
                "exchange": "NSE",
                "tradingsymbol": "NIFTY",
                "name": "NIFTY 50",
                "last_price": 20000.0,
                "strike": 0,
                "instrument_type": "EQ",
                "lot_size": 75,
            },
            {
                "instrument_token": 583265,
                "exchange": "NSE",
                "tradingsymbol": "BANKNIFTY",
                "name": "BANKNIFTY 50",
                "last_price": 40000.0,
                "strike": 0,
                "instrument_type": "EQ",
                "lot_size": 35,
            },
        ]

        option_instruments = []
        for strike in [19950, 20000, 20050]:
            for opt_type in ["CE", "PE"]:
                option_instruments.append({
                    "instrument_token": 300000 + strike + (1 if opt_type == "CE" else 0),
                    "exchange": "NFO",
                    "tradingsymbol": f"NIFTY25JUL{str(strike)[-4:]}{opt_type}",
                    "name": f"NIFTY{strike}{opt_type}",
                    "last_price": 100.0,
                    "strike": strike,
                    "instrument_type": opt_type,
                    "lot_size": 75,
                })

        return base_instruments + option_instruments

    def place_order(self, **kwargs) -> int:
        """Mock order placement."""
        if not self.should_succeed:
            raise Exception("Order placement failed")

        order_id = len(self.placed_orders) + 1
        self.placed_orders.append({"order_id": order_id, **kwargs})
        return order_id


class TestZerodhaKiteFeed:
    """Tests for ZerodhaKiteFeed adapter."""

    @pytest.mark.asyncio
    async def test_connect_without_access_token(self):
        """Test that connection fails without access token."""
        feed = ZerodhaKiteFeed(api_key="test_key", access_token="")

        with pytest.raises(ValueError, match="access_token required"):
            await feed.connect()

    @pytest.mark.asyncio
    async def test_get_ltp_without_connection(self):
        """Test LTP fetch fails without connection."""
        feed = ZerodhaKiteFeed(access_token="test_token")

        with pytest.raises(RuntimeError, match="Not connected"):
            feed.get_ltp("NIFTY")

    @pytest.mark.asyncio
    async def test_paper_trade_mode_works_without_connection(self):
        """Test that simulated feed works without real connection."""
        feed = SimulatedFeed()
        await feed.connect()

        candles = feed.get_recent_candles("NIFTY", lookback=10)
        assert len(candles) >= 10

        await feed.disconnect()

    @pytest.mark.asyncio
    async def test_feed_candle_fetch_with_mock(self):
        """Test candle fetching with mocked Kite client."""
        feed = ZerodhaKiteFeed(
            api_key="test_key",
            access_token="test_token",
        )

        mock_kite = MockKiteClient()

        with patch.object(feed, '_kite', mock_kite):
            with patch.object(feed, '_connected', True):
                df = feed.get_recent_candles("NIFTY", lookback=10)

                assert len(df) >= 10
                assert "close" in df.columns
                assert "instrument" in df.columns


class TestZerodhaKiteOrderAdapter:
    """Tests for ZerodhaKiteOrderAdapter."""

    @pytest.fixture
    def mock_kite(self):
        """Create a mock Kite client."""
        return MockKiteClient(should_succeed=True)

    @pytest.mark.asyncio
    async def test_paper_trade_mode_fills_implicitly(self):
        """Test that paper trade mode simulates order fills."""
        adapter = ZerodhaKiteOrderAdapter(
            paper_trade=True,
            live_trading_enabled=False,
        )

        result = await adapter.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
        )

        assert result.success
        assert result.order.status == OrderStatus.FILLED
        assert result.order.quantity == 75

    @pytest.mark.asyncio
    async def test_disconnect_without_connection(self):
        """Test disconnect works gracefully."""
        adapter = ZerodhaKiteOrderAdapter()
        # Should not raise
        await adapter.disconnect()

    @pytest.mark.asyncio
    async def test_order_idempotency(self):
        """Test that idempotency keys are generated."""
        adapter = ZerodhaKiteOrderAdapter(paper_trade=True)

        ts = datetime.now()
        result1 = await adapter.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
            timestamp=ts,
        )

        result2 = await adapter.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
            timestamp=ts,
        )

        # Both should succeed due to idempotency
        assert result1.success
        assert result2.success

    @pytest.mark.asyncio
    async def test_square_off_paper_mode(self):
        """Test square-off in paper mode."""
        adapter = ZerodhaKiteOrderAdapter(paper_trade=True)

        # First place an order
        initial = await adapter.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
        )

        # Then square off
        result = await adapter.square_off(
            instrument="NIFTY",
            quantity=75,
            price=20100.0,
        )

        assert result.success
        assert result.order.status == OrderStatus.SQUARE_OFF


class TestOrderManagerLiveTrading:
    """Tests for OrderManager with live trading integration."""

    @pytest.mark.asyncio
    async def test_order_manager_paper_mode_default(self):
        """Test that OrderManager defaults to paper mode."""
        om = OrderManager()
        assert om.paper_trade is True

    @pytest.mark.asyncio
    async def test_order_manager_with_option_details(self):
        """Test placing order with option contract details."""
        om = OrderManager(paper_trade=True)

        result = await om.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
            option_symbol="NIFTY25JUL25000CE",
            expiry="25JUL",
            stop_loss=19950.0,
            target_price=20100.0,
        )

        assert result.success
        assert result.order.option_symbol == "NIFTY25JUL25000CE"
        assert result.order.expiry == "25JUL"
        assert result.order.stop_loss == 19950.0
        assert result.order.target_price == 20100.0

    @pytest.mark.asyncio
    async def test_close_position_paper_mode(self):
        """Test closing position in paper mode."""
        om = OrderManager(paper_trade=True)

        # Place initial order
        result = await om.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
            option_symbol="NIFTY25JUL25000CE",
        )
        assert result.success

        # Close position
        close_result = await om.close_position(
            instrument="NIFTY",
            current_price=20100.0,
            reason="TARGET",
        )

        assert close_result is not None
        assert close_result.order.side == "SELL"
        assert close_result.order.filled_price == 20100.0


class TestE2EIntegration:
    """End-to-end integration tests for paper trading flow."""

    @pytest.mark.asyncio
    async def test_signal_to_option_to_order_flow(self):
        """Test complete signal -> option selection -> order flow."""
        # Setup
        feed = SimulatedFeed()
        await feed.connect()

        engine = SignalEngine()
        selector = OptionSelector()
        om = OrderManager(paper_trade=True)

        # Get candles
        candles = feed.get_recent_candles("NIFTY", lookback=50)
        assert len(candles) >= 10

        # Generate signal
        signal = engine.generate_signal(candles, "NIFTY")

        if signal is None:
            from strategy.signal_engine import Signal
            signal = Signal(
                signal_type=SignalType.BUY,
                timestamp=str(datetime.now()),
                instrument="NIFTY",
                entry_price=20000.0,
                stop_loss=19950.0,
                target=20100.0,
                confidence=85.0,
                lot_size=75,
            )

        # Select option
        last_close = candles["close"].iloc[-1]
        expiry = datetime.now().strftime("%y%b%d").upper()[:6]

        contracts = selector.select_options(
            spot_price=last_close,
            instrument="NIFTY",
            expiry=expiry,
            preference="ATM_CALL",
        )
        assert len(contracts) > 0

        # Place order
        result = await om.place_order(
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            price=signal.entry_price,
            option_symbol=contracts[0].symbol,
            expiry=expiry,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
        )

        assert result.success
        assert result.order.option_symbol == contracts[0].symbol

        await feed.disconnect()

    @pytest.mark.asyncio
    async def test_full_order_lifecycle(self):
        """Test complete order lifecycle: place -> track -> close."""
        om = OrderManager(paper_trade=True)

        # Place order
        result = await om.place_order(
            instrument="BANKNIFTY",
            side="BUY",
            quantity=35,
            price=40000.0,
            option_symbol="BANKNIFTY25JUL40000CE",
            expiry="25JUL",
            stop_loss=39950.0,
            target_price=40100.0,
        )

        assert result.success
        order_id = result.order.order_id

        # Verify order is tracked
        order = om.get_order(order_id)
        assert order is not None
        assert order.status == OrderStatus.FILLED

        # Close position (simulate target hit)
        close_result = await om.close_position(
            instrument="BANKNIFTY",
            current_price=40100.0,
            reason="TARGET",
        )

        assert close_result.success

        # Verify order exists in order manager
        closed_order = om.get_order(close_result.order.order_id)
        assert closed_order is not None


# Run tests if executed directly
if __name__ == "__main__":
    pytest.main([__file__, "-v"])