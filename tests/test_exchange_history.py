"""Listing-exchange history -- `SPEC.md` 3.1 (NYSE breakpoints), 5.1, 5.2.1.

NYSE breakpoints need each security's exchange as of the formation date, not
its exchange at delisting: a NASDAQ name that moved to NYSE counts toward NYSE
breakpoints only after the move.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from recsignal.store.bars import BarStoreError, characteristics_panel, write_bars
from recsignal.store.security_master import (
    Exchange,
    Security,
    SecurityExchange,
    SecurityMaster,
    SecurityMasterError,
)
from tests.test_bars import _bars, _delisted, _live
from tests.test_characteristics import _fundamentals, _shares

MOVE = date(2020, 6, 1)


def _window(
    security_id: UUID, exchange: Exchange, start: date, end: date | None
) -> SecurityExchange:
    return SecurityExchange(
        security_exchange_id=uuid4(),
        security_id=security_id,
        exchange=exchange,
        valid_from=start,
        valid_to=end,
    )


def _moved(security_id: UUID) -> list[SecurityExchange]:
    """NASDAQ from 2010, NYSE from `MOVE`."""
    return [
        _window(security_id, "nasdaq", date(2010, 1, 1), MOVE),
        _window(security_id, "nyse", MOVE, None),
    ]


def _master(
    securities: list[Security], exchanges: list[SecurityExchange]
) -> SecurityMaster:
    return SecurityMaster(securities=securities, tickers=[], exchanges=exchanges)


# --- resolution -------------------------------------------------------------


def test_exchange_resolves_as_of_with_a_half_open_handover() -> None:
    a = uuid4()
    master = _master([_live(a)], _moved(a))

    assert master.exchange_as_of(a, MOVE - timedelta(days=1)) == "nasdaq"
    assert master.exchange_as_of(a, MOVE) == "nyse"
    assert master.exchange_as_of(a, date(2026, 1, 1)) == "nyse"


def test_exchange_is_none_outside_every_window() -> None:
    a, b = uuid4(), uuid4()
    master = _master([_live(a), _live(b)], _moved(a))

    assert master.exchange_as_of(a, date(2009, 12, 31)) is None
    assert master.exchange_as_of(b, MOVE) is None


def test_exchange_is_none_after_the_last_window_closes() -> None:
    a = uuid4()
    rows = [_window(a, "amex", date(2010, 1, 1), date(2015, 1, 1))]
    master = _master([_live(a)], rows)

    assert master.exchange_as_of(a, date(2014, 12, 31)) == "amex"
    assert master.exchange_as_of(a, date(2015, 1, 1)) is None


def test_exchange_history_is_optional() -> None:
    """Masters built before exchange history existed still construct."""
    a = uuid4()
    master = SecurityMaster(securities=[_live(a)], tickers=[])

    assert master.exchange_as_of(a, MOVE) is None


# --- integrity --------------------------------------------------------------


def test_overlapping_exchange_windows_are_rejected() -> None:
    a = uuid4()
    rows = [
        _window(a, "nasdaq", date(2010, 1, 1), date(2020, 7, 1)),
        _window(a, "nyse", MOVE, None),
    ]

    with pytest.raises(SecurityMasterError, match="overlapping"):
        _master([_live(a)], rows)


def test_exchange_window_for_unknown_security_is_rejected() -> None:
    with pytest.raises(SecurityMasterError, match="unknown"):
        _master([], [_window(uuid4(), "nyse", MOVE, None)])


def test_empty_exchange_window_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _window(uuid4(), "nyse", MOVE, MOVE)


def test_delist_exchange_must_match_the_final_window() -> None:
    """5.2.1 picks the Shumway substitute by `delist_exchange`; the history
    must agree with it or one of them is wrong."""
    a = uuid4()
    delisted = _delisted(a, date(2021, 3, 1), None)  # delist_exchange="nasdaq"

    with pytest.raises(SecurityMasterError, match="delist_exchange"):
        _master([delisted], _moved(a))


def test_matching_delist_exchange_is_accepted() -> None:
    a = uuid4()
    windows = [_window(a, "nasdaq", date(2010, 1, 1), None)]

    master = _master([_delisted(a, date(2021, 3, 1), None)], windows)

    assert master.exchange_as_of(a, date(2021, 2, 26)) == "nasdaq"


# --- the panel --------------------------------------------------------------


def test_panel_reports_the_exchange_on_the_formation_date(tmp_path: Path) -> None:
    """`SPEC.md` 5.1: NYSE breakpoints use the exchange as of the formation date.

    A transfer is announced before it takes effect, so a move effective on
    `as_of` is known at the open: the name already counts as NYSE.
    """
    a = uuid4()
    write_bars(_bars(a, MOVE - timedelta(days=3), [10.0] * 3), tmp_path)
    master = _master([_live(a)], _moved(a))

    panel = characteristics_panel(MOVE, tmp_path, master, _fundamentals(), _shares())

    assert panel["exchange"].to_list() == ["nyse"]


def test_stale_last_bar_does_not_freeze_the_exchange(tmp_path: Path) -> None:
    """Thinly traded: last bar weeks before as_of, and the move in between."""
    a = uuid4()
    write_bars(_bars(a, MOVE - timedelta(days=30), [10.0] * 3), tmp_path)
    master = _master([_live(a)], _moved(a))

    panel = characteristics_panel(
        MOVE + timedelta(days=1), tmp_path, master, _fundamentals(), _shares()
    )

    assert panel["exchange"].to_list() == ["nyse"]


def test_panel_refuses_a_listed_name_with_no_exchange(tmp_path: Path) -> None:
    """A loader that forgot exchange rows must fail, not hand matching an
    empty NYSE set."""
    a, b = uuid4(), uuid4()
    for sid in (a, b):
        write_bars(_bars(sid, MOVE - timedelta(days=3), [10.0] * 3), tmp_path)
    master = _master([_live(a), _live(b)], _moved(a))

    with pytest.raises(BarStoreError, match="exchange"):
        characteristics_panel(MOVE, tmp_path, master, _fundamentals(), _shares())


def test_final_window_starting_after_the_delisting_is_rejected() -> None:
    a = uuid4()
    rows = [_window(a, "nasdaq", date(2021, 6, 1), None)]

    with pytest.raises(SecurityMasterError, match="after"):
        _master([_delisted(a, date(2021, 3, 1), None)], rows)


def test_final_window_may_close_before_the_formal_delisting() -> None:
    """Vendors often end the listing when trading stops, before the formal
    date; the panel, not the master, catches bars with no listing."""
    a = uuid4()
    rows = [_window(a, "nasdaq", date(2010, 1, 1), date(2021, 2, 1))]

    master = _master([_delisted(a, date(2021, 3, 1), None)], rows)

    assert master.exchange_as_of(a, date(2021, 1, 29)) == "nasdaq"
