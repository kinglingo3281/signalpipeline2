"""Technical level selection independent of market-data transport."""
from typing import Optional, Tuple

def find_technical_stop_loss(entry_price: float, direction: str, market_context: Optional[object], min_distance_pct: float = 0.5) -> Tuple[float, str]:
    """
    Find an appropriate technical level to use as stop loss, ensuring minimum distance from entry.
    
    Args:
        entry_price: Entry price of the trade
        direction: 'long' or 'short'
        market_context: Market context object with technical levels
        min_distance_pct: Minimum distance percentage from entry price
        
    Returns:
        Tuple of (stop_price, source_description)
    """
    if not market_context or not hasattr(market_context, 'context_data'):
        # No market context, return None to use fallback
        return None, "no_context"
    
    # Calculate minimum distance in absolute price
    min_distance = entry_price * (min_distance_pct / 100)
    
    # Extract technical levels from market context
    levels = []
    level_sources = []
    
    # Add support/resistance levels
    if "support_resistance" in market_context.context_data:
        sr_data = market_context.context_data["support_resistance"]
        
        if direction == "long" and "support_levels" in sr_data:
            for level in sr_data["support_levels"]:
                # For long positions, look for support levels below entry, but not too close
                if entry_price - level >= min_distance:
                    levels.append(level)
                    level_sources.append("support")
        
        if direction == "short" and "resistance_levels" in sr_data:
            for level in sr_data["resistance_levels"]:
                # For short positions, look for resistance levels above entry, but not too close
                if level - entry_price >= min_distance:
                    levels.append(level)
                    level_sources.append("resistance")
    
    # Add moving averages
    if "moving_averages" in market_context.context_data:
        ma_data = market_context.context_data["moving_averages"]
        for ma_name, ma_value in ma_data.items():
            if direction == "long" and entry_price - ma_value >= min_distance:
                levels.append(ma_value)
                level_sources.append(ma_name)
            elif direction == "short" and ma_value - entry_price >= min_distance:
                levels.append(ma_value)
                level_sources.append(ma_name)
    
    # Add Bollinger Bands
    if "volatility" in market_context.context_data and "bbands" in market_context.context_data["volatility"]:
        bb_data = market_context.context_data["volatility"]["bbands"]
        
        if direction == "long" and "lower" in bb_data:
            bb_lower = bb_data["lower"]
            if entry_price - bb_lower >= min_distance:
                levels.append(bb_lower)
                level_sources.append("bb_lower")
        
        if direction == "short" and "upper" in bb_data:
            bb_upper = bb_data["upper"]
            if bb_upper - entry_price >= min_distance:
                levels.append(bb_upper)
                level_sources.append("bb_upper")
    
    # If no levels found, return None to use fallback
    if not levels:
        return None, "no_levels"
    
    # Find best level based on direction
    if direction == "long":
        # For longs, find highest support level below entry (closest to entry)
        best_level = max(levels)
        source = level_sources[levels.index(best_level)]
        
        # Add small buffer below level for safety
        adjusted_level = best_level * 0.998
        
        # Check if the stop is too far from entry (more than 2.5%)
        distance_pct = abs(adjusted_level - entry_price) / entry_price
        if distance_pct > 0.032:  # Cap at 2.5% maximum distance
            adjusted_level = entry_price * 0.968  # 2.5% below entry for longs
            source = f"{source}_capped"  # Note that capping was applied
    else:  # short
        # For shorts, find lowest resistance level above entry (closest to entry)
        best_level = min(levels)
        source = level_sources[levels.index(best_level)]
        
        # Add small buffer above level for safety
        adjusted_level = best_level * 1.002
        
        # Check if the stop is too far from entry (more than 2.5%)
        distance_pct = abs(adjusted_level - entry_price) / entry_price
        if distance_pct > 0.032:  # Cap at 2.5% maximum distance
            adjusted_level = entry_price * 1.032  # 2.5% above entry for shorts
            source = f"{source}_capped"  # Note that capping was applied
    
    # Ensure minimum distance from entry (1%)
    if direction == "long":
        min_distance = entry_price * 0.99  # 1% below entry
        if adjusted_level > min_distance:
            adjusted_level = min_distance
            source = f"{source}_min_distance"
    else:  # short
        min_distance = entry_price * 1.01  # 1% above entry
        if adjusted_level < min_distance:
            adjusted_level = min_distance
            source = f"{source}_min_distance"
            
    # Return the adjusted level and its source
    return adjusted_level, source

def find_nearest_technical_level(price: float, direction: str, market_context: Optional[object], buffer_pct: float = 0.2) -> Tuple[float, str]:
    """
    Find the nearest technical level (support/resistance, MA, BBands) to a given price
    in the specified direction (above for shorts, below for longs).
    
    Args:
        price: Base price to find technical level near
        direction: 'long' or 'short'
        market_context: Market context object with technical levels
        buffer_pct: Buffer percentage to apply to the found level
        
    Returns:
        Tuple of (adjusted_price, source_description)
    """
    if not market_context or not hasattr(market_context, 'context_data'):
        # No market context, return original price with small buffer
        buffer = 1 - (buffer_pct/100) if direction == "long" else 1 + (buffer_pct/100)
        return price * buffer, "default"
    
    # Extract technical levels from market context
    levels = []
    level_sources = []
    
    # Add support/resistance levels
    if "support_resistance" in market_context.context_data:
        sr_data = market_context.context_data["support_resistance"]
        
        if direction == "long" and "support_levels" in sr_data:
            for level in sr_data["support_levels"]:
                if level < price:  # Only include supports below price for longs
                    levels.append(level)
                    level_sources.append("support")
        
        if direction == "short" and "resistance_levels" in sr_data:
            for level in sr_data["resistance_levels"]:
                if level > price:  # Only include resistances above price for shorts
                    levels.append(level)
                    level_sources.append("resistance")
    
    # Add moving averages
    if "moving_averages" in market_context.context_data:
        ma_data = market_context.context_data["moving_averages"]
        for ma_name, ma_value in ma_data.items():
            if direction == "long" and ma_value < price:
                levels.append(ma_value)
                level_sources.append(ma_name)
            elif direction == "short" and ma_value > price:
                levels.append(ma_value)
                level_sources.append(ma_name)
    
    # Add Bollinger Bands
    if "volatility" in market_context.context_data and "bbands" in market_context.context_data["volatility"]:
        bb_data = market_context.context_data["volatility"]["bbands"]
        
        if direction == "long" and "lower" in bb_data:
            bb_lower = bb_data["lower"]
            if bb_lower < price:
                levels.append(bb_lower)
                level_sources.append("bb_lower")
        
        if direction == "short" and "upper" in bb_data:
            bb_upper = bb_data["upper"]
            if bb_upper > price:
                levels.append(bb_upper)
                level_sources.append("bb_upper")
    
    # If no levels found, return original price with buffer
    if not levels:
        buffer = 1 - (buffer_pct/100) if direction == "long" else 1 + (buffer_pct/100)
        return price * buffer, "default"
    
    # Find nearest level to the price in the correct direction
    if direction == "long":
        # For longs, find highest level below price (best entry)
        best_level = max(levels)
        source = level_sources[levels.index(best_level)]
        
        # Apply small buffer to ensure entry before level
        adjusted_level = best_level * (1 - buffer_pct/100)
    else:  # short
        # For shorts, find lowest level above price (best entry)
        best_level = min(levels)
        source = level_sources[levels.index(best_level)]
        
        # Apply small buffer to ensure entry before level
        adjusted_level = best_level * (1 + buffer_pct/100)
    
    return adjusted_level, source

