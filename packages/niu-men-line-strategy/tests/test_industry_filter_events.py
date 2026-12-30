import json
import runpy
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "analyze_industry_filter_events.py"


@pytest.fixture
def study(tmp_path, monkeypatch):
    days = pd.bdate_range("2021-01-04", periods=180)
    dates = days.strftime("%Y%m%d")
    raw = tmp_path / "daily" / "data"
    raw.mkdir(parents=True)
    price = 100 + np.sin(np.arange(len(days)) / 8)
    price[24::28] += 6
    bars = pd.DataFrame(
        {
            "trade_date": dates,
            "open": price,
            "high": price + 0.5,
            "low": price - 0.4,
            "close": price + 0.1,
            "vol": 1000.0,
            "amount": 3800.0,
            "is_suspended": False,
        }
    )
    for name in ("open", "high", "low", "close"):
        bars[f"adj_{name}"] = bars[name]
    bars.to_parquet(raw / "B.parquet", index=False)
    pd.DataFrame(
        {"symbol": ["B"], "industry_code": "X", "effective_date": "20201231", "end_date": None}
    ).to_parquet(tmp_path / "changes.parquet")
    pd.DataFrame(
        {"sw_industry_code": ["X"], "mapped_industry_code": "I", "status": "mapped"}
    ).to_csv(tmp_path / "audit.csv", index=False)
    monkeypatch.syspath_prepend(str(RUNNER.parent))

    def run(*, declining=False, skipped=False):
        rows = [("20201231", "X"), (dates[79], "X")]
        if not skipped:
            rows.extend([("20201231", "B"), (dates[134], "B")])
        pd.DataFrame(rows, columns=["trade_date", "symbol"]).assign(selected=1).to_csv(
            tmp_path / "screen.csv", index=False
        )
        pd.DataFrame(
            {
                "trade_date": days,
                "industry_code": "I",
                "sector_close": 500 - np.arange(len(days)) if declining else 100.0,
                "sector_ma20": 101.0,
                "sector_ma60": 110.0,
            }
        ).to_parquet(tmp_path / "context.parquet", index=False)
        reports = tmp_path / "reports"
        args = [
            str(RUNNER),
            "--daily-clean-root",
            str(raw.parent),
            "--industry-changes",
            str(tmp_path / "changes.parquet"),
            "--industry-audit",
            str(tmp_path / "audit.csv"),
            "--industry-context",
            str(tmp_path / "context.parquet"),
            "--pit-universe",
            str(tmp_path / "screen.csv"),
            "--report-dir",
            str(reports),
            "--horizons",
            "5,2,5",
            "--train-bars",
            "60",
            "--test-bars",
            "60",
            "--step-bars",
            "60",
        ]
        monkeypatch.setattr(sys, "argv", args)
        runpy.run_path(str(RUNNER), run_name="__main__")
        report = json.loads(next(reports.glob("*.json")).read_text(encoding="utf-8"))
        return report, pd.read_csv(report["outputs"]["events"])

    return run


@pytest.mark.parametrize("skipped", [True, False])
def test_no_events_preserves_horizons_and_distinguishes_missing_coverage(study, skipped):
    report, events = study(skipped=skipped)
    assert report["event_count"] == report["symbol_count"] == 0
    assert events.empty
    assert {"symbol", "entry_date", "forward_return_2d", "forward_return_5d"} <= set(events)
    assert report["quality_checks"]["forward_return_columns_present"]
    assert report["quality_checks"]["symbols_evaluated"] is not skipped
    assert report["coverage"]["evaluated_symbols"] == int(not skipped)
    assert report["coverage"]["skip_reasons"] == {"no_industry_history": 1}
    summary = pd.read_csv(report["outputs"]["summary"])
    assert summary["event_count"].tolist() == [0]
    assert summary.filter(like="forward_return_").isna().all(axis=None)


def test_events_use_the_current_pool_and_record_the_supplied_inputs(study, tmp_path):
    report, events = study(declining=True)
    assert events["event_date"].tolist() == ["2021-07-13", "2021-08-20"]
    assert report["inputs"] == {
        "stock_pool": str(tmp_path / "screen.csv"),
        "industry_changes": str(tmp_path / "changes.parquet"),
        "industry_audit": str(tmp_path / "audit.csv"),
        "industry_context": str(tmp_path / "context.parquet"),
        "daily_clean_root": str(tmp_path / "daily"),
    }
    assert report["coverage"]["requested_symbols"] == 2
    assert report["coverage"]["evaluated_symbols"] == 1
    assert report["coverage"]["skipped_symbols"] == 1
