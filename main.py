#!/usr/bin/env python3
"""Main entry point for the NIFTY/BANKNIFTY trading bot."""

import asyncio
import logging
import signal
import sys
from datetime import datetime

from config.settings import get_settings
from data.market_feed import SimulatedFeed
from strategy.signal_engine import SignalEngine
from risk.risk_guard import RiskGuard
from execution.order_manager import OrderManager
from storage.db import init_database, close_database

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Global flag for graceful shutdown
_running = True


def _signal_handler(signum: int, frame) -> None:
    """Handle shutdown signals gracefully."""
    global _running
    signal_name = signal.Signals(signum).name
    logger.info("Received %s, initiating graceful shutdown...", signal_name)
    _running = False


def _log_startup_info(settings):
    """Log startup configuration details."""
    logger.info("=" * 60)
    logger.info("NIFTY/BANKNIFTY Trading Bot Starting...")
    logger.info("=" * 60)
    logger.info("Active Mode: %s", settings.mode)
    logger.info("Paper Trading: %s", "Enabled" if settings.paper_trade else "Disabled")
    logger.info("Live Trading: %s", "Enabled" if settings.live_trading_enabled else "Disabled")
    logger.info("Max Daily Loss: ₹%s", settings.max_daily_loss)
    logger.info("Max Concurrent Positions: %s", settings.max_concurrent_positions)
    logger.info("NIFTY Lot Size: %s", settings.nifty_lot_size)
    logger.info("BANKNIFTY Lot Size: %s", settings.banknifty_lot_size)
    logger.info("Market Hours: %s - %s IST", settings.market_open, settings.market_close)
    logger.info("No New Entries After: %s IST", settings.no_entry_after)
    logger.info("=" * 60)


async def run_trading_loop(
    market_feed, signal_engine, risk_guard, order_manager
) -> None:
    """Main trading loop."""
    instruments = ["NIFTY", "BANKNIFTY"]

    # Subscribe to market feed
    await market_feed.subscribe(instruments)

    while _running:
        try:
            current_time = datetime.now().time()
            current_date = datetime.now()

            # Reset daily stats if new day
            risk_guard.reset_daily_stats_if_new_day(current_date)

            # Check daily loss limit
            if risk_guard.check_daily_loss_limit():
                logger.warning("Daily loss limit reached, halting trading")
                if risk_guard.positions:
                    logger.info("Squaring off all positions...")
                    for instrument, pos in list(risk_guard.positions.items()):
                        await order_manager.square_off(
                            instrument, pos.quantity, pos.current_price
                        )
                break

            # Get latest candles
            for instrument in instruments:
                df = market_feed.get_recent_candles(instrument, lookback=50)
                if df.empty:
                    continue

                # Check if market is open
                if not risk_guard.is_market_open(current_time):
                    logger.info("Market closed, awaiting open...")
                    await asyncio.sleep(60)
                    continue

                # Generate signal
                signal = signal_engine.generate_signal(df, instrument)
                if signal is None:
                    continue

                # Log signal
                logger.info(
                    f"Signal: {signal.signal_type.value} {instrument} @ {signal.entry_price} "
                    f"(SL: {signal.stop_loss}, Target: {signal.target})"
                )

                # Check if position already exists
                if instrument in risk_guard.positions:
                    logger.info(f"Already have position in {instrument}")
                    continue

                # Check if entry is allowed
                allowed, reason = risk_guard.can_open_position(
                    instrument, current_time
                )
                if not allowed:
                    logger.info(f"Entry not allowed for {instrument}: {reason}")
                    continue

                # Place order
                result = await order_manager.place_order(
                    instrument=instrument,
                    side=signal.signal_type.value,
                    quantity=signal.lot_size,
                    price=signal.entry_price,
                )

                if result.success:
                    risk_guard.update_position(
                        instrument=instrument,
                        side=signal.signal_type.value,
                        quantity=signal.lot_size,
                        entry_price=signal.entry_price,
                        order_id=signal.signal_type.value,
                    )

            # Sleep before next iteration
            await asyncio.sleep(5)

        except asyncio.CancelledError:
            logger.info("Trading loop cancelled")
            break
        except Exception as e:
            logger.error(f"Error in trading loop: {e}")
            await asyncio.sleep(10)


async def main() -> int:
    """Main entry point for the trading bot."""
    # Register signal handlers for graceful shutdown
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    # Load settings
    try:
        settings = get_settings()
    except Exception as e:
        logger.error("Failed to load settings: %s", e)
        return 1

    # Log startup information
    _log_startup_info(settings)

    # Initialize database
    db = init_database("trades.db")

    # Initialize components
    market_feed = SimulatedFeed()
    signal_engine = SignalEngine(
        nifty_lot_size=settings.nifty_lot_size,
        banknifty_lot_size=settings.banknifty_lot_size,
    )
    risk_guard = RiskGuard(
        max_daily_loss=settings.max_daily_loss,
        max_concurrent_positions=settings.max_concurrent_positions,
        nifty_lot_size=settings.nifty_lot_size,
        banknifty_lot_size=settings.banknifty_lot_size,
        market_open=settings.market_open,
        market_close=settings.market_close,
        no_entry_after=settings.no_entry_after,
    )
    order_manager = OrderManager(paper_trade=settings.paper_trade)

    # Connect to market feed
    try:
        await market_feed.connect()
    except Exception as e:
        logger.error("Failed to connect to market feed: %s", e)
        return 1

    logger.info("Bot is idle, starting trading loop...")

    try:
        # Run trading loop
        await run_trading_loop(
            market_feed, signal_engine, risk_guard, order_manager
        )
    finally:
        # Cleanup
        await market_feed.disconnect()
        close_database()

    logger.info("Bot shutdown complete. Goodbye!")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))