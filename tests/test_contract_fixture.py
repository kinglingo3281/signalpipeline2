from evaluation.export_contract_fixture import make_fixture

def test_real_analytical_functions_generate_both_strategies():
    data=make_fixture()
    for section,strategy in (("price_targets","liquidation_continuation"),("ta_price_targets","liquidation_reversal")):
        for direction in ("long","short"):
            targets=data[section][direction+"_targets"]
            assert targets
            assert all(t["strategy"]==strategy for t in targets)
            assert all(t["entry_mode"] in ("passive_limit","breakout_candidate") for t in targets)
