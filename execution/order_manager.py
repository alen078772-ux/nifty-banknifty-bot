"""Order manager for placing and tracking orders."""

import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class OrderStatus(Enum):
    """Order lifecycle states."""
    PENDING = "PENDING"
    PLACED = "PLACED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    SQUARE_OFF = "SQUARE_OFF"


@dataclass
class Order:
    """Trading order representation."""
    order_id: str
    instrument: str
    side: str  # "BUY" or "SELL"
    quantity: int
    price: float
    order_type: str = "LIMIT"
    tif: str = "DAY"
    status: OrderStatus = OrderStatus.PENDING
    placed_at: Optional[datetime] = None
    filled_at: Optional[datetime] = None
    filled_quantity: int = 0
    filled_price: float = 0.0
    parent_order_id: Optional[str] = None
    idempotency_key: str = ""

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "instrument": self.instrument,
            "side": self.side,
            "quantity": self.quantity,
            "price": self.price,
            "order_type": self.order_type,
            "status": self.status.value,
            "placed_at": self.placed_at.isoformat() if self.placed_at else None,
            "filled_at": self.filled_at.isoformat() if self.filled_at else None,
            "filled_quantity": self.filled_quantity,
            "filled_price": self.filled_price,
            "idempotency_key": self.idempotency_key,
        }


@dataclass
class OrderResult:
    """Result of an order operation."""
    success: bool
    order: Optional[Order]
    error_message: str = ""


class OrderManager:
    """Manages order placement, tracking, and cancellation."""

    def __init__(self, paper_trade: bool = True, max_retries: int = 3):
        self.paper_trade = paper_trade
        self.max_retries = max_retries
        self._orders: dict[str, Order] = {}
        self._idempotency_index: dict[str, str] = {}  # key -> order_id
        self._retry_count: int = 0

    def _generate_idempotency_key(
        self,
        instrument: str,
        side: str,
        quantity: int,
        price: float,
        timestamp: datetime,
    ) -> str:
        """Generate idempotency key to prevent duplicate orders."""
        key_data = f"{instrument}|{side}|{quantity}|{price}|{timestamp.isoformat()}"
        return hashlib.sha256(key_data.encode()).hexdigest()[:16]

    def _generate_order_id(self) -> str:
        """Generate unique order ID."""
        return str(uuid.uuid4())[:12]

    async def place_order(
        self,
        instrument: str,
        side: str,
        quantity: int,
        price: float,
        order_type: str = "LIMIT",
        tif: str = "DAY",
        timestamp: Optional[datetime] = None,
    ) -> OrderResult:
        """Place a new order.

        Args:
            instrument: Trading instrument (NIFTY, BANKNIFTY)
            side: "BUY" or "SELL"
            quantity: Number of lots
            price: Limit price
            order_type: "LIMIT" or "MARKET"
            tif: Time in force

        Returns:
            OrderResult with success status and order details
        """
        if timestamp is None:
            timestamp = datetime.now()

        # Generate idempotency key
        idem_key = self._generate_idempotency_key(
            instrument, side, quantity, price, timestamp
        )

        # Check if order already exists (idempotency)
        if idem_key in self._idempotency_index:
            existing_order_id = self._idempotency_index[idem_key]
            existing = self._orders.get(existing_order_id)
            if existing and existing.status in (
                OrderStatus.PLACED,
                OrderStatus.PARTIALLY_FILLED,
                OrderStatus.FILLED,
            ):
                logger.info(
                    f"Duplicate order prevented for {instrument} {side} "
                    f"{quantity} lots at {price}"
                )
                return OrderResult(
                    success=True,
                    order=existing,
                    error_message="Order already placed (idempotency)",
                )

        # Create order
        order_id = self._generate_order_id()
        order = Order(
            order_id=order_id,
            instrument=instrument,
            side=side,
            quantity=quantity,
            price=price,
            order_type=order_type,
            tif=tif,
            placed_at=timestamp,
            idempotency_key=idem_key,
        )

        if self.paper_trade:
            # Simulate instant fill for paper trading
            await self._simulate_fill(order)
        else:
            # In live mode, would call broker API here
            order.status = OrderStatus.PLACED
            logger.info(f"Order placed: {order.to_dict()}")

        self._orders[order_id] = order
        self._idempotency_index[idem_key] = order_id

        return OrderResult(success=True, order=order)

    async def _simulate_fill(self, order: Order) -> None:
        """Simulate order fill for paper trading."""
        order.status = OrderStatus.FILLED
        order.filled_at = datetime.now()
        order.filled_quantity = order.quantity
        order.filled_price = order.price
        logger.info(f"Paper trade filled: {order.instrument} {order.side} "
                   f"{order.filled_quantity} @ {order.filled_price}")

    async def modify_order(
        self, order_id: str, new_price: float
    ) -> OrderResult:
        """Modify an existing order (price only)."""
        order = self._orders.get(order_id)
        if not order:
            return OrderResult(
                success=False,
                order=None,
                error_message=f"Order {order_id} not found",
            )

        if order.status != OrderStatus.PLACED:
            return OrderResult(
                success=False,
                order=order,
                error_message=f"Cannot modify order in {order.status} state",
            )

        order.price = new_price
        logger.info(f"Order modified: {order_id} -> {new_price}")
        return OrderResult(success=True, order=order)

    async def cancel_order(self, order_id: str) -> OrderResult:
        """Cancel an existing order."""
        order = self._orders.get(order_id)
        if not order:
            return OrderResult(
                success=False,
                order=None,
                error_message=f"Order {order_id} not found",
            )

        if order.status in (OrderStatus.FILLED, OrderStatus.CANCELLED):
            return OrderResult(
                success=False,
                order=order,
                error_message=f"Order already {order.status}",
            )

        order.status = OrderStatus.CANCELLED
        logger.info(f"Order cancelled: {order_id}")
        return OrderResult(success=True, order=order)

    async def square_off(
        self, instrument: str, quantity: int, price: float
    ) -> OrderResult:
        """Place a square-off order for an existing position."""
        timestamp = datetime.now()

        # Determine side for square-off
        existing = None
        for ord_id, ord in self._orders.items():
            if ord.instrument == instrument and ord.status == OrderStatus.FILLED:
                existing = ord
                break

        if existing is None:
            return OrderResult(
                success=False,
                order=None,
                error_message=f"No filled position found for {instrument}",
            )

        side = "SELL" if existing.side == "BUY" else "BUY"

        order_id = self._generate_order_id()
        order = Order(
            order_id=order_id,
            instrument=instrument,
            side=side,
            quantity=quantity,
            price=price,
            order_type="LIMIT",
            tif="GTC",  # Good Till Cancelled for square-off
            placed_at=timestamp,
            status=OrderStatus.SQUARE_OFF if self.paper_trade else OrderStatus.PLACED,
        )

        if self.paper_trade:
            order.filled_at = datetime.now()
            order.filled_quantity = quantity
            order.filled_price = price

        self._orders[order_id] = order
        logger.info(f"Square-off order: {instrument} {side} {quantity}")
        return OrderResult(success=True, order=order)

    async def place_order_with_retry(
        self,
        instrument: str,
        side: str,
        quantity: int,
        price: float,
        order_type: str = "LIMIT",
        tif: str = "DAY",
        timestamp: Optional[datetime] = None,
    ) -> OrderResult:
        """Place order with automatic retry on failure.

        Uses idempotency keys to ensure no duplicate orders on retries.
        """
        last_result: Optional[OrderResult] = None

        for attempt in range(self.max_retries):
            try:
                if last_result and not last_result.success:
                    logger.warning(
                        f"Retry {attempt + 1}/{self.max_retries} for {instrument}"
                    )

                result = await self.place_order(
                    instrument=instrument,
                    side=side,
                    quantity=quantity,
                    price=price,
                    order_type=order_type,
                    tif=tif,
                    timestamp=timestamp,
                )

                if result.success:
                    return result

                last_result = result

            except Exception as e:
                logger.error(f"Error placing order (attempt {attempt + 1}): {e}")
                last_result = OrderResult(
                    success=False,
                    order=None,
                    error_message=str(e),
                )

        return last_result  # type: ignore

    def get_order(self, order_id: str) -> Optional[Order]:
        """Get order by ID."""
        return self._orders.get(order_id)

    def get_active_orders(self, instrument: Optional[str] = None) -> list[Order]:
        """Get active (non-filled, non-cancelled) orders."""
        active = []
        for order in self._orders.values():
            if order.status in (OrderStatus.PENDING, OrderStatus.PLACED, OrderStatus.PARTIALLY_FILLED):
                if instrument is None or order.instrument == instrument:
                    active.append(order)
        return active

    def clear_order(self, order_id: str) -> None:
        """Remove order from tracking (after fully processed)."""
        if order_id in self._orders:
            del self._orders[order_id]

    def update_order_status(
        self, order_id: str, status: OrderStatus, **kwargs
    ) -> bool:
        """Update order status externally (e.g., from broker callback)."""
        order = self._orders.get(order_id)
        if not order:
            return False

        order.status = status
        for key, value in kwargs.items():
            if hasattr(order, key):
                setattr(order, key, value)

        return True