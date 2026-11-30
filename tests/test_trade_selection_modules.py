import json
from evaluation.export_contract_fixture import make_fixture
from trading import collect_best_trades as cli
from trading.trade_extractors import extract_trades_from_file
from trading.trade_selection import collect_ta_based_trades
from trading.trade_presentation import format_trade_signal


def test_cli_reexports_domain_modules():
    assert cli.collect_ta_based_trades is collect_ta_based_trades
    assert cli.extract_trades_from_file is extract_trades_from_file
    assert cli.format_trade_signal is format_trade_signal


def test_archive_candidates_can_be_read_without_exchange_connection(tmp_path):
    fixture=make_fixture()
    path=tmp_path/"TEST_enhanced_analysis_20250101_000000.json"
    path.write_text(json.dumps(fixture))
    result=extract_trades_from_file(str(path),"TEST")
    assert result
    assert all(row["asset"]=="TEST" for row in result)
