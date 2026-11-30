import pytest
from utils import price_targeting as targeting


@pytest.mark.parametrize("direction,side,entry,stop,take", [
    ("long", "short", 104, 102, 106),
    ("short", "long", 96, 98, 94),
])
def test_continuation_range_preserves_liquidation_side(direction, side, entry, stop, take, monkeypatch):
    monkeypatch.setattr(targeting, "estimate_liquidation_trade_duration", lambda **kw: {})
    target = {"entry_price": entry, "stop_loss": stop, "take_profit": take}
    risk = {"long_cascade": {"probability": .3}, "short_cascade": {"probability": .7},
            "dominant_direction": side, "overall_probability": .7}
    ranges = targeting.generate_trading_ranges([target] if direction == "long" else [],
                                               [target] if direction == "short" else [], risk, 100)
    assert ranges[0]["direction"] == direction
    assert ranges[0]["liquidation_side"] == side
    assert ranges[0]["cascade_probability"] == risk[f"{side}_cascade"]["probability"]


def test_both_strategies_use_distinct_cluster_mappings(monkeypatch):
    calls = []
    clusters = {"long_clusters": [{"center_price": 95}], "short_clusters": [{"center_price": 105}]}
    risk = {"long_cascade": {"probability": .3}, "short_cascade": {"probability": .7}}
    def record(cluster, cascade, current_price, target_direction, market_context=None, asset="UNKNOWN", debug=False):
        calls.append((cluster, cascade, target_direction, asset, debug))
        return []
    monkeypatch.setattr(targeting, "generate_directional_targets", record)
    monkeypatch.setattr(targeting, "get_market_context", None)
    targeting.generate_price_targets(clusters, risk, 100, "TEST", True)
    targeting.generate_ta_price_targets(clusters, risk, 100, "TEST", True)
    assert calls == [
        (clusters["short_clusters"], risk["short_cascade"], "long", "TEST", True),
        (clusters["long_clusters"], risk["long_cascade"], "short", "TEST", True),
        (clusters["long_clusters"], risk["long_cascade"], "long", "TEST", True),
        (clusters["short_clusters"], risk["short_cascade"], "short", "TEST", True),
    ]


def test_invalid_trade_geometry_is_rejected():
    assert targeting.valid_trade_geometry({"entry_price": 100, "stop_loss": 98, "take_profit": 103}, "long")
    assert not targeting.valid_trade_geometry({"entry_price": 100, "stop_loss": 101, "take_profit": 103}, "long")
    assert not targeting.valid_trade_geometry({"entry_price": 100, "stop_loss": 102, "take_profit": 103}, "short")
    assert not targeting.valid_trade_geometry({"entry_price": 100, "stop_loss": 98, "take_profit": float("nan")}, "long")


def test_reversal_path_uses_loaded_market_context(monkeypatch):
    sentinel = object()
    contexts = []
    def record(*args, **kwargs):
        contexts.append(kwargs["market_context"])
        return []
    monkeypatch.setattr(targeting, "get_market_context", lambda *args: sentinel)
    monkeypatch.setattr(targeting, "generate_directional_targets", record)
    targeting.generate_ta_price_targets({}, {}, 100, "TEST")
    assert contexts == [sentinel, sentinel]
