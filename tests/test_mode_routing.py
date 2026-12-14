#!/usr/bin/env python3
"""Unit tests for trading mode routing and credential validation.

Tests verify correct adapter selection based on PAPER_TRADE and LIVE_TRADING_ENABLED flags,
and that missing credentials cause safe fallback to paper mode.

Run with: pytest tests/test_mode_routing.py -v
"""

import os
import pytest
from unittest.mock import patch, MagicMock

from config.settings import Settings, get_settings
from main import _validate_live_trading_credentials, _select_adapters


class TestCredentialValidation:
    """Tests for credential validation logic."""

    def test_paper_mode_no_credentials_required(self):
        """Paper mode should succeed without any credentials."""
        settings = Settings(
            paper_trade=True,
            live_trading_enabled=False,
        )
        result = _validate_live_trading_credentials(settings)
        assert result is True

    def test_live_mode_missing_api_key(self):
        """Live mode should fail without API key."""
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=True,
            broker_api_key="",
            broker_access_token="some_token",
        )
        result = _validate_live_trading_credentials(settings)
        assert result is False

    def test_live_mode_missing_access_token(self):
        """Live mode should fail without access token."""
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=True,
            broker_api_key="some_key",
            broker_access_token="",
        )
        result = _validate_live_trading_credentials(settings)
        assert result is False

    def test_live_mode_missing_both_credentials(self):
        """Live mode should fail without both credentials."""
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=True,
            broker_api_key="",
            broker_access_token="",
        )
        result = _validate_live_trading_credentials(settings)
        assert result is False

    def test_live_mode_with_all_credentials(self):
        """Live mode should succeed with all required credentials."""
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=True,
            broker_api_key="test_key",
            broker_access_token="test_token",
        )
        result = _validate_live_trading_credentials(settings)
        assert result is True

    def test_paper_true_live_true_fallback(self):
        """PAPER_TRADE=True with LIVE_TRADING_ENABLED=True should accept."""
        settings = Settings(
            paper_trade=True,
            live_trading_enabled=True,
            broker_api_key="",
            broker_access_token="",
        )
        result = _validate_live_trading_credentials(settings)
        assert result is True


class TestAdapterSelection:
    """Tests for adapter selection based on mode."""

    @pytest.mark.asyncio
    async def test_paper_mode_selects_simulated_feed(self):
        """Paper mode should select SimulatedFeed."""
        settings = Settings(
            paper_trade=True,
            live_trading_enabled=False,
        )
        market_feed, order_manager = _select_adapters(settings)

        from data.market_feed import SimulatedFeed
        from execution.order_manager import OrderManager

        assert isinstance(market_feed, SimulatedFeed)
        assert isinstance(order_manager, OrderManager)
        assert order_manager.paper_trade is True

    @pytest.mark.asyncio
    async def test_live_mode_selects_kite_feed_and_adapter(self):
        """Live mode should select ZerodhaKiteFeed and ZerodhaKiteOrderAdapter."""
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=True,
            broker_api_key="test_key",
            broker_access_token="test_token",
        )
        market_feed, order_manager = _select_adapters(settings)

        from data.market_feed import ZerodhaKiteFeed
        from execution.order_manager import ZerodhaKiteOrderAdapter

        assert isinstance(market_feed, ZerodhaKiteFeed)
        assert isinstance(order_manager, ZerodhaKiteOrderAdapter)
        assert order_manager.paper_trade is False
        assert order_manager.live_trading_enabled is True

    @pytest.mark.asyncio
    async def test_paper_false_live_false_fallback_to_paper(self):
        """PAPER_TRADE=False with LIVE_TRADING_ENABLED=False should fallback to paper."""
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=False,
        )
        market_feed, order_manager = _select_adapters(settings)

        from data.market_feed import SimulatedFeed
        from execution.order_manager import OrderManager

        assert isinstance(market_feed, SimulatedFeed)
        assert isinstance(order_manager, OrderManager)
        assert order_manager.paper_trade is True


class TestSettingsLoading:
    """Tests for settings loading from environment."""

    def test_settings_defaults(self):
        """Test default values are correct."""
        settings = Settings()

        assert settings.paper_trade is True
        assert settings.live_trading_enabled is False
        assert settings.mode == "PAPER"
        assert settings.max_daily_loss == 2000.0
        assert settings.max_concurrent_positions == 3
        assert settings.nifty_lot_size == 75
        assert settings.banknifty_lot_size == 35

    def test_is_market_open(self):
        """Test market open check."""
        from datetime import time
        settings = Settings()

        assert settings.is_market_open(time(8, 0)) is False  # Before market
        assert settings.is_market_open(time(9, 15)) is True  # At open
        assert settings.is_market_open(time(12, 0)) is True  # During market
        assert settings.is_market_open(time(15, 30)) is True  # At close
        assert settings.is_market_open(time(16, 0)) is False  # After close

    def test_is_entry_allowed(self):
        """Test entry allowed check."""
        from datetime import time
        settings = Settings()

        assert settings.is_entry_allowed(time(10, 0)) is True
        assert settings.is_entry_allowed(time(15, 14)) is True  # Before 15:15
        assert settings.is_entry_allowed(time(15, 15)) is False  # At 15:15 (cutoff)
        assert settings.is_entry_allowed(time(16, 0)) is False  # After cutoff


class TestSafetyChecks:
    """Integration tests for safety checks."""

    @pytest.mark.asyncio
    async def test_end_to_end_paper_mode(self):
        """Test full paper mode flow."""
        settings = Settings(paper_trade=True, live_trading_enabled=False)

        # Validate credentials
        assert _validate_live_trading_credentials(settings) is True

        # Select adapters
        market_feed, order_manager = _select_adapters(settings)

        # Verify paper mode
        assert order_manager.paper_trade is True

        # Test connect/disconnect (simulated should work)
        await market_feed.connect()
        await market_feed.disconnect()

    @pytest.mark.asyncio
    async def test_live_mode_requires_credentials(self):
        """Test that live mode without credentials is blocked."""
        # Missing credentials
        settings = Settings(
            paper_trade=False,
            live_trading_enabled=True,
            broker_api_key="",
            broker_access_token="",
        )

        # Validation should fail
        assert _validate_live_trading_credentials(settings) is False

        # Should fallback to paper mode adapters
        market_feed, order_manager = _select_adapters(settings)

        from data.market_feed import SimulatedFeed
        from execution.order_manager import OrderManager

        assert isinstance(market_feed, SimulatedFeed)
        assert isinstance(order_manager, OrderManager)


# Test that we can import without errors
def test_imports():
    """Verify all key modules import correctly."""
    from config.settings import Settings, get_settings
    from data.market_feed import SimulatedFeed, ZerodhaKiteFeed
    from execution.order_manager import OrderManager, ZerodhaKiteOrderAdapter
    from risk.risk_guard import RiskGuard
    from strategy.signal_engine import SignalEngine
    from strategy.option_selector import OptionSelector

    # Verify types
    settings = Settings()
    assert isinstance(settings, Settings)

    feed = SimulatedFeed()
    assert isinstance(feed, SimulatedFeed)

    om = OrderManager()
    assert isinstance(om, OrderManager)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])