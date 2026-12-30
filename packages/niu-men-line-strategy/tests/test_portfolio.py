import numpy as np
import pandas as pd

from niu_men_line_strategy.backtest import BacktestConfig, run_backtest
from niu_men_line_strategy.portfolio import (
    run_equal_weight_buy_and_hold,
    run_portfolio_backtest,
)


def _frame(entries: list[bool], exits: list[bool]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "open": [100.0, 101.0, 102.0, 103.0],
            "high": [101.0, 102.0, 103.0, 104.0],
            "low": [99.0, 100.0, 101.0, 102.0],
            "close": [100.0, 101.0, 102.0, 103.0],
            "atr": [2.0] * 4,
            "entry_signal": entries,
            "exit_signal": exits,
        },
        index=pd.date_range("2026-01-01", periods=4, freq="D"),
    )


def test_portfolio_uses_shared_cash_and_next_open_execution() -> None:
    frames = {
        "A": _frame([True, False, False, False], [False, False, True, False]),
        "B": _frame([False, True, False, False], [False, False, False, False]),
    }
    result = run_portfolio_backtest(
        frames,
        BacktestConfig(initial_cash=100_000.0, lot_size=1.0),
    )

    assert {trade.symbol for trade in result.trades} == {"A", "B"}
    assert result.trades[0].entry_time == pd.Timestamp("2026-01-02")
    assert result.metrics["position_count_max"] <= 2.0
    assert result.metrics["turnover"] > 0.0


def test_signal_exit_counts_only_the_held_symbols_available_bars() -> None:
    frame = _frame([True, False, False, False], [False, True, False, False])
    sparse = frame.iloc[[0, 1, 3]]
    other = _frame([False] * 4, [False] * 4)
    config = BacktestConfig(initial_cash=100_000.0, lot_size=1.0)

    trade = run_portfolio_backtest({"A": sparse, "B": other}, config).trades[0]
    single = run_backtest(sparse, config).trades[0]

    assert trade.exit_reason == single.exit_reason == "smx_exit"
    assert trade.entry_time == frame.index[1]
    assert trade.exit_time == frame.index[3]
    assert trade.holding_bars == single.holding_bars == 1


def test_signal_retry_counts_the_blocked_bar_and_the_sale_bar() -> None:
    frame = _frame([True, False, False, False], [False, True, False, False])
    frame["down_limit"] = [np.nan, np.nan, 102.0, np.nan]
    config = BacktestConfig(initial_cash=100_000.0, lot_size=1.0)

    trade = run_portfolio_backtest({"A": frame}, config).trades[0]
    single = run_backtest(frame, config).trades[0]

    assert trade.exit_reason == "smx_exit"
    assert trade.exit_time == frame.index[3]
    assert trade.holding_bars == single.holding_bars == 2


def test_reentry_on_the_sale_bar_starts_a_new_count() -> None:
    frame = _frame([True, True, False, False], [False, True, False, False])
    frame.loc[frame.index[2], "low"] = 95.0
    config = BacktestConfig(initial_cash=100_000.0, lot_size=1.0)

    first, second = run_portfolio_backtest({"A": frame}, config).trades

    assert first.exit_time == second.entry_time == second.exit_time == frame.index[2]
    assert (first.exit_reason, first.holding_bars) == ("smx_exit", 1)
    assert (second.exit_reason, second.holding_bars) == ("protective_stop", 0)


def test_portfolio_blocks_limit_up_entry() -> None:
    frame = _frame([True, False, False, False], [False, False, False, False])
    frame["up_limit"] = [float("nan"), 101.0, float("nan"), float("nan")]

    result = run_portfolio_backtest(
        {"A": frame},
        BacktestConfig(initial_cash=100_000.0, lot_size=1.0),
    )

    assert not result.trades
    assert result.metrics["blocked_entry_count"] == 1.0


def test_equal_weight_buy_and_hold_has_one_trade_per_entry() -> None:
    result = run_equal_weight_buy_and_hold(
        {"A": _frame([False] * 4, [False] * 4)},
        BacktestConfig(initial_cash=100_000.0, lot_size=1.0),
    )

    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "end_of_data"
    assert result.metrics["trade_count"] == 1.0
    assert result.equity_curve.iloc[0]["position_count"] == 1.0
    assert result.equity_curve.iloc[-1]["equity"] > result.equity_curve.iloc[0]["equity"]


def test_buy_and_hold_debits_only_on_the_first_available_bar_per_symbol() -> None:
    frame = _frame([False] * 4, [False] * 4)
    config = BacktestConfig(initial_cash=10_000.0, lot_size=10.0, commission_bps=100.0)
    result = run_equal_weight_buy_and_hold({"A": frame.iloc[:2], "B": frame.iloc[2:]}, config)

    # Each symbol gets a 5,000 budget. Forty shares fit with a 1% fee per side.
    assert [trade.units for trade in result.trades] == [40, 40]
    assert result.trades[1].entry_time == frame.index[2]
    np.testing.assert_allclose(
        result.equity_curve["cash"], [5960.0, 9959.6, 5838.8, 9917.6], atol=1e-9, rtol=0
    )
    np.testing.assert_allclose(
        result.equity_curve["equity"], [9960.0, 9959.6, 9918.8, 9917.6], atol=1e-9, rtol=0
    )
    assert result.equity_curve["position_count"].tolist() == [1, 0, 1, 0]


def test_buy_and_hold_peak_counts_simultaneous_holdings() -> None:
    frame = _frame([False] * 4, [False] * 4)
    frames = {"A": frame.iloc[:3], "B": frame.iloc[1:3], "C": frame.iloc[2:]}
    result = run_equal_weight_buy_and_hold(frames)

    assert len(result.trades) == 3
    assert result.equity_curve["position_count"].tolist() == [1, 2, 1, 0]
    assert result.metrics["position_count_max"] == 2.0


def test_buy_and_hold_skips_blocked_budgets_and_settles_single_bar_entries() -> None:
    frame = _frame([False] * 4, [False] * 4)
    blocked = frame.assign(up_limit=frame["open"])
    one_bar = frame.iloc[2:3].assign(close=103.0)
    config = BacktestConfig(initial_cash=20_400.0, lot_size=100.0)
    result = run_equal_weight_buy_and_hold({"A": blocked, "B": one_bar}, config)

    assert len(result.trades) == 1
    assert result.trades[0].units == 100
    assert result.equity_curve["cash"].tolist() == [20_400, 20_400, 20_500, 20_500]
    assert result.equity_curve["position_count"].tolist() == [0, 0, 0, 0]
    assert result.metrics["position_count_max"] == 0.0


def test_portfolio_entry_commission_is_not_double_counted() -> None:
    result = run_portfolio_backtest(
        {"A": _frame([True, False, False, False], [False, False, True, False])},
        BacktestConfig(
            initial_cash=100_000.0,
            commission_bps=10.0,
            lot_size=1.0,
        ),
    )

    trade = result.trades[0]
    assert result.metrics["commission_paid"] == trade.commission


def test_portfolio_counts_one_blocked_exit_day_for_multiple_symbols() -> None:
    frames = {
        "A": _frame([True, False, False, False], [False, True, False, False]),
        "B": _frame([True, False, False, False], [False, True, False, False]),
    }
    for frame in frames.values():
        frame["down_limit"] = [float("nan"), float("nan"), 102.0, float("nan")]

    result = run_portfolio_backtest(
        frames,
        BacktestConfig(initial_cash=100_000.0, lot_size=1.0),
    )

    assert result.metrics["blocked_exit_day_count"] == 1.0
    assert result.metrics["blocked_smx_exit_day_count"] == 2.0
