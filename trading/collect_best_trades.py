#!/usr/bin/env python
"""
Collect Best Trades
------------------
Scans all analyzed assets, collects their best trade recommendations,
and outputs a consolidated list of top trades sorted by confidence.

This script can be run independently to test signal generation functionality
before integrating it into the main batch workflow.
"""

import os
import re
import sys
import json
import argparse
from datetime import datetime
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from trading.analysis_files import (get_data_directory,find_trade_signal_files,load_trade_signals_from_file,find_analysis_files,
    get_timestamp_from_filename,format_timestamp,load_enhanced_analysis,is_recent_file,get_sr_data_for_asset,get_sr_data,get_available_assets)
from trading.selection_config import (RISK_REWARD_CONFIG_AVAILABLE,risk_reward_config,TRADE_ADJUSTERS_AVAILABLE,apply_all_trade_adjustments)
from trading.position_exclusions import get_user_positions_and_recent_activity,get_assets_to_exclude
from trading.trade_extractors import extract_trades_from_file
from trading.trade_selection import collect_best_trades,collect_pure_liquidation_trades,collect_ta_based_trades,collect_btc_correlation_trades
from trading.sr_adjustments import apply_sr_price_adjustments
from trading.trade_presentation import format_trade_signal,print_trade_table,save_trade_signals,format_sim_trade_signal
from trading.trade_delivery import send_webhook
PROJECT_ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_newest_file_per_asset(files):
    """Returns only the newest file for each asset from a list of files"""
    if not files:
        return []
    
    # Group files by asset
    asset_files = {}
    for file_path in files:
        asset = os.path.basename(file_path).split('_enhanced_analysis_',1)[0]
        if asset not in asset_files:
            asset_files[asset] = []
        asset_files[asset].append(file_path)
    
    # Get newest file for each asset
    newest_files = []
    for asset, files in asset_files.items():
        # Sort by timestamp (newest first)
        sorted_files = sorted(files, key=get_timestamp_from_filename, reverse=True)
        if sorted_files:
            newest_files.append(sorted_files[0])
    
    return newest_files

def main():
    """Main function to run the trade collection process silently and display trades"""
    # Set default values without parsing command line
    args = {
        "num_trades": 10,
        "max_age": 24.0,
        "min_confidence": 0.2,
        "min_risk_reward": 1.37,  # Updated minimum risk/reward threshold
        "data_dir": "data/visualizations",
        "include_rationale": True,
        "min_sl_percent": 1.0     # Minimum stop loss distance as percentage
    }
    
    # Initialize fibonacci levels for all assets to ensure they're cached
    try:
        print("\n" + "=" * 80)
        print("INITIALIZING FIBONACCI LEVELS")
        print("This might take a moment for first run...")
        
        # Get list of available assets
        assets = get_available_assets(args["data_dir"])
        
        # Import fibonacci calculator
        from utils.fibonacci_levels import refresh_all_fibonacci_levels
        
        # Only refresh if we haven't done so within 24 hours
        refresh_all_fibonacci_levels(assets)
        
        print("Fibonacci levels updated")
        print("=" * 80)
    except Exception as e:
        print(f"Error initializing Fibonacci levels: {e}")
        print("Will calculate on-demand instead")
        print("=" * 80)
    
    # Print info about position filtering
    print("\n" + "=" * 80)
    print("POSITION FILTERING ACTIVE")
    print("Excluding assets with positions, open orders, or activity in last 3 hours")
    print("=" * 80)
    
    # Create sim_trades directory
    sim_trades_dir = os.path.join(PROJECT_ROOT, "data", "sim_trades")
    os.makedirs(sim_trades_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_output = os.path.join(sim_trades_dir, f"trade_signals_{timestamp}.json")
    
    # Temporarily allow debug output to help diagnose S/R data extraction issues
    # original_stdout = sys.stdout
    # sys.stdout = open(os.devnull, 'w')
    original_stdout = sys.stdout  # Just define it but don't redirect
    
    try:
        # Collect TA-based trades - apply adaptive adjustment and min confidence filtering
        ta_trades = collect_ta_based_trades(
            max_hours_old=args["max_age"],
            top_n=25,  # Get top 25 TA trades
            min_confidence=0.2,  # Apply minimum confidence to filter out cooldown trades
            min_risk_reward=0,  # No risk/reward filtering yet
            data_dir=args["data_dir"],
            include_rationale=args["include_rationale"],
            min_sl_percent=args["min_sl_percent"]
        )
        
        # Collect pure liquidation trades
        pure_liq_trades = collect_pure_liquidation_trades(
            max_hours_old=args["max_age"],
            top_n=10,  # Get top 10 pure liquidation trades
            min_confidence=0,  # No confidence filtering
            min_risk_reward=0,  # No risk/reward filtering
            data_dir=args["data_dir"],
            include_rationale=args["include_rationale"],
            min_sl_percent=args["min_sl_percent"]
        )
        
        # Collect BTC correlation trades
        btc_trades = collect_btc_correlation_trades(
            max_hours_old=args["max_age"],
            top_n=10,  # Always get top 10
            min_confidence=max(0.4, args["min_confidence"]),
            min_risk_reward=args["min_risk_reward"],
            data_dir=args["data_dir"],
            include_rationale=args["include_rationale"],
            min_sl_percent=args["min_sl_percent"]
        )
        
        # Create a list to hold all formatted trade signals (TA trades only)
        all_signals = []
        
        # Get risk/reward filter settings from configuration if available
        min_risk_reward_threshold = 1.37  # Default value
        max_risk_reward_threshold = 10.0  # Default max value
        risk_reward_filtering_enabled = True  # Default is enabled
        
        if RISK_REWARD_CONFIG_AVAILABLE:
            try:
                # Get settings from config
                settings = risk_reward_config.get_risk_reward_settings()
                min_risk_reward_threshold = settings.get("min_risk_reward", 1.37)
                max_risk_reward_threshold = settings.get("max_risk_reward", 10.0)
                risk_reward_filtering_enabled = settings.get("enabled", True)
            except Exception as e:
                print(f"Error getting risk/reward settings: {e}")
                # Use defaults if there's an error
        
        # Ensure risk_reward column exists
        if 'risk_reward' not in ta_trades.columns:
            print("Warning: risk_reward column is missing, calculating it from trade parameters...")
            # Calculate risk_reward if we have the necessary columns
            if all(col in ta_trades.columns for col in ['entry_price', 'target_price', 'stop_price']):
                ta_trades['risk_reward'] = ta_trades.apply(
                    lambda row: abs(row['target_price'] - row['entry_price']) / 
                                abs(row['entry_price'] - row['stop_price']) 
                                if abs(row['entry_price'] - row['stop_price']) > 0 else 1.5, 
                    axis=1
                )
            else:
                # Add default value if we can't calculate it
                print("Cannot calculate risk_reward - missing required columns")
                ta_trades['risk_reward'] = 1.5
        
        # Apply risk/reward filters
        if risk_reward_filtering_enabled:
            filtered_ta_trades = ta_trades[
                (ta_trades['risk_reward'] >= min_risk_reward_threshold) &
                (ta_trades['risk_reward'] <= max_risk_reward_threshold)
            ].copy()
        else:
            # If filtering is disabled, keep all trades
            filtered_ta_trades = ta_trades.copy()
        
        # Log how many trades were filtered out
        original_count = len(ta_trades)
        filtered_count = len(filtered_ta_trades)
        filtered_out = original_count - filtered_count
        
        # Apply trade parameter adjustments if available
        if TRADE_ADJUSTERS_AVAILABLE:
            try:
                # Apply all registered trade adjustments
                pre_adjustment_count = len(filtered_ta_trades)
                filtered_ta_trades = apply_all_trade_adjustments(filtered_ta_trades)
                post_adjustment_count = len(filtered_ta_trades)
                
                # Log adjustment results
                if pre_adjustment_count != post_adjustment_count:
                    print(f"Trade adjusters modified trade count from {pre_adjustment_count} to {post_adjustment_count}")
                else:
                    print(f"Trade adjusters applied to {pre_adjustment_count} trades with parameters modified")
            except Exception as e:
                print(f"Error applying trade adjustments: {e}")
                # Continue with unadjusted trades if there's an error
        
        # Add TA-based trades - use direct DataFrame access instead of iterrows() to get adjusted values
        for idx in range(len(filtered_ta_trades)):
            row = filtered_ta_trades.iloc[idx]
            signal = format_sim_trade_signal(row, "TA-Based")
            all_signals.append(signal)
        
        # Write to JSON file
        with open(json_output, 'w') as f:
            json.dump(all_signals, f, indent=2)
    
    finally:
        # We're not redirecting stdout anymore, so nothing to restore
        # if sys.stdout != original_stdout:
        #     sys.stdout.close()
        #     sys.stdout = original_stdout
        pass
    
    # Display the TA-based trades
    print("\n" + "=" * 80)
    if risk_reward_filtering_enabled:
        print(f"TOP 25 TA-BASED TRADE RECOMMENDATIONS (R/R {min_risk_reward_threshold:.2f} - {max_risk_reward_threshold:.2f})")
    else:
        print("TOP 25 TA-BASED TRADE RECOMMENDATIONS (R/R FILTERING DISABLED)")
    print("=" * 80)
    
    if filtered_count > 0:
        if risk_reward_filtering_enabled:
            print(f"Risk/Reward Filter: MIN={min_risk_reward_threshold:.2f}, MAX={max_risk_reward_threshold:.2f}, ENABLED=Yes")
            print(f"Filtered out {filtered_out} trades based on risk/reward range")
        else:
            print("Risk/Reward Filter: DISABLED (showing all trades)")
        print_trade_table(filtered_ta_trades)
    else:
        print(f"No qualifying TA-based trades found with R/R >= {min_risk_reward_threshold}")
    
    # Display the pure liquidation trades
    print("\n" + "=" * 80)
    print("TOP 10 PURE LIQUIDATION RECOMMENDATIONS")
    print("=" * 80)
    if not pure_liq_trades.empty:
        print_trade_table(pure_liq_trades)
    else:
        print("No qualifying pure liquidation trades found")
    
    print("\n" + "=" * 80)
    print("TOP 10 BTC CORRELATION RECOMMENDATIONS")
    print("=" * 80)
    if not btc_trades.empty:
        print_trade_table(btc_trades)
    else:
        print("No qualifying BTC correlation trades found")
        
    # Display the JSON file path at the end
    print("\n" + "=" * 80)
    print(f"JSON file created: {json_output}")
    print("=" * 80)

if __name__ == "__main__":
    # Create data directory if it doesn't exist
    # Create both a relative data directory and a PROJECT_ROOT-based one
    os.makedirs("data", exist_ok=True)
    os.makedirs(os.path.join(PROJECT_ROOT, "data"), exist_ok=True)
    os.makedirs(os.path.join(PROJECT_ROOT, "data", "visualizations"), exist_ok=True)
    
    try:
        main()
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()

