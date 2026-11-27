"""recsignal -- signal decay in stock recommendations across publishing platforms.

Layer boundaries are defined in `SPEC.md` section 4. Everything below the event
store is a pure function of `(event_store_snapshot, parser_version, config)`.

Skeleton only: every callable in this package raises `NotImplementedError`.
"""

__version__ = "0.1.0"
