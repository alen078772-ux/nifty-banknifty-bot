"""Option strike selection and symbol formatting utilities."""

from dataclasses import dataclass
from enum import Enum
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)


class OptionType(Enum):
    """Option type enumeration."""
    CE = "CE"  # Call
    PE = "PE"  # Put


@dataclass
class OptionContract:
    """Represents a specific option contract."""
    symbol: str
    strike: int
    option_type: OptionType
    lot_size: int
    instrument: str

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "strike": self.strike,
            "option_type": self.option_type.value,
            "lot_size": self.lot_size,
            "instrument": self.instrument,
        }


class OptionSelector:
    """Select appropriate option strikes based on spot price and moneyness."""

    # Strike rounding steps in points
    NIFTY_STEP = 50
    BANKNIFTY_STEP = 100

    # ATM band width (percentage from spot)
    ATM_BAND_PERCENT = 1.0

    def __init__(
        self,
        nifty_lot_size: int = 75,
        banknifty_lot_size: int = 35,
    ):
        self.nifty_lot_size = nifty_lot_size
        self.banknifty_lot_size = banknifty_lot_size

    def _round_to_step(self, price: float, step: int) -> int:
        """Round price to nearest strike step."""
        return int(round(price / step) * step)

    def _get_step_for_instrument(self, instrument: str) -> int:
        """Get strike rounding step for instrument."""
        if "BANK" in instrument:
            return self.BANKNIFTY_STEP
        return self.NIFTY_STEP

    def _get_lot_size(self, instrument: str) -> int:
        """Get lot size for instrument."""
        if "BANK" in instrument:
            return self.banknifty_lot_size
        return self.nifty_lot_size

    def get_atm_strikes(
        self, spot_price: float, instrument: str
    ) -> tuple[int, int]:
        """Get ATM call and put strike prices.

        Returns:
            Tuple of (call_strike, put_strike)
        """
        step = self._get_step_for_instrument(instrument)
        atm_strike = self._round_to_step(spot_price, step)
        return atm_strike, atm_strike

    def get_otm_strikes(
        self,
        spot_price: float,
        instrument: str,
        num_strikes: int = 1,
    ) -> tuple[list[int], list[int]]:
        """Get OTM call and put strike prices.

        Args:
            spot_price: Current spot price
            instrument: Instrument name (NIFTY, BANKNIFTY)
            num_strikes: Number of strikes above/below ATM

        Returns:
            Tuple of (call_strikes, put_strikes) lists
        """
        step = self._get_step_for_instrument(instrument)
        atm_strike = self._round_to_step(spot_price, step)

        call_strikes = [atm_strike + (i * step) for i in range(1, num_strikes + 1)]
        put_strikes = [atm_strike - (i * step) for i in range(1, num_strikes + 1)]

        return call_strikes, put_strikes

    def format_symbol(
        self,
        instrument: str,
        expiry: str,
        strike: int,
        option_type: OptionType,
        lot_size: Optional[int] = None,
    ) -> str:
        """Format option symbol for NSE.

        NSE symbol format: INST<expiry><strike><CE/PE>
        Example: NIFTY25JUL25000CE

        Args:
            instrument: Symbol prefix (NIFTY, BANKNIFTY)
            expiry: Expiry date in YYMMDD format
            strike: Strike price
            option_type: CE or PE
            lot_size: Optional (not used in symbol, for info)

        Returns:
            Formatted option symbol
        """
        # Remove leading zeros from strike for formatting
        strike_str = str(int(strike))

        # Format: INST<expiry><strike><CE/PE>
        # NSE symbols are typically: NIFTY<expiry><strike><type>
        return f"{instrument}{expiry}{strike_str}{option_type.value}"

    def select_options(
        self,
        spot_price: float,
        instrument: str,
        expiry: str,
        preference: str = "ATM",
        num_strikes: int = 1,
    ) -> list[OptionContract]:
        """Select appropriate option contracts based on moneyness preference.

        Args:
            spot_price: Current spot price
            instrument: Instrument (NIFTY, BANKNIFTY)
            expiry: Expiry in YYMMDD format
            preference: "ATM", "ITM", "OTM_CALL", "OTM_PUT"
            num_strikes: Number of strikes to select

        Returns:
            List of OptionContract objects
        """
        step = self._get_step_for_instrument(instrument)
        lot_size = self._get_lot_size(instrument)

        contracts = []

        if preference == "ATM" or preference == "ATM_CALL":
            atm_strike = self._round_to_step(spot_price, step)
            symbol = self.format_symbol(
                "NIFTY" if instrument != "BANKNIFTY" else "BANKNIFTY",
                expiry,
                atm_strike,
                OptionType.CE,
            )
            contracts.append(OptionContract(
                symbol=symbol,
                strike=atm_strike,
                option_type=OptionType.CE,
                lot_size=lot_size,
                instrument=instrument,
            ))

            if preference == "ATM":
                symbol = self.format_symbol(
                    "NIFTY" if instrument != "BANKNIFTY" else "BANKNIFTY",
                    expiry,
                    atm_strike,
                    OptionType.PE,
                )
                contracts.append(OptionContract(
                    symbol=symbol,
                    strike=atm_strike,
                    option_type=OptionType.PE,
                    lot_size=lot_size,
                    instrument=instrument,
                ))

        elif preference == "OTM_CALL":
            call_strikes, _ = self.get_otm_strikes(spot_price, instrument, num_strikes)
            for strike in call_strikes:
                symbol = self.format_symbol(
                    "NIFTY" if instrument != "BANKNIFTY" else "BANKNIFTY",
                    expiry,
                    strike,
                    OptionType.CE,
                )
                contracts.append(OptionContract(
                    symbol=symbol,
                    strike=strike,
                    option_type=OptionType.CE,
                    lot_size=lot_size,
                    instrument=instrument,
                ))

        elif preference == "OTM_PUT":
            _, put_strikes = self.get_otm_strikes(spot_price, instrument, num_strikes)
            for strike in put_strikes:
                symbol = self.format_symbol(
                    "NIFTY" if instrument != "BANKNIFTY" else "BANKNIFTY",
                    expiry,
                    strike,
                    OptionType.PE,
                )
                contracts.append(OptionContract(
                    symbol=symbol,
                    strike=strike,
                    option_type=OptionType.PE,
                    lot_size=lot_size,
                    instrument=instrument,
                ))

        return contracts

    def get_spot_price_from_strike(
        self, strike: int, option_type: OptionType, premium: float
    ) -> float:
        """Estimate spot price from strike and premium (reverse calculation).

        This is approximate - actual delta-based calculation would be needed for precision.
        """
        if option_type == OptionType.CE:
            return strike + (premium * 0.5)  # Rough approximation
        else:
            return strike - (premium * 0.5)


def parse_nse_symbol(symbol: str) -> Optional[OptionContract]:
    """Parse NSE option symbol back into components.

    Example input: NIFTY25JUL25000CE
    """
    if not symbol or len(symbol) < 15:
        return None

    try:
        # Extract components (simplified parsing)
        if symbol.endswith("CE"):
            option_type = OptionType.CE
            rest = symbol[:-2]
        elif symbol.endswith("PE"):
            option_type = OptionType.PE
            rest = symbol[:-2]
        else:
            return None

        # Remove instrument prefix
        if rest.startswith("NIFTY"):
            instrument = "NIFTY"
            rest = rest[5:]
        elif rest.startswith("BANKNIFTY"):
            instrument = "BANKNIFTY"
            rest = rest[9:]
        else:
            return None

        # Extract expiry (YYMMM like 25JUL, YYMMMDD like 25DEC14, or numeric) and strike
        match = re.match(r"^(\d{2}[A-Z]{3})(\d+)$", rest)
        if match:
            ym, tail = match.groups()
            if len(tail) > 5:
                expiry = ym + tail[:2]
                strike_str = tail[2:]
            else:
                expiry = ym
                strike_str = tail
        elif len(rest) >= 10 and rest.isdigit():
            expiry = rest[:8]
            strike_str = rest[8:]
        else:
            return None

        strike = int(strike_str)

        lot_size = 75 if instrument == "NIFTY" else 35

        return OptionContract(
            symbol=symbol,
            strike=strike,
            option_type=option_type,
            lot_size=lot_size,
            instrument=instrument,
        )
    except (ValueError, IndexError):
        logger.warning(f"Failed to parse symbol: {symbol}")
        return None