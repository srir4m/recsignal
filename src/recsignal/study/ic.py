"""Information coefficient -- `SPEC.md` section 3.2.

    IC(s, l, h, q) = spearman(signal_rank, CAR[., h])

Cross-sectional rank correlation within each event cohort, then averaged across
cohorts. The standard error is across cohorts, not across events: events inside
a cohort are correlated, so an event-level SE overstates precision.

Cohorts with fewer than five events are excluded and the excluded count is
reported alongside the IC -- dropping them silently would be a selection
effect.

`signal_rank` is the within-source rank of `conviction` where the source
supplies one, otherwise the direction sign (buy/add = +1, hold = 0,
trim/sell = -1). The first pass uses direction only. Every result records which
of the two was used: an IC over a three-level rank is not the same quantity as
an IC over a continuous one, and the two must not be averaged together.
"""

from __future__ import annotations

from typing import Literal

import polars as pl
from pydantic import BaseModel

MIN_COHORT_EVENTS = 5
SignalKind = Literal["conviction_rank", "direction_sign"]


class ICResult(BaseModel):
    """IC for one cell, with the provenance that makes it comparable."""

    ic: float
    standard_error: float  # across cohorts, never across events
    cohort_count: int
    excluded_cohort_count: int
    signal_kind: SignalKind


def signal_rank(events: pl.DataFrame, kind: SignalKind) -> pl.DataFrame:
    """Within-source rank, or the direction sign. Never cross-source."""
    raise NotImplementedError


def cohort_ic(events: pl.DataFrame, car: pl.DataFrame, kind: SignalKind) -> ICResult:
    """Spearman IC per cohort, averaged, with the across-cohort SE."""
    raise NotImplementedError
