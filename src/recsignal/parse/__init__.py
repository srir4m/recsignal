"""Parsers -- versioned and re-runnable over the whole archive.

Parsers are rewritten a dozen times; collectors run unattended for months. That
asymmetry is the reason for the boundary (`SPEC.md` section 4.1). Every emitted
row carries `parser_version`, so a regression is visible rather than silent.
"""
