"""Independent reversal evidence; never interpret the output as a win probability."""
import math


def finite(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def classify_entry(direction, entry, current):
    entry, current = finite(entry), finite(current)
    if direction not in ("long", "short") or entry is None or current is None or min(entry, current) <= 0 or entry == current:
        return None
    passive = entry < current if direction == "long" else entry > current
    return "passive_limit" if passive else "breakout_candidate"


def assess_reversal(direction, entry, cluster, context):
    """Rank only observed support/resistance and visible depth; track approach trend separately.

    Static liquidity can disappear, and proximity to a level does not prove a
    reversal. Missing observations are not treated as neutral or invented.
    """
    entry = finite(entry)
    if entry is None or entry <= 0 or direction not in ("long", "short"):
        return {"score": None, "observed_factors": {}}
    context = context or {}
    depth = finite(cluster.get("nearby_depth_ratio"))
    sr = context.get("support_resistance", {})
    key = "observed_support_levels" if direction == "long" else "observed_resistance_levels"
    levels = [p for value in sr.get(key, []) if (p := finite(value)) is not None and p > 0]
    factors = {}
    if depth is not None and depth >= 0:
        factors["visible_depth_coverage"] = min(1.0, depth / 2)
    if levels:
        nearest = min(abs(p - entry) / entry for p in levels)
        atr = finite(context.get("volatility", {}).get("atr_percent"))
        tolerance = max(.005, atr or .005)
        factors["technical_proximity"] = max(0.0, 1 - nearest / tolerance)
    trend = context.get("trend", {})
    expected = "BEARISH" if direction == "long" else "BULLISH"
    approach = trend.get("direction") == expected if trend.get("direction") else None
    # Require both kinds of evidence to rank a candidate; do not treat missing data as confirmation.
    score = sum(factors.values()) / len(factors) if len(factors) == 2 else None
    return {"score": score, "observed_factors": factors, "approaching_trend": approach,
            "status": "candidate_only" if score is not None else "insufficient_evidence"}
