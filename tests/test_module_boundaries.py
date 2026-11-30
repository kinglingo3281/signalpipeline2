from trading.analysis_files import find_analysis_files, format_timestamp, get_sr_data_for_asset
from data_collection.position_parsers import process_user_positions
from analysis.orderbook_risk import simulate_liquidation_cascade
from utils.technical_indicators import TechnicalIndicators
from utils.technical_levels import find_technical_stop_loss
import json
import pandas as pd


def test_archive_lookup_exact_asset_and_latest(tmp_path):
    for asset in ("BTC", "WBTC"):
        for date in ("20250101_000000", "20250102_000000"):
            (tmp_path / f"{asset}_enhanced_analysis_{date}.json").write_text(json.dumps(
                {"support_resistance":{"support_levels":[95 if date.startswith("20250102") else 90]}}))
    files=find_analysis_files("BTC",str(tmp_path))
    assert len(files)==2 and "20250102" in files[0]
    assert get_sr_data_for_asset("BTC",str(tmp_path))==([95],[])
    assert format_timestamp(None)==("Unknown",None)


def test_position_parser_rejects_nonfinite_and_zero():
    rows=[{"position":{"coin":"TEST","szi":q,"entryPx":"100","liquidationPx":"95"}} for q in ("2","-2","0.0","nan")]
    parsed=process_user_positions({"assetPositions":rows})
    assert [p["side"] for p in parsed]==["LONG","SHORT"]
    assert [p["size"] for p in parsed]==[2,2]


def test_indicators_can_run_without_exchange_sdk():
    frame=pd.DataFrame({"close":range(100,180),"high":range(101,181),"low":range(99,179)})
    result=TechnicalIndicators().calculate_indicators(frame)
    assert result["EMA_20"]>result["EMA_50"]
    assert result["ATR_14"]==2
    assert "ATR_14" not in frame


def test_orderbook_module_uses_existing_cascade_contract():
    result=simulate_liquidation_cascade("TEST",{"current_price":100,"total_long_value":10,
        "total_short_value":10,"long_liquidations":{95:{"positions":[{"size":10}]}},
        "short_liquidations":{}},{"bids":[{"price":95,"size":10}],"asks":[]})
    assert result["downward_cascade"]["executed_quantity"]==10
    assert result["upward_cascade"] is None
