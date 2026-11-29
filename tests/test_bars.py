"""Market data store -- `SPEC.md` 5.2.1, 9, 11 and the M1 acceptance test (10).

Synthetic bars only. Dates are consecutive calendar days, which is fine: the
store and the return arithmetic care about bar order, not about the calendar.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import polars as pl
import pytest

from recsignal.config import DelistingConfig
from recsignal.store.bars import (
    BarStoreError,
    load_bars,
    returns_panel,
    write_bars,
)
from recsignal.store.security_master import (
    Security,
    SecurityExchange,
    SecurityMaster,
    SecurityTicker,
)

SHUMWAY = DelistingConfig(nyse_amex=-0.30, nasdaq=-0.55)


def _bars(
    security_id: UUID,
    start: date,
    closes: list[float],
    *,
    volumes: list[float] | None = None,
    dividends: list[float] | None = None,
) -> pl.DataFrame:
    n = len(closes)
    return pl.DataFrame(
        {
            "security_id": [str(security_id)] * n,
            "trade_date": [start + timedelta(days=i) for i in range(n)],
            "open": closes,
            "high": [c * 1.01 for c in closes],
            "low": [c * 0.99 for c in closes],
            "close": closes,
            "volume": volumes or [1_000.0] * n,
            "dividend": dividends or [0.0] * n,
        }
    )


def _live(security_id: UUID) -> Security:
    return Security(
        security_id=security_id,
        cusip=None,
        first_trade_date=None,
        delist_date=None,
        delist_reason=None,
        delist_exchange=None,
        delist_return=None,
    )


def _master(*securities: Security) -> SecurityMaster:
    """A master where every security has one open-ended listing window.

    The panel refuses a listed name with no exchange (NYSE breakpoints need
    it), so the default listing is the delisting exchange, or NASDAQ.
    """
    exchanges = [
        SecurityExchange(
            security_exchange_id=uuid4(),
            security_id=sec.security_id,
            exchange=sec.delist_exchange or "nasdaq",
            valid_from=date(1900, 1, 1),
            valid_to=None,
        )
        for sec in securities
    ]
    return SecurityMaster(securities=securities, tickers=[], exchanges=exchanges)


# --- write / load -----------------------------------------------------------


def test_round_trip_filters_dates_inclusively_and_sorts(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_bars(_bars(b, date(2020, 1, 1), [10.0] * 5), tmp_path)
    write_bars(_bars(a, date(2020, 1, 1), [20.0] * 5), tmp_path)

    out = load_bars([a, b], date(2020, 1, 2), date(2020, 1, 4), tmp_path)

    assert out.height == 6
    assert out["trade_date"].min() == date(2020, 1, 2)
    assert out["trade_date"].max() == date(2020, 1, 4)
    keys = list(zip(out["security_id"], out["trade_date"], strict=True))
    assert keys == sorted(keys)


def test_only_requested_securities_are_returned(tmp_path: Path) -> None:
    a, b = uuid4(), uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0] * 3), tmp_path)
    write_bars(_bars(b, date(2020, 1, 1), [10.0] * 3), tmp_path)

    out = load_bars([a], date(2020, 1, 1), date(2020, 1, 3), tmp_path)

    assert set(out["security_id"]) == {str(a)}


def test_partitioned_by_year_and_month(tmp_path: Path) -> None:
    write_bars(_bars(uuid4(), date(2019, 12, 30), [10.0] * 4), tmp_path)

    assert (tmp_path / "year=2019" / "month=12" / "bars.parquet").is_file()
    assert (tmp_path / "year=2020" / "month=01" / "bars.parquet").is_file()


def test_rewrite_is_idempotent_and_upserts(tmp_path: Path) -> None:
    """Re-pulling a vendor file replaces rows; it never duplicates them."""
    a, b = uuid4(), uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0] * 3), tmp_path)
    write_bars(_bars(b, date(2020, 1, 1), [50.0] * 3), tmp_path)
    write_bars(_bars(a, date(2020, 1, 1), [10.0] * 3), tmp_path)
    write_bars(_bars(a, date(2020, 1, 2), [11.0]), tmp_path)

    out = load_bars([a, b], date(2020, 1, 1), date(2020, 1, 3), tmp_path)

    assert out.height == 6
    restated = out.filter(
        (pl.col("security_id") == str(a)) & (pl.col("trade_date") == date(2020, 1, 2))
    )
    assert restated["close"].to_list() == [11.0]
    assert out.filter(pl.col("security_id") == str(b))["close"].to_list() == [50.0] * 3


def test_empty_store_loads_an_empty_frame(tmp_path: Path) -> None:
    out = load_bars([uuid4()], date(2020, 1, 1), date(2020, 12, 31), tmp_path)
    assert out.height == 0
    assert "close" in out.columns
    assert "adv_20d_usd" in out.columns


def test_write_does_not_mutate_store_when_validation_fails(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0] * 3), tmp_path)
    bad = _bars(a, date(2020, 1, 1), [10.0, -1.0, 10.0])

    with pytest.raises(BarStoreError):
        write_bars(bad, tmp_path)

    out = load_bars([a], date(2020, 1, 1), date(2020, 1, 3), tmp_path)
    assert out["close"].to_list() == [10.0] * 3


# --- validation -------------------------------------------------------------


@pytest.mark.parametrize(
    "mutate",
    [
        lambda f: f.drop("dividend"),
        lambda f: f.with_columns(security_id=pl.lit("not-a-uuid")),
        lambda f: f.with_columns(close=pl.lit(0.0)),
        lambda f: f.with_columns(low=pl.col("high") * 2),
        lambda f: f.with_columns(high=pl.col("close") * 0.5),
        lambda f: f.with_columns(volume=pl.lit(-1.0)),
        lambda f: f.with_columns(dividend=pl.lit(-0.1)),
        lambda f: f.with_columns(close=pl.lit(None, dtype=pl.Float64)),
        lambda f: pl.concat([f, f.head(1)]),
        lambda f: f.with_columns(close=pl.lit(float("nan"))),
        lambda f: f.with_columns(volume=pl.lit(float("inf"))),
        lambda f: f.with_columns(dividend=pl.lit(float("nan"))),
    ],
    ids=[
        "missing-column",
        "bad-uuid",
        "nonpositive-price",
        "low-above-high",
        "high-below-close",
        "negative-volume",
        "negative-dividend",
        "null-price",
        "duplicate-key",
        "nan-price",
        "inf-volume",
        "nan-dividend",
    ],
)
def test_invalid_bars_are_rejected(tmp_path: Path, mutate: object) -> None:
    frame = _bars(uuid4(), date(2020, 1, 1), [10.0, 11.0, 12.0])
    assert callable(mutate)
    with pytest.raises(BarStoreError):
        write_bars(mutate(frame), tmp_path)


# --- ADV --------------------------------------------------------------------


def test_adv_is_trailing_20_day_dollar_volume_excluding_today(tmp_path: Path) -> None:
    """Entry is at or after the open, so today's volume is not yet known."""
    a = uuid4()
    volumes = [float(100 * (i + 1)) for i in range(20)] + [1e12]
    write_bars(
        _bars(a, date(2020, 1, 1), [2.0] * 21, volumes=volumes),
        tmp_path,
    )

    out = load_bars([a], date(2020, 1, 1), date(2020, 1, 21), tmp_path)

    adv = out["adv_20d_usd"].to_list()
    assert adv[:20] == [None] * 20  # fewer than 20 prior bars: no partial mean
    assert adv[20] == pytest.approx(2.0 * sum(volumes[:20]) / 20)


def test_adv_uses_history_before_the_requested_window(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [1.0] * 25), tmp_path)

    out = load_bars([a], date(2020, 1, 25), date(2020, 1, 25), tmp_path)

    assert out["adv_20d_usd"].to_list() == [pytest.approx(1_000.0)]


# --- returns ----------------------------------------------------------------


def test_total_return_includes_dividend(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(
        _bars(a, date(2020, 1, 1), [100.0, 110.0, 99.0], dividends=[0.0, 0.0, 1.0]),
        tmp_path,
    )

    out = returns_panel(
        [a], date(2020, 1, 1), date(2020, 1, 3), tmp_path, _master(_live(a)), SHUMWAY
    )

    # First bar of history has no prior close, so no return.
    assert out["trade_date"].to_list() == [date(2020, 1, 2), date(2020, 1, 3)]
    assert out["ret"].to_list() == [
        pytest.approx(0.10),
        pytest.approx((99.0 + 1.0) / 110.0 - 1),
    ]
    assert out["is_delisting_day"].to_list() == [False, False]


def test_first_return_in_window_uses_prior_close(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [100.0, 100.0, 50.0]), tmp_path)

    out = returns_panel(
        [a], date(2020, 1, 3), date(2020, 1, 3), tmp_path, _master(_live(a)), SHUMWAY
    )

    assert out["ret"].to_list() == [pytest.approx(-0.5)]


def _delisted(
    security_id: UUID, delist_date: date, delist_return: float | None
) -> Security:
    return Security(
        security_id=security_id,
        cusip=None,
        first_trade_date=date(2019, 7, 1),
        delist_date=delist_date,
        delist_reason="performance",
        delist_exchange="nasdaq",
        delist_return=delist_return,
    )


def test_delisting_return_compounds_into_final_trading_day(tmp_path: Path) -> None:
    """`SPEC.md` 5.2.1: the CAR includes it; no rows after (position closed)."""
    a = uuid4()
    write_bars(_bars(a, date(2019, 8, 12), [10.0, 10.0, 8.0, 8.0]), tmp_path)
    master = _master(_delisted(a, date(2019, 8, 15), None))

    out = returns_panel(
        [a], date(2019, 8, 1), date(2019, 12, 31), tmp_path, master, SHUMWAY
    )

    assert out["trade_date"].to_list()[-1] == date(2019, 8, 15)
    assert out["is_delisting_day"].to_list() == [False, False, True]
    assert out["ret"].to_list()[-1] == pytest.approx((1 + 0.0) * (1 - 0.55) - 1)
    assert out["ret"].to_list()[-2] == pytest.approx(-0.2)


def test_delisting_after_last_bar_lands_on_last_bar(tmp_path: Path) -> None:
    """Vendor bars often stop before the formal delisting date.

    Another security's bar after `delist_date` shows the store covers it, so
    the early stop is a delisting and not the end of a partial load.
    """
    a = uuid4()
    write_bars(_bars(a, date(2019, 8, 12), [10.0, 12.0]), tmp_path)
    write_bars(_bars(uuid4(), date(2019, 10, 1), [50.0]), tmp_path)
    master = _master(_delisted(a, date(2019, 9, 30), -0.4))

    out = returns_panel(
        [a], date(2019, 8, 1), date(2019, 12, 31), tmp_path, master, SHUMWAY
    )

    assert out["is_delisting_day"].to_list() == [True]
    assert out["ret"].to_list() == [pytest.approx(1.2 * 0.6 - 1)]


def test_delisting_outside_window_is_not_applied(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2019, 8, 12), [10.0, 11.0, 12.0, 13.0]), tmp_path)
    master = _master(_delisted(a, date(2019, 8, 15), None))

    out = returns_panel(
        [a], date(2019, 8, 12), date(2019, 8, 14), tmp_path, master, SHUMWAY
    )

    assert out["is_delisting_day"].to_list() == [False, False]


def test_bars_after_delisting_date_are_a_data_error(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2019, 8, 12), [10.0] * 6), tmp_path)
    master = _master(_delisted(a, date(2019, 8, 15), None))

    with pytest.raises(BarStoreError, match="after its delisting"):
        returns_panel(
            [a], date(2019, 8, 1), date(2019, 12, 31), tmp_path, master, SHUMWAY
        )


# --- M1 acceptance, on synthetic data ----------------------------------------


def test_m1_acceptance_delisted_2019_security_resolves_and_has_bars(
    tmp_path: Path,
) -> None:
    """`SPEC.md` 10, M1. The real-vendor version runs once a vendor is chosen."""
    gone = _delisted(uuid4(), date(2019, 8, 15), None)
    master = SecurityMaster(
        securities=[gone],
        tickers=[
            SecurityTicker(
                security_ticker_id=uuid4(),
                security_id=gone.security_id,
                ticker="GONE",
                valid_from=date(2019, 7, 1),
                valid_to=date(2019, 8, 16),
            )
        ],
    )
    write_bars(_bars(gone.security_id, date(2019, 7, 1), [5.0] * 46), tmp_path)

    sid = master.resolve_ticker("GONE", date(2019, 8, 1))
    assert sid == gone.security_id
    bars = load_bars([sid], date(2019, 1, 1), date(2019, 12, 31), tmp_path)
    assert bars["trade_date"].max() == date(2019, 8, 15)
    rets = returns_panel(
        [sid], date(2019, 1, 1), date(2019, 12, 31), tmp_path, master, SHUMWAY
    )
    assert rets.filter(pl.col("is_delisting_day"))["ret"].to_list() == [
        pytest.approx(-0.55)
    ]
