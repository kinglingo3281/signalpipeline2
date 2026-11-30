"""Optional dependencies and shared strategy-selection configuration."""
# Import trade adjustment functionality from utils directory
try:
    from utils.trade_adjusters import apply_all_trade_adjustments
    TRADE_ADJUSTERS_AVAILABLE = True
except ImportError:
    try:
        from trade_adjusters import apply_all_trade_adjustments
        TRADE_ADJUSTERS_AVAILABLE = True
    except ImportError:
        TRADE_ADJUSTERS_AVAILABLE = False
        apply_all_trade_adjustments = None
        print("Warning: trade_adjusters module not found, trade adjustments disabled")

# Import adaptive trading system from trading directory
try:
    from trading.adaptive_trading import adjust_confidence, adaptive_system
    ADAPTIVE_TRADING_AVAILABLE = True
    print("Adaptive trading system loaded successfully")
except ImportError:
    try:
        from adaptive_trading import adjust_confidence, adaptive_system
        ADAPTIVE_TRADING_AVAILABLE = True
        print("Adaptive trading system loaded successfully")
    except ImportError:
        ADAPTIVE_TRADING_AVAILABLE = False
        adjust_confidence = adaptive_system = None
        print("Warning: Adaptive trading system not available, using standard confidence scores")


# Import risk/reward configuration from config directory
try:
    # Try imports after directory restructuring
    from config.risk_reward_config import risk_reward_config
    RISK_REWARD_CONFIG_AVAILABLE = True
    print("Risk/reward config module loaded from config/ directory")
except ImportError:
    try:
        # Fallback to original import during transition
        from risk_reward_config import risk_reward_config
        RISK_REWARD_CONFIG_AVAILABLE = True
        print("Risk/reward config module loaded from root directory")
    except ImportError:
        RISK_REWARD_CONFIG_AVAILABLE = False
        risk_reward_config = None
        print("Warning: risk_reward_config module not found, using default values")


# Import market alignment module for dynamic confidence thresholds
try:
    from market_alignment import get_confidence_threshold
    from trend_strength_helper import extract_trend_strength
except ImportError:
    # Fallback if modules not available
    def get_confidence_threshold(direction, market_bias, trend_strength=None):
        return 0.3
    def extract_trend_strength(row):
        return None

# Volatility regime detection has been removed


VOLATILITY_REGIME_AVAILABLE=False
