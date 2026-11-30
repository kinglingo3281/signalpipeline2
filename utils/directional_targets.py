"""Directional candidate generation with explicit duration-estimation dependency."""
import math
from utils.target_math import calculate_dynamic_stop_loss, adjust_probability_for_momentum, valid_trade_geometry
from utils.technical_levels import find_technical_stop_loss, find_nearest_technical_level
from utils.trade_priority import calculate_trade_priority

def generate_directional_targets(clusters, cascade_data, current_price, target_direction, market_context=None, asset="UNKNOWN", debug=False, *, estimate_duration):
    """
    Generate price targets for a specific direction
    
    Args:
        clusters: List of liquidation clusters
        cascade_data: Cascade probability data for this direction
        current_price: Current market price
        target_direction: Direction to generate targets for ('long' or 'short')
        market_context: Optional market context object for dynamic probability calculation
        
    Returns:
        List of price targets with rationales
    """
    if not clusters:
        return []
    
    # Validate the clusters - if any price values are extremely far from current price, they might be invalid
    validated_clusters = []
    for cluster in clusters:
        center_price = cluster.get("center_price", 0)
        # Exclude clusters with price levels more than 10% from current price
        if 0.9 * current_price <= center_price <= 1.1 * current_price:
            validated_clusters.append(cluster)
    
    if not validated_clusters:
        # No eligible evidence: do not fabricate a price target or confidence score.
        return []

    # Sort clusters by quality rather than just size
    # Consider distance, size, and probability together
    def cluster_quality(cluster):
        size_factor = math.log1p(cluster.get("total_notional_usd", cluster.get("total_size", 0)) / 100) / 5  # Size factor 
        distance_factor = 1 / (abs(cluster.get("center_price", 0) - current_price) / current_price + 0.1)
        return size_factor * distance_factor * cluster.get("trigger_probability", 0.5)
    
    sorted_clusters = sorted(validated_clusters, key=cluster_quality, reverse=True)
    
    targets = []
    for i, cluster in enumerate(sorted_clusters[:3]):  # Take top 3 clusters
        price_level = cluster.get("center_price", 0)
        original_probability = cluster.get("trigger_probability", 0.5)
        size = cluster.get("total_notional_usd", cluster.get("total_size", 0))
        
        # First, calculate entry, take profit, and stop loss prices
        # This ensures these variables are defined before the try-except block
        entry_price = 0
        take_profit = 0
        stop_loss = 0
        risk_reward = 0
        
        # Calculate based on direction and cluster price range
        cluster_price_range = cluster.get("price_range", [])
        
        if target_direction == "long":
            if len(cluster_price_range) >= 2:
                # For long positions: entry near start of cluster, take profit at end of cluster
                # For shorts, we target the upward price movement, so we use the cluster's price range
                cluster_start = min(cluster_price_range)  # Lower price boundary
                cluster_end = max(cluster_price_range)    # Upper price boundary
                
                # Entry just slightly below the cluster start (0.1% below)
                entry_price = cluster_start * 0.999
                
                # Use dynamic stop loss based on volatility if available
                # Try to get asset volatility from market context
                asset_volatility = None
                if market_context and hasattr(market_context, 'get_volatility'):
                    try:
                        asset_volatility = market_context.get_volatility()
                    except:
                        pass
                
                # Calculate dynamic stop loss
                stop_loss = calculate_dynamic_stop_loss(entry_price, "long", asset_volatility)
                
                # Enforce minimum 1.5% stop loss distance
                min_stop = entry_price * 0.985  # 1.5% below entry
                if stop_loss > min_stop:  # If stop is too close to entry
                    stop_loss = min_stop
                
                # Take profit at the end of the cluster
                # This is a more realistic target based on actual liquidation boundaries
                take_profit = cluster_end
                
                if debug:
                    print(f"Long position using cluster range: {cluster_start:.2f} - {cluster_end:.2f}")
            else:
                # Fallback if no price range available
                entry_price = price_level * 0.995  # Slightly below the liquidation level
                stop_loss = entry_price * 0.985    # Exactly 1.5% below entry price
                
                # Try to find a more conservative take-profit target using market context
                if market_context and hasattr(market_context, "get_next_resistance"):
                    try:
                        take_profit = market_context.get_next_resistance(current_price)
                    except:
                        # More conservative 2-3% target instead of the previous 2:1 multiplier
                        price_diff_pct = abs(price_level - current_price) / current_price
                        take_profit = entry_price * (1 + min(0.03, price_diff_pct * 1.5))
                else:
                    # More conservative 2-3% target instead of the previous 2:1 multiplier
                    price_diff_pct = abs(price_level - current_price) / current_price
                    take_profit = entry_price * (1 + min(0.03, price_diff_pct * 1.5))
        else:  # short
            if len(cluster_price_range) >= 2:
                # For short positions: entry near start of cluster, take profit at end of cluster
                # For longs, we target the downward price movement, so we use the cluster's price range
                cluster_start = max(cluster_price_range)  # Upper price boundary
                cluster_end = min(cluster_price_range)    # Lower price boundary
                
                # Entry just slightly above the cluster start (0.1% above)
                entry_price = cluster_start * 1.001
                
                # Use dynamic stop loss based on volatility if available
                # Try to get asset volatility from market context
                asset_volatility = None
                if market_context and hasattr(market_context, 'get_volatility'):
                    try:
                        asset_volatility = market_context.get_volatility()
                    except:
                        pass
                
                # Calculate dynamic stop loss
                stop_loss = calculate_dynamic_stop_loss(entry_price, "short", asset_volatility)
                
                # Enforce minimum 1.5% stop loss distance
                min_stop = entry_price * 1.015  # 1.5% above entry
                if stop_loss < min_stop:  # If stop is too close to entry
                    stop_loss = min_stop
                
                # Take profit at the end of the cluster
                # This is a more realistic target based on actual liquidation boundaries
                take_profit = cluster_end
                
                if debug:
                    print(f"Short position using cluster range: {cluster_start:.2f} - {cluster_end:.2f}")
            else:
                # Fallback if no price range available
                entry_price = price_level * 1.005  # Slightly above the liquidation level 
                stop_loss = entry_price * 1.015    # Exactly 1.5% above entry price
                
                # Try to find a more conservative take-profit target using market context
                if market_context and hasattr(market_context, "get_next_support"):
                    try:
                        take_profit = market_context.get_next_support(current_price)
                    except:
                        # More conservative 2-3% target instead of the previous 2:1 multiplier
                        price_diff_pct = abs(price_level - current_price) / current_price
                        take_profit = entry_price * (1 - min(0.03, price_diff_pct * 1.5))
                else:
                    # More conservative 2-3% target instead of the previous 2:1 multiplier
                    price_diff_pct = abs(price_level - current_price) / current_price
                    take_profit = entry_price * (1 - min(0.03, price_diff_pct * 1.5))
        
        # Calculate risk/reward ratio
        if target_direction == "long" and entry_price > 0 and take_profit > entry_price and stop_loss < entry_price:
            risk = entry_price - stop_loss
            reward = take_profit - entry_price
            if risk > 0:  # Avoid division by zero
                risk_reward = reward / risk
        elif target_direction == "short" and entry_price > 0 and take_profit < entry_price and stop_loss > entry_price:
            risk = stop_loss - entry_price
            reward = entry_price - take_profit
            if risk > 0:  # Avoid division by zero
                risk_reward = reward / risk
                
        # Use market context for dynamic probability calculation if available
        if market_context and hasattr(market_context, 'calculate_dynamic_probability'):
            try:
                
                # Get the dynamically calculated probability and confidence
                prob_data = market_context.calculate_dynamic_probability(
                    cluster, current_price, cluster.get("direction", "long" if price_level < current_price else "short"))
                
                # Get the dynamically calculated probability and confidence
                trigger_probability = prob_data["adjusted_probability"]
                confidence = prob_data["confidence_score"]
                
                # Get the calculation factors for insights
                factors = prob_data.get("factors", {})
                
                # Add cluster rank effect - decrease probability for less important clusters
                # Use an exponential rather than linear decay for more variability
                rank_decay = math.exp(-i * 0.7) * 0.4 + 0.6  # First cluster unchanged, others decaying
                trigger_probability *= rank_decay
                
                # Adjust confidence for rank too, but less severely
                rank_confidence_decay = math.exp(-i * 0.5) * 0.3 + 0.7
                confidence *= rank_confidence_decay
                
                # Add distance penalty - exponential scaling with cap at 40% reduction
                entry_distance_pct = abs(entry_price - current_price) / current_price
                distance_penalty = 1.0  # Default: no penalty
                
                if entry_distance_pct <= 0.01:      # 0-1%: tiny penalty
                    distance_penalty = 0.98
                elif entry_distance_pct <= 0.02:    # 1-2%: small penalty
                    distance_penalty = 0.95
                elif entry_distance_pct <= 0.03:    # 2-3%: mild penalty
                    distance_penalty = 0.92
                elif entry_distance_pct <= 0.04:    # 3-4%: moderate penalty (acceleration starts)
                    distance_penalty = 0.85
                elif entry_distance_pct <= 0.05:    # 4-5%: significant penalty
                    distance_penalty = 0.75
                else:                              # 6%+: severe penalty (capped)
                    distance_penalty = 0.60        # 40% reduction cap
                
                # Apply distance penalty to both probability and confidence
                trigger_probability *= distance_penalty
                confidence *= distance_penalty
                
                # Bound the evidence-based scores without artificial jitter.
                trigger_probability = max(0.01, min(0.8, trigger_probability))
                confidence = max(0.01, min(0.8, confidence))
                
                # Adjust probability based on price momentum if market context provides historical price data
                price_1h_ago = None
                if market_context and hasattr(market_context, 'get_historical_price'):
                    try:
                        price_1h_ago = market_context.get_historical_price(hours=1)
                        # Apply momentum adjustment
                        if price_1h_ago:
                            trigger_probability = adjust_probability_for_momentum(
                                trigger_probability, "long" if price_level > current_price else "short", current_price, price_1h_ago)
                    except Exception as e:
                        if debug:
                            print(f"Error getting historical price: {e}")
                
                # Generate detailed factors-based rationale for this target
                detailed_factors = {}
                
                # 1. Cluster information
                cluster_size = f"{cluster.get('total_size', 0):.4g}"
                position_count = cluster.get("position_count", 0)
                distance_pct = abs(price_level - current_price) / current_price * 100
                detailed_factors["cluster"] = f"Liquidation cluster with {cluster_size} {asset} (${size/1000:.1f}K) across {position_count} positions at ${price_level:.2f} ({distance_pct:.1f}% from current)"
                
                # 2. Price level significance
                if market_context and hasattr(market_context, "get_level_description"):
                    try:
                        level_desc = market_context.get_level_description(price_level, target_direction)
                        detailed_factors["level"] = level_desc
                    except Exception as e:
                        if debug:
                            print(f"Error generating level description: {e}")
                        detailed_factors["level"] = f"Price zone at ${price_level:.2f}"
                else:
                    detailed_factors["level"] = f"Key level at ${price_level:.2f}"
                    
                # 3. Technical context if available
                if market_context:
                    try:
                        # Market trend direction
                        if hasattr(market_context, "trend_direction"):
                            trend = market_context.trend_direction
                            trend_strength = getattr(market_context, "trend_strength", 0.5)
                            trend_desc = f"{trend.capitalize()} trend"  
                            if trend_strength > 0.7:
                                trend_desc = f"Strong {trend_desc}"
                            elif trend_strength < 0.3:
                                trend_desc = f"Weak {trend_desc}"
                            detailed_factors["trend"] = trend_desc
                        
                        # Volatility
                        if hasattr(market_context, "volatility"):
                            vol = market_context.volatility
                            vol_desc = "Average volatility"
                            if vol > 0.7:
                                vol_desc = "High volatility"
                            elif vol < 0.3:
                                vol_desc = "Low volatility"
                            detailed_factors["volatility"] = vol_desc
                        
                        # Support/resistance
                        if hasattr(market_context, "key_levels"):
                            closest_level = None
                            min_distance = float('inf')
                            for level in market_context.key_levels:
                                dist = abs(level - price_level)
                                if dist < min_distance:
                                    min_distance = dist
                                    closest_level = level
                            
                            if closest_level and min_distance/price_level < 0.02:  # Within 2%
                                level_type = "Support" if closest_level < current_price else "Resistance"
                                detailed_factors["key_level"] = f"{level_type} at ${closest_level:.2f}"
                    except Exception as e:
                        if debug:
                            print(f"Error accessing market context data: {e}")
                
                # 4. Risk/reward and probabilities
                prob_desc = "Low probability"
                if trigger_probability > 0.6:
                    prob_desc = "High probability"
                elif trigger_probability > 0.3:                    prob_desc = "Moderate probability"
                    
                conf_desc = "Low confidence"
                if confidence > 0.8:
                    conf_desc = "Very high confidence"
                elif confidence > 0.6:
                    conf_desc = "High confidence"
                elif confidence > 0.3:
                    conf_desc = "Moderate confidence"
                    
                risk_reward_desc = f"Risk/reward ratio: {risk_reward:.2f}"
                
                # Build detailed rationale with all factors
                trade_direction = "Long" if target_direction == "long" else "Short"
                action = "Buy" if target_direction == "long" else "Sell"
                
                # Compile detailed rationale
                rationale = f"{trade_direction} Opportunity: {action} at ${entry_price:.2f}. "
                
                # Add primary factors
                rationale += detailed_factors.get("cluster", "") + ". "
                
                if "level" in detailed_factors:
                    rationale += detailed_factors.get("level") + ". "
                    
                if "key_level" in detailed_factors:
                    rationale += detailed_factors.get("key_level") + ". "
                    
                if "trend" in detailed_factors:
                    rationale += detailed_factors.get("trend") + ". "
                
                # Add secondary factors in a new sentence
                rationale += f"{prob_desc} event ({trigger_probability:.2f}) with {conf_desc} ({confidence:.2f}). {risk_reward_desc}."
                
                # Add a conclusion summarizing trade quality
                signal_strength = (trigger_probability * 0.5) + (confidence * 0.3) + (min(risk_reward, 5) / 5 * 0.2)
                
                if signal_strength > 0.7:
                    conclusion = "Strong signal with favorable risk/reward. Consider standard position size."
                elif signal_strength > 0.4:
                    conclusion = "Moderate signal quality. Consider reduced position size and tight risk management."
                else:
                    conclusion = "Speculative opportunity. Consider minimal position size or wait for confirmation."
                    
                rationale += f" {conclusion}"
                
            except Exception as e:
                # Fallback to simpler calculation if dynamic fails
                if debug:
                    print(f"Error in dynamic probability calculation: {e}")
                    
                # We already defined risk_reward above, no need to recalculate it here
                                
                # Use a more sophisticated fallback calculation
                distance_pct = abs(price_level - current_price) / current_price * 100
                
                # Exponential distance decay
                decay_rate = 15
                distance_factor = math.exp(-distance_pct / decay_rate)
                
                # Size factor with non-linear scaling
                size_scaling = 1000
                size_factor = min(0.6, math.log1p(size / size_scaling) / 4)
                
                # Position count factor - more positions = higher probability
                pos_count = cluster.get("position_count", 1)
                pos_factor = min(0.3, math.log1p(pos_count) / 10)
                
                # Combine with rank weighting
                rank_weight = math.exp(-i * 0.5) * 0.4 + 0.6  # Exponential decay by rank
                base_prob = ((distance_factor * 0.6) + (size_factor * 0.3) + (pos_factor * 0.1)) * rank_weight
                
                # Apply sigmoid transformation for more variation in mid-range values
                def sigmoid(x, steepness=5, midpoint=0.3):
                    return 1 / (1 + math.exp(-steepness * (x - midpoint)))
                    
                # Blend direct calculation with sigmoid for more natural distribution
                sigmoid_prob = sigmoid(base_prob) * 0.7  # Cap sigmoid at 0.7
                trigger_probability = (base_prob * 0.6) + (sigmoid_prob * 0.4)
                
                # Bound the score
                trigger_probability = max(0.05, min(0.7, 
                    trigger_probability))
                
                # Confidence follows a different curve - higher for very low or high probabilities
                confidence_base = 0.3 + (0.4 * abs(trigger_probability - 0.5) * 2)
                confidence = max(0.1, min(0.97, confidence_base))
        else:
            # Without market context, use a more sophisticated approach than before
            # Calculate distance-based probability with multi-factor formula
            distance_pct = abs(price_level - current_price) / current_price * 100
            
            # Steeper decay for more realistic probabilities
            distance_factor = math.exp(-distance_pct / (8 - i))  # Rank-dependent decay rate
            
            # Hard cap based on distance
            if distance_pct > 10:
                distance_cap = 0.1
            elif distance_pct > 5:
                distance_cap = 0.25
            elif distance_pct > 2:
                distance_cap = 0.4
            else:
                distance_cap = 0.97
                
            distance_factor = min(distance_factor, distance_cap)
            
            # Size factor with fixed scaling
            size_factor = min(0.5, math.log1p(size / 1000) / 4)
            
            # Position count factor
            pos_count = cluster.get("position_count", 1)
            pos_factor = min(0.3, math.log1p(pos_count) / 8)
            
            # Combine with non-linear weighting
            base_prob = (distance_factor * 0.6) + (size_factor * 0.25) + \
                       (pos_factor * 0.1)
            
            # Apply sigmoid transformation
            def sigmoid(x, steepness=6, midpoint=0.3):
                return 1 / (1 + math.exp(-steepness * (x - midpoint)))
                
            sigmoid_prob = sigmoid(base_prob) * 0.65
            
            # Blend for final probability
            trigger_probability = (base_prob * 0.6) + (sigmoid_prob * 0.4)
            
            # Rank-based adjustment
            rank_adjustment = math.exp(-i * 0.6) * 0.3 + 0.7
            trigger_probability *= rank_adjustment
            
            # Ensure bounds
            trigger_probability = max(0.05, min(0.65, trigger_probability))
            
            # Confidence calculation - partially independent of probability
            # Higher for extreme probabilities (very low or high)
            confidence_base = 0.25 + (0.3 * (1 - math.exp(-(trigger_probability - 0.5) * (trigger_probability - 0.5) / 0.05)))
            
            # Add factors based on cluster properties
            conf_size_factor = min(0.2, math.log1p(size / 1500) / 6)
            conf_pos_factor = min(0.15, math.log1p(pos_count) / 10)
            
            # Combine confidence factors
            confidence = confidence_base + conf_size_factor + conf_pos_factor
            
            # Apply rank-based confidence decay
            confidence *= math.exp(-i * 0.4) * 0.25 + 0.75  # Less severe decay for confidence
            confidence = max(0.1, min(0.97, confidence))
        
        # Continuation retains its cluster-boundary entry and exit calculated above.
        # A same-side liquidation candidate instead anticipates a rebound toward market.
        is_reversal = (target_direction == "long" and price_level < current_price) or (
            target_direction == "short" and price_level > current_price)
        if is_reversal:
            # Calculate entry and target prices with dynamic factors
            if target_direction == "long":
                # For long positions, we need to determine appropriate entry below current price
                volatility_factor = 0.01  # Default 1% buffer
                if market_context and hasattr(market_context, 'context_data'):
                    volatility_factor = market_context.context_data["volatility"]["atr_percent"] / 2
                    # Ensure reasonable range
                    volatility_factor = max(0.002, min(0.03, volatility_factor))
                
                # Try to use cluster edge if available, otherwise use current price
                if len(cluster_price_range) >= 2:
                    # For long positions: use cluster start as base price
                    cluster_start = min(cluster_price_range)  # Lower price boundary
                    base_price = cluster_start
                else:
                    # Fallback to current price with buffer
                    entry_buffer = min(0.5, max(0.2, volatility_factor * 50))
                    base_price = current_price * (1 - entry_buffer / 100)
                
                # Find nearest technical level near the base price
                entry_price, level_source = find_nearest_technical_level(base_price, "long", market_context, 0.2)
                
                # Calculate target based on liquidation level and expected impact
                price_impact = min(5.0, cascade_data.get("expected_price_impact", 1))  # Get from cascade data
                price_impact = max(0.0, price_impact)
                    
                # Calculate take-profit with dynamic impact factor
                take_profit = current_price * (1 + price_impact / 100)
                
                # First try to find technical level for stop-loss
                tech_stop, level_source = find_technical_stop_loss(entry_price, "long", market_context)
                
                if tech_stop is not None:
                    # Use technical level with small safety buffer
                    stop_loss = tech_stop
                else:
                    # Fallback to volatility-based stop-loss
                    stop_buffer = max(0.5, min(2.0, volatility_factor * 150))  # 1.5x volatility factor
                    stop_loss = entry_price * (1 - stop_buffer / 100)
                
            else:  # Short target
                # For short positions, determine appropriate entry above current price
                volatility_factor = 0.01  # Default 1% buffer
                if market_context and hasattr(market_context, 'context_data'):
                    volatility_factor = market_context.context_data["volatility"]["atr_percent"] / 2
                    # Ensure reasonable range
                    volatility_factor = max(0.002, min(0.03, volatility_factor))
                
                # Try to use cluster edge if available, otherwise use current price
                if len(cluster_price_range) >= 2:
                    # For short positions: use cluster start as base price
                    cluster_start = max(cluster_price_range)  # Upper price boundary
                    base_price = cluster_start
                else:
                    # Fallback to current price with buffer
                    entry_buffer = min(0.5, max(0.2, volatility_factor * 50))
                    base_price = current_price * (1 + entry_buffer / 100)
                
                # Find nearest technical level near the base price
                entry_price, level_source = find_nearest_technical_level(base_price, "short", market_context, 0.2)
                
                # Calculate target based on liquidation level and expected impact
                price_impact = min(5.0, cascade_data.get("expected_price_impact", 1))  # Get from cascade data
                price_impact = max(0.0, price_impact)
                    
                # Calculate take-profit with dynamic impact factor
                take_profit = current_price * (1 - price_impact / 100)
                
                # First try to find technical level for stop-loss
                tech_stop, level_source = find_technical_stop_loss(entry_price, "short", market_context)
                
                if tech_stop is not None:
                    # Use technical level with small safety buffer
                    stop_loss = tech_stop
                else:
                    # Fallback to volatility-based stop-loss
                    stop_buffer = max(0.5, min(2.0, volatility_factor * 150))  # 1.5x volatility factor
                    stop_loss = entry_price * (1 + stop_buffer / 100)
            
        # Calculate risk-reward ratio
        if entry_price != stop_loss:
            if target_direction == "long":
                risk = abs(entry_price - stop_loss)
                reward = abs(take_profit - entry_price)
            else:  # short
                risk = abs(stop_loss - entry_price)
                reward = abs(entry_price - take_profit)
            risk_reward = reward / risk if risk > 0 else 1.0
        else:
            risk_reward = 1.0
            
        # Ensure reasonable risk-reward values
        risk_reward = min(25.0, max(0.5, risk_reward))  # Cap at 25x, floor at 0.5x
        
        # Generate rationale with more details
        if market_context and hasattr(market_context, 'context_data'):
            trend = market_context.context_data["trend"]["direction"]
            support_level = market_context.context_data["support_resistance"].get("closest_support")
            resistance_level = market_context.context_data["support_resistance"].get("closest_resistance")
            
            if target_direction == "long":
                context_info = f", market trend: {trend.lower()}"
                if support_level and support_level <= entry_price <= current_price:
                    context_info += f", near support: {support_level:.2f}"
            else:  # short
                context_info = f", market trend: {trend.lower()}"
                if resistance_level and current_price <= entry_price <= resistance_level:
                    context_info += f", near resistance: {resistance_level:.2f}"
                    
            rationale = f"Target based on {cluster.get('position_count', 0)} positions with size {cluster.get('total_size', 0):.2f}{context_info}"
        else:
            rationale = f"Target based on {cluster.get('position_count', 0)} positions with total size {cluster.get('total_size', 0):.2f}"
        
        # Add time estimation using liquidation method with fallback
        duration_estimates = None
        
        # Try liquidation-based duration estimation first
        cluster_data = {
            "position_count": cluster.get("position_count", 1),
            "total_size": cluster.get("total_size", 1000),
            "total_notional_usd": cluster.get("total_notional_usd"),
            "tightness": cluster.get("tightness", 1.0),
            "composite_risk": cluster.get("composite_risk", 0.5)
        }
        
        cascade_info = {
            "probability": cascade_data.get("probability", 0.0),
            "confidence": cascade_data.get("confidence", 0.3),
            "expected_price_impact": cascade_data.get("expected_price_impact", 0.0)
        }
        
        try:
            duration_estimates = estimate_duration(
                cluster_data=cluster_data,
                cascade_data=cascade_info,
                entry_price=entry_price,
                target_price=take_profit,
                stop_price=stop_loss,
                direction=target_direction,
                asset=asset
            )
        except Exception as e:
            if debug:
                print(f"Liquidation duration estimation failed: {e}")
        
        # Fallback to default values if liquidation method fails
        if not duration_estimates:
            duration_estimates = {
                "tp_hours": 24.0,
                "sl_hours": 12.0,
                "tp_range": "12-36 hours",
                "sl_range": "6-18 hours",
                "confidence": 0.3
            }
        
        # Calculate priority score
        temp_range_data = {
            "trigger_probability": trigger_probability,
            "risk_reward": risk_reward,
            "confidence": confidence,
            "direction": target_direction,
            "composite_risk": cluster.get("composite_risk", 0.5)
        }
        priority_score = calculate_trade_priority(temp_range_data, market_context)
        
        if not valid_trade_geometry({"entry_price": entry_price, "stop_loss": stop_loss, "take_profit": take_profit}, target_direction):
            continue
        risk_reward = abs(take_profit - entry_price) / abs(entry_price - stop_loss)
        targets.append({
            "source_cluster": {"center_price": price_level, "price_range": cluster_price_range,
                               "nearby_depth_ratio": cluster.get("nearby_depth_ratio"),
                               "total_notional_usd": cluster.get("total_notional_usd")},
            "entry_price": entry_price,
            "target_price": price_level,
            "take_profit": take_profit,
            "stop_loss": stop_loss,
            "size": cluster.get("total_size", 0),
            "notional_usd": cluster.get("total_notional_usd"),
            "trigger_probability": trigger_probability,
            "confidence": confidence,
            "risk_reward": risk_reward,
            "rationale": rationale,
            "cluster_data": cluster_data,
            "cascade_data": cascade_info,
            # NEW: Time estimation fields
            "tp_hours": duration_estimates.get("tp_hours", 24.0),
            "sl_hours": duration_estimates.get("sl_hours", 12.0),
            "tp_range": duration_estimates.get("tp_range", "12-36 hours"),
            "sl_range": duration_estimates.get("sl_range", "6-18 hours"),
            "duration_confidence": duration_estimates.get("confidence", 0.3),
            # NEW: Priority scoring fields
            "priority_score": priority_score,
            "priority_factors": temp_range_data.get("priority_factors", {})
        })
    
    # Sort by risk/reward ratio
    return sorted(targets, key=lambda x: x.get("risk_reward", 0), reverse=True)

