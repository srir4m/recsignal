"""Decay curve fitting -- `SPEC.md` section 3.3.

Fit `CAR(h)` over `h` in `[-5, 130]` trading days and report `h_peak`, the
half-life `tau` from peak, and `h_zero`.

Nonzero CAR before the event means either information leaked or the timestamps
are wrong. Assume timestamps until proven otherwise.
"""

from __future__ import annotations

import polars as pl
from pydantic import BaseModel


class DecayFit(BaseModel):
    """Fitted decay parameters for one surface cell."""

    h_peak: int
    tau: float
    h_zero: int | None
    leakage_car: float  # CAR over h < 0; nonzero is a red flag, not a result


def fit_decay(car_by_horizon: pl.DataFrame) -> DecayFit:
    """Fit the decay curve and locate peak, half-life, and zero crossing."""
    raise NotImplementedError


def leakage_check(car_by_horizon: pl.DataFrame) -> float:
    """Pre-event CAR. The detector for the failure modes in 11 and 13.5."""
    raise NotImplementedError
