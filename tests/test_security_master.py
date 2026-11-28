"""Security master -- `SPEC.md` 5.1, 5.2.1, and the M1 identity half of section 10.

Fixtures are synthetic. The real-vendor M1 acceptance test (a 2019 delisting
resolving *and* returning bars through its final trading day) needs the bar store
and a vendor; the identity half of it is pinned here.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from recsignal.config import DelistingConfig
from recsignal.store.security_master import (
    Security,
    SecurityMaster,
    SecurityMasterError,
    SecurityTicker,
    UnresolvableDelistingReturnError,
    delisting_return,
)

SHUMWAY = DelistingConfig(nyse_amex=-0.30, nasdaq=-0.55)


def _security(
    security_id: UUID | None = None,
    *,
    delist_date: date | None = None,
    delist_reason: str | None = None,
    delist_exchange: str | None = None,
    delist_return: float | None = None,
) -> Security:
    return Security.model_validate(
        {
            "security_id": security_id or uuid4(),
            "cusip": None,
            "first_trade_date": date(2010, 1, 4),
            "delist_date": delist_date,
            "delist_reason": delist_reason,
            "delist_exchange": delist_exchange,
            "delist_return": delist_return,
        }
    )


def _ticker(
    security_id: UUID, ticker: str, valid_from: date, valid_to: date | None
) -> SecurityTicker:
    return SecurityTicker(
        security_ticker_id=uuid4(),
        security_id=security_id,
        ticker=ticker,
        valid_from=valid_from,
        valid_to=valid_to,
    )


# --- resolve_ticker ---------------------------------------------------------


def test_renamed_ticker_resolves_to_one_permanent_id() -> None:
    """2019 "FB" and 2023 "META" are the same entity (`SPEC.md` 5.1)."""
    meta = _security()
    master = SecurityMaster(
        securities=[meta],
        tickers=[
            _ticker(meta.security_id, "FB", date(2012, 5, 18), date(2022, 6, 9)),
            _ticker(meta.security_id, "META", date(2022, 6, 9), None),
        ],
    )

    assert master.resolve_ticker("FB", date(2019, 3, 1)) == meta.security_id
    assert master.resolve_ticker("META", date(2023, 3, 1)) == meta.security_id
    assert master.resolve_ticker("META", date(2019, 3, 1)) is None
    assert master.resolve_ticker("FB", date(2023, 3, 1)) is None


def test_reused_ticker_resolves_to_whoever_held_it_on_the_date() -> None:
    """A reused ticker must not attach another company's returns (`SPEC.md` 11)."""
    old, new = _security(), _security()
    master = SecurityMaster(
        securities=[old, new],
        tickers=[
            _ticker(old.security_id, "XYZ", date(2010, 1, 4), date(2019, 6, 1)),
            _ticker(new.security_id, "XYZ", date(2021, 2, 1), None),
        ],
    )

    assert master.resolve_ticker("XYZ", date(2018, 1, 2)) == old.security_id
    assert master.resolve_ticker("XYZ", date(2020, 1, 2)) is None
    assert master.resolve_ticker("XYZ", date(2022, 1, 3)) == new.security_id


def test_window_is_half_open() -> None:
    """`valid_from` inclusive, `valid_to` exclusive (DDL: `valid_to > valid_from`)."""
    sec = _security()
    master = SecurityMaster(
        securities=[sec],
        tickers=[_ticker(sec.security_id, "ABC", date(2015, 1, 2), date(2016, 1, 4))],
    )

    assert master.resolve_ticker("ABC", date(2015, 1, 1)) is None
    assert master.resolve_ticker("ABC", date(2015, 1, 2)) == sec.security_id
    assert master.resolve_ticker("ABC", date(2016, 1, 3)) == sec.security_id
    assert master.resolve_ticker("ABC", date(2016, 1, 4)) is None


def test_delisted_2019_security_resolves_before_and_not_after() -> None:
    """Identity half of the M1 acceptance test (`SPEC.md` 10)."""
    gone = _security(
        delist_date=date(2019, 8, 15),
        delist_reason="performance",
        delist_exchange="nasdaq",
        delist_return=None,
    )
    master = SecurityMaster(
        securities=[gone],
        tickers=[
            _ticker(gone.security_id, "GONE", date(2012, 1, 3), date(2019, 8, 16))
        ],
    )

    assert master.resolve_ticker("GONE", date(2019, 8, 15)) == gone.security_id
    assert master.resolve_ticker("GONE", date(2019, 8, 16)) is None
    assert master.get_security(gone.security_id).delist_date == date(2019, 8, 15)


def test_unknown_ticker_is_none() -> None:
    master = SecurityMaster(securities=[], tickers=[])
    assert master.resolve_ticker("NOPE", date(2020, 1, 2)) is None


@given(
    cuts=st.lists(
        st.integers(min_value=1, max_value=400), min_size=1, max_size=8, unique=True
    ),
    probe=st.integers(min_value=-50, max_value=4000),
)
def test_resolution_matches_brute_force(cuts: list[int], probe: int) -> None:
    """One ticker passed between successive holders; any date maps to its window."""
    start = date(2000, 1, 3)
    edges = [0]
    for c in sorted(cuts):
        edges.append(edges[-1] + c)
    holders = [_security() for _ in range(len(edges) - 1)]
    windows = [
        (start + timedelta(edges[i]), start + timedelta(edges[i + 1]))
        for i in range(len(holders))
    ]
    master = SecurityMaster(
        securities=holders,
        tickers=[
            _ticker(h.security_id, "T", lo, hi)
            for h, (lo, hi) in zip(holders, windows, strict=True)
        ],
    )
    as_of = start + timedelta(probe)

    expected = next(
        (
            h.security_id
            for h, (lo, hi) in zip(holders, windows, strict=True)
            if lo <= as_of < hi
        ),
        None,
    )
    assert master.resolve_ticker("T", as_of) == expected


# --- integrity checks at construction ---------------------------------------


def test_overlapping_windows_for_one_ticker_are_rejected() -> None:
    """Two holders on one date makes resolution ambiguous: fail loudly."""
    a, b = _security(), _security()
    with pytest.raises(SecurityMasterError, match="XYZ"):
        SecurityMaster(
            securities=[a, b],
            tickers=[
                _ticker(a.security_id, "XYZ", date(2010, 1, 4), date(2019, 6, 1)),
                _ticker(b.security_id, "XYZ", date(2019, 5, 1), None),
            ],
        )


def test_open_window_overlapping_a_later_one_is_rejected() -> None:
    a, b = _security(), _security()
    with pytest.raises(SecurityMasterError):
        SecurityMaster(
            securities=[a, b],
            tickers=[
                _ticker(a.security_id, "XYZ", date(2010, 1, 4), None),
                _ticker(b.security_id, "XYZ", date(2021, 2, 1), None),
            ],
        )


def test_one_security_with_two_concurrent_tickers_is_rejected() -> None:
    a = _security()
    with pytest.raises(SecurityMasterError):
        SecurityMaster(
            securities=[a],
            tickers=[
                _ticker(a.security_id, "AAA", date(2010, 1, 4), None),
                _ticker(a.security_id, "BBB", date(2015, 1, 2), None),
            ],
        )


def test_ticker_for_unknown_security_is_rejected() -> None:
    with pytest.raises(SecurityMasterError):
        SecurityMaster(
            securities=[],
            tickers=[_ticker(uuid4(), "ORPH", date(2010, 1, 4), None)],
        )


def test_duplicate_security_id_is_rejected() -> None:
    sid = uuid4()
    with pytest.raises(SecurityMasterError):
        SecurityMaster(securities=[_security(sid), _security(sid)], tickers=[])


def test_empty_or_inverted_ticker_window_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _ticker(uuid4(), "ABC", date(2015, 1, 2), date(2015, 1, 2))


def test_get_security_unknown_id_raises() -> None:
    with pytest.raises(KeyError):
        SecurityMaster(securities=[], tickers=[]).get_security(uuid4())


# --- Security delisting-field consistency -----------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"delist_reason": "performance"},
        {"delist_exchange": "nasdaq"},
        {"delist_return": -0.2},
    ],
)
def test_delist_fields_without_delist_date_are_rejected(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _security(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("missing", ["delist_reason", "delist_exchange"])
def test_delisted_security_needs_reason_and_exchange(missing: str) -> None:
    fields: dict[str, object] = {
        "delist_date": date(2019, 8, 15),
        "delist_reason": "performance",
        "delist_exchange": "nasdaq",
    }
    fields[missing] = None
    with pytest.raises(ValidationError):
        _security(**fields)  # type: ignore[arg-type]


# --- delisting_return -------------------------------------------------------


def _delisted(reason: str, exchange: str, ret: float | None) -> Security:
    return _security(
        delist_date=date(2019, 8, 15),
        delist_reason=reason,
        delist_exchange=exchange,
        delist_return=ret,
    )


def test_live_security_has_no_delisting_return() -> None:
    assert delisting_return(_security(), SHUMWAY) is None


@pytest.mark.parametrize("reason", ["performance", "merger", "liquidation", "other"])
def test_vendor_return_wins_when_present(reason: str) -> None:
    assert delisting_return(_delisted(reason, "nasdaq", -0.12), SHUMWAY) == -0.12


@pytest.mark.parametrize(
    ("exchange", "expected"),
    [("nyse", -0.30), ("amex", -0.30), ("nasdaq", -0.55)],
)
def test_missing_performance_return_takes_shumway_substitute(
    exchange: str, expected: float
) -> None:
    assert (
        delisting_return(_delisted("performance", exchange, None), SHUMWAY) == expected
    )


def test_substitute_comes_from_config_not_constants() -> None:
    """Contested constants are swept, so they must flow from `costs.yaml`."""
    swept = DelistingConfig(nyse_amex=-0.10, nasdaq=-0.90)
    assert delisting_return(_delisted("performance", "nasdaq", None), swept) == -0.90


@pytest.mark.parametrize("reason", ["merger", "liquidation", "other"])
def test_missing_distribution_value_fails_loudly(reason: str) -> None:
    """No substitute exists outside performance delistings; never default to 0."""
    with pytest.raises(UnresolvableDelistingReturnError):
        delisting_return(_delisted(reason, "nyse", None), SHUMWAY)


def test_missing_performance_return_off_nyse_amex_nasdaq_fails_loudly() -> None:
    """Shumway's constants are for those exchanges only."""
    with pytest.raises(UnresolvableDelistingReturnError):
        delisting_return(_delisted("performance", "other", None), SHUMWAY)
