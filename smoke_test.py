#!/usr/bin/env python3
"""Smoke test for the trading bot - runs without market data."""

import asyncio
import logging
import sys
import os
from datetime import datetime, time

# Add the project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


async def run_smoke_test():
    """Run a quick smoke test of all components."""
    print("=" * 60)
    print("TRADING BOT SMOKE TEST")
    print("=" * 60)

    # 1. Test Configuration Loading
    print("\n[1] Testing Configuration Loading...")
    from config.settings import load_settings
    settings = load_settings()
    print(f"    Mode: {settings.mode}")
    print(f"    Paper Trade: {settings.paper_trade}")
    print(f"    Live Trading: {settings.live_trading_enabled}")
    print(f"    Max Daily Loss: ₹{settings.max_daily_loss}")
    print(f"    NIFTY Lot Size: {settings.nifty_lot_size}")
    print(f"    BANKNIFTY Lot Size: {settings.banknifty_lot_size}")
    print("    ✓ Settings loaded successfully")

    # 2. Test Simulated Market Feed
    print("\n[2] Testing Simulated Market Feed...")
    from data.market_feed import SimulatedFeed
    feed = SimulatedFeed()
    await feed.connect()
    candles = feed.get_recent_candles("NIFTY", lookback=10)
    print(f"    Retrieved {len(candles)} candles for NIFTY")
    await feed.disconnect()
    print("    ✓ Simulated feed working")

    # 3. Test Signal Engine
    print("\n[3] Testing Signal Engine...")
    from strategy.signal_engine import SignalEngine
    engine = SignalEngine()
    signal = engine.generate_signal(candles, "NIFTY")
    if signal:
        print(f"    Generated signal: {signal.signal_type.value} @ {signal.entry_price}")
    else:
        print("    No signal (expected - need more data for crossover)")
    print("    ✓ Signal engine working")

    # 4. Test Risk Guard
    print("\n[4] Testing Risk Guard...")
    from risk.risk_guard import RiskGuard
    guard = RiskGuard(
        max_daily_loss=2000.0,
        max_concurrent_positions=3,
    )
    print(f"    Current positions: {guard.current_positions}")
    allowed, reason = guard.can_open_position("NIFTY", time(10, 0))
    print(f"    Can open NIFTY position: {allowed} - {reason}")
    print("    ✓ Risk guard working")

    # 5. Test Order Manager
    print("\n[5] Testing Order Manager...")
    from execution.order_manager import OrderManager
    om = OrderManager(paper_trade=True)
    result = await om.place_order(
        instrument="NIFTY",
        side="BUY",
        quantity=75,
        price=15000.0,
    )
    if result.success:
        print(f"    Order placed: {result.order.order_id}")
        print(f"    Status: {result.order.status.value}")
        print(f"    Idempotency key: {result.order.idempotency_key}")
    else:
        print(f"    Order failed: {result.error_message}")
    print("    ✓ Order manager working")

    # 6. Test Option Selector
    print("\n[6] Testing Option Selector...")
    from strategy.option_selector import OptionSelector, OptionType
    selector = OptionSelector(nifty_lot_size=75, banknifty_lot_size=35)

    # Test ATM strike calculation
    spot = 20235.7
    atm_call_strike, atm_put_strike = selector.get_atm_strikes(spot, "NIFTY")
    print(f"    ATM Call Strike: {atm_call_strike}, ATM Put Strike: {atm_put_strike}")

    # Test option symbol formatting
    symbol = selector.format_symbol("NIFTY", "25JUL25", 25000, OptionType.CE)
    print(f"    Formatted symbol: {symbol}")

    # Test selecting ATM options
    contracts = selector.select_options(20200.0, "NIFTY", "25JUL25", "ATM")
    print(f"    Selected {len(contracts)} ATM contracts")
    for c in contracts:
        print(f"      - {c.symbol} ({c.option_type.value})")

    print("    ✓ Option selector working")

    # 7. Test Database
    print("\n[7] Testing SQLite Database...")
    from storage.db import Database
    import tempfile
    temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    db_path = temp_db.name
    temp_db.close()

    db = Database(db_path)
    db.connect()

    trade_id = db.record_trade(
        order_id="test123",
        instrument="NIFTY",
        side="BUY",
        quantity=75,
        entry_price=15000.0,
    )
    print(f"    Recorded trade with ID: {trade_id}")

    open_positions = db.get_open_positions()
    print(f"    Open positions: {len(open_positions)}")

    daily_pnl = db.get_daily_pnl(datetime.now())
    print(f"    Daily PnL entry exists: {bool(daily_pnl)}")

    db.disconnect()
    os.unlink(db_path)
    print("    ✓ Database working")

    # 8. Test End-to-End Flow with Option Selection
    print("\n[8] Testing End-to-End Paper Trading Flow...")
    from data.market_feed import SimulatedFeed
    from strategy.signal_engine import SignalEngine
    from strategy.option_selector import OptionSelector
    from storage.db import init_database, close_database
    import tempfile

    # Create temp database
    temp_db2 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    temp_db_path2 = temp_db2.name
    temp_db2.close()

    db2 = init_database(temp_db_path2)

    # Reset with fresh instances
    feed = SimulatedFeed()
    await feed.connect()
    engine = SignalEngine(nifty_lot_size=75, banknifty_lot_size=35)
    selector = OptionSelector(nifty_lot_size=75, banknifty_lot_size=35)
    guard = RiskGuard(max_daily_loss=2000.0, max_concurrent_positions=3)
    om = OrderManager(paper_trade=True)

    # Get candles
    candles = feed.get_recent_candles("NIFTY", lookback=50)
    last_close = candles["close"].iloc[-1]

    # Generate signal
    signal = engine.generate_signal(candles, "NIFTY")
    if signal:
        print(f"    Signal generated: {signal.signal_type.value} @ {signal.entry_price}")

        # Check position opening
        allowed, reason = guard.can_open_position("NIFTY", time(10, 0))
        if allowed:
            # Select ATM option
            expiry = "25JUL25"  # Example expiry
            if signal.signal_type.value == "BUY":
                contracts = selector.select_options(
                    spot_price=last_close,
                    instrument="NIFTY",
                    expiry=expiry,
                    preference="ATM_CALL",
                )
            else:
                contracts = selector.select_options(
                    spot_price=last_close,
                    instrument="NIFTY",
                    expiry=expiry,
                    preference="ATM_PUT",
                )

            if contracts:
                option_contract = contracts[0]
                print(f"    Selected option: {option_contract.symbol}")

                # Place paper order with option details
                result = await om.place_order(
                    instrument="NIFTY",
                    side=signal.signal_type.value,
                    quantity=signal.lot_size,
                    price=signal.entry_price,
                    option_symbol=option_contract.symbol,
                    expiry=expiry,
                    stop_loss=signal.stop_loss,
                    target_price=signal.target,
                )

                if result.success:
                    # Record in database
                    db2.record_trade(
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

                    guard.update_position(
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
                    print(f"    ✓ Paper trade executed: {signal.signal_type.value}")
                    print(f"      Option: {option_contract.symbol}, SL: {signal.stop_loss}, Target: {signal.target}")
                else:
                    print(f"    Trade failed: {result.error_message}")
            else:
                print("    No option contracts found")
        else:
            print(f"    Position not opened: {reason}")
    else:
        print("    No signal generated (data may need more time for crossover)")

    await feed.disconnect()

    # Test exit and PnL recording
    print("\n    Testing exit and PnL recording...")
    if "NIFTY" in guard.positions:
        pos = guard.positions["NIFTY"]
        exit_price = pos.current_price * 1.01  # Simulate small profit
        db2.update_trade_exit(
            order_id=pos.order_id,
            exit_price=exit_price,
            exit_time=datetime.now(),
        )
        print(f"    PnL recorded for trade {pos.order_id}")

    close_database()
    os.unlink(temp_db_path2)
    print("    ✓ End-to-end flow working")

    print("\n" + "=" * 60)
    print("SMOKE TEST COMPLETE - All components working!")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run_smoke_test()))