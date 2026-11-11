# 2026-11-04 — View retention on Confirm (user request; reverses a 2026-10-07 ruling)

## Confirm (session entry)

- (a) Brief read: `documentation/briefs/LINE-RADIUS.md` (current open
  milestone; this request is not that milestone — no new brief was cut,
  same pattern as the 2026-10-08 user-request sittings).
- (b) Contracts read: `documentation/CONTRACTS.md` ui/ module section
  (zoom transform ownership, import matrix). No CONTRACTS change needed
  (no signature changes; `Viewer.set_model(refit=...)` already existed
  in the working tree from the 2026-10-31 sessions).
- (c) Pre-change gates: `pytest -q` **387 passed** in 39.42s; no test
  pinned the fit-on-confirm behavior (only `test_ui_escape.py` pins
  auto-zoom-in + Esc-restore, which this change mirrors).

## Problem (user request 2026-11-04)

Dogbone confirm zoomed all the way out to fit the whole part after the
preview close-up (that zoom-out was itself "User request 2026-10-07",
session log 2026-10-07-M4). The user reversed it: Confirm should return
to the view from BEFORE the close-up (the same restore Esc performs).
Other tools ("radius, extend line, etc.") must not zoom at all on
confirm. Trim/Extend/Complete/Radius already passed `refit=False`
(2026-10-31 sessions) — the user's experience predates that change;
pinned with tests here so it cannot regress.

## User Q&A rulings (2026-11-04)

| # | Question | Ruling |
|---|----------|--------|
| 1 | Apply All after applying? | **No zoom** — queued ghosts already showed where corners land |
| 2 | Undo / Redo / Revert? | **Undo/Redo keep the view; Revert is the one deliberate refit** (whole-original-part reset) |

## Done

- `ui/apply_panel.py` `ApplyAllWorkflowUI.confirm_click`: captures
  `_view_before_zoom` BEFORE `super().confirm_click()` (the M3 base
  clears it on success) and restores it after — replaces the
  `viewer.fit()` call. Defensive fallback: if no saved view, redraw at
  the current view (still no zoom).
- `ui/apply_panel.py` `apply_all`: `set_model(..., refit=False)`.
- `ui/apply_panel.py` `undo` / `redo`: `set_model(..., refit=False)`;
  `revert_to_original` keeps the refit (commented ruling).
- `ui/connect_panel.py` `apply`: `refit=False` — inert consistency edit;
  `ConnectPanel` is an ADR-034 orphan (removed from Tools, strings
  stripped, not constructed anywhere) so there is no test for it.
- `tests/test_ui_view_retention.py` (new, 5 tests): dogbone confirm
  restores the pre-close-up view; Apply All / batch Undo / Redo keep
  it; Revert refits (idempotent-fit assertion); trim / extend /
  complete / radius confirms keep the view with `applied_count == 1`.

## Test output

```
pytest -q (post-change)          391 passed, 1 skipped in 23.20s
pytest -q (post-change, 1st run) 390 passed, 2 skipped in 37.30s
  (0-2 environmental Tcl-init skips per run hit test_theme.py on this
   box — pre-existing flake, documented in session 2026-10-07-M4; one
   run tripped it as a failure, isolation + 2 reruns green)
python tools/verify_m2.py         ALL PASS
python tools/verify_gui.py        ALL PASS
python tools/verify_gui.py --full ALL PASS (M3 corner drives, M4
  apply-undo-apply, revert flow, overlap skip)
```

## Decisions

- 2026-10-07 "confirm zooms back OUT to fit" is REVERSED (user request
  2026-11-04). Confirm now restores the pre-close-up view; the preview
  close-up auto-zoom itself is unchanged (Esc already restored; Confirm
  now does the same).
- Apply All / Undo / Redo never yank the view; Revert fits (rulings 1-2
  above).
- The pre-close-up restore uses the view captured at auto-zoom entry
  (`_view_before_zoom`), exactly like Esc — panning/zooming inside the
  close-up does not update the saved view (pre-existing `_auto_zoom`
  only-writes-if-None semantics, untouched).

## Blockers

None. One dead-code discovery logged above (ConnectPanel orphan).
