"""Machining annotations (callouts) — pure core (ADR-037/038/039).

stdlib + geometry only: no tkinter, ezdxf, reportlab or numpy
(AGENTS.md invariant 1; enforced by tests/test_architecture_import_matrix.py).
Annotations are a separate document layer — never part of ModelState,
snapshots, or the exported DXF (ADR-037a).
"""
