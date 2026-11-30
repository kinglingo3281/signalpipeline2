"""Generate a synthetic snapshot with actual analytical functions for integration tests."""
import json
import sys
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch
from analysis.liquidation_clusters import identify_liquidation_clusters
from analysis.cascade_analysis import calculate_cascade_probability
from utils import price_targeting as targeting


def make_fixture():
    # Explicitly disable live data acquisition; only the pure analytical path runs.
    positions={"long":[{"price":94,"size":100},{"price":95,"size":100}],
               "short":[{"price":105,"size":100},{"price":106,"size":100}]}
    clusters=identify_liquidation_clusters(positions,100,"TEST")
    risk=calculate_cascade_probability(clusters,100,"TEST")
    risk["dominant_direction"]="short"
    risk["overall_probability"]=max(risk[k]["probability"] for k in ("long_cascade","short_cascade"))
    risk["risk_level"]="MODERATE"
    with patch.object(targeting,"get_market_context",None):
        continuation=targeting.generate_price_targets(clusters,risk,100,"TEST")
        reversal=targeting.generate_ta_price_targets(clusters,risk,100,"TEST")
    if not all(continuation[k] and reversal[k] for k in ("long_targets","short_targets")):
        raise AssertionError("fixture must generate both directions of both strategies")
    return {"asset":"TEST","current_price":100,"timestamp":"20250101_000000","generated_at":"2025-01-01T00:00:00Z",
            "clusters":clusters,"cascade_probabilities":risk,"price_targets":continuation,"ta_price_targets":reversal,
            "dataset_kind":"synthetic_contract_fixture"}


if __name__=="__main__":
    with redirect_stdout(sys.stderr):
        result=make_fixture()
    Path(sys.argv[1]).write_text(json.dumps(result,allow_nan=False,indent=2))
