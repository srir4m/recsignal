# Recommendation Signal Research Platform

A research instrument for measuring how much tradable signal exists in stock
recommendations from public platforms, and how fast it decays.

This document is the build spec. It is written to be read by an agent working in
a terminal. Sections marked **INVARIANT** are non-negotiable design constraints —
violating them silently invalidates the research output.

**Start at §10 M1 — market data and security master.** Tier C is empty (§6), so
nothing here is time-critical to collect and there is no reason to sequence
collectors ahead of schema work. Tier A has licensed, backfillable history.
Repo-root operating rules live in `CLAUDE.md`; this document is the reference
behind them.

---

## 1. Purpose

### 1.1 The research question

Not "which platform picks the best stocks." That question produces one noisy,
survivorship-contaminated number per platform and answers nothing.

The question this system answers:

> For a given recommendation source, how much abnormal return exists at time *t*
> after publication, how fast does it decay, and how much survives realistic
> execution costs at each holding horizon?

This turns platform comparison into a measurable four-dimensional surface:

```
(source, latency, horizon, liquidity_bucket) -> net_alpha
```

One row of the output looks like:

| source | latency | horizon | liquidity | net alpha | n | 95% CI |
|---|---|---|---|---|---|---|
| benzinga_ratings | +45m | 5d | mid cap | +0.41% | 214 | [0.08, 0.74] |
| benzinga_ratings | next open | 60d | small cap | −1.12% | 189 | [−1.9, −0.3] |

(Illustrative figures, not results. Note that the first row's CI barely excludes
zero at n=214 — see §11 on multiple testing before reading any single cell of a
surface this size as a finding.)

Same platform, opposite answer. That is the entire point of the project.

### 1.2 Scope

**In scope:** measurement infrastructure, event study methodology, cost modeling,
reproducible analysis, a research UI for exploring the surface.

**Out of scope for now:** live trading, order routing, broker integration,
portfolio construction, position sizing, any real capital. Do not build these.
Do not add abstractions "in preparation" for them.

### 1.3 What success looks like

A defensible result, positive or negative. A rigorous finding that none of six
platforms produce net-of-cost alpha at retail-accessible latencies is a good
outcome and a publishable one. The system must be equally capable of producing
that answer.

---

## 2. Prior work — do not re-derive this

The Cramer case is well studied. Read these before designing experiments so the
system tests something new rather than reproducing known results.

- **Engelberg, Sasseville & Williams (2012), "Market Madness? The Case of Mad
  Money", Management Science.** Documents spike-and-reversal: cumulative
  abnormal returns peak roughly two days after recommendation then decay toward
  zero. Effect concentrates in small, illiquid, high-idiosyncratic-volatility
  stocks. Benchmarks against size/book-to-market matched portfolios, which is why
  the result survives the "you just found small-cap beta" objection.
- **Neumann & Kenny (2007)** and related work on the overnight gap: the price
  reaction to buy recommendations is concentrated almost entirely between the
  close and the next open.
- **Keasler & McNeil (2010)** on volume and spread patterns, consistent with
  uninformed price pressure rather than information.
- **Grinold (1989), "The Fundamental Law of Active Management", JPM**, and
  Grinold & Kahn, *Active Portfolio Management*. Source of `IR ≈ IC × √breadth`.
- **MacKinlay (1997), "Event Studies in Economics and Finance", JEL.** Standard
  event study methodology.
- **Perold (1988), "The Implementation Shortfall".** Cost accounting framework.

Analyst recommendations, the Tier A ratings source, have their own literature:

- **Womack (1996), "Do Brokerage Analysts' Recommendations Have Investment
  Value?", Journal of Finance.** A price reaction to rating changes, then
  post-recommendation drift: brief after upgrades, lasting months after
  downgrades. The M3 replication target (§10).
- **Barber, Lehavy, McNichols & Trueman (2001), "Can Investors Profit from the
  Prophets?", Journal of Finance.** Consensus-recommendation portfolios earn
  abnormal gross returns that do not survive transaction costs, the §2 prior
  stated for a second, independent source.

**Empirical warning.** The inverse-Cramer ETF (SJIM) launched March 2023, lost
roughly 15%, and closed February 2024. The long version (LJIM) also closed.
Professionals with real infrastructure traded the obvious version of this thesis
and it did not work at fund scale. The likely explanation is that the effect
lives where costs and borrow constraints bite hardest. This is context, not
discouragement — but any result claiming large tradable alpha should be treated
as a bug until proven otherwise.

### 2.1 The novel contribution

Two things here are not in the literature:

1. **Comparative framework across sources** with a common cost model and a common
   abnormal-return baseline, so a quarterly 13F and a real-time ratings feed can
   be placed on one axis via breadth adjustment.
2. **Explicit latency conditioning.** Entry time is a swept parameter, not a
   backtest property. Two Tier A sources make this measurable rather than
   hypothetical. Benzinga rating changes published overnight land roughly three
   hours before the open, so the tradable entry is a scheduled event and not the
   publish timestamp. Congressional trades arrive via Quiver with a disclosure
   lag of up to 45 days, stress-testing the far end of the same axis. Both have
   point-in-time history, so latency is swept across a decade rather than
   accumulated forward.

   This replaces an earlier design built on CNBC Investing Club's 45-minute /
   72-hour dual-disclosure schedule. That source was dropped (§6), and the
   same-picker-two-channels natural experiment went with it.

---

## 3. The metric

Defined per source `s`, latency `ℓ` (seconds from **effective** to entry, §5.2),
horizon `h` (trading days held), and liquidity bucket `q`.

`ℓ` is measured from `effective_ts_utc`, never from `publish_ts_utc`. This is what
makes `ℓ = 0` mean "acted as soon as it was physically possible" rather than
"acted before it was possible." For a Benzinga overnight rating, effective is the
next market open, so `ℓ = 0` is the opening print — the overnight gap is already
in that price, and measuring what survives past it is the point (§2, Neumann &
Kenny). For a congressional trade, effective is the disclosure date, so `ℓ = 0`
already sits up to 45 days after the trade. The `publish → effective` gap is
reported per source as that source's structural embargo, separately from `ℓ`.

`q` is the ADV quintile of the security, read from the characteristics panel
as-of the effective date. Quintiles rather than deciles: the surface is already
large (§11, multiple testing) and per-cell `n` is the binding constraint.

### 3.1 Abnormal return

For event `i` on security `j`, with `t` in event time (`t = 0` is the entry day):

```
AR[i, t]  = r[j, t] − r[match(j), t]
CAR[i, h] =   Σ AR[i, t]  for t = 0 .. h        (h ≥ 0)
CAR[i, h] = − Σ AR[i, t]  for t = h+1 .. 0      (h < 0, the leakage window)
```

The `h < 0` branch accumulates backwards from entry, so §3.3's fit over
`h ∈ [−5, 130]` is defined across its whole range. Without it the leakage check
cannot be computed at all — and that check is the only detector for the timestamp
failures in §11 and §13.5.

`match(j)` is a size × book-to-market matched portfolio formed from the
characteristics panel as of the effective date. Construction follows the
Fama-French convention exactly, so that results stay comparable to the prior work
in §2 and aggregable across sources:

- 5 × 5 independent sort on size and book-to-market
- NYSE breakpoints, applied to the full listed universe
- value-weighted within each bin
- book value lagged six months from fiscal period end, so the panel contains only
  what was public at the time (§11, look-ahead)
- the event security excluded from its own match portfolio
- portfolios reformed annually at the end of June, held constant in between

These are pinned, not swept. Deviating on any of them makes a result
non-comparable with the literature it is trying to extend, and non-aggregable with
the project's own other cells.

**INVARIANT: never benchmark against SPY or a market index.** Doing so lets factor
exposure masquerade as skill and is the single most common way this analysis goes
wrong. An under-specified match fails the same way, only more quietly — which is
why the parameters above are fixed rather than left to the implementer.

### 3.2 Information coefficient

```
IC(s, ℓ, h, q) = spearman(signal_rank, CAR[·, h])
```

Cross-sectional rank correlation within each event cohort, then averaged across
cohorts. Report the standard error across cohorts, not across events — events
inside a cohort are correlated, so an event-level SE overstates precision.

**Cohort** is a calendar grain declared per source in `config/sources.yaml`,
defaulting to one month. Benzinga carries enough daily volume for a daily cohort;
13F does not, and forcing a fine grain onto a sparse source yields cohorts of one,
where a rank correlation is undefined. Cohorts with fewer than five events are
excluded from the average and the excluded count is reported alongside the IC —
dropping them silently would be a selection effect.

**`signal_rank`** is, in order of preference: the within-source rank of
`conviction` where the source supplies one, otherwise the direction sign
(`buy`/`add` = +1, `hold` = 0, `trim`/`sell` = −1). Ranking *within* source is what
makes a "strong buy" and a numeric score comparable at all (§13.3); cross-source
conviction is never compared directly. The first pass uses direction only. Every
result records which of the two was used, because an IC over a three-level rank is
not the same quantity as an IC over a continuous one and the two must not be
averaged together.

### 3.3 Decay

Fit `CAR(h)` over `h ∈ [−5, 130]` trading days. Report:

- `h_peak` — horizon at which CAR is maximized
- `τ` — half-life of decay from peak
- `h_zero` — horizon at which CAR crosses zero

Event days before publication (`h < 0`) are a leakage check. Nonzero CAR before
the event means either information leaked or your timestamps are wrong. Assume
timestamps until proven otherwise.

### 3.4 Net alpha

```
net_alpha = CAR[h] − cost(spread) − cost(impact) − cost(borrow) − cost(financing)
```

Costs come from the execution simulator (§7), never from a flat basis-point
haircut.

`cost(financing)` is identically zero in the first pass. Leverage is fixed at 1x,
because choosing anything else is a position-sizing decision and §1.2 puts that out
of scope. The term stays in the signature so the simulator does not need
re-plumbing later, but nothing should compute it.

### 3.5 Breadth adjustment

```
IR(s) ≈ IC(s) × √N_effective(s)
```

where `N_effective` is the annual event count adjusted for clustering.

**OPEN PROBLEM.** Grinold's law assumes independent signals. Recommendation
sources cluster hard — three platforms flagging the same megacap in the same week
is not three signals. There is no clean citation for computing effective breadth
across overlapping discretionary sources. Proposed approach: estimate the average
pairwise correlation `ρ` of same-week signals within and across sources, then use
`N_eff = N / (1 + ρ(N−1))`. Treat this as a documented assumption, sensitivity-test
it, and flag it as a limitation in any writeup. Do not present it as settled.

### 3.6 Capacity

Sweep the simulator at increasing notional size until `net_alpha` crosses zero.
The crossing point is the cell's capacity. Same code path as §3.4, one swept
parameter.

### 3.7 Inference and multiple testing — INVARIANT

The surface is large. Six sources × eight latencies × ten horizons × five
liquidity buckets is 2,400 cells, and at α = 0.05 a pure null produces roughly 120
"significant" ones. Counting runs in the registry, which is what §11 previously
offered as the mitigation, records that this happened without doing anything about
it. §1.3 requires a system equally capable of reporting a null result; an
uncorrected surface is not that, it is tilted toward finding something.

Three rules.

1. **Primary hypotheses are pre-registered.** A small, explicitly enumerated set of
   cells — committed to git before any analysis run, alongside the partition rule
   (§5.3). These are the only cells whose p-values are interpreted as confirmatory.
   Runs targeting them set `is_primary = true`.
2. **Everything else is exploratory and labelled as such.** Reported as effect
   sizes with confidence intervals, never as significance claims. A surface plot is
   a description, not 2,400 hypothesis tests.
3. **Within each `hypothesis_family`, control the false discovery rate** using
   Benjamini-Hochberg. Family is declared per run, not inferred, so it cannot be
   redrawn after seeing results.

The prior from §2 is that most apparent signal will not survive costs. A result
that contradicts that prior should clear a higher bar than one that confirms it,
not a lower one.

---

## 4. Architecture

```mermaid
flowchart TD
    A[Source collectors<br/>one adapter per platform] --> B[Raw archive<br/>immutable, content-hashed]
    B --> C[Parsers<br/>versioned, re-runnable]
    C --> D[(Event store<br/>canonical, append-only)]
    M[Vendor market data] --> N[(Market data store<br/>point-in-time, split-adjusted)]
    S[(Security master<br/>IDs, splits, delistings)] --> N
    D --> E[Event study engine<br/>abnormal returns in event time]
    N --> E
    E --> F[Execution simulator<br/>spread, impact, borrow]
    N --> F
    F --> G[(Metric surface<br/>source x latency x horizon x liquidity)]
    G --> H[Research UI]
    R[(Experiment registry)] -.-> E
    R -.-> F
```

Everything below the event store is a **pure function** of
`(event_store_snapshot, parser_version, config)`. No hidden state, no
notebook-local variables, no manual steps.

### 4.1 Why the layers split where they do

Each boundary exists because a specific term in the metric cannot be computed
across it.

| Boundary | Reason |
|---|---|
| Collector / parser | Collectors run unattended for months; parsers get rewritten a dozen times. Parsing at collection makes every parser bug permanent data loss. |
| Raw / event store | Reproducibility. The archive is the only irreplaceable artifact; everything else rebuilds from it. |
| Event store / market data | Different shapes. Events are small, relational, constraint-heavy — that is Postgres. Bars are large, immutable, scan-only — that is Parquet. |
| Study engine / simulator | Capacity requires sweeping order size against fixed events. A cost model embedded in the backtester cannot be swept. |

---

## 5. Data model

```mermaid
erDiagram
    SECURITY ||--o{ RECOMMENDATION_EVENT : references
    SECURITY ||--o{ DAILY_BAR : has
    SECURITY ||--o{ CHARACTERISTIC : has
    SOURCE ||--o{ RECOMMENDATION_EVENT : publishes
    RECOMMENDATION_EVENT ||--o{ STUDY_RESULT : produces
    EXPERIMENT_RUN ||--o{ STUDY_RESULT : produces

    SECURITY ||--o{ SECURITY_TICKER : "known as"
    SECURITY ||--o{ SECURITY_EXCHANGE : "listed on"

    SECURITY {
        uuid security_id PK
        string cusip
        date first_trade_date
        date delist_date
        string delist_reason
        string delist_exchange
        float delist_return
    }
    SECURITY_TICKER {
        uuid security_ticker_id PK
        uuid security_id FK
        string ticker
        date valid_from
        date valid_to
    }
    SECURITY_EXCHANGE {
        uuid security_exchange_id PK
        uuid security_id FK
        string exchange
        date valid_from
        date valid_to
    }
    SOURCE {
        string source_id PK
        string name
        string tier
        string cadence
    }
    RECOMMENDATION_EVENT {
        uuid event_id PK
        string source_id FK
        uuid security_id FK
        string ticker_raw
        string direction
        timestamp publish_ts_utc
        timestamp ingest_ts_utc
        timestamp effective_ts_utc
        float conviction
        string parser_version
        string raw_hash
        string partition
    }
    EXPERIMENT_RUN {
        uuid run_id PK
        string config_hash
        string event_snapshot_id
        string market_snapshot_id
        string parser_version
        int event_count
        string hypothesis_family
        bool is_primary
        timestamp created_at
        string results_uri
        bool used_holdout
    }
```

### 5.1 Event store DDL

```sql
create table recommendation_event (
    event_id        uuid primary key default gen_random_uuid(),
    source_id       text not null references source(source_id),
    security_id     uuid references security(security_id),
    ticker_raw      text not null,
    direction       text not null check (direction in ('buy','sell','hold','trim','add')),
    publish_ts_utc  timestamptz not null,
    ingest_ts_utc   timestamptz not null,
    effective_ts_utc timestamptz,
    conviction      double precision,
    parser_version  text not null,
    raw_hash        text not null,
    event_ordinal   int not null,
    partition       text not null check (partition in ('train','validation','holdout')),
    created_at      timestamptz not null default now(),

    constraint publish_before_ingest check (publish_ts_utc <= ingest_ts_utc),
    constraint effective_after_publish check (effective_ts_utc >= publish_ts_utc)
);

create index on recommendation_event (source_id, publish_ts_utc);
create index on recommendation_event (security_id, publish_ts_utc);
create unique index on recommendation_event
    (source_id, raw_hash, parser_version, event_ordinal);
```

`security_id` references the immutable identity in `security`, never a ticker.
Ticker resolution goes through `security_ticker` as-of the event's effective date:

```sql
create table security (
    security_id      uuid primary key default gen_random_uuid(),
    cusip            text,
    first_trade_date date,
    delist_date      date,
    delist_reason    text check (delist_reason in
                         ('performance','merger','liquidation','other')),
    delist_exchange  text check (delist_exchange in ('nyse','amex','nasdaq','other')),
    delist_return    double precision,

    -- §5.2.1 picks the Shumway substitute by reason and exchange, so a
    -- delisting without both cannot be resolved.
    constraint delist_fields check (
        (delist_date is null and delist_reason is null
            and delist_exchange is null and delist_return is null)
        or (delist_date is not null and delist_reason is not null
            and delist_exchange is not null)
    )
);

create table security_ticker (
    security_ticker_id uuid primary key default gen_random_uuid(),
    security_id        uuid not null references security(security_id),
    ticker             text not null,
    valid_from         date not null,
    valid_to           date,

    constraint ticker_window check (valid_to is null or valid_to > valid_from)
);

create index on security_ticker (ticker, valid_from, valid_to);

create table security_exchange (
    security_exchange_id uuid primary key default gen_random_uuid(),
    security_id          uuid not null references security(security_id),
    exchange             text not null check (exchange in ('nyse','amex','nasdaq','other')),
    valid_from           date not null,
    valid_to             date,
    constraint exchange_window check (valid_to is null or valid_to > valid_from)
);

create index on security_exchange (security_id, valid_from);
```

NYSE breakpoints (§3.1) use the exchange as of the formation date;
`delist_exchange` stays for §5.2.1 and must equal the final window's exchange.

Two decisions worth stating outright, because both were ambiguous in an earlier
draft and both are expensive to change after the first load.

- **`raw_hash` keeps meaning "which archived bytes did this come from."** That is
  what reproducibility needs, and it is why `event_ordinal` exists: a Form 4 filing
  carries several transactions and one vendor payload can cover several tickers, so
  the archive object is a one-to-many parent. Without the ordinal the unique index
  admits one event per object and silently rejects the rest — and the events lost
  that way are not a random sample, since multi-transaction filings are
  systematically larger and more clustered than single ones.
- **`security_id` is permanent.** `SECURITY` holds identity only; ticker history
  moved to `security_ticker`. This is what makes a 2019 "FB" recommendation resolve
  to the same entity as 2023 "META" bars, and what stops a reused ticker from
  attaching another company's returns to your event — a failure that does not raise,
  it just quietly corrupts every CAR computed from it.

### 5.2 The three timestamps — INVARIANT

This is the design decision most likely to be quietly broken, and breaking it
invalidates every result.

- `publish_ts_utc` — when the source released it
- `ingest_ts_utc` — when the collector saw it
- `effective_ts_utc` — when a subscriber could first have acted (differs from
  publish for embargoed or scheduled disclosures)

The gap between publish and ingest is your collector's lag. You need it to know
whether a zero-latency backtest is even physically achievable. Never collapse
these into a single `timestamp` column. Never infer `publish_ts` from file
modification time.

**`effective_ts_utc` is `not null`.** It is derived at parse time by a rule
declared per source in `config/sources.yaml`, and a source with no rule is a
startup failure — the same treatment the partition registry gets in §5.3, and for
the same reason: a source added later must not silently default to something
plausible. Current rules:

| Source | Rule |
|---|---|
| Benzinga ratings | Next market open at or after publish. An overnight upgrade cannot be traded at 4am; the reaction lands in the opening print. |
| Benzinga, intraday | Publish, when the market is already open. |
| SEC Form 4 | Filing acceptance timestamp, which is when it became public — not the transaction date. |
| Quiver congressional | Disclosure date. The trade date is `publish_ts`; the gap between them is the STOCK Act lag, up to 45 days. |
| 13F | Filing date, not period end. |

The distinction this column carries is the whole of §2.1's second contribution. If
it is null and analysis falls back to `publish_ts`, the system reports alpha at a
latency no one could have traded — the exact failure this section exists to
prevent, arriving through the back door.

### 5.2.1 Delisting returns

Return series do not simply stop. A security that leaves the universe carries a
final `delist_return` on `security`, and every CAR spanning that date includes it.
Truncating instead would bias every long-horizon result upward, worst at `h = 130`
and worst in small caps — which is precisely where §2 says the effect lives.

Following CRSP practice: use the vendor's delisting return where one exists.
Where it is missing and the delisting was performance-related, substitute the
values from Shumway (1997) and Shumway & Warther (1999) — conventionally −30% for
NYSE/AMEX and −55% for NASDAQ. These are contested empirical constants, so they
are parameterized in `config/costs.yaml` and sensitivity-tested, exactly as the
impact coefficient `k` is in §7. Non-performance delistings (mergers, acquisitions)
take the actual distribution value.

After the delisting date the position is treated as closed at that return and
contributes zero to subsequent `t`. The rule is uniform across every source and
every cell, so results stay aggregable.

### 5.3 Partition assignment — INVARIANT

The `partition` column is set at write time by a rule committed to git **before**
any analysis. Suggested split: everything before 2024-01-01 is `train`,
2024-01-01 to 2025-06-30 is `validation`, everything after is `holdout`.

Analysis code must not query `partition = 'holdout'` without an explicit
`--use-holdout` flag, and any run that sets it records `used_holdout = true` in
the experiment registry. You will want to peek. Make peeking a deliberate,
logged act.

**This is more load-bearing than it was.** With Tier C dropped (§6), every source
has point-in-time history available on day one, so the holdout is queryable from
the first run rather than accumulating in the future. Time no longer enforces any
part of this discipline. The flag and the registry are the entire defense.

**The rule reads `effective_ts_utc`.** Never `ingest_ts_utc`: backfilled history
has a uniform ingest date and would collapse every event into one partition.
Effective rather than publish, because effective is when the return window opens —
a congressional trade made in June and disclosed in August has its entire outcome
in August, and partitioning it by trade date would put a holdout-period outcome in
validation.

**Partition is recomputed on every parse** from the committed rule, never frozen at
first write. Freezing would be exactly the write-time hidden state §4 says must not
exist below the event store. A test asserts that no event ever changes partition
across a re-parse, so an edit to the rule fails loudly instead of quietly
migrating events across the holdout boundary.

**The pre-registration check compares the partition-rule commit timestamp against
the earliest `experiment_run.created_at`** — not against the earliest archive fetch
timestamp. A fetch-based check only works for forward-collected data; with
purchased history the fetch can postdate the commit while the events are years
older, so it would pass vacuously and prove nothing. What §5.3 actually claims is
that the rule was fixed before any analysis ran, and that is the assertion the test
should make.

### 5.4 The experiment registry

Every analysis run writes one row. Two fields beyond the obvious ones carry weight.

**`event_snapshot_id`** identifies the event set the run saw: the row count plus a
content hash over the event ids in scope. `config_hash` alone cannot make a run
reproducible, because the event store is append-only and the same config re-run a
month later reads more events and produces a different surface. Reproducibility is
the reason the §4.1 layer split exists at all, so the claim needs to be true rather
than aspirational — a run is reproducible from `(config_hash, event_snapshot_id,
market_snapshot_id)`.

**`market_snapshot_id`** does the same for market data. The bar and fundamentals
stores upsert in place — a restated bar or a vendor correction replaces the stored
row — and the security master is reloaded from a vendor, so the events and config
alone do not pin the returns and characteristics a run computed. It is a content
hash over the files the store readers open and the security master's rows, without
surrogate ids (`store/snapshot.py`). The run orchestrator computes it before and
after a run and refuses to log the run if the two differ.

**`hypothesis_family` and `is_primary`** implement §3.7. Family is declared by the
run, never inferred afterwards, which is what stops the family from being redrawn
around whatever turned out to be significant.

---

## 6. Sources

Organized by whether point-in-time history exists or must be collected forward.

### Tier A — clean history, API-accessible, backtestable immediately

| Source | Vendor | Notes |
|---|---|---|
| Sell-side analyst ratings | Benzinga via Massive (formerly Polygon.io) | Upgrades, downgrades, initiations, with previous rating and target. Overnight changes publish ~3h before open — natural latency experiment. |
| Analyst insights / rationale text | Same | Keep raw text for later NLP conviction scoring. |
| Earnings + guidance | Same | Not a pick source. Essential confounder control. |
| Insider transactions (Form 4) | SEC EDGAR, free | Genuine signal, well-studied, good calibration baseline. |
| Congressional trades | Quiver Quantitative API | ~1,800 equities from Jan 2016, scraped from STOCK Act filings. Disclosure lag up to 45 days — excellent latency stress test. |
| 13F institutional holdings | SEC EDGAR, free | Quarterly, stale by design. Low-frequency anchor. |

### Tier B — history exists but licensed or reconstruction-hostile

Zacks Rank (point-in-time ranks are the product; expect to pay), Seeking Alpha
Quant, TipRanks Smart Score (free tier throttled to ~5 req/min and ~50 req/month —
testing only), Morningstar star ratings, Benzinga analyst-accuracy rankings.

### Tier C — dropped

**This tier is empty. Do not reintroduce it.**

Previously: CNBC Investing Club trade alerts, Cramer TV mentions, Motley Fool
Stock Advisor / Rule Breakers, other subscription newsletters. All removed
2026-08-31.

The Investing Club and Motley Fool are paid subscriptions whose terms make
automated collection an account-termination risk. Losing the account ends
collection permanently and forfeits the subscription — strictly worse than never
having started, and not a risk worth running for a source that is one input among
many. Cramer TV mentions went with them: without the Investing Club side there is
no dual-disclosure pair, and a TV-mentions-only study reproduces Engelberg,
Sasseville & Williams (2012) rather than testing anything new (§2).

Consequences. The 45m/72h natural experiment in §2.1 is gone, and with it the
justification for sequencing collectors ahead of everything else — the build order
in §10 now starts at market data. Latency conditioning survives on Tier A, where
Benzinga's overnight ratings and Quiver's disclosure lag give the same axis with
real history behind it.

If a Tier C-shaped source is ever reconsidered, the low-risk posture is email
ingestion of alerts already received as a paying subscriber: no automated access
to the member site, and mail headers carry a trustworthy publish timestamp.
Scraping a paid member site is out.

### Tier D — high breadth, low expected IC

Reddit (r/wallstreetbets, r/stocks), StockTwits, FinTwit. Near-zero cost, enormous
event count. The √breadth term means they may not be dominated even at tiny IC —
which is exactly the claim the metric exists to adjudicate.

**This tier now holds the project's only irreversibility.** Reddit has usable
archives. StockTwits and FinTwit history is hard to reconstruct, so every month
without an archive is a month of breadth permanently unavailable — and if that
history is lost, so is the ability to adjudicate the one claim quoted above. A
lightweight archive-only collector for these is worth starting before M4. It is
explicitly *not* a milestone gate and must not become one; free and public sources
only, and nothing about it blocks Tier A work.

### Controls — not optional

- **Random source:** picks matched on size and liquidity to each real source's
  universe, fired on the same dates.
- **Null source:** fires on the same dates with no ticker signal.

If the pipeline shows alpha on either, there is a bug. Find it in month two, not
month ten.

**Built at M2**, alongside the Tier A parsers — not at M3 where the gate is. Both
get `source` rows and partition assignments like any other source, and the random
source's matching is drawn from the same characteristics panel §3.1 uses. Writing
them at M3, under pressure to pass a gate you are already invested in passing, is
how gates end up tuned to the result you wanted.

### Legal note

Two distinct risks, which an earlier draft of this section conflated.

**Redistribution.** Vendor terms generally restrict republishing licensed data.
Treat everything in the archive as private research input — not something to
publish, resell, or redistribute.

**Access.** Automated collection from a subscription service can terminate the
account regardless of what you do with the data afterward. This is the risk that
emptied Tier C, and it is not mitigated by keeping the output private.

Vendor terms vary; check each one, and get qualified legal advice before building
any product on this.

---

## 7. Execution simulator

**INVARIANT: pure function, no I/O.**

```python
def simulate_fill(
    bars: np.ndarray,        # passed in, not fetched
    quotes: np.ndarray,
    timestamp: int,
    size_usd: float,
    side: Literal["buy", "sell"],
    params: CostParams,
) -> Fill:
    ...
```

Components:

- **Spread:** half the quoted bid-ask at the entry timestamp. Not a daily average.

  The signature keeps taking `quotes`, so this function never changes. What
  changes is where quotes come from. Real NBBO history for even a filtered
  universe is orders of magnitude larger than bars and breaks §9's sizing premise —
  which is the stated justification for the hard rule against Spark and Kafka — as
  well as costing real money. So the default source is the Corwin & Schultz (2012)
  high-low spread estimator computed from daily bars, with minute-bar bid/ask used
  where minute data exists for the filtered universe, and a config switch to feed
  genuine quotes in if they are ever purchased. The estimator has known bias; it is
  sensitivity-tested against the minute-bar proxy and recorded as a limitation
  (§13.6). What is not acceptable is a flat basis-point haircut, which §3.4 already
  rules out — an estimator with a documented error bar and a haircut with none are
  different things.
- **Impact:** square-root participation law,
  `impact_bps = k × σ_daily × √(order_size / ADV)`. `k` is an empirical
  coefficient with contested values in the literature — parameterize it and
  sensitivity-test across a plausible range rather than picking one.
- **Borrow:** for shorts, borrow rate at the date. Hard-to-borrow small caps may
  have no borrow available at all — model unavailability as a rejected fill, not
  as an expensive one. This distinction matters enormously for the reversal trade.
- **Financing:** overnight rate on leveraged notional.

Test with `pytest` + `hypothesis`. Property invariants worth asserting:

- fill price is never better than the quoted side at entry
- impact is monotonically nondecreasing in size
- round-trip cost is strictly positive for any nonzero size
- a zero-size order has zero cost

---

## 8. Repository layout

```
recsignal/
├── CLAUDE.md                    # agent instructions; see §12
├── pyproject.toml               # uv-managed
├── config/
│   ├── sources.yaml             # per-source collector config
│   ├── partitions.yaml          # train/val/holdout rule — commit before analysis
│   └── costs.yaml               # simulator parameters
├── src/recsignal/
│   ├── collect/
│   │   ├── base.py              # Collector ABC: fetch() -> bytes, write to archive
│   │   ├── benzinga.py
│   │   ├── edgar_form4.py
│   │   └── quiver_congress.py
│   ├── parse/
│   │   ├── base.py              # Parser ABC, carries PARSER_VERSION
│   │   └── <one per source>
│   ├── store/
│   │   ├── events.py            # Postgres access, Pydantic models
│   │   ├── bars.py              # Parquet + DuckDB; characteristics panel
│   │   ├── fundamentals.py      # book equity + shares, the panel's inputs
│   │   ├── snapshot.py          # market-data content id for the registry
│   │   └── security_master.py
│   ├── study/
│   │   ├── matching.py          # size x B/M matched portfolios
│   │   ├── abnormal.py          # AR, CAR, BHAR
│   │   ├── decay.py             # curve fitting, half-life
│   │   └── ic.py
│   ├── execution/
│   │   ├── simulator.py         # pure functions only
│   │   └── costs.py
│   ├── metric/
│   │   ├── surface.py           # the 4-D sweep
│   │   └── breadth.py           # effective breadth, see §3.5
│   ├── registry.py              # experiment logging
│   └── api/                     # FastAPI
├── ui/                          # React + Vite + TS
├── notebooks/                   # marimo
├── tests/
└── scripts/
    ├── run_collectors.sh        # cron entrypoint
    └── validate_pipeline.py     # reproduce a known published result
```

---

## 9. Stack

Sized for the actual data volume: ten years of daily bars for the full US equity
universe is a few gigabytes; minute bars for a filtered universe is tens of
gigabytes; events number in the millions of rows. **This fits on one machine.**

| Layer | Choice |
|---|---|
| Language | Python 3.12, managed with `uv` |
| Collectors | `httpx`, sync unless a source requires polling |
| Scheduling | `cron` initially; Dagster only past ~10 interdependent jobs |
| Raw archive | Cloudflare R2 (no egress fees — you will re-read the whole archive) |
| Event store / registry / security master | Postgres (Supabase) |
| Market data | Parquet on disk, partitioned by year/month, queried via DuckDB |
| Compute | Polars for event-study transforms, DuckDB for heavy bar joins |
| Validation | Pydantic v2 |
| Testing | pytest + hypothesis |
| API | FastAPI |
| UI | React + Vite + TypeScript, Observable Plot for decay curves with CI bands |
| Notebooks | marimo (cells form a DAG — no hidden state) |
| Config | Pydantic Settings + YAML, every run producing a hashable config object |

**Explicitly not using:** Kafka, Airflow, Spark, Kubernetes. All answer problems
of scale or team coordination that do not exist here. "The entire dataset fits in
RAM" is a complete justification.

**Do not build a factor model.** Ken French's data library publishes daily
Fama-French and momentum factors free. Download and join on date.

This does not cover §3.1's matched portfolios. French publishes factor *returns*,
not per-security matches, so the size × book-to-market matching still has to be
built from the characteristics panel — following his conventions (breakpoints,
weighting, the six-month book lag) rather than consuming his output. Don't mistake
the download for the job.

---

## 10. Build order

Each milestone has an acceptance test. Do not start the next until the current
one passes.

### M0 — Collectors (removed)

Tier C is empty (§6), so there is no forward-collection milestone and no reason to
sequence collectors ahead of schema work. Tier A sources are fetched into the raw
archive as part of M2, under the same collector/parser split (§4.1) — the boundary
still holds; only the urgency is gone. Do not reintroduce a collector-first
milestone.

Milestone numbers below are deliberately left unchanged so existing references
stay valid — notably "M3 is the trust gate," which appears in `CLAUDE.md`.
**Start at M1.**

### M1 — Market data + security master

Vendor bars into Parquet. Security master with ticker history, listing-exchange
history, splits, and delistings. Characteristics panel (market equity, bucketed on
NYSE breakpoints in matching; book-to-market, momentum, dollar volume) computed
as-of each date.

*Accept when:* a delisted security from 2019 resolves correctly and returns bars
through its final trading day.

### M2 — Event store + parsers for Tier A

Parsers for Benzinga ratings, Form 4, Quiver congressional. Random and null
control sources (§6). Partition rule and primary hypotheses committed. Registry
table live.

*Accept when:* every event has all three timestamps populated with
`effective_ts_utc` non-null; re-running parsers over the full archive is
idempotent, including across multi-event payloads; no event changes partition
across a re-parse; and the partition-rule commit predates the earliest
`experiment_run.created_at`.

### M3 — Study engine + simulator

Matched-portfolio construction, CAR computation, cost model, property tests.

*Accept when:* `scripts/validate_pipeline.py` reproduces a documented published
result — the analyst upgrade/downgrade post-recommendation drift is the natural
target — landing inside that paper's published confidence interval and matching its
qualitative shape, **and** the random and null control sources pass an equivalence
test rather than merely failing to reject.

The control gate is TOST against a bound of ±10bp on CAR at each horizon, at 90%
confidence, with the bound parameterized in `config/costs.yaml`. Failure-to-reject
is not the test: at small n it passes trivially and would certify a broken
pipeline. A gate that cannot detect control alpha leaves everything downstream
unverified, which is the opposite of what a trust gate is for.

M3 is the trust gate. If controls show alpha, everything downstream is noise.

### M4 — Metric surface + registry sweep

The 4-D sweep across Tier A sources. Full registry logging of every run. FDR
correction within each hypothesis family (§3.7).

*Accept when:* the surface is reproducible from `(config_hash, event_snapshot_id,
market_snapshot_id)`;
the registry can report exactly how many hypotheses have been tested and how many
were primary; and exploratory cells are labelled as such in the output rather than
carrying significance claims.

### M5 — UI

Surface explorer. The Tier C analysis that previously lived here — the
45-minute-window study on Investing Club data — is gone with the source (§6).

*Accept when:* the explorer renders a decay curve with CI bands for any cell of
the surface, reading only from a run recorded in the registry.

---

## 11. Failure modes to guard against

| Risk | Mitigation |
|---|---|
| Survivorship bias | Delisted securities in the universe with delisting returns applied (§5.2.1); verify at M1 |
| Look-ahead in characteristics | Point-in-time panel, book value lagged six months; never join on current fundamentals |
| Unachievable entry prices | `effective_ts_utc` non-null and rule-derived; latency measured from effective, never publish (§3, §5.2) |
| Timestamp drift | Three-timestamp schema; pre-event CAR as leakage check, computable because §3.1 defines CAR for h < 0 |
| Multiple testing | Pre-registered primary hypotheses; FDR within family; everything else labelled exploratory (§3.7); holdout locked |
| Factor exposure as alpha | Matched portfolios with pinned Fama-French parameters, never an index benchmark |
| Wrong security on a reused ticker | Permanent `security_id`; ticker resolved as-of the effective date via `security_ticker` (§5.1) |
| Silent event loss on multi-event payloads | `event_ordinal` in the unique index; re-parse idempotency test covers multi-event archives |
| Cost underestimation | Simulator with spread at entry, estimator bias sensitivity-tested; borrow unavailability as rejection |
| Silent parser regressions | `parser_version` on every row; re-parse idempotency test |
| Effective breadth overstatement | §3.5 correction, sensitivity-tested and flagged as an assumption |

---

## 12. CLAUDE.md starter

Put this at the repo root.

```markdown
# recsignal

Research instrument measuring signal decay in stock recommendations.
Read SPEC.md before making architectural decisions.

## Hard rules

- Never benchmark abnormal returns against a market index. Matched portfolios only.
- Never collapse the three timestamps (publish/ingest/effective) into one column.
- Never query the holdout partition without the explicit --use-holdout flag.
- The execution simulator does no I/O. Market data is passed in as arrays.
- Collectors never parse. They fetch bytes and write them to the archive.
- Do not build collectors against paid subscription sites. Dropped for
  account-termination risk; see SPEC.md §6.
- Every analysis run writes a row to the experiment registry. No exceptions.
- Do not add Kafka, Airflow, Spark, or Kubernetes. The dataset fits in RAM.
- Do not build live trading, order routing, or broker integration. Out of scope.

## Conventions

- Python 3.12, uv for dependency management, ruff for lint and format.
- Pydantic v2 models at every layer boundary. Two exemptions, both deliberate —
  do not "fix" them: the execution simulator (CostParams and Fill are Pydantic,
  bars and quotes pass as raw arrays), and the market-data stores (Polars frames
  validated column-wise on write).
- Polars for event-study transforms; DuckDB for bar joins. Not pandas.
- Type hints everywhere; mypy strict on src/recsignal/ and tests/.
- Tests: pytest, with hypothesis property tests for the simulator.

## Before writing a new module

Check whether it belongs above or below the event store boundary. Everything
below is a pure function of (event_store_snapshot, parser_version, config).
If a new module introduces hidden state, it is in the wrong place.
```

---

## 13. Open problems

Honest list. These are not solved, and pretending otherwise weakens the work.

1. **Effective breadth across overlapping sources** (§3.5). The proposed
   correction is an assumption, not a citation.
2. **Impact coefficient calibration.** The square-root law is an empirical
   regularity with contested coefficients. Sensitivity-test rather than pick.
3. **Conviction normalization.** "Strong buy" from one platform and a numeric
   score from another are not comparable. Resolved for now by ranking within
   source and using direction only in the first pass (§3.2) — which means the IC
   is computed over a three-level rank, a coarser quantity than the literature's
   continuous IC and not averageable with one.
4. **Borrow availability history.** Hard to source retail-side, and it materially
   determines whether the reversal trade is real. May require documenting as an
   unresolved limitation.
5. **Vendor timestamp fidelity.** The latency axis now rests entirely on purchased
   history (§2.1), which makes it unauditable in a way forward collection was not.
   If a vendor's "publish" timestamp is really its own ingest time, or if history
   has been restated, the axis is silently corrupted and the publish-to-ingest gap
   — designed in §5.2 to expose exactly this — tells you nothing, because for
   backfilled data that gap is an artifact of when you pulled the file. The
   pre-event CAR leakage check (§3.3) is the only remaining detector, which is a
   reason to take it seriously rather than treat it as a formality.

   *Tier C legal footing, previously listed here, is closed: the tier was dropped.
   See §6.*

6. **Spread estimation without quote data.** §7 uses the Corwin-Schultz high-low
   estimator by default rather than real NBBO, which is a deliberate trade against
   §9's sizing premise and the project's budget. The estimator has known bias,
   worst in exactly the illiquid names where §2 says the effect concentrates. It is
   sensitivity-tested against a minute-bar proxy, and any result whose sign depends
   on the choice must be reported as such rather than resolved.

7. **Partition boundary leakage.** Events near a train/validation or
   validation/holdout boundary have return windows up to 130 trading days long that
   cross it, so the partitions are not fully independent. Resolved by a purge
   pinned in `config/partitions.yaml` before any run: an event is in its
   partition's sample only if its window `[−5, 130]` trading days, extended by the
   largest swept latency, lies inside the partition — one fixed window for every
   cell, so each decay curve (§3.3) is fitted on one set of events rather than a
   sample that changes with `h`. The cost is roughly the last six months of train
   and of validation. Applied by the study engine (M3); partition assignment
   itself is unchanged.

---

## 14. Disclaimers

This is a research project. Nothing produced by this system is investment advice.
The author is not a licensed financial advisor. The prior from the literature is
that most apparent signal will not survive realistic costs — the system is built
to be equally capable of reporting that outcome. No capital should be committed
on the basis of backtested results without a substantial live paper-trading
period logging intended versus actual fills.
