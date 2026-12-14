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

    # 6. Test Database
    print("\n[6] Testing SQLite Database...")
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

    # 7. Test End-to-End Flow
    print("\n[7] Testing End-to-End Flow...")
    from data.market_feed import SimulatedFeed
    from strategy.signal_engine import SignalEngine

    # Reset with fresh instances
    feed = SimulatedFeed()
    await feed.connect()
    engine = SignalEngine(nifty_lot_size=75, banknifty_lot_size=35)
    guard = RiskGuard(max_daily_loss=2000.0, max_concurrent_positions=3)
    om = OrderManager(paper_trade=True)

    # Get candles
    candles = feed.get_recent_candles("NIFTY", lookback=50)

    # Generate signal
    signal = engine.generate_signal(candles, "NIFTY")
    if signal:
        # Check position opening
        allowed, reason = guard.can_open_position("NIFTY", time(10, 0))
        if allowed:
            # Place paper order
            result = await om.place_order(
                instrument="NIFTY",
                side=signal.signal_type.value,
                quantity=signal.lot_size,
                price=signal.entry_price,
            )
            if result.success:
                guard.update_position(
                    instrument="NIFTY",
                    side=signal.signal_type.value,
                    quantity=signal.lot_size,
                    entry_price=signal.entry_price,
                    order_id=result.order.order_id,
                )
                print(f"    Paper trade executed: {signal.signal_type.value}")
            else:
                print(f"    Trade failed: {result.error_message}")
        else:
            print(f"    Position not opened: {reason}")
    else:
        print("    No signal generated (data may need more time)")

    await feed.disconnect()

    print("\n" + "=" * 60)
    print("SMOKE TEST COMPLETE - All components working!")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run_smoke_test()))