"""API application factory and route signatures -- `SPEC.md` section 10, M5.

The explorer renders a decay curve with CI bands for any cell of the surface,
reading only from a run recorded in the registry. Exploratory cells arrive
labelled as such; the API does not hand out a significance claim the surface
did not make (section 3.7).
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from fastapi import FastAPI

from recsignal.metric.surface import SurfaceCell
from recsignal.registry import ExperimentRun
from recsignal.study.decay import DecayFit


def create_app() -> FastAPI:
    """Build the FastAPI application."""
    raise NotImplementedError


def list_runs() -> Sequence[ExperimentRun]:
    """GET /runs -- registry contents, including primary/exploratory counts."""
    raise NotImplementedError


def get_surface(run_id: UUID) -> Sequence[SurfaceCell]:
    """GET /runs/{run_id}/surface -- the 4-D surface for one recorded run."""
    raise NotImplementedError


def get_decay_curve(
    run_id: UUID,
    source_id: str,
    latency_seconds: int,
    liquidity_quintile: int,
) -> DecayFit:
    """GET /runs/{run_id}/decay -- one cell's curve, with CI bands."""
    raise NotImplementedError
