"""Characteristics panel and simulator arrays -- `SPEC.md` 3.1, 7, 10 (M1), 11.

Synthetic bars on consecutive calendar days, as in `test_bars.py`: the panel
counts bars, not calendar days, except for the calendar lookback cap.

The look-ahead rule under test throughout: the panel for `as_of` is what was
known at the *start* of `as_of`. Bars on or after `as_of` never enter it, and
book equity enters only once it is six months past fiscal period end (and
filed, when a filing date is known).
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np
import polars as pl
import pytest

from recsignal.store.bars import (
    BAR_ARRAY_FIELDS,
    MOMENTUM_BARS,
    MOMENTUM_SKIP_BARS,
    BarStoreError,
    characteristics_panel,
    load_bars,
    to_arrays,
    write_bars,
)
from recsignal.store.security_master import SecurityMaster
from tests.test_bars import _bars, _delisted, _live, _master

AS_OF = date(2021, 3, 1)


def _history(  # noqa: PLR0913 -- fixture builder; each keyword is one knob
    security_id: UUID,
    n: int,
    *,
    end: date = AS_OF,
    closes: list[float] | None = None,
    volumes: list[float] | None = None,
    dividends: list[float] | None = None,
) -> pl.DataFrame:
    """`n` daily bars ending the day before `end`."""
    return _bars(
        security_id,
        end - timedelta(days=n),
        closes or [10.0] * n,
        volumes=volumes,
        dividends=dividends,
    )


def _fundamentals(
    rows: list[tuple[UUID, date, date | None, float]] | None = None,
) -> pl.DataFrame:
    rows = rows or []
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


def _shares(rows: list[tuple[UUID, date, float]] | None = None) -> pl.DataFrame:
    rows = rows or []
    return pl.DataFrame(
        [(str(s), d, n) for s, d, n in rows],
        schema={
            "security_id": pl.String,
            "effective_date": pl.Date,
            "shares_outstanding": pl.Float64,
        },
        orient="row",
    ).with_columns(filed_date=pl.lit(None, dtype=pl.Date))


def _panel(
    root: Path,
    master: SecurityMaster,
    *,
    fundamentals: pl.DataFrame | None = None,
    shares: pl.DataFrame | None = None,
    as_of: date = AS_OF,
) -> pl.DataFrame:
    return characteristics_panel(
        as_of,
        root,
        master,
        fundamentals if fundamentals is not None else _fundamentals(),
        shares if shares is not None else _shares(),
    )


def _row(panel: pl.DataFrame, security_id: UUID) -> dict[str, object]:
    rows = panel.filter(pl.col("security_id") == str(security_id)).to_dicts()
    assert len(rows) == 1
    return rows[0]


# --- market equity ----------------------------------------------------------


def test_market_equity_uses_last_close_strictly_before_as_of(tmp_path: Path) -> None:
    """A bar on `as_of` itself is not yet known at entry and must not leak in."""
    a = uuid4()
    write_bars(_history(a, 3, closes=[10.0, 11.0, 12.0]), tmp_path)
    write_bars(_bars(a, AS_OF, [999.0]), tmp_path)
    shares = _shares([(a, date(2020, 1, 1), 1_000.0)])

    row = _row(_panel(tmp_path, _master(_live(a)), shares=shares), a)

    assert row["last_bar_date"] == AS_OF - timedelta(days=1)
    assert row["close"] == 12.0
    assert row["market_equity"] == pytest.approx(12_000.0)


def test_shares_outstanding_is_as_of_and_strictly_before(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)
    shares = _shares(
        [
            (a, date(2020, 1, 1), 1_000.0),
            (a, date(2021, 1, 1), 2_000.0),
            (a, AS_OF, 9_999.0),  # announced on as_of: not yet known
        ]
    )

    row = _row(_panel(tmp_path, _master(_live(a)), shares=shares), a)

    assert row["shares_outstanding"] == 2_000.0
    assert row["market_equity"] == pytest.approx(20_000.0)


def test_shares_wait_for_their_filing_date(tmp_path: Path) -> None:
    """Shares as of a quarter end are reported weeks later in the 10-Q."""
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)
    shares = _shares([(a, date(2020, 1, 1), 1_000.0)]).vstack(
        pl.DataFrame(
            {
                "security_id": [str(a)],
                "effective_date": [date(2020, 12, 31)],
                "shares_outstanding": [2_000.0],
                "filed_date": [AS_OF],  # filed on as_of: not yet known
            }
        )
    )

    row = _row(_panel(tmp_path, _master(_live(a)), shares=shares), a)

    assert row["shares_outstanding"] == 1_000.0


def test_missing_shares_leaves_market_equity_null(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)

    row = _row(_panel(tmp_path, _master(_live(a))), a)

    assert row["market_equity"] is None
    assert row["book_to_market"] is None


# --- book equity: the six-month lag -----------------------------------------


def _book_case(
    tmp_path: Path, fundamentals: pl.DataFrame, as_of: date
) -> dict[str, object]:
    a = UUID(fundamentals["security_id"][0])
    write_bars(_history(a, 3, end=as_of), tmp_path)
    shares = _shares([(a, date(2015, 1, 1), 100.0)])
    panel = _panel(
        tmp_path,
        _master(_live(a)),
        fundamentals=fundamentals,
        shares=shares,
        as_of=as_of,
    )
    return _row(panel, a)


def test_book_equity_is_not_usable_before_six_months(tmp_path: Path) -> None:
    a = uuid4()
    funds = _fundamentals([(a, date(2019, 12, 31), None, 500.0)])

    row = _book_case(tmp_path, funds, date(2020, 6, 29))

    assert row["book_equity"] is None
    assert row["fiscal_period_end"] is None
    assert row["book_to_market"] is None


def test_book_equity_is_usable_from_six_months(tmp_path: Path) -> None:
    """FYE December enters at the end-of-June formation (Fama-French)."""
    a = uuid4()
    funds = _fundamentals([(a, date(2019, 12, 31), None, 500.0)])

    row = _book_case(tmp_path, funds, date(2020, 6, 30))

    assert row["book_equity"] == 500.0
    assert row["fiscal_period_end"] == date(2019, 12, 31)
    # close 10 x 100 shares = 1,000 market equity
    assert row["book_to_market"] == pytest.approx(0.5)


def test_late_filing_delays_book_equity_past_the_lag(tmp_path: Path) -> None:
    """The lag is a floor, not a guarantee: a late filer is still unknown."""
    a = uuid4()
    funds = _fundamentals([(a, date(2019, 12, 31), date(2020, 9, 15), 500.0)])

    early = _book_case(tmp_path / "early", funds, date(2020, 9, 15))
    late = _book_case(tmp_path / "late", funds, date(2020, 9, 16))

    assert early["book_equity"] is None
    assert late["book_equity"] == 500.0


def test_latest_usable_period_wins(tmp_path: Path) -> None:
    a = uuid4()
    funds = _fundamentals(
        [
            (a, date(2018, 12, 31), None, 300.0),
            (a, date(2019, 12, 31), None, 500.0),
            (a, date(2020, 12, 31), None, 900.0),  # not usable until 2021-06-30
        ]
    )

    row = _book_case(tmp_path, funds, date(2021, 3, 1))

    assert row["book_equity"] == 500.0
    assert row["fiscal_period_end"] == date(2019, 12, 31)


def test_restatement_is_used_only_once_filed(tmp_path: Path) -> None:
    a = uuid4()
    funds = _fundamentals(
        [
            (a, date(2019, 12, 31), date(2020, 2, 20), 500.0),
            (a, date(2019, 12, 31), date(2020, 11, 2), 450.0),  # restated
        ]
    )

    before = _book_case(tmp_path / "before", funds, date(2020, 11, 2))
    after = _book_case(tmp_path / "after", funds, date(2020, 11, 3))

    assert before["book_equity"] == 500.0
    assert after["book_equity"] == 450.0


def test_nonpositive_book_equity_has_no_book_to_market(tmp_path: Path) -> None:
    """Fama-French drop BE <= 0 from the B/M sort; the raw value is kept."""
    a = uuid4()
    funds = _fundamentals([(a, date(2019, 12, 31), None, -50.0)])

    row = _book_case(tmp_path, funds, date(2020, 7, 1))

    assert row["book_equity"] == -50.0
    assert row["book_to_market"] is None


# --- momentum and dollar volume ---------------------------------------------

_NEEDED = MOMENTUM_BARS + 1  # the close one bar before the window opens


def test_momentum_is_twelve_minus_one_total_return(tmp_path: Path) -> None:
    """Return from bar k=253 to bar k=22 (k=1 is the last bar before as_of).

    The dividend inside the window counts; the one inside the skipped most
    recent month does not.
    """
    a = uuid4()
    n = 300
    closes = [100.0 * 1.001**i for i in range(n)]
    dividends = [0.0] * n
    in_window, in_skip = n - 100, n - 5
    dividends[in_window] = 1.0
    dividends[in_skip] = 1.0
    write_bars(_history(a, n, closes=closes, dividends=dividends), tmp_path)

    row = _row(_panel(tmp_path, _master(_live(a))), a)

    first, last = n - _NEEDED, n - 1 - MOMENTUM_SKIP_BARS
    price_only = closes[last] / closes[first]
    dividend_factor = (closes[in_window] + 1.0) / closes[in_window]
    assert row["momentum_12_1"] == pytest.approx(price_only * dividend_factor - 1)


def test_momentum_needs_a_full_window(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_bars(_history(a, _NEEDED), tmp_path)
    write_bars(_history(b, _NEEDED - 1), tmp_path)

    panel = _panel(tmp_path, _master(_live(a), _live(b)))

    assert _row(panel, a)["momentum_12_1"] == pytest.approx(0.0)
    assert _row(panel, b)["momentum_12_1"] is None


def test_adv_matches_the_bar_store_definition(tmp_path: Path) -> None:
    """Same 20 prior bars as `load_bars`' `adv_20d_usd` on the as-of date."""
    a = uuid4()
    n = 40
    closes = [10.0 + i for i in range(n + 1)]
    volumes = [1_000.0 * (i + 1) for i in range(n + 1)]
    write_bars(
        _history(
            a, n + 1, end=AS_OF + timedelta(days=1), closes=closes, volumes=volumes
        ),
        tmp_path,
    )

    row = _row(_panel(tmp_path, _master(_live(a))), a)
    store = load_bars([a], AS_OF, AS_OF, tmp_path)

    assert row["adv_20d_usd"] == pytest.approx(store["adv_20d_usd"][0])


def test_adv_needs_twenty_prior_bars(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 19), tmp_path)

    assert _row(_panel(tmp_path, _master(_live(a))), a)["adv_20d_usd"] is None


# --- universe ---------------------------------------------------------------


def test_universe_drops_securities_delisted_before_as_of(tmp_path: Path) -> None:
    gone, today, live = uuid4(), uuid4(), uuid4()
    for sid in (gone, today, live):
        write_bars(_history(sid, 5, end=AS_OF - timedelta(days=10)), tmp_path)
    master = _master(
        _delisted(gone, AS_OF - timedelta(days=11), -0.3),
        _delisted(today, AS_OF, -0.3),
        _live(live),
    )

    panel = _panel(tmp_path, master)

    assert set(panel["security_id"]) == {str(today), str(live)}


def test_universe_excludes_securities_first_trading_on_as_of(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_bars(_history(a, 3), tmp_path)
    write_bars(_bars(b, AS_OF, [10.0, 10.0]), tmp_path)

    panel = _panel(tmp_path, _master(_live(a), _live(b)))

    assert set(panel["security_id"]) == {str(a)}


def test_bars_older_than_the_lookback_cap_are_ignored(tmp_path: Path) -> None:
    """A long-halted security does not get momentum from years-old prices."""
    a = uuid4()
    write_bars(_history(a, _NEEDED, end=AS_OF - timedelta(days=600)), tmp_path)

    assert _panel(tmp_path, _master(_live(a))).height == 0


def test_security_missing_from_master_raises(tmp_path: Path) -> None:
    write_bars(_history(uuid4(), 3), tmp_path)

    with pytest.raises(BarStoreError, match="security master"):
        _panel(tmp_path, _master())


def test_empty_store_gives_an_empty_typed_panel(tmp_path: Path) -> None:
    panel = _panel(tmp_path, _master())

    assert panel.height == 0
    assert panel.schema["market_equity"] == pl.Float64
    assert panel.schema["fiscal_period_end"] == pl.Date


def test_panel_is_invariant_to_anything_on_or_after_as_of(tmp_path: Path) -> None:
    """The look-ahead property: future bars, shares and filings change nothing."""
    a = uuid4()
    write_bars(_history(a, _NEEDED + 10), tmp_path)
    funds = _fundamentals([(a, date(2019, 12, 31), date(2020, 3, 1), 500.0)])
    shares = _shares([(a, date(2020, 1, 1), 100.0)])
    before = _panel(tmp_path, _master(_live(a)), fundamentals=funds, shares=shares)

    write_bars(_bars(a, AS_OF, [500.0] * 30, volumes=[1e9] * 30), tmp_path)
    funds_later = pl.concat(
        [funds, _fundamentals([(a, date(2020, 6, 30), AS_OF, 1e12)])]
    )
    shares_later = pl.concat([shares, _shares([(a, AS_OF, 1e9)])])
    after = _panel(
        tmp_path, _master(_live(a)), fundamentals=funds_later, shares=shares_later
    )

    assert after.equals(before)


# --- input validation -------------------------------------------------------


def test_fundamentals_with_null_book_equity_raise(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)
    funds = _fundamentals([(a, date(2019, 12, 31), None, 1.0)]).with_columns(
        book_equity=pl.lit(None, dtype=pl.Float64)
    )

    with pytest.raises(BarStoreError, match="null"):
        _panel(tmp_path, _master(_live(a)), fundamentals=funds)


def test_ambiguous_restatement_raises(tmp_path: Path) -> None:
    """Two rows for one period with no filing date: which was known when?"""
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)
    funds = _fundamentals(
        [(a, date(2019, 12, 31), None, 1.0), (a, date(2019, 12, 31), None, 2.0)]
    )

    with pytest.raises(BarStoreError, match="period"):
        _panel(tmp_path, _master(_live(a)), fundamentals=funds)


def test_nonpositive_shares_raise(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)

    with pytest.raises(BarStoreError, match="shares"):
        _panel(
            tmp_path,
            _master(_live(a)),
            shares=_shares([(a, date(2020, 1, 1), 0.0)]),
        )


def test_duplicate_shares_dates_raise(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)
    shares = _shares([(a, date(2020, 1, 1), 1.0), (a, date(2020, 1, 1), 2.0)])

    with pytest.raises(BarStoreError, match="duplicate"):
        _panel(tmp_path, _master(_live(a)), shares=shares)


def test_non_canonical_ids_in_inputs_raise(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_history(a, 3), tmp_path)
    shares = _shares([(a, date(2020, 1, 1), 1.0)]).with_columns(
        security_id=pl.col("security_id").str.to_uppercase()
    )

    with pytest.raises(BarStoreError, match="canonical"):
        _panel(tmp_path, _master(_live(a)), shares=shares)


# --- to_arrays --------------------------------------------------------------


def test_to_arrays_lays_out_fields_in_the_fixed_order(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0 + i for i in range(25)]), tmp_path)
    frame = load_bars([a], date(2020, 1, 1), date(2020, 1, 25), tmp_path)

    arr = to_arrays(frame)

    assert arr.dtype == np.float64
    assert arr.shape == (25, len(BAR_ARRAY_FIELDS))
    assert arr.flags["C_CONTIGUOUS"]
    for j, field in enumerate(BAR_ARRAY_FIELDS):
        expected = frame[field].to_numpy().astype(np.float64)
        np.testing.assert_array_equal(arr[:, j], expected)


def test_to_arrays_maps_null_adv_to_nan(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0] * 21), tmp_path)
    frame = load_bars([a], date(2020, 1, 1), date(2020, 1, 21), tmp_path)

    adv = to_arrays(frame)[:, BAR_ARRAY_FIELDS.index("adv_20d_usd")]

    assert np.isnan(adv[:20]).all()
    assert adv[20] == pytest.approx(10_000.0)


def test_to_arrays_rejects_more_than_one_security(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0] * 3), tmp_path)
    write_bars(_bars(b, date(2020, 1, 1), [10.0] * 3), tmp_path)
    frame = load_bars([a, b], date(2020, 1, 1), date(2020, 1, 3), tmp_path)

    with pytest.raises(BarStoreError, match="one security"):
        to_arrays(frame)


def test_to_arrays_rejects_unordered_rows(tmp_path: Path) -> None:
    """Row index is the simulator's timestamp, so order is load-bearing."""
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0, 11.0, 12.0]), tmp_path)
    frame = load_bars([a], date(2020, 1, 1), date(2020, 1, 3), tmp_path)

    with pytest.raises(BarStoreError, match="increasing"):
        to_arrays(frame.reverse())


def test_to_arrays_rejects_repeated_dates(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0, 11.0]), tmp_path)
    frame = load_bars([a], date(2020, 1, 1), date(2020, 1, 2), tmp_path)

    with pytest.raises(BarStoreError, match="increasing"):
        to_arrays(pl.concat([frame, frame]).sort("trade_date"))


def test_to_arrays_rejects_missing_columns() -> None:
    frame = _bars(uuid4(), date(2020, 1, 1), [10.0])  # no adv_20d_usd

    with pytest.raises(BarStoreError, match="adv_20d_usd"):
        to_arrays(frame)


def test_to_arrays_of_an_empty_frame_has_the_field_width(tmp_path: Path) -> None:
    frame = load_bars([uuid4()], date(2020, 1, 1), date(2020, 1, 3), tmp_path)

    assert to_arrays(frame).shape == (0, len(BAR_ARRAY_FIELDS))
