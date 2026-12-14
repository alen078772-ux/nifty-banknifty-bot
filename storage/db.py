"""SQLite database for persisting trades and PnL."""

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class Database:
    """SQLite database for trade persistence."""

    def __init__(self, db_path: str = "trades.db"):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self) -> None:
        """Connect to the database and create tables."""
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()
        logger.info(f"Database connected: {self.db_path}")

    def disconnect(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("Database disconnected")

    def _create_tables(self) -> None:
        """Create database tables if they don't exist."""
        if not self._conn:
            raise RuntimeError("Not connected to database")

        cursor = self._conn.cursor()

        # Trades table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT UNIQUE,
                instrument TEXT NOT NULL,
                side TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                entry_price REAL NOT NULL,
                stop_loss REAL DEFAULT 0,
                target_price REAL DEFAULT 0,
                exit_price REAL,
                entry_time TIMESTAMP,
                exit_time TIMESTAMP,
                pnl REAL DEFAULT 0,
                status TEXT DEFAULT 'OPEN',
                option_symbol TEXT,
                expiry TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Daily PnL table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS daily_pnl (
                date TEXT PRIMARY KEY,
                gross_profit REAL DEFAULT 0,
                gross_loss REAL DEFAULT 0,
                net_pnl REAL DEFAULT 0,
                trade_count INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Idempotency table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS idempotency_keys (
                key TEXT PRIMARY KEY,
                order_id TEXT,
                action TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        self._conn.commit()

    def record_trade(
        self,
        order_id: str,
        instrument: str,
        side: str,
        quantity: int,
        entry_price: float,
        stop_loss: float = 0.0,
        target_price: float = 0.0,
        exit_price: Optional[float] = None,
        entry_time: Optional[datetime] = None,
        exit_time: Optional[datetime] = None,
        status: str = "PENDING",
        option_symbol: str = "",
        expiry: str = "",
    ) -> int:
        """Record a trade in the database."""
        if not self._conn:
            raise RuntimeError("Not connected to database")

        cursor = self._conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO trades (
                order_id, instrument, side, quantity, entry_price,
                stop_loss, target_price, exit_price, entry_time,
                exit_time, status, option_symbol, expiry
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id, instrument, side, quantity, entry_price,
            stop_loss, target_price, exit_price,
            entry_time.isoformat() if entry_time else None,
            exit_time.isoformat() if exit_time else None,
            status, option_symbol, expiry,
        ))
        self._conn.commit()
        return cursor.lastrowid

    def update_trade_exit(
        self,
        order_id: str,
        exit_price: float,
        exit_time: datetime,
    ) -> bool:
        """Update a trade with exit details."""
        if not self._conn:
            raise RuntimeError("Not connected to database")

        # Get entry price for PnL calculation
        cursor = self._conn.cursor()
        cursor.execute(
            "SELECT side, entry_price, quantity FROM trades WHERE order_id = ?",
            (order_id,),
        )
        row = cursor.fetchone()

        if not row:
            return False

        side = row["side"]
        entry_price = row["entry_price"]
        quantity = row["quantity"]

        # Calculate PnL - for options, PnL is based on option's movement
        # The entry_price is the price at which the option was bought
        if side == "BUY":
            pnl = (exit_price - entry_price) * quantity
        else:
            pnl = (entry_price - exit_price) * quantity

        cursor.execute("""
            UPDATE trades
            SET exit_price = ?, exit_time = ?, pnl = ?, status = 'CLOSED'
            WHERE order_id = ?
        """, (exit_price, exit_time.isoformat(), pnl, order_id))
        self._conn.commit()

        # Update daily PnL
        self._update_daily_pnl(pnl)

        return True

    def _update_daily_pnl(self, trade_pnl: float) -> None:
        """Update daily PnL table."""
        if not self._conn:
            return

        today = datetime.now().date()
        cursor = self._conn.cursor()

        cursor.execute("""
            SELECT * FROM daily_pnl WHERE date = ?
        """, (str(today),))
        row = cursor.fetchone()

        if row:
            gross_profit = row["gross_profit"] + max(0, trade_pnl)
            gross_loss = row["gross_loss"] + min(0, trade_pnl)
            trade_count = row["trade_count"] + 1
        else:
            gross_profit = max(0, trade_pnl)
            gross_loss = min(0, trade_pnl)
            trade_count = 1

        net_pnl = gross_profit + gross_loss

        cursor.execute("""
            INSERT OR REPLACE INTO daily_pnl (
                date, gross_profit, gross_loss, net_pnl, trade_count
            ) VALUES (?, ?, ?, ?, ?)
        """, (str(today), gross_profit, gross_loss, net_pnl, trade_count))
        self._conn.commit()

    def record_idempotency_key(
        self, key: str, order_id: str, action: str
    ) -> None:
        """Record an idempotency key."""
        if not self._conn:
            return

        cursor = self._conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO idempotency_keys (key, order_id, action)
            VALUES (?, ?, ?)
        """, (key, order_id, action))
        self._conn.commit()

    def check_idempotency_key(self, key: str) -> Optional[str]:
        """Check if an idempotency key exists."""
        if not self._conn:
            return None

        cursor = self._conn.cursor()
        cursor.execute(
            "SELECT order_id FROM idempotency_keys WHERE key = ?", (key,)
        )
        row = cursor.fetchone()
        return row["order_id"] if row else None

    def get_today_trades(self) -> list[dict]:
        """Get all trades for today."""
        if not self._conn:
            return []

        today = datetime.now().date()
        cursor = self._conn.cursor()
        cursor.execute("""
            SELECT * FROM trades
            WHERE date(entry_time) = ?
            ORDER BY entry_time DESC
        """, (str(today),))

        return [dict(row) for row in cursor.fetchall()]

    def get_open_positions(self) -> list[dict]:
        """Get all open positions."""
        if not self._conn:
            return []

        cursor = self._conn.cursor()
        cursor.execute("""
            SELECT * FROM trades
            WHERE status = 'OPEN' OR status = 'PENDING'
        """)

        return [dict(row) for row in cursor.fetchall()]

    def get_daily_pnl(self, date: Optional[datetime] = None) -> dict:
        """Get daily PnL for a specific date."""
        if date is None:
            date = datetime.now()

        if not self._conn:
            return {}

        cursor = self._conn.cursor()
        cursor.execute("""
            SELECT * FROM daily_pnl
            WHERE date = ?
        """, (str(date.date()),))

        row = cursor.fetchone()
        return dict(row) if row else {}

    def get_cumulative_daily_pnl(self) -> dict:
        """Get cumulative daily PnL across all dates."""
        if not self._conn:
            return {}

        cursor = self._conn.cursor()
        cursor.execute("""
            SELECT
                SUM(gross_profit) as gross_profit,
                SUM(gross_loss) as gross_loss,
                SUM(net_pnl) as net_pnl,
                SUM(trade_count) as trades
            FROM daily_pnl
        """)

        return dict(cursor.fetchone())

    def close_all_positions(self) -> list[dict]:
        """Get summary of all open positions for close."""
        if not self._conn:
            return []

        cursor = self._conn.cursor()
        cursor.execute("""
            SELECT instrument, side, SUM(quantity) as total_qty, AVG(entry_price) as avg_price
            FROM trades
            WHERE status IN ('OPEN', 'PENDING')
            GROUP BY instrument, side
        """)

        return [dict(row) for row in cursor.fetchall()]


# Singleton instance
_db_instance: Optional[Database] = None


def get_db(db_path: str = "trades.db") -> Database:
    """Get or create database singleton."""
    global _db_instance
    if _db_instance is None:
        _db_instance = Database(db_path)
    return _db_instance


def init_database(db_path: str = "trades.db") -> Database:
    """Initialize and connect database."""
    db = get_db(db_path)
    db.connect()
    return db


def close_database() -> None:
    """Close database connection."""
    global _db_instance
    if _db_instance:
        _db_instance.disconnect()
        _db_instance = None