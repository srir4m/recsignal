# recsignal

Research instrument measuring signal decay in stock recommendations across
publishing platforms. Read `SPEC.md` before making architectural decisions.

**Current milestone: M1 — market data and security master.** Tier C has been
dropped (`SPEC.md` §6): CNBC Investing Club, Motley Fool, and Cramer TV mentions
are all gone. Nothing in this project now requires forward collection, and no
data is being lost per day. Start with Tier A, which has licensed, backfillable
history. There is no collector-first milestone; do not reintroduce one.

The corollary is easy to miss. Because all history is available on day one, the
holdout partition is queryable from the first run — under forward collection it
physically was not. Pre-registration discipline is now the only thing standing
between you and the multiple-testing failure in `SPEC.md` §3.7. Commit the
partition rule and the primary hypotheses before running any analysis — not
before fetching any bytes, which for backfilled history proves nothing.

## Hard rules

- Never benchmark abnormal returns against a market index. Matched portfolios only.
- Never collapse the three timestamps (publish/ingest/effective) into one column.
- Never query the holdout partition without the explicit `--use-holdout` flag.
- The execution simulator does no I/O. Market data is passed in as arrays.
- Collectors never parse. They fetch bytes and write them to the archive.
- Do not build collectors against paid subscription sites. Dropped for
  account-termination risk; see `SPEC.md` §6.
- Every analysis run writes a row to the experiment registry. No exceptions.
- Do not add Kafka, Airflow, Spark, or Kubernetes. The dataset fits in RAM.
- Do not build live trading, order routing, or broker integration. Out of scope.

## Conventions

- Python 3.12, `uv` for dependency management, `ruff` for lint and format.
- Pydantic v2 models at every layer boundary, with two deliberate exemptions —
  do not "fix" either:
  - The execution simulator: `CostParams` and `Fill` are Pydantic, but bars and
    quotes pass through as raw arrays. A capacity sweep calls it thousands of
    times and the property tests need arrays.
  - The market-data stores: bars, fundamentals and shares cross the store
    boundary as Polars frames validated column-wise on write (`BarSchema` and the
    `*_SCHEMA` dicts in `store/bars.py` are the contract). A model per row would
    turn every vendor load into a Python loop over millions of rows.
- Polars for event-study transforms, DuckDB for bar joins. Not pandas.
- Type hints everywhere; mypy strict on `src/recsignal/` and `tests/`.
- Tests: pytest, with hypothesis property tests for the simulator.

## Before writing a new module

Check whether it belongs above or below the event store boundary. Everything
below is a pure function of `(event_store_snapshot, parser_version, config)`.
If a new module introduces hidden state, it is in the wrong place.

## Milestone gate

Do not start the next milestone until the current one's acceptance test passes
(`SPEC.md` §10). M3 is the trust gate: if the random and null control sources
show nonzero abnormal returns, there is a bug, and everything downstream is noise.

@AGENTS.md
