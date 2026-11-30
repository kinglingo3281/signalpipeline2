"""Orderbook depth and conditional liquidation risk calculations."""

def analyze_orderbook_vs_liquidations(asset, liquidation_analysis, orderbook):
    """
    Compares orderbook depth against potential liquidations at different price levels
    to identify high-risk price zones
    
    Args:
        asset: Symbol for the asset being analyzed
        liquidation_analysis: Output from analyze_asset_liquidations
        orderbook: Dictionary with order book data
        
    Returns:
        Dictionary with analysis results
    """
    # Check if liquidation analysis exists
    if liquidation_analysis is None:
        print(f"  Warning: No liquidation analysis available for {asset}")
        return None
        
    # Structure of results
    results = {
        "asset": asset,
        "current_price": liquidation_analysis["current_price"],
        "bid_liquidity": {},
        "ask_liquidity": {},
        "long_risk": {},  # Liquidations that would be triggered by price drops
        "short_risk": {}, # Liquidations that would be triggered by price rises
        "high_risk_zones": {
            "long": [],   # Price zones with high long liquidation risk
            "short": []   # Price zones with high short liquidation risk
        }
    }
    
    # Extract bid/ask prices and sizes
    if not orderbook or "bids" not in orderbook or "asks" not in orderbook:
        print(f"Insufficient orderbook data for {asset}")
        return results
        
    bids = orderbook["bids"]
    asks = orderbook["asks"]
    
    # Safety check for empty lists
    if not bids or not asks:
        print(f"Empty bids or asks for {asset}")
        return results
    
    # Process bid liquidity (support, relevant for long positions)
    try:
        for bid in bids:
            results["bid_liquidity"][bid["price"]] = bid["size"]
    except Exception as e:
        print(f"Error processing bids: {e}")
        print(f"Bids data: {str(bids)[:200]}")
        
    # Process ask liquidity (resistance, relevant for short positions)
    try:
        for ask in asks:
            results["ask_liquidity"][ask["price"]] = ask["size"]
    except Exception as e:
        print(f"Error processing asks: {e}")
        print(f"Asks data: {str(asks)[:200]}")
        
    # Create sorted lists of price levels
    try:
        bid_prices = sorted(list(results["bid_liquidity"].keys()), reverse=True) if results["bid_liquidity"] else []  # Descending
        ask_prices = sorted(list(results["ask_liquidity"].keys())) if results["ask_liquidity"] else []  # Ascending
    except Exception as e:
        print(f"Error sorting price lists: {e}")
        bid_prices = []
        ask_prices = []
    
    # If we have no valid price levels, return early
    if not bid_prices and not ask_prices:
        print(f"No valid price levels found for {asset}")
        return results
        
    # Calculate cumulative liquidity at each level
    # This helps understand total available liquidity to absorb impact
    cumulative_bid_liquidity = {}
    cumulative_ask_liquidity = {}
    
    # Calculate bid cumulative liquidity from highest to lowest
    running_total = 0
    try:
        for price in bid_prices:
            running_total += results["bid_liquidity"][price]
            cumulative_bid_liquidity[price] = running_total
    except Exception as e:
        print(f"Error calculating bid cumulative liquidity: {e}")
        
    # Calculate ask cumulative liquidity from lowest to highest
    running_total = 0
    try:
        for price in ask_prices:
            running_total += results["ask_liquidity"][price]
            cumulative_ask_liquidity[price] = running_total
    except Exception as e:
        print(f"Error calculating ask cumulative liquidity: {e}")
        
    # Constants for risk analysis
    SEVERE_RISK_THRESHOLD = 0.7  # If liquidation/liquidity ratio > 0.7, severe risk
    HIGH_RISK_THRESHOLD = 0.5    # If ratio > 0.5, high risk
    MODERATE_RISK_THRESHOLD = 0.3 # If ratio > 0.3, moderate risk
    
    # Assess risk for long liquidations (downside risk)
    for price_bin in liquidation_analysis["long_liquidations"]:
        if price_bin >= liquidation_analysis["current_price"]:
            continue  # Only consider downside risk for longs
            
        # Get the liquidation details
        liquidation_value = liquidation_analysis["long_liquidations"][price_bin]["value"]
        
        if liquidation_value == 0:
            continue
            
        # Find relevant bid levels that would absorb this liquidation
        relevant_bids = [p for p in bid_prices if p <= price_bin]
        
        if not relevant_bids:
            # No visible depth at this level; absence is not proof of absorption.
            continue
            
        # Calculate available liquidity at this price level and below
        available_liquidity = 0
        weighted_avg_price = 0
        total_weight = 0
        
        for i, bid_price in enumerate(relevant_bids[:5]):  # Consider up to 5 levels of depth
            level_liquidity = results["bid_liquidity"][bid_price]
            available_liquidity += level_liquidity
            
            # Weight price by liquidity for weighted average
            weighted_avg_price += bid_price * level_liquidity
            total_weight += level_liquidity
            
            # If we've accumulated enough liquidity to cover the liquidation, stop
            if available_liquidity >= liquidation_value * 1.5:  # 50% buffer
                break
                
        # Calculate weighted average price if we have liquidity
        if total_weight > 0:
            weighted_avg_price /= total_weight
        else:
            weighted_avg_price = price_bin
            
        # Calculate slippage as percentage from liquidation price
        slippage_pct = (price_bin - weighted_avg_price) / price_bin * 100
        
        # Calculate risk ratio
        risk_ratio = liquidation_value / available_liquidity if available_liquidity > 0 else 1
        
        # Apply risk factors based on market conditions
        # For example, if closer to current price, risk is higher
        proximity_to_current = (liquidation_analysis["current_price"] - price_bin) / liquidation_analysis["current_price"]
        proximity_factor = 1 + max(0, 1 - proximity_to_current * 10)  # Max 2x increase for very close levels
        
        # Apply proximity factor to risk ratio
        adjusted_risk_ratio = risk_ratio * proximity_factor
        
        # Cap at 1.0 for visualization purposes
        adjusted_risk_ratio = min(adjusted_risk_ratio, 1.0)
        
        # Determine risk level
        if adjusted_risk_ratio >= SEVERE_RISK_THRESHOLD:
            risk_level = "SEVERE"
        elif adjusted_risk_ratio >= HIGH_RISK_THRESHOLD:
            risk_level = "HIGH"
        elif adjusted_risk_ratio >= MODERATE_RISK_THRESHOLD:
            risk_level = "MODERATE"
        else:
            risk_level = "LOW"
            
        # Record this in our results
        results["long_risk"][price_bin] = {
            "liquidation_value": liquidation_value,
            "available_liquidity": available_liquidity,
            "risk_ratio": adjusted_risk_ratio,
            "risk_level": risk_level,
            "weighted_avg_price": weighted_avg_price,
            "slippage_pct": slippage_pct
        }
        
        # Flag high risk zones
        if adjusted_risk_ratio >= HIGH_RISK_THRESHOLD:
            results["high_risk_zones"]["long"].append({
                "price": price_bin,
                "risk_ratio": adjusted_risk_ratio,
                "liquidation_value": liquidation_value,
                "risk_level": risk_level
            })
    
    # Assess risk for short liquidations (upside risk)
    for price_bin in liquidation_analysis["short_liquidations"]:
        if price_bin <= liquidation_analysis["current_price"]:
            continue  # Only consider upside risk for shorts
            
        # Get the liquidation details
        liquidation_value = liquidation_analysis["short_liquidations"][price_bin]["value"]
        
        if liquidation_value == 0:
            continue
            
        # Find relevant ask levels that would absorb this liquidation
        relevant_asks = [p for p in ask_prices if p >= price_bin]
        
        if not relevant_asks:
            # No visible depth at this level; absence is not proof of absorption.
            continue
            
        # Calculate available liquidity at this price level and above
        available_liquidity = 0
        weighted_avg_price = 0
        total_weight = 0
        
        for i, ask_price in enumerate(relevant_asks[:5]):  # Consider up to 5 levels of depth
            level_liquidity = results["ask_liquidity"][ask_price]
            available_liquidity += level_liquidity
            
            # Weight price by liquidity for weighted average
            weighted_avg_price += ask_price * level_liquidity
            total_weight += level_liquidity
            
            # If we've accumulated enough liquidity to cover the liquidation, stop
            if available_liquidity >= liquidation_value * 1.5:  # 50% buffer
                break
                
        # Calculate weighted average price if we have liquidity
        if total_weight > 0:
            weighted_avg_price /= total_weight
        else:
            weighted_avg_price = price_bin
            
        # Calculate slippage as percentage from liquidation price
        slippage_pct = (weighted_avg_price - price_bin) / price_bin * 100
        
        # Calculate risk ratio
        risk_ratio = liquidation_value / available_liquidity if available_liquidity > 0 else 1
        
        # Apply risk factors based on market conditions
        # For shorts, proximity to current price also increases risk
        proximity_to_current = (price_bin - liquidation_analysis["current_price"]) / liquidation_analysis["current_price"]
        proximity_factor = 1 + max(0, 1 - proximity_to_current * 10)  # Max 2x increase for very close levels
        
        # Apply proximity factor to risk ratio
        adjusted_risk_ratio = risk_ratio * proximity_factor
        
        # Cap at 1.0 for visualization purposes
        adjusted_risk_ratio = min(adjusted_risk_ratio, 1.0)
        
        # Determine risk level
        if adjusted_risk_ratio >= SEVERE_RISK_THRESHOLD:
            risk_level = "SEVERE"
        elif adjusted_risk_ratio >= HIGH_RISK_THRESHOLD:
            risk_level = "HIGH"
        elif adjusted_risk_ratio >= MODERATE_RISK_THRESHOLD:
            risk_level = "MODERATE"
        else:
            risk_level = "LOW"
            
        # Record this in our results
        results["short_risk"][price_bin] = {
            "liquidation_value": liquidation_value,
            "available_liquidity": available_liquidity,
            "risk_ratio": adjusted_risk_ratio,
            "risk_level": risk_level,
            "weighted_avg_price": weighted_avg_price,
            "slippage_pct": slippage_pct
        }
        
        # Flag high risk zones
        if adjusted_risk_ratio >= HIGH_RISK_THRESHOLD:
            results["high_risk_zones"]["short"].append({
                "price": price_bin,
                "risk_ratio": adjusted_risk_ratio,
                "liquidation_value": liquidation_value,
                "risk_level": risk_level
            })
    
    # Print summary of high risk zones
    long_high_risk = results["high_risk_zones"]["long"]
    short_high_risk = results["high_risk_zones"]["short"]
    
    print("\n=== Orderbook vs Liquidations Analysis ===")
    if long_high_risk:
        print(f"High risk long liquidation zones:")
        for zone in sorted(long_high_risk, key=lambda x: x["risk_ratio"], reverse=True)[:3]:
            print(f"  - ${zone['price']:.2f}: {zone['risk_level']} (ratio: {zone['risk_ratio']:.2f}, volume: {zone['liquidation_value']:.4f})")
    else:
        print("No high risk long liquidation zones detected")
        
    if short_high_risk:
        print(f"High risk short liquidation zones:")
        for zone in sorted(short_high_risk, key=lambda x: x["risk_ratio"], reverse=True)[:3]:
            print(f"  - ${zone['price']:.2f}: {zone['risk_level']} (ratio: {zone['risk_ratio']:.2f}, volume: {zone['liquidation_value']:.4f})")
    else:
        print("No high risk short liquidation zones detected")
        
    return results

def simulate_liquidation_cascade(asset, liquidation_analysis, orderbook):
    """Model conditional cascades on static visible depth, separately by direction."""
    from analysis.orderbook_scenarios import simulate_direction

    current_price = liquidation_analysis["current_price"]
    long_size = liquidation_analysis.get("total_long_value", 0)
    short_size = liquidation_analysis.get("total_short_value", 0)
    long_ratio = long_size / short_size if short_size > 0 else float("inf")
    short_ratio = short_size / long_size if long_size > 0 else float("inf")
    result = {
        "asset": asset, "current_price": current_price,
        "downward_cascade": None, "upward_cascade": None,
        "position_imbalance": {"total_long_value": long_size,
                               "total_short_value": short_size,
                               "long_short_ratio": long_ratio},
    }
    for direction, key, ratio in (
        ("downward", "long_liquidations", long_ratio),
        ("upward", "short_liquidations", short_ratio),
    ):
        scenario = simulate_direction(current_price, liquidation_analysis[key], orderbook, direction)
        if scenario is not None:
            scenario["risk_level"] = calculate_cascade_risk_level(
                scenario["trigger_price"], scenario["ending_price"],
                scenario["cumulative_impact"], ratio)
        result[f"{direction}_cascade"] = scenario
    return result


def calculate_price_impact(size, direction, current_price, orderbook):
    """Compatibility wrapper returning average fill price, impact and visible fills."""
    from analysis.orderbook_scenarios import walk_book
    result = walk_book(size, direction, current_price, orderbook)
    average = result["average_execution_price"] or current_price
    impact = abs(average / current_price - 1) * 100 if current_price > 0 else 0
    return average, impact, result["filled_levels"]


def calculate_cascade_risk_level(starting_price, ending_price, cumulative_impact, imbalance_ratio):
    """
    Calculate the risk level of a cascade based on price impact and liquidity consumption
    """
    # Calculate percent change in price
    percent_change = abs(ending_price - starting_price) / starting_price * 100
    
    # Use more dynamic thresholds that consider both the overall market volatility
    # and the specific impact of this cascade
    
    # For Hyperliquid perps, typical volatility ranges can inform our thresholds
    if percent_change < 1:
        risk = "LOW"
    elif percent_change < 3:
        risk = "MODERATE"
    elif percent_change < 7:
        risk = "HIGH"
    else:
        risk = "SEVERE"
    
    # Consider total impact as an additional factor
    # This is more direct than before - no longer relying on arbitrary thresholds
    if cumulative_impact > 0.10:  # 10% total price impact is significant
        # Upgrade risk by one level if possible
        if risk == "LOW":
            risk = "MODERATE"
        elif risk == "MODERATE":
            risk = "HIGH"
        elif risk == "HIGH":
            risk = "SEVERE"
    
    # Adjust risk based on position imbalance
    if imbalance_ratio > 2:
        # High imbalance increases risk
        if risk == "LOW":
            risk = "MODERATE"
        elif risk == "MODERATE":
            risk = "HIGH"
        elif risk == "HIGH":
            risk = "SEVERE"
    
    return risk

