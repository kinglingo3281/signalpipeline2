"""Filesystem access for archived analysis and signal selection."""
import os
import re
import json
import fnmatch
from datetime import datetime, timedelta
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_data_directory(data_subdir="data/visualizations"):
    """Get the data directory with fallback paths for pre/post move scenarios"""
    possible_paths = [
        os.path.join(PROJECT_ROOT, data_subdir),  # After move using PROJECT_ROOT
        os.path.join(os.path.dirname(os.path.abspath(__file__)), data_subdir),  # Current directory
        data_subdir  # Relative path as fallback
    ]
    
    for path in possible_paths:
        if os.path.exists(path):
            return path
    
    # If no valid path found, return default and ensure it exists
    default_path = os.path.join(PROJECT_ROOT, data_subdir)
    os.makedirs(default_path, exist_ok=True)
    return default_path

def find_trade_signal_files(data_dir="data/sim_trades"):
    """Find all trade signal files, sorted by timestamp (newest first)"""
    try:
        actual_dir = get_data_directory(data_dir)
        files = [f for f in os.listdir(actual_dir) if f.startswith("trade_signals_") and f.endswith(".json")]
        files = sorted(files, reverse=True)
        files = [os.path.join(actual_dir, f) for f in files]
        return files
    except FileNotFoundError:
        print(f"Warning: Directory {actual_dir} not found")
        return []

def load_trade_signals_from_file(filepath):
    """Load trade signals from a trade signal file"""
    try:
        with open(filepath, 'r') as f:
            data = json.load(f)
            
        # Extract trades from the file
        trades = []
        if isinstance(data, list):
            for trade_obj in data:
                if isinstance(trade_obj, dict) and 'raw_data' in trade_obj:
                    raw_data = trade_obj['raw_data']
                    # Ensure all required fields are present
                    if all(key in raw_data for key in ['asset', 'direction', 'entry_price', 'target_price', 'stop_price']):
                        trades.append(raw_data)
        
        return trades
    except Exception as e:
        print(f"Error loading trade signals from {filepath}: {e}")
        return []

def find_analysis_files(asset, data_dir="data/visualizations", include_btc_correlation=False):
    """Find all enhanced analysis files for an asset, sorted by timestamp (newest first)"""
    import re
    files = []
    try:
        actual_dir = get_data_directory(data_dir)
        if not os.path.exists(actual_dir):
            return files
        
        # Pattern to match timestamped files: {ASSET}_enhanced_analysis_{TIMESTAMP}.json
        pattern = re.compile(f"{re.escape(asset)}_enhanced_analysis_\\d{{8}}_\\d{{6}}\\.json$")
        
        # Find all matching files
        for filename in os.listdir(actual_dir):
            if pattern.match(filename):
                files.append(os.path.join(actual_dir, filename))
        
        # Sort by timestamp (newest first) using existing get_timestamp_from_filename
        files = sorted(files, key=get_timestamp_from_filename, reverse=True)
        return files
    except Exception as e:
        print(f"Error finding analysis files for {asset}: {e}")
        return []

def get_timestamp_from_filename(filename):
    """Extract timestamp from filename or return None if no timestamp"""
    match = re.search(r"(\d{8}_\d{6})\.json$", filename)
    if match:
        return match.group(1)
    return None

def format_timestamp(timestamp_str):
    """Format timestamp string to a readable date/time"""
    if not timestamp_str:
        return "Unknown", None
    
    try:
        # Handle our custom timestamp format (YYYYMMDD_HHMMSS)
        if isinstance(timestamp_str, str) and re.match(r"\d{8}_\d{6}", timestamp_str):
            dt = datetime.strptime(timestamp_str, "%Y%m%d_%H%M%S")
            return dt.strftime("%Y-%m-%d %H:%M:%S"), dt
        
        # Default format attempt
        return timestamp_str, None
    except:
        return timestamp_str, None

def load_enhanced_analysis(file_path):
    """Load enhanced analysis data from a specific file"""
    try:
        with open(file_path, 'r') as f:
            data = json.load(f)
        return data
    except Exception as e:
        print(f"Error loading {file_path}: {e}")
        return None

def is_recent_file(file_path, max_hours_old=5):
    """Check if a file is recent (within specified hours)"""
    timestamp_str = get_timestamp_from_filename(file_path)
    if not timestamp_str:
        return False
    
    _, timestamp_dt = format_timestamp(timestamp_str)
    if not timestamp_dt:
        return False
    
    # Check if the timestamp is within the specified hours
    cutoff_time = datetime.now() - timedelta(hours=max_hours_old)
    return timestamp_dt > cutoff_time

def get_sr_data_for_asset(asset, data_dir="data/visualizations"):
    """Get support/resistance data for a specific asset"""
    # Use absolute path construction like in test_sr_expanded.py
    analysis_dir = get_data_directory(data_dir)
    asset_files = find_analysis_files(asset, analysis_dir)
    if not asset_files:
        return [], []  # No files found
    
    # Try to sort by timestamp from filename first (like in test_sr_expanded.py)
    timestamped_files = [(f, get_timestamp_from_filename(f)) for f in asset_files]
    valid_timestamped = [(f, ts) for f, ts in timestamped_files if ts]
    
    if valid_timestamped:
        # Sort by timestamp (newest first)
        newest_file = sorted(valid_timestamped, key=lambda x: x[1], reverse=True)[0][0]
    else:
        # Fallback to file modification time
        newest_file = sorted(asset_files, key=os.path.getmtime, reverse=True)[0]
    
    try:
        with open(newest_file, "r") as f:
            analysis_data = json.load(f)
        support, resistance = get_sr_data(analysis_data)
        return support, resistance
    except Exception as e:
        print(f"Error loading S/R data for {asset}: {str(e)}")
        return [], []

def get_sr_data(analysis_data):
    """Extract support/resistance data from the nested JSON structure"""
    support_levels = []
    resistance_levels = []
    
    # Helper function to extract levels with key name flexibility
    def extract_sr_levels(sr_data):
        # Try "support_levels" and "resistance_levels" first (used in test_sr_expanded.py)
        s_levels = sr_data.get("support_levels", [])
        r_levels = sr_data.get("resistance_levels", [])
        
        # If empty, try "support" and "resistance" as fallback
        if not s_levels:
            s_levels = sr_data.get("support", [])
        if not r_levels:
            r_levels = sr_data.get("resistance", [])
            
        return s_levels, r_levels
    
    # Check primary path in enhanced_summary
    if "price_targets" in analysis_data and "enhanced_summary" in analysis_data["price_targets"] and \
       "market_context" in analysis_data["price_targets"]["enhanced_summary"] and \
       "support_resistance" in analysis_data["price_targets"]["enhanced_summary"]["market_context"]:
        sr_data = analysis_data["price_targets"]["enhanced_summary"]["market_context"]["support_resistance"]
        support_levels, resistance_levels = extract_sr_levels(sr_data)
        if support_levels or resistance_levels:
            return support_levels, resistance_levels
    
    # Check direct support_resistance object
    if "support_resistance" in analysis_data:
        sr_data = analysis_data["support_resistance"]
        support_levels, resistance_levels = extract_sr_levels(sr_data)
        if support_levels or resistance_levels:
            return support_levels, resistance_levels
    
    # Check in market_context
    if "market_context" in analysis_data and "support_resistance" in analysis_data["market_context"]:
        sr_data = analysis_data["market_context"]["support_resistance"]
        support_levels, resistance_levels = extract_sr_levels(sr_data)
        if support_levels or resistance_levels:
            return support_levels, resistance_levels
    
    # Check other common paths
    if "summary" in analysis_data and "market_context" in analysis_data["summary"] and \
       "support_resistance" in analysis_data["summary"]["market_context"]:
        sr_data = analysis_data["summary"]["market_context"]["support_resistance"]
        support_levels, resistance_levels = extract_sr_levels(sr_data)
        if support_levels or resistance_levels:
            return support_levels, resistance_levels
    
    return [], []

def get_available_assets(data_dir="data/sim_trades"):
    """Get a list of all available assets with trade signal files"""
    assets = set()
    try:
        # Get the actual directory using fallback paths
        actual_dir = get_data_directory(data_dir)
        files = os.listdir(actual_dir)
        for filename in files:
            if filename.endswith("_liquidation_analysis.json"):
                asset = filename.split("_liquidation_analysis.json")[0]
                assets.add(asset)
        return sorted(list(assets))
    except Exception as e:
        print(f"Error listing assets: {e}")
        return []

