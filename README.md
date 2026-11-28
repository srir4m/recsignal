# recsignal

Research instrument measuring how fast the edge in a stock recommendation decays,
per publishing source: abnormal return against size x book-to-market matched
portfolios, information coefficient, decay, net alpha after modelled execution
costs, and breadth. Design, invariants and build order: [SPEC.md](SPEC.md).
Agent and contributor rules: [CLAUDE.md](CLAUDE.md), [AGENTS.md](AGENTS.md).

Status: M1 (market data + security master), code complete on synthetic data;
real-data acceptance waits on a vendor feed.

## Develop

```bash
mise install          # pinned toolchain (.mise.toml)
mise run install      # dependencies
mise run check        # format, lint, types, tests + coverage -- exactly what CI runs
```

Decisions: [docs/adr](docs/adr). Market data is never committed: vendor terms
restrict redistribution (`SPEC.md` section 6).
