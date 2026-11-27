"""Abnormal returns in event time -- `SPEC.md` section 3.1.

    AR[i, t]  = r[j, t] - r[match(j), t]
    CAR[i, h] =   sum AR[i, t]  for t = 0 .. h        (h >= 0)
    CAR[i, h] = - sum AR[i, t]  for t = h+1 .. 0      (h < 0, leakage window)

The `h < 0` branch accumulates backwards from entry, so the decay fit over
`h` in `[-5, 130]` is defined across its whole range. Without it the leakage
check cannot be computed at all -- and per `SPEC.md` 13.5 that check is now the
only remaining detector for vendor timestamp corruption.
"""

from __future__ import annotations

import polars as pl

LEAKAGE_WINDOW_START = -5
MAX_HORIZON = 130


def abnormal_returns(
    event_returns: pl.DataFrame,
    match_returns: pl.DataFrame,
) -> pl.DataFrame:
    """AR per event per event-time day."""
    raise NotImplementedError


def cumulative_abnormal_returns(ar: pl.DataFrame, horizons: list[int]) -> pl.DataFrame:
    """CAR at each horizon, forwards for `h >= 0` and backwards for `h < 0`."""
    raise NotImplementedError


def buy_and_hold_abnormal_returns(
    event_returns: pl.DataFrame,
    match_returns: pl.DataFrame,
    horizons: list[int],
) -> pl.DataFrame:
    """BHAR -- compounded rather than summed, for the long-horizon cells."""
    raise NotImplementedError
