"""Conditional liquidation scenarios on a static snapshot of visible depth.

Quantities are base-asset units. Marginal execution price is a scenario proxy,
not an observed exchange mark price. No hidden liquidity or backstop fills.
"""
import math


def positive_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def walk_book(size, direction, reference_price, orderbook):
    if direction not in ("buy", "sell"):
        raise ValueError("direction must be buy or sell")
    quantity = positive_number(size) or 0.0
    reference = positive_number(reference_price)
    if reference is None:
        raise ValueError("reference price must be positive")
    side = "asks" if direction == "buy" else "bids"
    levels = []
    for row in orderbook.get(side, []):
        price = positive_number(row.get("price"))
        available = positive_number(row.get("size"))
        if price is None or available is None:
            continue
        # Conditional on the external move already reaching reference.
        if (direction == "buy" and price < reference) or (direction == "sell" and price > reference):
            continue
        levels.append((price, available))
    levels.sort(reverse=direction == "sell")
    remaining = quantity
    fills = []
    for price, available in levels:
        if remaining <= 0:
            break
        executed = min(remaining, available)
        fills.append({"price": price, "size": executed})
        remaining = max(0.0, remaining - executed)
    filled = quantity - remaining
    return {
        "executed_quantity": filled,
        "unfilled_quantity": remaining,
        "average_execution_price": sum(row["price"] * row["size"] for row in fills) / filled if filled else None,
        "marginal_execution_price": fills[-1]["price"] if fills else None,
        "filled_levels": fills,
    }


def simulate_direction(current_price, bins, orderbook, direction):
    """Start at nearest trigger; process further levels only if reached."""
    if direction not in ("upward", "downward"):
        raise ValueError("direction must be upward or downward")
    current = positive_number(current_price)
    if current is None:
        return None
    sign = 1 if direction == "upward" else -1
    side = "asks" if sign == 1 else "bids"
    action = "buy" if sign == 1 else "sell"
    eligible = []
    for key, data in bins.items():
        price = positive_number(key)
        if price is None or sign * (price - current) <= 0:
            continue
        positions = data.get("positions", [])
        if positions and any(positive_number(p.get("size")) for p in positions):
            eligible.append((price, positions))
    eligible.sort(key=lambda item: item[0], reverse=sign < 0)
    if not eligible:
        return None
    trigger = eligible[0][0]
    market = trigger
    depth = {}
    for row in orderbook.get(side, []):
        price = positive_number(row.get("price"))
        quantity = positive_number(row.get("size"))
        if price is not None and quantity is not None:
            depth[price] = depth.get(price, 0.0) + quantity
    seen = set()
    steps = []
    requested_total = filled_total = cumulative_impact = 0.0
    for price, positions in eligible:
        if sign * (market - price) < -1e-12:
            break
        new_positions = []
        for index, position in enumerate(positions):
            quantity = positive_number(position.get("size"))
            if quantity is None:
                continue
            trader = position.get("trader")
            identity = ("trader", str(trader)) if trader else ("anonymous", price, index)
            if identity in seen:
                continue
            seen.add(identity)
            new_positions.append(quantity)
        quantity = sum(new_positions)
        if quantity <= 0:
            continue
        previous = market
        fill = walk_book(quantity, action, market, {side: [
            {"price": p, "size": q} for p, q in depth.items()
        ]})
        for row in fill["filled_levels"]:
            depth[row["price"]] -= row["size"]
        market = fill["marginal_execution_price"] or market
        impact = abs(market / previous - 1) * 100
        cumulative_impact += impact / 100
        requested_total += quantity
        filled_total += fill["executed_quantity"]
        steps.append({
            "price_level": price, "liquidation_value": quantity,
            "executed_value": fill["executed_quantity"],
            "unfilled_value": fill["unfilled_quantity"],
            "initial_price": previous, "final_price": market,
            "average_execution_price": fill["average_execution_price"],
            "marginal_execution_price": fill["marginal_execution_price"],
            "price_impact_pct": impact, "positions_affected": len(new_positions),
            "filled_levels": fill["filled_levels"],
        })
        if fill["unfilled_quantity"] > max(1e-12, quantity * 1e-12):
            break
    return {
        "direction": direction, "starting_price": current,
        "trigger_price": trigger, "ending_price": market,
        "total_price_impact_pct": abs(market / current - 1) * 100,
        "cascade_only_impact_pct": abs(market / trigger - 1) * 100,
        "total_liquidation_value": requested_total,
        "executed_quantity": filled_total,
        "unfilled_quantity": max(0.0, requested_total - filled_total),
        "quantity_unit": "base_asset",
        "price_proxy": "marginal_execution_price",
        "scenario_type": "conditional_static_orderbook",
        "cascade_steps": steps, "cumulative_impact": cumulative_impact,
    }
