import pytest
from analysis.reversal_evidence import assess_reversal, classify_entry

@pytest.mark.parametrize("side,entry,expected", [("long",95,"passive_limit"),("short",105,"passive_limit"),
                                                  ("long",105,"breakout_candidate"),("short",95,"breakout_candidate"),
                                                  ("long",100,None)])
def test_entry_classification(side, entry, expected):
    assert classify_entry(side, entry, 100) == expected


def test_reversal_evidence_requires_observed_depth_and_technical_level():
    context = {"support_resistance": {"observed_support_levels":[95], "support_levels":[95,90]},
               "volatility":{"atr_percent":.02},"trend":{"direction":"BEARISH"}}
    strong = assess_reversal("long",95,{"nearby_depth_ratio":2},context)
    weak = assess_reversal("long",95,{"nearby_depth_ratio":.1},context)
    assert strong["score"] > weak["score"]
    assert strong["approaching_trend"] is True
    assert assess_reversal("long",95,{},context)["score"] is None
    assert assess_reversal("long",95,{"nearby_depth_ratio":2},{"support_resistance":{"support_levels":[95]}})["score"] is None
