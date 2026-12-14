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
    current_price: float
    timestamp: datetime
    order_id: str = ""

    @property
    def unrealized_pnl(self) -> float:
        """Calculate unrealized P&L."""
        if self.side == "BUY":
            return (self.current_price - self.entry_price) * self.quantity
        else:
            return (self.entry_price - self.current_price) * self.quantity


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
        return self.gross_profit - self.gross_loss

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
        else:
            # Create new position
            self.positions[instrument] = Position(
                instrument=instrument,
                side=side,
                quantity=quantity,
                entry_price=entry_price,
                current_price=entry_price,
                timestamp=datetime.now(),
                order_id=order_id,
            )
            logger.info(f"Opened {side} position in {instrument}: {quantity} lots")

        return True

    def close_position(self, instrument: str, current_price: float) -> Optional[Position]:
        """Close a position and return it for PnL calculation."""
        if instrument not in self.positions:
            return None

        position = self.positions[instrument]
        position.current_price = current_price
        pnl = position.unrealized_pnl
        position.exit_price = current_price

        del self.positions[instrument]

        # Update daily stats
        if pnl > 0:
            self.daily_stats.gross_profit += pnl
            self.daily_stats.winning_trades += 1
        else:
            self.daily_stats.gross_loss += pnl
            self.daily_stats.losing_trades += 1

        self.daily_stats.total_trades += 1

        logger.info(f"Closed position in {instrument}, PnL: {pnl:.2f}")

        return position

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
                "current_price": pos.current_price,
                "unrealized_pnl": pos_pnl,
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