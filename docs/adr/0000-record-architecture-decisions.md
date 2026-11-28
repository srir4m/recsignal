# 0000. Record architecture decisions

- Status: accepted
- Date: 2026-11-28

## Context
Decisions get made in chats, PRs and heads, then forgotten. New contributors (and coding agents)
re-litigate them or silently undo them.

## Decision
Every decision that is costly to reverse — architecture, public interfaces, data model,
dependencies, quality-gate changes — gets a numbered, append-only record in `docs/adr/`.
A changed decision gets a **new** ADR that marks the old one `superseded by NNNN`; old ADRs are
never edited in place.

## Consequences
A short write-up per decision. In exchange, `git log docs/adr` is the project's reasoning history,
and agents can be told "read docs/adr before proposing structural changes".
