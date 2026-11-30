"""Pure price geometry and momentum calculations."""
import math

def calculate_dynamic_stop_loss(entry_price, direction, asset_volatility=None, default_pct=0.025):
    """
    Calculate dynamic stop loss based on volatility
    
    Args:
        entry_price: The entry price of the trade
        direction: Trade direction ('long' or 'short')
        asset_volatility: Volatility measure (e.g., normalized ATR)
        default_pct: Default percentage to use if no volatility provided
        
    Returns:
        Calculated stop loss price
    """
    # Start with default percentage
    stop_loss_pct = default_pct
    
    # Use provided volatility if available
    if asset_volatility:
        # Scale stop loss percentage based on volatility
        # Higher volatility -> wider stop loss
        stop_loss_pct = min(0.025, max(0.015, asset_volatility * 0.5))
    
    # Calculate actual stop loss price based on direction
    if direction == "long":
        stop_loss = entry_price * (1 - stop_loss_pct)
    else:  # short
        stop_loss = entry_price * (1 + stop_loss_pct)
    
    return stop_loss

def adjust_probability_for_momentum(trigger_probability, direction, current_price, price_1h_ago=None):
    """
    Adjust trigger probability based on recent price momentum
    
    Args:
        trigger_probability: Base trigger probability
        direction: Trade direction ('long' or 'short')
        current_price: Current asset price
        price_1h_ago: Asset price 1 hour ago
        
    Returns:
        Adjusted trigger probability
    """
    # If no historical price provided, return original probability
    if price_1h_ago is None or price_1h_ago <= 0:
        return trigger_probability
    
    # Calculate 1hr price change percentage
    price_change_pct = (current_price - price_1h_ago) / price_1h_ago
    
    # Calculate momentum factor (-1.0 to +1.0)
    momentum_factor = min(1.0, max(-1.0, price_change_pct * 20))
    
    # Adjust probability based on direction and momentum
    # For long positions: upward momentum increases probability
    # For short positions: downward momentum increases probability
    direction_multiplier = 1 if direction == "long" else -1
    momentum_adjustment = momentum_factor * direction_multiplier * 0.2
    
    # Apply adjustment with limits
    adjusted_probability = min(0.95, max(0.05, trigger_probability + momentum_adjustment))
    return adjusted_probability


def valid_trade_geometry(target, direction):
    try:
        entry, stop, take = (float(target[key]) for key in ("entry_price", "stop_loss", "take_profit"))
    except (KeyError, TypeError, ValueError):
        return False
    if not all(math.isfinite(value) and value > 0 for value in (entry, stop, take)):
        return False
    return stop < entry < take if direction == "long" else take < entry < stop if direction == "short" else False


