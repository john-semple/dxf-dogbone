# 2026-11-27 — M-ANNOTATE-LETTERS (Letters mode, ADR-040)

Branch `feature/annotate` (HEAD 492dbad; not pushed, **not committed** — working tree left for lead review). Python 3.14.6 venv.

## Confirm (session entry)

- (a) Brief read: AGENTS.md, `documentation/briefs/ANNOTATE.md` v3, A2a + A2b session logs.
- (b) Contracts read: CONTRACTS §6 (as implemented).
- (c) Pre-change pytest: not re-run separately; the first post-change run (after the core) was 744 passed / 21 skipped (the Tcl flake), the existing 701 + new tests.

## Design (pinned; implemented as specified)

ADR-040 in `DECISIONS.md`; brief ANNOTATE.md v4 section "Letters mode"; CONTRACTS §6 additions; ISSUES row `M-ANNOTATE-LETTERS`.

- `Callout.style: str = "arrow"`, `Callout.tag: str | None = None` (trailing, defaulted). `CALLOUT_STYLES`, `TAG_MAX_LEN = 3` in `annotate/model.py`.
- Sidecar `version: 1`; `style`/`tag` always written, optional on load, strict (`SidecarError` for bad style / non-str / invalid tag).
- New `annotate/letters.py` (geometry only): `letter_seq`, `valid_tag`, `callout_labels`, `letter_position`, `letter_spot`, `hit_radius`, `FONT_SCALE`. Overlay and PDF share it.
- `annotate/hit.py`: letters callouts → letters are `Hit("handle", cid, arrow_index)` (selected callout only, radius `max(eps, 0.7H)`), no leader hits.
- FSM (`ui/annotate_fsm.py`): `set_style`, `set_tag(tag, cid=None)`, `letters_for_all`, `can_set_style/can_set_tag/can_letters_all`; `ArrowView.letter`, `CalloutView.label/.letters`; letters press selects without a drag; `drag` no-ops on letters callouts; `can_reset_arrow` False in letters mode.
- Panel (`ui/annotate_panel.py`): "Show as" radios, Tag `ttk.Entry` (3-char validate, enabled only in letters mode; Return / FocusOut / canvas-press commit for the callout the entry was loaded for), "Letters for all" button; overlay draws no leader/arrowhead in letters mode, letter text in callout colour (grey for an orphan), frames round letters for the selected callout.
- PDF (`pdf_io/export_pdf.py`): no leader/arrowhead, letters drawn, corner tag + legend show the label, content bbox includes letters. Only the existing signature surface (no `export_pdf` signature change).
- `ui/messages.py`: `ANNOT_STYLE_*`, `ANNOT_TAG_*`, `ANNOT_LETTERS_ALL*` (ASCII, CRLF preserved).

## Decisions / deviations (all small, logged)

1. **Auto letter slot is positional**: a letters callout with a custom `tag` still consumes its slot (`[A-callout tag F, next] → F, B`). This is the literal reading of "by position among letters-mode callouts; a custom tag overrides". Tested.
2. `valid_tag` also rejects an all-whitespace tag (an invisible label) in addition to the pinned rules.
3. In letters mode the pinned `anchor` is ignored (letter geometry is deterministic) but never discarded; orphan letters are drawn at the arrow's `hint` (the last rim/anchor point), as the spec says.
4. Tag entry limit: a keystroke that would make it >3 chars is rejected; pasting a >3-char string is rejected whole (Tk validate semantics).
5. `Add all holes` button label etc. unchanged; no toolbar change. Letters controls live in the rail panel (per the design).
6. Skipped on purpose: **"Add all folds"** (optional item). The FSM's ports expose only primitives, not `fold_eids`; adding it needs a new port method + app glue, outside the budget. Not started.
7. `tools/verify_gui.py --annotate` is unchanged (no letters step); coverage is the Tk tests.
8. `documentation/briefs/ANNOTATE-REGIONS.md` appeared untracked in the working tree; not created or touched by this session.

## Files

Created: `annotate/letters.py`, `tests/test_annotate_letters.py` (51 with the FSM file below), `tests/test_ui_annotate_letters_fsm.py`, `tests/test_pdf_io_letters.py` (7), `tests/test_ui_annotate_letters_app.py` (6), this log.
Changed: `annotate/model.py`, `annotate/sidecar.py`, `annotate/hit.py`, `ui/annotate_fsm.py`, `ui/annotate_panel.py`, `ui/messages.py`, `pdf_io/export_pdf.py`, `tests/test_ui_annotate_messages.py` (one registered placeholder), `documentation/{DECISIONS,ISSUES,CONTRACTS}.md`, `documentation/briefs/ANNOTATE.md`.
Untouched (as required): `dxf_io/`, `rules/`, `model/`, `geometry/`, `ui/workflow.py`, `ui/apply_panel.py`, fold/trim panels, `app.py`.

## Gates

```
pytest -q (after core)   -> 744 passed, 21 skipped   (21 contiguous = Tcl init.tcl flake)
pytest -q (final)        -> 764 passed, 1 skipped    (tests\test_ui_chord_prompt.py:37 "tcl_findLibrary" = the Tcl flake)
pytest -q tests/test_ui_annotate_app.py tests/test_ui_annotate_toolbar.py tests/test_ui_export_pdf_dialog.py tests/test_ui_annotate_letters_app.py -> 58 passed (no skips)
tools/verify_m2.py                         -> ALL PASS
tools/verify_gui.py --full --annotate      -> ALL PASS (A2b drive PASS, PDF 5216 B, warnings none)
tools/verify_annotate.py (python -W error) -> writes PDF, warnings: none
```

DXF purity tests (`test_annotate_dxf_purity`) and the import matrix stay green.

## Human check (left for the user)

`run.bat`, open a DXF, press `N`: click a hole → callout; **Letters** radio → ring + letter, no arrow; **Add all holes** → letters on every same-size hole; drag the note; type `F` in Tag + Enter; click a letter (frame highlights) and press Del (removes that one target); Ctrl+Z / Ctrl+Y; **Letters for all** with two callouts; Export PDF… → letters, legend entry shows the letter, no arrows; close/reopen the DXF → style/tag return; switch back to Arrows → leaders return at the old anchors.

## Blockers

None.
