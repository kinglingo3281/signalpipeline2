from analysis.cascade_analysis import calculate_cascade_probability, simulate_cascade_paths


def cluster(price, size=5000):
    return {"center_price": price, "total_size": size, "trigger_probability": 0.5}


def test_correct_liquidation_sides_and_nearest_trigger():
    clusters = {
        "long_clusters": [cluster(90), cluster(95), cluster(105)],
        "short_clusters": [cluster(111), cluster(105), cluster(95)],
    }
    result = simulate_cascade_paths(clusters, 100)
    down = result["downward"][0]
    up = result["upward"][0]
    assert down["trigger_price"] == 95
    assert up["trigger_price"] == 105
    assert [s["price_level"] for s in down["steps"]] == [95]
    assert [s["price_level"] for s in up["steps"]] == [105]
    assert down["ending_price"] < 95
    assert up["ending_price"] > 105


def test_cascade_reaches_next_cluster_but_not_distant_level():
    result = simulate_cascade_paths({
        "long_clusters": [cluster(80), cluster(94), cluster(95)],
        "short_clusters": [cluster(120), cluster(106), cluster(105)],
    }, 100)
    assert [s["price_level"] for s in result["downward"][0]["steps"]] == [95, 94]
    assert [s["price_level"] for s in result["upward"][0]["steps"]] == [105, 106]


def test_wrong_side_clusters_do_not_generate_risk():
    result = calculate_cascade_probability({
        "long_clusters": [cluster(105)],
        "short_clusters": [cluster(95)],
    }, 100)
    for key in ("long_cascade", "short_cascade"):
        assert result[key]["probability"] == 0
        assert result[key]["confidence"] == 0
        assert result[key]["critical_threshold"] is None
