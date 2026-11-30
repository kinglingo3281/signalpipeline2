import json
from pathlib import Path
import pytest
from evaluation.replay import run

fixture = Path(__file__).resolve().parents[1] / "evaluation/fixtures/synthetic_scenarios.json"


def data():
    return json.loads(fixture.read_text())


def test_fixture_separates_strategies_and_ambiguous_sequences():
    result = run(data(), 3, 10)
    assert result["dataset_kind"] == "synthetic_fixture_not_historical"
    assert result["overall"]["outcomes"] == {"target": 2, "not_triggered": 1, "ambiguous_entry_bar": 1}
    assert result["overall"]["resolved_count"] == 2
    assert result["overall"]["entry_score_sample_count"] == 4
    assert result["results"][0]["net_return"] == pytest.approx(100 / 95 - 1 - .001)


def test_incomplete_horizon_is_not_a_miss_or_a_calibration_sample():
    fixture_data = data()
    fixture_data["bars"]["SYNTH_A"].pop()
    result = run(fixture_data, 3)
    assert result["results"][0]["outcome"] == "insufficient_data"
    assert result["results"][0]["entry_touched"] is None
    assert result["overall"]["entry_score_sample_count"] == 3


def test_overlapping_candles_are_rejected():
    fixture_data = data()
    fixture_data["bars"]["SYNTH_A"].append(fixture_data["bars"]["SYNTH_A"][0])
    with pytest.raises(ValueError, match="overlapping"):
        run(fixture_data, 3)


def test_gap_entry_is_not_assumed_filled_at_requested_price():
    fixture_data = data()
    fixture_data["bars"]["SYNTH_A"][0].update(open=94, low=93)
    assert run(fixture_data, 3)["results"][0]["outcome"] == "ambiguous_gap_entry"


def test_delayed_window_is_explicit_and_never_uses_partial_bar():
    fixture_data=data()
    fixture_data["signals"][0]["generated_at"]="2024-12-31T23:59:45Z"
    strict=run(fixture_data,3)["results"][0]
    assert strict["outcome"]=="insufficient_data"
    delayed=run(fixture_data,3,max_start_delay_seconds=60)["results"][0]
    assert delayed["outcome"]=="target"
    assert delayed["start_delay_seconds"]==15
    assert delayed["evaluation_start"]=="2025-01-01T00:00:00+00:00"
    assert run(fixture_data,3,max_start_delay_seconds=10)["results"][0]["outcome"]=="insufficient_data"
