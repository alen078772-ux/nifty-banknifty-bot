"""Tests for risk guard."""

import pytest
from datetime import time, datetime

from risk.risk_guard import RiskGuard, Position


class TestRiskGuard:
    """Tests for risk management."""

    @pytest.fixture
    def risk_guard(self):
        return RiskGuard(
            max_daily_loss=2000.0,
            max_concurrent_positions=3,
            nifty_lot_size=75,
            banknifty_lot_size=35,
        )

    @pytest.fixture
    def sample_position(self):
        return Position(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=15000.0,
            current_price=15010.0,
            timestamp=datetime.now(),
        )

    def test_get_lot_size_nifty(self, risk_guard):
        """Test lot size for NIFTY."""
        assert risk_guard.get_lot_size("NIFTY") == 75

    def test_get_lot_size_banknifty(self, risk_guard):
        """Test lot size for BANKNIFTY."""
        assert risk_guard.get_lot_size("BANKNIFTY") == 35

    def test_is_market_open(self, risk_guard):
        """Test market open check."""
        assert risk_guard.is_market_open(time(10, 0)) is True
        assert risk_guard.is_market_open(time(9, 15)) is True  # At open
        assert risk_guard.is_market_open(time(15, 30)) is True  # At close
        assert risk_guard.is_market_open(time(8, 0)) is False  # Before open
        assert risk_guard.is_market_open(time(16, 0)) is False  # After close

    def test_is_trading_halted_daily_loss(self, risk_guard):
        """Test trading halt on daily loss limit."""
        assert risk_guard.is_trading_halted is False

        # Simulate loss
        risk_guard.daily_stats.gross_loss = -2500.0

        assert risk_guard.check_daily_loss_limit() is True
        assert risk_guard.is_trading_halted is True

    def test_can_open_position_max_positions(self, risk_guard, sample_position):
        """Test position limit enforcement."""
        # Add max positions
        for i in range(3):
            risk_guard.positions[f"NIFTY{i}"] = sample_position

        allowed, reason = risk_guard.can_open_position("NIFTY1", time(10, 0))
        assert allowed is False
        assert "Max concurrent positions" in reason

    def test_can_open_position_duplicate_instrument(self, risk_guard, sample_position):
        """Test duplicate instrument prevention."""
        risk_guard.positions["NIFTY"] = sample_position

        allowed, reason = risk_guard.can_open_position("NIFTY", time(10, 0))
        assert allowed is False
        assert "Already have position" in reason

    def test_can_open_position_after_cutoff(self, risk_guard):
        """Test no entry after cutoff time."""
        allowed, reason = risk_guard.can_open_position("NIFTY", time(15, 20))
        assert allowed is False
        assert "Entry time has passed" in reason

    def test_position_unrealized_pnl(self, sample_position):
        """Test PnL calculation for position."""
        # Positive PnL
        sample_position.current_price = 15020.0
        assert sample_position.unrealized_pnl == 75 * 20

        # Negative PnL
        sample_position.current_price = 14990.0
        assert sample_position.unrealized_pnl == 75 * (-10)

    def test_daily_stats_net_pnl(self, risk_guard):
        """Test daily statistics calculation."""
        risk_guard.daily_stats.gross_profit = 5000.0
        risk_guard.daily_stats.gross_loss = -2000.0

        assert risk_guard.daily_stats.net_pnl == 3000.0
        assert risk_guard.daily_stats.daily_loss == 2000.0

    def test_update_position(self, risk_guard, sample_position):
        """Test position update."""
        result = risk_guard.update_position(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=15000.0,
            order_id="test123",
        )

        assert result is True
        assert "NIFTY" in risk_guard.positions
        assert risk_guard.current_positions == 1

    def test_close_position(self, risk_guard, sample_position):
        """Test position close."""
        risk_guard.positions["NIFTY"] = sample_position

        closed = risk_guard.close_position("NIFTY", 15100.0)

        assert closed is not None
        assert "NIFTY" not in risk_guard.positions
        assert closed.unrealized_pnl == 7500.0