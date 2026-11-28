# Brief — Pocket regions (click-to-fill highlight)

> **Status: Planned (2026-11-27)** — not implemented. Depends on **Letters mode (ADR-040)** being merged first (uses `Callout.style` / `Callout.tag` and the letter rendering).
> Authority: ADR-037/038/039/040 (this brief's implementer appends **ADR-041**; newest wins).
> Milestone row: `M-ANNOTATE-REGIONS` (implementer adds it to `ISSUES.md`). Session log: `documentation/sessions/2026-11-27-ANNOTATE-REGIONS.md`.

**Cite:** ANNOTATE.md v3/v4; ADR-037/038/039/040; CONTRACTS §6; AGENTS hard invariants (esp. 1, 2, 4, 5).

## Problem / goal

The operator wants to mark **pockets** (areas to be machined out) on the drawing: click inside a closed outline, the area fills with the callout colour (translucent) and gets a letter; **Shift+click** adds more pockets to the same callout. Real DXF flat patterns have small gaps, T-junctions and crossing lines, so the outline finder must tolerate large error allowances (default 0.5 mm, user adjustable).

Out of scope (V1): exact vector outlines of the filled region, area/volume readouts, depth shading, hatching patterns, dragging fills, regions that follow geometry edits by edge id (seeds are points), cut/CAM use. A fill is **a visual annotation only**; it is never cut geometry and never in the DXF (AGENTS invariant 5 spirit, ADR-037a).

## Decisions (pin in ADR-041)

| # | Decision |
|---|----------|
| 1 | **Method = raster flood fill**, pure stdlib, in new `annotate/regions.py` (no tk/ezdxf/reportlab/numpy). Rasterise the drawn geometry onto a `bytearray` grid with lines thickened to the gap tolerance, flood-fill from the seed. Gaps smaller than the thickness seal themselves; crossings/T-junctions/arcs need no special handling. |
| 2 | **Seeds are world points** (a deliberate, documented bend of invariant 3 — annotations only, never rules/export). A region callout stores `seeds: tuple[Pt, ...]`; the fill is recomputed from the **current** geometry (cache keyed by a geometry fingerprint + seed + gap). A seed that lands on a line, outside any bounded area, or in an area that is too large becomes an **orphan**: grey letter at the seed, status count, omitted from the PDF with a warning. |
| 3 | **Data model (additive, defaulted):** `Callout.kind` gains `"region"`; `Callout.seeds: tuple[Pt, ...] = ()`; `AnnotationSet.region_gap: float = 0.5` (mm, valid 0.05–5.0; out of range → clamped + warning on load). Region callouts have `arrows == ()` and always render with the Letters style (fill + letter at the seed; the note is the key); `style`/`tag` from ADR-040 apply to the letter. Sidecar stays `version: 1`; new keys optional on load, always written; strict validation (seeds: list of finite `[x, y]` pairs, ≤ 500 per callout). Pin the signatures in CONTRACTS §6. |
| 4 | **Algorithm parameters:** `cell = max(gap/2, sqrt(bbox_w*bbox_h / MAX_CELLS))` with `MAX_CELLS = 2_000_000`; if the cap forces `cell > gap/2` the effective gap grows and a warning string is returned. Grid padded 3 cells beyond the geometry bbox; a fill reaching the grid border = **unbounded → orphan**. Seed on a blocked cell: try the nearest free cell within 2 cells, else orphan. Arcs/circles flattened with chord error ≤ `cell/4` (own helper in `annotate/`, do not import `ui`). Dilation radius = 1 cell. Skipped entities: `PointEnt`, `TextEnt`, `PassThrough`. Dogbone arcs/throat segments ARE rasterised (it is the final geometry). |
| 5 | **Result = merged rectangles** in world units: scanline spans merged vertically (greedy) → `tuple[(x0, y0, x1, y1), ...]`. Cap 3000 rectangles per region: above it coarsen by doubling the merge tolerance, never fail. The fill stops ~one cell short of the line centre (documented, cosmetic). |
| 6 | **Performance gate:** default gap on `samples/base-rectangular-before-AI.DXF` and one larger sample must compute in **< 0.5 s per region** and a cached repaint in **< 20 ms**; geometry fingerprint = hash of quantised `(type, coords)` of the rasterised entities. LRU cache, 32 entries. If the gate fails at 2M cells, lower `MAX_CELLS` (log it), do not change the algorithm. |
| 7 | **Interaction (thin shell):** toolbar button **Pocket** = a sticky tool (stays armed until Esc / right-click / click again; strings in `ui/messages.py`, ASCII). While armed: plain click inside an area = new region callout (selected, next colour, letter assigned, auto-text `POCKET ___ DEEP`, note placed by `default_note_pos` from the seed); **Shift+click** inside another area = add a seed to the **selected** region callout (no selection → behaves as plain click); a seed whose area is already covered by that callout is a no-op with a status line. Armed Pocket takes precedence over feature picking. Unarmed behaviour of all existing tools is unchanged. Selecting a region callout: click its note or its letter; the selected callout's letters are selectable items (`kind="handle"`, `arrow_index = seed index`), Delete removes that seed, Reset arrow is a no-op. |
| 8 | **Gap control:** rail panel slider "Pocket gap (mm)" 0.1–2.0 (default 0.5), stored in the sidecar; dragging is one history push per burst (same pattern as text scale), recompute on release (live preview optional, must not stall: throttle). |
| 9 | **Rendering.** Screen: Tk has no alpha → merged rectangles as canvas items with `stipple="gray25"` (gray50 for the selected callout), tag `annot`, drawn **below** the geometry/notes; letter at the seed in the callout colour. PDF: `setFillAlpha(0.28)` rectangles in the print palette colour drawn **before** geometry strokes; letter via the Letters-mode PDF path; legend shows the letter; content bbox includes seeds. `deterministic=True` output stays byte-identical across runs. |
| 10 | **Auto-text / presets:** region callouts' `LINE_PRESETS`-style dropdown offers `POCKET ___ DEEP`, `POCKET THRU`, `CLEAR`, `REMOVE`; inch toggle uses ADR-040's hand-edit converter semantics (marked numbers only). `autotext` for kind `"region"` keeps non-blank text, else the first preset. |
| 11 | **Purity:** `dxf_io` unchanged and annotation-free (existing purity tests green); `annotate/regions.py` imports only stdlib + `geometry` + `annotate.model`; `ui/` holds no tolerances (the gap and cell logic live in `annotate/`). |

## API pins (A: `annotate/regions.py`)

```python
@dataclass(frozen=True)
class RegionFill:
    ok: bool                              # False = orphan
    rects: tuple[tuple[float, float, float, float], ...]   # world (x0, y0, x1, y1), Y-up
    reason: str = ""                      # "", "blocked", "unbounded", "too-large"
    warnings: tuple[str, ...] = ()

def geometry_fingerprint(primitives) -> int
def compute_region(primitives, seed: Pt, gap: float, *, max_cells: int = 2_000_000) -> RegionFill
def region_union(primitives, seeds, gap) -> tuple[RegionFill, ...]    # one fill per seed, deduped by covered area, cached
def region_label_point(seed: Pt, fill: RegionFill) -> Pt              # seed itself when ok (stable); documented
```

(Names are binding; additive helpers allowed if recorded in CONTRACTS §6.)

## Work breakdown (one session, checkpoint order)

1. **Docs:** ADR-041 in `DECISIONS.md`, short "Pocket regions" pointer in `ANNOTATE.md` (status v5), `ISSUES.md` row, session log. Confirm Letters mode is present (`Callout.style`, `Callout.tag`) — if not, STOP.
2. **Core (`annotate/regions.py` + model/sidecar fields + tests), headless:** rasteriser, flood fill, merge, cache, orphan reasons; model/sidecar additions; `autotext`/`hit` extensions. Run the performance gate here, before any UI.
3. **PDF (`pdf_io/export_pdf.py`):** fill rectangles under strokes, letters, legend, bbox, orphan warning; deterministic stays identical.
4. **UI:** FSM methods (`arm_pocket`, add seed, shift add, remove seed, set gap), overlay painter rectangles + letters, panel slider + preset dropdown, toolbar **Pocket** button (armed style reuses `AnnotateArmed.TButton`), `ui/messages.py` strings, `app.py` glue only if needed (key/focus guards already cover Entry/Text).
5. **Verify + log.**

## DoD (gates)

1. **Algorithm goldens (Tk-free):** rectangular pocket closed → one fill whose area matches within one cell ring; pocket with a **0.3 mm gap** and default 0.5 mm gap → fills; **2.0 mm gap** → `unbounded` orphan; pocket with an **island circle** → island excluded; **T-junction** and **crossing** outlines → fills; **arc-cornered (dogbone) pocket** → fills; circle interior → fills; seed on a line → nearest-free-cell rescue or `blocked`; click on the plate body outside pockets → legal region (documented), outside the part → `unbounded`.
2. **Multi-seed:** two seeds in different pockets → two fills in one callout; second seed in an already-covered pocket → no-op; remove one seed → other remains.
3. **Cap/perf:** `MAX_CELLS` cap behaviour + warning; rectangle cap; performance gate (decision 6) asserted with a generous bound and the measured numbers pasted into the log; cache hit on repaint; cache invalidated after a geometry change (apply a dogbone → fill recomputed, still ok).
4. **Model/sidecar:** round-trip with seeds + `region_gap`; old files load; every new validation case (bad seeds, non-finite, >500, bad gap clamp+warning, unknown kind) → `SidecarError` / warning, file untouched.
5. **PDF:** fill rects present before stroke operators, alpha set, letter text present (WinAnsi), legend letter, bbox includes seeds, orphan region warning + omitted, `deterministic` byte-identical, DXF purity tests green.
6. **UI (FSM Tk-free + Tk tests with TclError skip):** Pocket tool sticky arm/disarm (Esc, right-click, button), plain click = new callout (one push), Shift+click adds seed (one push), no-selection Shift+click = plain, armed precedence over feature picking and unarmed behaviour unchanged, letter hit selects `(cid, seed_idx)`, Delete removes one seed, gap slider = one push per burst + recompute, overlay draws stippled rects below geometry and survives redraw/zoom, mode exit restores bindings.
7. `pytest -q` green (the known intermittent Tcl skip excepted — report counts), `verify_m2`, `verify_gui --full --annotate` ALL PASS, `verify_annotate.py` still clean.
8. **Human check (user):** click inside a pocket → fill + letter; Shift+click two more pockets → same callout; widen/narrow the gap; drag the note; undo/redo; Apply a dogbone and see the fill follow; export PDF (fill visible under strokes, legend letter); reopen DXF → regions return; DXF in CAD viewer shows nothing.

## Risks / notes

- Fill edges are accurate to ~`cell` (0.25–0.5 mm by default): fine for highlighting, not for cut data. State this in the panel hint.
- Large parts: the `MAX_CELLS` cap coarsens the grid; the effective gap then grows (warned).
- Seeds are coordinates: a big geometry edit can move a pocket away from its seed (orphan, grey) — user re-clicks.
- Tk stipple is coarse; PDF is the faithful rendering.
- Cut list (in order): live gap preview → rectangle-cap coarsening → legend letter styling → inch preset behaviour → gap slider (fixed 0.5).

## Estimate

8–12 h (core 3–4, PDF 1–2, UI 3–4, verify 1).
