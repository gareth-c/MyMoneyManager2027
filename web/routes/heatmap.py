"""Portfolio heatmap visualization route with treemap layout."""

from decimal import Decimal
from typing import Dict, List

from flask import Blueprint, render_template, request

from mymoney.app_config import get_base_currency, get_owner_order
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.pension_store import PensionStore
from mymoney.price_cache import PriceCache
from mymoney.property_store import PropertyStore
from mymoney.price_fetcher import fetch_fx_rate


class _RsuAssetWrapper:  # pylint: disable=too-few-public-methods
    """Wrapper to access RSU assets (type='R') from DataStore as if they were GrantedRSU objects."""

    def load_all(self):
        """Return RSU assets from DataStore."""
        all_assets = DataStore().load_all()
        return [a for a in all_assets if a.asset_type == "R"]

# Asset type colors and labels
ASSET_COLORS = {
    "investments": "#1d5fc4",
    "cash": "#0f8a5f",
    "pensions": "#6d3fc0",
    "properties": "#b45309",
    "granted_rsus": "#c23b3b",
    "future_rsus": "#b83c94",
}

ASSET_LABELS = {
    "investments": "Investments",
    "cash": "Cash & Savings",
    "pensions": "Pensions",
    "properties": "Properties",
    "granted_rsus": "Vested RSUs",
    "future_rsus": "Future RSUs",
}

heatmap_bp = Blueprint("heatmap", __name__)

# Treemap container dimensions
TREEMAP_WIDTH = 1400
TREEMAP_HEIGHT = 600
MIN_RECT_SIZE = 20  # Minimum rectangle size in pixels


def _get_fx_rate(from_ccy: str, to_ccy: str) -> Decimal:
    """Get FX rate with fallback to 1.0 if fetch fails."""
    if from_ccy == to_ccy:
        return Decimal("1.0")
    rate = fetch_fx_rate(from_ccy, to_ccy)
    return rate if rate is not None else Decimal("1.0")


def _add_investments(
    owner_values: Dict[str, Decimal], owner_assets: Dict, base_ccy: str
) -> None:
    """Process and add investments to owner assets."""
    assets = [a for a in DataStore().load_all() if a.asset_type != "R"]
    for idx, asset in enumerate(assets):
        if asset.owner not in owner_values:
            owner_values[asset.owner] = Decimal("0")
            owner_assets[asset.owner] = {}

        current_price = PriceCache.get_latest_price(asset.symbol) or asset.purchase_price
        ccy_rate = _get_fx_rate(asset.currency, base_ccy)
        asset_value = asset.shares * current_price * ccy_rate

        owner_values[asset.owner] += asset_value

        if "investments" not in owner_assets[asset.owner]:
            owner_assets[asset.owner]["investments"] = []

        owner_assets[asset.owner]["investments"].append(
            {
                "name": asset.symbol,
                "value": float(asset_value),
                "percentage": 0.0,
                "color": ASSET_COLORS["investments"],
                "url": f"/investments/view/{asset.id}",
                "idx": idx,
                "type": "investments",
            }
        )


def _add_cash_accounts(
    owner_values: Dict[str, Decimal], owner_assets: Dict, base_ccy: str
) -> None:
    """Process and add cash accounts to owner assets."""
    accounts = CashStore().load_all()
    for idx, account in enumerate(accounts):
        if account.owner not in owner_values:
            owner_values[account.owner] = Decimal("0")
            owner_assets[account.owner] = {}

        ccy_rate = _get_fx_rate(account.currency, base_ccy)
        account_value = account.balance * ccy_rate

        owner_values[account.owner] += account_value

        if "cash" not in owner_assets[account.owner]:
            owner_assets[account.owner]["cash"] = []

        owner_assets[account.owner]["cash"].append(
            {
                "name": account.institution,
                "value": float(account_value),
                "percentage": 0.0,
                "color": ASSET_COLORS["cash"],
                "url": "/cash",
                "idx": idx,
                "type": "cash",
            }
        )


def _add_pensions(
    owner_values: Dict[str, Decimal], owner_assets: Dict, base_ccy: str
) -> None:
    """Process and add pensions to owner assets."""
    pensions = PensionStore().load_all()
    for idx, pension in enumerate(pensions):
        if pension.owner not in owner_values:
            owner_values[pension.owner] = Decimal("0")
            owner_assets[pension.owner] = {}

        ccy_rate = _get_fx_rate(pension.currency, base_ccy)
        pension_value = pension.pot_value * ccy_rate

        owner_values[pension.owner] += pension_value

        if "pensions" not in owner_assets[pension.owner]:
            owner_assets[pension.owner]["pensions"] = []

        owner_assets[pension.owner]["pensions"].append(
            {
                "name": pension.provider,
                "value": float(pension_value),
                "percentage": 0.0,
                "color": ASSET_COLORS["pensions"],
                "url": f"/pensions/view/{pension.id}",
                "idx": idx,
                "type": "pensions",
            }
        )


def _add_properties(
    owner_values: Dict[str, Decimal], owner_assets: Dict, base_ccy: str
) -> None:
    """Process and add properties to owner assets."""
    properties = PropertyStore().load_all()
    for idx, prop in enumerate(properties):
        ccy_rate = _get_fx_rate(prop.currency, base_ccy)
        owner_share_value = prop.value_per_owner * ccy_rate

        for owner in prop.owners:
            if owner not in owner_values:
                owner_values[owner] = Decimal("0")
                owner_assets[owner] = {}
            owner_values[owner] += owner_share_value

            if "properties" not in owner_assets[owner]:
                owner_assets[owner]["properties"] = []

            owner_assets[owner]["properties"].append(
                {
                    "name": prop.property_name,
                    "value": float(owner_share_value),
                    "percentage": 0.0,
                    "color": ASSET_COLORS["properties"],
                    "url": f"/properties/edit/{prop.id}",
                    "idx": idx,
                    "type": "properties",
                }
            )


def _add_rsu_grants(
    owner_values: Dict[str, Decimal],
    owner_assets: Dict,
    base_ccy: str,
    asset_type: str,
    asset_store,
) -> None:
    """Process and add RSU grants to owner assets."""
    rsus = asset_store.load_all()
    for idx, rsu in enumerate(rsus):
        if rsu.owner not in owner_values:
            owner_values[rsu.owner] = Decimal("0")
            owner_assets[rsu.owner] = {}

        cost = rsu.purchase_price if asset_type == "granted_rsus" else rsu.grant_price
        current_price = PriceCache.get_latest_price(rsu.symbol) or cost
        ccy_rate = _get_fx_rate(rsu.currency, base_ccy)
        rsu_value = rsu.shares * current_price * ccy_rate

        owner_values[rsu.owner] += rsu_value

        if asset_type not in owner_assets[rsu.owner]:
            owner_assets[rsu.owner][asset_type] = []

        owner_assets[rsu.owner][asset_type].append(
            {
                "name": rsu.symbol,
                "value": float(rsu_value),
                "percentage": 0.0,
                "color": ASSET_COLORS[asset_type],
                "url": (f"/future-rsus/view/{rsu.id}" if asset_type == "future_rsus"
                        else f"/investments/view/{rsu.id}"),
                "idx": idx,
                "type": asset_type,
            }
        )


def _calculate_percentages(owner_assets: Dict, owner_values: Dict) -> None:
    """Calculate and update percentages for all assets."""
    for owner, assets_dict in owner_assets.items():
        total = owner_values[owner]
        if total == 0:
            continue

        for asset_type_list in assets_dict.values():
            for asset in asset_type_list:
                pct = (asset["value"] / float(total)) * 100
                asset["percentage"] = float(pct)


def _load_all_assets(include_future_rsus: bool = False) -> Dict:
    """Aggregate all assets by owner and type with percentages."""
    base_ccy = get_base_currency()
    owner_order = get_owner_order()

    owner_values = {owner: Decimal("0") for owner in owner_order}
    owner_assets = {owner: {} for owner in owner_order}

    _add_investments(owner_values, owner_assets, base_ccy)
    _add_cash_accounts(owner_values, owner_assets, base_ccy)
    _add_pensions(owner_values, owner_assets, base_ccy)
    _add_properties(owner_values, owner_assets, base_ccy)
    _add_rsu_grants(owner_values, owner_assets, base_ccy, "granted_rsus", _RsuAssetWrapper())

    if include_future_rsus:
        _add_rsu_grants(
            owner_values, owner_assets, base_ccy, "future_rsus", FutureRSUStore()
        )

    _calculate_percentages(owner_assets, owner_values)

    final_result = {}
    # Include all owners from owner_assets (both configured and imported)
    all_owners = set(owner_order) | set(owner_assets.keys())
    for owner in sorted(all_owners):
        final_result[owner] = {
            "total": float(owner_values[owner]),
            "assets": owner_assets[owner],
        }

    return final_result


def _squarify_treemap(
    values: List[float], width: float, height: float
) -> List[Dict]:
    """
    Arrange rectangles using simplified slice-and-dice algorithm.

    Args:
        values: List of values to arrange
        width: Container width in pixels
        height: Container height in pixels

    Returns:
        List of rectangles with x, y, width, height
    """
    if not values or width <= 0 or height <= 0:
        return []

    total = sum(values)
    if total == 0:
        return []

    # Normalize values to sum to 1
    normalized = [v / total for v in values]

    rectangles = []
    root_rect = {"x": 0, "y": 0, "width": width, "height": height}
    _slice_and_dice(normalized, root_rect, True, rectangles)
    return rectangles


def _slice_and_dice(
    values: List[float],
    rect: Dict,
    horizontal: bool,
    rectangles: List[Dict],
) -> None:
    """Recursively partition space using slice-and-dice algorithm."""
    if not values or rect["width"] <= 0 or rect["height"] <= 0:
        return

    if len(values) == 1:
        rectangles.append({
            "x": rect["x"],
            "y": rect["y"],
            "width": max(rect["width"], MIN_RECT_SIZE),
            "height": max(rect["height"], MIN_RECT_SIZE),
            "value": values[0],
        })
        return

    mid = len(values) // 2
    total = sum(values)
    ratio = (sum(values[:mid]) / total) if total > 0 else 0.5

    if horizontal:
        left_width = rect["width"] * ratio
        _slice_and_dice(
            values[:mid],
            {"x": rect["x"], "y": rect["y"], "width": left_width, "height": rect["height"]},
            False,
            rectangles,
        )
        _slice_and_dice(
            values[mid:],
            {"x": rect["x"] + left_width, "y": rect["y"], "width": rect["width"] - left_width,
             "height": rect["height"]},
            False,
            rectangles,
        )
    else:
        left_height = rect["height"] * ratio
        _slice_and_dice(
            values[:mid],
            {"x": rect["x"], "y": rect["y"], "width": rect["width"], "height": left_height},
            True,
            rectangles,
        )
        _slice_and_dice(
            values[mid:],
            {"x": rect["x"], "y": rect["y"] + left_height, "width": rect["width"],
             "height": rect["height"] - left_height},
            True,
            rectangles,
        )


def _aggregate_by_symbol(assets: List[Dict]) -> Dict[str, Dict]:
    """Group assets by symbol/name and type, aggregating values."""
    aggregated = {}

    for asset in assets:
        # Use both name and type as key to keep different asset types separate
        key = f"{asset['name']}_{asset['type']}"
        if key not in aggregated:
            aggregated[key] = {
                "name": asset["name"],
                "value": 0.0,
                "color": asset["color"],
                "url": asset["url"],
                "type": asset["type"],
                "count": 0,
            }

        aggregated[key]["value"] += asset["value"]
        aggregated[key]["count"] += 1

    return aggregated


def _parse_request_parameters() -> tuple[bool, bool, set, str]:
    """Parse query parameters for heatmap filters.

    Returns tuple of (include_future, group_by_symbol, visible_asset_types, selected_owner)
    """
    include_future_list = request.args.getlist("include_future")
    include_future = include_future_list[-1] == "true" if include_future_list else False

    group_by_list = request.args.getlist("group_by_symbol")
    group_by_symbol = group_by_list[-1] == "true" if group_by_list else True

    all_asset_types = ["investments", "cash", "pensions", "properties", "granted_rsus"]
    if include_future:
        all_asset_types.append("future_rsus")

    visible_asset_types = request.args.getlist("asset_type")
    if not visible_asset_types:
        visible_asset_types = all_asset_types

    selected_owner = request.args.get("owner", "Everyone")

    return include_future, group_by_symbol, set(visible_asset_types), selected_owner


def _prepare_treemap_data(
    owner_name: str, owner_assets: Dict, total_value: float, group_by_symbol: bool = True
) -> Dict:
    """Transform flat asset list into treemap data structure with layout."""
    # Flatten assets across all types
    all_assets = []
    asset_types = ["investments", "cash", "pensions", "properties", "granted_rsus", "future_rsus"]
    for asset_type in asset_types:
        if asset_type in owner_assets:
            all_assets.extend(owner_assets[asset_type])

    if not all_assets or total_value <= 0:
        return {
            "owner": owner_name,
            "total": total_value,
            "rectangles": [],
            "width": TREEMAP_WIDTH,
            "height": TREEMAP_HEIGHT,
        }

    # Optionally group by symbol
    if group_by_symbol:
        all_assets = list(_aggregate_by_symbol(all_assets).values())

    # Calculate treemap layout
    values = [asset["value"] for asset in all_assets]
    layout = _squarify_treemap(values, TREEMAP_WIDTH, TREEMAP_HEIGHT)

    # Enrich rectangles with asset information and percentages
    rectangles = []
    for idx, rect_layout in enumerate(layout):
        if idx < len(all_assets):
            asset = all_assets[idx]
            percentage = (asset["value"] / total_value) * 100 if total_value > 0 else 0
            rectangles.append({
                "x": rect_layout["x"],
                "y": rect_layout["y"],
                "width": rect_layout["width"],
                "height": rect_layout["height"],
                "value": asset["value"],
                "percentage": percentage,
                "name": asset["name"],
                "type": asset["type"],
                "color": asset["color"],
                "url": asset["url"],
            })

    return {
        "owner": owner_name,
        "total": total_value,
        "rectangles": rectangles,
        "width": TREEMAP_WIDTH,
        "height": TREEMAP_HEIGHT,
    }


def _filter_and_prepare_treemap(
    asset_data: Dict, visible_types: set, selected_owner: str,
    owner_order: List[str], group_by_symbol: bool
) -> Dict:
    """Filter assets and prepare treemap data.

    Returns dict mapping owner to treemap data.
    """
    filtered = {}
    for owner, owner_data in asset_data.items():
        assets_by_type = {}
        total = Decimal("0")

        for asset_type, assets_list in owner_data["assets"].items():
            if asset_type not in visible_types:
                continue
            assets_by_type[asset_type] = assets_list
            total += sum(Decimal(str(a["value"])) for a in assets_list)

        filtered[owner] = {"assets": assets_by_type, "total": float(total)}

    # Filter by selected owner and transform to treemap
    treemap = {}
    owners_to_display = (
        [selected_owner] if selected_owner != "Everyone" else owner_order
    )

    for owner in owners_to_display:
        if owner in filtered:
            data = filtered[owner]
            treemap[owner] = _prepare_treemap_data(
                owner, data["assets"], data["total"], group_by_symbol=group_by_symbol
            )

    return treemap


@heatmap_bp.route("/heatmap")
def index() -> str:
    """Display portfolio treemap for all owners."""
    include_future, group_by_symbol, visible_asset_types, selected_owner = (
        _parse_request_parameters()
    )

    asset_data = _load_all_assets(include_future_rsus=include_future)
    owner_order = get_owner_order()
    treemap_data = _filter_and_prepare_treemap(
        asset_data, visible_asset_types, selected_owner, owner_order, group_by_symbol
    )

    return render_template(
        "heatmap.html",
        treemap_data=treemap_data,
        owner_order=owner_order,
        selected_owner=selected_owner,
        include_future=include_future,
        group_by_symbol=group_by_symbol,
        visible_asset_types=visible_asset_types,
        base_currency=get_base_currency(),
    )


def create_blueprint():
    """Create and return the heatmap blueprint for registration."""
    return heatmap_bp
