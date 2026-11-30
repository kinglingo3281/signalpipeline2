"""Live account exposure checks, kept separate from offline selection."""
import time
from datetime import datetime,timedelta
from trading.selection_config import ADAPTIVE_TRADING_AVAILABLE,adaptive_system
# Hardcoded user configuration for position checking
USER_CONFIG = {
    "account_address": "0x8A391469043eB1E30F78f94D6f9B7E1196c0eFB1"
}

def get_user_positions_and_recent_activity(user_address):
    """Get user's active positions, open orders, and recent filled orders
    
    Returns:
        tuple: (positions_set, open_orders_set, recent_fills_set)
    """
    try:
        from hyperliquid.info import Info
        from hyperliquid.utils.constants import MAINNET_API_URL
        # Connect to API
        info = Info(MAINNET_API_URL, skip_ws=True)
        
        # Initialize tracking structures
        positions_set = set()
        open_orders_set = set()
        recent_fills_set = set()
        # Dictionary to track last trade profitability per asset
        # Format: {asset: (timestamp, was_profitable)}
        asset_last_trades = {}
        
        # Get user state for active positions
        user_state = info.user_state(user_address)
        if user_state:
            asset_positions = user_state.get("assetPositions", [])
            for position in asset_positions:
                pos_data = position.get('position', {})
                coin = pos_data.get('coin', '')
                size = float(pos_data.get('szi', 0))
                
                if coin and size != 0:  # Active position
                    positions_set.add(coin)
        
        # Get open orders
        open_orders = info.open_orders(user_address)
        if open_orders:
            for order in open_orders:
                coin = order.get('coin', '')
                if coin:  # Any open order (entry or exit)
                    open_orders_set.add(coin)
        
        # Get recent filled orders (looking back 6 hours to track unprofitable trades)
        six_hours_ago = int((datetime.now() - timedelta(hours=6)).timestamp() * 1000)
        user_fills = info.user_fills(user_address)
        
        if user_fills:
            # Sort fills by time (newest first) to easily find most recent per asset
            sorted_fills = sorted(user_fills, key=lambda x: int(x.get('time', 0)), reverse=True)
            processed_coins = set()
            
            for fill in sorted_fills:
                coin = fill.get('coin', '')
                timestamp = int(fill.get('time', 0))
                pnl = float(fill.get('closedPnl', 0))
                
                # Skip if this coin's most recent trade already processed
                if not coin or coin in processed_coins:
                    continue
                    
                # Mark as processed so we only check most recent trade
                processed_coins.add(coin)
                
                # Store information about last trade
                was_profitable = (pnl > 0)
                asset_last_trades[coin] = (timestamp, was_profitable)
                
                # Add to recent fills set if unprofitable and within cooldown period
                # or has any activity in last 10 minutes (to prevent trading during active price movement)
                ten_minutes_ago = int((datetime.now() - timedelta(minutes=10)).timestamp() * 1000)
                
                if (not was_profitable and timestamp >= six_hours_ago) or timestamp >= ten_minutes_ago:
                    recent_fills_set.add(coin)
        
        return positions_set, open_orders_set, recent_fills_set, asset_last_trades
    
    except Exception as e:
        print(f"Error fetching user data: {e}")
        return set(), set(), set(), {}

def get_assets_to_exclude():
    """Get the set of assets that should be excluded from recommendations"""
    try:
        user_address = USER_CONFIG["account_address"]
        positions_set, open_orders_set, recent_fills_set, asset_last_trades = get_user_positions_and_recent_activity(user_address)
        
        # Combine all assets that should be excluded
        excluded_assets = positions_set | open_orders_set | recent_fills_set
        
        # Collect cooldown detail information for logging purposes only
        # We no longer exclude assets based on cooldowns - we'll handle that with
        # confidence reduction in collect_ta_based_trades instead
        cooldown_details = []
        
        if ADAPTIVE_TRADING_AVAILABLE:
            # Check all assets for both long and short direction cooldowns (for logging only)
            assets_to_check = set()
            
            # Add all assets from recent fills
            for coin in asset_last_trades.keys():
                assets_to_check.add(coin)
                
            # Also add any assets that might be in the adaptive system but not in recent fills
            if hasattr(adaptive_system, 'performance_data') and 'trade_history' in adaptive_system.performance_data:
                for pair_key in adaptive_system.performance_data['trade_history'].keys():
                    if '_' in pair_key:  # Should be in format 'ASSET_direction'
                        asset = pair_key.split('_')[0]
                        assets_to_check.add(asset)
            
            # Check each asset for cooldowns in both directions (for logging only)
            for asset in assets_to_check:
                for direction in ['long', 'short']:
                    in_cooldown, reason = adaptive_system.get_cooldown_status(asset, direction)
                    if in_cooldown:
                        # Note: We no longer add to cooldown_assets
                        cooldown_details.append(f"{asset}-{direction}: {reason}")
        
        # We no longer exclude assets based on cooldowns
        # (removed line: excluded_assets |= cooldown_assets)
        
        # Print summary of exclusions (if any)
        if excluded_assets:
            print(f"\nFiltering out {len(excluded_assets)} assets with positions/orders/recent activity:")
            print(", ".join(sorted(excluded_assets)))
            
            # Provide more detailed breakdown
            if positions_set:
                print(f"  - Active positions: {', '.join(sorted(positions_set))}")
            if open_orders_set:
                print(f"  - Open orders: {', '.join(sorted(open_orders_set))}")
            if recent_fills_set:
                print(f"  - Recent activity: {', '.join(sorted(recent_fills_set))}")
                
                # Show additional details about cooldown reasons
                current_time_ms = int(datetime.now().timestamp() * 1000)
                unprofitable_details = []
                recent_details = []
                
                for coin in sorted(recent_fills_set):
                    if coin in asset_last_trades:
                        timestamp, was_profitable = asset_last_trades[coin]
                        hours_ago = (current_time_ms - timestamp) / (1000 * 60 * 60)
                        
                        if not was_profitable:
                            hours_remaining = max(0, 6 - hours_ago)
                            if hours_remaining > 0:
                                unprofitable_details.append(f"{coin} ({hours_ago:.1f}h ago, {hours_remaining:.1f}h remaining)")
                        else:
                            recent_details.append(f"{coin} (profitable but recent activity)")
                
                if unprofitable_details:
                    print(f"    Unprofitable trades: {', '.join(unprofitable_details)}")
                if recent_details:
                    print(f"    Very recent activity: {', '.join(recent_details)}")
            
            # Show adaptive cooldown details if any
            if cooldown_details:
                print(f"  - Adaptive cooldowns:")
                for detail in cooldown_details:
                    print(f"    {detail}")
        
        return excluded_assets
    except Exception as e:
        print(f"Error getting assets to exclude: {e}")
        return set()

# Reuse functions from enhanced_visualization.py for consistency

