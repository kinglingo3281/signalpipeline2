"""Console tables and serialized trade presentation."""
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
import locale
def format_trade_signal(trade):
    """Format a trade recommendation in the requested signal format"""
    # Extract trade details using direct dictionary access for core fields
    # as the original system expected
    asset = trade["asset"]
    direction = trade["direction"].lower()
    entry_price = trade["entry_price"]
    current_price = trade["current_price"]
    target_price = trade["target_price"]
    stop_price = trade["stop_price"]
    
    # Calculate percentages
    if direction == "long":
        sl_percent = abs((entry_price - stop_price) / entry_price * 100)
        tp_percent = abs((target_price - entry_price) / entry_price * 100)
    else:  # short
        sl_percent = abs((stop_price - entry_price) / entry_price * 100)
        tp_percent = abs((entry_price - target_price) / entry_price * 100)
    
    # Calculate position size based on $1000 example balance with 5x leverage
    # This uses approximately 20% of available balance per trade
    position_size = round(200 / entry_price, 2)  # $200 value (20% of $1000)
    
    # Format prices based on magnitude
    def format_price_clean(price):
        if price >= 1000:
            return f"{price:.0f}"
        elif price >= 100:
            return f"{price:.1f}"
        elif price >= 10:
            return f"{price:.2f}"
        elif price >= 1:
            return f"{price:.3f}"
        elif price >= 0.1:
            return f"{price:.4f}"
        elif price >= 0.01:
            return f"{price:.5f}"
        elif price >= 0.001:
            return f"{price:.6f}"
        else:
            return f"{price:.8f}"
    
    # Start with the basic trade signal
    signal = f"""{direction.upper()} {asset}/USDT
- Entry: {format_price_clean(entry_price)}
- SL: {format_price_clean(stop_price)} {sl_percent:.2f}%
- TP: {format_price_clean(target_price)} {tp_percent:.2f}%
+ Price when signal is generated: {format_price_clean(current_price)}"""
    
    # Add time estimates if available - use safer .get() method for optional fields
    if "tp_range" in trade and trade["tp_range"]:
        signal += f"\n+ Estimated time to TP: {trade['tp_range']}"
    if "sl_range" in trade and trade["sl_range"]:
        signal += f"\n+ Estimated time to SL: {trade['sl_range']}"
    
    # Add PVP command and example balance
    signal += f"\n\nPVP:\n/limit {direction.lower()} {asset} 5x {format_price_clean(entry_price)} {position_size}\nExample Balance: 1000.00\n⚠️ ORDER EXPIRY: CANCEL IF UNFILLED WITHIN 6 HOURS ⚠️"
    
    return signal

def print_trade_table(trades, max_age_hours=None, sort_by="confidence"):
    """Print a formatted table of trade signals"""
    if trades.empty:
        print("No trade signals available")
        return

    # Create a copy to avoid modifying the original
    display_df = trades.copy()
    
    # Initialize S/R cache for all assets in this table to avoid redundant lookups
    sr_cache = {}
    for idx, row in display_df.iterrows():
        asset = row['asset']
        if asset not in sr_cache:
            support_levels, resistance_levels = get_sr_data_for_asset(asset)
            sr_cache[asset] = {
                'support': support_levels,
                'resistance': resistance_levels
            }
            
    # Add S/R adjustment indicator to direction column if applicable
    for idx, row in display_df.iterrows():
        if row.get("sr_adjusted", False):
            key_level_type = row.get("key_level_type", "")
            level_price = row.get("key_level_price", 0)
            level_indicator = f"S:{level_price:.2f}" if key_level_type == "support" else f"R:{level_price:.2f}"
            display_df.at[idx, "direction"] = f"{row['direction']} ({level_indicator})"
        
    # Check for original price columns
    orig_cols = ['orig_entry_price', 'orig_target_price', 'orig_stop_price']
    
    # Round numeric columns
    def format_price(price):
        """Format price with appropriate decimal places"""
        # Handle NaN, None, and invalid values
        if price is None or (isinstance(price, float) and (math.isnan(price) or math.isinf(price))):
            return "N/A"
            
        try:
            price_float = float(price)
            if price_float < 0.1:
                return f"{price_float:.6f}"
            elif price_float < 1:
                return f"{price_float:.4f}"
            elif price_float < 100:
                return f"{price_float:.2f}"
            else:
                return f"{int(price_float)}"
        except (ValueError, TypeError):
            return "N/A"
    
    # Check if this is a BTC correlation table
    is_btc_table = 'btc_correlation' in display_df.columns
    
    # Check if we have adaptive confidence adjustments
    has_adaptive = 'original_confidence' in display_df.columns
    
    # Print header with adjustments and original values
    print("\n" + "=" * 230)
    if is_btc_table and has_adaptive:
        print(f"{'Asset':<6} {'Side':<6} {'Entry':<10} {'TP':<10} {'SL':<10} {'R/R':<6} {'Conf':<6} {'Adj':<6} {'Mult':<6} {'Source':<8} {'BTC Corr':<8} {'Time to TP':<17} {'Time to SL':<17} {'Date':<19} | {'Adjustment Details':<80}")
    elif is_btc_table:
        print(f"{'Asset':<6} {'Side':<6} {'Entry':<10} {'TP':<10} {'SL':<10} {'R/R':<6} {'Conf':<6} {'Source':<8} {'BTC Corr':<8} {'Est Time':<10} {'Date':<16} {'Adjustment Details':<80}")
    elif has_adaptive:
        print(f"{'Asset':<6} {'Side':<6} {'Entry':<10} {'TP':<10} {'SL':<10} {'R/R':<6} {'Conf':<6} {'Adj':<6} {'Mult':<6} {'Source':<8} {'Est Time':<10} {'Date':<16} {'Adjustment Details':<80}")
    else:
        print(f"{'Asset':<6} {'Side':<6} {'Entry':<10} {'TP':<10} {'SL':<10} {'R/R':<6} {'Conf':<6} {'Source':<8} {'Est Time':<10} {'Date':<16} {'Adjustment Details':<80}")
    print("-" * 160)
    
    # Print rows
    for _, row in display_df.iterrows():
        asset = row['asset']
        direction = row['direction'].upper()[:4]  # LONG or SHOR
        entry = format_price(row['entry_price'])
        tp = format_price(row['target_price'])
        sl = format_price(row['stop_price'])
        rr = f"{row['risk_reward']:.2f}"
        conf = f"{row['confidence']:.2f}"
        source = row['source'][:7]
        date = row.get('formatted_time', '---')
        
        # Get support/resistance data for this asset if not already in cache
        if asset not in sr_cache:
            # Get S/R data directly from file
            support_levels, resistance_levels = get_sr_data_for_asset(asset)
            sr_cache[asset] = {
                'support': support_levels,
                'resistance': resistance_levels
            }
            # S/R data loaded successfully for this asset
        # Handle tuple format if present (returned by format_timestamp)
        if isinstance(date, tuple) and len(date) > 0:
            date = date[0]
        if isinstance(date, str) and len(date) > 16:
            date = date[:16]
        
        # Format time estimates
        tp_time = row.get('tp_hours', 0)
        sl_time = row.get('sl_hours', 0)
        duration_conf = row.get('duration_confidence', 0)
        
        # Create a concise time estimate string
        est_time = "N/A"
        if tp_time > 0:
            conf_str = f" ({int(duration_conf*100)}%)" if duration_conf > 0 else ""
            est_time = f"{tp_time:.1f}h{conf_str}"
        
        # Get range strings if available
        tp_range = row.get('tp_range', '')
        if tp_range:
            est_time = tp_range
        
        # Format with colors (using ANSI escape codes)
        direction_color = "\033[32m" if direction == "LONG" else "\033[31m"  # Green for long, red for short
        reset_color = "\033[0m"
        
        # Get adaptive trading info if available
        orig_conf = ""
        mult = ""
        if 'original_confidence' in row:
            orig_conf = f"{row.get('original_confidence', 0):.2f}"
            mult_val = row.get('confidence_multiplier', 1.0)
            mult = f"{mult_val:.2f}"
            
            # Change color if in cooldown
            if 'cooldown_reason' in row:
                conf = f"\033[33m{conf}\033[0m"  # Yellow for cooldown
        
        # Use stored original price values if available, otherwise
        # Get original prices if available (from S/R adjustments)
        orig_entry_price = row.get('orig_entry_price', row['entry_price'])
        orig_tp_price = row.get('orig_target_price', row['target_price'])
        orig_sl_price = row.get('orig_stop_price', row['stop_price'])
        
        # Create a detailed adjustment summary string with original prices
        epsilon = 0.0000001
        
        # Format for original values and adjustments
        entry_adj = ""
        tp_adj = ""
        sl_adj = ""
        
        # Format original entry and adjustment
        entry_pct = 0
        entry_dir = ""
        if abs(orig_entry_price - row['entry_price']) > epsilon:
            entry_pct = abs((row['entry_price'] / orig_entry_price - 1) * 100)
            entry_dir = "+" if row['entry_price'] > orig_entry_price else "-"
            entry_adj = f"ADJ: {entry_dir}{entry_pct:.1f}%"
        
        # Format original TP and adjustment
        tp_pct = 0
        tp_dir = ""
        if abs(orig_tp_price - row['target_price']) > epsilon:
            tp_pct = abs((row['target_price'] / orig_tp_price - 1) * 100)
            tp_dir = "+" if row['target_price'] > orig_tp_price else "-"
            tp_adj = f"ADJ: {tp_dir}{tp_pct:.1f}%"
        
        # Format original SL and adjustment
        sl_pct = 0
        sl_dir = ""
        if abs(orig_sl_price - row['stop_price']) > epsilon:
            sl_pct = abs((row['stop_price'] / orig_sl_price - 1) * 100)
            sl_dir = "+" if row['stop_price'] > orig_sl_price else "-"
            sl_adj = f"ADJ: {sl_dir}{sl_pct:.1f}%"
        
        # Get key level information if available
        key_level_type = row.get('key_level_type', 'none')
        key_level_price = row.get('key_level_price', 0)
        key_level_proximity = row.get('key_level_proximity', 0)
        
        # Get market bias information
        market_bias = row.get('market_bias', 'neutral')
        bias_strength = row.get('market_bias_strength', 0)
        
        # Get support/resistance levels from cache
        cached_sr = sr_cache.get(asset, {'support': [], 'resistance': []})
        support_levels = cached_sr['support']
        resistance_levels = cached_sr['resistance']
        
        # Create level information string
        level_info = ""
        
        # Always show support/resistance levels from cache when available
        if support_levels or resistance_levels:
            # Format support levels (up to 3)
            sup_str = ", ".join([f"{s:.2f}" for s in support_levels[:3]]) if support_levels else "none"
            # Format resistance levels (up to 3)
            res_str = ", ".join([f"{r:.2f}" for r in resistance_levels[:3]]) if resistance_levels else "none"
            level_info = f"Sup: {sup_str} | Res: {res_str} | "
        
        
        # Add adjustment info if this trade was adjusted
        if row.get("sr_adjusted", False):
            # Ensure level_type is a string before calling capitalize()
            level_type_raw = row.get("key_level_type", "")
            if isinstance(level_type_raw, (int, float)):
                level_type = str(level_type_raw)
            else:
                level_type = level_type_raw.capitalize() if level_type_raw else ""
            level_price = row.get("key_level_price", 0)
            proximity = row.get("key_level_proximity", 0)
            
            # Add colored adjustment indicator
            level_color = "\033[32m" if level_type.lower() == "support" else "\033[31m"  # Green for support, red for resistance
            level_info += f"{level_color}Adjusted to {level_type}\033[0m at {format_price(level_price)} | "
            
            # Add percentage of adjustment
            if orig_entry_price != row['entry_price']:
                entry_adjust_pct = abs((row['entry_price'] / orig_entry_price - 1) * 100)
                level_info += f"Entry adj: {entry_adjust_pct:.2f}% | "
        else:
            level_info = f"S/R: None | "
        
        # Add market bias info if available
        if market_bias != 'neutral' and bias_strength > 0:
            bias_display = market_bias.capitalize()
            level_info += f"Bias: {bias_display} ({bias_strength:.2f}) | "
        
        # Create the complete adjustment summary
        adj_summary = level_info
        adj_summary += f"Entry: {orig_entry_price:.4f} {entry_adj if entry_adj else '(no adj)'} | "
        adj_summary += f"SL: {orig_sl_price:.4f} {sl_adj if sl_adj else '(no adj)'} | "
        adj_summary += f"TP: {orig_tp_price:.4f} {tp_adj if tp_adj else '(no adj)'}"
        
        # If truly no adjustments were made and no key levels
        if not entry_adj and not tp_adj and not sl_adj and not level_info:
            adj_summary = "No adjustments made to original values"
        
        # Get BTC correlation if available
        btc_corr = f"{row.get('btc_correlation', 0):.2f}" if 'btc_correlation' in row else ""
        
        # Print the row with appropriate columns in the new format
        if is_btc_table and has_adaptive:
            print(f"{asset:<6} {direction_color}{direction:<6}{reset_color} {entry:<10} {tp:<10} {sl:<10} {rr:<6} {conf:<6} {orig_conf:<6} {mult:<6} {source:<8} {btc_corr:<8} {est_time:<17} {date:<19} {adj_summary:<80}")
        elif is_btc_table:
            print(f"{asset:<6} {direction_color}{direction:<6}{reset_color} {entry:<10} {tp:<10} {sl:<10} {rr:<6} {conf:<6} {source:<8} {btc_corr:<8} {est_time:<10} {date:<16} {adj_summary:<80}")
        elif has_adaptive:
            print(f"{asset:<6} {direction_color}{direction:<6}{reset_color} {entry:<10} {tp:<10} {sl:<10} {rr:<6} {conf:<6} {orig_conf:<6} {mult:<6} {source:<8} {est_time:<10} {date:<16} {adj_summary:<80}")
        else:
            print(f"{asset:<6} {direction_color}{direction:<6}{reset_color} {entry:<10} {tp:<10} {sl:<10} {rr:<6} {conf:<6} {source:<8} {est_time:<10} {date:<16} {adj_summary:<80}")
    
    print("=" * 160)
    
    # If rationales are included, print them below the table
    if 'rationale' in display_df.columns and any(display_df['rationale']):
        print("\nDetailed Trade Rationales:")
        print("-" * 110)
        for i, (_, row) in enumerate(display_df.iterrows()):
            if row.get('rationale'):
                # Add BTC correlation info to rationale if available
                btc_info = ""
                if 'btc_correlation' in row and row['btc_correlation'] > 0:
                    btc_info = f" [BTC Correlation: {row['btc_correlation']:.2f}, Beta: {row.get('beta', 0):.2f}]"
                
                print(f"[{i+1}] {row['asset']} {row['direction'].upper()}{btc_info}: {row['rationale']}")
        print("-" * 110)
def save_trade_signals(trades_df, output_file):
    """Save trade signals to a text file"""
    if trades_df.empty:
        print("No trades to save")
        return False
    
    try:
        with open(output_file, 'w') as f:
            # Convert DataFrame rows to dictionaries
            trade_dicts = trades_df.to_dict('records')
            
            # Write each trade signal
            for i, trade in enumerate(trade_dicts, 1):
                f.write(f"SIGNAL #{i}:\n")
                f.write("=" * 30 + "\n")
                f.write(format_trade_signal(trade) + "\n")
                f.write("=" * 30 + "\n\n")
        
        print(f"Trade signals saved to {output_file}")
        return True
    except Exception as e:
        print(f"Error saving trade signals: {e}")
        return False


def format_sim_trade_signal(trade, signal_type):
    """Format a trade signal in the sim_trades format"""
    # Extract data from the trade dictionary - use direct dictionary access for core fields
    # and .get() for optional fields, matching the original code style
    asset = trade["asset"]
    direction = trade["direction"].lower()
    entry_price = float(trade["entry_price"])  # Ensure float for calculations
    target_price = float(trade["target_price"])
    stop_price = float(trade["stop_price"])
    current_price = float(trade.get("current_price", entry_price))  # Default to entry price if not available
    
    # Get optional fields with fallbacks
    risk_reward = float(trade.get("risk_reward", 1.0))
    confidence = float(trade.get("confidence", 0.5)) * 100  # Convert to percentage
    
    # Standard trade type is T2 Scalping, could be customized later
    trade_type = "T2 Scalping"
    
    # Calculate SL and TP percentages (distance from entry price)
    if direction == "long":
        sl_pct = ((stop_price - entry_price) / entry_price) * 100
        tp_pct = ((target_price - entry_price) / entry_price) * 100
    else:  # short
        sl_pct = ((entry_price - stop_price) / entry_price) * -100  # Negative for shorts
        tp_pct = ((entry_price - target_price) / entry_price) * 100
    
    # Format the title
    title = f"{direction.capitalize()} {trade_type}_{asset}/USDT"
    
    # Format the entry, SL, TP with percentages
    entry_str = f"- Entry: {entry_price:.4f}"
    sl_str = f"- SL: {stop_price:.4f} {abs(sl_pct):.2f}%"
    tp_str = f"- TP: {target_price:.4f} {abs(tp_pct):.2f}%"
    
    # Add current price and signal type
    current_price_str = f"+ Price when signal is generated: {current_price:.4f}"
    signal_type_str = f"+ Signal Type: {signal_type}"
    
    # Add time estimates - always include them with proper fallbacks
    time_estimates = {}
    
    # Get duration confidence if available
    duration_conf = trade.get("duration_confidence", 0.5) 
    conf_str = f" ({int(duration_conf*100)}% confidence)" if duration_conf > 0 else ""
    
    # Check for tp_range first (formatted string)
    if "tp_range" in trade and trade["tp_range"]:
        time_estimates["tp_time"] = f"+ Time to TP: {trade['tp_range']}{conf_str}"
    # Fall back to tp_hours (numeric value) if available
    elif "tp_hours" in trade and trade["tp_hours"]:
        time_estimates["tp_time"] = f"+ Time to TP: ~{trade['tp_hours']:.1f} hours{conf_str}"
    # Always include some estimate
    else:
        time_estimates["tp_time"] = "+ Time to TP: 12-36 hours (estimate)"
    
    # Same for stop loss time estimates
    if "sl_range" in trade and trade["sl_range"]:
        time_estimates["sl_time"] = f"+ Time to SL: {trade['sl_range']}{conf_str}"
    elif "sl_hours" in trade and trade["sl_hours"]:
        time_estimates["sl_time"] = f"+ Time to SL: ~{trade['sl_hours']:.1f} hours{conf_str}"
    else:
        time_estimates["sl_time"] = "+ Time to SL: 6-18 hours (estimate)"
    
    # Add confidence score 
    confidence_str = f"+ Confidence: {confidence:.1f}%"
    
    # Add BTC correlation if available
    btc_corr_str = ""
    if "btc_correlation" in trade and trade["btc_correlation"] > 0:
        btc_correlation = float(trade["btc_correlation"])
        btc_corr_str = f"+ BTC Correlation: {btc_correlation:.2f}"
    
    # Combine into formatted signal
    formatted_signal = {
        "title": title,
        "entry": entry_str,
        "sl": sl_str,
        "tp": tp_str,
        "current_price": current_price_str,
        "signal_type": signal_type_str,
        "confidence": confidence_str,
        "btc_correlation": btc_corr_str if btc_corr_str else None,
        "raw_data": {
            "asset": asset,
            "direction": direction,
            "entry_price": entry_price,
            "target_price": target_price,
            "stop_price": stop_price,
            "current_price": current_price,
            "signal_type": signal_type,
            "tp_hours": trade.get("tp_hours", 0),
            "sl_hours": trade.get("sl_hours", 0),
            "tp_range": trade.get("tp_range", ""),
            "sl_range": trade.get("sl_range", ""),
            "duration_confidence": trade.get("duration_confidence", 0.5)
        }
    }
    
    # Add time estimates if available
    if time_estimates:
        for key, value in time_estimates.items():
            formatted_signal[key] = value
    
    # Remove None values
    formatted_signal = {k: v for k, v in formatted_signal.items() if v is not None}
    
    return formatted_signal

