"""Size x book-to-market matched portfolios -- `SPEC.md` section 3.1.

INVARIANT (`CLAUDE.md`): never benchmark against SPY or any market index. Doing
so lets factor exposure masquerade as skill. An under-specified match fails the
same way, only more quietly, which is why the parameters below are pinned
rather than left to the implementer -- and pinned means not swept:

- 5 x 5 independent sort on size and book-to-market
- NYSE breakpoints, applied to the full listed universe
- value-weighted within each bin
- book value lagged six months from fiscal period end
- the event security excluded from its own match portfolio
- portfolios reformed annually at the end of June, held constant in between

French publishes factor *returns*, not per-security matches, so the download
does not do this job (`SPEC.md` section 9).
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

import polars as pl

from recsignal.store import bars

SIZE_BINS = 5
BOOK_TO_MARKET_BINS = 5
BOOK_LAG_MONTHS = bars.BOOK_LAG_MONTHS  # applied by the panel; one source
REFORMATION_MONTH = 6  # end of June


def nyse_breakpoints(panel: pl.DataFrame, as_of: date) -> pl.DataFrame:
    """Breakpoints from NYSE listings only, applied to the full universe."""
    raise NotImplementedError


def form_portfolios(panel: pl.DataFrame, as_of: date) -> pl.DataFrame:
    """Form the 25 value-weighted bins as of the June reformation date."""
    raise NotImplementedError


def match_portfolio(
    security_id: UUID,
    effective_date: date,
    portfolios: pl.DataFrame,
) -> pl.DataFrame:
    """The match portfolio for one security, excluding the security itself."""
    raise NotImplementedError


def match_returns(
    security_ids: list[UUID],
    effective_dates: list[date],
    portfolios: pl.DataFrame,
) -> pl.DataFrame:
    """Daily match-portfolio returns aligned to each event's event time."""
    raise NotImplementedError
