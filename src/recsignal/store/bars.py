"""Market data store -- Parquet on disk, queried through DuckDB.

Partitioned by year/month. Bars are point-in-time and split-adjusted; the
universe includes delisted securities, which is what the survivorship check at
M1 verifies (`SPEC.md` section 11).

Polars for the event-study transforms, DuckDB for the heavy bar joins. Not
pandas (`CLAUDE.md`).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from uuid import UUID

import numpy as np
import numpy.typing as npt
import polars as pl
from pydantic import BaseModel


class BarSchema(BaseModel):
    """Column contract for the daily bar Parquet dataset."""

    security_id: UUID
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    adv_20d: float


def write_bars(frame: pl.DataFrame, root: Path) -> None:
    """Write bars to the year/month-partitioned Parquet dataset."""
    raise NotImplementedError


def load_bars(
    security_ids: Sequence[UUID],
    start: date,
    end: date,
    root: Path,
) -> pl.DataFrame:
    """Load daily bars for a set of securities over a date range."""
    raise NotImplementedError


def returns_panel(
    security_ids: Sequence[UUID],
    start: date,
    end: date,
    root: Path,
) -> pl.DataFrame:
    """Daily total returns, delisting return applied on the delisting date.

    After that date the position is closed and contributes zero to subsequent
    `t`, uniformly across every source and cell (`SPEC.md` 5.2.1).
    """
    raise NotImplementedError


def characteristics_panel(as_of: date, root: Path) -> pl.DataFrame:
    """Point-in-time panel: size, book-to-market, momentum, dollar volume.

    Book value is lagged six months from fiscal period end, so the panel holds
    only what was public at the time. Never join on current fundamentals
    (`SPEC.md` sections 3.1, 11).
    """
    raise NotImplementedError


def to_arrays(frame: pl.DataFrame) -> npt.NDArray[np.float64]:
    """Materialise a frame as the raw arrays the simulator takes.

    The simulator does no I/O; the boundary is crossed here, not there
    (`SPEC.md` section 7).
    """
    raise NotImplementedError
