# 2026-11-27 — M-ANNOTATE planning (docs only)

## Confirm (session entry)

- (a) Brief read: none existed for this request; this session *writes* `documentation/briefs/ANNOTATE.md` (spec lock below). Closest precedents read: `ENTRY-WIDEN.md` (brief shape), ADR-024 (phase split), ADR-025/033 (mode isolation, manual-edit carriers).
- (b) Contracts read: CONTRACTS §1 (entities), §3 (IO API), §5 (ownership). No CONTRACTS change made in this session — the A1 implementing session pins the `annotate/` + `pdf_io/` sections under ADR-037 (ADR-024 precedent).
- (c) Pre-change gates: `pytest -q` → **390 passed, 1 skipped, 1 failed**. The failure is `tests/test_theme.py::test_theme_apply_runs_on_throwaway_root` with `TclError` ("Tcl wasn't installed properly") under pytest; `python -c "import tkinter; tkinter.Tk()"` in the same venv (Python 3.14.6) works. Pre-existing environment flake, unrelated to this work; not fixed here. Docs-only session: no code changed, so no post-change run needed.

## User Q&A rulings (2026-11-27)

| # | Question | Ruling |
|---|----------|--------|
| 1 | Open-source vs write from scratch? | Write the interaction ourselves (no embeddable tkinter annotation editor exists); open source only for the PDF writer (reportlab, BSD, no numpy). |
| 2 | Next step | Write ADR + brief (docs only), no prototype yet. |
| 3 | PDF contents | Final dogboned geometry + annotations. |

## Done

- `documentation/DECISIONS.md`: ADR-037 appended.
- `documentation/briefs/ANNOTATE.md`: new binding brief (A1 headless core + PDF, A2 UI).
- `documentation/ISSUES.md`: M-ANNOTATE milestone row + ISSUE-027 (planning session writes them, ADR-025 precedent; implementing sessions own their phase rows).

## Decisions made without asking (flagged for the user to reverse)

- Sidecar lives next to the DXF as `<stem>.annot.json` (alternative: app-data folder). Chosen so notes travel with the part; failure mode in read-only folders is pinned (toast, keep in memory).
- Annotations keep their own undo history, with Ctrl+Z routed by mode (alternative: one shared history). Chosen so geometry Revert/undo cannot wipe notes.
- PDF defaults: Letter, orientation auto, title block + legend on, 8-colour palette, text height = bbox/60.
- Annotate hotkey left to A2 to pin after checking existing bindings (`N` suggested).

## Checked while planning (facts the brief relies on)

- `dxf_io.load` refuses any `$INSUNITS` other than 4, so all world units are mm; inch text is display-only.
- `PassThrough` entities (e.g. SPLINE) are not drawn by the viewer; the PDF follows and warns with a count.
- `canvas_view.py` has no post-redraw hook (ADR-021(f)/023(j) used instance wrappers); the brief adds one overlay-painter hook as a sanctioned single edit.
- reportlab 5.1.2 is the newest version on the index at planning time; wheel availability on Python 3.14 is **not** verified — it is A1's first step (STOP if it fails).

## Open risks for the implementer

- Whether `Seg.members` keeps the old member eids after `Model.apply_corner` (line callouts depend on it) — A1 test #1, STOP + ADR on failure.
- Font-metric mismatch between tk and reportlab Helvetica (accepted, ADR-037h).

## Blockers

None.
---

## Addendum — independent review + toolbar (same day, 21:00)

- Independent reviewer (read-only, checked against the code): readiness **6.5/10**, 5 blockers (load_sidecar contract; line-target resolution vs Undo/unpromoted runs; Callout.kind missing arc/point; root keys firing while typing in the note box; pinned Undo/Redo clobbered by the geometry stack) + majors (PDF vs DXF fold parity, pick rule inside big circles, dogbone arcs/minted eids, canvas bindings/panning, hit_test selection, WinAnsi/legend/scale/text-height traps, HiDPI fonts).
- Spot-verified before pinning: `prepare_export(state, *, remove_watermark, eps)` exists in `dxf_io/export.py`; `chain_run(primitives, clicked, eps_coincide, pick_eid)` returns a Seg oriented along the clicked member; `app.py` root bindings `<t>/<T>/<Control-z>/<Control-y>` have no focus guard; `stack.on_change = self.workflow._notify_queue` drives the pinned Undo/Redo buttons; canvas has no `<Configure>` binding (so a toolbar strip should not refit the view — A2 tests it). reportlab 5.1.2 + pillow 13.0.0 resolve as wheels on the venv's Python 3.14.6 (reviewer's dry run, nothing installed).
- Written: **ADR-038** (pin-set + toolbar), `ANNOTATE.md` rewritten as **v2**, M-ANNOTATE row updated (13–19 h).
- User UI idea folded in (no change to the plan's architecture): Annotate toolbar above the canvas, only in Annotate mode; left = actions (Add note, Add arrow, Add all Ø, Reset arrow, Delete, Undo, Redo), right = symbols (Ø ° ± × ½ ¼ ¾) inserting at the note text caret. Colour swatches, presets, text size and Export PDF… stay in the rail Annotate section (user ruling).
- Decisions made without asking (reverse if you disagree): while Annotate mode is ON the pinned geometry Undo/Redo/Revert/Apply All are disabled (not relabelled); symbol set limited to the WinAnsi-encodable list above; empty-text callouts omitted from the PDF; Esc is two-level for Annotate only.
- Blockers: none. Still docs-only; no code changed, pytest baseline unchanged (390 passed / 1 pre-existing Tcl-env failure / 1 skipped).
---

## Addendum 2 — second independent review (21:13) and v3

- Second reviewer (fresh, code-verified, empirical probes): **A1 7.5/10, A2 5.5/10**; 6 blockers (toolbar pack vs non-jumping drawing; `test_ui_collapsible` breakage unowned; `run.bat` recovery loop; Esc/Delete double-fire + `ev=None` + Text undo; PDF legend/title-block geometry; `canonical_run_ends` eps + `resolve_arrow` step-3 scope) and majors (two `stack.on_change` sites; PDF dialog unowned; empty-note crash; sidecar validation; MTEXT sanitize; arc sweep wrap; workflow dock leak; greyscale; estimates).
- Probes (reviewer): reportlab 5.1.2 + pillow 13.0.0 + charset_normalizer resolve on Python 3.14.6; `invariant=1, pageCompression=0` → byte-identical PDFs; `Ø`/`°` appear as `\330`/`\260`; non-WinAnsi glyphs silently become ZapfDingbats boxes; `canvas.arc` extent is CCW. `pytest -q` → **391 passed, 1 skipped** (the earlier `test_theme` Tcl failure did not recur: it is the only unguarded `tk.Tk()` test, i.e. flaky, not broken).
- Verified by me before pinning: `ViewTransform.panned_by`, `Viewer._on_drag` (`canvas.move("all", ...)` + `transform.panned_by`) — the toolbar compensation reuses that exact pair; `run.bat` reuse branch skips `pip install`.
- Written: **ADR-039**, `ANNOTATE.md` **v3**, M-ANNOTATE row (A1 / A2a / A2b, 15–22 h).
- Decisions made without asking: toolbar compensates the view (not an overlay); A2 split into A2a/A2b; ordinal `#n` tags for greyscale; true-scale printing and auto note-overlap avoidance left out of V1; Annotate section starts collapsed; one-line guard added to `tests/test_theme.py` allowed for A2a.
- Blockers: none. Docs-only; no code changed.