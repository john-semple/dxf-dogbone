# 2026-11-27 — M-ANNOTATE Phase A2a (core UI: FSM, rail section, canvas overlay, app glue)

Branch `feature/annotate` (HEAD 73b8e80 = A1; not pushed, **not committed** — working tree left for lead review). Python 3.14.6 venv.

## Confirm (session entry)

- (a) Brief read: `documentation/briefs/ANNOTATE.md` v3 (AGENTS.md first; ADR-037/038/039 only as cited).
- (b) Contracts read: CONTRACTS §1, §5, §6.
- (c) Pre-change `pytest -q` (venv): **608 passed, 0 failed**. (A1 noted the Tk-under-pytest flake in `test_theme`; guard added below.)

## Done

New (all under `ui/` + tests; `annotate/` and `pdf_io/` signatures untouched, no additive helpers, so no CONTRACTS §6 change):

- `ui/annotate_fsm.py` — Tk-free `AnnotateFSM` + `AnnotatePorts` Protocol + `ArrowView/CalloutView`. Owns the `AnnotationSet`, its `AnnotationHistory`, arming (`note`/`arrow`), selection, pointer press/drag/release (one history push per drag, on first real movement; persists on release), add/delete/reset/add-all, panel edits (text burst = one push, slider burst = one push), undo/redo, two-level Esc, `can_*` predicates for the A2b toolbar. Subprocess test proves it does not import tkinter.
- `ui/annotate_panel.py` — `AnnotatePanel(ttk.Frame)` (the FSM's ports): collapsed `CollapsibleSection` "Annotate" in the rail below Tools; mode button, hint, note `tk.Text`, preset combobox (line callouts only), 8 colour swatches, text-size slider, Show / Inch checkbuttons; canvas binding **replacement** while the mode is ON (12 sequences incl. `<Escape>` blanked so Esc reaches the root once; saved scripts restored verbatim); overlay painter (leader + filled arrowhead, box, `#n` tag, handles, orphan dashed in ghost colour, items tagged `annot`).
- `app.py` — glue: `annotate_panel` in the rail; overlay painter registered on the viewer; root keys `n/N`, `Delete`; `_on_escape` delegates to the panel first; `_exit_sibling_modes` also exits annotate; focus guard `_is_text_widget` (`tk.Entry`, `ttk.Entry`, `ttk.Combobox`, `tk.Text`; `ev is None` is not a text widget) on `t/T`, `n/N`, `Delete`, `Ctrl+Z/Y`; Ctrl+Z/Y route to the annotate history while ON; `_sync_history_buttons` installed as `stack.on_change` at **both** sites (`_ensure_workflow`, `_retarget_model`) and greys Undo/Redo/Revert/Apply All while ON (otherwise = `workflow._notify_queue()`); sidecar load in `open_path` / `clear_session` (refusal, warnings and orphan count appended to the status; refused file is never overwritten — later saves are blocked with a toast); sidecar save via the FSM `persist` port (no-op without a source path; OSError/ValueError → toast, continue in memory).
- `ui/canvas_view.py` — overlay painter hook only: `Viewer._overlay_painters`, `add_overlay_painter` (idempotent), `remove_overlay_painter`, painters called at the end of `redraw()`.
- `ui/theme.py` — `annot_0..annot_7`, `annot_ghost`, `annot_selected`.
- `ui/messages.py` — ASCII-only `SECTION_ANNOTATE`, `ANNOT_*`, `PDF_MISSING` / `PDF_WRITTEN*` (the last three are for A2b).
- Tests: `test_ui_annotate_fsm.py` (33), `test_ui_annotate_app.py` (20, real `event_generate` on an off-screen mapped window), `test_ui_annotate_messages.py` (4); `test_ui_collapsible.py` updated (rail order now `[fold_panel, panel.dogbone, tools_panel, annotate_panel]`, section collapsed, overflow test includes the new section); `test_theme.py` guard (`tk.Tk()` TclError → `pytest.skip`, nothing else).
- `documentation/ISSUES.md`: only the A2a portion of the M-ANNOTATE row.

## Decisions / deviations

1. **Gate 2 "buttons stay disabled across open_path/clear_session"** — interpreted as: those entry points exit the mode (via `_exit_edit_modes`) and the buttons are restored to the real geometry state; a direct `_retarget_model` / `stack.on_change` while the mode is ON keeps them disabled (both tested). If the lead meant the mode must survive `open_path`, say so.
2. "Restart to PICK_EDGE1 via the Esc routine" is implemented as `workflow._abort_pick(); workflow.start()`, only when a corner pick is in progress at entry (queue kept, dock hidden).
3. Shift+click with nothing selected adds a new callout. Orphan handles select/delete but do not slide.
4. Text widget uses `wrap="none"`; `set_preset` keeps `text_auto`; a handle dropped on a different target kind sets `text_auto=False`.
5. Palette wraps to the least-used colour (lowest index on ties) after 8.
6. Sidecar writes happen at commit only (end of drag, end of text burst: FocusOut / selection change / mode exit / Esc level 1; `fsm.end_bursts()` is the flush hook A2b's PDF export must call first) — not per keystroke.
7. `Viewer.redraw()` repaints the overlay via the hook; during a drag only the `annot` tag is repainted.
8. Arrow `hint` is refreshed (display-only, no history push) at paint/commit from the last resolved tip, so orphans stay drawn where they were.

## Blockers

None. Not >2 loops on anything.

## Known flake (pre-existing, environmental)

`pytest -q` occasionally reports 1–2 skips because a throwaway `tk.Tk()` fails with "couldn't read file …/ttk/combobox.tcl" (Tcl library files transiently unreadable on this install). Seen on `test_app_open_retarget.py:25` (pre-existing skip guard) and on `test_theme_apply_runs_on_throwaway_root` (guard added here). Every run was 0 failed.

## Gates

| # | Gate | Result | Evidence |
|---|------|--------|----------|
| 1 | FSM (Tk-free): add/shift/drag/retarget/delete/undo-redo/bursts/esc levels/can_*; real `Model.apply_corner` → line arrow still resolves, same `t` after Undo | PASS | `test_ui_annotate_fsm.py` 33 passed |
| 2 | History routing across both `on_change` sites; buttons grey/restore; Ctrl+Z/Y route | PASS | `test_ui_annotate_app.py` |
| 3 | Key/focus seams: Delete once & root-only, two-level Esc once, `ev is None`, Text undo can't cross callouts | PASS | same |
| 4 | Binding replacement/restoration, mode isolation, entry cancels corner pick | PASS | same |
| 5 | Overlay survives redraw; hook removal; drag repaints only `annot` | PASS | same |
| 6 | Headless apply-then-resolve | PASS | gate 1 file |
| 7 | Sidecar: commit-only writes, reopen, invalid file never overwritten (parametrized), warnings/orphans in status, save-failure toast | PASS | `test_ui_annotate_app.py` |
| 8 | Annotation edits never touch the model; `test_ui_collapsible` updated | PASS | same + `test_ui_collapsible.py` |
| 9 | pytest green; `verify_gui --full` and `verify_m2` unchanged-green; `test_ui_escape`, ADR-027/029 undo tests green | PASS | below |
| 10 | Human check (below) | **awaiting user** | — |

### Test output

    pytest -q                      -> 661 passed (before messages tests); final runs: 664 passed, 1 skipped / 663 passed, 2 skipped (Tk flake above)
    pytest -q tests/test_ui_annotate_app.py -> 20 passed
    pytest -q tests/test_ui_annotate_messages.py -> 4 passed
    tools/verify_m2.py             -> ALL PASS
    tools/verify_gui.py --full     -> ALL PASS
    git status: no stray *.annot.json under samples/

### Gate 10 — human checklist (awaiting user)

`run.bat`, open a DXF, expand the **Annotate** section (or press `n`):
1. Click a hole → arrow + note appear.
2. Shift+click a second hole → joins the same callout.
3. Drag the note; drag an arrowhead.
4. Type / edit text in the panel.
5. Change colour.
6. `Del` deletes the selection.
7. `Ctrl+Z` undoes.
8. Close and reopen the DXF → annotations return.

## What A2b still needs

`ui/annotate_toolbar.py` (thin shell over the FSM methods and `can_*` predicates) with `AnnotateArmed.TButton` style and view compensation on show/hide; `ui/export_pdf_dialog.py` + Export PDF… button in the rail panel body (lazy `pdf_io` import → `PDF_MISSING`); toolbar hover hints; `verify_gui --annotate`.
