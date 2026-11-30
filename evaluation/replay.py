"""Evaluate timestamped candidates against subsequent OHLC bars, offline.

Inputs are frozen signals and future candles; this does not regenerate historical
signals from current data. Ambiguous OHLC sequences are excluded from resolved
trade metrics. Results are idealized, not executable return estimates.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path


def instant(value):
    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return value.astimezone(timezone.utc)


def number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("prices and scores must be finite")
    return value


def parse_bars(rows):
    """Timestamp denotes bar OPEN; end is exclusive; no overlapping bars."""
    result = []
    for row in rows:
        start, end = instant(row["start"]), instant(row["end"])
        o, h, l, c = (number(row[k]) for k in ("open", "high", "low", "close"))
        if not (start < end and 0 < l <= min(o, c) <= max(o, c) <= h):
            raise ValueError("invalid candle")
        result.append((start, end, o, h, l, c))
    result.sort(key=lambda x: x[0])
    if any(a[1] > b[0] for a, b in zip(result, result[1:])):
        raise ValueError("overlapping candle intervals")
    return result


def evaluate_signal(signal, bars, horizon_hours=24, round_trip_fee_bps=0, max_start_delay_seconds=0):
    generated = instant(signal["generated_at"])
    max_delay = number(max_start_delay_seconds)
    if max_delay < 0:
        raise ValueError("invalid start delay")
    # Optional delayed-entry experiment: start at the next complete candle only.
    # This evaluates a different entry window, never the missing partial candle.
    start = next((b[0] for b in bars if generated <= b[0] <= generated + timedelta(seconds=max_delay)), generated)
    deadline = start + timedelta(hours=number(horizon_hours))
    round_trip_fee_bps = number(round_trip_fee_bps)
    if deadline <= start or round_trip_fee_bps < 0:
        raise ValueError("invalid horizon or fee")
    side = signal["direction"]
    strategy = signal["strategy"]
    mode = signal["entry_mode"]
    if side not in ("long", "short") or mode not in ("passive_limit", "breakout_candidate"):
        raise ValueError("unsupported direction or entry mode")
    if strategy not in ("liquidation_reversal", "liquidation_continuation"):
        raise ValueError("unsupported strategy")
    entry, stop, take = (number(signal[k]) for k in ("entry_price", "stop_loss", "take_profit"))
    if not (0 < stop < entry < take if side == "long" else 0 < take < entry < stop):
        raise ValueError("invalid trade geometry")
    # Exclude partially elapsed bars so pre-signal price moves cannot trigger a fill.
    selected = [b for b in bars if b[0] >= start and b[1] <= deadline]
    continuous = bool(selected) and selected[0][0] == start and selected[-1][1] == deadline
    continuous = continuous and all(a[1] == b[0] for a, b in zip(selected, selected[1:]))
    out = {"id": signal.get("id"), "asset": signal["asset"], "strategy": strategy,
           "generated_at": generated.isoformat(), "evaluation_start": start.isoformat(),
           "start_delay_seconds": (start-generated).total_seconds(), "horizon_end": deadline.isoformat(),
           "entry_mode": mode, "direction": side, "complete_horizon": continuous,
           "entry_touched": None, "outcome": "insufficient_data", "net_return": None}
    score = signal.get("trigger_probability")
    if score is not None:
        score = number(score)
        if not 0 <= score <= 1:
            raise ValueError("trigger score outside [0,1]")
    out["trigger_score"] = score
    if not continuous:
        return out

    long = side == "long"
    # Buy limits and sell stops trigger on downward movement, and vice versa.
    upward_entry = (long and mode == "breakout_candidate") or (not long and mode == "passive_limit")
    filled = False
    for _, _, o, h, l, c in selected:
        hit_stop = l <= stop if long else h >= stop
        hit_take = h >= take if long else l <= take
        if not filled:
            touched = h >= entry if upward_entry else l <= entry
            if not touched:
                continue
            out["entry_touched"] = True
            # Opening beyond the entry is a gap: actual fill price is uncertain.
            if (upward_entry and o > entry) or (not upward_entry and o < entry):
                out["outcome"] = "ambiguous_gap_entry"
                return out
            filled = True
            # Bar highs/lows do not establish whether exit happened after entry.
            if hit_stop or hit_take:
                out["outcome"] = "ambiguous_entry_bar"
                return out
            continue
        if (long and o < stop) or (not long and o > stop) or (long and o > take) or (not long and o < take):
            out["outcome"] = "ambiguous_gap_exit"
            return out
        if hit_stop and hit_take:
            out["outcome"] = "ambiguous_exit_bar"
            return out
        if hit_stop or hit_take:
            price = stop if hit_stop else take
            gross = (price / entry - 1) * (1 if long else -1)
            out["outcome"] = "stop" if hit_stop else "target"
            out["net_return"] = gross - round_trip_fee_bps / 10000
            return out
    out["entry_touched"] = filled
    out["outcome"] = "open_at_horizon" if filled else "not_triggered"
    return out


def summarize(results):
    counts = Counter(r["outcome"] for r in results)
    resolved = [r for r in results if r["net_return"] is not None]
    calibration = [(r["trigger_score"], float(r["entry_touched"])) for r in results
                   if r["trigger_score"] is not None and r["entry_touched"] is not None]
    reliability = []
    for index in range(5):
        group = [(p, y) for p, y in calibration if min(4, int(p * 5)) == index]
        if group:
            reliability.append({"bin": [index / 5, (index + 1) / 5], "n": len(group),
                                "mean_score": sum(p for p, _ in group) / len(group),
                                "entry_touch_rate": sum(y for _, y in group) / len(group)})
    return {"candidate_count": len(results), "outcomes": dict(counts),
            "resolved_count": len(resolved),
            "resolved_target_rate": sum(r["outcome"] == "target" for r in resolved) / len(resolved) if resolved else None,
            "mean_resolved_net_return": sum(r["net_return"] for r in resolved) / len(resolved) if resolved else None,
            "entry_score_sample_count": len(calibration),
            "entry_score_brier": sum((p - y) ** 2 for p, y in calibration) / len(calibration) if calibration else None,
            "entry_score_reliability": reliability}


def run(dataset, horizon_hours=24, round_trip_fee_bps=0, max_start_delay_seconds=0):
    bars = {asset: parse_bars(rows) for asset, rows in dataset["bars"].items()}
    results = [evaluate_signal(signal, bars.get(signal["asset"], []), horizon_hours, round_trip_fee_bps, max_start_delay_seconds)
               for signal in dataset["signals"]]
    return {"dataset_kind": dataset.get("dataset_kind", "unspecified"),
            "horizon_hours": horizon_hours, "round_trip_fee_bps": round_trip_fee_bps,
            "max_start_delay_seconds": max_start_delay_seconds,
            "overall": summarize(results),
            "by_strategy": {strategy: summarize([r for r in results if r["strategy"] == strategy])
                            for strategy in sorted({r["strategy"] for r in results})},
            "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--horizon-hours", type=float, default=24)
    parser.add_argument("--fee-bps", type=float, default=0)
    parser.add_argument("--max-start-delay-seconds", type=float, default=0)
    args = parser.parse_args()
    print(json.dumps(run(json.loads(args.dataset.read_text()), args.horizon_hours, args.fee_bps, args.max_start_delay_seconds),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
