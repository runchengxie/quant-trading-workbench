import pandas as pd
import pytest

from niu_men_line_strategy import oos_support
from niu_men_line_strategy.oos_support import (
    attach_membership,
    dates,
    parse_reset_bars_neighborhood,
)


def test_dates_parses_compact_trade_dates() -> None:
    result = dates(pd.Series(["20260827"]), errors="raise")
    assert result.iloc[0] == pd.Timestamp("2026-08-27")


def test_parse_reset_bars_neighborhood_deduplicates_and_sorts() -> None:
    assert parse_reset_bars_neighborhood("5,3,5") == (3, 5)


def test_parse_reset_bars_neighborhood_rejects_non_positive_values() -> None:
    with pytest.raises(ValueError, match="positive"):
        parse_reset_bars_neighborhood("0,3")


def test_attach_membership_respects_effective_and_end_dates() -> None:
    data = pd.DataFrame(index=pd.to_datetime(["2026-01-02", "2026-01-05"]))
    memberships = pd.DataFrame(
        {
            "effective_date": pd.to_datetime(["2026-01-01"]),
            "end_date": pd.to_datetime(["2026-01-03"]),
            "mapped_industry_code": ["I1"],
        }
    )

    result = attach_membership(data, memberships)

    assert result["industry_code"].iloc[0] == "I1"
    assert pd.isna(result["industry_code"].iloc[1])


@pytest.mark.parametrize("explicit_exit", [False, True])
def test_membership_ends_on_the_first_session_after_the_next_snapshot(tmp_path, explicit_exit):
    records = [
        ("A", "20250331", 1),
        ("A", "20250131", 1),
        ("B", "20250228", 1),
        ("Y", "20250331", 0),
    ]
    if explicit_exit:
        records.append(("A", "20250228", 0))
    path = tmp_path / "pool.csv"
    pd.DataFrame(records, columns=["symbol", "trade_date", "selected"]).to_csv(path, index=False)
    universe = oos_support.load_monthly_universe(path)
    assert oos_support.requested_symbols(universe) == ["A", "B"]
    bars = pd.DataFrame(
        index=pd.to_datetime(
            ["20250131", "20250203", "20250228", "20250303", "20250331", "20250401"]
        )
    )
    a = oos_support.attach_pit_eligibility(bars, universe.loc[universe.symbol.eq("A")])
    b = oos_support.attach_pit_eligibility(bars, universe.loc[universe.symbol.eq("B")])
    assert a.tolist() == [False, True, True, False, False, True]
    assert b.tolist() == [False, False, False, True, True, False]


def test_an_explicit_empty_snapshot_ends_previous_eligibility(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("symbol,trade_date,selected\nA,20250131,1\nB,20250228,0\n", encoding="utf-8")
    universe = oos_support.load_monthly_universe(path)
    bars = pd.DataFrame(index=pd.to_datetime(["20250228", "20250303"]))
    assert oos_support.attach_pit_eligibility(bars, universe).tolist() == [True, False]


@pytest.mark.parametrize(
    "bad_row", ["A,20250131,0", "A,,1", ",20250228,1", "A,20250228,", "A,20250228,2"]
)
def test_ambiguous_membership_does_not_enter_the_cache(tmp_path, bad_row):
    path = tmp_path / "bad.csv"
    path.write_text(f"symbol,trade_date,selected\nA,20250131,1\n{bad_row}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="universe"):
        oos_support.load_monthly_universe(path)
