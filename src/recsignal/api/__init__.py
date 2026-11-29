"""FastAPI service backing the research UI -- `SPEC.md` sections 8, 9.

M5: the explorer reads only from a run recorded in the registry, so every
surface it renders is traceable to
`(config_hash, event_snapshot_id, market_snapshot_id)`.
"""
