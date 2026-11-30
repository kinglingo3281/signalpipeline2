import pytest
from analysis.risk_analyzer import RiskAnalyzer


def test_risk_enhancement_updates_range_without_mutating_inputs():
    original = {"long_targets":[{"entry_price":95,"take_profit":100,"target_price":97,"stop_loss":90}],
                "short_targets":[], "ranges":[{"direction":"long","entry":95,"take_profit":100,"stop_loss":90}]}
    clusters = {"short_clusters":[{"center_price":97,"dynamic_stop_loss":{"price":93,"explanation":"test"}}],
                "long_clusters":[]}
    result = RiskAnalyzer().generate_risk_enhanced_trade_recommendations(original,clusters,{})
    assert result["long_targets"][0]["stop_loss"] == 93
    assert result["ranges"][0]["stop_loss"] == 93
    assert result["ranges"][0]["risk_reward"] == pytest.approx(2.5)
    assert original["long_targets"][0]["stop_loss"] == 90
    assert original["ranges"][0]["stop_loss"] == 90
