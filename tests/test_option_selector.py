"""Tests for option selector."""

import pytest

from strategy.option_selector import (
    OptionSelector,
    OptionType,
    OptionContract,
    parse_nse_symbol,
)


class TestOptionSelector:
    """Tests for option strike selection."""

    @pytest.fixture
    def selector(self):
        return OptionSelector()

    def test_nifty_strike_rounding(self, selector):
        """Test NIFTY strike rounding to 50-point steps."""
        spot_price = 20235.7
        strike = selector._round_to_step(spot_price, 50)

        assert strike == 20250  # Rounded to nearest 50
        assert strike % 50 == 0  # Must be multiple of 50

    def test_banknifty_strike_rounding(self, selector):
        """Test BANKNIFTY strike rounding to 100-point steps."""
        spot_price = 40567.3
        strike = selector._round_to_step(spot_price, 100)

        assert strike == 40600  # Rounded to nearest 100
        assert strike % 100 == 0  # Must be multiple of 100

    def test_get_atm_strikes_nifty(self, selector):
        """Test ATM strike calculation for NIFTY."""
        spot = 20235.7
        call_strike, put_strike = selector.get_atm_strikes(spot, "NIFTY")

        assert call_strike == put_strike  # ATM should be same
        assert call_strike == 20250

    def test_get_atm_strikes_banknifty(self, selector):
        """Test ATM strike calculation for BANKNIFTY."""
        spot = 40567.3
        call_strike, put_strike = selector.get_atm_strikes(spot, "BANKNIFTY")

        assert call_strike == put_strike
        assert call_strike == 40600

    def test_get_otm_strikes(self, selector):
        """Test OTM strike calculation."""
        spot = 20235.7
        call_strikes, put_strikes = selector.get_otm_strikes(
            spot, "NIFTY", num_strikes=2
        )

        assert len(call_strikes) == 2
        assert len(put_strikes) == 2

        # Call strikes should be above ATM
        assert all(s > 20250 for s in call_strikes)

        # Put strikes should be below ATM
        assert all(s < 20250 for s in put_strikes)

    def test_format_symbol_nifty(self, selector):
        """Test NIFTY symbol formatting."""
        symbol = selector.format_symbol("NIFTY", "25JUL25", 25000, OptionType.CE)

        assert "NIFTY" in symbol
        assert "CE" in symbol
        assert "25000" in symbol

    def test_format_symbol_banknifty(self, selector):
        """Test BANKNIFTY symbol formatting."""
        symbol = selector.format_symbol("BANKNIFTY", "25JUL25", 40000, OptionType.PE)

        assert "BANKNIFTY" in symbol
        assert "PE" in symbol
        assert "40000" in symbol

    def test_select_atm_options(self, selector):
        """Test selecting ATM options."""
        contracts = selector.select_options(20235.0, "NIFTY", "25JUL25", "ATM")

        assert len(contracts) == 2  # CE and PE
        assert all(c.instrument == "NIFTY" for c in contracts)

        # One should be CE, one PE
        types = {c.option_type for c in contracts}
        assert OptionType.CE in types
        assert OptionType.PE in types

    def test_select_otm_call_options(self, selector):
        """Test selecting OTM call options."""
        contracts = selector.select_options(
            20200.0, "NIFTY", "25JUL25", "OTM_CALL", num_strikes=3
        )

        assert len(contracts) == 3
        assert all(c.option_type == OptionType.CE for c in contracts)

    def test_select_otm_put_options(self, selector):
        """Test selecting OTM put options."""
        contracts = selector.select_options(
            20200.0, "NIFTY", "25JUL25", "OTM_PUT", num_strikes=2
        )

        assert len(contracts) == 2
        assert all(c.option_type == OptionType.PE for c in contracts)

    def test_lot_sizes(self, selector):
        """Test lot size retrieval."""
        assert selector._get_lot_size("NIFTY") == 75
        assert selector._get_lot_size("BANKNIFTY") == 35

    def test_step_sizes(self, selector):
        """Test step size retrieval."""
        assert selector._get_step_for_instrument("NIFTY") == 50
        assert selector._get_step_for_instrument("BANKNIFTY") == 100


class TestParseNseSymbol:
    """Tests for NSE symbol parsing."""

    def test_parse_nifty_ce(self):
        """Test parsing NIFTY call symbol."""
        result = parse_nse_symbol("NIFTY25JUL25000CE")

        assert result is not None
        assert result.instrument == "NIFTY"
        assert result.strike == 25000
        assert result.option_type == OptionType.CE

    def test_parse_banknifty_pe(self):
        """Test parsing BANKNIFTY put symbol."""
        result = parse_nse_symbol("BANKNIFTY25JUL40000PE")

        assert result is not None
        assert result.instrument == "BANKNIFTY"
        assert result.strike == 40000
        assert result.option_type == OptionType.PE

    def test_parse_invalid_symbol(self):
        """Test parsing invalid symbol returns None."""
        assert parse_nse_symbol("INVALID") is None
        assert parse_nse_symbol("") is None
        assert parse_nse_symbol("NIFTY25JUL12CE") is None  # Too short

    def test_parse_returns_option_contract(self):
        """Test that parsed symbol returns OptionContract."""
        result = parse_nse_symbol("NIFTY25JUL20000CE")

        assert isinstance(result, OptionContract)
        assert hasattr(result, "symbol")
        assert hasattr(result, "strike")
        assert hasattr(result, "option_type")


class TestOptionContract:
    """Tests for OptionContract dataclass."""

    def test_to_dict(self):
        """Test option contract serialization."""
        contract = OptionContract(
            symbol="NIFTY25JUL25000CE",
            strike=25000,
            option_type=OptionType.CE,
            lot_size=75,
            instrument="NIFTY",
        )

        data = contract.to_dict()

        assert data["symbol"] == "NIFTY25JUL25000CE"
        assert data["strike"] == 25000
        assert data["option_type"] == "CE"
        assert data["lot_size"] == 75