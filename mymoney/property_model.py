"""Property asset model for MyMoneyManager."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import ClassVar, List, Optional, Tuple
from uuid import uuid4


VALID_CURRENCIES: Tuple[str, ...] = ("USD", "EUR", "GBP")


@dataclass
class Property:  # pylint: disable=too-many-instance-attributes
    """Represents a real estate property holding, which may be jointly owned."""

    property_name: str
    purchase_date: date
    purchase_price: Decimal
    current_value: Decimal
    currency: str
    owners: List[str]
    id: str = field(default_factory=lambda: str(uuid4()))
    use: str = ""
    mortgage: Optional[Decimal] = None
    mortgage_rate: Optional[Decimal] = None
    rental_income: Optional[Decimal] = None
    valuation: str = ""

    VALID_CURRENCIES: ClassVar[Tuple[str, ...]] = ("USD", "EUR", "GBP")

    def __post_init__(self) -> None:
        """Validate property fields after initialisation."""
        if not self.property_name.strip():
            raise ValueError("Property name cannot be empty.")
        if self.purchase_price < 0:
            raise ValueError("Purchase price cannot be negative.")
        if self.current_value < 0:
            raise ValueError("Current value cannot be negative.")
        if self.currency not in self.VALID_CURRENCIES:
            raise ValueError(
                f"Currency must be one of {self.VALID_CURRENCIES}, "
                f"got '{self.currency}'"
            )
        if not self.owners:
            raise ValueError("At least one owner is required.")

    @property
    def gain(self) -> Decimal:
        """Return absolute gain / loss since purchase."""
        return self.current_value - self.purchase_price

    @property
    def gain_pct(self) -> Optional[float]:
        """Return percentage gain / loss since purchase, or None if purchase price is zero."""
        if not self.purchase_price:
            return None
        return float(self.gain / self.purchase_price * 100)

    @property
    def value_per_owner(self) -> Decimal:
        """Return each owner's equal share of the current value."""
        count = len(self.owners)
        return self.current_value / Decimal(count) if count else self.current_value

    @property
    def owners_display(self) -> str:
        """Return a human-readable owner string, e.g. 'Alex & Sam'."""
        return " & ".join(self.owners)
