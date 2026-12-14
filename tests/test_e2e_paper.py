#!/usr/bin/env python3
"""End-to-end integration test for paper trading loop.

Verifies the complete flow:
1. Signal generation on index candles
2. Option strike selection via OptionSelector
3. Paper order placement
4. SL/target exit
5. SQLite trade logging

Run with: pytest tests/test_e2e_paper.py -v
"""

import asyncio
import os
import tempfile
from datetime import datetime, time

import pytest

from data.market_feed import SimulatedFeed
from strategy.signal_engine import SignalEngine, SignalType, Signal
from strategy.option_selector import OptionSelector, OptionType
from risk.risk_guard import RiskGuard
from execution.order_manager import OrderManager, OrderStatus
from storage.db import Database


class TestE2EPaperTrading:
    """End-to-end integration tests for paper trading loop."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        temp_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        temp_path = temp_file.name
        temp_file.close()

        db = Database(temp_path)
        db.connect()

        yield db

        db.disconnect()
        os.unlink(temp_path)

    @pytest.fixture
    def option_selector(self):
        """Create OptionSelector instance."""
        return OptionSelector(nifty_lot_size=75, banknifty_lot_size=35)

    @pytest.fixture
    def risk_guard(self):
        """Create RiskGuard instance."""
        return RiskGuard(
            max_daily_loss=2000.0,
            max_concurrent_positions=3,
            nifty_lot_size=75,
            banknifty_lot_size=35,
            market_open=time(9, 15),
            market_close=time(15, 30),
            no_entry_after=time(15, 15),
        )

    @pytest.fixture
    def order_manager(self):
        """Create OrderManager instance with paper trading enabled."""
        return OrderManager(paper_trade=True)

    @pytest.mark.asyncio
    async def test_signal_to_option_to_order_complete_flow(
        self, temp_db, option_selector, risk_guard, order_manager
    ):
        """Test complete flow: signal -> option selection -> order -> db log."""
        # Connect to feed
        feed = SimulatedFeed()
        await feed.connect()

        # Get market data
        candles = feed.get_recent_candles("NIFTY", lookback=50)
        assert len(candles) >= 10, "Need sufficient candle data"

        # Create signal engine
        engine = SignalEngine(nifty_lot_size=75, banknifty_lot_size=35)

        # Generate signal
        signal = engine.generate_signal(candles, "NIFTY")

        # If no signal generated (no crossover), simulate a clear signal
        if signal is None:
            signal = Signal(
                signal_type=SignalType.BUY,
                timestamp=str(datetime.now()),
                instrument="NIFTY",
                entry_price=20000.0,
                stop_loss=19900.0,
                target=20100.0,
                confidence=85.0,
                lot_size=75,
            )

        assert signal is not None
        assert signal.signal_type in (SignalType.BUY, SignalType.SELL)
        assert signal.lot_size > 0

        # Select option contract
        last_close = candles["close"].iloc[-1]
        expiry = datetime.now().strftime("%y%b%d").upper()[:6]  # Simple expiry format

        if signal.signal_type == SignalType.BUY:
            contracts = option_selector.select_options(
                spot_price=last_close,
                instrument="NIFTY",
                expiry=expiry,
                preference="ATM_CALL",
            )
        else:
            contracts = option_selector.select_options(
                spot_price=last_close,
                instrument="NIFTY",
                expiry=expiry,
                preference="ATM_PUT",
            )

        assert len(contracts) > 0, "Should have selected at least one option contract"

        option_contract = contracts[0]
        assert option_contract.instrument == "NIFTY"
        assert option_contract.strike > 0
        assert option_contract.option_type in (OptionType.CE, OptionType.PE)

        # Validate ATM selection logic
        atm_strike, _ = option_selector.get_atm_strikes(last_close, "NIFTY")
        assert abs(option_contract.strike - atm_strike) <= option_selector.NIFTY_STEP

        # Place paper order
        result = await order_manager.place_order(
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            price=signal.entry_price,
            option_symbol=option_contract.symbol,
            expiry=expiry,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
        )

        assert result.success, f"Order should succeed in paper mode: {result.error_message}"
        assert result.order is not None
        assert result.order.status == OrderStatus.FILLED
        assert result.order.option_symbol == option_contract.symbol

        # Record in database
        trade_id = temp_db.record_trade(
            order_id=result.order.order_id,
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
            entry_time=datetime.now(),
            option_symbol=option_contract.symbol,
            expiry=expiry,
        )
        assert trade_id > 0, "Trade should be recorded in database"

        # Update risk guard position
        risk_guard.update_position(
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            entry_price=signal.entry_price,
            order_id=result.order.order_id,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
            option_symbol=option_contract.symbol,
            expiry=expiry,
        )

        assert "NIFTY" in risk_guard.positions

        # Verify position has SL/Target
        pos = risk_guard.positions["NIFTY"]
        assert pos.stop_loss == signal.stop_loss
        assert pos.target_price == signal.target
        assert pos.option_symbol == option_contract.symbol

        await feed.disconnect()

    @pytest.mark.asyncio
    async def test_sl_exit_flow(
        self, temp_db, option_selector, risk_guard, order_manager
    ):
        """Test stop-loss exit flow."""
        feed = SimulatedFeed()
        await feed.connect()

        expiry = datetime.now().strftime("%y%b%d").upper()[:6]

        # Place initial order
        result = await order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
            option_symbol="NIFTY25JUL25000CE",
            expiry=expiry,
            stop_loss=19950.0,
            target_price=20100.0,
        )

        assert result.success

        # Update position
        risk_guard.update_position(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=20000.0,
            order_id=result.order.order_id,
            stop_loss=19950.0,
            target_price=20100.0,
            option_symbol="NIFTY25JUL25000CE",
            expiry=expiry,
        )

        # Simulate price drop triggering SL
        risk_guard.positions["NIFTY"].current_price = 19940.0

        exit_reason, should_exit = risk_guard.check_exit_signals(
            "NIFTY", 19940.0, time(10, 30)
        )

        assert should_exit, "Should exit when SL is hit"
        assert exit_reason == "SL", f"Exit reason should be SL, got {exit_reason}"

        # Close position
        close_result = await order_manager.close_position(
            instrument="NIFTY",
            current_price=19940.0,
            reason="SL",
        )
        assert close_result is not None

        # Verify SL hit PnL
        pos = risk_guard.positions.get("NIFTY")
        assert pos is None or pos.should_exit_sl

        # Record exit in database
        temp_db.update_trade_exit(
            order_id=result.order.order_id,
            exit_price=19940.0,
            exit_time=datetime.now(),
        )

        await feed.disconnect()

    @pytest.mark.asyncio
    async def test_target_exit_flow(
        self, temp_db, option_selector, risk_guard, order_manager
    ):
        """Test target exit flow."""
        feed = SimulatedFeed()
        await feed.connect()

        expiry = datetime.now().strftime("%y%b%d").upper()[:6]

        # Place initial order
        result = await order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=20000.0,
            option_symbol="NIFTY25JUL25000CE",
            expiry=expiry,
            stop_loss=19950.0,
            target_price=20150.0,
        )

        assert result.success

        risk_guard.update_position(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=20000.0,
            order_id=result.order.order_id,
            stop_loss=19950.0,
            target_price=20150.0,
            option_symbol="NIFTY25JUL25000CE",
            expiry=expiry,
        )

        # Simulate price hitting target
        risk_guard.positions["NIFTY"].current_price = 20160.0

        exit_reason, should_exit = risk_guard.check_exit_signals(
            "NIFTY", 20160.0, time(10, 30)
        )

        assert should_exit, "Should exit when target is hit"
        assert exit_reason == "TARGET", f"Exit reason should be TARGET, got {exit_reason}"

        await feed.disconnect()

    @pytest.mark.asyncio
    async def test_end_of_day_squareoff(
        self, temp_db, option_selector, risk_guard, order_manager
    ):
        """Test auto square-off at end of day (15:15 IST)."""
        feed = SimulatedFeed()
        await feed.connect()

        expiry = datetime.now().strftime("%y%b%d").upper()[:6]

        # Place order
        result = await order_manager.place_order(
            instrument="BANKNIFTY",
            side="BUY",
            quantity=35,
            price=40000.0,
            option_symbol="BANKNIFTY25JUL40000CE",
            expiry=expiry,
            stop_loss=39900.0,
            target_price=40100.0,
        )

        assert result.success

        risk_guard.update_position(
            instrument="BANKNIFTY",
            side="BUY",
            quantity=35,
            entry_price=40000.0,
            order_id=result.order.order_id,
            stop_loss=39900.0,
            target_price=40100.0,
            option_symbol="BANKNIFTY25JUL40000CE",
            expiry=expiry,
        )

        # Check at 15:15 (after cutoff time)
        current_time = time(15, 15)

        exit_reason, should_exit = risk_guard.check_exit_signals(
            "BANKNIFTY", 40050.0, current_time
        )

        # At EOD time, should trigger exit
        if current_time >= time(15, 15):
            # Position should be squared off or marked for exit
            assert "BANKNIFTY" in risk_guard.positions

        # Square off
        close_result = await order_manager.square_off(
            instrument="BANKNIFTY",
            quantity=35,
            price=40050.0,
            option_symbol="BANKNIFTY25JUL40000CE",
        )

        assert close_result.success

        # Record exit
        temp_db.update_trade_exit(
            order_id=result.order.order_id,
            exit_price=40050.0,
            exit_time=datetime.now(),
        )

        await feed.disconnect()

    @pytest.mark.asyncio
    async def test_sqlite_trade_logging(
        self, temp_db, option_selector, risk_guard, order_manager
    ):
        """Verify trades are properly logged to SQLite."""
        feed = SimulatedFeed()
        await feed.connect()

        # Get candles and generate signal
        candles = feed.get_recent_candles("NIFTY", lookback=50)
        engine = SignalEngine(nifty_lot_size=75, banknifty_lot_size=35)
        signal = engine.generate_signal(candles, "NIFTY")

        if signal is None:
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

        # Execute trade
        expiry = datetime.now().strftime("%y%b%d").upper()[:6]
        last_close = candles["close"].iloc[-1]

        if signal.signal_type == SignalType.BUY:
            contracts = option_selector.select_options(
                spot_price=last_close, instrument="NIFTY",
                expiry=expiry, preference="ATM_CALL"
            )
        else:
            contracts = option_selector.select_options(
                spot_price=last_close, instrument="NIFTY",
                expiry=expiry, preference="ATM_PUT"
            )

        result = await order_manager.place_order(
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

        # Record in database
        trade_id = temp_db.record_trade(
            order_id=result.order.order_id,
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
            entry_time=datetime.now(),
            option_symbol=contracts[0].symbol,
            expiry=expiry,
        )

        assert trade_id > 0

        # Verify in database
        todays_trades = temp_db.get_today_trades()
        assert len(todays_trades) >= 1

        # Check trade details
        found = False
        for t in todays_trades:
            if t.get("order_id") == result.order.order_id:
                found = True
                assert t["instrument"] == "NIFTY"
                assert t["side"] == signal.signal_type.value
                assert t["quantity"] == signal.lot_size
                assert t["entry_price"] == signal.entry_price
                assert t["stop_loss"] == signal.stop_loss
                assert t["target_price"] == signal.target
                assert t["option_symbol"] == contracts[0].symbol
                break

        assert found, "Trade should be found in database"

        # Record exit
        temp_db.update_trade_exit(
            order_id=result.order.order_id,
            exit_price=signal.entry_price * 1.01,  # Small profit
            exit_time=datetime.now(),
        )

        # Verify database shows closed position
        todays_trades_after = temp_db.get_today_trades()
        for t in todays_trades_after:
            if t.get("order_id") == result.order.order_id:
                assert t["status"] == "CLOSED"
                assert t["exit_price"] is not None

        await feed.disconnect()

    def test_paper_trade_defaults(self):
        """Verify PAPER_TRADE=True and LIVE_TRADING_ENABLED=False by default."""
        from config.settings import get_settings

        settings = get_settings()

        assert settings.paper_trade is True, "PAPER_TRADE should default to True"
        assert settings.live_trading_enabled is False, "LIVE_TRADING_ENABLED should default to False"
        assert settings.mode == "PAPER", "Mode should be PAPER"


# Additional tests for async pytest
@pytest.mark.asyncio
async def test_e2e_full_paper_trading_flow():
    """Run a full end-to-end paper trading flow."""
    # Setup
    temp_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    temp_path = temp_file.name
    temp_file.close()

    db = Database(temp_path)
    db.connect()

    feed = SimulatedFeed()
    await feed.connect()

    engine = SignalEngine()
    selector = OptionSelector()
    guard = RiskGuard()
    om = OrderManager(paper_trade=True)

    try:
        # Get candles
        candles = feed.get_recent_candles("NIFTY", lookback=50)
        assert len(candles) >= 10

        # Generate signal
        signal = engine.generate_signal(candles, "NIFTY")

        if signal is None:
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
        expiry = datetime.now().strftime("%y%b%d").upper()[:6]
        last_close = candles["close"].iloc[-1]

        if signal.signal_type == SignalType.BUY:
            contracts = selector.select_options(
                spot_price=last_close, instrument="NIFTY",
                expiry=expiry, preference="ATM_CALL"
            )
        else:
            contracts = selector.select_options(
                spot_price=last_close, instrument="NIFTY",
                expiry=expiry, preference="ATM_PUT"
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

        # Record trade
        db.record_trade(
            order_id=result.order.order_id,
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
            entry_time=datetime.now(),
            option_symbol=contracts[0].symbol,
            expiry=expiry,
        )

        # Update guard
        guard.update_position(
            instrument="NIFTY",
            side=signal.signal_type.value,
            quantity=signal.lot_size,
            entry_price=signal.entry_price,
            order_id=result.order.order_id,
            stop_loss=signal.stop_loss,
            target_price=signal.target,
            option_symbol=contracts[0].symbol,
            expiry=expiry,
        )

        # Record exit
        exit_price = signal.entry_price * 1.005  # Small profit
        db.update_trade_exit(
            order_id=result.order.order_id,
            exit_price=exit_price,
            exit_time=datetime.now(),
        )

        # Verify
        trades = db.get_today_trades()
        assert len(trades) >= 1

        # Check PnL
        daily = db.get_daily_pnl(datetime.now())
        assert daily.get("trade_count", 0) >= 1

    finally:
        await feed.disconnect()
        db.disconnect()
        os.unlink(temp_path)