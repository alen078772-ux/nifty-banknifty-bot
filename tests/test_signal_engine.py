"""Tests for signal engine."""

import pytest
import pandas as pd
from datetime import datetime

from strategy.signal_engine import SignalEngine, EMAIndicator, SignalType


class TestEMAIndicator:
    """Tests for EMA indicator calculations."""

    def test_calculate_single_ema(self):
        """Test EMA calculation for single period."""
        series = pd.Series([100 + i * 0.1 for i in range(30)], dtype=float)

        ema = EMAIndicator([20])
        result = ema.calculate(series)

        assert 20 in result
        assert len(result[20]) == 30

    def test_calculate_multiple_emas(self):
        """Test EMA calculation for multiple periods."""
        series = pd.Series([100 + i * 0.1 for i in range(30)], dtype=float)

        ema = EMAIndicator([9, 21])
        result = ema.calculate(series)

        assert 9 in result
        assert 21 in result


class TestSignalEngine:
    """Tests for signal generation."""

    @pytest.fixture
    def signal_engine(self):
        return SignalEngine()

    @pytest.fixture
    def sample_candles(self):
        """Create sample candle data for testing."""
        dates = pd.date_range(end=datetime.now(), periods=100, freq="5min")
        prices = [100 + i * 0.05 for i in range(100)]

        return pd.DataFrame({
            "open": [p * 0.99 for p in prices],
            "high": [p * 1.01 for p in prices],
            "low": [p * 0.98 for p in prices],
            "close": prices,
            "volume": [1000 + i * 10 for i in range(100)],
        }, index=dates)

    def test_generate_signal_insufficient_data(self, signal_engine):
        """Test that signal returns None with insufficient data."""
        df = pd.DataFrame({
            "open": [100],
            "high": [101],
            "low": [99],
            "close": [100],
            "volume": [1000],
        })

        signal = signal_engine.generate_signal(df, "NIFTY")
        assert signal is None

    def test_signal_properties(self, signal_engine, sample_candles):
        """Test that generated signal has correct properties."""
        signal = signal_engine.generate_signal(sample_candles, "NIFTY")

        if signal is not None:  # May be None if no crossover
            assert signal.signal_type in (SignalType.BUY, SignalType.SELL)
            assert signal.instrument == "NIFTY"
            assert signal.lot_size == 75
            assert signal.confidence > 0
            assert len(signal.timestamp) > 0

    def test_lot_size_nifty(self, signal_engine):
        """Test lot size is correctly set for NIFTY."""
        lot_size = signal_engine._get_lot_size("NIFTY")
        assert lot_size == 75

    def test_lot_size_banknifty(self, signal_engine):
        """Test lot size is correctly set for BANKNIFTY."""
        lot_size = signal_engine._get_lot_size("BANKNIFTY")
        assert lot_size == 35

    def test_calculate_atr(self, signal_engine, sample_candles):
        """Test ATR calculation."""
        atr = signal_engine._calculate_atr(sample_candles)

        assert len(atr) == len(sample_candles)
        assert atr.iloc[-1] > 0