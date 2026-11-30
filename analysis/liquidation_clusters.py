#!/usr/bin/env python
"""
Liquidation Clustering Module
----------------------------
Identifies clusters of liquidation positions and analyzes their properties.
"""

import os
import sys
import math
from datetime import datetime

# Add parent directory to path to allow imports from root after moving to analysis/
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Define project root for consistent file path handling
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def identify_liquidation_clusters(positions, current_price, asset="UNKNOWN", debug=False, orderbook_data=None):
    """
    Identify clusters of liquidation positions using density-based approach
    
    Args:
        positions: Dictionary with 'long' and 'short' position lists
        current_price: Current market price
        asset: Asset symbol
        debug: Whether to include debug information
        orderbook_data: Optional orderbook depth data for evaluating market impact
        
    Returns:
        Dictionary with identified clusters and metadata
    """
    # Initialize result structure
    clusters = {
        "asset": asset,
        "current_price": current_price,
        "timestamp": datetime.now().isoformat(),
        "long_clusters": [],
        "short_clusters": []
    }
    
    # Process long positions
    long_clusters = find_clusters(positions["long"], current_price, direction="long", debug=debug, orderbook_data=orderbook_data)
    clusters["long_clusters"] = long_clusters
    
    # Process short positions
    short_clusters = find_clusters(positions["short"], current_price, direction="short", debug=debug, orderbook_data=orderbook_data)
    clusters["short_clusters"] = short_clusters
    
    # Calculate metadata about the clusters
    clusters["metadata"] = {
        "long_count": len(long_clusters),
        "short_count": len(short_clusters),
        "total_count": len(long_clusters) + len(short_clusters),
        "price_range": {
            "min": min([current_price * 0.5] + 
                     [c["center_price"] for c in long_clusters] + 
                     [c["center_price"] for c in short_clusters]),
            "max": max([current_price * 1.5] + 
                     [c["center_price"] for c in long_clusters] + 
                     [c["center_price"] for c in short_clusters])
        }
    }
    
    return clusters

def find_clusters(positions, current_price, direction="long", debug=False, orderbook_data=None):
    """Group nearby liquidation levels, retaining quantity and USD notional separately."""
    from analysis.orderbook_scenarios import positive_number

    current_price = positive_number(current_price)
    if current_price is None or direction not in ("long", "short"):
        return []
    clean = []
    for position in positions:
        price = positive_number(position.get("price"))
        size = positive_number(position.get("size"))
        if price is None or size is None:
            continue
        # Ignore stale or invalid liquidation levels on the already crossed side.
        if (direction == "long" and price >= current_price) or (direction == "short" and price <= current_price):
            continue
        clean.append(dict(position, price=price, size=size))
    clean.sort(key=lambda p: p["price"])
    if not clean:
        return []
    threshold = current_price * 0.02
    clusters = []

    def start(position):
        return {"positions": [position], "center_price": position["price"],
                "total_size": position["size"],
                "total_notional_usd": position["size"] * position["price"],
                "price_range": [position["price"], position["price"]]}

    def retain(cluster):
        count = len(cluster["positions"])
        notional = cluster["total_notional_usd"]
        include = count >= 2 and notional >= 100
        if count == 1 and notional >= 500:
            # Compare quantities with quantities, never dollars with base units.
            book_side = "bid_liquidity" if direction == "long" else "ask_liquidity"
            levels = (orderbook_data or {}).get(book_side, {})
            valid_levels = [(p, q) for key, value in levels.items()
                            if (p := positive_number(key)) is not None
                            and (q := positive_number(value)) is not None]
            nearby = [q for p, q in valid_levels
                      if abs(p - cluster["center_price"]) <= threshold]
            include = (bool(nearby) and cluster["total_size"] >= min(nearby) * 0.05) or notional >= 5000
        if include:
            finalize_cluster(cluster, current_price, direction, clean, debug)
            clusters.append(cluster)

    cluster = start(clean[0])
    for position in clean[1:]:
        if abs(position["price"] - cluster["center_price"]) > threshold:
            retain(cluster)
            cluster = start(position)
            continue
        cluster["positions"].append(position)
        cluster["total_size"] += position["size"]
        cluster["total_notional_usd"] += position["size"] * position["price"]
        cluster["center_price"] = cluster["total_notional_usd"] / cluster["total_size"]
        cluster["price_range"][1] = position["price"]
    retain(cluster)
    return sorted(clusters, key=lambda c: c["total_notional_usd"], reverse=True)


def finalize_cluster(cluster, current_price, direction, all_positions, debug=False):
    """
    Calculate additional metrics for a cluster
    
    Args:
        cluster: Cluster dictionary to finalize
        current_price: Current market price
        direction: 'long' or 'short'
        all_positions: All positions for relative size calculation
        debug: Whether to include debug information
        
    Returns:
        Updated cluster dictionary
    """
    # Calculate distance from current price as percentage
    price_distance_pct = (cluster["center_price"] - current_price) / current_price * 100
    cluster["price_distance_pct"] = price_distance_pct
    
    # Calculate relative size compared to largest known position
    max_size = max([p["size"] for p in all_positions]) if all_positions else 1
    cluster["relative_size"] = min(1.0, cluster["total_size"] / max_size)
    
    # Calculate tightness of the cluster (lower = tighter)
    price_range = cluster["price_range"][1] - cluster["price_range"][0]
    cluster["tightness"] = 1.0 - min(1.0, price_range / (current_price * 0.05))
    
    # A distance-based heuristic, not a calibrated event probability.
    distance = abs(cluster["center_price"] - current_price) / current_price
    trigger_prob = max(0.05, min(0.95, 1.0 - 10 * distance))
    cluster["quantity_unit"] = "base_asset"
    cluster["notional_unit"] = "USD"
    cluster["trigger_probability"] = trigger_prob
    cluster["direction"] = direction
    cluster["position_count"] = len(cluster["positions"])
    
    # Remove positions from final output to reduce size
    if not debug:
        cluster.pop("positions", None)
        
    return cluster
