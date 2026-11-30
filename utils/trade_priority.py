"""Standalone candidate ranking without network dependencies."""

def calculate_trade_priority(range_data, market_context=None):
    """Calculate trade priority score (0-100) based on multiple factors
    
    Args:
        range_data: Dictionary with trade range information
        market_context: Optional market context object
        
    Returns:
        Priority score from 0-100
    """
    """
    Calculate a dynamic priority score for comparing trade opportunities
    Adjusts weights based on market conditions when context is available
    
    Args:
        range_data: Dictionary containing trade range data
        market_context: Optional market context object with additional metrics
        
    Returns:
        Priority score (0-100)
    """
    # Extract key metrics
    trigger_prob = range_data.get("trigger_probability", 0.1)
    risk_reward = range_data.get("risk_reward", 1.0)
    confidence = range_data.get("confidence", 0.5)
    direction = range_data.get("direction", "long")
    
    # Calculate liquidity confidence from either composite_risk or liquidity_risk
    liquidity_confidence = 1.0 - range_data.get("composite_risk", 
                          range_data.get("liquidity_risk", 0.5))
    
    # Dynamic weights that adapt to market conditions
    trigger_weight = 40  # Base weight: 40%
    risk_reward_weight = 25  # Base weight: 25%
    confidence_weight = 20  # Base weight: 20%
    liquidity_weight = 15  # Base weight: 15%
    
    # Adjust weights based on market context if available
    if market_context:
        # 1. In high volatility, prioritize risk/reward and liquidity
        if hasattr(market_context, 'volatility'):
            volatility = getattr(market_context, 'volatility', 0.5)
            if volatility > 0.7:  # High volatility
                risk_reward_weight += 10
                liquidity_weight += 5
                trigger_weight -= 10
                confidence_weight -= 5
            elif volatility < 0.3:  # Low volatility
                trigger_weight += 5
                confidence_weight += 5
                risk_reward_weight -= 5
                liquidity_weight -= 5
        
        # 2. In trending markets, prioritize trend-aligned trades
        if hasattr(market_context, 'trend_direction') and hasattr(market_context, 'trend_strength'):
            trend = getattr(market_context, 'trend_direction', 'neutral')
            trend_strength = getattr(market_context, 'trend_strength', 0.5)
            
            # Boost confidence weight for trades aligned with trend
            if (trend == 'up' and direction == 'long') or (trend == 'down' and direction == 'short'):
                confidence_weight += int(trend_strength * 10)
                trigger_weight += int(trend_strength * 5)
                risk_reward_weight -= int(trend_strength * 10)
                liquidity_weight -= int(trend_strength * 5)
    
    # Add extra boost for extremely high probability setups
    if trigger_prob > 0.8 and risk_reward > 2.0:
        bonus = 10  # Bonus points for exceptional setups
    else:
        bonus = 0
    
    # Normalize weights to ensure they sum to 100
    total_weight = trigger_weight + risk_reward_weight + confidence_weight + liquidity_weight
    trigger_weight = (trigger_weight / total_weight) * 100
    risk_reward_weight = (risk_reward_weight / total_weight) * 100
    confidence_weight = (confidence_weight / total_weight) * 100
    liquidity_weight = (liquidity_weight / total_weight) * 100
    
    # Calculate dynamic priority score (0-100 scale)
    priority = (
        trigger_prob * (trigger_weight/100) +
        (max(0.0, risk_reward) / (1 + max(0.0, risk_reward))) * (risk_reward_weight/100) +
        confidence * (confidence_weight/100) +
        liquidity_confidence * (liquidity_weight/100)
    ) * 100 + bonus
    
    # Add the calculation factors to the range_data for transparency
    range_data["priority_factors"] = {
        "trigger_weight": round(trigger_weight, 1),
        "risk_reward_weight": round(risk_reward_weight, 1),
        "confidence_weight": round(confidence_weight, 1),
        "liquidity_weight": round(liquidity_weight, 1),
        "bonus": bonus
    }
    
    return min(100, max(0, priority))  # Ensure score stays within 0-100

