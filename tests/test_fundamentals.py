"""Fundamentals and shares store -- the inputs to `characteristics_panel`.

A vendor loader (CRSP/Compustat, or the EDGAR fallback) maps its columns onto
these two tables and writes them here; the panel reads them back. Validation is
the panel's own column contract, applied on write so bad rows never land.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import polars as pl
import pytest

from recsignal.store.bars import BarStoreError, characteristics_panel, write_bars
from recsignal.store.fundamentals import (
    load_fundamentals,
    load_shares,
    write_fundamentals,
    write_shares,
)
from tests.test_bars import _bars, _live, _master


def _fundamentals(rows: list[tuple[UUID, date, date | None, float]]) -> pl.DataFrame:
    return pl.DataFrame(
        [(str(s), p, f, b) for s, p, f, b in rows],
        schema={
            "security_id": pl.String,
            "period_end": pl.Date,
            "filed_date": pl.Date,
            "book_equity": pl.Float64,
        },
        orient="row",
    )


def _shares(rows: list[tuple[UUID, date, float]]) -> pl.DataFrame:
    return pl.DataFrame(
        [(str(s), d, n) for s, d, n in rows],
        schema={
            "security_id": pl.String,
            "effective_date": pl.Date,
            "shares_outstanding": pl.Float64,
        },
        orient="row",
    ).with_columns(filed_date=pl.lit(None, dtype=pl.Date))


# --- round trip and upsert --------------------------------------------------


def test_fundamentals_round_trip_sorted(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_fundamentals(
        _fundamentals(
            [
                (b, date(2019, 12, 31), date(2020, 2, 1), 2.0),
                (a, date(2019, 12, 31), None, 1.0),
            ]
        ),
        tmp_path,
    )

    out = load_fundamentals(tmp_path)

    assert out["security_id"].to_list() == sorted([str(a), str(b)])
    assert out.schema["filed_date"] == pl.Date
    assert out.filter(pl.col("security_id") == str(a))["filed_date"][0] is None


def test_rewriting_undated_rows_replaces_rather_than_duplicates(tmp_path: Path) -> None:
    """A null `filed_date` is a key value here, not a missing one.

    Without null-equal matching the re-pull would keep the old undated row
    next to the new one, and the next write would then fail as ambiguous.
    """
    a = uuid4()
    write_fundamentals(_fundamentals([(a, date(2019, 12, 31), None, 1.0)]), tmp_path)
    write_fundamentals(_fundamentals([(a, date(2019, 12, 31), None, 1.5)]), tmp_path)

    out = load_fundamentals(tmp_path)

    assert out["book_equity"].to_list() == [1.5]


def test_a_dated_row_supersedes_an_undated_one(tmp_path: Path) -> None:
    """A filing date is more information, not a conflicting fact.

    Before the fix the stored undated row survived next to the dated one and
    every later write of that period failed as ambiguous.
    """
    a = uuid4()
    write_fundamentals(_fundamentals([(a, date(2019, 12, 31), None, 500.0)]), tmp_path)
    write_fundamentals(
        _fundamentals([(a, date(2019, 12, 31), date(2020, 2, 14), 500.0)]), tmp_path
    )

    out = load_fundamentals(tmp_path)

    assert out["filed_date"].to_list() == [date(2020, 2, 14)]


def test_replace_mode_drops_a_securitys_stale_rows(tmp_path: Path) -> None:
    """A corrected filing date cannot be told from a restatement by the store,
    so a full re-pull says so: the stale 2020-02-01 row would leak early."""
    a, b = uuid4(), uuid4()
    write_fundamentals(
        _fundamentals(
            [
                (a, date(2019, 12, 31), date(2020, 2, 1), 500.0),
                (b, date(2019, 12, 31), date(2020, 2, 1), 70.0),
            ]
        ),
        tmp_path,
    )

    write_fundamentals(
        _fundamentals([(a, date(2019, 12, 31), date(2020, 3, 15), 500.0)]),
        tmp_path,
        mode="replace",
    )

    out = load_fundamentals(tmp_path)
    assert out.filter(pl.col("security_id") == str(a))["filed_date"].to_list() == [
        date(2020, 3, 15)
    ]
    assert out.filter(pl.col("security_id") == str(b)).height == 1


def test_replace_mode_for_shares(tmp_path: Path) -> None:
    a = uuid4()
    write_shares(_shares([(a, date(2020, 1, 1), 10.0)]), tmp_path)

    write_shares(_shares([(a, date(2020, 1, 2), 10.0)]), tmp_path, mode="replace")

    assert load_shares(tmp_path)["effective_date"].to_list() == [date(2020, 1, 2)]


def test_restatements_accumulate_by_filing_date(tmp_path: Path) -> None:
    a = uuid4()
    write_fundamentals(
        _fundamentals([(a, date(2019, 12, 31), date(2020, 2, 1), 1.0)]), tmp_path
    )
    write_fundamentals(
        _fundamentals([(a, date(2019, 12, 31), date(2020, 11, 1), 0.9)]), tmp_path
    )

    assert load_fundamentals(tmp_path).height == 2


def test_integer_columns_from_a_loader_are_cast_before_merging(tmp_path: Path) -> None:
    """Vendor files often carry whole-dollar book equity as integers."""
    a = uuid4()
    write_fundamentals(_fundamentals([(a, date(2018, 12, 31), None, 1.0)]), tmp_path)
    ints = _fundamentals([(a, date(2019, 12, 31), None, 2.0)]).with_columns(
        book_equity=pl.col("book_equity").cast(pl.Int64)
    )

    write_fundamentals(ints, tmp_path)

    assert load_fundamentals(tmp_path)["book_equity"].to_list() == [1.0, 2.0]


def test_other_securities_are_left_alone(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_shares(_shares([(a, date(2020, 1, 1), 10.0)]), tmp_path)
    write_shares(_shares([(b, date(2020, 1, 1), 20.0)]), tmp_path)
    write_shares(_shares([(a, date(2020, 1, 1), 11.0)]), tmp_path)

    out = load_shares(tmp_path)

    assert dict(zip(out["security_id"], out["shares_outstanding"], strict=True)) == {
        str(a): 11.0,
        str(b): 20.0,
    }


def test_empty_store_loads_typed_empty_frames(tmp_path: Path) -> None:
    assert load_fundamentals(tmp_path).height == 0
    assert load_shares(tmp_path).schema["shares_outstanding"] == pl.Float64


# --- validation on write ----------------------------------------------------


def test_invalid_write_leaves_the_store_untouched(tmp_path: Path) -> None:
    a = uuid4()
    write_shares(_shares([(a, date(2020, 1, 1), 10.0)]), tmp_path)

    with pytest.raises(BarStoreError):
        write_shares(_shares([(a, date(2020, 2, 1), -1.0)]), tmp_path)

    assert load_shares(tmp_path)["shares_outstanding"].to_list() == [10.0]


def test_write_that_makes_a_period_ambiguous_is_refused(tmp_path: Path) -> None:
    """Each write is fine alone; together one period has an undated row."""
    a = uuid4()
    write_fundamentals(
        _fundamentals([(a, date(2019, 12, 31), date(2020, 2, 1), 1.0)]), tmp_path
    )

    with pytest.raises(BarStoreError, match="filed_date"):
        write_fundamentals(
            _fundamentals([(a, date(2019, 12, 31), None, 2.0)]), tmp_path
        )

    assert load_fundamentals(tmp_path).height == 1


def test_duplicate_keys_within_one_write_are_refused(tmp_path: Path) -> None:
    a = uuid4()
    rows = [(a, date(2020, 1, 1), 1.0), (a, date(2020, 1, 1), 2.0)]

    with pytest.raises(BarStoreError, match="duplicate"):
        write_shares(_shares(rows), tmp_path)


# --- end to end with the panel ----------------------------------------------


def test_panel_reads_what_the_store_wrote(tmp_path: Path) -> None:
    a = uuid4()
    bars, funds = tmp_path / "bars", tmp_path / "fundamentals"
    write_bars(_bars(a, date(2020, 12, 1), [10.0] * 3), bars)
    write_fundamentals(_fundamentals([(a, date(2019, 12, 31), None, 500.0)]), funds)
    write_shares(_shares([(a, date(2020, 1, 1), 100.0)]), funds)

    panel = characteristics_panel(
        date(2021, 1, 4),
        bars,
        _master(_live(a)),
        load_fundamentals(funds),
        load_shares(funds),
    )

    assert panel["book_to_market"].to_list() == [pytest.approx(0.5)]
