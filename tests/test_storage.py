"""Tests for database/storage."""

import os
import pytest
import tempfile
from datetime import datetime

from storage.db import Database, init_database, close_database, get_db


class TestDatabase:
    """Tests for database operations."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        yield db_path
        # Cleanup
        if os.path.exists(db_path):
            os.unlink(db_path)

    @pytest.fixture
    def db(self, temp_db):
        """Create connected database instance."""
        database = Database(temp_db)
        database.connect()
        yield database
        database.disconnect()

    def test_connect_and_tables(self, db):
        """Test database connection and table creation."""
        cursor = db._conn.cursor()
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        tables = [row[0] for row in cursor.fetchall()]

        assert "trades" in tables
        assert "daily_pnl" in tables
        assert "idempotency_keys" in tables

    def test_record_trade(self, db):
        """Test trade recording."""
        trade_id = db.record_trade(
            order_id="order123",
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=15000.0,
            status="OPEN",
        )

        assert trade_id is not None
        assert trade_id > 0

    def test_update_trade_exit(self, db):
        """Test trade exit update."""
        db.record_trade(
            order_id="order123",
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=15000.0,
            exit_price=15100.0,
            exit_time=datetime.now(),
            status="CLOSED",
        )

        # Simulate exit update
        result = db.update_trade_exit("order123", 15100.0, datetime.now())
        assert result is True

    def test_idempotency_key_persistence(self, db):
        """Test idempotency key storage and retrieval."""
        key = "test_key_123"
        order_id = "order123"

        db.record_idempotency_key(key, order_id, "PLACE_ORDER")
        retrieved = db.check_idempotency_key(key)

        assert retrieved == order_id

    def test_check_idempotency_key_not_exists(self, db):
        """Test idempotency key check for non-existent key."""
        result = db.check_idempotency_key("nonexistent_key")
        assert result is None

    def test_get_open_positions(self, db):
        """Test getting open positions."""
        db.record_trade(
            order_id="order123",
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            entry_price=15000.0,
            status="OPEN",
        )

        positions = db.get_open_positions()
        assert len(positions) == 1
        assert positions[0]["instrument"] == "NIFTY"

    def test_get_daily_pnl(self, db):
        """Test daily PnL retrieval."""
        db._update_daily_pnl(1000.0)
        db._update_daily_pnl(-500.0)

        pnl = db.get_daily_pnl(datetime.now())
        assert "net_pnl" in pnl
        assert "gross_profit" in pnl
        assert "gross_loss" in pnl

    def test_cumulative_daily_pnl(self, db):
        """Test cumulative PnL calculation."""
        db._update_daily_pnl(1000.0)
        db._update_daily_pnl(-300.0)

        cumulative = db.get_cumulative_daily_pnl()
        assert cumulative["net_pnl"] == 700.0
        assert cumulative["trades"] == 2


class TestDatabaseSingleton:
    """Tests for database singleton pattern."""

    def setup_method(self):
        """Reset singleton before each test."""
        import storage.db as db_module
        db_module._db_instance = None

    def test_get_db_creates_singleton(self):
        """Test that get_db creates singleton."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name

        try:
            db1 = get_db(db_path)
            db2 = get_db(db_path)

            assert db1 is db2
        finally:
            if os.path.exists(db_path):
                os.unlink(db_path)