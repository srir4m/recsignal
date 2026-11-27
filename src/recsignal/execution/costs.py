"""Cost components and the simulator's Pydantic boundary -- `SPEC.md` 7, 3.4.

`CostParams` and `Fill` are Pydantic. Bars and quotes are not: they pass into
the simulator as raw arrays. That asymmetry is deliberate -- a capacity sweep
calls the simulator thousands of times and the property tests need arrays -- and
`CLAUDE.md` says not to "fix" it.

    net_alpha = CAR[h] - cost(spread) - cost(impact) - cost(borrow)
                       - cost(financing)

A flat basis-point haircut is ruled out by section 3.4. An estimator with a
documented error bar and a haircut with none are different things.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel

SpreadSource = Literal["corwin_schultz", "minute_bar_proxy", "quotes"]


class CostParams(BaseModel):
    """Simulator parameters, loaded from `config/costs.yaml`."""

    spread_source: SpreadSource
    impact_k: float  # contested; sweep it (13.2)
    borrow_reject_when_unavailable: bool
    financing_enabled: bool  # false in the first pass (3.4)
    leverage: float


class Fill(BaseModel):
    """The outcome of one simulated order.

    `rejected` is how borrow unavailability is modelled -- not as an expensive
    fill. The distinction matters enormously for the reversal trade.
    """

    filled: bool
    rejected: bool
    rejection_reason: str | None
    fill_price: float
    size_usd: float
    spread_cost_bps: float
    impact_cost_bps: float
    borrow_cost_bps: float
    financing_cost_bps: float


def corwin_schultz_spread(
    highs: npt.NDArray[np.float64],
    lows: npt.NDArray[np.float64],
) -> npt.NDArray[np.float64]:
    """High-low spread estimator (Corwin & Schultz, 2012) -- the default.

    Real NBBO history breaks section 9's sizing premise and costs real money.
    This has known bias, worst in exactly the illiquid names where the effect is
    said to concentrate, so it is sensitivity-tested against the minute-bar
    proxy and recorded as a limitation (13.6).
    """
    raise NotImplementedError


def spread_cost_bps(
    quotes: npt.NDArray[np.float64],
    timestamp: int,
    side: Literal["buy", "sell"],
) -> float:
    """Half the quoted bid-ask at the entry timestamp. Not a daily average."""
    raise NotImplementedError


def impact_cost_bps(
    sigma_daily: float,
    order_size_usd: float,
    adv_usd: float,
    k: float,
) -> float:
    """Square-root participation law: `k * sigma_daily * sqrt(size / ADV)`."""
    raise NotImplementedError


def borrow_cost_bps(
    borrow_rate_annual: float | None,
    holding_days: int,
) -> float | None:
    """Borrow cost for a short. `None` means unavailable -- reject the fill."""
    raise NotImplementedError


def financing_cost_bps(
    overnight_rate_annual: float,
    leverage: float,
    holding_days: int,
) -> float:
    """Financing on leveraged notional. Identically zero at 1x (3.4)."""
    raise NotImplementedError
