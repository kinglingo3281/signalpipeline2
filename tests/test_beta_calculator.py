import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# Load the calculator without initializing optional live-data integrations.
spec = importlib.util.spec_from_file_location(
    "beta_calculator", Path(__file__).resolve().parents[1] / "btc_correlation" / "beta_calculator.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.mark.parametrize("multiplier", [2.0, -0.5])
def test_beta_uses_matching_covariance_and_variance_normalization(multiplier):
    returns = np.array([.01, -.02, .03, -.01, .02, -.03])
    btc = pd.DataFrame({"close": 100 * np.cumprod(np.r_[1., 1 + returns])})
    alt = pd.DataFrame({"close": 10 * np.cumprod(np.r_[1., 1 + multiplier * returns])})
    result = module.CryptoBetaCalculator().calculate_beta({"1d": btc}, {"1d": alt}, "TEST")
    assert result["current_beta"] == pytest.approx(multiplier)
    assert all(value == pytest.approx(multiplier) for value in result["regimes"].values())


def test_constant_benchmark_has_no_available_beta():
    btc = pd.DataFrame({"close": [100.0] * 10})
    alt = pd.DataFrame({"close": list(range(100, 110))})
    result = module.CryptoBetaCalculator().calculate_beta({"1d": btc}, {"1d": alt}, "TEST")
    assert result["beta_available"] is False
    assert result["current_beta"] == 0.0


def test_short_regime_uses_pooled_estimate_and_tracks_provenance():
    returns = np.tile([.01, -.02, .03, -.01, .02, -.03], 6)
    btc = pd.DataFrame({"close": 100 * np.cumprod(np.r_[1., 1 + returns])})
    alt = pd.DataFrame({"close": 10 * np.cumprod(np.r_[1., 1 + 2 * returns])})
    result = module.CryptoBetaCalculator().calculate_beta({"1d": btc}, {"1d": alt}, "TEST")
    assert result["beta_available"]
    assert result["current_beta"] == pytest.approx(2)
    assert result["sample_count"] == 36
    assert "pooled" in result["regime_sources"].values()


def test_insufficient_data_does_not_produce_an_estimate():
    btc = pd.DataFrame({"close": [100, 101, 102]})
    result = module.CryptoBetaCalculator().calculate_beta({"1d": btc}, {"1d": btc}, "TEST")
    assert result["beta_available"] is False
