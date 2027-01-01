"""Data models for the MyMoneyManager application."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import uuid4

VALID_CURRENCIES = ("USD", "EUR", "GBP")

# S = Stock, E = ETF, R = RSU (Restricted Stock Unit, granted/vested)
VALID_TYPES = ("S", "E", "R")
ASSET_TYPE_LABELS = {"S": "Stock", "E": "ETF", "R": "RSU"}


@dataclass
class Asset:  # pylint: disable=too-many-instance-attributes
    """Represents a financial asset or stock holding."""

    date: date
    description: str
    symbol: str
    exchange: str
    platform: str
    shares: Decimal
    purchase_price: Decimal
    currency: str
    asset_type: str
    owner: str
    id: str = field(default_factory=lambda: str(uuid4()))
    isin: str = ""

    def __post_init__(self) -> None:
        """Validate asset fields after initialisation."""
        if self.currency not in VALID_CURRENCIES:
            raise ValueError(
                f"Currency must be one of {VALID_CURRENCIES}, got '{self.currency}'"
            )
        if self.asset_type not in VALID_TYPES:
            raise ValueError(
                f"Type must be one of {VALID_TYPES}, got '{self.asset_type}'"
            )
        if self.shares <= 0:
            raise ValueError("Shares must be a positive number.")
        if self.purchase_price < 0:
            raise ValueError("Purchase price cannot be negative.")
        if not self.owner.strip():
            raise ValueError("Owner cannot be empty.")


@dataclass
class FutureRSU:
    """Represents a future RSU (Restricted Stock Unit) grant pending vesting.

    Note: Vested RSUs are stored as Asset records with asset_type="R" in assets.csv.
    """

    grant_date: date
    description: str
    symbol: str
    exchange: str
    platform: str
    shares: Decimal
    grant_price: Decimal
    vesting_date: date
    currency: str
    owner: str
    id: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self) -> None:
        """Validate RSU fields after initialisation."""
        if self.currency not in VALID_CURRENCIES:
            raise ValueError(
                f"Currency must be one of {VALID_CURRENCIES}, got '{self.currency}'"
            )
        if self.shares <= 0:
            raise ValueError("Shares must be a positive number.")
        if self.grant_price < 0:
            raise ValueError("Grant price cannot be negative.")
        if not self.owner.strip():
            raise ValueError("Owner cannot be empty.")
