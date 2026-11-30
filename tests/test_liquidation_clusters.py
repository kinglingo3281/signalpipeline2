import pytest
from analysis.liquidation_clusters import find_clusters


@pytest.mark.parametrize("price,quantity", [(100000, .1), (4000, 2.5), (2, 5000)])
def test_equal_notional_single_positions_survive_across_assets(price, quantity):
    clusters = find_clusters([{"price": price, "size": quantity}], price / .95, "long")
    assert len(clusters) == 1
    assert clusters[0]["total_size"] == pytest.approx(quantity)
    assert clusters[0]["total_notional_usd"] == pytest.approx(10000)


def test_clusters_do_not_mutate_input_and_reject_wrong_side():
    positions = [{"price": 95, "size": 100}, {"price": 94, "size": 100},
                 {"price": 105, "size": 100}, {"price": 93, "size": 0}]
    original = [dict(p) for p in positions]
    result = find_clusters(positions, 100, "long")
    assert positions == original
    assert len(result) == 1
    assert result[0]["center_price"] == pytest.approx(94.5)
    assert result[0]["total_notional_usd"] == 18900
    assert result[0]["trigger_probability"] < .95


def test_closer_levels_have_higher_trigger_score_on_both_sides():
    for direction, near, far in [("long", 99, 90), ("short", 101, 110)]:
        a = find_clusters([{"price": near, "size": 100}], 100, direction)[0]
        b = find_clusters([{"price": far, "size": 100}], 100, direction)[0]
        assert a["trigger_probability"] > b["trigger_probability"]
