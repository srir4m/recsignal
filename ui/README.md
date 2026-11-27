# ui

React + Vite + TypeScript, Observable Plot for decay curves with CI bands.
Deferred to M5 (`SPEC.md` section 10) -- not scaffolded yet, so that the
dependency set is chosen against a real API rather than a guessed one.

*Accept when:* the explorer renders a decay curve with CI bands for any cell of
the surface, reading only from a run recorded in the registry.

Exploratory cells must render as exploratory. The UI does not get to present an
effect size as a significance claim (`SPEC.md` section 3.7).
