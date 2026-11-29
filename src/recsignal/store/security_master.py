"""Security master -- identity, ticker history, delistings.

`SPEC.md` 5.1: `security_id` is permanent and holds identity only. Ticker
history lives in `security_ticker` and is resolved as-of a date. This is what
makes a 2019 "FB" recommendation resolve to the same entity as 2023 "META"
bars, and what stops a reused ticker attaching another company's returns to an
event -- a failure that does not raise, it quietly corrupts every CAR.

The master is an immutable in-memory value built from rows, not a handle onto a
database: resolution is a pure function of the rows it was built from, so it
carries no hidden state (`CLAUDE.md`, "Before writing a new module"). Loading
the rows from Postgres or a vendor is a separate step at the boundary.

Integrity is checked once, at construction. An ambiguous ticker history is
exactly the reused-ticker failure above, so it raises rather than resolving to
whichever row happens to come first.

Splits are carried in the bar store (split-adjusted bars, `store/bars.py`), not
here.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from itertools import pairwise
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from recsignal.config import DelistingConfig

DelistReason = Literal["performance", "merger", "liquidation", "other"]
"""Why a security left the universe -- decides the `SPEC.md` 5.2.1 rule.

Only `performance` has a Shumway substitute. `merger` and `liquidation` take the
actual distribution value. `other` covers anything a vendor code does not map
onto those three; it gets no substitute either.
"""

Exchange = Literal["nyse", "amex", "nasdaq", "other"]
"""A listing exchange: of a `SecurityExchange` window, or at delisting.

Shumway's delisting constants exist for the first three.
"""


class SecurityMasterError(ValueError):
    """The rows handed to `SecurityMaster` are inconsistent."""


class UnresolvableDelistingReturnError(ValueError):
    """A delisted security has no vendor return and no defensible substitute.

    Raised rather than defaulting to zero: a silent zero on a failed company is
    the survivorship bias `SPEC.md` 5.2.1 exists to prevent.
    """


class Security(BaseModel):
    """Permanent identity plus delisting outcome -- `SPEC.md` 5.1, 5.2.1."""

    model_config = ConfigDict(frozen=True)

    security_id: UUID
    cusip: str | None
    first_trade_date: date | None
    delist_date: date | None
    delist_reason: DelistReason | None
    delist_exchange: Exchange | None
    # A delisting return is a realised total return: finite, and no worse than
    # losing the whole position. NaN here would turn every CAR it touches NaN.
    delist_return: Annotated[float, Field(ge=-1.0, allow_inf_nan=False)] | None

    @model_validator(mode="after")
    def _delisting_fields_consistent(self) -> Self:
        if self.delist_date is None:
            stray = [
                name
                for name in ("delist_reason", "delist_exchange", "delist_return")
                if getattr(self, name) is not None
            ]
            if stray:
                msg = f"{', '.join(stray)} set without delist_date"
                raise ValueError(msg)
        elif self.delist_reason is None or self.delist_exchange is None:
            msg = "a delisted security needs delist_reason and delist_exchange"
            raise ValueError(msg)
        return self


class SecurityTicker(BaseModel):
    """A ticker window, half-open: `valid_from` inclusive, `valid_to` exclusive.

    `valid_to` is null while current. Half-open matches the DDL's
    `valid_to > valid_from` and lets a rename hand over on one date with no gap
    and no overlap.
    """

    model_config = ConfigDict(frozen=True)

    security_ticker_id: UUID
    security_id: UUID
    ticker: str
    valid_from: date
    valid_to: date | None

    @model_validator(mode="after")
    def _window_non_empty(self) -> Self:
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            msg = f"ticker window for {self.ticker!r} is empty or inverted"
            raise ValueError(msg)
        return self

    def contains(self, as_of: date) -> bool:
        """Whether `as_of` falls inside this window."""
        return self.valid_from <= as_of and (
            self.valid_to is None or as_of < self.valid_to
        )


class SecurityExchange(BaseModel):
    """One listing window on `security_exchange` -- `SPEC.md` 5.1.

    Half-open like `SecurityTicker`: `[valid_from, valid_to)`, so a transfer
    from NASDAQ to NYSE hands over on one date with no gap and no overlap.
    NYSE breakpoints (3.1) read this as of the formation date; `delist_exchange`
    on `Security` stays for the Shumway substitute (5.2.1).
    """

    model_config = ConfigDict(frozen=True)

    security_exchange_id: UUID
    security_id: UUID
    exchange: Exchange
    valid_from: date
    valid_to: date | None

    @model_validator(mode="after")
    def _window_non_empty(self) -> Self:
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            msg = f"exchange window for {self.security_id} is empty or inverted"
            raise ValueError(msg)
        return self

    def contains(self, as_of: date) -> bool:
        """Whether `as_of` falls inside this window."""
        return self.valid_from <= as_of and (
            self.valid_to is None or as_of < self.valid_to
        )


def _check_disjoint[W: (SecurityTicker, SecurityExchange)](
    windows: Sequence[W], what: str
) -> None:
    """Raise if any two windows, sorted by `valid_from`, overlap."""
    for prev, nxt in pairwise(windows):
        if prev.valid_to is None or prev.valid_to > nxt.valid_from:
            msg = (
                f"overlapping windows for {what}: "
                f"{_label(prev)} {prev.valid_from}..{prev.valid_to} and "
                f"{_label(nxt)} {nxt.valid_from}..{nxt.valid_to}"
            )
            raise SecurityMasterError(msg)


def _label(window: SecurityTicker | SecurityExchange) -> str:
    return window.ticker if isinstance(window, SecurityTicker) else window.exchange


class SecurityMaster:
    """Immutable as-of view over `security`, `security_ticker` and
    `security_exchange` rows."""

    def __init__(
        self,
        securities: Iterable[Security],
        tickers: Iterable[SecurityTicker],
        exchanges: Iterable[SecurityExchange] = (),
    ) -> None:
        by_id: dict[UUID, Security] = {}
        for sec in securities:
            if sec.security_id in by_id:
                msg = f"duplicate security_id {sec.security_id}"
                raise SecurityMasterError(msg)
            by_id[sec.security_id] = sec

        by_ticker: defaultdict[str, list[SecurityTicker]] = defaultdict(list)
        by_security: defaultdict[UUID, list[SecurityTicker]] = defaultdict(list)
        for row in tickers:
            if row.security_id not in by_id:
                msg = f"ticker {row.ticker!r} references unknown {row.security_id}"
                raise SecurityMasterError(msg)
            by_ticker[row.ticker].append(row)
            by_security[row.security_id].append(row)

        for ticker, rows in by_ticker.items():
            rows.sort(key=lambda r: r.valid_from)
            _check_disjoint(rows, f"ticker {ticker!r}")
        for security_id, rows in by_security.items():
            rows.sort(key=lambda r: r.valid_from)
            _check_disjoint(rows, f"security {security_id}")

        listings: defaultdict[UUID, list[SecurityExchange]] = defaultdict(list)
        for listing in exchanges:
            if listing.security_id not in by_id:
                msg = f"exchange window references unknown {listing.security_id}"
                raise SecurityMasterError(msg)
            listings[listing.security_id].append(listing)
        for security_id, windows in listings.items():
            windows.sort(key=lambda r: r.valid_from)
            _check_disjoint(windows, f"exchange of {security_id}")
            _check_final_exchange(by_id[security_id], windows[-1])

        self._securities = by_id
        self._listings = {s: tuple(rows) for s, rows in listings.items()}
        self._listing_starts = {
            s: tuple(r.valid_from for r in rows) for s, rows in listings.items()
        }
        self._windows = {t: tuple(rows) for t, rows in by_ticker.items()}
        self._starts = {
            t: tuple(r.valid_from for r in rows) for t, rows in by_ticker.items()
        }

    def resolve_ticker(self, ticker: str, as_of: date) -> UUID | None:
        """Resolve a raw ticker to a permanent `security_id` as-of a date.

        Resolution is always as-of the event's effective date, never as-of now.
        `as_of` is an exchange-local trading date: converting `effective_ts_utc`
        to it is the caller's job. Matching is exact; normalising vendor
        spellings (`BRK.B` vs `BRK-B`) belongs in the parser.
        """
        windows = self._windows.get(ticker)
        if windows is None:
            return None
        # Windows are disjoint and sorted, so only the last one starting on or
        # before `as_of` can contain it.
        i = bisect_right(self._starts[ticker], as_of) - 1
        if i >= 0 and windows[i].contains(as_of):
            return windows[i].security_id
        return None

    def exchange_as_of(self, security_id: UUID, as_of: date) -> Exchange | None:
        """The listing exchange on `as_of`, or `None` outside every window.

        `None` also for a security with no exchange history at all.
        `characteristics_panel` refuses such a name rather than letting it
        silently drop out of the NYSE breakpoint set.
        """
        windows = self._listings.get(security_id)
        if windows is None:
            return None
        i = bisect_right(self._listing_starts[security_id], as_of) - 1
        if i >= 0 and windows[i].contains(as_of):
            return windows[i].exchange
        return None

    def rows(
        self,
    ) -> tuple[
        tuple[Security, ...], tuple[SecurityTicker, ...], tuple[SecurityExchange, ...]
    ]:
        """Every row the master was built from, for content hashing.

        Order is not meaningful; `store/snapshot.py` canonicalises it.
        """
        return (
            tuple(self._securities.values()),
            tuple(r for rows in self._windows.values() for r in rows),
            tuple(r for rows in self._listings.values() for r in rows),
        )

    def get_security(self, security_id: UUID) -> Security:
        """Fetch identity and delisting fields for one security.

        Raises `KeyError` for an unknown id: every `security_id` in the event
        store is a foreign key into this table, so a miss is a bug.
        """
        return self._securities[security_id]


def _check_final_exchange(security: Security, final: SecurityExchange) -> None:
    """A delisted security's last listing must be its `delist_exchange`, and
    must start no later than `delist_date`.

    5.2.1 picks the Shumway substitute by `delist_exchange`; if the history
    disagrees, one of the two vendor fields is wrong and the substitute with it.
    The final window may close before `delist_date` -- vendors often end the
    listing when trading stops -- and gaps between windows are allowed:
    `characteristics_panel` refuses a listed name with no window instead.
    """
    if security.delist_date is None:
        return
    if final.valid_from > security.delist_date:
        msg = (
            f"security {security.security_id} has a listing window starting "
            f"{final.valid_from}, after its delisting on {security.delist_date}"
        )
        raise SecurityMasterError(msg)
    if security.delist_exchange != final.exchange:
        msg = (
            f"security {security.security_id} has delist_exchange "
            f"{security.delist_exchange!r} but its last listing is "
            f"{final.exchange!r}"
        )
        raise SecurityMasterError(msg)


def delisting_return(security: Security, substitutes: DelistingConfig) -> float | None:
    """Final return for a delisted security -- `SPEC.md` 5.2.1.

    - Not delisted: `None`.
    - Vendor return present: the vendor return, whatever the reason.
    - Missing and performance-related on NYSE/AMEX/NASDAQ: the Shumway (1997) /
      Shumway & Warther (1999) substitute from `costs.yaml`, which is swept
      rather than fixed.
    - Missing otherwise: `UnresolvableDelistingReturnError`. Mergers and
      liquidations take the actual distribution value, which only the vendor
      has. Truncating or defaulting biases every long-horizon result upward.
    """
    if security.delist_date is None:
        return None
    if security.delist_return is not None:
        return security.delist_return
    if security.delist_reason == "performance":
        if security.delist_exchange in ("nyse", "amex"):
            return substitutes.nyse_amex
        if security.delist_exchange == "nasdaq":
            return substitutes.nasdaq
    msg = (
        f"security {security.security_id} delisted {security.delist_date} "
        f"({security.delist_reason}, {security.delist_exchange}) has no vendor "
        "delisting return and no substitute applies"
    )
    raise UnresolvableDelistingReturnError(msg)
