"""Event study engine -- abnormal returns in event time.

Everything here is a pure function of `(event_store_snapshot, parser_version,
config)`. No hidden state, no notebook-local variables, no manual steps
(`SPEC.md` section 4).
"""
