"""The 4-D sweep and its inference discipline -- `SPEC.md` sections 3, 3.7.

Cells are `(source, latency, horizon, liquidity_bucket)`. Latency `l` is
measured in seconds from `effective_ts_utc`, never from `publish_ts_utc`, so
`l = 0` means "acted as soon as it was physically possible" rather than "acted
before it was possible". Liquidity `q` is the ADV quintile as-of the effective
date -- quintiles rather than deciles, because per-cell `n` is the binding
constraint.

Three rules from 3.7, all enforced here:

1. Primary hypotheses are pre-registered, committed to git before any analysis
   run. Only their p-values are confirmatory; those runs set `is_primary`.
2. Everything else is reported as effect sizes with confidence intervals, never
   as significance claims.
3. FDR is controlled with Benjamini-Hochberg within each `hypothesis_family`,
   declared per run so the family cannot be redrawn after seeing results.
"""

from __future__ import annotations

import polars as pl
from pydantic import BaseModel

LIQUIDITY_BUCKETS = 5  # ADV quintiles


class SurfaceCell(BaseModel):
    """One cell of the surface, carrying its own inference status."""

    source_id: str
    latency_seconds: int
    horizon_days: int
    liquidity_quintile: int
    car: float
    net_alpha: float
    ic: float
    event_count: int
    is_primary: bool  # false => exploratory, no significance claim
    p_value: float | None
    q_value: float | None  # BH-adjusted, within hypothesis_family only
    confidence_interval: tuple[float, float]


def build_surface(
    events: pl.DataFrame,
    car: pl.DataFrame,
    costs: pl.DataFrame,
) -> pl.DataFrame:
    """Sweep the four axes and assemble the surface."""
    raise NotImplementedError


def net_alpha(car: pl.DataFrame, costs: pl.DataFrame) -> pl.DataFrame:
    """CAR net of spread, impact, borrow, and financing (3.4)."""
    raise NotImplementedError


def capacity(cell: SurfaceCell, sizes_usd: list[float]) -> float:
    """Notional at which `net_alpha` crosses zero (3.6).

    Same code path as `net_alpha`, one swept parameter.
    """
    raise NotImplementedError


def benjamini_hochberg(
    p_values: list[float],
    hypothesis_family: str,
    alpha: float = 0.05,
) -> list[float]:
    """FDR control within one declared family. Family is never inferred."""
    raise NotImplementedError


def equivalence_test(
    car_by_horizon: pl.DataFrame,
    bound_bps: float,
    confidence: float,
) -> bool:
    """TOST for the M3 control gate -- `SPEC.md` section 10.

    Failure-to-reject is not the test: at small `n` it passes trivially and
    would certify a broken pipeline.
    """
    raise NotImplementedError
