#!/usr/bin/env python
"""
Price Targeting Module
--------------------
Generates optimal price targets based on liquidation clusters and cascade probabilities.
Uses market context for dynamic probability and confidence scoring.
"""

import os
import sys
import math
from datetime import datetime
from typing import List, Dict, Optional, Union, Tuple

# Add parent directory to path to allow imports from root after moving to utils/
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analysis.reversal_evidence import assess_reversal, classify_entry
from utils.trade_priority import calculate_trade_priority
from utils.target_math import calculate_dynamic_stop_loss, adjust_probability_for_momentum, valid_trade_geometry
from utils.directional_targets import generate_directional_targets as _generate_directional_targets
from utils.technical_levels import find_technical_stop_loss, find_nearest_technical_level

# Import market context module from same directory after move
try:
    from utils.market_context import get_market_context
except ImportError:
    try:
        from market_context import get_market_context
    except ImportError:
        print("Warning: market_context module not found, using default probability calculations")
        get_market_context = None

def find_technical_take_profit(entry_price, cluster_range, direction, asset, current_price):
    """
    Find the nearest technical level within the liquidation cluster range to use as take-profit.
    
    Uses asymmetric constraints: up to 0.3% in less profitable direction and up to 1% in more profitable direction
    from the cluster boundary to find the most suitable technical level for take profit.
    
    Args:
        entry_price: The entry price of the trade
        cluster_range: Tuple/list of (min_price, max_price) for the cluster
        direction: 'long' or 'short'
        asset: Asset symbol
        current_price: Current market price
        
    Returns:
        Price level to use as take-profit
    """
    # Get technical levels from existing market_context module
    context = None
    try:
        if get_market_context:
            context = get_market_context(asset, current_price)
        else:
            raise ImportError("get_market_context not available")
        
        if not context or not hasattr(context, 'key_levels'):
            raise ValueError("No valid market context or key levels available")
            
        # Get the cluster boundary based on direction
        if direction == "long":
            cluster_boundary = cluster_range[1]  # Upper boundary for longs
        else:  # short
            cluster_boundary = cluster_range[0]  # Lower boundary for shorts
        
        # Define asymmetric constraints (% of asset price)
        less_profit_max_pct = 0.003  # 0.3% in less profitable direction
        more_profit_max_pct = 0.01   # 1.0% in more profitable direction
        
        # Calculate actual price distances based on percentages
        less_profit_max_dist = cluster_boundary * less_profit_max_pct
        more_profit_max_dist = cluster_boundary * more_profit_max_pct
        
        if direction == "long":
            # For longs, more profitable is ABOVE the cluster boundary
            more_profitable_range = (cluster_boundary, cluster_boundary + more_profit_max_dist)
            less_profitable_range = (cluster_boundary - less_profit_max_dist, cluster_boundary)
            
            # Get all key levels (primarily S/R levels)
            key_levels = context.key_levels
            
            # First priority: Check for resistance in the more profitable direction
            more_profit_levels = [level for level in key_levels 
                               if more_profitable_range[0] < level <= more_profitable_range[1]]
            
            if more_profit_levels:
                # Find the closest level to the cluster boundary
                best_level = min(more_profit_levels, key=lambda x: abs(x - cluster_boundary))
                return best_level * 0.998  # Tiny adjustment to ensure fills
            
            # Second priority: Check for resistance in the less profitable direction
            less_profit_levels = [level for level in key_levels 
                               if less_profitable_range[0] <= level < less_profitable_range[1]]
            
            if less_profit_levels:
                # Find the closest level to the cluster boundary
                best_level = min(less_profit_levels, key=lambda x: abs(x - cluster_boundary))
                return best_level * 0.998  # Tiny adjustment to ensure fills
        else:  # short
            # For shorts, more profitable is BELOW the cluster boundary
            more_profitable_range = (cluster_boundary - more_profit_max_dist, cluster_boundary)
            less_profitable_range = (cluster_boundary, cluster_boundary + less_profit_max_dist)
            
            # Get all key levels (primarily S/R levels)
            key_levels = context.key_levels
            
            # First priority: Check for support in the more profitable direction
            more_profit_levels = [level for level in key_levels 
                               if more_profitable_range[0] <= level < more_profitable_range[1]]
            
            if more_profit_levels:
                # Find the closest level to the cluster boundary
                best_level = min(more_profit_levels, key=lambda x: abs(x - cluster_boundary))
                return best_level * 1.002  # Tiny adjustment to ensure fills
            
            # Second priority: Check for support in the less profitable direction
            less_profit_levels = [level for level in key_levels 
                               if less_profitable_range[0] < level <= less_profitable_range[1]]
            
            if less_profit_levels:
                # Find the closest level to the cluster boundary
                best_level = min(less_profit_levels, key=lambda x: abs(x - cluster_boundary))
                return best_level * 1.002  # Tiny adjustment to ensure fills
    except Exception as e:
        print(f"Error finding technical take profit: {e}")
        
        # Fall back to original method only when a market context exists.
        try:
            levels = []
            if context is None:
                raise ValueError("No market context for technical levels")
            if direction == "long":
                # For longs, we want resistance levels above entry
                resistance_levels = context.context_data["support_resistance"].get("resistance_levels", [])
                levels.extend(resistance_levels)
                
                # Add EMAs and Bollinger bands if available
                if "moving_averages" in context.context_data:
                    ema_levels = [
                        context.context_data["moving_averages"].get("ema_50", current_price * 1.05),
                        context.context_data["moving_averages"].get("ema_100", current_price * 1.07),
                        context.context_data["moving_averages"].get("ema_200", current_price * 1.1)
                    ]
                    levels.extend([level for level in ema_levels if level > entry_price])
                    
                if "volatility" in context.context_data and "bbands" in context.context_data["volatility"]:
                    bb_upper = context.context_data["volatility"]["bbands"].get("upper", current_price * 1.03)
                    levels.append(bb_upper)
                
                # Find valid levels within cluster range
                valid_levels = [l for l in levels if entry_price < l < cluster_range[1]]
                if valid_levels:
                    return min(valid_levels) * 0.998  # Tiny adjustment to ensure fills
                
            else:  # short
                # For shorts, we want support levels below entry
                support_levels = context.context_data["support_resistance"].get("support_levels", [])
                levels.extend(support_levels)
                
                # Add EMAs and Bollinger bands if available
                if "moving_averages" in context.context_data:
                    ema_levels = [
                        context.context_data["moving_averages"].get("ema_50", current_price * 0.95),
                        context.context_data["moving_averages"].get("ema_100", current_price * 0.93),
                        context.context_data["moving_averages"].get("ema_200", current_price * 0.9)
                    ]
                    levels.extend([level for level in ema_levels if level < entry_price])
                    
                if "volatility" in context.context_data and "bbands" in context.context_data["volatility"]:
                    bb_lower = context.context_data["volatility"]["bbands"].get("lower", current_price * 0.97)
                    levels.append(bb_lower)
                
                # Find valid levels within cluster range
                valid_levels = [l for l in levels if cluster_range[0] < l < entry_price]
                if valid_levels:
                    return max(valid_levels) * 1.002  # Tiny adjustment to ensure fills
        except Exception as e:
            print(f"Secondary fallback for technical take profit failed: {e}")
    
    # Final fallback: 70% of the distance to the cluster boundary
    if direction == "long":
        tp_level = entry_price + (cluster_range[1] - entry_price) * 0.7
    else:
        tp_level = entry_price - (entry_price - cluster_range[0]) * 0.7
        
    # Apply maximum distance cap (4.5%)
    if direction == "long":
        max_distance = entry_price * 1.045  # 4.5% above entry
        if tp_level > max_distance:
            tp_level = max_distance
    else:  # short
        max_distance = entry_price * 0.955  # 4.5% below entry
        if tp_level < max_distance:
            tp_level = max_distance
            
    return tp_level

def create_range_from_target(target, direction, current_price, asset, market_context=None):
    """Convert a target dictionary to a trading range dictionary
    
    Args:
        target: Target dictionary with entry_price, take_profit, etc.
        direction: 'long' or 'short' 
        current_price: Current market price
        asset: Asset symbol
        market_context: Optional market context object for enhanced estimates
    
    Returns:
        Dict with trading range information
    """
    # Extract values from target with fallbacks
    entry_price = target.get("entry_price", current_price)
    take_profit = target.get("take_profit", 0)
    stop_loss = target.get("stop_loss", 0)
    
    # Calculate time estimates if market_context is provided
    # Initialize with reasonable defaults rather than None
    duration_estimates = {
        "tp_hours": 24.0,  # Default 24 hours for TP
        "sl_hours": 12.0,  # Default 12 hours for SL
        "tp_range": "12-36 hours",  # Reasonable fallback range
        "sl_range": "6-18 hours",    # Reasonable fallback range
        "confidence": 0.3  # Low confidence for default estimates
    }
    
    # Try new liquidation-based estimation first, then fallback to market context
    cluster_data = target.get("cluster_data")
    cascade_data = target.get("cascade_data")
    
    if cluster_data and cascade_data:
        # Use new liquidation-based estimation
        try:
            duration_estimates = estimate_liquidation_trade_duration_v2(
                cluster_data=cluster_data,
                cascade_data=cascade_data,
                entry_price=entry_price,
                target_price=take_profit,
                stop_price=stop_loss,
                direction=direction,
                asset=asset
            )
        except Exception as e:
            print(f"Liquidation duration estimation failed, using fallback: {e}")
            # Fallback to original method
            if market_context:
                duration_estimates = estimate_trade_duration(
                    entry_price=entry_price, 
                    target_price=take_profit, 
                    stop_price=stop_loss, 
                    direction=direction,
                    market_context=market_context,
                    asset=asset
                )
    elif market_context:
        # Use original market context method
        duration_estimates = estimate_trade_duration(
            entry_price=entry_price, 
            target_price=take_profit, 
            stop_price=stop_loss, 
            direction=direction,
            market_context=market_context,
            asset=asset
        )
    
    # Create the range object
    range_item = {
        "direction": direction,
        "entry": entry_price,  # Use the standardized key name
        "take_profit": take_profit,
        "stop_loss": stop_loss,
        "risk_reward": target.get("risk_reward", 0),
        "trigger_probability": target.get("trigger_probability", 0),
        "confidence": target.get("confidence", 0),
        "priority_score": target.get("priority_score", 0) if "priority_score" in target else 0,
        "rationale": target.get("rationale", "")
    }
    
    # Add time estimates if available - ensure keys match what estimate_trade_duration returns
    if duration_estimates:
        # Get values with fallbacks - matches the exact keys from estimate_trade_duration function
        range_item["tp_hours"] = duration_estimates.get("tp_hours", 24.0)
        range_item["sl_hours"] = duration_estimates.get("sl_hours", 12.0)
        range_item["tp_range"] = duration_estimates.get("tp_range", "12-36 hours")
        range_item["sl_range"] = duration_estimates.get("sl_range", "6-18 hours")
        # Use confidence field from duration_estimates directly rather than relying on a field rename
        range_item["duration_confidence"] = duration_estimates.get("confidence", 0.5)
    
    # Add additional properties if they exist
    for key in ["cascade_probability", "price_change", "priority_factors", "reversal_evidence", "entry_mode", "strategy", "liquidation_side"]:
        if key in target:
            range_item[key] = target[key]
    
    return range_item

def opposite_side(side):
    """Translate a liquidated position's side into the direction of forced flow."""
    return {"long": "short", "short": "long"}.get(side, "neutral")



def generate_ta_price_targets(clusters, cascade_data, current_price, asset="UNKNOWN", debug=False):
    """
    Generate price targets based on liquidation clusters but with TA-based take-profit levels
    
    Args:
        clusters: Dict containing liquidation clusters
        cascade_data: Dict containing cascade probabilities
        current_price: Current price of the asset
        asset: Asset symbol
        debug: Enable debug output
        
    Returns:
        Dict containing price targets and trading ranges with TA-based take-profits
    """
    price_targets = {
        "asset": asset,
        "current_price": current_price,
        "timestamp": datetime.now().isoformat(),
        "long_targets": [],  # Targets for long positions (buy)
        "short_targets": [], # Targets for short positions (sell)
        "ranges": [],         # Combined ranges for both directions
        "recommendation": {},
        "is_ta_based": True,
        "strategy": "liquidation_reversal"
    }
    
    # Get market context if available
    market_context = None
    try:
        market_context = get_market_context(asset, current_price, debug) if get_market_context else None
        if debug:
            print(f"Market context loaded for {asset}")
    except Exception as e:
        if debug:
            print(f"Error loading market context: {e}")
    
    # TA reversal candidate: a long after downside long-liquidation pressure.
    long_targets = generate_directional_targets(
        clusters.get("long_clusters", []),
        cascade_data.get("long_cascade", {}),
        current_price,
        "long",
        market_context=market_context,
        asset=asset,
        debug=debug
    )
    
    # Now modify the take-profit levels based on technical analysis
    for target in long_targets:
        # Extract original cluster range
        cluster = target.get("source_cluster", {})
        cluster_range = cluster.get("price_range", [target["entry_price"], target["take_profit"]])
        
        # Find technical take-profit level
        ta_take_profit = find_technical_take_profit(
            target["entry_price"],
            cluster_range,
            "long",
            asset,
            current_price
        )
        
        # Update target with TA-based take-profit
        target["original_take_profit"] = target["take_profit"]  # Save original
        target["take_profit"] = ta_take_profit
        target["is_ta_based"] = True
        
        # Recalculate risk/reward
        sl_distance = abs(target["entry_price"] - target["stop_loss"])
        tp_distance = abs(target["take_profit"] - target["entry_price"])
        target["risk_reward"] = tp_distance / sl_distance if sl_distance > 0 else 0
        
        # Add explanation about TA level
        target["rationale"] += " [Using TA-based take-profit]"
    
    long_targets = [target for target in long_targets if valid_trade_geometry(target, "long") and classify_entry("long", target["entry_price"], current_price) == "passive_limit"]
    for target in long_targets:
        target.update(strategy="liquidation_reversal", liquidation_side="long", entry_mode="passive_limit")
        target["reversal_evidence"] = assess_reversal("long", target["entry_price"], target.get("source_cluster", {}), getattr(market_context, "context_data", {}))
    price_targets["long_targets"] = long_targets
    
    # TA reversal candidate: a short after upside short-liquidation pressure.
    short_targets = generate_directional_targets(
        clusters.get("short_clusters", []),
        cascade_data.get("short_cascade", {}),
        current_price,
        "short",
        market_context=market_context,
        asset=asset,
        debug=debug
    )
    
    # Now modify the take-profit levels based on technical analysis
    for target in short_targets:
        # Extract original cluster range
        cluster = target.get("source_cluster", {})
        cluster_range = cluster.get("price_range", [target["take_profit"], target["entry_price"]])
        
        # Find technical take-profit level
        ta_take_profit = find_technical_take_profit(
            target["entry_price"],
            cluster_range,
            "short",
            asset,
            current_price
        )
        
        # Update target with TA-based take-profit
        target["original_take_profit"] = target["take_profit"]  # Save original
        target["take_profit"] = ta_take_profit
        target["is_ta_based"] = True
        
        # Recalculate risk/reward
        sl_distance = abs(target["entry_price"] - target["stop_loss"])
        tp_distance = abs(target["take_profit"] - target["entry_price"])
        target["risk_reward"] = tp_distance / sl_distance if sl_distance > 0 else 0
        
        # Add explanation about TA level
        target["rationale"] += " [Using TA-based take-profit]"
    
    short_targets = [target for target in short_targets if valid_trade_geometry(target, "short") and classify_entry("short", target["entry_price"], current_price) == "passive_limit"]
    for target in short_targets:
        target.update(strategy="liquidation_reversal", liquidation_side="short", entry_mode="passive_limit")
        target["reversal_evidence"] = assess_reversal("short", target["entry_price"], target.get("source_cluster", {}), getattr(market_context, "context_data", {}))
    price_targets["short_targets"] = short_targets
    
    # Generate combined trading ranges with both types of targets
    HAS_MARKET_CONTEXT = get_market_context is not None
    
    # Generate trading ranges from the targets
    ranges = []
    
    # Get market bias from market context to determine primary direction
    market_bias = "neutral"
    if market_context and hasattr(market_context, 'context_data'):
        market_bias = market_context.context_data.get("market_bias", {}).get("bias", "neutral")
    
    # First prioritize the dominant direction from cascade analysis (for neutral fallback)
    dominant_direction = cascade_data.get("dominant_direction", "neutral")
    
    # For neutral conditions, just use the most promising target from either direction
    if dominant_direction == "neutral" or cascade_data.get("overall_probability", 0) < 0.2:
        # Combine and sort all targets
        all_targets = []
        for target in long_targets:
            all_targets.append(("long", target))
        for target in short_targets:
            all_targets.append(("short", target))
            
        # Sort by probability and quality scores
        all_targets.sort(key=lambda x: x[1].get("trigger_probability", 0) * x[1].get("confidence", 0.1), reverse=True)
        
        # Take top targets from each direction (up to 2 each)
        used_directions = set()
        for direction, target in all_targets:
            if direction not in used_directions and len(ranges) < 4:
                # Create range from this target with market context for duration estimates
                range_data = create_range_from_target(target, direction, current_price, asset, market_context)
                
                # Add to ranges
                ranges.append(range_data)
                used_directions.add(direction)
                
            # Ensure we get at least one of each direction if available
            if len(used_directions) == 2 and len(ranges) >= 2:
                break
    else:
        # Prioritize based on market bias for with-trend ranging signals
        if market_bias == "BULLISH":
            # Bull market: prioritize LONG signals (with trend)
            primary_targets = long_targets
            primary_direction = "long"
            secondary_targets = short_targets
            secondary_direction = "short"
        elif market_bias == "BEARISH":
            # Bear market: prioritize SHORT signals (with trend)
            primary_targets = short_targets
            primary_direction = "short"
            secondary_targets = long_targets
            secondary_direction = "long"
        else:
            # Neutral bias: use cascade direction as fallback
            primary_targets = long_targets if dominant_direction == "long" else short_targets
            secondary_targets = short_targets if dominant_direction == "long" else long_targets
            primary_direction = dominant_direction
            secondary_direction = "short" if primary_direction == "long" else "long"
        
        # Take top targets from primary direction (up to 3)
        for i, target in enumerate(primary_targets[:3]):
            # Get market context for this asset if available
            ctx = None
            if HAS_MARKET_CONTEXT:
                try:
                    ctx = get_market_context(asset, current_price)
                except Exception as e:
                    print(f"Warning: Failed to get market context: {e}")
            range_item = create_range_from_target(target, primary_direction, current_price, asset, ctx)
            range_item["is_ta_based"] = True
            ranges.append(range_item)
        
        # Take top target from secondary direction (just 1)
        if secondary_targets:
            # Get market context for this asset if available
            ctx = None
            if HAS_MARKET_CONTEXT:
                try:
                    ctx = get_market_context(asset, current_price)
                except Exception as e:
                    print(f"Warning: Failed to get market context: {e}")
            range_item = create_range_from_target(secondary_targets[0], secondary_direction, current_price, asset, ctx)
            range_item["is_ta_based"] = True
            ranges.append(range_item)
    
    # Calculate priority score for each range using market context if available
    for range_item in ranges:
        # Get market context if available, otherwise pass None
        ctx = None
        if HAS_MARKET_CONTEXT:
            try:
                asset = range_item.get("asset", "BTC")
                ctx = get_market_context(asset, current_price)
            except Exception as e:
                print(f"Warning: Failed to get market context: {e}")
        
        range_item["priority_score"] = calculate_trade_priority(range_item, ctx)
    
    # Preserve the trigger score; prioritize measured reversal evidence separately.
    ranges.sort(key=lambda x: (x.get("reversal_evidence", {}).get("score") is not None, x.get("reversal_evidence", {}).get("score") or 0, x.get("priority_score", 0)), reverse=True)
    
    # Make sure we always have at least one range in each direction
    has_long = any(r.get('direction') == 'long' for r in ranges)
    has_short = any(r.get('direction') == 'short' for r in ranges)
    
    # Create fallback ranges if needed
    if not has_long and long_targets:
        best_long = max(long_targets, key=lambda x: x.get("risk_reward", 0) * 0.7 + x.get("trigger_probability", 0.1) * 0.3)
        # Get market context for this asset if available
        ctx = None
        if HAS_MARKET_CONTEXT:
            try:
                ctx = get_market_context(asset, current_price)
            except Exception as e:
                print(f"Warning: Failed to get market context: {e}")
        range_item = create_range_from_target(best_long, "long", current_price, asset, ctx)
        range_item["is_ta_based"] = True
        ranges.append(range_item)
    
    if not has_short and short_targets:
        best_short = max(short_targets, key=lambda x: x.get("risk_reward", 0) * 0.7 + x.get("trigger_probability", 0.1) * 0.3)
        # Get market context for this asset if available
        ctx = None
        if HAS_MARKET_CONTEXT:
            try:
                ctx = get_market_context(asset, current_price)
            except Exception as e:
                print(f"Warning: Failed to get market context: {e}")
        range_item = create_range_from_target(best_short, "short", current_price, asset, ctx)
        range_item["is_ta_based"] = True
        ranges.append(range_item)
    
    # Add ranges to the output
    for range_item in ranges:
        range_item.update(strategy="liquidation_reversal", liquidation_side=range_item["direction"], entry_mode="passive_limit")
    price_targets["ranges"] = ranges
    
    # Generate recommendations summary
    if ranges:
        # Get dominant direction and probability
        dominant_direction = "neutral"
        if len(long_targets) > len(short_targets):
            dominant_direction = "long"
            probability = cascade_data.get("long_cascade", {}).get("probability", 0.1)
        else:
            dominant_direction = "short"
            probability = cascade_data.get("short_cascade", {}).get("probability", 0.1)
        
        # Create recommendation - note this returns a string
        recommendation_text = generate_recommendation_summary(dominant_direction, probability, "medium", current_price, ranges)
        
        # Create a dictionary with the text and additional metadata
        recommendation = {
            "summary": recommendation_text,
            "is_ta_based": True,
            "direction": dominant_direction,
            "probability": probability
        }
        price_targets["recommendation"] = recommendation
    
    return price_targets


def generate_price_targets(clusters, cascade_data, current_price, asset="UNKNOWN", debug=False):
    """
    Generate price targets based on liquidation clusters and cascade probabilities
    
    Args:
        clusters: Dict containing liquidation clusters
        cascade_data: Dict containing cascade probabilities
        current_price: Current price of the asset
        asset: Asset symbol
        debug: Enable debug output
        
    Returns:
        Dict containing price targets and trading ranges
    """
    price_targets = {
        "asset": asset,
        "current_price": current_price,
        "timestamp": datetime.now().isoformat(),
        "long_targets": [],  # Targets for long positions (buy)
        "short_targets": [], # Targets for short positions (sell)
        "ranges": [],         # Combined ranges for both directions
        "recommendation": {},
        "strategy": "liquidation_continuation"
    }
    
    # Get market context if available
    market_context = None
    if get_market_context:
        try:
            market_context = get_market_context(asset, current_price, debug)
            if debug:
                print(f"Market context loaded for {asset}")
        except Exception as e:
            if debug:
                print(f"Error loading market context: {e}")
            market_context = None
    
    # Get essential data from cascade analysis
    long_cascade = cascade_data.get("long_cascade", {})
    short_cascade = cascade_data.get("short_cascade", {})
    dominant_side = cascade_data.get("dominant_direction", "neutral")
    dominant_direction = opposite_side(dominant_side)
    
    # Extract clusters for processing
    long_clusters = clusters.get("long_clusters", [])
    short_clusters = clusters.get("short_clusters", [])
    
    # Generate long targets based on short liquidations (price going up)
    long_targets = generate_directional_targets(
        short_clusters,
        short_cascade,
        current_price,
        "long",
        market_context,
        asset,
        debug
    )
    
    # Generate short targets based on long liquidations (price going down)
    short_targets = generate_directional_targets(
        long_clusters,
        long_cascade,
        current_price,
        "short",
        market_context,
        asset,
        debug
    )
    
    for target in long_targets:
        target.update(strategy="liquidation_continuation", liquidation_side="short", entry_mode=classify_entry("long", target["entry_price"], current_price))
    for target in short_targets:
        target.update(strategy="liquidation_continuation", liquidation_side="long", entry_mode=classify_entry("short", target["entry_price"], current_price))

    long_targets = [target for target in long_targets if target["entry_mode"] is not None]
    short_targets = [target for target in short_targets if target["entry_mode"] is not None]
    # Add targets to price targets
    price_targets["long_targets"] = long_targets
    price_targets["short_targets"] = short_targets
    
    # Generate combined ranges with entry, stop-loss, and take-profit levels
    price_targets["ranges"] = generate_trading_ranges(
        long_targets, 
        short_targets, 
        cascade_data,
        current_price
    )
    
    # Add overall recommendation
    price_targets["recommendation"] = {
        "primary_direction": dominant_direction,
        "conviction": cascade_data.get("overall_probability", 0),
        "risk_level": cascade_data.get("risk_level", "UNKNOWN"),
        "summary": generate_recommendation_summary(
            dominant_direction, 
            cascade_data.get("overall_probability", 0),
            cascade_data.get("risk_level", "UNKNOWN"),
            current_price,
            price_targets["ranges"]
        )
    }
    
    # Add summary data to the price targets
    price_targets["summary"] = {
        "long_count": len(long_targets),
        "short_count": len(short_targets),
        "dominant_direction": dominant_direction,
        "long_average_probability": sum([t.get("trigger_probability", 0) for t in long_targets]) / len(long_targets) if long_targets else 0,
        "short_average_probability": sum([t.get("trigger_probability", 0) for t in short_targets]) / len(short_targets) if short_targets else 0,
        "long_average_risk_reward": sum([t.get("risk_reward", 0) for t in long_targets]) / len(long_targets) if long_targets else 0,
        "short_average_risk_reward": sum([t.get("risk_reward", 0) for t in short_targets]) / len(short_targets) if short_targets else 0,
        "long_average_confidence": sum([t.get("confidence", 0) for t in long_targets]) / len(long_targets) if long_targets else 0,
        "short_average_confidence": sum([t.get("confidence", 0) for t in short_targets]) / len(short_targets) if short_targets else 0
    }
    
    # Add enhanced summary if market context is available
    if market_context and hasattr(market_context, 'generate_enhanced_summary'):
        try:
            price_targets["enhanced_summary"] = market_context.generate_enhanced_summary(
                clusters, cascade_data, price_targets)
        except Exception as e:
            if debug:
                print(f"Error generating enhanced summary: {e}")
    
    return price_targets

def generate_directional_targets(clusters, cascade_data, current_price, target_direction, market_context=None, asset="UNKNOWN", debug=False):
    return _generate_directional_targets(clusters, cascade_data, current_price, target_direction,
        market_context, asset, debug, estimate_duration=estimate_liquidation_trade_duration_v2)

def generate_trading_ranges(long_targets, short_targets, cascade_data, current_price, market_context=None):
    """
    Generate optimized trading ranges with entry, exit, and risk management levels
    
    Args:
        long_targets: List of long position targets
        short_targets: List of short position targets
        cascade_data: Dict containing cascade probabilities and related data
        current_price: Current price of the asset
        market_context: Optional market context object
        
    Returns:
        List of trading ranges with full details
    """
    # Import market_context module if available
    try:
        from market_context import get_market_context
        HAS_MARKET_CONTEXT = True
    except ImportError:
        HAS_MARKET_CONTEXT = False
    
    ranges = []
    
    # First prioritize the dominant direction from cascade analysis
    dominant_direction = opposite_side(cascade_data.get("dominant_direction", "neutral"))
    
    # For neutral conditions, just use the most promising target from either direction
    if dominant_direction == "neutral" or cascade_data.get("overall_probability", 0) < 0.2:
        # Combine and sort all targets
        all_targets = []
        for target in long_targets:
            all_targets.append(("long", target))
        for target in short_targets:
            all_targets.append(("short", target))
        
        # Sort by a combined quality score
        def target_quality(item):
            direction, target = item
            return target.get("risk_reward", 0) * target.get("trigger_probability", 0.1) * \
                   (1 + target.get("confidence", 0.5))
                   
        all_targets.sort(key=target_quality, reverse=True)
        
        # Add the top targets from each direction
        for direction, target in all_targets[:4]:  # Take top 4 
            range_item = {
                "direction": direction,
                "entry": target.get("entry_price", 0),
                "entry_price": target.get("entry_price", 0),  # Add both for compatibility
                "stop_loss": target.get("stop_loss", 0),
                "take_profit": target.get("take_profit", 0),
                "risk_reward": target.get("risk_reward", 0),
                "cascade_probability": cascade_data.get(f"{opposite_side(direction)}_cascade", {}).get("probability", 0),
                "risk_level": cascade_data.get(f"{opposite_side(direction)}_cascade", {}).get("risk_level", "UNKNOWN"),
                "confidence": target.get("confidence", 
                              cascade_data.get(f"{opposite_side(direction)}_cascade", {}).get("confidence", 0.5)),
                "trigger_probability": target.get("trigger_probability", 0.1),
                "price_change": (target.get("entry_price", 0) - current_price) / current_price * 100,
                "rationale": target.get("rationale", "")
            }
            
            # Add time estimates based on liquidation metrics if this isn't a TA-based target
            if "is_ta_based" not in target or not target["is_ta_based"]:
                cascade_key = f"{opposite_side(direction)}_cascade"
                liquidation_time_estimates = estimate_liquidation_trade_duration(
                    entry_price=range_item["entry"],
                    target_price=range_item["take_profit"],
                    stop_price=range_item["stop_loss"],
                    direction=direction,
                    cascade_data=cascade_data.get(cascade_key, {}),
                    market_context=market_context,
                    asset="UNKNOWN"
                )
                
                # Merge time estimates with range data
                if liquidation_time_estimates:
                    range_item["tp_hours"] = liquidation_time_estimates.get("tp_hours", 24.0)
                    range_item["sl_hours"] = liquidation_time_estimates.get("sl_hours", 12.0)
                    range_item["tp_range"] = liquidation_time_estimates.get("tp_range", "12-36 hours")
                    range_item["sl_range"] = liquidation_time_estimates.get("sl_range", "6-18 hours")
                    range_item["duration_confidence"] = liquidation_time_estimates.get("confidence", 0.3)
                    range_item["time_factors"] = liquidation_time_estimates.get("factors", {})
            
            ranges.append(range_item)
    else:
        # Add both dominant direction and some counter-direction targets
        # This ensures we always have both long and short recommendations
        primary_targets = long_targets if dominant_direction == "long" else short_targets
        secondary_targets = short_targets if dominant_direction == "long" else long_targets
        
        # Add top targets from dominant direction
        def target_quality(target):
            return target.get("risk_reward", 0) * target.get("trigger_probability", 0.1) * \
                   (1 + target.get("confidence", 0.5))
        
        # Sort targets by quality
        sorted_primary = sorted(primary_targets, key=target_quality, reverse=True)
        sorted_secondary = sorted(secondary_targets, key=target_quality, reverse=True)
        
        # Add top targets from primary direction
        for target in sorted_primary[:3]:  # Take top 3 from primary direction
            range_item = {
                "direction": dominant_direction,
                "entry": target.get("entry_price", 0),
                "entry_price": target.get("entry_price", 0),  # Add both for compatibility
                "stop_loss": target.get("stop_loss", 0),
                "take_profit": target.get("take_profit", 0),
                "risk_reward": target.get("risk_reward", 0),
                "cascade_probability": cascade_data.get(f"{opposite_side(dominant_direction)}_cascade", {}).get("probability", 0),
                "risk_level": cascade_data.get(f"{opposite_side(dominant_direction)}_cascade", {}).get("risk_level", "UNKNOWN"),
                "confidence": target.get("confidence", 
                              cascade_data.get(f"{opposite_side(dominant_direction)}_cascade", {}).get("confidence", 0.5)),
                "trigger_probability": target.get("trigger_probability", 0.1),
                "price_change": (target.get("entry_price", 0) - current_price) / current_price * 100,
                "rationale": target.get("rationale", "")
            }
            
            # Add time estimates based on liquidation metrics if this isn't a TA-based target
            if "is_ta_based" not in target or not target["is_ta_based"]:
                cascade_key = f"{opposite_side(dominant_direction)}_cascade"
                liquidation_time_estimates = estimate_liquidation_trade_duration(
                    entry_price=range_item["entry"],
                    target_price=range_item["take_profit"],
                    stop_price=range_item["stop_loss"],
                    direction=dominant_direction,
                    cascade_data=cascade_data.get(cascade_key, {}),
                    market_context=market_context,
                    asset="UNKNOWN"
                )
                
                # Merge time estimates with range data
                if liquidation_time_estimates:
                    range_item["tp_hours"] = liquidation_time_estimates.get("tp_hours", 24.0)
                    range_item["sl_hours"] = liquidation_time_estimates.get("sl_hours", 12.0)
                    range_item["tp_range"] = liquidation_time_estimates.get("tp_range", "12-36 hours")
                    range_item["sl_range"] = liquidation_time_estimates.get("sl_range", "6-18 hours")
                    range_item["duration_confidence"] = liquidation_time_estimates.get("confidence", 0.3)
                    range_item["time_factors"] = liquidation_time_estimates.get("factors", {})
            
            ranges.append(range_item)
        
        # Also add top target from secondary direction to ensure balanced recommendations
        counter_direction = "short" if dominant_direction == "long" else "long"
        for target in sorted_secondary[:2]:  # Take top 2 from secondary direction
            range_item = {
                "direction": counter_direction,
                "entry": target.get("entry_price", 0),
                "entry_price": target.get("entry_price", 0),  # Add both for compatibility
                "stop_loss": target.get("stop_loss", 0),
                "take_profit": target.get("take_profit", 0),
                "risk_reward": target.get("risk_reward", 0),
                "cascade_probability": cascade_data.get(f"{opposite_side(counter_direction)}_cascade", {}).get("probability", 0),
                "risk_level": cascade_data.get(f"{opposite_side(counter_direction)}_cascade", {}).get("risk_level", "UNKNOWN"),
                "confidence": target.get("confidence", 
                              cascade_data.get(f"{opposite_side(counter_direction)}_cascade", {}).get("confidence", 0.5)),
                "trigger_probability": target.get("trigger_probability", 0.1),
                "price_change": (target.get("entry_price", 0) - current_price) / current_price * 100,
                "rationale": target.get("rationale", "")
            }
            
            # Add time estimates based on liquidation metrics if this isn't a TA-based target
            if "is_ta_based" not in target or not target["is_ta_based"]:
                cascade_key = f"{opposite_side(counter_direction)}_cascade"
                liquidation_time_estimates = estimate_liquidation_trade_duration(
                    entry_price=range_item["entry"],
                    target_price=range_item["take_profit"],
                    stop_price=range_item["stop_loss"],
                    direction=counter_direction,
                    cascade_data=cascade_data.get(cascade_key, {}),
                    market_context=market_context,
                    asset="UNKNOWN"
                )
                
                # Merge time estimates with range data
                if liquidation_time_estimates:
                    range_item["tp_hours"] = liquidation_time_estimates.get("tp_hours", 24.0)
                    range_item["sl_hours"] = liquidation_time_estimates.get("sl_hours", 12.0)
                    range_item["tp_range"] = liquidation_time_estimates.get("tp_range", "12-36 hours")
                    range_item["sl_range"] = liquidation_time_estimates.get("sl_range", "6-18 hours")
                    range_item["duration_confidence"] = liquidation_time_estimates.get("confidence", 0.3)
                    range_item["time_factors"] = liquidation_time_estimates.get("factors", {})
                
            ranges.append(range_item)
    
    for range_item in ranges:
        range_item.update(strategy="liquidation_continuation", liquidation_side=opposite_side(range_item["direction"]), entry_mode=classify_entry(range_item["direction"], range_item["entry_price"], current_price))
    return ranges

def generate_recommendation_summary(direction, probability, risk_level, current_price, ranges):
    """
    Generate a concise summary of the trading recommendation
    
    Args:
        direction: Dominant direction ('long', 'short', or 'neutral')
        probability: Overall cascade probability
        risk_level: Risk level assessment
        current_price: Current market price
        ranges: List of trading ranges
        
    Returns:
        String with recommendation summary
    """
    if direction == "neutral" or probability < 0.2:
        return "Market conditions are balanced with no significant liquidation pressure detected. Consider ranging strategies."
    
    # Get primary range (first in the list)
    primary_range = ranges[0] if ranges else None
    
    if not primary_range:
        return f"{risk_level} {direction.upper()} bias detected, but no specific price targets identified."
    
    entry = primary_range.get("entry", 0)
    take_profit = primary_range.get("take_profit", 0)
    entry_change = (entry - current_price) / current_price * 100
    
    if direction == "long":
        action = "BUY"
        entry_desc = "dip" if entry_change < 0 else "pullback"
        tp_desc = f"{(take_profit - entry) / entry * 100:.1f}% move up"
    else:
        action = "SELL"
        entry_desc = "rally" if entry_change > 0 else "retrace"
        tp_desc = f"{(entry - take_profit) / entry * 100:.1f}% move down"
    
    return f"{risk_level} {direction.upper()} bias detected. {action} the {entry_desc} near {entry:.2f} targeting {tp_desc} to {take_profit:.2f}. R:R = {primary_range.get('risk_reward', 0):.1f}"



def estimate_trade_duration(entry_price, target_price, stop_price, direction, market_context=None, asset="UNKNOWN"):
    """
    Estimate the expected duration for a trade to reach its targets using volatility-adjusted distance.
    
    Args:
        entry_price: Entry price for the trade
        target_price: Take profit target price
        stop_price: Stop loss price
        direction: 'long' or 'short'
        market_context: Market context object containing volatility metrics
        asset: Asset symbol
        
    Returns:
        dict: Dictionary containing time estimates for take profit and stop loss
    """
    # Default return if we can't make a calculation
    # Use reasonable fallback values instead of None
    default_result = {
        "tp_hours": 24.0,  # 24 hours as default TP time
        "sl_hours": 12.0,  # 12 hours as default SL time
        "tp_range": "12-36 hours",  # Reasonable time range estimate
        "sl_range": "6-18 hours",   # Reasonable time range estimate
        "confidence": 0.3  # Low confidence since this is a fallback
    }
    
    # Validate inputs
    if not entry_price or not target_price or not stop_price:
        return default_result
    
    # Handle invalid price inputs
    if entry_price <= 0 or target_price <= 0 or stop_price <= 0:
        return default_result
    
    # Calculate distance percentages
    tp_distance_pct = abs(target_price - entry_price) / entry_price * 100
    sl_distance_pct = abs(stop_price - entry_price) / entry_price * 100
    
    # Get volatility metrics from market context
    hourly_movement_rate = 0.5  # Default: 0.5% per hour if no context available
    
    trend_multiplier = 1.0
    direction_multiplier = 1.0
    volatility_multiplier = 1.0
    level_multiplier = 1.0
    
    if market_context:
        # Use ATR for volatility if available
        if hasattr(market_context, 'context_data') and 'volatility' in market_context.context_data:
            vol_data = market_context.context_data['volatility']
            
            # First check for atr_percent which is the standard key in market_context
            if 'atr_percent' in vol_data:
                hourly_movement_rate = float(vol_data['atr_percent']) * 100
            # Fall back to raw atr if available
            elif 'atr' in vol_data:
                # Convert ATR to percentage of price
                atr = float(vol_data['atr'])
                hourly_movement_rate = (atr / entry_price) * 100
            
            # Get normalized ATR if available
            if 'atr_normalized' in vol_data:
                normalized_atr = float(vol_data['atr_normalized'])
                # Adjust volatility multiplier based on relative volatility
                if normalized_atr > 2.0:  # High volatility
                    volatility_multiplier = 0.7
                elif normalized_atr < 0.5:  # Low volatility
                    volatility_multiplier = 1.3
            
        # Trend strength adjustment
        if hasattr(market_context, 'context_data') and 'trend' in market_context.context_data:
            trend_data = market_context.context_data['trend']
            
            # ADX-based trend strength
            if 'adx' in trend_data:
                adx = float(trend_data['adx'])
                if adx > 25:  # Strong trend
                    trend_multiplier = 0.7
                elif adx > 15:  # Moderate trend
                    trend_multiplier = 0.85
            
            # Direction alignment
            if 'direction' in trend_data:
                trend_direction = trend_data['direction']
                if (direction == 'long' and trend_direction == 'up') or (direction == 'short' and trend_direction == 'down'):
                    direction_multiplier = 0.8  # With-trend moves faster
                else:
                    direction_multiplier = 1.5  # Counter-trend moves slower
        
        # Support/Resistance impact
        if hasattr(market_context, 'key_levels') and market_context.key_levels:
            # Get key levels between current price and target
            key_levels = market_context.key_levels
            
            # Count strong levels between entry and target
            strong_levels = 0
            if direction == 'long':
                for level in key_levels:
                    if entry_price < level < target_price:
                        strong_levels += 1
            else:  # short
                for level in key_levels:
                    if target_price < level < entry_price:
                        strong_levels += 1
            
            # Add 20% per strong level
            if strong_levels > 0:
                level_multiplier = 1.0 + (0.2 * min(strong_levels, 3))  # Cap at 3 levels
    
    # Ensure hourly movement rate is not too low to avoid infinite estimates
    hourly_movement_rate = max(hourly_movement_rate, 0.1)
    
    # Combined multiplier for all factors
    combined_multiplier = trend_multiplier * direction_multiplier * volatility_multiplier * level_multiplier
    
    # Calculate raw time estimates
    raw_tp_hours = tp_distance_pct / hourly_movement_rate
    raw_sl_hours = sl_distance_pct / hourly_movement_rate
    
    # Apply combined multiplier
    tp_hours = raw_tp_hours * combined_multiplier
    sl_hours = raw_sl_hours * combined_multiplier
    
    # Generate confidence bands (25th, 50th, 75th percentiles)
    tp_optimistic = max(1, tp_hours * 0.7)  # At least 1 hour
    tp_pessimistic = tp_hours * 1.5
    
    sl_optimistic = max(1, sl_hours * 0.7)  # At least 1 hour
    sl_pessimistic = sl_hours * 1.5
    
    # Format ranges
    tp_range = f"{int(tp_optimistic)}-{int(tp_pessimistic)} hours"
    sl_range = f"{int(sl_optimistic)}-{int(sl_pessimistic)} hours"
    
    # Confidence based on market conditions and calculation factors
    # Higher when trend is strong and with-trend trade
    confidence = min(0.9, max(0.3, (1.0 / combined_multiplier)))
    
    return {
        "tp_hours": round(tp_hours, 1),
        "sl_hours": round(sl_hours, 1),
        "tp_range": tp_range,
        "sl_range": sl_range,
        "confidence": round(confidence, 2),
        "factors": {
            "hourly_rate": round(hourly_movement_rate, 2),
            "trend": round(trend_multiplier, 2),
            "direction": round(direction_multiplier, 2),
            "volatility": round(volatility_multiplier, 2),
            "key_levels": round(level_multiplier, 2)
        }
    }



def estimate_liquidation_trade_duration(entry_price, target_price, stop_price, direction, cascade_data, market_context=None, asset="UNKNOWN"):
    """
    Estimate the expected duration for a trade based on liquidation metrics and cascade probability.
    Unlike the TA-based estimates, this focuses more on cascade potential and liquidation density.
    
    Args:
        entry_price: Entry price for the trade
        target_price: Take profit target price
        stop_price: Stop loss price
        direction: 'long' or 'short'
        cascade_data: Liquidation cascade data for this direction
        market_context: Market context object containing volatility metrics
        asset: Asset symbol
        
    Returns:
        dict: Dictionary containing time estimates for take profit and stop loss
    """
    # Default return if we can't make a calculation
    default_result = {
        "tp_hours": 24.0,  # 24 hours as default TP time
        "sl_hours": 12.0,  # 12 hours as default SL time
        "tp_range": "12-36 hours",  # Reasonable time range estimate
        "sl_range": "6-18 hours",   # Reasonable time range estimate
        "confidence": 0.3  # Low confidence since this is a fallback
    }
    
    # Validate inputs
    if not entry_price or not target_price or not stop_price or entry_price <= 0:
        return default_result
    
    # Calculate distance percentages
    tp_distance_pct = abs(target_price - entry_price) / entry_price * 100
    sl_distance_pct = abs(stop_price - entry_price) / entry_price * 100
    
    # Base hourly movement rate - default if no context available
    hourly_movement_rate = 0.5  # Default: 0.5% per hour
    
    # Multipliers that will affect the time estimate
    cascade_multiplier = 1.0
    density_multiplier = 1.0
    volatility_multiplier = 1.0
    
    # Extract cascade probability and other metrics from cascade_data
    cascade_prob = 0.1  # Default value
    
    # Extract the correct cascade probability based on direction
    if cascade_data:
        if isinstance(cascade_data, dict):
            # Check if it's the standard format from cascade_analysis.py
            cascade_key = "short_cascade" if direction == "long" else "long_cascade"
            if cascade_key in cascade_data:
                cascade_prob = cascade_data[cascade_key].get("probability", 0.1)
            # Also check for direct cascade_probability key as fallback
            elif "probability" in cascade_data:
                cascade_prob = cascade_data["probability"]
            elif "cascade_probability" in cascade_data:
                cascade_prob = cascade_data["cascade_probability"]
    
    # Higher cascade probability = faster expected movement
    if cascade_prob > 0.7:
        cascade_multiplier = 0.5  # Very high probability cuts time in half
    elif cascade_prob > 0.5:
        cascade_multiplier = 0.7  # High probability
    elif cascade_prob > 0.3:
        cascade_multiplier = 0.85  # Moderate probability
    
    # Extract liquidation cluster info if available
    if cascade_data and "clusters" in cascade_data:
        clusters = cascade_data["clusters"]
        # Check if clusters list has relevant data
        if clusters and len(clusters) > 0:
            # Find cluster closest to target price
            closest_cluster = None
            min_distance = float('inf')
            for cluster in clusters:
                cluster_price = cluster.get("price", 0)
                if cluster_price > 0:
                    distance = abs(cluster_price - target_price)
                    if distance < min_distance:
                        min_distance = distance
                        closest_cluster = cluster
            
            # If we found a relevant cluster, use its density to adjust time
            if closest_cluster:
                # Get cluster size or density
                cluster_size = closest_cluster.get("size", 0)
                # Larger clusters may create faster price movements
                if cluster_size > 1000:  # Very large
                    density_multiplier = 0.6
                elif cluster_size > 500:  # Large
                    density_multiplier = 0.75
                elif cluster_size > 250:  # Medium
                    density_multiplier = 0.9
    
    # Use market context to adjust volatility_multiplier if available
    if market_context:
        # Apply volatility metrics from market context if available
        if hasattr(market_context, 'context_data') and 'volatility' in market_context.context_data:
            vol_data = market_context.context_data['volatility']
            
            # Check for volatility metrics in context_data
            if 'atr_percent' in vol_data:
                hourly_movement_rate = float(vol_data['atr_percent']) * 100
            elif 'atr' in vol_data:
                atr = float(vol_data['atr'])
                hourly_movement_rate = (atr / entry_price) * 100
            
            # Use normalized volatility to adjust the multiplier
            if 'atr_normalized' in vol_data:
                normalized_volatility = float(vol_data['atr_normalized'])
                if normalized_volatility > 1.5:  # High volatility
                    volatility_multiplier = 0.7  # Faster in high volatility
                elif normalized_volatility < 0.7:  # Low volatility
                    volatility_multiplier = 1.4  # Slower in low volatility
    
    # Ensure hourly movement rate is reasonable
    hourly_movement_rate = max(hourly_movement_rate, 0.1)  # At least 0.1% per hour
    
    # Combined multiplier for all factors
    combined_multiplier = cascade_multiplier * density_multiplier * volatility_multiplier
    
    # Calculate raw time estimates based on distance and hourly movement
    raw_tp_hours = tp_distance_pct / hourly_movement_rate
    raw_sl_hours = sl_distance_pct / hourly_movement_rate
    
    # Apply the combined multiplier to get final estimates
    tp_hours = raw_tp_hours * combined_multiplier
    sl_hours = raw_sl_hours * combined_multiplier
    
    # Generate confidence bands (optimistic vs pessimistic scenarios)
    tp_optimistic = max(1, tp_hours * 0.7)  # At least 1 hour
    tp_pessimistic = tp_hours * 1.5
    
    sl_optimistic = max(1, sl_hours * 0.7)  # At least 1 hour
    sl_pessimistic = sl_hours * 1.5
    
    # Format the time ranges as strings
    tp_range = f"{int(tp_optimistic)}-{int(tp_pessimistic)} hours"
    sl_range = f"{int(sl_optimistic)}-{int(sl_pessimistic)} hours"
    
    # Higher confidence when cascade probability is high
    confidence = min(0.85, max(0.3, cascade_prob + 0.3))
    
    # Return the complete time estimate dictionary
    return {
        "tp_hours": round(tp_hours, 1),
        "sl_hours": round(sl_hours, 1),
        "tp_range": tp_range,
        "sl_range": sl_range,
        "confidence": round(confidence, 2),
        "factors": {
            "hourly_rate": round(hourly_movement_rate, 2),
            "cascade": round(cascade_multiplier, 2),
            "density": round(density_multiplier, 2),
            "volatility": round(volatility_multiplier, 2)
        }
    }


def estimate_liquidation_trade_duration_v2(cluster_data, cascade_data, entry_price, target_price, stop_price, direction, asset="UNKNOWN"):
    """
    Estimate trade duration using liquidation cluster and cascade data.
    
    Args:
        cluster_data: Dict with position_count, total_size, tightness, composite_risk
        cascade_data: Dict with probability, confidence, expected_price_impact
        entry_price: Entry price for the trade
        target_price: Take profit target price
        stop_price: Stop loss price
        direction: 'long' or 'short'
        asset: Asset symbol
        
    Returns:
        dict: Dictionary containing time estimates matching original format
    """
    import math
    
    # Default fallback if data is missing
    default_result = {
        "tp_hours": 24.0,
        "sl_hours": 12.0,
        "tp_range": "12-36 hours",
        "sl_range": "6-18 hours",
        "confidence": 0.3
    }
    
    try:
        # Validate inputs
        if not all([cluster_data, cascade_data, entry_price, target_price, stop_price]):
            return default_result
            
        if entry_price <= 0 or target_price <= 0 or stop_price <= 0:
            return default_result
        
        # Extract cluster metrics
        position_count = cluster_data.get('position_count', 1)
        total_size = cluster_data.get('total_notional_usd') or cluster_data.get('total_size', 1000)
        tightness = cluster_data.get('tightness', 1.0)
        composite_risk = cluster_data.get('composite_risk', 0.5)
        
        # Extract cascade metrics
        cascade_prob = cascade_data.get('probability', 0.0)
        confidence = cascade_data.get('confidence', 0.3)
        expected_impact = cascade_data.get('expected_price_impact', 0.0)
        
        # Calculate price distances
        tp_distance_pct = abs(target_price - entry_price) / entry_price * 100
        sl_distance_pct = abs(stop_price - entry_price) / entry_price * 100
        
        # Calculate composite factors with aggressive scaling
        density_factor = min(3.0, max(0.3, math.log10(position_count + 1) * 1.8))
        tightness_factor = min(1.5, max(0.6, tightness * 1.2 + 0.3))
        cascade_factor = min(3.0, max(0.3, 0.3 + cascade_prob * 2.7))
        risk_factor = min(1.5, max(0.5, 1.5 - composite_risk * 1.0))
        size_factor = min(3.0, max(0.5, math.log10(total_size / 500) * 0.6 + 0.8))
        confidence_factor = min(1.2, max(0.4, confidence * 1.5))
        
        # Base time: More dynamic scaling based on distance
        tp_base_time = tp_distance_pct * 0.8
        sl_base_time = sl_distance_pct * 0.5
        
        # Combined speed multiplier with more variation
        speed_multiplier = (
            density_factor * tightness_factor * cascade_factor * 
            risk_factor * size_factor * confidence_factor
        ) / 6.0  # Normalize by number of factors
        
        # Final estimates with bounds
        tp_hours = tp_base_time / max(0.3, speed_multiplier)
        sl_hours = sl_base_time / max(0.3, speed_multiplier)
        
        # Apply realistic bounds (0.5 to 72 hours)
        tp_hours = min(72.0, max(0.5, tp_hours))
        sl_hours = min(72.0, max(0.5, sl_hours))
        
        # Calculate confidence based on data quality
        final_confidence = min(0.95, max(0.5, 
            0.5 + (confidence * 0.3) + (min(cascade_prob, 0.5) * 0.4) + 
            (min(tightness, 1.0) * 0.2)
        ))
        
        # Generate time ranges (±30% of estimate)
        tp_low = max(0.5, tp_hours * 0.7)
        tp_high = min(72.0, tp_hours * 1.3)
        sl_low = max(0.5, sl_hours * 0.7)
        sl_high = min(72.0, sl_hours * 1.3)
        
        tp_range = f"{tp_low:.0f}-{tp_high:.0f} hours"
        sl_range = f"{sl_low:.0f}-{sl_high:.0f} hours"
        
        return {
            "tp_hours": round(tp_hours, 1),
            "sl_hours": round(sl_hours, 1),
            "tp_range": tp_range,
            "sl_range": sl_range,
            "confidence": round(final_confidence, 2)
        }
        
    except Exception as e:
        # Log error but don't break the flow
        print(f"Error in liquidation duration estimation: {e}")
        return default_result
