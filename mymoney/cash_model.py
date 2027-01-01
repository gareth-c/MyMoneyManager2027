"""Cash account model for MyMoneyManager."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import uuid4

from mymoney.models import VALID_CURRENCIES

ACCOUNT_TYPES = ("Demand", "Deposit")


@dataclass
class CashAccount:  # pylint: disable=too-many-instance-attributes
    """Represents a single cash or savings account."""

    owner: str
    institution: str
    currency: str
    balance: Decimal
    apr: Decimal
    date_updated: date
    account_type: str = "Demand"
    maturity_date: Optional[date] = None
    id: str = field(default_factory=lambda: str(uuid4()))
    country: str = ""
    withholding: str = ""
    guarantee: str = ""

    def __post_init__(self) -> None:
        """Validate cash account fields after initialisation."""
        if not self.owner.strip():
            raise ValueError("Owner cannot be empty.")
        if not self.institution.strip():
            raise ValueError("Institution cannot be empty.")
        if self.currency not in VALID_CURRENCIES:
            raise ValueError(
                f"Currency must be one of {VALID_CURRENCIES}, got '{self.currency}'"
            )
        if self.balance < 0:
            raise ValueError("Balance cannot be negative.")
        if self.apr < 0:
            raise ValueError("APR cannot be negative.")
        if self.account_type not in ACCOUNT_TYPES:
            raise ValueError(
                f"Account type must be one of {ACCOUNT_TYPES}, got '{self.account_type}'"
            )
        if self.account_type == "Deposit" and self.maturity_date is None:
            raise ValueError("Maturity date is required for Deposit accounts.")
        if self.account_type == "Demand" and self.maturity_date is not None:
            raise ValueError("Maturity date should not be set for Demand accounts.")

    @property
    def annual_interest(self) -> Decimal:
        """Projected interest earned over one full year at current APR."""
        return (self.balance * self.apr / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def monthly_interest(self) -> Decimal:
        """Projected interest earned per month at current APR."""
        return (self.annual_interest / Decimal("12")).quantize(Decimal("0.01"))
