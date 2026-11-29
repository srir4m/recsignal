"""Canonical stores -- event store, market data, security master.

`SPEC.md` section 4.1: events are small, relational and constraint-heavy, which
is Postgres; bars are large, immutable and scan-only, which is Parquet queried
through DuckDB. The split exists because the two shapes cannot share a store.
Fundamentals and shares, the characteristics panel's inputs, sit beside the bars
as two small Parquet tables (`store/fundamentals.py`).
"""
