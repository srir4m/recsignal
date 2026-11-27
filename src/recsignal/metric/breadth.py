"""Effective breadth -- `SPEC.md` section 3.5. OPEN PROBLEM, not settled.

    IR(s) ~= IC(s) * sqrt(N_effective(s))

Grinold's law assumes independent signals. Recommendation sources cluster hard:
three platforms flagging the same megacap in the same week is not three
signals. There is no clean citation for effective breadth across overlapping
discretionary sources.

Proposed approach, to be treated as a documented assumption and
sensitivity-tested rather than presented as settled:

    N_eff = N / (1 + rho * (N - 1))

where `rho` is the average pairwise correlation of same-week signals within and
across sources.
"""

from __future__ import annotations

import polars as pl


def pairwise_signal_correlation(events: pl.DataFrame, window_days: int = 7) -> float:
    """Average pairwise correlation of same-window signals, within and across."""
    raise NotImplementedError


def effective_breadth(n: int, rho: float) -> float:
    """`N / (1 + rho * (N - 1))`. An assumption, flagged as a limitation."""
    raise NotImplementedError


def information_ratio(ic: float, n_effective: float) -> float:
    """`IC * sqrt(N_eff)`."""
    raise NotImplementedError
