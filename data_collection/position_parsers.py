"""Normalize exchange response records without making network requests."""
import math

def process_user_positions(user_state):
    """Extracts position information from user state"""
    if not user_state or not isinstance(user_state, dict):
        return []
    
    positions = []
    asset_positions = user_state.get("assetPositions", [])
    
    for position in asset_positions:
        pos = position.get("position", {})
        
        # Skip positions with zero size
        szi = pos.get("szi")
        if szi is None or szi == "0":
            continue
            
        # Convert string values to appropriate types
        try:
            szi_float = float(szi)
            entry_px = float(pos.get("entryPx", "0"))
            liquidation_px = float(pos.get("liquidationPx", "0")) if pos.get("liquidationPx") else None
            
            if not math.isfinite(szi_float) or szi_float == 0 or not math.isfinite(entry_px) or entry_px <= 0:
                continue
            if liquidation_px is not None and (not math.isfinite(liquidation_px) or liquidation_px <= 0):
                liquidation_px = None
            position_data = {
                "coin": pos.get("coin"),
                "side": "LONG" if szi_float > 0 else "SHORT",
                "size": abs(szi_float),
                "entry_price": entry_px,
                "liquidation_price": liquidation_px
            }
            
            # Add leverage if available
            leverage = pos.get("leverage", {})
            if leverage:
                position_data["leverage_type"] = leverage.get("type")
                position_data["leverage_value"] = leverage.get("value")
                
            positions.append(position_data)
        except (ValueError, TypeError) as e:
            print(f"Error processing position: {e}")
            continue
    
    return positions

def process_open_orders(orders):
    """Extracts open order information"""
    if not orders or not isinstance(orders, list):
        return []
        
    processed_orders = []
    
    for order in orders:
        try:
            processed_order = {
                "coin": order.get("coin"),
                "side": "BUY" if order.get("side") == "B" else "SELL",
                "size": float(order.get("sz", "0")),
                "price": float(order.get("limitPx", "0")),
                "order_type": order.get("orderType")
            }
            processed_orders.append(processed_order)
        except (ValueError, TypeError) as e:
            print(f"Error processing order: {e}")
            continue
            
    return processed_orders

