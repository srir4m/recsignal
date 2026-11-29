"""recsignal -- signal decay in stock recommendations across publishing platforms.

Layer boundaries are defined in `SPEC.md` section 4. Everything below the event
store is a pure function of `(event_store_snapshot, parser_version, config)`.

Built so far: M1, market data and the security master (`store/`). Later
milestones are `NotImplementedError` stubs (`SPEC.md` section 10).
"""

__version__ = "0.1.0"
