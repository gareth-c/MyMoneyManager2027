#!/usr/bin/env python3
"""Backfill networth_over_time.json for the last 60 days.

Strategy:
  - Investments (stocks/ETFs/RSUs): use daily price cache to value each lot
    at closing price for each day, converted to base currency via FX rates.
  - Cash, pensions, properties: treated as static (current value used for
    every historical day, since we have no balance history).
  - Groups totals by owner and records the combined "All" total.
  - Merges into any existing networth_over_time.json without overwriting days
    that already have data.
  - Filters single-character malformed owner names (corruption artifact).
  - Writes atomically (temp file → rename).
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from mymoney import db  # pylint: disable=wrong-import-position
from mymoney.cash_store import CashStore  # pylint: disable=wrong-import-position
from mymoney.data_store import DataStore  # pylint: disable=wrong-import-position
from mymoney.pension_store import PensionStore  # pylint: disable=wrong-import-position
from mymoney.property_store import PropertyStore  # pylint: disable=wrong-import-position

BACKFILL_DAYS = 60
BASE_CURRENCY = "EUR"
DATA_DIR = Path("data")
CACHE_DIR = DATA_DIR / "cache"

def _load_fx_rates() -> Dict[str, float]:
    """Load cached FX rates. Falls back to 1.0 (same currency) on error."""
    fx_path = CACHE_DIR / "fx_rate_cache.json"
    if not fx_path.exists():
        return {}
    try:
        with open(fx_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {k: float(v) for k, v in data.get("rates", {}).items()}
    except (IOError, json.JSONDecodeError, ValueError):
        return {}


def _fx_to_base(currency: str, fx_rates: Dict[str, float]) -> float:
    """Return the multiplier to convert currency → BASE_CURRENCY."""
    if currency == BASE_CURRENCY:
        return 1.0
    key = f"{currency}/{BASE_CURRENCY}"
    return fx_rates.get(key, 1.0)


def _load_daily_prices() -> Dict[str, Dict[str, float]]:
    """Load daily price cache keyed by symbol → {date: price}."""
    path = CACHE_DIR / "price_cache_daily.json"
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return {sym: v.get("dates", {}) for sym, v in raw.items()}
    except (IOError, json.JSONDecodeError):
        return {}


def _closest_price(dates: Dict[str, float], target_date: str) -> Optional[float]:
    """Return the price on target_date, or the most recent prior trading day."""
    if target_date in dates:
        return dates[target_date]
    # Walk back up to 7 days to find last trading day
    dt = datetime.strptime(target_date, "%Y-%m-%d")
    for _ in range(7):
        dt -= timedelta(days=1)
        candidate = dt.strftime("%Y-%m-%d")
        if candidate in dates:
            return dates[candidate]
    return None


def _load_assets() -> List[Dict]:
    """Return every holding."""
    return [{"Owner": a.owner, "Symbol": a.symbol, "Shares": a.shares, "Currency": a.currency,
             "Purchase Price": a.purchase_price, "Date": a.date.isoformat()}
            for a in DataStore().load_all()]


def _load_cash() -> List[Dict]:
    """Return every cash account."""
    return [{"Owner": c.owner, "Balance": c.balance, "Currency": c.currency}
            for c in CashStore().load_all()]


def _load_pensions() -> List[Dict]:
    """Return every pension."""
    return [{"Owner": p.owner, "PotValue": p.pot_value, "Currency": p.currency}
            for p in PensionStore().load_all()]


def _load_properties() -> List[Dict]:
    """Return every property."""
    return [{"Owners": ";".join(p.owners), "CurrentValue": p.current_value,
             "Currency": p.currency}
            for p in PropertyStore().load_all()]


def _compute_static_by_owner(fx_rates: Dict[str, float]) -> Dict[str, float]:
    """Compute static net worth (cash + pensions + properties) per owner."""
    totals: Dict[str, float] = {}

    # Cash accounts
    for row in _load_cash():
        owner = row.get("Owner", "").strip()
        if len(owner) <= 1:
            continue
        balance = float(row.get("Balance", 0) or 0)
        currency = row.get("Currency", BASE_CURRENCY).strip()
        totals[owner] = totals.get(owner, 0.0) + balance * _fx_to_base(currency, fx_rates)

    # Pensions
    for row in _load_pensions():
        owner = row.get("Owner", "").strip()
        if len(owner) <= 1:
            continue
        pot = float(row.get("PotValue", 0) or 0)
        currency = row.get("Currency", BASE_CURRENCY).strip()
        totals[owner] = totals.get(owner, 0.0) + pot * _fx_to_base(currency, fx_rates)

    # Properties (split equally among owners)
    for row in _load_properties():
        owners_str = row.get("Owners", "").strip()
        owners = [o.strip() for o in owners_str.split(";") if o.strip() and len(o.strip()) > 1]
        if not owners:
            continue
        value = float(row.get("CurrentValue", 0) or 0)
        currency = row.get("Currency", BASE_CURRENCY).strip()
        per_owner = value * _fx_to_base(currency, fx_rates) / len(owners)
        for owner in owners:
            totals[owner] = totals.get(owner, 0.0) + per_owner

    return totals


def _asset_value_on_date(
    row: Dict[str, str],
    daily_prices: Dict[str, Dict[str, float]],
    fx_rates: Dict[str, float],
    date_str: str,
) -> float:
    """Return the value of a single asset lot on a given date in base currency."""
    # The price cache is keyed by symbol, not by the Yahoo ticker
    symbol = row.get("Symbol", "").strip().upper()
    price = _closest_price(daily_prices.get(symbol, {}), date_str)
    if price is None:
        price = float(row.get("Purchase Price", 0) or 0)
    shares = float(row.get("Shares", 0) or 0)
    currency = row.get("Currency", BASE_CURRENCY).strip()
    return shares * price * _fx_to_base(currency, fx_rates)


def _compute_investments_for_date(
    assets: List[Dict[str, str]],
    daily_prices: Dict[str, Dict[str, float]],
    fx_rates: Dict[str, float],
    date_str: str,
) -> Dict[str, float]:
    """Compute investment value per owner for a specific date."""
    totals: Dict[str, float] = {}
    for row in assets:
        owner = row.get("Owner", "").strip()
        if len(owner) <= 1:
            continue
        purchase_date = row.get("Date", "").strip()
        if purchase_date and purchase_date > date_str:
            continue
        value = _asset_value_on_date(row, daily_prices, fx_rates, date_str)
        totals[owner] = totals.get(owner, 0.0) + value
    return totals


def _print_summary(data: Dict[str, Dict[str, float]]) -> None:
    """Print the last 7 days of recorded net worth."""
    print("\nLast 7 days:")
    for day in sorted(data.keys())[-7:]:
        all_val = data[day].get("All", 0)
        owners = {k: v for k, v in data[day].items() if k != "All"}
        print(f"  {day}: All={all_val:>12,.0f}  {owners}")


def _load_inputs() -> tuple:
    """Load all required data sources. Returns (fx_rates, daily_prices, assets, static)."""
    fx_rates = _load_fx_rates()
    daily_prices = _load_daily_prices()
    assets = _load_assets()
    static_by_owner = _compute_static_by_owner(fx_rates)
    print(f"  {len(daily_prices)} symbols, {len(assets)} lots, FX={fx_rates}")
    print(f"  Static (cash+pensions+property): {static_by_owner}")
    return fx_rates, daily_prices, assets, static_by_owner


def _compute_day(
    date_str: str,
    assets: List[Dict[str, str]],
    daily_prices: Dict[str, Dict[str, float]],
    fx_rates: Dict[str, float],
    static_by_owner: Dict[str, float],
) -> Dict[str, float]:
    """Return net worth by owner + All for a single date."""
    investments = _compute_investments_for_date(assets, daily_prices, fx_rates, date_str)
    all_owners = set(static_by_owner.keys()) | set(investments.keys())
    day_totals: Dict[str, float] = {}
    all_total = 0.0
    for owner in all_owners:
        if len(owner) <= 1:
            continue
        total = static_by_owner.get(owner, 0.0) + investments.get(owner, 0.0)
        day_totals[owner] = total
        all_total += total
    day_totals["All"] = all_total
    return day_totals


def main() -> None:
    """Run the backfill migration."""
    if db.needs_migration():
        print("Version 2 data has not been migrated yet; skipping the backfill.")
        return
    dest_path = CACHE_DIR / "networth_over_time.json"

    print("Loading data...")
    fx_rates, daily_prices, assets, static_by_owner = _load_inputs()

    existing: Dict[str, Dict[str, float]] = {}
    if dest_path.exists():
        with open(dest_path, "r", encoding="utf-8") as f:
            existing = json.load(f)
        print(f"\nExisting networth_over_time.json has {len(existing)} day(s) — will merge")

    today = datetime.now().date()
    dates = [
        (today - timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(BACKFILL_DAYS, 0, -1)
    ]

    print(f"\nBackfilling {len(dates)} days ({dates[0]} → {dates[-1]})...")
    skipped = 0

    for date_str in dates:
        if date_str in existing:
            skipped += 1
            continue
        existing[date_str] = _compute_day(
            date_str, assets, daily_prices, fx_rates, static_by_owner
        )

    # Write atomically
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = dest_path.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, sort_keys=True)
    temp_path.replace(dest_path)

    added = len(dates) - skipped
    print(f"\nDone. Added {added} days, skipped {skipped} (already had data).")
    print(f"networth_over_time.json now has {len(existing)} day(s) total.")

    # Print summary of last 7 days
    _print_summary(existing)


if __name__ == "__main__":
    main()
