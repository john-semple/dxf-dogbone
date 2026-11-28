# 2026-11-27 — M-ANNOTATE-REGIONS (Pocket regions, ADR-041)

Branch `feature/annotate` (HEAD `55a4c97`; not pushed, **not committed** — working tree left for lead review). Python 3.14.6 venv.

## Confirm (session entry)

- (a) Brief read: `AGENTS.md`, `documentation/briefs/ANNOTATE-REGIONS.md`, `documentation/briefs/ANNOTATE.md` v4, `documentation/sessions/2026-11-27-ANNOTATE-LETTERS.md`.
- (b) Contracts read: `documentation/CONTRACTS.md` §6.
- (c) Pre-change pytest: `pytest -q` -> `765 passed in 15.08s` (0 skipped).
- Prerequisite verified: Letters mode (ADR-040) is present (`Callout.style`, `Callout.tag`, `annotate/letters.py`, CONTRACTS §6).

## Checkpoint 1 — Docs

- Appended `ADR-041` to `documentation/DECISIONS.md` (amends ADR-037..040; newest wins).
- Added "Pocket regions (v5, ADR-041)" pointer to `documentation/briefs/ANNOTATE.md` and bumped status line to v5.
- Added `M-ANNOTATE-REGIONS` row to `documentation/ISSUES.md`.
- Updated `documentation/CONTRACTS.md` §6 with `annotate/regions.py` and region model/UI pins.

## Checkpoint 2 — Headless Core & Performance Gate

Implemented `annotate/regions.py` (`RegionFill`, `geometry_fingerprint`, `compute_region`, `region_union`, `region_label_point`, `MAX_CELLS = 2_000_000`, `MAX_RECTS = 3000`, 32-entry region LRU cache + 4-entry base-grid cache), plus `Callout.seeds`, `AnnotationSet.region_gap`, `AnnotationHistory._restore` gap restore, `REGION_PRESETS`, `autotext` region branch, `is_letters` region handling, `hit_test` region letter handling (selected = `handle`, unselected = `leader`), and strict sidecar v1 validation.

Performance gate measurements (default `gap = 0.5 mm`, `MAX_CELLS = 2_000_000`):

- `samples/base-rectangular-before-AI.DXF` (121 prims, 473.8 x 240.3 mm, ~1.82M cells): **cold = 5.98 ms**, **cached = 0.083 ms** (gate: < 500 ms cold, < 20 ms cached).
- `samples/base-rectangular - partially radiused.DXF` (104 prims, 473.8 x 240.3 mm, ~1.82M cells): **cold = 3.28 ms**, **cached = 0.073 ms**.
- `samples/syn-double-tabs.dxf` (13 prims, 200.0 x 140.0 mm, ~448k cells): **cold = 1.52 ms**, **cached = 0.010 ms**.
- Synthetic `1000 x 1000 mm` cap fixture (triggers `MAX_CELLS = 2_000_000` coarsening to `0.71 mm` cell): **cold = 4.78 ms**, **cached = 0.005 ms**.

Checkpoint 2 pytest (full suite):
```
pytest -q -> 780 passed in 24.14s (0 skipped)
```

## Checkpoints 3–5 — PDF, UI & Final Gates

- **PDF (`pdf_io/export_pdf.py`):** Region fill rectangles drawn with `setFillAlpha(0.28)` before geometry strokes, reset via `setFillAlpha(1.0)` (preserving single world `Q` boundary for legend tests), letters rendered at resolved seeds, legend shows letter, content bbox includes seeds, orphan region seeds omitted with warning, `deterministic=True` byte-identical.
- **UI (`ui/annotate_fsm.py`, `ui/annotate_panel.py`, `ui/annotate_toolbar.py`, `ui/messages.py`):** Sticky `Pocket` toolbar toggle (`AnnotateArmed.TButton`), plain click = new region callout (`POCKET ___ DEEP`, `default_note_pos` from seed), Shift+click = add seed to selected region callout (covered area = no-op + status line), armed precedence over feature picking, letter click selects callout / seed `(cid, seed_idx)`, Delete removes seed, Reset arrow is no-op, `Pocket gap (mm)` slider (`0.1`–`2.0`, one push per burst, recompute + persist at burst end), region presets dropdown + inch alt toggle, screen stippled rects (`gray25` / `gray50` selected) lowered below geometry and notes via `tag_lower(ANNOT_FILL_TAG)`.
- **Notes / design choices (no pinned API deviations):**
  - `is_letters(callout)` returns `True` when `callout.kind == "region"` so region callouts always render in Letters style even if `"style"` is omitted on load.
  - `hit_test` returns `Hit("leader", cid, None)` for an unselected region callout's letter (selects callout cleanly without starting a note drag or breaking ADR-040 non-region letter tests) and `Hit("handle", cid, seed_idx)` when selected.
  - `sidecar.py` additionally refuses `kind == "region"` with non-empty `arrows` and `kind != "region"` with non-empty `seeds` (`SidecarError`).

### Files
- Created: `annotate/regions.py`, `tests/test_annotate_regions.py`, `tests/test_pdf_io_regions.py`, `tests/test_ui_annotate_regions_fsm.py`, `tests/test_ui_annotate_regions_app.py`, `documentation/sessions/2026-11-27-ANNOTATE-REGIONS.md`.
- Changed: `annotate/model.py`, `annotate/letters.py`, `annotate/autotext.py`, `annotate/hit.py`, `annotate/sidecar.py`, `pdf_io/export_pdf.py`, `ui/annotate_fsm.py`, `ui/annotate_panel.py`, `ui/annotate_toolbar.py`, `ui/messages.py`, `tests/test_ui_annotate_messages.py`, `tests/test_ui_annotate_toolbar.py`, `documentation/DECISIONS.md`, `documentation/briefs/ANNOTATE.md`, `documentation/ISSUES.md`, `documentation/CONTRACTS.md`.
- Untouched: `dxf_io/`, `rules/`, `model/`, `geometry/`, `ui/workflow.py`, `ui/apply_panel.py`, fold/trim panels, `app.py`, `ui/theme.py`.

### Final Gate Output
```
$env:TK_STRICT=1; .venv\Scripts\python.exe -m pytest -q -> 791 passed in 27.88s (0 skipped)
.venv\Scripts\python.exe tools\verify_m2.py               -> ALL PASS
.venv\Scripts\python.exe tools\verify_gui.py --full --annotate -> ALL PASS (A2b drive PASS, PDF 5216 B, warnings none)
.venv\Scripts\python.exe -W error tools\verify_annotate.py -> written: True, warnings: none
```

## Gate 8 — Human Check (awaiting user)

Click inside a pocket → fill + letter; Shift+click two more pockets → same callout; widen/narrow the gap; drag the note; undo/redo; Apply a dogbone and see the fill follow; export PDF (fill visible under strokes, legend letter); reopen DXF → regions return; DXF in CAD viewer shows nothing.

## Blockers

None.


