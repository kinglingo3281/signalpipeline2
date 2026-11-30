"""Read and normalize candidates from archived analytical snapshots."""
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
def extract_trades_from_file(file_path, asset):
    """Extract trade recommendations from a file"""
    try:
        # Load data from JSON file
        with open(file_path, 'r') as f:
            data = json.load(f)
            
        # Extract market bias info if present
        market_bias = "neutral"
        bias_strength = 0.0
        if "market_bias" in data:
            market_bias = data["market_bias"].get("bias", "neutral").lower()
            bias_strength = data["market_bias"].get("bias_strength", 0.0)
            
        # Extract support/resistance levels if present
        support_levels = []
        resistance_levels = []
        # Try using the helper function first
        sr_data = get_sr_data(data)
        if sr_data:
            support_levels = sr_data.get("support_levels", [])
            resistance_levels = sr_data.get("resistance_levels", [])
            # Successfully extracted S/R levels using helper function
        # Fall back to direct access if helper function didn't find anything
        elif "support_resistance" in data:
            support_levels = data["support_resistance"].get("support_levels", [])
            resistance_levels = data["support_resistance"].get("resistance_levels", [])
            # Extracted S/R levels directly
        # Ensure we have the right format
        if not isinstance(support_levels, list):
            support_levels = []
        if not isinstance(resistance_levels, list):
            resistance_levels = []
            
        # Get current price and ensure it's valid
        current_price = data.get("current_price", 0)
        if current_price <= 0:
            print(f"Warning: Invalid current price for {asset}: {current_price}")
            return []
    except Exception as e:
        print(f"Error loading file {file_path}: {e}")
        return []
        
    # Get the timestamp
    timestamp_str = get_timestamp_from_filename(file_path)
    formatted_time, _ = format_timestamp(timestamp_str)
    
    trades = []
    
    # 1. FIRST PRIORITY: Get trades from ta_price_targets.ranges (this is where time data is stored)
    if "ta_price_targets" in data and "ranges" in data["ta_price_targets"] and data["ta_price_targets"]["ranges"]:
        ranges = data["ta_price_targets"]["ranges"]
        source = "TA Range"
        
        # Split into long and short trades
        long_ranges = [r for r in ranges if r.get("direction") == "long"]
        short_ranges = [r for r in ranges if r.get("direction") == "short"]
        
        # Get best long trade (highest confidence)
        if long_ranges:
            best_long = sorted(long_ranges, key=lambda x: x.get("confidence", 0), reverse=True)[0]
            
            entry_price = best_long.get("entry_price", best_long.get("entry", 0))
            if entry_price > 0:
                trade = {
                    "direction": "long",
                    "entry_price": entry_price,
                    "target_price": best_long.get("take_profit", 0),
                    "stop_price": best_long.get("stop_loss", 0),
                    "current_price": current_price,
                    "confidence": best_long.get("confidence", 0.5),
                    "source": source,
                    "asset": asset,
                    "risk_reward": best_long.get("risk_reward", 0),
                    "profit_potential": best_long.get("profit_potential", 0),
                    "rationale": best_long.get("rationale", ""),
                    "formatted_time": formatted_time,
                    # Extract time estimates from range object
                    "tp_hours": best_long.get("tp_hours", 0),
                    "sl_hours": best_long.get("sl_hours", 0),
                    "tp_range": best_long.get("tp_range", ""),
                    "sl_range": best_long.get("sl_range", ""),
                    "duration_confidence": best_long.get("duration_confidence", 0.5)
                }
                
                # Validate the trade
                if trade["entry_price"] > 0 and trade["target_price"] > 0 and trade["stop_price"] > 0:
                    trades.append(trade)
        
        # Get best short trade (highest confidence)
        if short_ranges:
            best_short = sorted(short_ranges, key=lambda x: x.get("confidence", 0), reverse=True)[0]
            
            entry_price = best_short.get("entry_price", best_short.get("entry", 0))
            if entry_price > 0:
                trade = {
                    "direction": "short",
                    "entry_price": entry_price,
                    "target_price": best_short.get("take_profit", 0),
                    "stop_price": best_short.get("stop_loss", 0),
                    "current_price": current_price,
                    "confidence": best_short.get("confidence", 0.5),
                    "source": source,
                    "asset": asset,
                    "risk_reward": best_short.get("risk_reward", 0),
                    "profit_potential": best_short.get("profit_potential", 0),
                    "rationale": best_short.get("rationale", ""),
                    "formatted_time": formatted_time,
                    # Extract time estimates from range object
                    "tp_hours": best_short.get("tp_hours", 0),
                    "sl_hours": best_short.get("sl_hours", 0),
                    "tp_range": best_short.get("tp_range", ""),
                    "sl_range": best_short.get("sl_range", ""),
                    "duration_confidence": best_short.get("duration_confidence", 0.5)
                }
                
                # Validate the trade
                if trade["entry_price"] > 0 and trade["target_price"] > 0 and trade["stop_price"] > 0:
                    trades.append(trade)
    
    # 2. SECOND PRIORITY: Check price_targets.ranges
    elif "price_targets" in data and "ranges" in data["price_targets"] and data["price_targets"]["ranges"]:
        ranges = data["price_targets"]["ranges"]
        source = "Range"
        
        # Split into long and short trades
        long_ranges = [r for r in ranges if r.get("direction") == "long"]
        short_ranges = [r for r in ranges if r.get("direction") == "short"]
        
        # Get best long trade (highest confidence)
        if long_ranges:
            best_long = sorted(long_ranges, key=lambda x: x.get("confidence", 0), reverse=True)[0]
            
            entry_price = best_long.get("entry_price", best_long.get("entry", 0))
            if entry_price > 0:
                trade = {
                    "direction": "long",
                    "entry_price": entry_price,
                    "target_price": best_long.get("take_profit", 0),
                    "stop_price": best_long.get("stop_loss", 0),
                    "current_price": current_price,
                    "confidence": best_long.get("confidence", 0.5),
                    "source": source,
                    "asset": asset,
                    "risk_reward": best_long.get("risk_reward", 0),
                    "profit_potential": best_long.get("profit_potential", 0),
                    "rationale": best_long.get("rationale", ""),
                    "formatted_time": formatted_time,
                    # Extract time estimates from range object
                    "tp_hours": best_long.get("tp_hours", 0),
                    "sl_hours": best_long.get("sl_hours", 0),
                    "tp_range": best_long.get("tp_range", ""),
                    "sl_range": best_long.get("sl_range", ""),
                    "duration_confidence": best_long.get("duration_confidence", 0.5)
                }
                
                # Validate the trade
                if trade["entry_price"] > 0 and trade["target_price"] > 0 and trade["stop_price"] > 0:
                    trades.append(trade)
        
        # Get best short trade (highest confidence)
        if short_ranges:
            best_short = sorted(short_ranges, key=lambda x: x.get("confidence", 0), reverse=True)[0]
            
            entry_price = best_short.get("entry_price", best_short.get("entry", 0))
            if entry_price > 0:
                trade = {
                    "direction": "short",
                    "entry_price": entry_price,
                    "target_price": best_short.get("take_profit", 0),
                    "stop_price": best_short.get("stop_loss", 0),
                    "current_price": current_price,
                    "confidence": best_short.get("confidence", 0.5),
                    "source": source,
                    "asset": asset,
                    "risk_reward": best_short.get("risk_reward", 0),
                    "profit_potential": best_short.get("profit_potential", 0),
                    "rationale": best_short.get("rationale", ""),
                    "formatted_time": formatted_time,
                    # Extract time estimates from range object
                    "tp_hours": best_short.get("tp_hours", 0),
                    "sl_hours": best_short.get("sl_hours", 0),
                    "tp_range": best_short.get("tp_range", ""),
                    "sl_range": best_short.get("sl_range", ""),
                    "duration_confidence": best_short.get("duration_confidence", 0.5)
                }
                
                # Validate the trade
                if trade["entry_price"] > 0 and trade["target_price"] > 0 and trade["stop_price"] > 0:
                    trades.append(trade)
    
    # 2. SECOND PRIORITY: Check long_targets and short_targets arrays
    elif "price_targets" in data and ("long_targets" in data["price_targets"] or "short_targets" in data["price_targets"]):
        # Process long targets
        if "long_targets" in data["price_targets"] and data["price_targets"]["long_targets"]:
            long_targets = data["price_targets"]["long_targets"]
            source = "Long Target"
            
            for target in long_targets:
                entry_price = target.get("entry_price", 0)
                if entry_price <= 0:
                    continue
                    
                trade = {
                    "direction": "long",
                    "entry_price": entry_price,
                    "target_price": target.get("take_profit", 0),
                    "stop_price": target.get("stop_loss", 0),
                    "confidence": target.get("confidence", 0),
                    "trigger_probability": target.get("trigger_probability", 0),
                    "risk_reward": target.get("risk_reward", 0),
                    "size": target.get("size", 0),
                    "rationale": target.get("rationale", ""),
                    "source": source,
                    "current_price": current_price,
                    "asset": asset,
                    "formatted_time": formatted_time,
                    # Extract time estimates if available
                    "tp_hours": 0,
                    "sl_hours": 0,
                    "tp_range": "",
                    "sl_range": "",
                    "duration_confidence": 0.5
                }
                
                # Look for time estimates in 'ranges' that match this target
                if "ranges" in data["price_targets"]:
                    for range_item in data["price_targets"]["ranges"]:
                        if range_item.get("direction") == "long" and abs(range_item.get("entry", 0) - entry_price) < 0.00001:
                            # Found matching range, extract time data
                            trade["tp_hours"] = range_item.get("tp_hours", 0)
                            trade["sl_hours"] = range_item.get("sl_hours", 0)
                            trade["tp_range"] = range_item.get("tp_range", "")
                            trade["sl_range"] = range_item.get("sl_range", "")
                            trade["duration_confidence"] = range_item.get("duration_confidence", 0.5)
                            break
                trades.append(trade)
        
        # Process short targets
        if "short_targets" in data["price_targets"] and data["price_targets"]["short_targets"]:
            short_targets = data["price_targets"]["short_targets"]
            source = "Short Target"
            
            for target in short_targets:
                entry_price = target.get("entry_price", 0)
                if entry_price <= 0:
                    continue
                    
                trade = {
                    "direction": "short",
                    "entry_price": entry_price,
                    "target_price": target.get("take_profit", 0),
                    "stop_price": target.get("stop_loss", 0),
                    "confidence": target.get("confidence", 0),
                    "trigger_probability": target.get("trigger_probability", 0),
                    "risk_reward": target.get("risk_reward", 0),
                    "size": target.get("size", 0),
                    "rationale": target.get("rationale", ""),
                    "source": source,
                    "current_price": current_price,
                    "asset": asset,
                    "formatted_time": formatted_time,
                    # Extract time estimates if available
                    "tp_hours": 0,
                    "sl_hours": 0,
                    "tp_range": "",
                    "sl_range": "",
                    "duration_confidence": 0.5
                }
                
                # Look for time estimates in 'ranges' that match this target
                if "ranges" in data["price_targets"]:
                    for range_item in data["price_targets"]["ranges"]:
                        if range_item.get("direction") == "short" and abs(range_item.get("entry", 0) - entry_price) < 0.00001:
                            # Found matching range, extract time data
                            trade["tp_hours"] = range_item.get("tp_hours", 0)
                            trade["sl_hours"] = range_item.get("sl_hours", 0)
                            trade["tp_range"] = range_item.get("tp_range", "")
                            trade["sl_range"] = range_item.get("sl_range", "")
                            trade["duration_confidence"] = range_item.get("duration_confidence", 0.5)
                            break
                trades.append(trade)
    
    # 3. THIRD PRIORITY: Check summary.primary_recommendation if we still have no trades
    elif "summary" in data and "primary_recommendation" in data["summary"]:
        rec = data["summary"]["primary_recommendation"]
        direction = rec.get("direction")
        
        # Only use if we have a direction and confidence
        if direction and rec.get("confidence", 0) > 0:
            # We might not have specific price levels, so estimate based on current price
            source = "Primary Recommendation"
            confidence = rec.get("confidence", 0)
            
            # Use explicit values if available
            entry_price = rec.get("entry_price")
            target_price = rec.get("target_price")
            stop_loss = rec.get("stop_loss")
            
            # For missing values, make reasonable estimates
            if not entry_price or entry_price <= 0:
                # Use current price as fallback
                entry_price = current_price
            
            if not target_price or target_price <= 0:
                # Estimate target price based on direction and confidence
                if direction.lower() == "long":
                    target_price = entry_price * (1 + 0.02 * confidence)  # 2% per 0.1 confidence
                else:
                    target_price = entry_price * (1 - 0.02 * confidence)  # 2% per 0.1 confidence
            
            if not stop_loss or stop_loss <= 0:
                # Estimate stop loss
                if direction.lower() == "long":
                    stop_loss = entry_price * 0.98  # 2% below entry
                else:
                    stop_loss = entry_price * 1.02  # 2% above entry
            
            # Initialize time-related fields with default values
            tp_hours = rec.get("tp_hours", 0)
            sl_hours = rec.get("sl_hours", 0)
            tp_range = rec.get("tp_range", "")
            sl_range = rec.get("sl_range", "")
            duration_confidence = rec.get("duration_confidence", 0.5)
            
            # Check in ta_price_targets.ranges - THIS IS THE MAIN LOCATION FOR TIME DATA
            if "ta_price_targets" in data and "ranges" in data["ta_price_targets"] and data["ta_price_targets"]["ranges"]:
                for range_item in data["ta_price_targets"]["ranges"]:
                    if range_item.get("direction") == direction.lower():
                        # Use range values from ta_price_targets
                        tp_hours = range_item.get("tp_hours", tp_hours)
                        sl_hours = range_item.get("sl_hours", sl_hours)
                        tp_range = range_item.get("tp_range", tp_range)
                        sl_range = range_item.get("sl_range", sl_range)
                        duration_confidence = range_item.get("duration_confidence", duration_confidence)
                        break
            
            # Fallback 1: Check price_targets.ranges
            if not tp_range and "price_targets" in data and "ranges" in data["price_targets"] and data["price_targets"]["ranges"]:
                for range_item in data["price_targets"]["ranges"]:
                    if range_item.get("direction") == direction.lower():
                        tp_hours = range_item.get("tp_hours", tp_hours)
                        sl_hours = range_item.get("sl_hours", sl_hours)
                        tp_range = range_item.get("tp_range", tp_range)
                        sl_range = range_item.get("sl_range", sl_range)
                        duration_confidence = range_item.get("duration_confidence", duration_confidence)
                        break
                        
            # Fallback 2: Check summary.ranges
            if not tp_range and "summary" in data and "ranges" in data["summary"]:
                for range_item in data["summary"]["ranges"]:
                    if range_item.get("direction") == direction.lower():
                        tp_hours = range_item.get("tp_hours", tp_hours)
                        sl_hours = range_item.get("sl_hours", sl_hours)
                        tp_range = range_item.get("tp_range", tp_range)
                        sl_range = range_item.get("sl_range", sl_range)
                        duration_confidence = range_item.get("duration_confidence", duration_confidence)
                        break
                        
            trade = {
                "direction": direction,
                "entry_price": entry_price,
                "target_price": target_price,
                "stop_price": stop_loss,
                "confidence": confidence,
                "rationale": rec.get("reasoning", ""),
                "source": source,
                "current_price": current_price,
                "asset": asset,
                "formatted_time": formatted_time,
                # Add time range fields
                "tp_hours": tp_hours,
                "sl_hours": sl_hours,
                "tp_range": tp_range,
                "sl_range": sl_range,
                "duration_confidence": duration_confidence
            }
            trades.append(trade)
    
    # If we couldn't find any trades through the standard paths, return empty
    if not trades:
        return []
    
    # Add asset and timestamp info to all trades
    timestamp_str = get_timestamp_from_filename(file_path)
    formatted_time, _ = format_timestamp(timestamp_str) if timestamp_str else ("Unknown", None)
    
    # Further process each trade to add derived metrics
    for trade in trades:
        # Add support/resistance data to each trade
        if not "support_levels" in trade and len(support_levels) > 0:
            trade["support_levels"] = support_levels
        if not "resistance_levels" in trade and len(resistance_levels) > 0:
            trade["resistance_levels"] = resistance_levels
        # Calculate potential profit percentage
        entry_price = trade.get("entry_price", 0)
        target_price = trade.get("target_price", 0)
        stop_price = trade.get("stop_price", 0)
        
        # Skip invalid trades
        if not entry_price or entry_price <= 0:
            continue
            
        # Add asset and timestamp if not already present
        trade["asset"] = asset
        trade["timestamp"] = formatted_time
        trade["current_price"] = current_price
            
        # Calculate profit and risk percentages
        if entry_price and target_price and trade.get("direction"):
            if trade["direction"].lower() == "long":
                profit_pct = ((target_price / entry_price) - 1) * 100 if entry_price else 0
                risk_pct = ((entry_price / stop_price) - 1) * 100 if stop_price and stop_price > 0 else 0
            else:  # short
                profit_pct = ((entry_price / target_price) - 1) * 100 if target_price else 0
                risk_pct = ((stop_price / entry_price) - 1) * 100 if stop_price and stop_price > 0 else 0
        else:
            profit_pct = 0
            risk_pct = 0
        
        # Add calculated metrics
        trade["profit_potential"] = profit_pct
        trade["risk_pct"] = risk_pct
        
        # Use provided risk/reward or calculate it
        if "risk_reward" not in trade or not trade["risk_reward"]:
            trade["risk_reward"] = abs(profit_pct / risk_pct) if risk_pct else 0
            
        # Calculate entry distance from current price
        trade["entry_distance"] = abs((entry_price / current_price - 1) * 100) if current_price > 0 else 0
        
        # Ensure direction is uppercase
        if "direction" in trade:
            trade["direction"] = trade["direction"].upper()
        
    # Filter out any trades with invalid values
    valid_trades = []
    for trade in trades:
        # Basic validation
        if trade.get("entry_price", 0) <= 0 or trade.get("target_price", 0) <= 0:
            continue
            
        # Make sure profit calculation is reasonable
        if abs(trade.get("profit_potential", 0)) > 100:
            continue
            
        # Ensure non-negative risk_reward
        if trade.get("risk_reward", 0) < 0:
            continue
            
        valid_trades.append(trade)
    
    return valid_trades

