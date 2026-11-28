"""Execution simulator -- `SPEC.md` section 7. INVARIANT: pure, no I/O.

Bars and quotes are passed in as arrays, never fetched. The signature below is
fixed by the spec and does not change when the spread source changes; what
changes is where `quotes` comes from (`config/costs.yaml`).

Property invariants for the hypothesis tests (`SPEC.md` section 7):

- fill price is never better than the quoted side at entry
- impact is monotonically nondecreasing in size
- round-trip cost is strictly positive for any nonzero size
- a zero-size order has zero cost
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import numpy.typing as npt

from recsignal.execution.costs import CostParams, Fill


def simulate_fill(  # noqa: PLR0913, PLR0917 -- signature fixed by SPEC.md 7
    bars: npt.NDArray[np.float64],
    quotes: npt.NDArray[np.float64],
    timestamp: int,
    size_usd: float,
    side: Literal["buy", "sell"],
    params: CostParams,
) -> Fill:
    """Simulate one fill. No I/O: `bars` and `quotes` are passed in."""
    raise NotImplementedError


def round_trip_cost_bps(
    entry: Fill,
    exit_fill: Fill,
) -> float:
    """Total cost of a round trip. Strictly positive for any nonzero size."""
    raise NotImplementedError
