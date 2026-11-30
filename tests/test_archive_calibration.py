from datetime import datetime,timedelta,timezone
import pytest
from evaluation.import_archive import archive_candidates
from evaluation.calibration import calibrate
from utils.trade_priority import calculate_trade_priority


def test_import_preserves_frozen_timestamp_and_actual_take_profit():
    source={"asset":"BTC","current_price":100,"timestamp":"20250101_010000",
            "ta_price_targets":{"long_targets":[{"entry_price":95,"stop_loss":90,
            "take_profit":105,"target_price":94,"trigger_probability":.6}]}}
    with pytest.raises(ValueError,match="explicit"):
        list(archive_candidates(source))
    record=list(archive_candidates(source,-300))[0]
    assert record["generated_at"]=="2025-01-01T06:00:00+00:00"
    assert record["take_profit"]==105
    assert record["entry_mode"]=="passive_limit"


def test_calibration_purges_overlapping_training_horizons():
    base=datetime(2025,1,1,tzinfo=timezone.utc)
    rows=[]
    for i in range(120):
        t=base+timedelta(hours=i)
        rows.append({"generated_at":t.isoformat(),"horizon_end":(t+timedelta(hours=4)).isoformat(),
                     "entry_touched":i%2==0,"trigger_score":.8 if i%2==0 else .2})
    result=calibrate(rows,minimum=20)
    assert result["status"]=="evaluated"
    assert result["purged_count"]==3
    assert result["calibrated_brier"]<result["baseline_brier"]
    assert calibrate(rows[:10])["status"]=="insufficient_data"


def test_extracted_priority_ranks_without_network():
    low={"trigger_probability":.2,"risk_reward":1,"confidence":.4}
    high={"trigger_probability":.8,"risk_reward":4,"confidence":.8}
    assert 0<=calculate_trade_priority(low)<calculate_trade_priority(high)<=100
