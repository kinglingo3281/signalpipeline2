"""Trade selection policies, independent of CLI presentation and delivery."""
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
from trading.selection_config import (ADAPTIVE_TRADING_AVAILABLE,adjust_confidence,adaptive_system,
    TRADE_ADJUSTERS_AVAILABLE,apply_all_trade_adjustments,VOLATILITY_REGIME_AVAILABLE,get_confidence_threshold,extract_trend_strength)
from trading.trade_extractors import extract_trades_from_file
from trading.sr_adjustments import apply_sr_price_adjustments
from trading.position_exclusions import get_assets_to_exclude

def collect_best_trades(max_hours_old=5, top_n=25, min_confidence=0.5, min_risk_reward=1.0,
                         data_dir="data/visualizations", output_file=None, include_rationale=True):
    # Use data directory with fallback paths
    actual_dir = get_data_directory(data_dir)
    """
    Collect the best trades from all assets with recent analysis files
    
    Args:
        max_hours_old: Maximum age of files to consider (in hours)
        top_n: Number of top trades to return
        min_confidence: Minimum confidence score to include a trade
        min_risk_reward: Minimum risk/reward ratio to include a trade
        data_dir: Directory containing analysis files
        output_file: Optional path to save results as CSV
        include_rationale: Whether to include reasoning in the output
        
    Returns:
        Pandas DataFrame with top trades
    """
    print(f"Collecting best trades from analyses less than {max_hours_old} hours old...")
    
    # Get all available assets
    assets = get_available_assets(data_dir)
    if not assets:
        print(f"No assets found in {data_dir}")
        return pd.DataFrame()
    
    print(f"Found {len(assets)} assets with analysis files")
    
    # Collect all trades
    all_trades = []
    recent_asset_count = 0
    
    for asset in assets:
        # Get the newest file for this asset
        files = find_analysis_files(asset, data_dir)
        if not files:
            continue
        
        newest_file = files[0]  # First file is newest due to sorting
        
        # Check if the file is recent enough
        if not is_recent_file(newest_file, max_hours_old):
            continue
            
        recent_asset_count += 1
        
        # Extract trades from this file
        asset_trades = extract_trades_from_file(newest_file, asset)
        if asset_trades:
            all_trades.extend(asset_trades)
            print(f"Found {len(asset_trades)} trades for {asset}")
    
    print(f"Processed {recent_asset_count} assets with recent analysis files")
    
    if not all_trades:
        print("No qualifying trades found")
        return pd.DataFrame()
    
    # Convert to DataFrame
    trades_df = pd.DataFrame(all_trades)
    
    # Apply adaptive confidence adjustment if available
    if ADAPTIVE_TRADING_AVAILABLE:
        print("Applying adaptive confidence adjustments based on historical performance...")
        all_trades_count = len(trades_df)
        adjusted_trades = []
        
        for _, trade in trades_df.iterrows():
            # Skip if the asset is in cooldown for this direction
            asset = trade["asset"]
            direction = trade["direction"]
            in_cooldown, reason = adaptive_system.get_cooldown_status(asset, direction)
            
            # IMPORTANT: Also check for direction-wide cooldown (after 3+ consecutive losses in that direction)
            in_dir_cooldown, dir_reason = adaptive_system.get_direction_cooldown_status(direction)
            if in_dir_cooldown:
                in_cooldown = True
                reason = dir_reason  # Use the direction cooldown reason
            
            # Convert to dictionary for adjustment
            adjusted_trade = trade.to_dict()
            
            # Apply confidence adjustment if not in cooldown
            if not in_cooldown:
                adjusted_trade = adjust_confidence(adjusted_trade)
                # Add original confidence for reference
                if "original_confidence" not in adjusted_trade:
                    adjusted_trade["original_confidence"] = trade["confidence"]
            else:
                # If in cooldown, add reason and set low confidence
                adjusted_trade["original_confidence"] = trade["confidence"]
                adjusted_trade["confidence"] = 0.1  # Very low confidence for cooldown trades
                adjusted_trade["cooldown_reason"] = reason
                
            adjusted_trades.append(adjusted_trade)
        
        # Convert back to DataFrame
        trades_df = pd.DataFrame(adjusted_trades)
        
        # Add info about adjustments
        print(f"Adjusted confidence scores for {all_trades_count} trades based on historical performance")
    
    # Apply filters
    trades_df = trades_df[trades_df["confidence"] >= min_confidence]
    trades_df = trades_df[trades_df["risk_reward"] >= min_risk_reward]
    
    # Apply additional validation
    trades_df = trades_df[(trades_df["entry_price"] > 0) & (trades_df["target_price"] > 0) & (trades_df["stop_price"] > 0)]
    
    # Apply additional filters if needed
    if not trades_df.empty:
        # Sort directly by confidence as requested
        trades_df = trades_df.sort_values(by="confidence", ascending=False)
        
        # Add a more detailed summary if requested
        if include_rationale and not trades_df.empty:
            print("\nTOP TRADE DETAILS:")
            for i, (_, trade) in enumerate(trades_df.head(min(3, len(trades_df))).iterrows()):
                print(f"\n{i+1}. {trade['asset']} {trade['direction']} @ {trade['entry_price']}")
                if trade['rationale']:
                    print(f"   Rationale: {trade['rationale']}")
    
    # Take only the best trade per asset (highest confidence)
    if not trades_df.empty:
        print(f"Filtering to select only the best trade per asset...")
        # Group by asset and get the highest confidence trade for each
        trades_df = trades_df.loc[trades_df.groupby('asset')['confidence'].idxmax()]
        
        # Sort again by confidence
        trades_df = trades_df.sort_values(by="confidence", ascending=False)
        print(f"After filtering, {len(trades_df)} unique assets have trades")
    
    # Take top 25 trades
    top_trades = trades_df.head(top_n)
    
    # Save to CSV if requested
    if output_file:
        top_trades.to_csv(output_file, index=False)
        print(f"Saved top {len(top_trades)} trades to {output_file} (one best trade per asset, {top_n} total)")
    
    return top_trades

def collect_pure_liquidation_trades(max_hours_old=5, top_n=10, min_confidence=0.3, min_risk_reward=1.0,
                              data_dir="data/visualizations", include_rationale=True, min_sl_percent=1.0):
    # Use data directory with fallback paths
    actual_dir = get_data_directory(data_dir)
    """Collect trade recommendations based solely on liquidation clusters without TA enhancements"""
    all_trades = []
    assets = get_available_assets(data_dir)
    processed_assets = set()  # Track which assets we've already processed
    
    for asset in assets:
        if asset in processed_assets:
            continue  # Skip if we've already processed this asset
            
        processed_assets.add(asset)
        
        # Get all analysis files for this asset
        all_files = find_analysis_files(asset, data_dir)
        
        # Filter out old files
        recent_files = [f for f in all_files if is_recent_file(f, max_hours_old)]
        if not recent_files:
            continue
            
        # Sort by timestamp (newest first)
        newest_file = sorted(recent_files, key=get_timestamp_from_filename, reverse=True)[0]
        
        # Load data from newest file only
        data = load_enhanced_analysis(newest_file)
        if not data:
            continue
            
        # We only want trades from the "ranges" section which come directly from liquidation clusters
        if "price_targets" not in data or "ranges" not in data["price_targets"]:
            continue
            
        # Get current price
        current_price = data.get("current_price", 0)
        if current_price <= 0:
            continue
        
        # Get timestamp info
        timestamp_str = get_timestamp_from_filename(newest_file)
        formatted_time_tuple = format_timestamp(timestamp_str)
        formatted_time = formatted_time_tuple[0] if isinstance(formatted_time_tuple, tuple) else formatted_time_tuple
        
        # Look at liquidation clusters for cascade information
        cascade_data = None
        orderbook_data = None
        if "cascade_probabilities" in data:
            cascade_data = data["cascade_probabilities"]
        if "orderbook_analysis" in data:
            orderbook_data = data["orderbook_analysis"]
        
        # Extract pure liquidation-based trades from ranges
        ranges = data["price_targets"]["ranges"]
        for trade in ranges:
            direction = trade.get("direction", "")
            if not direction or direction not in ["long", "short"]:
                continue
                
            entry_price = trade.get("entry_price", 0)
            target_price = trade.get("take_profit", 0)
            stop_price = trade.get("stop_loss", 0)
            confidence = trade.get("confidence", 0)
            risk_reward = trade.get("risk_reward", 0)
            
            # Only validate that prices are valid
            if entry_price <= 0 or target_price <= 0 or stop_price <= 0:
                continue
                
            # Validate direction for sanity check
            if direction == "long" and target_price <= entry_price:
                continue
            if direction == "short" and target_price >= entry_price:
                continue
                
            # Create enhanced rationale with cascade information
            rationale = "Target based on liquidation cascade potential"  
            
            # Add position count and size if available
            if "cluster_size" in trade:
                rationale = f"Target based on {trade.get('position_count', 0)} positions with size {trade.get('cluster_size', 0):.2f}"
            
            # Add cascade information if available
            if cascade_data:
                cascade_direction = "long" if direction == "short" else "short"
                cascade_prob = cascade_data.get(f"{cascade_direction}_cascade", {}).get("probability", 0)
                if cascade_prob > 0:
                    cascade_from = cascade_data.get(f"{cascade_direction}_cascade", {}).get("start_price", 0)
                    cascade_to = cascade_data.get(f"{cascade_direction}_cascade", {}).get("end_price", 0)
                    if cascade_from > 0 and cascade_to > 0:
                        rationale += f", expecting cascade from {cascade_from:.2f} to {cascade_to:.2f} (prob: {cascade_prob:.2f})"
            
            # Add orderbook liquidity vs cluster size info if available
            if orderbook_data:
                liquidity_direction = "bids" if direction == "long" else "asks"
                liquidity = orderbook_data.get(f"total_{liquidity_direction}_within_5pct", 0)
                cluster_size = trade.get("cluster_size", 0)
                if liquidity > 0 and cluster_size > 0:
                    ratio = cluster_size / liquidity
                    rationale += f", orderbook liquidity: {liquidity:.2f} vs cluster size: {cluster_size:.2f} (ratio: {ratio:.2f})"
            
            # Add source designation
            rationale += " [Pure Liquidation Analysis]"
            
            # Extract time estimate fields from the range dict if present (do NOT recalculate here)
            tp_hours = trade.get("tp_hours", 0)
            sl_hours = trade.get("sl_hours", 0)
            tp_range = trade.get("tp_range", "")
            sl_range = trade.get("sl_range", "")
            duration_confidence = trade.get("duration_confidence", 0.5)
            # Create the trade dict
            trade_data = {
                "asset": asset,
                "direction": direction,
                "entry_price": entry_price,
                "target_price": target_price,
                "stop_price": stop_price,
                "risk_reward": risk_reward,
                "confidence": confidence,
                "source": "Pure Liq",
                "timestamp": timestamp_str,
                "formatted_time": formatted_time,
                "profit_potential": abs(target_price - entry_price) / entry_price,
                "rationale": rationale if include_rationale else "",
                "current_price": current_price,
                # Time estimate fields (passed through from analysis file)
                "tp_hours": tp_hours,
                "sl_hours": sl_hours,
                "tp_range": tp_range,
                "sl_range": sl_range,
                "duration_confidence": duration_confidence
            }
            all_trades.append(trade_data)
    
    # Convert to DataFrame
    if not all_trades:
        return pd.DataFrame()
        
    df = pd.DataFrame(all_trades)
    
    # Apply support/resistance price adjustments
    if not df.empty:
        df = apply_sr_price_adjustments(df)
    
    # Apply adaptive confidence adjustment if available
    if ADAPTIVE_TRADING_AVAILABLE and not df.empty:
        print("Applying adaptive confidence adjustments to Pure Liquidation trades...")
        all_trades_count = len(df)
        adjusted_trades = []
        
        for _, trade in df.iterrows():
            # Skip if the asset is in cooldown for this direction
            asset = trade["asset"]
            direction = trade["direction"]
            in_cooldown, reason = adaptive_system.get_cooldown_status(asset, direction)
            
            # CRITICAL FIX: Check for direction-wide cooldown
            in_direction_cooldown, direction_reason = adaptive_system.get_direction_cooldown_status(direction)
            
            # Convert to dictionary for adjustment
            adjusted_trade = trade.to_dict()
            
            # Apply confidence adjustment if not in cooldown
            if not in_cooldown:
                adjusted_trade = adjust_confidence(adjusted_trade)
                # Add original confidence for reference
                if "original_confidence" not in adjusted_trade:
                    adjusted_trade["original_confidence"] = trade["confidence"]
            else:
                # If in cooldown, add reason and set low confidence
                adjusted_trade["original_confidence"] = trade["confidence"]
                adjusted_trade["confidence"] = 0.1  # Very low confidence for cooldown trades
                adjusted_trade["cooldown_reason"] = reason
                
            adjusted_trades.append(adjusted_trade)
        
        # Convert back to DataFrame
        df = pd.DataFrame(adjusted_trades)
        
        # Add info about adjustments
        print(f"Adjusted confidence scores for {all_trades_count} Pure Liquidation trades based on historical performance")
    
    # Apply dynamic confidence thresholds based on market alignment
    if not df.empty:
        # Create a filtered DataFrame
        filtered_rows = []
        filtered_out_count = 0
        aligned_count = counter_trend_count = neutral_count = 0
        
        for _, row in df.iterrows():
            # Extract market bias from trade data if available
            market_bias = None
            try:
                if "market_context" in row and isinstance(row["market_context"], str):
                    # Extract from market context string format: "... Overall bias: bullish. ..."
                    context_parts = row["market_context"].split("Overall bias:")
                    if len(context_parts) > 1:
                        bias_part = context_parts[1].split(".")[0].strip().upper()
                        market_bias = bias_part
            except Exception as e:
                print(f"Error extracting market bias: {e}")
            
            # Get dynamic threshold based on direction and market bias
            direction = row["direction"]
            threshold = get_confidence_threshold(direction, market_bias)
            
            # Apply volatility regime confidence modifier if available
            if VOLATILITY_REGIME_AVAILABLE and "volatility_regime" in row:
                volatility_regime = row["volatility_regime"]
                volatility_modifier = get_confidence_modifier(row["asset"], volatility_regime)
                # Apply modifier to confidence (row confidence is already adjusted value)
                orig_confidence = row["confidence"]
                adjusted_confidence = orig_confidence * volatility_modifier
                
                if volatility_modifier < 1.0:
                    print(f"{row['asset']} {direction} - Volatility regime {volatility_regime}: Confidence adjusted from {orig_confidence:.2f} to {adjusted_confidence:.2f}")
                    
                # Update row with adjusted confidence
                row["confidence"] = adjusted_confidence
                row["volatility_modifier"] = volatility_modifier
            
            # Track counts for logging
            alignment = "neutral"
            if market_bias:
                if (direction == "long" and market_bias == "BULLISH") or \
                   (direction == "short" and market_bias == "BEARISH"):
                    alignment = "aligned"
                    aligned_count += 1
                elif (direction == "long" and market_bias == "BEARISH") or \
                     (direction == "short" and market_bias == "BULLISH"):
                    alignment = "counter_trend"
                    counter_trend_count += 1
                else:
                    neutral_count += 1
            else:
                neutral_count += 1
            
            # Filter based on dynamic threshold
            if row["confidence"] >= threshold and row["risk_reward"] >= min_risk_reward:
                filtered_rows.append(row)
            else:
                filtered_out_count += 1
        
        # Create new filtered DataFrame
        if filtered_rows:
            df = pd.DataFrame(filtered_rows)
        else:
            df = pd.DataFrame()
        
        # Log alignment statistics
        print(f"Pure Liquidation trade alignment: {aligned_count} aligned, {counter_trend_count} counter-trend, {neutral_count} neutral")
        print(f"Filtered out {filtered_out_count} Pure Liquidation trades based on dynamic confidence thresholds")
    
    # Apply additional validation
    if not df.empty:
        df = df[(df["entry_price"] > 0) & (df["target_price"] > 0) & (df["stop_price"] > 0)]
        
        # Only sort if the DataFrame is not empty
        if not df.empty:
            # Sort by confidence
            df = df.sort_values(by="confidence", ascending=False)
            
            # Take top N
            df = df.head(top_n)
    
            # Take one trade per asset (best trade only)
            df = df.loc[df.groupby('asset')["confidence"].idxmax()]
        
            # Sort again
            df = df.sort_values(by="confidence", ascending=False)
            
            # Take top N
            df = df.head(top_n)
    
    return df

def collect_ta_based_trades(max_hours_old=5, top_n=10, min_confidence=0.3, min_risk_reward=1.0,
                            data_dir="data/visualizations", include_rationale=True, min_sl_percent=0.1):
    """Collect the top TA-based trade recommendations from the newest files only, filtered by volatility regime conditions"""
    
    # CRITICAL DEBUG: Check direction cooldown status at the start
    if ADAPTIVE_TRADING_AVAILABLE:
        print("\n===== DIRECTION COOLDOWN STATUS CHECK =====")
        in_short_cooldown, short_reason = adaptive_system.get_direction_cooldown_status("short")
        in_long_cooldown, long_reason = adaptive_system.get_direction_cooldown_status("long")
        print(f"SHORT direction cooldown: {in_short_cooldown} - {short_reason or 'No reason'}") 
        print(f"LONG direction cooldown: {in_long_cooldown} - {long_reason or 'No reason'}") 
        print("==========================================\n")
    
    all_trades = []
    assets = get_available_assets(data_dir)
    processed_assets = set()  # Track which assets we've already processed
    
    # Get assets to exclude (those with positions, orders, or recent activity)
    assets_to_exclude = get_assets_to_exclude()
    
    for asset in assets:
        if asset in processed_assets:
            continue  # Skip if we've already processed this asset
            
        # Skip assets with existing positions, orders, or recent activity
        if asset in assets_to_exclude:
            continue
            
        processed_assets.add(asset)
        
        # Get all analysis files for this asset
        all_files = find_analysis_files(asset, data_dir)
        
        # Filter out old files
        recent_files = [f for f in all_files if is_recent_file(f, max_hours_old)]
        if not recent_files:
            continue
            
        # Sort by timestamp (newest first)
        newest_file = sorted(recent_files, key=get_timestamp_from_filename, reverse=True)[0]
        
        # Load data from newest file only
        data = load_enhanced_analysis(newest_file)
        if not data:
            continue
            
        # Volatility regime cooldown check removed
                
        # Check if we have TA-based trades
        if "ta_price_targets" not in data:
            continue
            
        # Get current price
        current_price = data.get("current_price", 0)
        if current_price <= 0:
            continue
        
        # Get timestamp info
        timestamp_str = get_timestamp_from_filename(newest_file)
        formatted_time_tuple = format_timestamp(timestamp_str)
        formatted_time = formatted_time_tuple[0] if isinstance(formatted_time_tuple, tuple) else formatted_time_tuple
        
        # Only look in ta_price_targets to avoid duplicates
        source_label = "TA-Based"
        asset_trades = []
        
        # Extract time range data from ta_price_targets.ranges
        time_range_data = {
            "long": {},
            "short": {}
        }
        
        # Look for time range data in ta_price_targets.ranges
        if "ranges" in data["ta_price_targets"]:
            ranges = data["ta_price_targets"]["ranges"]
            for range_item in ranges:
                direction = range_item.get("direction", "").lower()
                if direction in ["long", "short"]:
                    time_range_data[direction] = {
                        "tp_hours": range_item.get("tp_hours", 0),
                        "sl_hours": range_item.get("sl_hours", 0),
                        "tp_range": range_item.get("tp_range", ""),
                        "sl_range": range_item.get("sl_range", ""),
                        "duration_confidence": range_item.get("duration_confidence", 0.5)
                    }
        
        # Get best long TA-based trade - allow multiple high confidence trades
        long_targets = data["ta_price_targets"].get("long_targets", [])
        if long_targets:
            # Filter valid targets and sort by confidence
            valid_longs = []
            for target in long_targets:
                direction = "long"
                entry_price = target.get("entry_price", 0)
                target_price = target.get("take_profit", target.get("target_price", 0))
                stop_price = target.get("stop_loss", 0)
                confidence = target.get("confidence", 0)
                risk_reward = target.get("risk_reward", 0)
                
                # Only validate that prices are valid but don't filter on confidence or risk/reward
                if entry_price <= 0 or target_price <= 0 or stop_price <= 0:
                    continue
                if target_price <= entry_price:  # Validate direction
                    continue
                    
                # Skip trades with stop loss less than 1.00% away from entry
                min_distance_pct = 0.015  # 1.5% minimum
                sl_distance_pct = abs(entry_price - stop_price) / entry_price
                if sl_distance_pct < min_distance_pct:  # Stop too close to entry
                    continue
                    
                # Fix risk/reward if needed
                if risk_reward > 20 or risk_reward < 0.5:
                    sl_distance = abs(entry_price - stop_price)
                    tp_distance = abs(target_price - entry_price)
                    if sl_distance > 0:
                        risk_reward = tp_distance / sl_distance
                    else:
                        continue
                
                # Calculate and validate stop loss distance as percentage
                entry_price = float(target["entry_price"])
                stop_price = float(target["stop_loss"])
                if entry_price > 0 and stop_price > 0:
                    sl_percent = (entry_price - stop_price) / entry_price * 100
                    
                    # Skip trades with stop loss too close to entry
                    if sl_percent < min_sl_percent:
                        print(f"Skipping {target['asset']} {target['direction']} - Stop loss too close: {sl_percent:.2f}% (min: {min_sl_percent:.2f}%)")
                        continue
                
                valid_longs.append({
                    "target": target,
                    "entry_price": entry_price,
                    "target_price": target_price,
                    "stop_price": stop_price,
                    "confidence": confidence,
                    "risk_reward": risk_reward
                })
            
            # Get best long trades by confidence
            if valid_longs:
                best_longs = sorted(valid_longs, key=lambda x: x["confidence"], reverse=True)
                for best_long in best_longs:
                    target = best_long["target"]
                    
                    trade_data = {
                        "asset": asset,
                        "direction": "long",
                        "entry_price": best_long["entry_price"],
                        "target_price": best_long["target_price"],
                        "stop_price": best_long["stop_price"],
                        "risk_reward": best_long["risk_reward"],
                        "confidence": best_long["confidence"],
                        "source": source_label,
                        "timestamp": timestamp_str,
                        "formatted_time": formatted_time,
                        "profit_potential": abs(best_long["target_price"] - best_long["entry_price"]) / best_long["entry_price"],
                        "rationale": target.get("rationale", "TA-based recommendation") if include_rationale else "",
                        "current_price": current_price,
                        # Add time-related fields from ta_price_targets.ranges
                        "tp_hours": time_range_data["long"].get("tp_hours", target.get("tp_hours", 0)),
                        "sl_hours": time_range_data["long"].get("sl_hours", target.get("sl_hours", 0)),
                        "tp_range": time_range_data["long"].get("tp_range", target.get("tp_range", "")),
                        "sl_range": time_range_data["long"].get("sl_range", target.get("sl_range", "")),
                        "duration_confidence": time_range_data["long"].get("duration_confidence", target.get("duration_confidence", 0.5)),
                    }
                    asset_trades.append(trade_data)
        
        # Get best short TA-based trade - allow multiple high confidence trades
        short_targets = data["ta_price_targets"].get("short_targets", [])
        # CRITICAL FIX: Check for direction-wide cooldown before processing ANY shorts
        if ADAPTIVE_TRADING_AVAILABLE:
            in_short_cooldown, short_reason = adaptive_system.get_direction_cooldown_status("short")
            if in_short_cooldown:
                print(f"SKIPPING ALL SHORTS for {asset} - Direction-wide cooldown: {short_reason}")
                short_targets = []  # Clear all short targets when direction is in cooldown
                
        if short_targets:
            # Filter valid targets and sort by confidence
            valid_shorts = []
            for target in short_targets:
                direction = "short"
                entry_price = target.get("entry_price", 0)
                target_price = target.get("take_profit", target.get("target_price", 0))
                stop_price = target.get("stop_loss", 0)
                confidence = target.get("confidence", 0)
                risk_reward = target.get("risk_reward", 0)
                
                # Only validate that prices are valid but don't filter on confidence or risk/reward
                if entry_price <= 0 or target_price <= 0 or stop_price <= 0:
                    continue
                if target_price >= entry_price:  # Validate direction
                    continue
                    
                # Skip trades with stop loss less than 1.00% away from entry
                min_distance_pct = 0.015  # 1.5% minimum
                sl_distance_pct = abs(stop_price - entry_price) / entry_price
                if sl_distance_pct < min_distance_pct:  # Stop too close to entry
                    continue
                    
                # Fix risk/reward if needed
                if risk_reward > 20 or risk_reward < 0.5:
                    sl_distance = abs(entry_price - stop_price)
                    tp_distance = abs(entry_price - target_price)
                    if sl_distance > 0:
                        risk_reward = tp_distance / sl_distance
                    else:
                        continue
                
                # Calculate and validate stop loss distance as percentage
                entry_price = float(target["entry_price"])
                stop_price = float(target["stop_loss"])
                if entry_price > 0 and stop_price > 0:
                    sl_percent = (stop_price - entry_price) / entry_price * 100
                    
                    # Skip trades with stop loss too close to entry
                    if sl_percent < min_sl_percent:
                        print(f"Skipping {target['asset']} {target['direction']} - Stop loss too close: {sl_percent:.2f}% (min: {min_sl_percent:.2f}%)")
                        continue
                
                valid_shorts.append({
                    "target": target,
                    "entry_price": entry_price,
                    "target_price": target_price,
                    "stop_price": stop_price,
                    "confidence": confidence,
                    "risk_reward": risk_reward
                })
            
            # Get best short trades by confidence
            if valid_shorts:
                best_shorts = sorted(valid_shorts, key=lambda x: x["confidence"], reverse=True)
                for best_short in best_shorts:
                    target = best_short["target"]
                    
                    trade_data = {
                        "asset": asset,
                        "direction": "short",
                        "entry_price": best_short["entry_price"],
                        "target_price": best_short["target_price"],
                        "stop_price": best_short["stop_price"],
                        "risk_reward": best_short["risk_reward"],
                        "confidence": best_short["confidence"],
                        "source": source_label,
                        "timestamp": timestamp_str,
                        "formatted_time": formatted_time,
                        "profit_potential": abs(best_short["entry_price"] - best_short["target_price"]) / best_short["entry_price"],
                        "rationale": target.get("rationale", "TA-based recommendation") if include_rationale else "",
                        "current_price": current_price,
                        # Add time-related fields from ta_price_targets.ranges
                        "tp_hours": time_range_data["short"].get("tp_hours", target.get("tp_hours", 0)),
                        "sl_hours": time_range_data["short"].get("sl_hours", target.get("sl_hours", 0)),
                        "tp_range": time_range_data["short"].get("tp_range", target.get("tp_range", "")),
                        "sl_range": time_range_data["short"].get("sl_range", target.get("sl_range", "")),
                        "duration_confidence": time_range_data["short"].get("duration_confidence", target.get("duration_confidence", 0.5)),
                        # Add volatility regime data
                        "volatility_regime": data.get("volatility_regime", {}).get("classification", "NORMAL") if "volatility_regime" in data else "NORMAL"
                    }
                    asset_trades.append(trade_data)
        
        # Only add the highest confidence trade for this asset
        if len(asset_trades) > 1:
            # Sort by confidence and take only the highest confidence trade
            highest_conf_trade = sorted(asset_trades, key=lambda x: x["confidence"], reverse=True)[0]
            all_trades.append(highest_conf_trade)
        elif len(asset_trades) == 1:
            all_trades.append(asset_trades[0])
    
    # Create DataFrame and sort by confidence
    if not all_trades:
        return pd.DataFrame()
        
    df = pd.DataFrame(all_trades)
    
    # Apply support/resistance price adjustments
    if not df.empty:
        df = apply_sr_price_adjustments(df)
    
    # Apply adaptive confidence adjustment if available
    if ADAPTIVE_TRADING_AVAILABLE and not df.empty:
        print("Applying adaptive confidence adjustments to TA-based trades...")
        all_trades_count = len(df)
        adjusted_trades = []
        
        for _, trade in df.iterrows():
            # Skip if the asset is in cooldown for this direction
            asset = trade["asset"]
            direction = trade["direction"]
            in_cooldown, reason = adaptive_system.get_cooldown_status(asset, direction)
            
            # CRITICAL FIX: Also check for direction-wide cooldown
            in_direction_cooldown, direction_reason = adaptive_system.get_direction_cooldown_status(direction)
            
            # Convert to dictionary for adjustment
            adjusted_trade = trade.to_dict()
            
            # Apply confidence adjustment if not in cooldown
            if not in_cooldown and not in_direction_cooldown:
                adjusted_trade = adjust_confidence(adjusted_trade)
                # Add original confidence for reference
                if "original_confidence" not in adjusted_trade:
                    adjusted_trade["original_confidence"] = trade["confidence"]
            else:
                # If in cooldown, add reason and set low confidence
                adjusted_trade["original_confidence"] = trade["confidence"]
                adjusted_trade["confidence"] = 0.1  # Very low confidence for cooldown trades
                adjusted_trade["cooldown_reason"] = reason
                
            adjusted_trades.append(adjusted_trade)
        
        # Convert back to DataFrame
        df = pd.DataFrame(adjusted_trades)
        
        # Add info about adjustments
        print(f"Adjusted confidence scores for {all_trades_count} TA-based trades based on historical performance")
    
    # Sort by confidence
    if not df.empty:
        df = df.sort_values(by="confidence", ascending=False)
    
    # Apply dynamic confidence thresholds based on market alignment
    if not df.empty:
        # Create a filtered DataFrame
        filtered_rows = []
        filtered_out_count = 0
        aligned_count = counter_trend_count = neutral_count = 0
        
        for _, row in df.iterrows():
            # Extract market bias from trade data if available
            market_bias = None
            try:
                if "market_context" in row and isinstance(row["market_context"], str):
                    # Extract from market context string format: "... Overall bias: bullish. ..."
                    context_parts = row["market_context"].split("Overall bias:")
                    if len(context_parts) > 1:
                        bias_part = context_parts[1].split(".")[0].strip().upper()
                        market_bias = bias_part
            except Exception as e:
                print(f"Error extracting market bias: {e}")
            
            # Get dynamic threshold based on direction and market bias
            direction = row["direction"]
            threshold = get_confidence_threshold(direction, market_bias)
            
            # Apply volatility regime confidence modifier if available
            if VOLATILITY_REGIME_AVAILABLE and "volatility_regime" in row:
                volatility_regime = row["volatility_regime"]
                volatility_modifier = get_confidence_modifier(row["asset"], volatility_regime)
                # Apply modifier to confidence (row confidence is already adjusted value)
                orig_confidence = row["confidence"]
                adjusted_confidence = orig_confidence * volatility_modifier
                
                if volatility_modifier < 1.0:
                    print(f"{row['asset']} {direction} - Volatility regime {volatility_regime}: Confidence adjusted from {orig_confidence:.2f} to {adjusted_confidence:.2f}")
                    
                # Update row with adjusted confidence
                row["confidence"] = adjusted_confidence
                row["volatility_modifier"] = volatility_modifier
            
            # Track counts for logging
            alignment = "neutral"
            if market_bias:
                if (direction == "long" and market_bias == "BULLISH") or \
                   (direction == "short" and market_bias == "BEARISH"):
                    alignment = "aligned"
                    aligned_count += 1
                elif (direction == "long" and market_bias == "BEARISH") or \
                     (direction == "short" and market_bias == "BULLISH"):
                    alignment = "counter_trend"
                    counter_trend_count += 1
                else:
                    neutral_count += 1
            else:
                neutral_count += 1
            
            # Filter based on dynamic threshold
            if row["confidence"] >= threshold and row["risk_reward"] >= min_risk_reward:
                filtered_rows.append(row)
            else:
                filtered_out_count += 1
        
        # Create new filtered DataFrame
        if filtered_rows:
            df = pd.DataFrame(filtered_rows)
            # Sort by confidence and limit to top_n
            df = df.sort_values(by="confidence", ascending=False)
            df = df.head(top_n)
        else:
            df = pd.DataFrame()
        
        # Log alignment statistics
        print(f"Trade alignment: {aligned_count} aligned, {counter_trend_count} counter-trend, {neutral_count} neutral")
        print(f"Filtered out {filtered_out_count} trades based on dynamic confidence thresholds")
    
    # CRITICAL: Apply trade adjustments if available
    print(f"***** DEBUG: About to check for trade adjusters. TRADE_ADJUSTERS_AVAILABLE={TRADE_ADJUSTERS_AVAILABLE}, df has {len(df) if not df.empty else 0} rows *****")
    if TRADE_ADJUSTERS_AVAILABLE and not df.empty:
        try:
            print("***** DEBUG: Starting trade parameter adjustments... *****")
            # Trace price of first trade before adjustment
            if len(df) > 0:
                first_trade = df.iloc[0]
                print(f"***** DEBUG: Trade before adjustment - Asset: {first_trade.get('asset')}, Entry: {first_trade.get('entry_price')}, TP: {first_trade.get('target_price')}, SL: {first_trade.get('stop_price')} *****")
            
            # Get market bias from config to pass explicitly
            try:
                from config.market_bias_config import market_bias_config
                market_bias_settings = market_bias_config.get_market_bias_settings()
                market_bias = market_bias_settings.get('bias', 'neutral')
                print(f"***** DEBUG: Current market bias from config: {market_bias} *****")
            except Exception as e:
                print(f"***** DEBUG: Error getting market bias: {e} *****")
                market_bias = 'neutral'
            
            # Force the current_bias value in all trades for testing
            for idx in df.index:
                df.at[idx, 'current_bias'] = market_bias
                df.at[idx, 'bias_source'] = 'config'
            print(f"***** DEBUG: Added current_bias={market_bias} to all trades before adjustment *****")
            
            # Apply adjustments with more debugging
            print("***** CALLING apply_all_trade_adjustments NOW *****")
            df = apply_all_trade_adjustments(df)
            
            # Trace price after adjustment
            if len(df) > 0:
                first_trade = df.iloc[0]
                print(f"***** DEBUG: Trade after adjustment - Asset: {first_trade.get('asset')}, Entry: {first_trade.get('entry_price')}, TP: {first_trade.get('target_price')}, SL: {first_trade.get('stop_price')} *****")
                print(f"***** DEBUG: Original prices stored - Entry: {first_trade.get('orig_entry_price', 'NOT STORED')}, TP: {first_trade.get('orig_target_price', 'NOT STORED')}, SL: {first_trade.get('orig_stop_price', 'NOT STORED')} *****")
                
                # Calculate adjustment percentage for verification
                orig_entry = float(first_trade.get('orig_entry_price', 0))
                new_entry = float(first_trade.get('entry_price', 0))
                if orig_entry > 0:
                    pct_diff = ((new_entry/orig_entry)-1)*100
                    print(f"***** DEBUG: First trade adjustment percentage: {pct_diff:.2f}% *****")
            
            print("***** DEBUG: Trade adjustments applied to all qualifying trades *****")
        except Exception as e:
            print(f"DEBUG: Error applying trade adjustments: {e}")
            import traceback
            traceback.print_exc()
    
    return df

def collect_btc_correlation_trades(max_hours_old=5, top_n=10, min_confidence=0.3, min_risk_reward=1.0,
                                 data_dir="data/visualizations", include_rationale=True, min_sl_percent=1.0):
    """Collect the top BTC correlation trade recommendations from the newest files only"""
    all_trades = []
    assets = get_available_assets(data_dir)
    processed_assets = set()  # Track which assets we've already processed
    
    # Try both data directories
    for source_dir in [data_dir, "data/btc_correlation"]:
        for asset in assets:
            if asset in processed_assets:
                continue  # Skip if we've already processed this asset
                
            processed_assets.add(asset)
            
            # Get all BTC correlation files for this asset
            try:
                if source_dir == "data/btc_correlation":
                    # For BTC correlation directory, use direct file matching
                    import glob
                    file_pattern = os.path.join(source_dir, f"{asset}_btc_correlation_*.json")
                    all_files = glob.glob(file_pattern)
                else:
                    # For visualization directory, use standard logic
                    all_files = find_analysis_files(asset, source_dir)
            except Exception as e:
                print(f"Error finding files for {asset} in {source_dir}: {e}")
                continue
            
            # Filter out old files
            recent_files = []
            for f in all_files:
                try:
                    if is_recent_file(f, max_hours_old):
                        recent_files.append(f)
                except Exception:
                    # Skip files with timestamp issues
                    pass
                    
            if not recent_files:
                continue
                
            # Sort by timestamp (newest first)
            try:
                newest_file = sorted(recent_files, key=get_timestamp_from_filename, reverse=True)[0]
            except Exception as e:
                print(f"Error sorting files for {asset}: {e}")
                continue
            
            # Load data from newest file only
            try:
                data = load_enhanced_analysis(newest_file)
            except Exception:
                # This could be a direct BTC correlation file, try loading directly
                try:
                    with open(newest_file, 'r') as f:
                        data = json.load(f)
                        # Add market bias and support/resistance data to each trade
                        for trade in data["btc_enhanced_trades"]:
                            trade['market_bias'] = data.get("market_bias", "")
                            trade['market_bias_strength'] = data.get("bias_strength", 0)
                            trade['support_levels'] = data.get("support_levels", [])
                            trade['resistance_levels'] = data.get("resistance_levels", [])
                except Exception as e:
                    print(f"Error loading {newest_file}: {e}")
                    continue
            
            if not data:
                continue
                
            # Check if we have BTC correlation trades
            if "btc_enhanced_trades" not in data or not data["btc_enhanced_trades"]:
                continue
                
            btc_trades = data["btc_enhanced_trades"]
            
            # Get current price (may not be available in BTC correlation files)
            current_price = data.get("current_price", 1.0)  # Default to 1.0 if not available
            
            # Process each BTC trade
            for trade in btc_trades:
                # Extract data
                direction = trade.get("direction", "")
                entry_price = trade.get("entry_price", 0)
                target_price = trade.get("target_price", 0)
                stop_price = trade.get("stop_loss", trade.get("stop_price", 0))
                confidence = trade.get("confidence", 0)
                
                # Skip invalid entries
                if not direction or entry_price <= 0:
                    continue
                    
                # For BTC correlation trades, target_price might be unreasonably high
                # Check if target_price is more than 50% away from entry_price (highly unlikely)
                price_diff_pct = abs(target_price - entry_price) / entry_price
                if price_diff_pct > 0.5:  # More than 50% move
                    # Create a more reasonable target (5-10% move)
                    if direction == "long":
                        target_price = entry_price * 1.07  # 7% upside
                    else:  # short
                        target_price = entry_price * 0.93  # 7% downside
                
                # Similarly, fix stop_price if it's unreasonable
                stop_diff_pct = abs(stop_price - entry_price) / entry_price
                if stop_diff_pct > 0.2 or stop_diff_pct < 0.002:  # More than 20% or less than 0.2%
                    # Create a more reasonable stop (1-2% away)
                    if direction == "long":
                        stop_price = entry_price * 0.99  # 1% downside
                    else:  # short
                        stop_price = entry_price * 1.01  # 1% upside
                
                # Check if stop is in the wrong direction
                if (direction == "long" and stop_price > entry_price) or \
                   (direction == "short" and stop_price < entry_price):
                    # Fix stop direction
                    if direction == "long":
                        stop_price = entry_price * 0.99  # 1% downside
                    else:  # short
                        stop_price = entry_price * 1.01  # 1% upside
                
                # Validate confidence score (often extremely high in BTC correlation trades)
                if confidence > 1.0:
                    # Map any confidence over 1.0 to the 0.6-0.9 range (higher = better but realistic)
                    confidence = 0.6 + min(0.3, (confidence - 1.0) / 100.0)
                
                # Calculate risk/reward with validated prices
                sl_distance = abs(entry_price - stop_price)
                tp_distance = abs(target_price - entry_price)
                if sl_distance > 0:
                    risk_reward = tp_distance / sl_distance
                else:
                    continue  # Invalid trade
                
                # Validate risk/reward is reasonable
                if risk_reward > 20 or risk_reward < 0.5:
                    risk_reward = min(max(risk_reward, 1.5), 4.0)  # Cap between 1.5 and 4.0
                
                # Skip low confidence/RR trades
                if confidence < min_confidence or risk_reward < min_risk_reward:
                    continue
                
                # Calculate and validate stop loss distance as percentage
                entry_price = float(trade["entry_price"])
                stop_price = float(trade["stop_price"])
                if entry_price > 0 and stop_price > 0:
                    if trade["direction"].lower() == "long":
                        sl_percent = (entry_price - stop_price) / entry_price * 100
                    else:  # short
                        sl_percent = (stop_price - entry_price) / entry_price * 100
                    
                    # Skip trades with stop loss too close to entry
                    if sl_percent < min_sl_percent:
                        print(f"Skipping {asset} {trade['direction']} - Stop loss too close: {sl_percent:.2f}% (min: {min_sl_percent:.2f}%)")
                        continue
                
                # Extract BTC correlation metrics
                btc_correlation = 0
                btc_influence = 0
                beta = 0
                
                # Look for BTC correlation data in various places
                if "btc_correlation" in data:
                    btc_corr_data = data["btc_correlation"]
                    btc_correlation = btc_corr_data.get("weighted_correlation", 0)
                    beta = btc_corr_data.get("beta", 0)
                    
                    # Extract influence from explanation if available
                    explanation = btc_corr_data.get("explanations", {})
                    btc_influence_text = explanation.get("btc_influence", "")
                    if btc_influence_text and "%" in btc_influence_text:
                        try:
                            # Extract number from text like "3% of trades influenced by BTC analysis"
                            btc_influence = float(btc_influence_text.split("%")[0])/100
                        except ValueError:
                            pass
                # BTC correlation could also be directly in the data
                elif "weighted_correlation" in data:
                    btc_correlation = data.get("weighted_correlation", 0)
                    beta = data.get("beta", 0)
                
                # Create trade dict with BTC-specific fields
                trade_data = {
                    "asset": asset,
                    "direction": direction,
                    "entry_price": entry_price,
                    "target_price": target_price,
                    "stop_price": stop_price,
                    "risk_reward": risk_reward,
                    "confidence": confidence,
                    "source": "BTC Corr",
                    "timestamp": get_timestamp_from_filename(newest_file),
                    "formatted_time": format_timestamp(get_timestamp_from_filename(newest_file))[0],
                    "profit_potential": abs(target_price - entry_price) / entry_price if direction == "long" else abs(entry_price - target_price) / entry_price,
                    "btc_correlation": btc_correlation,
                    "btc_influence": btc_influence,
                    "beta": beta,
                    "rationale": trade.get("rationale", "BTC correlation-based recommendation") if include_rationale else ""
                }
                all_trades.append(trade_data)
    
    # Create DataFrame and sort by confidence
    if not all_trades:
        return pd.DataFrame()
        
    df = pd.DataFrame(all_trades)
    # Sort directly by confidence as requested
    df = df.sort_values('confidence', ascending=False).head(top_n).reset_index(drop=True)
    
    # Apply trade adjustments if available
    if TRADE_ADJUSTERS_AVAILABLE and not df.empty:
        try:
            print("Applying trade parameter adjustments to BTC correlation trades...")
            df = apply_all_trade_adjustments(df)
            print("Trade adjustments applied to all qualifying BTC correlation trades")
        except Exception as e:
            print(f"Error applying trade adjustments to BTC correlation trades: {e}")
    
    return df

