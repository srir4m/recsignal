"""Security master -- identity, ticker history, splits, delistings.

`SPEC.md` 5.1: `security_id` is permanent and holds identity only. Ticker
history lives in `security_ticker` and is resolved as-of a date. This is what
makes a 2019 "FB" recommendation resolve to the same entity as 2023 "META"
bars, and what stops a reused ticker attaching another company's returns to an
event -- a failure that does not raise, it quietly corrupts every CAR.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import BaseModel


class Security(BaseModel):
    """Permanent identity plus delisting outcome -- `SPEC.md` 5.1, 5.2.1."""

    security_id: UUID
    cusip: str | None
    first_trade_date: date | None
    delist_date: date | None
    delist_reason: str | None
    delist_return: float | None


class SecurityTicker(BaseModel):
    """A ticker window. `valid_to` is null while current."""

    security_ticker_id: UUID
    security_id: UUID
    ticker: str
    valid_from: date
    valid_to: date | None


def resolve_ticker(ticker: str, as_of: date) -> UUID | None:
    """Resolve a raw ticker to a permanent `security_id` as-of a date.

    Resolution is always as-of the event's effective date, never as-of now.
    """
    raise NotImplementedError


def get_security(security_id: UUID) -> Security:
    """Fetch identity and delisting fields for one security."""
    raise NotImplementedError


def delisting_return(
    security: Security,
    *,
    performance_related_nyse_amex: float,
    performance_related_nasdaq: float,
) -> float | None:
    """Final return for a delisted security -- `SPEC.md` 5.2.1.

    Vendor return where one exists; the Shumway (1997) / Shumway & Warther
    (1999) substitutes where it is missing and the delisting was
    performance-related; the actual distribution value for mergers and
    acquisitions. Truncating instead biases every long-horizon result upward.
    """
    raise NotImplementedError
