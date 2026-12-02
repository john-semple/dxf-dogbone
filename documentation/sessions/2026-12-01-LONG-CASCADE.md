# 2026-12-01 — ADR-042 long cascade keep

User request (bugfix), not a milestone brief. Plan: `2026-12-01-LONG-CASCADE-plan.md` (two review passes → ship). Contracts read: CONTRACTS §2 `place_corner`, SPEC §11.5, ADR-012(b)/030/031.

## Pre-change

`pytest -q`: **791 passed** in 23.17s.

## Done

(a) Brief/plan read. (b) Contracts section read. (c) Pre-change pytest green.

**Cause:** unmarked bend T-junctions onto rebuild overshoot outside the disk → ADR-030 miss → `CASCADE_DANGLING` deleted lines ≫ 3 mm.

**Fix (ADR-042):** in `_cascade`, absent decision + `Seg` length `> DELETE_MAX_MM` + ≥1 end off removed portions → keep + one `CASCADE_LONG_KEEP:` warning (`long_kept` set). Both ends on stub, or sticky `delete`, still flag-and-delete. No cascade trim (unreachable after truth table).

Files: `rules/engine.py`; `documentation/DECISIONS.md` ADR-042; SPEC §11.5; CONTRACTS §2 note; tests in `test_engine_truth_table.py` + `test_ui_apply_queue.py`.

## Manual servo

`L1-servo-holder-6mm-1.3.DXF` corners `D2`+`D5` and `C4`+`C1` at R=1.5875: eid `64` not deleted; `CASCADE_LONG_KEEP` warning present; no CASCADE flag on `64`.

## Post-change

```
798 passed in 20.07s
```

`tests/test_architecture_import_matrix.py` green. ISSUES.md not edited.
