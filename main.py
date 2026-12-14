#!/usr/bin/env python3
"""Main entry point for the NIFTY/BANKNIFTY trading bot.

Trading Modes:
- PAPER_TRADE=True (default): Uses SimulatedFeed and paper mode order manager
- PAPER_TRADE=False + LIVE_TRADING_ENABLED=True: Uses ZerodhaKiteFeed and live order adapter
  (requires valid BROKER_API_KEY and BROKER_ACCESS_TOKEN)
"""

import asyncio
import logging
import signal
import sys
from datetime import datetime, time
from typing import Optional

from config.settings import get_settings
from data.market_feed import SimulatedFeed, ZerodhaKiteFeed
from strategy.signal_engine import SignalEngine, SignalType
from strategy.option_selector import OptionSelector, OptionType
from risk.risk_guard import RiskGuard
from execution.order_manager import OrderManager, ZerodhaKiteOrderAdapter
from storage.db import init_database, close_database, get_db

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


def _validate_live_trading_credentials(settings) -> bool:
    """Validate that all required credentials are present for live trading.

    Returns:
        True if ready for live trading, False otherwise
    """
    if not settings.live_trading_enabled:
        return True  # Paper mode doesn't need credentials

    if settings.paper_trade:
        logger.warning("LIVE_TRADING_ENABLED=True but PAPER_TRADE=True - will run in paper mode")
        return True

    # Check required live trading credentials
    missing = []
    if not settings.broker_api_key:
        missing.append("BROKER_API_KEY")
    if not settings.broker_access_token:
        missing.append("BROKER_ACCESS_TOKEN")
    # broker_api_secret is not always required (access token is obtained separately)

    if missing:
        logger.error("=" * 60)
        logger.error("SAFETY CHECK FAILED: Missing credentials for live trading")
        logger.error("=" * 60)
        for field in missing:
            logger.error("  - Set %s in your .env file", field)
        logger.error("")
        logger.error("To enable live trading:")
        logger.error("  1. Generate access token using: python scripts/kite_login.py")
        logger.error("  2. Set PAPER_TRADE=false in .env")
        logger.error("  3. Set LIVE_TRADING_ENABLED=true in .env")
        logger.error("")
        logger.error("Or run in paper mode (default) for testing:")
        logger.error("  Set PAPER_TRADE=true (default)")
        logger.error("=" * 60)
        return False

    logger.info("Live trading credentials validated successfully")
    return True


def _select_adapters(settings):
    """Select appropriate market feed and order adapter based on mode.

    Returns:
        Tuple of (market_feed, order_manager)
    """
    if settings.paper_trade:
        logger.info("Starting in PAPER TRADING mode")
        market_feed = SimulatedFeed()
        order_manager = OrderManager(paper_trade=True)
    elif settings.live_trading_enabled and _validate_live_trading_credentials(settings):
        logger.info("Starting in LIVE TRADING mode")
        market_feed = ZerodhaKiteFeed(
            api_key=settings.broker_api_key,
            access_token=settings.broker_access_token,
        )
        order_manager = ZerodhaKiteOrderAdapter(
            api_key=settings.broker_api_key,
            access_token=settings.broker_access_token,
            paper_trade=False,
            live_trading_enabled=True,
        )
    else:
        # Default to paper mode for safety
        logger.warning("PAPER_TRADE=False but LIVE_TRADING_ENABLED=False - defaulting to paper mode")
        market_feed = SimulatedFeed()
        order_manager = OrderManager(paper_trade=True)

    return market_feed, order_manager


def _get_option_expiry() -> str:
    """Get the option expiry string for NSE format.

    Returns expiry in format: YYMMDD (e.g., "25DEC14")
    For paper trading, uses current date as expiry.
    In production, would calculate the actual expiry (usually last Thursday of month).
    """
    now = datetime.now()
    day = now.strftime("%d")
    month = now.strftime("%b").upper()[:3]  # e.g., "DEC"
    year = now.strftime("%y")  # 2-digit year
    return f"{year}{month}{day}"  # e.g., "25DEC14"


async def run_trading_loop(
    market_feed,
    signal_engine,
    option_selector,
    risk_guard,
    order_manager,
    db,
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
                            instrument=instrument,
                            quantity=pos.quantity,
                            price=pos.current_price,
                            option_symbol=pos.option_symbol,
                        )
                        db.update_trade_exit(
                            order_id=pos.order_id,
                            exit_price=pos.current_price,
                            exit_time=datetime.now(),
                        )
                    risk_guard.positions.clear()
                break

            # Get latest candles
            for instrument in instruments:
                df = market_feed.get_recent_candles(instrument, lookback=50)
                if df.empty:
                    continue

                # Update current price in positions
                if instrument in risk_guard.positions:
                    current_price = df["close"].iloc[-1] if not df.empty else risk_guard.positions[instrument].entry_price
                    risk_guard.positions[instrument].current_price = current_price

                # Check if market is open
                if not risk_guard.is_market_open(current_time):
                    logger.info("Market closed, awaiting open...")
                    await asyncio.sleep(60)
                    continue

                # Check for SL/Target exits first
                if instrument in risk_guard.positions:
                    exit_reason, should_exit = risk_guard.check_exit_signals(
                        instrument,
                        risk_guard.positions[instrument].current_price,
                        current_time,
                    )

                    # Handle end of day auto square-off at 15:15
                    if current_time >= time(15, 15):
                        should_exit = True
                        exit_reason = "END_OF_DAY"

                    if should_exit:
                        logger.info(f"Exiting {instrument}: {exit_reason}")
                        pos = risk_guard.positions[instrument]

                        close_result = await order_manager.close_position(
                            instrument=instrument,
                            current_price=pos.current_price,
                            reason=exit_reason,
                        )

                        if close_result and close_result.order:
                            # Record to database
                            db.update_trade_exit(
                                order_id=pos.order_id,
                                exit_price=pos.current_price,
                                exit_time=datetime.now(),
                            )

                            # Log and close position
                            pnl = pos.unrealized_pnl
                            logger.info(f"{instrument} exited ({exit_reason}): PnL={pnl:.2f}")

                            risk_guard.close_position(instrument, pos.current_price)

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

                # Use OptionSelector to pick the appropriate option contract
                # For BUY signals: select ATM CE
                # For SELL signals: select ATM PE
                last_close = df["close"].iloc[-1]
                expiry = _get_option_expiry()

                if signal.signal_type == SignalType.BUY:
                    # Bullish signal -> Buy ATM Call
                    contracts = option_selector.select_options(
                        spot_price=last_close,
                        instrument=instrument,
                        expiry=expiry,
                        preference="ATM_CALL",
                    )
                else:
                    # Bearish signal -> Buy ATM Put
                    contracts = option_selector.select_options(
                        spot_price=last_close,
                        instrument=instrument,
                        expiry=expiry,
                        preference="ATM_PUT",
                    )

                if not contracts:
                    logger.warning(f"No option contracts found for {instrument}")
                    continue

                option_contract = contracts[0]  # Take the ATM strike
                logger.info(
                    f"Selected option: {option_contract.symbol} "
                    f"(Strike: {option_contract.strike}, Type: {option_contract.option_type.value})"
                )

                # Place the option order
                result = await order_manager.place_order(
                    instrument=instrument,
                    side=signal.signal_type.value,
                    quantity=signal.lot_size,
                    price=signal.entry_price,
                    option_symbol=option_contract.symbol,
                    expiry=expiry,
                    stop_loss=signal.stop_loss,
                    target_price=signal.target,
                )

                if result.success and result.order:
                    # Record trade in database
                    db.record_trade(
                        order_id=result.order.order_id,
                        instrument=instrument,
                        side=signal.signal_type.value,
                        quantity=signal.lot_size,
                        entry_price=signal.entry_price,
                        stop_loss=signal.stop_loss,
                        target_price=signal.target,
                        entry_time=datetime.now(),
                        status="PENDING",
                        option_symbol=option_contract.symbol,
                        expiry=expiry,
                    )

                    # Update position tracking
                    risk_guard.update_position(
                        instrument=instrument,
                        side=signal.signal_type.value,
                        quantity=signal.lot_size,
                        entry_price=signal.entry_price,
                        order_id=result.order.order_id,
                        stop_loss=signal.stop_loss,
                        target_price=signal.target,
                        option_symbol=option_contract.symbol,
                        expiry=expiry,
                    )

                    logger.info(
                        f"Position opened: {instrument} {signal.signal_type.value} "
                        f"{option_contract.symbol} @ {signal.entry_price}"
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

    # SAFETY CHECK: Validate live trading credentials
    if not _validate_live_trading_credentials(settings):
        logger.error("Starting in PAPER TRADING mode due to missing credentials")
        # Force paper mode for safety
        settings = Settings(
            paper_trade=True,
            live_trading_enabled=False,
            max_daily_loss=settings.max_daily_loss,
            max_concurrent_positions=settings.max_concurrent_positions,
            nifty_lot_size=settings.nifty_lot_size,
            banknifty_lot_size=settings.banknifty_lot_size,
            market_open=settings.market_open,
            market_close=settings.market_close,
            no_entry_after=settings.no_entry_after,
        )

    # Initialize database
    db = init_database("trades.db")

    # Select appropriate adapters based on mode
    market_feed, order_manager = _select_adapters(settings)

    # Initialize remaining components
    signal_engine = SignalEngine(
        nifty_lot_size=settings.nifty_lot_size,
        banknifty_lot_size=settings.banknifty_lot_size,
    )
    option_selector = OptionSelector(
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

    # Connect to market feed
    try:
        await market_feed.connect()
    except Exception as e:
        logger.error("Failed to connect to market feed: %s", e)
        db.disconnect()
        return 1

    logger.info("Bot is idle, starting trading loop...")

    try:
        # Run trading loop
        await run_trading_loop(
            market_feed,
            signal_engine,
            option_selector,
            risk_guard,
            order_manager,
            db,
        )
    finally:
        # Cleanup: square off any remaining positions
        if risk_guard.positions:
            logger.info("Squaring off remaining positions at shutdown...")
            for instrument, pos in list(risk_guard.positions.items()):
                await order_manager.square_off(
                    instrument=instrument,
                    quantity=pos.quantity,
                    price=pos.current_price,
                    option_symbol=pos.option_symbol,
                )
                db.update_trade_exit(
                    order_id=pos.order_id,
                    exit_price=pos.current_price,
                    exit_time=datetime.now(),
                )

        await market_feed.disconnect()
        close_database()

    logger.info("Bot shutdown complete. Goodbye!")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))