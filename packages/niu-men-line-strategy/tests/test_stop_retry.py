"""Exercise pending stops through both public signal runners."""

import pandas as pd
import pytest

from niu_men_line_strategy.backtest import BacktestConfig, run_backtest
from niu_men_line_strategy.portfolio import run_portfolio_backtest


def _bars(prices: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            **dict.fromkeys(("open", "high", "low", "close"), prices),
            "atr": 2.0,
            "entry_signal": [True, *([False] * (len(prices) - 1))],
            "exit_signal": False,
            "down_limit": float("nan"),
        },
        index=pd.bdate_range("2025-01-06", periods=len(prices)),
    )


def _run(frame, portfolio, **costs):
    config = BacktestConfig(initial_cash=100_000, lot_size=100, **costs)
    if portfolio:
        return run_portfolio_backtest({"A": frame}, config)
    return run_backtest(frame, config)


@pytest.mark.parametrize("portfolio", [False, True], ids=["single", "portfolio"])
@pytest.mark.parametrize(
    ("blocked", "retry_open", "retry_low"),
    [([90.0], 98.0, 97.0), ([90.0], 98.0, 95.0), ([90.0], 95.0, 94.0), ([90.0, 81.0], 89.0, 88.0)],
)
def test_pending_stop_fills_at_first_available_open(portfolio, blocked, retry_open, retry_low):
    frame = _bars([100.0, 100.0, *blocked, retry_open, 96.0])
    frame.loc[frame.index[2:-2], "down_limit"] = blocked
    frame.loc[frame.index[-2], "low"] = retry_low
    result = _run(frame, portfolio, commission_bps=10, slippage_bps=10)
    (trade,) = result.trades
    assert trade.exit_reason == "protective_stop"
    assert trade.exit_time == frame.index[-2]
    assert trade.units == 100
    assert trade.exit_price == pytest.approx(retry_open * 0.999)
    assert result.metrics["blocked_exit_day_count"] == len(blocked)
    assert result.metrics["blocked_stop_exit_day_count"] == len(blocked)
    assert result.metrics["blocked_smx_exit_day_count"] == 0
    expected = 100_000 - 100 * 100.1 * 1.001 + 100 * retry_open * 0.999 * 0.999
    assert result.equity_curve["cash"].iloc[-1] == pytest.approx(expected, abs=1e-8)


@pytest.mark.parametrize("portfolio", [False, True], ids=["single", "portfolio"])
def test_pending_stop_expires_when_moving_average_exit_closes_the_position(portfolio):
    frame = _bars([100.0, 100.0, 90.0, 98.0, 100.0, 104.0])
    frame.loc[frame.index[1], "exit_signal"] = True
    frame.loc[frame.index[2], "down_limit"] = 90.0
    frame.loc[frame.index[3], "entry_signal"] = True
    result = _run(frame, portfolio)
    first, second = result.trades
    assert first.exit_reason == "smx_exit"
    assert first.exit_price == 98.0
    assert first.exit_time == frame.index[3]
    assert result.metrics["blocked_exit_day_count"] == 1
    assert result.metrics["blocked_smx_exit_day_count"] == 1
    assert result.metrics["blocked_stop_exit_day_count"] == 1
    assert second.entry_time == frame.index[4]
    assert second.exit_time == frame.index[5]
    assert second.exit_reason == "end_of_data"
    assert second.exit_price == 104.0
    assert result.equity_curve["cash"].iloc[-1] == 100_200


@pytest.mark.parametrize("portfolio", [False, True], ids=["single", "portfolio"])
@pytest.mark.parametrize(("opening", "expected"), [(99.0, 96.0), (94.0, 94.0)])
def test_fresh_trigger_uses_stop_or_worse_open(portfolio, opening, expected):
    frame = _bars([100.0, 100.0, opening, 100.0])
    frame.loc[frame.index[2], "low"] = 93.0
    result = _run(frame, portfolio)
    (trade,) = result.trades
    assert trade.exit_reason == "protective_stop"
    assert trade.exit_time == frame.index[2]
    assert trade.exit_price == expected
    assert result.metrics["blocked_exit_day_count"] == 0
