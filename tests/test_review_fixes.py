"""Regression tests for the M1 code review (`fix/m1-review`).

Each test reproduces one confirmed finding: it failed before the fix.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import polars as pl
import pytest
import yaml
from pydantic import ValidationError

from recsignal.config import CostConfig
from recsignal.store.bars import (
    BarStoreError,
    characteristics_panel,
    returns_panel,
    write_bars,
)
from recsignal.store.security_master import Security
from tests.test_bars import SHUMWAY, _bars, _delisted, _live, _master
from tests.test_characteristics import _fundamentals, _shares

REPO = Path(__file__).resolve().parent.parent


def _days(start: date, n: int) -> pl.DataFrame:
    return _bars(uuid4(), start, [10.0] * n)


# --- delisting is dated only where the store covers it ----------------------


def test_partial_backfill_does_not_invent_a_delisting(tmp_path: Path) -> None:
    """Bars loaded through 2020; the security delists in 2023.

    The last stored bar is the end of the load, not the delisting: no
    delisting return may be compounded into it.
    """
    a = uuid4()
    write_bars(_bars(a, date(2020, 12, 29), [10.0, 10.0, 11.0]), tmp_path)
    master = _master(_delisted(a, date(2023, 5, 10), None))

    out = returns_panel(
        [a], date(2020, 1, 1), date(2020, 12, 31), tmp_path, master, SHUMWAY
    )

    assert out["is_delisting_day"].to_list() == [False, False]
    assert out["ret"].to_list()[-1] == pytest.approx(0.1)


def test_delisting_applies_once_the_store_covers_the_date(tmp_path: Path) -> None:
    """Same security, but another one's bars show the store reaches 2023."""
    a = uuid4()
    write_bars(_bars(a, date(2020, 12, 29), [10.0, 10.0, 11.0]), tmp_path)
    write_bars(_days(date(2023, 6, 1), 1), tmp_path)
    master = _master(_delisted(a, date(2023, 5, 10), None))

    out = returns_panel(
        [a], date(2020, 1, 1), date(2020, 12, 31), tmp_path, master, SHUMWAY
    )

    assert out["is_delisting_day"].to_list() == [False, True]
    assert out["ret"].to_list()[-1] == pytest.approx(1.1 * (1 - 0.55) - 1)


def test_duplicate_ids_do_not_duplicate_the_delisting_day(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2019, 8, 12), [10.0, 10.0, 8.0]), tmp_path)
    master = _master(_delisted(a, date(2019, 8, 14), -0.4))
    args = (date(2019, 8, 1), date(2019, 12, 31), tmp_path, master, SHUMWAY)

    twice = returns_panel([a, a], *args)

    assert twice.equals(returns_panel([a], *args))


def test_returns_panel_names_an_id_missing_from_the_master(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0, 11.0]), tmp_path)

    with pytest.raises(BarStoreError, match="security master"):
        returns_panel(
            [a], date(2020, 1, 1), date(2020, 1, 2), tmp_path, _master(), SHUMWAY
        )


# --- the panel's universe agrees with returns_panel -------------------------


def _stopped_early(tmp_path: Path, *, store_covers: bool) -> tuple[UUID, set[str]]:
    """Bars stop 2019-03-01; formal delisting 2019-09-30; panel at 2019-06-28."""
    a = uuid4()
    write_bars(_bars(a, date(2019, 2, 25), [10.0] * 5), tmp_path)
    if store_covers:
        write_bars(_days(date(2019, 10, 1), 1), tmp_path)
    master = _master(_delisted(a, date(2019, 9, 30), -0.4))
    panel = characteristics_panel(
        date(2019, 6, 28), tmp_path, master, _fundamentals(), _shares()
    )
    return a, set(panel["security_id"])


def test_panel_drops_a_name_closed_before_as_of(tmp_path: Path) -> None:
    """returns_panel closes it at its March bar, so matching must not use it."""
    a, universe = _stopped_early(tmp_path, store_covers=True)

    assert str(a) not in universe


def test_panel_keeps_a_name_whose_delisting_the_store_has_not_reached(
    tmp_path: Path,
) -> None:
    a, universe = _stopped_early(tmp_path, store_covers=False)

    assert str(a) in universe


# --- delisting returns are finite and at least -100% ------------------------


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.5])
def test_security_rejects_an_impossible_delisting_return(bad: float) -> None:
    with pytest.raises(ValidationError):
        Security(
            security_id=uuid4(),
            cusip=None,
            first_trade_date=None,
            delist_date=date(2019, 1, 2),
            delist_reason="performance",
            delist_exchange="nasdaq",
            delist_return=bad,
        )


def test_total_loss_is_a_valid_delisting_return() -> None:
    sec = _delisted(uuid4(), date(2019, 1, 2), -1.0)
    assert sec.delist_return == -1.0


# --- config files parse into their models -----------------------------------


def test_costs_yaml_validates_against_cost_config() -> None:
    raw = yaml.safe_load((REPO / "config" / "costs.yaml").read_text())

    cfg = CostConfig.model_validate(raw)

    assert cfg.delisting.nasdaq == pytest.approx(-0.55)


# --- value columns must already be numeric ----------------------------------


@pytest.mark.parametrize(
    "mutate",
    [
        lambda f: f.with_columns(volume=pl.col("volume").cast(pl.String)),
        lambda f: f.with_columns(dividend=pl.lit(value=False)),
    ],
    ids=["string-volume", "boolean-dividend"],
)
def test_bars_reject_non_numeric_value_columns(tmp_path: Path, mutate: object) -> None:
    assert callable(mutate)
    frame = mutate(_bars(uuid4(), date(2020, 1, 1), [10.0, 11.0]))

    with pytest.raises(BarStoreError, match="numeric"):
        write_bars(frame, tmp_path)


def test_fundamentals_reject_string_book_equity(tmp_path: Path) -> None:
    a = uuid4()
    write_bars(_bars(a, date(2020, 1, 1), [10.0]), tmp_path)
    funds = _fundamentals([(a, date(2019, 12, 31), None, 1.0)]).with_columns(
        book_equity=pl.col("book_equity").cast(pl.String)
    )

    with pytest.raises(BarStoreError, match="numeric"):
        characteristics_panel(
            date(2020, 1, 5), tmp_path, _master(_live(a)), funds, _shares()
        )


def test_an_all_null_filed_date_column_is_accepted(tmp_path: Path) -> None:
    """A frame built without an explicit schema types an all-None column Null."""
    a = uuid4()
    write_bars(_bars(a, date(2020, 7, 1), [10.0] * 3), tmp_path)
    funds = pl.DataFrame(
        {
            "security_id": [str(a)],
            "period_end": [date(2019, 12, 31)],
            "filed_date": [None],
            "book_equity": [500.0],
        }
    )
    assert funds.schema["filed_date"] == pl.Null

    panel = characteristics_panel(
        date(2020, 7, 1) + timedelta(days=3),
        tmp_path,
        _master(_live(a)),
        funds,
        _shares([(a, date(2020, 1, 1), 100.0)]),
    )

    assert panel["book_to_market"].to_list() == [pytest.approx(0.5)]
