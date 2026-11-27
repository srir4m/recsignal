"""Source collectors -- one adapter per platform.

INVARIANT (`CLAUDE.md`): collectors never parse. They fetch bytes and write them
to the content-hashed raw archive. Parsing at collection makes every parser bug
permanent data loss (`SPEC.md` section 4.1).

Tier A sources are fetched here as part of M2; there is no collector-first
milestone (`SPEC.md` section 10, M0).
"""
