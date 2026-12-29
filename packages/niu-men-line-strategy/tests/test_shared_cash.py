"""Shared-cash fixture. Only the second test needs the optional Core provider."""

from __future__ import annotations

import importlib.util

import pandas as pd
import pytest

from niu_men_line_strategy import portfolio
from niu_men_line_strategy.backtest import BacktestConfig

DAYS = pd.date_range("2026-01-05 09:30", periods=5, tz="Asia/Shanghai")
ATOL = 1e-8


def _frame(prices: list[float], exit_signal_day: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            **dict.fromkeys(("open", "high", "low", "close"), prices),
            "atr": 1.0,
            "entry_signal": DAYS[0] == DAYS,
            "exit_signal": DAYS[exit_signal_day] == DAYS,
        },
        index=DAYS,
    )


# Cash, NAV, signed holdings and pending sell quantity after each event.
# Both runs use the same hand-computed balances, independent of either implementation.
EXPECTED = [
    (10000, 10000, {}, {}),
    (3994, 9994, {"A": 600}, {}),
    (991, 9991, {"A": 600, "B": 300}, {}),
    (991, 9691, {"A": 600, "B": 300}, {"A": -600}),
    (6865.12, 10165.12, {"B": 300}, {}),
    (10161.82, 10161.82, {}, {}),
]


def _compare(index, cash, nav, holdings, pending) -> None:
    expected_cash, expected_nav, expected_holdings, expected_pending = EXPECTED[index]
    assert cash == pytest.approx(expected_cash, abs=ATOL)
    assert nav == pytest.approx(expected_nav, abs=ATOL)
    assert holdings == expected_holdings
    assert pending == expected_pending


def test_competing_entries_and_limit_down_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    # The public curve merges same-day entries. Observe the mark just before B
    # for the balance after A, without changing the sizing rule or its inputs.
    mark = portfolio._mark_equity
    snapshots = []

    def observe(cash, positions, bars, last_close, price_index):
        nav = mark(cash, positions, bars, last_close, price_index)
        if price_index == 3 or positions:
            held = {s: p.units for s, p in positions.items()}
            pending = {s: -p.units for s, p in positions.items() if p.pending_exit}
            snapshots.append((cash, nav, held, pending))
        return nav

    monkeypatch.setattr(portfolio, "_mark_equity", observe)
    a = _frame([10, 10, 9, 9.8, 10], 1)
    a.loc[DAYS[2], "down_limit"] = 9.0
    b = _frame([10, 10, 11, 11, 11], 3)
    config = BacktestConfig(
        initial_cash=10_000,
        max_position_weight=0.61,
        risk_fraction=0.2,
        stop_atr_multiple=2,
        lot_size=100,
        commission_bps=10,
        slippage_bps=0,
    )
    # Reverse insertion order so priority depends on the symbol, not the mapping.
    result = portfolio.run_portfolio_backtest({"B": b, "A": a}, config)
    assert len(snapshots) == len(EXPECTED)
    for i, snapshot in enumerate(snapshots):
        _compare(i, *snapshot)
    # Both want 600. After A costs 6,006, only three more lots fit.
    a, b = result.trades
    assert [(t.symbol, t.units, t.entry_time, t.entry_price) for t in (a, b)] == [
        ("A", 600, DAYS[1], 10),
        ("B", 300, DAYS[1], 10),
    ]
    assert [(t.exit_time, t.exit_price, t.exit_reason) for t in (a, b)] == [
        (DAYS[3], 9.8, "smx_exit"),
        (DAYS[4], 11, "smx_exit"),
    ]
    assert [a.commission, b.commission] == pytest.approx([11.88, 6.3], abs=ATOL)
    assert result.metrics["commission_paid"] == pytest.approx(18.18, abs=ATOL)
    assert result.metrics["blocked_smx_exit_day_count"] == 1
    assert result.metrics["blocked_stop_exit_day_count"] == 0
    assert result.metrics["blocked_exit_day_count"] == 1
    curve = result.equity_curve
    assert curve.index.equals(DAYS)
    assert curve.position_count.tolist() == [0, 2, 2, 1, 0]
    for day, event in enumerate([0, 2, 3, 4, 5]):
        assert curve.cash.iloc[day] == pytest.approx(EXPECTED[event][0], abs=ATOL)
        assert curve.equity.iloc[day] == pytest.approx(EXPECTED[event][1], abs=ATOL)


@pytest.mark.skipif(
    importlib.util.find_spec("quant_backtest_core") is None, reason="optional Core not installed"
)
def test_replay_shared_cash_events_in_core() -> None:
    """Reconcile agreed fills. Core does not choose sizes, enforce limits or retry here."""
    from quant_backtest_core.backtest.account_events import (
        AccountEvent,
        AccountEventAdapter,
        EventAccountConfig,
    )
    from quant_backtest_core.backtest.paper_account import PaperState

    cfg = EventAccountConfig(source_binding="shared-cash-test-v1", input_binding="five-bars-v1")
    account = AccountEventAdapter(PaperState(DAYS[0], 10000, {}, {}), cfg)

    def check(index: int) -> None:
        pending = {o["symbol"]: o["remaining"] for o in account.pending.values()}
        assert len(pending) == len(account.pending)
        _compare(
            index, account.visible.cash, account.visible_nav, account.visible.quantities, pending
        )

    def admit(day, ident, symbol, quantity, limit, risk_price, budget):
        account.admit_order(
            ident,
            symbol,
            quantity,
            limit,
            as_of=DAYS[day],
            locate_quantity=0,
            risk_limit=20000,
            risk_price=risk_price,
            fee_budget=budget,
        )
        assert account.pending[ident]["remaining"] == quantity

    def apply(day, marks, ident, quantity=None, price=None, fee=None):
        at = DAYS[day]
        inputs = {
            "price_basis": "raw",
            "marks": {k: {"value": v, "available_at": at.isoformat()} for k, v in marks.items()},
            "borrow_rates": {},
            "locate_quantities": {},
            "financing_rate": {"value": 0, "available_at": DAYS[0].isoformat()},
        }
        if quantity is None:
            event = AccountEvent(ident, "projection", at, at, {"inputs": inputs})
        else:
            payload = dict(order_id=ident, quantity=quantity, price=price, fee=fee, inputs=inputs)
            event = AccountEvent(ident, "fill", at, at, payload)
        account.apply(event)
        account.deliver(at)

    check(0)
    admit(1, "buy-a", "A", 600, 10, 10, 6)
    apply(1, {"A": 10}, "buy-a", 600, 10, 6)
    check(1)
    # Core rejects the unaffordable order. Workbench sizes B before admission.
    with pytest.raises(ValueError, match="cash reservation exceeds buying power"):
        admit(1, "oversized", "B", 600, 10, 10, 6)
    check(1)
    admit(1, "buy-b", "B", 300, 10, 10, 3)
    apply(1, {"A": 10, "B": 10}, "buy-b", 300, 10, 3)
    check(2)
    # Represent Workbench's unfilled intent as a pending sell. The fixture
    # supplies the no-fill decision and next opening fill, not an exchange model.
    admit(2, "sell-a", "A", -600, 9, 10, 6)
    apply(2, {"A": 9, "B": 11}, "blocked-mark")
    check(3)
    account = AccountEventAdapter.restore(account.checkpoint(), cfg)
    check(3)
    apply(3, {"A": 9.8, "B": 11}, "sell-a", -600, 9.8, 5.88)
    check(4)
    admit(4, "sell-b", "B", -300, 11, 11, 3.3)
    apply(4, {"B": 11}, "sell-b", -300, 11, 3.3)
    check(5)
