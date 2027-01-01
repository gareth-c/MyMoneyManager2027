"""User profile model for MyMoneyManager."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional


VALID_ROLES = ("Parent", "Child")
MIN_RETIREMENT_AGE = 55
MAX_RETIREMENT_AGE = 80


@dataclass
class User:  # pylint: disable=too-many-instance-attributes
    """User profile with personal details and retirement information."""

    name: str
    date_of_birth: date
    retirement_age: int
    role: str
    residence: str = ""
    tax_rate: Optional[Decimal] = None
    salary: Optional[Decimal] = None
    employer: str = ""
    risk: str = ""
    trading_window: str = ""

    @property
    def retirement_date(self) -> date:
        """Calculate retirement date from birth date and retirement age."""
        dob = self.date_of_birth
        return dob.replace(year=dob.year + self.retirement_age)

    def validate(self) -> tuple[bool, str]:
        """Validate user fields. Returns (valid, error_message)."""
        error = self._validate_name()
        if error:
            return False, error

        error = self._validate_dob()
        if error:
            return False, error

        error = self._validate_retirement_age()
        if error:
            return False, error

        error = self._validate_role()
        if error:
            return False, error

        return True, ""

    def _validate_name(self) -> str:
        """Validate name field. Returns error message or empty string."""
        if not self.name or not isinstance(self.name, str):
            return "Name is required"
        if len(self.name) > 50:
            return "Name must be 50 characters or less"
        return ""

    def _validate_dob(self) -> str:
        """Validate date of birth field. Returns error message or empty string."""
        if not isinstance(self.date_of_birth, date):
            return "Date of birth must be a valid date"
        if self.date_of_birth > date.today():
            return "Date of birth cannot be in the future"
        return ""

    def _validate_retirement_age(self) -> str:
        """Validate retirement age field. Returns error message or empty string."""
        if not isinstance(self.retirement_age, int):
            return "Retirement age must be a number"
        if self.retirement_age < MIN_RETIREMENT_AGE or self.retirement_age > MAX_RETIREMENT_AGE:
            msg = f"Retirement age must be between {MIN_RETIREMENT_AGE} and {MAX_RETIREMENT_AGE}"
            return msg
        return ""

    def _validate_role(self) -> str:
        """Validate role field. Returns error message or empty string."""
        if self.role not in VALID_ROLES:
            roles = ", ".join(VALID_ROLES)
            return f"Role must be one of: {roles}"
        return ""
