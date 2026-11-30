# Analytical validation and strategy boundaries

The system models forced buying when shorts liquidate and forced selling when longs liquidate. It supports two distinct analytical hypotheses: continuation through an opposite-side liquidation cluster, and a potential reversal after a same-side liquidation flush when market context indicates absorption or exhaustion. Neither hypothesis is evidence of profitability without historical evaluation.

The TA targeting path retains its same-side mapping; continuation targeting retains its opposite-side mapping. Execution uses passive limit-order constraints and must not be silently converted into breakout execution.

The simplified cascade paths are conditional scenarios starting from the nearest eligible liquidation trigger. They are not statistically calibrated event probabilities. The main orderbook simulator is a separate implementation.

## Validation status

- Regression tests cover the simplified cascade's direction, nearest trigger, and reachable levels.
- Beta calculations use matching sample covariance and variance normalization.
- Target generation no longer invents random scores or fallback opportunities when all clusters are invalid.
- Remaining work: validate the primary orderbook simulation (mark-price triggers, marginal vs average fill prices, depth exhaustion), audit asset quantity versus USD notional, distinguish observed positions from modeled fills, trace scoring and execution contracts, and evaluate both strategies with timestamped historical data.

Public snapshots intentionally exclude private production configuration and proprietary deployment history.

## Strategy contract

`liquidation_side` identifies the existing position being liquidated, while `direction` identifies the candidate trade. Continuation and reversal are separate candidate strategies. Continuation candidates are labeled `breakout_candidate`, not automatically executable orders. Reversal candidates are labeled `passive_limit`; their actual performance and absorption conditions remain to be validated. Cascade summary statistics are computed before targeting, and risk enhancements are no longer discarded by a duplicate generation pass. These labels describe analytical intent and do not enable new execution behavior.

The reversal targeting path uses the shared market-context loader rather than shadowing it with a local import. The regression suite checks that the context actually reaches both directions.

## Static orderbook scenarios

The primary simulator now starts at the nearest eligible trigger conditional on an external price shock. It consumes only visible depth, distinguishes average and marginal execution prices, and processes subsequent levels only when the marginal-price proxy reaches them. Unfilled size is reported instead of inventing liquidity. Legacy `*_value` keys retain base-asset quantity semantics for compatibility; explicit quantity fields identify the units. Mark-price dynamics, partial exchange liquidation rules, replenishment and historical calibration remain outside this static model. Observed positions are no longer combined with simulated fills; a legacy simulated-fill-only fallback remains for files without observed positions and is not equivalent to observed data.

## Quantity and depth audit

Clusters retain `total_size` in base-asset units for depth comparisons and add `total_notional_usd` (sum of quantity × liquidation price) for USD thresholds and cross-asset significance. Explicit notional is preferred by cascade, targeting and market-context scoring; legacy records lacking it retain their previous size interpretation. The raw orderbook risk analysis now consumes bids for long liquidation pressure and asks for short liquidation pressure. Cluster inputs are not mutated; stale-side and invalid levels are rejected. Fixed-distance trigger scores decrease as the trigger moves away in either direction. Market-context scoring no longer adds arbitrary random jitter; existing scoring coefficients remain heuristic and uncalibrated.

## Correlation safeguards

Beta estimation now aligns sorted timestamps, excludes nonfinite/invalid price returns, distinguishes unavailable estimates from a genuine zero beta, and uses a pooled estimate when volatility-regime samples are insufficient. Cache schema versions prevent stale pre-fix estimates from being reused. BTC-derived clusters are explicitly synthetic price projections, not observed altcoin position quantities; negative beta reverses the projected direction. The cross-asset confidence blend is bounded and its weights sum to one. Confidence remains a heuristic influence score rather than an empirically calibrated probability.

## Offline candidate evaluation

Run `python -m evaluation.replay evaluation/fixtures/synthetic_scenarios.json --horizon-hours 3 --fee-bps 10` from the repository root. The fixture is deliberately synthetic and demonstrates evaluation behavior only, not trading performance. Input JSON contains frozen timestamped candidates (`signals`) and subsequent asset-specific OHLC bars (`bars`). Bars have timezone-aware start/end timestamps. The evaluator excludes incomplete horizons, overlapping bars, ambiguous entry/exit sequences and opening gaps from resolved return metrics. It reports candidate counts, resolution coverage, idealized returns after a configurable round-trip fee, and reliability bins/Brier scores for entry-touch heuristics, separately by strategy. Real historical evaluation needs archived point-in-time candidates and corresponding candle/orderbook snapshots; the public source does not contain those records. Do not regenerate old signals with today's market data. The harness does not model spread, queue priority, financing, exchange liquidation rules, or portfolio exposure.

## Reversal evidence and entry semantics

TA reversal candidates require passive entry geometry relative to the observed market. Continuation candidates retain the actual entry geometry, whether passive pullback or breakout candidate. The analytical ranking includes a separate reversal evidence score only when measured nearby opposite-side depth and observed technical levels are available. Synthetic support/resistance fallbacks do not count as measured evidence. Approaching trend is recorded separately; neither static depth nor technical proximity confirms a reversal. Trigger-score adjustments refer to the direction of travel toward the liquidation level rather than the eventual trade direction. The priority score uses a bounded risk/reward contribution. No new breakout order execution is enabled.

## Additional consistency checks

Risk-adjusted stops and reward/risk now propagate to the matching range representation without mutating the original input. Python 3.11 compile checks cover the analysis, data collection, correlation, trading and evaluation modules in CI, including the previously uncompiled live-data collector.

## Archive import and held-out calibration

No original historical signal archive is present in the public snapshot. Place original `*_enhanced_analysis_*.json` snapshots in a directory and provide a CSV with `asset,start,end,open,high,low,close`. Timestamps must be timezone-aware. For legacy snapshot timestamps supply the original UTC offset explicitly (do not mix DST offsets in one import). New snapshots include a timezone-aware generation timestamp. Run `python -m evaluation.import_archive ARCHIVE_DIR candles.csv replay.json` then `python -m evaluation.replay replay.json --horizon-hours 24 --fee-bps 10` and `python -m evaluation.calibration replay.json --horizon-hours 24`. The replay requires complete candle coverage exactly aligned to candidate generation and horizon; otherwise it reports insufficient data rather than guessing the first partial bar. Calibration uses a chronological holdout, purges training outcomes overlapping the test boundary, and compares raw and calibrated Brier scores to a training-only base-rate baseline. Overlapping test windows and correlated assets are not independent. Import reports record hashes and rejected files. Keep private archives outside public Git. Synthetic calibration tests validate machinery only, not historical strategy performance.

For nonaligned historical timestamps, `--max-start-delay-seconds 60` optionally evaluates a delayed-entry experiment starting at the next complete candle within 60 seconds. It records the actual delay and evaluation start; the horizon begins at that later time. This does not reconstruct trades in the missing partial candle. Strict exact coverage remains the default. Old filename timestamps may represent analysis start rather than publication, so establish the original signal availability time before interpreting an archive as point-in-time evidence. If you only have database backups, the existing `comprehensive_trades.enhanced_data` JSON may contain the original analysis snapshots, but use actual publication/ingestion timestamps and deduplicate by snapshot before import. Production retention may have removed older records.

## Module boundaries

Archive discovery and support/resistance loading now live in `trading/analysis_files.py`; exchange response parsing in `data_collection/position_parsers.py`; orderbook risk calculations in `analysis/orderbook_risk.py`; pandas-only candle calculations and technical-level selection in `utils/technical_indicators.py` and `utils/technical_levels.py`. Existing entrypoint imports remain available. Regression tests exercise these modules without network calls. The active support/resistance loader uses the same archive root and exact asset filenames as the archive discovery helper.

Directional candidate generation now lives in `utils/directional_targets.py`, with its duration estimator injected and shared geometry/momentum rules in `utils/target_math.py`. `python -m evaluation.export_contract_fixture /tmp/analysis-contract.json` executes actual clustering, cascade scoring and both targeting paths against a deterministic synthetic snapshot without external market calls. CI verifies both long and short directions and produces the cross-repository integration input.

The executable contract fixture exposed a second geometry pass overwriting continuation entries and exits with reversal-oriented prices. Continuation now retains its original cluster-boundary geometry; same-side reversal candidates retain the technical-level refinement. This avoids discarding valid continuation candidates merely because a modeled move from the current market stops before the entry.

The trade-selection CLI is now a small orchestration layer. Archived candidate extraction, support/resistance adjustments, selection policies, live exposure checks, console/export formatting and delivery are independent modules. Optional selection configuration is loaded in one place rather than duplicated in the CLI. Public CLI function names are re-exported for compatibility; offline imports do not instantiate a Hyperliquid client.
