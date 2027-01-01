#!/usr/bin/env python3
"""Build and update FX rate cache.

Updates all commonly used FX rates (USD, EUR, GBP) and stores them in
data/cache/fx_rate_cache.json for use by the web application.

Can be run manually or scheduled via APScheduler.
"""

import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from mymoney.app_config import get_base_currency
from mymoney.fx_rate_cache import update_all_fx_rates
from rich.console import Console

console = Console()


def main() -> None:
    """Update FX rate cache."""
    base_ccy = get_base_currency()

    console.print(f"[cyan]Updating FX rates for base currency: {base_ccy}[/cyan]")

    results = update_all_fx_rates(base_ccy)

    console.print(f"[green]✓ Updated:[/green] {results['updated']} rates")
    console.print(f"[yellow]◯ Cached:[/yellow] {results['cached']} rates")
    if results["failed"] > 0:
        console.print(f"[red]✗ Failed:[/red] {results['failed']} rates")

    console.print("[green]FX rate cache update complete[/green]")


if __name__ == "__main__":
    main()
