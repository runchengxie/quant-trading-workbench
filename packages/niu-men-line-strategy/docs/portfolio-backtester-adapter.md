# Portfolio backtester adapter

`portfolio_adapter.py` is the explicit boundary from a single-symbol Niu Men
signal frame to the sibling `portfolio-backtester` input contract.

It emits three tables:

- `positions`: one long target per Niu Men entry signal
- `periods`: the next-session entry and next-session exit dates, with final
  end-of-data liquidation
- `pricing`: close prices plus explicit entry and exit price columns and any
  available `tradable`, `up_limit`, and `down_limit` columns

An exit signal from the penultimate bar uses `exit_price_col` on the last
bar (the open by default). If the position is still open after those orders,
`end_of_data` uses `final_exit_price_col` (the close by default). This
includes an entry on the final bar. The timing follows the supplied rows,
so a missing session can delay either signal.

The following example keeps the requested 15% weight in the replay.

```python
from portfolio_backtester import PositionBacktestConfig, run_position_backtest

from niu_men_line_strategy.portfolio_adapter import build_portfolio_replay_inputs

inputs = build_portfolio_replay_inputs(signals, "600000.SH", weight=0.15)
result = run_position_backtest(
    positions=inputs.positions,
    pricing=inputs.pricing,
    periods=inputs.periods,
    config=PositionBacktestConfig(
        price_col="close",
        entry_price_col="entry_price",
        exit_price_col="exit_price",
        preserve_gross_exposure=True,
    ),
)
```

The default weight normalization can turn a single 15% target into a fully
invested position. The example uses a backend that supports
`preserve_gross_exposure`. Check this option on older installations.

The target schedule does not implement ATR sizing, protective stops, blocked
orders or retries. Those remain in `run_backtest` and `run_portfolio_backtest`.
The optional integration test runs with the `portfolio_backtester` import
available. The Niu Men package has no required dependency on that backend.
