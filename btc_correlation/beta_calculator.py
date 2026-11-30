#!/usr/bin/env python
"""
Crypto Beta Calculator
---------------------
Calculates beta coefficients for altcoins relative to BTC,
segmented by volatility regimes.
"""

import numpy as np
import pandas as pd
import os
import json
from datetime import datetime, timedelta

class CryptoBetaCalculator:
    def __init__(self, debug=False):
        self.debug = debug
        
    @staticmethod
    def _estimate_beta(frame):
        """Return None for insufficient, nonfinite or constant benchmark returns."""
        if len(frame) < 5:
            return None
        alt = frame["alt_return"].to_numpy(dtype=float)
        btc = frame["btc_return"].to_numpy(dtype=float)
        if not (np.isfinite(alt).all() and np.isfinite(btc).all()):
            return None
        matrix = np.cov(alt, btc, ddof=1)
        variance = matrix[1, 1]
        if not np.isfinite(variance) or variance <= np.finfo(float).eps:
            return None
        beta = float(matrix[0, 1] / variance)
        return beta if np.isfinite(beta) else None

    def calculate_beta(self, btc_prices, altcoin_prices, asset_symbol, volatility_regime=None):
        """Estimate aligned daily-return beta with explicit fallback provenance."""
        names = ("HIGH", "MEDIUM", "LOW")
        current = volatility_regime if volatility_regime in names else "MEDIUM"
        result = {
            "asset": asset_symbol,
            "timestamp": datetime.now().isoformat(),
            "schema_version": 2,
            "regimes": dict.fromkeys(names, 0.0),
            "regime_sample_counts": dict.fromkeys(names, 0),
            "regime_sources": dict.fromkeys(names, "unavailable"),
            "current_regime": current,
            "current_beta": 0.0,
            "beta_available": False,
            "sample_count": 0,
        }
        try:
            btc_daily = btc_prices.get("1d", pd.DataFrame())
            alt_daily = altcoin_prices.get("1d", pd.DataFrame())
            if "close" not in btc_daily or "close" not in alt_daily:
                return result

            def closes(frame):
                values = pd.to_numeric(frame["close"], errors="coerce")
                return values[~values.index.duplicated(keep="last")].sort_index()

            combined = pd.concat([closes(btc_daily).rename("btc"),
                                  closes(alt_daily).rename("alt")], axis=1, join="inner")
            combined = combined.where(np.isfinite(combined) & (combined > 0))
            returns = combined.pct_change(fill_method=None).rename(
                columns={"btc": "btc_return", "alt": "alt_return"})
            returns = returns.replace([np.inf, -np.inf], np.nan).dropna()
            result["sample_count"] = len(returns)
            pooled = self._estimate_beta(returns)
            if pooled is None:
                return result

            # A pooled estimate is valid when a regime lacks enough observations.
            result["regimes"] = dict.fromkeys(names, pooled)
            result["regime_sources"] = dict.fromkeys(names, "pooled")
            segmented = returns.assign(volatility=returns["btc_return"].rolling(30).std()).dropna()
            if not segmented.empty:
                low = segmented["volatility"].quantile(0.3)
                high = segmented["volatility"].quantile(0.7)
                if low < high:
                    groups = {
                        "LOW": segmented[segmented["volatility"] <= low],
                        "MEDIUM": segmented[(segmented["volatility"] > low) & (segmented["volatility"] < high)],
                        "HIGH": segmented[segmented["volatility"] >= high],
                    }
                    for name, group in groups.items():
                        result["regime_sample_counts"][name] = len(group)
                        estimate = self._estimate_beta(group)
                        if estimate is not None:
                            result["regimes"][name] = estimate
                            result["regime_sources"][name] = "regime"
            result["current_beta"] = result["regimes"][current]
            result["beta_available"] = True
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            if self.debug:
                print(f"Error calculating beta: {exc}")
        return result

    def cache_beta_data(self, beta_data, asset_symbol):
        """Save beta data to cache"""
        try:
            cache_dir = os.path.join("price_data", "beta_cache")
            os.makedirs(cache_dir, exist_ok=True)
            
            cache_file = os.path.join(cache_dir, f"{asset_symbol}_beta.json")
            
            with open(cache_file, 'w') as f:
                json.dump(beta_data, f, indent=2)
                
            if self.debug:
                print(f"Cached beta data for {asset_symbol}")
                
            return True
        except Exception as e:
            if self.debug:
                print(f"Error caching beta data: {e}")
            return False
            
    def load_cached_beta_data(self, asset_symbol):
        """Load beta data from cache"""
        try:
            cache_file = os.path.join("price_data", "beta_cache", f"{asset_symbol}_beta.json")
            
            if not os.path.exists(cache_file):
                return None
                
            # Check if file is not too old (less than 24 hours)
            file_age = datetime.now() - datetime.fromtimestamp(os.path.getmtime(cache_file))
            if file_age > timedelta(hours=24):
                return None
                
            with open(cache_file, 'r') as f:
                beta_data = json.load(f)
            if beta_data.get("schema_version") != 2:
                return None
                
            if self.debug:
                print(f"Loaded cached beta data for {asset_symbol}")
                
            return beta_data
        except Exception as e:
            if self.debug:
                print(f"Error loading cached beta data: {e}")
            return None
