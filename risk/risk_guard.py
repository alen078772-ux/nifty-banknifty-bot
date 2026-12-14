"""Risk guard for enforcing trading limits and safeguards."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class Position:
    """Active trading position."""
    instrument: str
    side: str  # "BUY" or "SELL"
    quantity: int
    entry_price: float
    stop_loss: float = 0.0
    target_price: float = 0.0
    current_price: float = 0.0
    timestamp: datetime = field(default_factory=datetime.now)
    order_id: str = ""
    option_symbol: str = ""  # For option contracts
    expiry: str = ""  # Expiry date in YYMMDD format
    exit_price: float = 0.0  # Set when position is closed

    @property
    def unrealized_pnl(self) -> float:
        """Calculate unrealized P&L."""
        if self.current_price == 0:
            self.current_price = self.entry_price
        if self.side == "BUY":
            return (self.current_price - self.entry_price) * self.quantity
        else:
            return (self.entry_price - self.current_price) * self.quantity

    @property
    def should_exit_sl(self) -> bool:
        """Check if position should be exited due to stop-loss hit."""
        if self.stop_loss == 0 or self.target_price == 0:
            return False
        if self.side == "BUY":
            return self.current_price <= self.stop_loss
        else:
            return self.current_price >= self.stop_loss

    @property
    def should_exit_target(self) -> bool:
        """Check if position should be exited due to target hit."""
        if self.stop_loss == 0 or self.target_price == 0:
            return False
        if self.side == "BUY":
            return self.current_price >= self.target_price
        else:
            return self.current_price <= self.target_price


@dataclass
class DailyStats:
    """Daily trading statistics."""
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0

    @property
    def net_pnl(self) -> float:
        return self.gross_profit - abs(self.gross_loss)

    @property
    def daily_loss(self) -> float:
        return abs(self.gross_loss) if self.gross_loss < 0 else 0.0


class RiskGuard:
    """Risk management guard for trading limits."""

    def __init__(
        self,
        max_daily_loss: float = 2000.0,
        max_concurrent_positions: int = 3,
        nifty_lot_size: int = 75,
        banknifty_lot_size: int = 35,
        market_open: time = time(9, 15),
        market_close: time = time(15, 30),
        no_entry_after: time = time(15, 15),
    ):
        self.max_daily_loss = max_daily_loss
        self.max_concurrent_positions = max_concurrent_positions
        self.nifty_lot_size = nifty_lot_size
        self.banknifty_lot_size = banknifty_lot_size

        self.market_open = market_open
        self.market_close = market_close
        self.no_entry_after = no_entry_after

        self.daily_stats = DailyStats()
        self.positions: dict[str, Position] = {}
        self._trading_halted = False

    @property
    def is_trading_halted(self) -> bool:
        """Check if trading is halted due to daily loss limit."""
        return self._trading_halted

    @property
    def current_positions(self) -> int:
        """Count current active positions."""
        return len(self.positions)

    def get_lot_size(self, instrument: str) -> int:
        """Get rounded lot size for instrument."""
        if "BANK" in instrument:
            return self.banknifty_lot_size
        return self.nifty_lot_size

    def is_market_open(self, current_time: time) -> bool:
        """Check if market is currently open."""
        return self.market_open <= current_time <= self.market_close

    def is_entry_allowed(self, current_time: time, has_position: bool = False) -> bool:
        """Check if new entries are allowed at current time.

        Rules:
        - No new entries after no_entry_after time
        - Cannot enter same instrument twice
        """
        if current_time > self.no_entry_after:
            logger.warning("Entry not allowed: past cutoff time")
            return False
        return True

    def check_daily_loss_limit(self) -> bool:
        """Check if daily loss limit has been reached."""
        if self.daily_stats.daily_loss >= self.max_daily_loss:
            logger.warning(f"Daily loss limit reached: {self.daily_stats.daily_loss}")
            self._trading_halted = True
            return True
        return False

    def can_open_position(self, instrument: str, current_time: time) -> tuple[bool, str]:
        """Check if a new position can be opened.

        Returns:
            Tuple of (allowed: bool, reason: str)
        """
        if not self.is_market_open(current_time):
            return False, "Market not open"

        if self._trading_halted:
            return False, "Trading halted due to daily loss"

        if self.current_positions >= self.max_concurrent_positions:
            return False, "Max concurrent positions reached"

        if instrument in self.positions:
            return False, f"Already have position in {instrument}"

        if not self.is_entry_allowed(current_time):
            return False, "Entry time has passed"

        return True, "OK"

    def update_position(
        self,
        instrument: str,
        side: str,
        quantity: int,
        entry_price: float,
        order_id: str,
        stop_loss: float = 0.0,
        target_price: float = 0.0,
        option_symbol: str = "",
        expiry: str = "",
    ) -> bool:
        """Update or create a position."""
        current_price = entry_price  # Will be updated by market feed

        if instrument in self.positions:
            # Update existing position
            existing = self.positions[instrument]
            avg_price = (
                (existing.entry_price * existing.quantity) +
                (entry_price * quantity)
            ) / (existing.quantity + quantity)
            existing.entry_price = avg_price
            existing.quantity += quantity
            # Update SL/Target if new ones are tighter/better
            if stop_loss > 0:
                if side == "BUY":
                    existing.stop_loss = max(existing.stop_loss, 0) if existing.stop_loss == 0 else max(existing.stop_loss, stop_loss)
                else:
                    existing.stop_loss = min(existing.stop_loss, stop_loss) if existing.stop_loss != 0 else stop_loss
            if target_price > 0:
                if side == "BUY":
                    existing.target_price = max(existing.target_price, target_price)
                else:
                    existing.target_price = min(existing.target_price, target_price) if existing.target_price != 0 else target_price
        else:
            # Create new position
            self.positions[instrument] = Position(
                instrument=instrument,
                side=side,
                quantity=quantity,
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_price=target_price,
                current_price=entry_price,
                timestamp=datetime.now(),
                order_id=order_id,
                option_symbol=option_symbol,
                expiry=expiry,
            )
            logger.info(f"Opened {side} position in {instrument}: {quantity} lots at {entry_price}")

        return True

    def close_position(self, instrument: str, current_price: float, reason: str = "MANUAL") -> Optional[Position]:
        """Close a position and return it for PnL calculation.

        Args:
            instrument: The instrument to close
            current_price: The price at which to close
            reason: Why the position is being closed (MANUAL, SL, TARGET, END_OF_DAY)
        """
        if instrument not in self.positions:
            return None

        position = self.positions[instrument]
        position.current_price = current_price
        pnl = position.unrealized_pnl
        position.exit_price = current_price

        del self.positions[instrument]

        # Update daily stats
        if pnl >= 0:
            self.daily_stats.gross_profit += pnl
            self.daily_stats.winning_trades += 1
        else:
            self.daily_stats.gross_loss += pnl
            self.daily_stats.losing_trades += 1

        self.daily_stats.total_trades += 1

        logger.info(f"Closed position in {instrument}, PnL: {pnl:.2f}, Reason: {reason}")

        return position

    def check_exit_signals(self, instrument: str, current_price: float, current_time: time) -> tuple[str, bool]:
        """Check if position should be exited due to SL, target, or end of day.

        Returns:
            Tuple of (exit_reason, should_exit)
            exit_reason is one of: SL, TARGET, END_OF_DAY, NONE
        """
        if instrument not in self.positions:
            return "NONE", False

        position = self.positions[instrument]
        position.current_price = current_price

        # Check stop-loss first
        if position.should_exit_sl:
            return "SL", True

        # Check target
        if position.should_exit_target:
            return "TARGET", True

        # Check for end of day square-off (15:15 IST)
        if current_time >= self.no_entry_after and current_time >= time(15, 10):
            # 5 minutes before cutoff - start preparing for auto square-off
            return "END_OF_DAY", False  # Return False for now, main loop will handle

        return "NONE", False

    def force_square_off(self, current_price: float) -> list[Position]:
        """Square off all positions (end of day or margin call)."""
        squared_off = []
        for instrument, position in list(self.positions.items()):
            position.current_price = current_price
            squared_off.append(position)
            del self.positions[instrument]
            logger.info(f"Force squared off {instrument}")

        return squared_off

    def is_market_hours_only_new_entries(
        self, entry_time: time, current_time: time
    ) -> bool:
        """Check if new entries are restricted to market hours after 15:15.

        After 15:15 IST, can manage existing positions but no new entries.
        """
        return current_time <= self.no_entry_after

    def get_position_summary(self) -> dict:
        """Get summary of all positions."""
        total_pnl = 0.0
        by_instrument = {}

        for inst, pos in self.positions.items():
            pos_pnl = pos.unrealized_pnl
            total_pnl += pos_pnl
            by_instrument[inst] = {
                "side": pos.side,
                "quantity": pos.quantity,
                "entry_price": pos.entry_price,
                "stop_loss": pos.stop_loss,
                "target_price": pos.target_price,
                "current_price": pos.current_price,
                "unrealized_pnl": pos_pnl,
                "option_symbol": pos.option_symbol,
                "expiry": pos.expiry,
                "order_id": pos.order_id,
            }

        return {
            "total_positions": len(self.positions),
            "total_unrealized_pnl": total_pnl,
            "by_instrument": by_instrument,
            "daily": {
                "net_pnl": self.daily_stats.net_pnl,
                "daily_loss": self.daily_stats.daily_loss,
                "total_trades": self.daily_stats.total_trades,
            },
            "trading_halted": self._trading_halted,
        }

    def reset_daily_stats_if_new_day(self, current_date: datetime) -> None:
        """Reset daily statistics if a new day has arrived."""
        last_reset = getattr(self, "_last_reset_date", None)

        if last_reset is None or last_reset.date() != current_date.date():
            logger.info("Resetting daily statistics")
            self.daily_stats = DailyStats()
            self._trading_halted = False
            self._last_reset_date = current_date