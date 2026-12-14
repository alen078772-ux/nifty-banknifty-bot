"""Signal engine for generating BUY/SELL signals from OHLCV data."""

from dataclasses import dataclass
from enum import Enum
import logging
from typing import Optional

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)


class SignalType(Enum):
    """Trading signal types."""
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass
class Signal:
    """Trading signal with associated levels."""
    signal_type: SignalType
    timestamp: str
    instrument: str
    entry_price: float
    stop_loss: float
    target: float
    confidence: float
    lot_size: int

    def to_dict(self) -> dict:
        return {
            "signal_type": self.signal_type.value,
            "timestamp": self.timestamp,
            "instrument": self.instrument,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "target": self.target,
            "confidence": self.confidence,
            "lot_size": self.lot_size,
        }


class EMAIndicator:
    """Exponential Moving Average calculator."""

    def __init__(self, periods: list[int]):
        self.periods = periods

    def calculate(self, series: pd.Series) -> dict[int, pd.Series]:
        """Calculate EMA for multiple periods."""
        result = {}
        for period in self.periods:
            result[period] = series.ewm(span=period, adjust=False).mean()
        return result


class SignalEngine:
    """Engine for generating intraday trading signals."""

    def __init__(
        self,
        ema_fast: int = 9,
        ema_slow: int = 21,
        stop_loss_atr_mult: float = 2.0,
        target_atr_mult: float = 3.0,
        nifty_lot_size: int = 75,
        banknifty_lot_size: int = 35,
    ):
        self.ema_fast = ema_fast
        self.ema_slow = ema_slow
        self.stop_loss_atr_mult = stop_loss_atr_mult
        self.target_atr_mult = target_atr_mult
        self.nifty_lot_size = nifty_lot_size
        self.banknifty_lot_size = banknifty_lot_size

    def _calculate_atr(
        self, df: pd.DataFrame, period: int = 14
    ) -> pd.Series:
        """Calculate Average True Range."""
        high = df["high"]
        low = df["low"]
        close = df["close"]

        tr = pd.DataFrame({
            "tr1": high - low,
            "tr2": (high - close.shift(1)).abs(),
            "tr3": (low - close.shift(1)).abs(),
        }).max(axis=1)

        return tr.rolling(window=period).mean()

    def _get_lot_size(self, instrument: str) -> int:
        """Get lot size for instrument."""
        if "BANK" in instrument:
            return self.banknifty_lot_size
        return self.nifty_lot_size

    def generate_signal(
        self, df: pd.DataFrame, instrument: str
    ) -> Optional[Signal]:
        """Generate trading signal from OHLCV data.

        Uses EMA crossover strategy:
        - BUY when fast EMA crosses above slow EMA
        - SELL when fast EMA crosses below slow EMA
        """
        if len(df) < self.ema_slow + 5:
            logger.warning(f"Insufficient data for {instrument}")
            return None

        # Calculate EMAs
        ema_calculator = EMAIndicator([self.ema_fast, self.ema_slow])
        emas = ema_calculator.calculate(df["close"])

        ema_fast = emas[self.ema_fast]
        ema_slow = emas[self.ema_slow]

        # Get current and previous values
        current_fast = ema_fast.iloc[-1]
        previous_fast = ema_fast.iloc[-2]
        current_slow = ema_slow.iloc[-1]
        previous_slow = ema_slow.iloc[-2]

        if pd.isna(current_fast) or pd.isna(current_slow):
            return None

        current_close = df["close"].iloc[-1]

        # EMA crossover signals
        signal_type = SignalType.HOLD
        if previous_fast <= previous_slow and current_fast > current_slow:
            # Bullish crossover
            signal_type = SignalType.BUY
        elif previous_fast >= previous_slow and current_fast < current_slow:
            # Bearish crossover
            signal_type = SignalType.SELL

        # Only generate signal if there's a crossover
        if signal_type == SignalType.HOLD:
            return None

        # Calculate ATR-based stop-loss and target
        atr = self._calculate_atr(df).iloc[-1]
        if pd.isna(atr):
            atr = (df["high"].max() - df["low"].min()) / 14

        if signal_type == SignalType.BUY:
            entry_price = current_close
            stop_loss = entry_price - (atr * self.stop_loss_atr_mult)
            target = entry_price + (atr * self.target_atr_mult)
        else:
            entry_price = current_close
            stop_loss = entry_price + (atr * self.stop_loss_atr_mult)
            target = entry_price - (atr * self.target_atr_mult)

        # Calculate confidence based on EMA distance
        ema_distance = abs(current_fast - current_slow) / current_close
        confidence = min(ema_distance * 100, 100)

        return Signal(
            signal_type=signal_type,
            timestamp=df.index[-1].isoformat() if isinstance(df.index[-1], pd.Timestamp) else str(df.index[-1]),
            instrument=instrument,
            entry_price=round(entry_price, 2),
            stop_loss=round(stop_loss, 2),
            target=round(target, 2),
            confidence=round(confidence, 2),
            lot_size=self._get_lot_size(instrument),
        )


class RSIStrategy:
    """Alternative RSI-based strategy for mean reversion."""

    def __init__(self, rsi_period: int = 14, rsi_overbought: int = 70, rsi_oversold: int = 30):
        self.rsi_period = rsi_period
        self.rsi_overbought = rsi_overbought
        self.rsi_oversold = rsi_oversold

    def _calculate_rsi(self, series: pd.Series) -> pd.Series:
        """Calculate RSI indicator."""
        delta = series.diff()
        gain = delta.where(delta > 0, 0)
        loss = (-delta).where(delta < 0, 0)

        avg_gain = gain.rolling(window=self.rsi_period).mean()
        avg_loss = loss.rolling(window=self.rsi_period).mean()

        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))
        return rsi

    def generate_signal(
        self, df: pd.DataFrame, instrument: str
    ) -> Optional[Signal]:
        """Generate RSI-based signal."""
        if len(df) < self.rsi_period + 5:
            return None

        rsi = self._calculate_rsi(df["close"]).iloc[-1]
        previous_rsi = self._calculate_rsi(df["close"]).iloc[-2]
        current_close = df["close"].iloc[-1]

        if pd.isna(rsi):
            return None

        signal_type = SignalType.HOLD

        # RSI crosses above oversold
        if previous_rsi < self.rsi_oversold <= rsi:
            signal_type = SignalType.BUY
        # RSI crosses below overbought
        elif previous_rsi > self.rsi_overbought >= rsi:
            signal_type = SignalType.SELL

        if signal_type == SignalType.HOLD:
            return None

        return Signal(
            signal_type=signal_type,
            timestamp=str(pd.Timestamp.now()),
            instrument=instrument,
            entry_price=round(current_close, 2),
            stop_loss=round(current_close * 0.98, 2),
            target=round(current_close * 1.03, 2),
            confidence=75.0,
            lot_size=75,  # Default
        )