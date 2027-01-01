"""Pension model for individual retirement savings accounts."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import uuid4

VALID_CURRENCIES = ("USD", "EUR", "GBP")


@dataclass
class Pension:  # pylint: disable=too-many-instance-attributes
    """Represents a pension savings pot for an individual."""

    provider: str
    owner: str
    pot_value: Decimal
    currency: str
    start_date: date = field(default_factory=date.today)
    annual_contribution: Decimal = field(default=Decimal("0"))
    notes: str = field(default="")
    id: str = field(default_factory=lambda: str(uuid4()))
    pension_type: str = ""
    equity_pct: Optional[Decimal] = None
    bond_pct: Optional[Decimal] = None
    cash_pct: Optional[Decimal] = None
    funds: str = ""
    employer_contribution: Optional[Decimal] = None

    def __post_init__(self) -> None:
        """Validate pension data."""
        # Validate provider
        self.provider = self.provider.strip()
        if not self.provider:
            raise ValueError("Provider name cannot be empty")

        # Validate owner
        self.owner = self.owner.strip()
        if not self.owner:
            raise ValueError("Owner name cannot be empty")

        # Validate pot value
        if self.pot_value < 0:
            raise ValueError("Pot value cannot be negative")

        # Validate currency
        if self.currency.upper() not in VALID_CURRENCIES:
            raise ValueError(
                f"Invalid currency. Must be one of: {', '.join(VALID_CURRENCIES)}"
            )
        self.currency = self.currency.upper()

        # Validate start date
        if not isinstance(self.start_date, date):
            raise ValueError("Start date must be a valid date")

        # Validate annual contribution
        if self.annual_contribution < 0:
            raise ValueError("Annual contribution cannot be negative")

        # Clean notes
        self.notes = self.notes.strip()
