import pytest
from analysis.orderbook_scenarios import simulate_direction, walk_book


def test_walk_distinguishes_average_and_marginal_price():
    book = {"asks": [{"price": 101, "size": 10}, {"price": 102, "size": 10}, {"price": 103, "size": 10}]}
    result = walk_book(30, "buy", 101, book)
    assert result["average_execution_price"] == pytest.approx(102)
    assert result["marginal_execution_price"] == 103
    assert result["executed_quantity"] == 30
    assert result["unfilled_quantity"] == 0


def test_visible_depth_exhaustion_does_not_invent_fills():
    result = walk_book(20, "sell", 95, {"bids": [{"price": 95, "size": 4}]})
    assert result["executed_quantity"] == 4
    assert result["unfilled_quantity"] == 16
    assert result["marginal_execution_price"] == 95


@pytest.mark.parametrize("direction,side,levels", [
    ("upward", "asks", [105, 106, 120]),
    ("downward", "bids", [95, 94, 80]),
])
def test_only_reached_clusters_are_processed(direction, side, levels):
    bins = {level: {"positions": [{"trader": str(level), "size": 10}]} for level in reversed(levels)}
    depth = {side: [{"price": levels[0], "size": 5}, {"price": levels[1], "size": 20}]}
    result = simulate_direction(100, bins, depth, direction)
    assert result["trigger_price"] == levels[0]
    assert [step["price_level"] for step in result["cascade_steps"]] == levels[:2]
    assert result["ending_price"] == levels[1]
    assert result["total_liquidation_value"] == 20
    assert result["executed_quantity"] == 20
    assert depth[side][0]["size"] == 5


def test_partial_execution_stops_scenario_when_depth_is_exhausted():
    bins = {105: {"positions": [{"trader": "one", "size": 20}]},
            106: {"positions": [{"trader": "two", "size": 20}]}}
    result = simulate_direction(100, bins, {"asks": [{"price": 105, "size": 5}, {"price": 106, "size": 5}]}, "upward")
    assert len(result["cascade_steps"]) == 1
    assert result["executed_quantity"] == 10
    assert result["unfilled_quantity"] == 10
