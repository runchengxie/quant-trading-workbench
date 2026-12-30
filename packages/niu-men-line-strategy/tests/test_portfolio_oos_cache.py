"""A portfolio fold can include only files accepted by this invocation."""

import json
import runpy
import sys
from pathlib import Path

import pandas as pd
import pytest

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "run_portfolio_oos.py"
DAYS = pd.bdate_range("2025-01-06", periods=6)
BASE = "nml_baseline"


def _cache(root: Path, name: str, variant: str = BASE) -> Path:
    path = root / f"{name}.parquet"
    pd.DataFrame(
        {
            "date": DAYS,
            **dict.fromkeys(("open", "high", "low", "close"), 100.0),
            "volume": 10_000,
            "atr": 2.0,
            "up_limit": 110.0,
            "down_limit": 90.0,
            f"entry__{variant}": DAYS[2] == DAYS,
            f"exit__{variant}": DAYS[3] == DAYS,
        }
    ).to_parquet(path, index=False)
    return path


@pytest.fixture
def study(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    pd.DataFrame(
        {"symbol": ["OTHER"], "industry_code": "I", "effective_date": "20241201", "end_date": None}
    ).to_parquet(tmp_path / "changes.parquet")
    pd.DataFrame(
        {"sw_industry_code": ["I"], "mapped_industry_code": "I", "status": "mapped"}
    ).to_csv(tmp_path / "audit.csv", index=False)
    pd.DataFrame({"trade_date": DAYS, "sector_ma60": 1.0, "industry_code": "I"}).to_parquet(
        tmp_path / "context.parquet"
    )

    def run(symbols, *, reuse=True, variant=BASE, remove_after=None):
        pd.DataFrame({"symbol": symbols, "trade_date": "20241231", "selected": 1}).to_csv(
            tmp_path / "pool.csv", index=False
        )
        if remove_after is not None:
            with (tmp_path / "pool.csv").open("a", encoding="utf-8") as file:
                file.write(f"C,{remove_after:%Y%m%d},1\n")
        args = [
            str(RUNNER),
            "--daily-clean-root",
            str(tmp_path),
            "--industry-changes",
            str(tmp_path / "changes.parquet"),
            "--industry-audit",
            str(tmp_path / "audit.csv"),
            "--pit-universe",
            str(tmp_path / "pool.csv"),
            "--industry-context",
            str(tmp_path / "context.parquet"),
            "--report-dir",
            str(tmp_path / "reports"),
            "--cache-dir",
            str(cache),
            "--train-bars",
            "2",
            "--test-bars",
            "4",
            "--variants",
            variant,
            "--research-commit",
            "a" * 40,
        ]
        if reuse:
            args.append("--reuse-cache")
        monkeypatch.setattr(sys, "argv", args)
        runpy.run_path(str(RUNNER), run_name="__main__")
        return json.loads(next((tmp_path / "reports").glob("*.json")).read_text(encoding="utf-8"))

    return cache, run


def test_unrelated_files_do_not_change_holdings_or_benchmark(study):
    cache, run = study
    for name in ("B", "C"):
        _cache(cache, name)
    pool = ["B", "C"]
    before = {key: Path(path).read_bytes() for key, path in run(pool)["outputs"].items()}
    old = _cache(cache, "A")
    saved = old.read_bytes()
    after = run(pool)
    assert after["coverage"]["evaluated_symbols"] == 2
    assert set(pd.read_csv(after["outputs"]["trades"]).symbol) == set(pool)
    assert old.read_bytes() == saved
    assert {key: Path(path).read_bytes() for key, path in after["outputs"].items()} == before


@pytest.mark.parametrize("reuse", [True, False])
def test_skipped_symbols_cannot_generate_trades_from_previous_files(study, reuse):
    cache, run = study
    old = _cache(cache, "A" if reuse else "B")
    saved = old.read_bytes()
    result = run(["B"], reuse=reuse)
    assert result["coverage"]["evaluated_symbols"] == 0
    reason = "cache_missing" if reuse else "no_industry_history"
    assert result["coverage"]["skip_reasons"] == {reason: 1}
    assert not result["quality_checks"]["fold_rows_present"]
    assert not Path(result["outputs"]["trades"]).read_bytes().strip()
    assert old.read_bytes() == saved


def test_reuse_cannot_revive_a_file_skipped_by_the_last_preparation(study):
    cache, run = study
    old = _cache(cache, "B")
    saved = old.read_bytes()
    assert run(["B"], reuse=False)["coverage"]["evaluated_symbols"] == 0
    result = run(["B"])
    assert result["coverage"]["evaluated_symbols"] == 0
    assert result["coverage"]["skip_reasons"] == {"cache_not_prepared": 1}
    assert not Path(result["outputs"]["trades"]).read_bytes().strip()
    assert old.read_bytes() == saved


def test_interrupted_cache_preparation_fails_closed(study):
    cache, run = study
    _cache(cache, "B")
    (cache / "prepared_symbols.json").write_text("null", encoding="utf-8")
    with pytest.raises(ValueError, match="incomplete"):
        run(["B"])


def test_reuse_requires_original_symbol_even_when_filenames_match(study):
    cache, run = study
    _cache(cache, "A_B")
    (cache / "prepared_symbols.json").write_text('["A+B"]', encoding="utf-8")
    report = run(["A_B"])
    assert report["coverage"]["evaluated_symbols"] == 0
    assert report["coverage"]["skip_reasons"] == {"cache_not_prepared": 1}
    report = run(["A+B"])
    assert set(pd.read_csv(report["outputs"]["trades"]).symbol) == {"A+B"}


def test_benchmark_works_without_default_signals(study):
    cache, run = study
    variant = "simple_20_day_breakout"
    _cache(cache, "B", variant)
    result = run(["B"], variant=variant)
    trades = pd.read_csv(result["outputs"]["trades"])
    assert set(trades.variant) == {"buy_and_hold", variant}
    assert set(trades.symbol) == {"B"}


def test_missing_requested_signals_still_fail(study):
    cache, run = study
    _cache(cache, "B")
    with pytest.raises(ValueError, match="missing columns"):
        run(["B"], variant="simple_20_day_breakout")


def test_cache_name_must_not_silently_rename_the_asset(study):
    cache, run = study
    _cache(cache, "A_B")
    result = run(["A+B"])
    assert set(pd.read_csv(result["outputs"]["trades"]).symbol) == {"A+B"}


def test_cache_name_collision_stops_before_io(study):
    cache, run = study
    _cache(cache, "A_B")
    with pytest.raises(ValueError, match="cache name collision"):
        run(["A+B", "A_B"])


def test_explicit_empty_variant_list_is_invalid(study):
    _, run = study
    with pytest.raises(ValueError, match="at least one"):
        run(["B"], variant=" , ")


def test_old_signals_on_excluded_dates_require_a_rebuild(study):
    cache, run = study
    old = _cache(cache, "B")
    saved = old.read_bytes()
    with pytest.raises(ValueError, match=r"outside.*universe"):
        run(["B"], remove_after=DAYS[2])
    assert old.read_bytes() == saved
