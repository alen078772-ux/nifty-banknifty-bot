"""Tests for order manager."""

import asyncio
import pytest
from datetime import datetime

from execution.order_manager import OrderManager, Order, OrderStatus


class TestOrderManager:
    """Tests for order management."""

    @pytest.fixture
    def order_manager(self):
        return OrderManager(paper_trade=True)

    def test_place_order_paper_trade(self, order_manager):
        """Test paper trade order placement."""
        result = asyncio.run(order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
        ))

        assert result.success is True
        assert result.order is not None
        assert result.order.status == OrderStatus.FILLED
        assert result.order.instrument == "NIFTY"
        assert result.order.side == "BUY"

    def test_place_order_generates_idempotency_key(self, order_manager):
        """Test that idempotency keys are generated."""
        result1 = asyncio.run(order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
        ))

        assert result1.order is not None
        assert result1.order.idempotency_key != ""
        assert len(result1.order.idempotency_key) == 16

    def test_idempotency_prevents_duplicate_orders(self, order_manager):
        """Test that duplicate orders are prevented by idempotency."""
        import asyncio

        ts = datetime.now()
        result1 = asyncio.run(order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
            timestamp=ts,
        ))

        # Same order with same idempotency key
        result2 = asyncio.run(order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
            timestamp=ts,
        ))

        # Should return existing order (idempotent)
        assert result2.success is True

    def test_cancel_order(self):
        """Test order cancellation."""
        import asyncio

        # Use non-paper mode so the order remains PLACED and cancellable
        om = OrderManager(paper_trade=False)

        result = asyncio.run(om.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
        ))

        order_id = result.order.order_id
        cancel_result = asyncio.run(om.cancel_order(order_id))

        assert cancel_result.success is True
        assert cancel_result.order.status == OrderStatus.CANCELLED

    def test_get_active_orders(self, order_manager):
        """Test getting active orders."""
        import asyncio

        asyncio.run(order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
        ))

        # Paper trade fills immediately
        active = order_manager.get_active_orders()
        assert len(active) == 0  # No active orders after fill

    def test_square_off(self, order_manager):
        """Test square-off order."""
        import asyncio

        # Place initial filled order to square off
        asyncio.run(order_manager.place_order(
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
        ))

        result = asyncio.run(order_manager.square_off(
            instrument="NIFTY",
            quantity=75,
            price=15100.0,
        ))

        assert result.success is True
        assert result.order is not None

    def test_generate_order_id(self, order_manager):
        """Test order ID generation is unique."""
        ids = [order_manager._generate_order_id() for _ in range(10)]

        # All IDs should be unique
        assert len(ids) == len(set(ids))


class TestOrder:
    """Tests for Order dataclass."""

    def test_order_to_dict(self):
        """Test order serialization."""
        order = Order(
            order_id="test123",
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
            status=OrderStatus.FILLED,
            filled_quantity=75,
            filled_price=15000.0,
        )

        data = order.to_dict()
        assert data["order_id"] == "test123"
        assert data["instrument"] == "NIFTY"
        assert data["status"] == "FILLED"

    def test_order_idempotency(self):
        """Test order idempotency key field."""
        order = Order(
            order_id="test123",
            instrument="NIFTY",
            side="BUY",
            quantity=75,
            price=15000.0,
            idempotency_key="abc123",
        )

        assert hasattr(order, "idempotency_key")
        assert order.idempotency_key == "abc123"