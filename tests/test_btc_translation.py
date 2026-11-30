import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("cluster_translator",
    Path(__file__).resolve().parents[1] / "btc_correlation" / "cluster_translator.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_negative_beta_reverses_projected_direction_and_bounds_influence():
    result = module.BTCClusterTranslator().translate_clusters(
        {"long_clusters": [{"center_price": 95, "total_size": 1000000}]},
        {"weighted_correlation": -.9}, {"current_beta": -2, "beta_available": True},
        100, 10, "TEST")
    assert not result["long_clusters"]
    translated = result["short_clusters"][0]
    assert translated["center_price"] == 11
    assert 0 <= translated["confidence"] <= .4
    assert translated["quantity_unit"] == "btc_source_only"


def test_unavailable_beta_prevents_translation():
    result = module.BTCClusterTranslator().translate_clusters(
        {"long_clusters": [{"center_price": 95, "total_size": 1000000}]},
        {"weighted_correlation": .9}, {"current_beta": 0, "beta_available": False},
        100, 10, "TEST")
    assert not result["long_clusters"] and not result["short_clusters"]
