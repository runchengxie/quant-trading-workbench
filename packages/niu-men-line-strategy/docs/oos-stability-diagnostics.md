# OOS Stability Diagnostics

This extension keeps the existing full-market rolling OOS baseline unchanged and adds diagnostics for local parameter sensitivity, coverage loss, and execution constraints.

## Reset neighborhood

The baseline remains `reset_bars=5`. Optional sensitivity variants can be added with:

```bash
uv run python scripts/run_industry_context_oos.py \
  ... \
  --reset-bars-neighborhood 3,4,5,6,7
```

The runner normalizes positive unique values. The baseline value 5 is not duplicated. Other values are emitted as `nml_reset_<bars>` variants and flow through the existing folds, summaries, and paired baseline comparisons.

When the option is omitted, the existing strategy variant set is unchanged.

## Coverage denominator and eligibility-stage diagnostics

`requested_symbols` now uses the full selected point-in-time universe rather than pre-intersecting it with symbols that already have mapped industry history. This makes missing industry coverage observable as an explicit skip reason instead of silently removing those symbols from the denominator.

Where available, skip rows and evaluated fold rows include:

- `raw_bars`: adjusted daily bars loaded for the symbol.
- `mapped_industry_bars`: bars with a point-in-time mapped industry.
- `pit_eligible_bars`: mapped bars eligible under the lagged point-in-time universe rule.
- `context_ready_bars`: eligible bars with ready ETF industry context.

The explicit skip reasons include `no_industry_history`, `no_raw_bars`, `no_mapped_industry_bars`, and `no_pit_eligible_bars`, followed by the existing `insufficient_context_ready_bars` and `no_walk_forward_fold` conditions where applicable.

The denominator change alone preserves the baseline parameters. The snapshot fix below can change eligibility and subsequent rolling signals.

## Monthly pool and cache scope

Supply complete snapshots to all three studies. For each bar the latest strictly earlier snapshot decides membership. A missing name or an explicit zero removes the name until the next effective selection. An empty snapshot needs at least one explicit zero to preserve its date. Check the expected calendar separately. A missing snapshot or an unrecorded end date cannot be detected from positive rows alone.

- The portfolio runner loads only evaluated symbols, preserves their original names and rejects ambiguous cache filenames. Buy and hold uses the first requested variant's bars and ignores its signals. An explicit empty variant list is an error.
- A new preparation writes `null` to `prepared_symbols.json` before starting the workers. A successful load replaces it with the accepted names. On reuse an incomplete list stops the run. A name absent from the list gets `cache_not_prepared`. A missing partition gets `cache_missing`. Files left by other runs stay on disk. The manifest reports `protocol.cache_scope_recorded` so readers can identify legacy caches without this list.
- On reuse an excluded date in any accepted file stops the run before portfolio evaluation. Changing the pool can change later rolling features. Use a fresh directory and rebuild without `--reuse-cache`. Reuse still requires a verified source version and matching signal settings. The checks cannot detect every missing bar, a stale price for an allowed date or an incorrect label. Use one writer per directory.
- The industry event study records the input paths it received. Check `coverage` and `quality_checks.symbols_evaluated` to distinguish a zero-event study from an empty sample. Both produce event headers and an aggregate count of zero. Forward statistics stay missing. Keep reports containing local paths private.

Execution and event horizons count retained bars per symbol. For example, an order after the last eligible close can reach the next retained open after a long absence. The study supplies no independent execution or valuation record for the gap. Separate the trading calendar from screening and specify how to handle pending orders and existing positions before drawing next-session conclusions from those cases. Historical reports require a new run for comparison.

## Limit-lock attribution

Strategy fold metrics retain:

- `blocked_entry_count`
- `blocked_exit_day_count`

They additionally report:

- `blocked_smx_exit_day_count`
- `blocked_stop_exit_day_count`

`blocked_exit_day_count` counts unique days on which an open-position sell could not execute at the down-limit open. The two reason-specific counts describe which pending exit conditions were blocked. A single day can have both an SMX exit and a protective stop pending, so reason-specific counts may overlap and do not have to sum to the unique-day total.

The OOS manifest aggregates all four counts by variant.

## Market-stage decomposition

This change deliberately does not label calendar ranges as bull, bear, or sideways markets. The repository does not yet define a versioned point-in-time market-regime contract for full-market OOS use. Such a decomposition should first define that regime using information available at each test bar and then join it by date. Hard-coded historical period labels would introduce an untracked research assumption and are therefore deferred.
