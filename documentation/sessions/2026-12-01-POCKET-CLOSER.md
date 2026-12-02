# Session — Pocket Closer (ADR-044)

**Date:** 2026-12-01  
**Brief:** `documentation/briefs/POCKET-CLOSER.md`  
**Authority:** ADR-044

## Pre-flight

- (a) Brief read (post-review patches applied).
- (b) CONTRACTS §1 `EditResult` / `apply_edit` and §2 `fillet_two_lines` read; amended with `close_pocket`.
- (c) Pre-change `pytest -q`: **806 passed** in ~55s.

## Done

- Engine: `close_pocket` in `rules/manual_edit.py` (add-only 2 arcs + connector; pinned refusals).
- UI: `ui/pocket_closer_fsm.py`, `ui/pocket_closer_panel.py`; Tools column after Radius; `app.py` Esc isolation.
- Docs: ADR-044, CONTRACTS §2, brief status → Implemented, ISSUES `M-POCKET-CLOSER`.
- Tests: `tests/test_rules_manual_edit_pocket_closer.py`; FSM cases; collapsible button set updated.

## Decisions / notes

- Inward normal uses `(p−origin)×dir` sign: `>0` → CW rotate of run direction (toward the other wall).
- Center-crossing gate `(C_b−C_a)·n̂_a > eps` (and symmetric) enforces parallel `W > 2R` without the broken `|C|≥2R` rule from the pre-review draft.
- Existing cap on the chosen end: add-only still inserts (triple-meet) — out of scope to delete.

## Post gates

```
819 passed in 69.22s
```

Pre-change was 806 passed; +13 (11 headless + 2 FSM).

## Human checklist

- Tools → Pocket Closer → click two walls near open end → Confirm → arcs+bar; opposite ends still sharp; Ctrl+Z restores.
