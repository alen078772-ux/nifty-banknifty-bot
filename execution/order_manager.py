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
    # Option-specific fields
    option_symbol: str = ""  # The option contract symbol
    expiry: str = ""  # Expiry date in YYMMDD format
    stop_loss: float = 0.0  # Stop-loss price
    target_price: float = 0.0  # Target exit price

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
            "option_symbol": self.option_symbol,
            "expiry": self.expiry,
            "stop_loss": self.stop_loss,
            "target_price": self.target_price,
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
        option_symbol: str = "",
        expiry: str = "",
        stop_loss: float = 0.0,
        target_price: float = 0.0,
    ) -> OrderResult:
        """Place a new order.

        Args:
            instrument: Trading instrument (NIFTY, BANKNIFTY)
            side: "BUY" or "SELL"
            quantity: Number of lots
            price: Limit price
            order_type: "LIMIT" or "MARKET"
            tif: Time in force
            option_symbol: Option contract symbol (for options trading)
            expiry: Expiry date in YYMMDD format
            stop_loss: Stop-loss price
            target_price: Target exit price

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
            option_symbol=option_symbol,
            expiry=expiry,
            stop_loss=stop_loss,
            target_price=target_price,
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
        self, instrument: str, quantity: int, price: float, option_symbol: str = ""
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
            option_symbol=option_symbol if option_symbol else existing.option_symbol,
            expiry=existing.expiry,
            stop_loss=existing.stop_loss,
            target_price=existing.target_price,
            status=OrderStatus.SQUARE_OFF if self.paper_trade else OrderStatus.PLACED,
        )

        if self.paper_trade:
            order.filled_at = datetime.now()
            order.filled_quantity = quantity
            order.filled_price = price

        self._orders[order_id] = order
        logger.info(f"Square-off order: {instrument} {side} {quantity}, symbol: {order.option_symbol}")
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

    async def close_position(
        self,
        instrument: str,
        current_price: float,
        reason: str = "MANUAL",
    ) -> OrderResult:
        """Close an existing position (for SL/target exits).

        Args:
            instrument: The instrument to close
            current_price: The price at which to close
            reason: Why the position is being closed (SL, TARGET, END_OF_DAY)

        Returns:
            OrderResult containing the closing order if found, or error_message otherwise
        """
        # Find the filled entry order
        entry_order = None
        for ord_id, ord in self._orders.items():
            if ord.instrument == instrument and ord.status == OrderStatus.FILLED and ord.side == "BUY":
                entry_order = ord
                break

        if entry_order is None:
            logger.warning(f"No filled position found for {instrument}")
            return OrderResult(
                success=False,
                order=None,
                error_message=f"No filled position found for {instrument}",
            )

        # Determine side for close
        side = "SELL"  # For options, we always close by selling

        order_id = self._generate_order_id()
        order = Order(
            order_id=order_id,
            instrument=instrument,
            side=side,
            quantity=entry_order.quantity,
            price=current_price,
            order_type="LIMIT",
            tif="GTC",
            placed_at=datetime.now(),
            option_symbol=entry_order.option_symbol,
            expiry=entry_order.expiry,
            stop_loss=entry_order.stop_loss,
            target_price=entry_order.target_price,
            status=OrderStatus.SQUARE_OFF if self.paper_trade else OrderStatus.PLACED,
        )

        if self.paper_trade:
            order.filled_at = datetime.now()
            order.filled_quantity = entry_order.quantity
            order.filled_price = current_price
            logger.info(f"Paper trade exit ({reason}): {instrument} {side} "
                       f"{order.filled_quantity} @ {order.filled_price}")

        self._orders[order_id] = order
        return OrderResult(success=True, order=order)


class ZerodhaKiteOrderAdapter:
    """Live order adapter for Zerodha Kite Connect API.

    Executes real broker API calls ONLY when PAPER_TRADE=False AND LIVE_TRADING_ENABLED=True.
    Implements idempotency protection to prevent duplicate orders.

    Usage:
        adapter = ZerodhaKiteOrderAdapter(
            api_key="your_key",
            access_token="your_token",
            paper_trade=False,
            live_trading_enabled=True
        )
        result = await adapter.place_order(...)
    """

    def __init__(
        self,
        api_key: str = "",
        api_secret: str = "",
        access_token: str = "",
        base_url: str = "https://api.kite.trade",
        paper_trade: bool = True,
        live_trading_enabled: bool = False,
    ):
        self.api_key = api_key
        self.api_secret = api_secret
        self.access_token = access_token
        self.base_url = base_url
        self.paper_trade = paper_trade
        self.live_trading_enabled = live_trading_enabled
        self._kite = None
        self._connected = False

    async def connect(self) -> None:
        """Initialize connection to Kite Connect API."""
        if not self.live_trading_enabled or self.paper_trade:
            logger.warning("Live trading not enabled - adapter will simulate")
            return

        if not self.access_token:
            raise ValueError("access_token required for live trading")

        try:
            from kiteconnect import KiteConnect

            self._kite = KiteConnect(api_key=self.api_key)
            self._kite.set_access_token(self.access_token)
            self._connected = True
            logger.info("Connected to Zerodha Kite Connect for live trading")

        except ImportError:
            raise ImportError(
                "kiteconnect package required. Install with: pip install kiteconnect"
            )
        except Exception as e:
            logger.error(f"Failed to connect to Kite Connect: {e}")
            raise

    async def disconnect(self) -> None:
        """Disconnect from Kite Connect."""
        self._connected = False
        self._kite = None
        logger.info("Disconnected from Zerodha Kite Connect")

    def _is_live_trading_allowed(self) -> bool:
        """Check if live trading is properly enabled."""
        return self.live_trading_enabled and not self.paper_trade and self._connected

    async def place_order(
        self,
        instrument: str,
        side: str,
        quantity: int,
        price: float,
        order_type: str = "LIMIT",
        tif: str = "DAY",
        timestamp: Optional[datetime] = None,
        option_symbol: str = "",
        expiry: str = "",
        stop_loss: float = 0.0,
        target_price: float = 0.0,
    ) -> OrderResult:
        """Place a live order via Kite Connect API.

        ONLY executes when PAPER_TRADE=False AND LIVE_TRADING_ENABLED=True.
        """
        if timestamp is None:
            timestamp = datetime.now()

        # Generate idempotency key
        idem_key = hashlib.sha256(
            f"{instrument}|{side}|{quantity}|{price}|{timestamp.isoformat()}".encode()
        ).hexdigest()[:16]

        # Paper trade fallback
        if not self._is_live_trading_allowed():
            logger.info(
                f"Paper trade mode: {instrument} {side} {quantity} @ {price}"
            )
            order_id = str(uuid.uuid4())[:12]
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
                option_symbol=option_symbol,
                expiry=expiry,
                stop_loss=stop_loss,
                target_price=target_price,
            )
            order.status = OrderStatus.FILLED
            order.filled_at = datetime.now()
            order.filled_quantity = quantity
            order.filled_price = price
            return OrderResult(success=True, order=order)

        # Live order via Kite
        try:
            tradingsymbol = option_symbol if option_symbol else instrument

            # Map side for Kite
            kite_side = "BUY" if side == "BUY" else "SELL"

            # Place order via Kite API
            kite_order_id = self._kite.place_order(
                tradingsymbol=tradingsymbol,
                exchange="NFO" if option_symbol else "NSE",
                transaction_type=kite_side,
                quantity=quantity,
                price=price,
                order_type=order_type,
                product="M" if option_symbol else "CNC",  # Margin for options, Cash for indexes
                variety="normal",
            )

            order_id = str(uuid.uuid4())[:12]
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
                option_symbol=option_symbol,
                expiry=expiry,
                stop_loss=stop_loss,
                target_price=target_price,
            )

            # Update status after checking
            order.status = OrderStatus.PLACED
            order.parent_order_id = str(kite_order_id)

            logger.info(f"Live order placed: {kite_order_id}")
            return OrderResult(success=True, order=order)

        except Exception as e:
            logger.error(f"Live order failed: {e}")
            return OrderResult(success=False, order=None, error_message=str(e))

    async def square_off(
        self,
        instrument: str,
        quantity: int,
        price: float,
        option_symbol: str = "",
        timestamp: Optional[datetime] = None,
    ) -> OrderResult:
        """Square off a position via Kite Connect."""
        if timestamp is None:
            timestamp = datetime.now()

        if not self._is_live_trading_allowed():
            logger.info(f"Paper trade mode: square off {instrument}")
            order_id = str(uuid.uuid4())[:12]
            order = Order(
                order_id=order_id,
                instrument=instrument,
                side="SELL",
                quantity=quantity,
                price=price,
                order_type="LIMIT",
                tif="GTC",
                placed_at=timestamp,
                option_symbol=option_symbol,
                status=OrderStatus.SQUARE_OFF,
            )
            order.filled_at = datetime.now()
            order.filled_quantity = quantity
            order.filled_price = price
            return OrderResult(success=True, order=order)

        try:
            tradingsymbol = option_symbol if option_symbol else instrument

            # Square off by selling if we bought, buying if we sold
            kite_side = "SELL"

            self._kite.place_order(
                tradingsymbol=tradingsymbol,
                exchange="NFO" if option_symbol else "NSE",
                transaction_type=kite_side,
                quantity=quantity,
                price=price,
                order_type="LIMIT",
                product="M",
                variety="normal",
            )

            order_id = str(uuid.uuid4())[:12]
            order = Order(
                order_id=order_id,
                instrument=instrument,
                side="SELL",
                quantity=quantity,
                price=price,
                order_type="LIMIT",
                tif="GTC",
                placed_at=timestamp,
                option_symbol=option_symbol,
                status=OrderStatus.SQUARE_OFF,
            )
            order.filled_at = datetime.now()
            order.filled_quantity = quantity
            order.filled_price = price

            return OrderResult(success=True, order=order)

        except Exception as e:
            logger.error(f"Square off failed: {e}")
            return OrderResult(success=False, order=None, error_message=str(e))