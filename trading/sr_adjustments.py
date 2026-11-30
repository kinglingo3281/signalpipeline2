"""Support/resistance-based adjustments to selected candidates."""
import os
import re
import json
import time
import math
import pandas as pd
from datetime import datetime,timedelta
from collections import defaultdict
from trading.analysis_files import (get_data_directory,find_trade_signal_files,load_trade_signals_from_file,find_analysis_files,
    get_timestamp_from_filename,format_timestamp,load_enhanced_analysis,is_recent_file,get_sr_data_for_asset,get_sr_data,get_available_assets)
def apply_sr_price_adjustments(trades_df):
    """Adjust trade prices based on nearest support/resistance or fibonacci levels"""
    # Skip if empty
    if trades_df.empty:
        return trades_df
        
    # Load S/R config settings
    try:
        from support_resistance_config import SupportResistanceConfig
        sr_config = SupportResistanceConfig()
        settings = sr_config.get_support_resistance_settings()
        fibonacci_settings = sr_config.get_fibonacci_settings()
        
        # Skip if disabled
        if not settings.get("enabled", False):
            return trades_df
            
        # Get adjustment percentages
        support_adj_pct = settings.get("support_adjustment_percent", 1.0) / 100
        resistance_adj_pct = settings.get("resistance_adjustment_percent", 2.5) / 100
        tp_widening_pct = settings.get("tp_widening_percent", 1.0) / 100
        proximity_threshold = settings.get("proximity_threshold_percent", 1.0) / 100
        use_fibonacci = fibonacci_settings.get("use_fibonacci", True)
    except Exception as e:
        print(f"Error loading support/resistance config: {e} - skipping adjustments")
        return trades_df
    
    # Process each trade
    adjusted_count = 0
    
    # Create a cache for fibonacci data to avoid recalculating for each trade
    fibonacci_cache = {}
    
    # Check if we should skip Fibonacci refreshing based on last refresh time
    fib_refresh_needed = True
    fib_timestamp_file = os.path.join("data", "fibonacci_cache", "last_refresh.txt")
    
    print("\n*** FIBONACCI REFRESH DEBUG ***")
    print(f"Checking timestamp file: {fib_timestamp_file}")
    
    if os.path.exists(fib_timestamp_file):
        print(f"Timestamp file exists: {fib_timestamp_file}")
        try:
            with open(fib_timestamp_file, 'r') as f:
                timestamp_content = f.read().strip()
                print(f"Timestamp content: {timestamp_content}")
                last_refresh = datetime.fromisoformat(timestamp_content)
                hours_since_refresh = (datetime.now() - last_refresh).total_seconds() / 3600
                
                print(f"Hours since last refresh: {hours_since_refresh:.1f}")
                # Only refresh once every 24 hours
                if hours_since_refresh < 24:
                    fib_refresh_needed = False
                    print(f">>> DECISION: Skipping Fibonacci refresh (last refresh: {hours_since_refresh:.1f} hours ago)")
                else:
                    print(f">>> DECISION: Refresh needed (last refresh: {hours_since_refresh:.1f} hours ago)")
        except Exception as e:
            print(f"Error reading Fibonacci timestamp file: {e}")
    else:
        print(f"Timestamp file does not exist, will create it")
    
    # If refresh is needed, update the timestamp file
    if fib_refresh_needed:
        try:
            os.makedirs(os.path.dirname(fib_timestamp_file), exist_ok=True)
            with open(fib_timestamp_file, 'w') as f:
                now = datetime.now().isoformat()
                f.write(now)
                print(f"Updated timestamp file with: {now}")
            print("INITIALIZING FIBONACCI LEVELS\nThis might take a moment for first run...")
        except Exception as e:
            print(f"Error writing Fibonacci timestamp file: {e}")
    
    print(f"Final fib_refresh_needed value: {fib_refresh_needed}")
    print("*** END FIBONACCI REFRESH DEBUG ***\n")
    
    for idx, row in trades_df.iterrows():
        asset = row["asset"]
        direction = row["direction"].upper()
        entry_price = float(row["entry_price"])
        tp_price = float(row["target_price"])
        sl_price = float(row["stop_price"])
        
        # Store original values
        trades_df.at[idx, "orig_entry_price"] = entry_price
        trades_df.at[idx, "orig_target_price"] = tp_price
        trades_df.at[idx, "orig_stop_price"] = sl_price
        
        # First check for Fibonacci levels if enabled
        if use_fibonacci:
            # Get fibonacci levels for this asset
            if asset not in fibonacci_cache:
                try:
                    from fibonacci_levels import get_fibonacci_levels
                    
                    # Only force refresh if global refresh is needed
                    print(f"Getting Fibonacci levels for {asset}, force_refresh={fib_refresh_needed}")
                    fibonacci_cache[asset] = get_fibonacci_levels(asset, force_refresh=fib_refresh_needed)
                except Exception as e:
                    print(f"Error fetching fibonacci levels for {asset}: {e}")
                    fibonacci_cache[asset] = None
            
            fibonacci_data = fibonacci_cache[asset]
            
            # Check if we have valid fibonacci data
            if fibonacci_data and "levels" in fibonacci_data and fibonacci_data["levels"]:
                levels = fibonacci_data["levels"]
                trend = fibonacci_data["trend"]
                
                # Find closest fibonacci level (within proximity threshold)
                closest_level = None
                closest_distance_pct = float('inf')
                closest_level_price = 0
                
                for level_key, level_price in levels.items():
                    level_price = float(level_price)
                    distance_pct = abs(level_price - entry_price) / entry_price
                    
                    if distance_pct < proximity_threshold and distance_pct < closest_distance_pct:
                        closest_level = level_key
                        closest_distance_pct = distance_pct
                        closest_level_price = level_price
                
                # Apply adjustments based on closest level, direction, and trend
                if closest_level:
                    level_value = float(closest_level)  # 0.236, 0.382, etc.
                    
                    # Determine if the level is support or resistance based on trend and direction
                    if direction == "LONG":
                        # For long trades:
                        if trend == "uptrend":
                            # In uptrend, lower levels are support, higher are resistance
                            is_support = level_value <= 0.382  # 0.236 and 0.382 act as support in uptrend
                        else:  # downtrend
                            # In downtrend, higher levels are resistance, lower are support
                            is_support = level_value <= 0.236  # Only 0.236 acts as support in downtrend
                    else:  # SHORT
                        # For short trades:
                        if trend == "uptrend":
                            # In uptrend, higher levels are resistance
                            is_support = level_value <= 0.236  # Only 0.236 acts as support in uptrend
                        else:  # downtrend
                            # In downtrend, lower levels are support, higher are resistance
                            is_support = level_value <= 0.382  # 0.236 and 0.382 act as support in downtrend
                    
                    # Calculate new entry price based on fibonacci level
                    if direction == "LONG":
                        if is_support:
                            # Level is support, adjust entry up slightly for better entry near support
                            new_entry = closest_level_price * (1 + support_adj_pct)
                            # Don't move entry up above current entry
                            new_entry = min(new_entry, entry_price)
                        else:
                            # Level is resistance, adjust entry down away from resistance
                            new_entry = closest_level_price * (1 - resistance_adj_pct)
                            # Don't move entry above the level price
                            new_entry = min(new_entry, closest_level_price)
                    else:  # SHORT
                        if is_support:
                            # Level is support, adjust entry up away from support
                            new_entry = closest_level_price * (1 + support_adj_pct) 
                            # Don't move entry below the level price
                            new_entry = max(new_entry, closest_level_price)
                        else:
                            # Level is resistance, adjust entry down slightly for better entry near resistance
                            new_entry = closest_level_price * (1 - resistance_adj_pct)
                            # Don't move entry down below current entry
                            new_entry = max(new_entry, entry_price)
                    
                    # Calculate relative TP move
                    if direction == "LONG":
                        tp_distance_pct = (tp_price - entry_price) / entry_price
                        new_tp = new_entry * (1 + tp_distance_pct * (1 + tp_widening_pct))
                    else:  # SHORT
                        tp_distance_pct = (entry_price - tp_price) / entry_price
                        new_tp = new_entry * (1 - tp_distance_pct * (1 + tp_widening_pct))
                    
                    # Update values
                    trades_df.at[idx, "entry_price"] = new_entry
                    trades_df.at[idx, "target_price"] = new_tp
                    # Keep stop loss the same
                    
                    # Record adjustment details
                    trades_df.at[idx, "sr_adjusted"] = True
                    trades_df.at[idx, "key_level_type"] = f"fib_{closest_level}"
                    trades_df.at[idx, "key_level_price"] = closest_level_price
                    trades_df.at[idx, "key_level_proximity"] = closest_distance_pct * 100
                    trades_df.at[idx, "fibonacci_level"] = closest_level
                    trades_df.at[idx, "fibonacci_trend"] = trend
                    trades_df.at[idx, "fibonacci_is_support"] = is_support
                    adjusted_count += 1
                    continue  # Skip traditional S/R if Fibonacci adjustment was applied
                
        # Fall back to traditional support/resistance if fibonacci not enabled or no levels found
        # Get support/resistance levels already in the row or get fresh ones
        support_levels = row.get("support_levels", [])
        resistance_levels = row.get("resistance_levels", [])
        
        # If levels aren't in row, get them directly
        if not support_levels or not resistance_levels:
            support_levels, resistance_levels = get_sr_data_for_asset(asset)
        
        # Convert to float if needed
        support_levels = [float(s) for s in support_levels if isinstance(s, (int, float, str)) and str(s).replace('.', '', 1).isdigit()]
        resistance_levels = [float(r) for r in resistance_levels if isinstance(r, (int, float, str)) and str(r).replace('.', '', 1).isdigit()]
        
        # Apply adjustments based on direction
        if direction == "LONG":
            # Find nearest support below entry price
            valid_supports = [s for s in support_levels if s < entry_price]
            if valid_supports:
                nearest_support = max(valid_supports)
                # Set entry to support + adjustment
                new_entry = nearest_support * (1 + support_adj_pct)
                
                # Calculate relative TP move
                tp_distance_pct = (tp_price - entry_price) / entry_price
                new_tp = new_entry * (1 + tp_distance_pct * (1 + tp_widening_pct))
                
                # Update values
                trades_df.at[idx, "entry_price"] = new_entry
                trades_df.at[idx, "target_price"] = new_tp
                # Keep stop loss the same
                
                # Record adjustment details
                trades_df.at[idx, "sr_adjusted"] = True
                trades_df.at[idx, "key_level_type"] = "support"
                trades_df.at[idx, "key_level_price"] = nearest_support
                trades_df.at[idx, "key_level_proximity"] = (entry_price - nearest_support) / entry_price * 100
                adjusted_count += 1
        
        elif direction == "SHORT":
            # Find nearest resistance above entry price
            valid_resistances = [r for r in resistance_levels if r > entry_price]
            if valid_resistances:
                nearest_resistance = min(valid_resistances)
                # Set entry to resistance - adjustment
                new_entry = nearest_resistance * (1 - resistance_adj_pct)
                
                # Calculate relative TP move
                tp_distance_pct = (entry_price - tp_price) / entry_price
                new_tp = new_entry * (1 - tp_distance_pct * (1 + tp_widening_pct))
                
                # Update values
                trades_df.at[idx, "entry_price"] = new_entry
                trades_df.at[idx, "target_price"] = new_tp
                # Keep stop loss the same
                
                # Record adjustment details
                trades_df.at[idx, "sr_adjusted"] = True
                trades_df.at[idx, "key_level_type"] = "resistance"
                trades_df.at[idx, "key_level_price"] = nearest_resistance
                trades_df.at[idx, "key_level_proximity"] = (nearest_resistance - entry_price) / entry_price * 100
                adjusted_count += 1
    
    # Recalculate risk/reward with new prices
    for idx, row in trades_df.iterrows():
        if "sr_adjusted" in row and row["sr_adjusted"]:
            # Recalculate risk/reward
            entry = float(row["entry_price"])
            tp = float(row["target_price"])
            sl = float(row["stop_price"])
            
            if row["direction"] == "LONG":
                profit_pct = ((tp / entry) - 1) * 100
                risk_pct = ((entry / sl) - 1) * 100 if sl > 0 else 0
            else:  # SHORT
                profit_pct = ((entry / tp) - 1) * 100 if tp > 0 else 0
                risk_pct = ((sl / entry) - 1) * 100 if sl > 0 and entry > 0 else 0
            
            # Update values
            if risk_pct > 0:
                trades_df.at[idx, "risk_reward"] = profit_pct / risk_pct
            trades_df.at[idx, "profit_potential"] = profit_pct
    
    return trades_df

