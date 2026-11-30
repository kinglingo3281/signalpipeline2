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
