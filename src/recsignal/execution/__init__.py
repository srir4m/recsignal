"""Execution simulator and cost model.

INVARIANT (`SPEC.md` section 7, `CLAUDE.md`): pure functions, no I/O. Market
data is passed in as arrays. Capacity (section 3.6) sweeps this code path
thousands of times against fixed events, which a cost model embedded in a
backtester cannot do.
"""
