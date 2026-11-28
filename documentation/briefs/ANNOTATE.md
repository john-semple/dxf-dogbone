# Brief — Machining Annotations (callouts) + PDF export

> **Status: v5 (2026-11-27)** — A1/A2a/A2b implemented; **Letters mode (ADR-040)** implemented; **Pocket regions (ADR-041)** added, see "Pocket regions (v5, ADR-041)" at the end (newest wins on conflict).
> v1: user Q&A. v2: first independent review (ADR-038) + toolbar UI idea. **v3: second independent review (ADR-039)** — A2 split into A2a/A2b, toolbar view-compensation, PDF layout, validation, key/focus seams.
> Authority: ADR-037, amended by ADR-038, amended by ADR-039, amended by ADR-040, amended by **ADR-041** (newest wins on conflict).
> Session log (planning): `documentation/sessions/2026-11-27-ANNOTATE-plan.md`.
> Phases: **A1** headless core + PDF writer · **A2a** core UI (rail section, canvas overlay, glue) · **A2b** toolbar + PDF dialog + GUI drive. Each phase starts only when the previous one's gates are green.

**Cite:** this brief; ADR-037/038/039; ADR-004 (export purity), ADR-010/012/016(f) (eids, promoted composites), ADR-025/033(d) (mode isolation, REPLACEMENT bindings), ADR-027/029 (undo/redo, keep byte-unchanged); CONTRACTS §1, §3 (`prepare_export`), §5; AGENTS hard invariants.

**Out of scope (V1):** measured dimensions, tolerances / GD&T, multiple sheets or views, rich text, wrapped note boxes, callouts on dogbone features, annotations inside the DXF, leader elbows, fillable title-block templates, snippet chips (THRU, CSK, …), automatic note-overlap avoidance (placement is manual), **true-scale / multi-page printing** (V1 fits one page; the title block says `(fit)`), greyscale-distinct palettes (ordinal tags solve legibility instead).

---

## Problem

The operator hands a machinist a DXF with dogbones, but hole sizes, V-grooves and other per-feature instructions live in the operator's head or on a hand-marked printout. Marking them in the DXF risks shipping notes to the cutter. They want: click features, get arrows, write notes, move notes, colour-code, export a PDF.

## Goal

An **Annotate** mode on the existing canvas. Annotations are a separate layer (sidecar JSON), render on the canvas at all times (toggle), and export to a **PDF of the final dogboned geometry**. The dogboned DXF is byte-identical whether or not annotations exist.

---

## Where it lives in the UI

```text
┌ top strip:  File ▾   ✕                                                   ┐
├─────────────┬────────────────────────────────────────────────────────────┤
│ left rail   │ ┌ ANNOTATE TOOLBAR (only while Annotate mode is ON) ─────┐ │
│ (pinned:    │ │ [Add note][Add arrow][Add all Ø][Reset arrow][Delete]  │ │
│  Undo/Redo/ │ │ [Undo][Redo]                     Ø ° ± × ½ ¼ ¾        │ │
│  Revert)    │ └─────────────────────────────────────────────────────────┘ │
│ Folds       │                                                            │
│ Dogbone     │                    canvas                                  │
│ Tools       │                                                            │
│ Annotate ◄──┤  (collapsible, starts COLLAPSED, expands on mode entry:    │
│  (bottom)   │   toggle, note text, presets, colour swatches, text size,  │
│             │   show/inch checkboxes, Export PDF…)                       │
├─────────────┴────────────────────────────────────────────────────────────┤
│ mouse readout            summary                         [Export DXF…]   │
│ status line                                                              │
└──────────────────────────────────────────────────────────────────────────┘
```

Rail order in code today is **Folds / Dogbone / Tools** (`app.py`); Annotate is appended **below Tools**. Not a dropdown (the Tools column is buttons, ADR-035).

- **Toolbar** = a horizontal strip directly above the canvas, **shown only while Annotate mode is ON**. Left = actions, right = symbols (user UI idea 2026-11-27).
- **Export PDF…** lives in the Annotate rail section (user ruling); **Export DXF** stays in the bottom bar / File menu, untouched.

---

## Locked decisions

| # | Decision |
|---|----------|
| 1 | Annotations are **not** in `ModelState`, snapshots, or DXF export (ADR-037a). Test pins byte-identical DXF with/without annotations. |
| 2 | Targets by **eid**. Line arrows store the clicked entity's `members[0] if members else eid` (no promotion at click). Resolution = direct eid → `Seg.members` → strip ONE `promoted-` then retry **both** → type check → `chain_run` → canonical ends (ADR-039g). Orphan otherwise. |
| 3 | Own history (`AnnotationHistory`). Mode ON: Ctrl+Z/Y + toolbar Undo/Redo act on it; pinned geometry Undo/Redo/Revert + Apply All are **disabled** via one `App._sync_history_buttons()` installed as `stack.on_change` in **both** `_ensure_workflow` and `_retarget_model` and called on mode enter/exit (ADR-039e). |
| 4 | Sidecar `<dxf-stem>.annot.json`, `version: 1`, atomic write, `SidecarResult(aset, warnings)`, **strict validation** (ADR-039i). Text edits flush at burst end only. Load warnings/errors → status/toast, never a modal. |
| 5 | **reportlab** PDF; geometry from `prepare_export(...)` on a deep copy → PDF = exported DXF geometry (ADR-038f). |
| 6 | Own tkinter interaction; panel text widget; `Viewer` overlay-painter hook (single `canvas_view.py` edit). |
| 7 | Colour = palette index 0..7; **plus an ordinal tag `#n` per callout** (list order, 1-based) drawn on the note box and in the legend so greyscale prints stay readable (ADR-039h). Screen hex in `ui/theme.py`; print RGB float tuples in `pdf_io/`. |
| 8 | World-unit text: `H = max(geom_w, geom_h, 1.0)/60 × text_scale` from the geometry bbox only; arrowhead `0.9·H`. |
| 9 | Auto-text, always editable; formats pinned (ADR-038l). Known limit: pinned line arrows keep their *fractional* `t` when a line's length changes (trim/extend/dogbone) — documented, not fixed. |
| 10 | PDF: Letter default, A4 / Tabloid / A3, orientation auto, title block + legend as **separate non-overlapping strips** (ADR-039f). |
| 11 | Symbols limited to WinAnsi (cp1252); `sanitize_winansi` runs on callout text **and DXF MTEXT** in the PDF. |
| 12 | Toolbar show/hide **compensates the view** so the drawing does not move in the window (ADR-039a). |

### Agent defaults (also locked; user may reverse later)

- Palette = 8 colour-blind-safe hues; screen palette for the dark canvas, darker print palette for white paper.
- **Pick rule (two-tier):** tier 1 direct hit within `eps_pick` of a curve (CIRCLE rim > ARC > LINE > POINT; ties by distance, then first-wins); tier 2 (no direct hit) inside a CIRCLE (`d < r − eps_pick`), smallest wins. Dogbone arcs/throat segs and `exclude_eids` never picked.
- Handle > note > leader hit priority; handles only for the *selected* callout.
- Leader = straight segment from the note-box edge nearest the target to the anchor; filled-triangle arrowhead.
- Anchor `None` (auto): circle/arc → rim point toward the note; line → nearest point on the run. Dragging an arrowhead pins it; **Reset arrow** clears it.
- Highlight: circle → ring (2 px / 0.6 mm); line → full run overlay (3 px / 0.8 mm); arc → overlay along the arc; point → small ring.
- Text-scale slider 0.5–3.0, default 1.0, in the sidecar.
- PassThrough not drawn in the PDF; export warns with the count.
- New DXF / close / clear-session clears the in-memory set and loads that file's sidecar if present; with `source_path is None`, Annotate entry / sidecar save / PDF export are refused with a toast.
- Callouts on session-minted `n<seq>` entities (`complete_circle` / fillet / bridge) orphan when the original DXF is reopened — documented.
- Empty-text callouts legal on screen (dashed placeholder, min width `4·H`); omitted from the PDF with a warning count.
- Notes dragged far from the part enlarge the PDF content bbox (the page scale shrinks); documented, placement is the user's.
- **Annotate entry cancels any in-progress corner pick** (hides `workflow._dock`, restarts to PICK_EDGE1 via the same routine Esc uses; queued corners kept). Fold/Trim entry behaviour is untouched (`test_ui_escape` pins it).

---

## Data model (A1 pins in CONTRACTS)

```python
# annotate/model.py  (stdlib + geometry only)
PALETTE_SIZE = 8

@dataclass(frozen=True)
class Arrow:
    target_eid: str             # lines: clicked.members[0] if clicked.members else clicked.eid
    target_kind: str            # "circle" | "arc" | "line" | "point"
    anchor: float | None = None # circle/arc: angle_deg on rim; line: t in [0,1] along the CANONICAL run; None = auto
    hint: Pt | None = None      # last-known anchor (orphan display ONLY; never logic)

@dataclass(frozen=True)
class Callout:
    cid: str                    # "c<seq>"
    kind: str                   # "hole" | "arc" | "line" | "point" | "free"
    text: str
    text_auto: bool
    note_pos: Pt                # world; TOP-LEFT of the note box (Y-up)
    color_idx: int              # 0..PALETTE_SIZE-1
    arrows: tuple[Arrow, ...]

@dataclass
class AnnotationSet:
    callouts: list[Callout] = field(default_factory=list)
    next_seq: int = 1
    text_scale: float = 1.0
    show_inch: bool = False

class AnnotationHistory:        # deep-copy snapshots; push-before-mutate; push clears redo
    def __init__(self, aset: AnnotationSet) -> None
    def push(self) -> None
    def undo(self) -> bool
    def redo(self) -> bool
    can_undo / can_redo
```

```python
# annotate/resolve.py  (geometry only)
@dataclass(frozen=True)
class ResolvedTarget:
    ok: bool                    # False = orphan
    kind: str
    geom: Seg | Arc | Circ | PointEnt | None   # lines: the FULL resolved run Seg, canonical a->b

def canonical_run_ends(a: Pt, b: Pt, eps: float = EPS_COINCIDE) -> tuple[Pt, Pt]
    # MIRROR geometry/runs.py's canonical-direction rule (dominant axis with
    # eps_snap = eps*1e-6*max(1, span)); tie -> x then y. Golden: a 45-degree line and the same
    # line with 1-ULP endpoint perturbation give the same order.

def resolve_arrow(primitives, arrow, *, eps_coincide: float = EPS_COINCIDE) -> ResolvedTarget
    # 1 direct eid  2 Seg whose .members contains eid
    # 3 strip ONE leading "promoted-" and retry steps 1 AND 2
    # 4 found entity's type must equal target_kind else orphan
    # 5 lines: chain_run(primitives, found, eps_coincide) -> full run -> canonical_run_ends

def target_at(primitives, p_world, eps_pick, *, exclude_eids=frozenset()) -> Arrow | None
    # two-tier pick; line arrows store the RAW clicked entity's members[0]/eid (no promotion here)

def matching_circle_eids(primitives, ref_eid: str, *, eps: float = EPS_COINCIDE,
                         exclude_eids=frozenset()) -> list[str]
    # same-diameter circles: abs(2*c.r - 2*ref.r) <= eps; document order; used by "Add all Ø"
    # (geometry tolerance lives here, not in ui/ — ADR-006). ref must resolve (orphan -> []).

def anchor_point(rt, anchor, toward: Pt) -> Pt
    # toward == center -> angle 0, STILL span-clamped for Arc; PointEnt ignores anchor
def anchor_param_from_point(rt, p: Pt) -> float                # PointEnt -> 0.0
def text_height(geom_bbox, text_scale: float) -> float          # max(w, h, 1.0)/60 * scale
def note_box(callout, text_h, width_fn) -> tuple[float, float, float, float]
    # lines = text.split("\n")  (so "" -> [""], never []); Y-up: x0 = pos.x; y1 = pos.y; y0 = y1 - h
    # h = n*1.25*H + 0.6*H;  w = max(max(width_fn(l) for l in lines) + 0.6*H,  4.0*H if text == "" else 0)
def box_edge_point(box, toward: Pt) -> Pt     # toward == box centre -> middle of the right edge
def default_note_pos(rt, bbox, text_h, note_w: float) -> Pt
    # away from centroid ~6H; if direction.x < 0 shift left by note_w (top-left anchor); centroid==target -> +x

# annotate/hit.py   (geometry only; eps in world units)
def hit_test(aset, primitives, p_world, eps_world, text_h, width_fn, *,
             selected_cid: str | None = None) -> Hit | None
    # Hit(kind="handle"|"note"|"leader", cid, arrow_index|None); handle > note > leader; handles only for selected_cid

# annotate/autotext.py
MM_PER_IN = 25.4
SYMBOLS: tuple[tuple[str, str], ...]     # (glyph, tooltip): Ø, °, ±, ×, ½, ¼, ¾ — every glyph .encode("cp1252")
def fmt_mm(v) -> str                     # 3 decimals, trailing zeros stripped: 6.35, 10, 3.175
def fmt_in(v_mm) -> str                  # v/25.4, 3 decimals, zeros kept, leading 0 dropped: .250, 1.250
def hole_text(diameters_mm, *, show_inch: bool, eps: float = EPS_COINCIDE) -> str
def arc_text(r_mm, *, show_inch: bool) -> str
LINE_PRESETS: tuple[str, ...]
def autotext(callout, resolved, *, show_inch: bool, eps: float = EPS_COINCIDE) -> str
    # zero RESOLVED targets (free note / all orphans) -> returns callout.text UNCHANGED.
    # Deleting an arrow regenerates auto text only while >=1 resolved target remains; kind is never changed.
def sanitize_winansi(text: str) -> tuple[str, int]   # ⌀->Ø, ≤->"<=", ≥->">=", →->"->"; other non-cp1252 -> "?"; (clean, n)

# annotate/sidecar.py (stdlib json)
@dataclass
class SidecarResult:
    aset: AnnotationSet
    warnings: list[str]
def sidecar_path(dxf_path: Path) -> Path
def save_sidecar(path: Path, aset: AnnotationSet, *, dxf_path: Path) -> None   # atomic temp + replace
def load_sidecar(path: Path, *, dxf_path: Path | None = None) -> SidecarResult # raises SidecarError
class SidecarError(Exception): ...
```

**`load_sidecar` validation (ADR-039i) — every failure is a clean `SidecarError`, file never overwritten:** size > 5 MB; `OSError` / `UnicodeDecodeError` / `JSONDecodeError`; `json.loads(..., parse_constant=<raise>)` so `NaN` / `Infinity` are rejected; root not a dict / missing keys / wrong field types; any non-finite float; `color_idx` not an `int` in `0..PALETTE_SIZE-1`; unknown `kind` / `target_kind`; duplicate `cid`; > 5000 callouts. Soft fixes with a returned warning: `text_scale` outside `[0.5, 3.0]` → clamped; `next_seq` ≤ max numeric `c<n>` → raised to `max+1`; `dxf_name`/`dxf_size` mismatch → warning only.

```python
# pdf_io/export_pdf.py  (may import reportlab, geometry, model, annotate, dxf_io.export;
#                        never tkinter, never ezdxf directly — transitive via dxf_io.export accepted)
@dataclass
class PdfResult:
    written: bool
    warnings: list[str]   # prepare_export warnings, orphans, empty notes, unsupported entities, sanitized glyphs
    page: str
    scale_label: str      # "1:2.5" (s<1)  "2.5:1" (s>1)  "1:1"; 3 s.f.; title block prints "Scale 1:2.5 (fit)"

def export_pdf(state, aset, out_path, *, title: str, page: str = "letter",
               remove_watermark: bool = True, show_legend: bool = True, show_title_block: bool = True,
               today: date | None = None, deterministic: bool = False) -> PdfResult
    # prepared = prepare_export(state, remove_watermark=...); geometry AND arrow resolution use prepared.state.primitives
    # READ-ONLY on state and aset. Empty drawable geometry -> written=False + warning.
    # deterministic=True -> Canvas(invariant=1, pageCompression=0) (byte-identical across runs; probed).
```

**PDF layout (ADR-039f):** margin 12 mm. **Bottom bands, top to bottom of the reserved area:** *Legend strip* (only if `show_legend` and ≥ 1 non-empty callout) directly above the *Title-block strip* (only if `show_title_block`, **18 mm** high: part name, date, `mm`, `Scale 1:N (fit)`). Legend: `cols` = 3 landscape / 2 portrait; rows = `min(8, ceil(n/cols))`; height = `rows × 4.5 mm + 4 mm`; each entry = colour swatch + `#n` + first note line truncated **by measured width** (`stringWidth` at 7 pt) with ASCII `...`; capacity `cols × 8`, overflow → last cell `+N more`. Either flag off → that band is absent (both off → full page). `fit_rect = page − margins − legend_h − title_h`. Orientation chosen from the content bbox aspect (computed before the bands). Content bbox = geometry bbox ∪ note boxes ∪ arrow anchors ∪ **TextEnt extents** (anchor + `0.6·h·len`), +3 % padding; `s = min(avail_w/bw, avail_h/bh)` with `bw`/`bh` ≥ 1e-6; world Y-up = PDF Y-up. Line weights on paper: geometry 0.25 mm, leaders 0.35 mm, highlights per defaults. MTEXT at char height 2.5 (`dxf_io/export.py::_build_doc`), split on `\n`; POINT = 1.5 mm-paper crosshair.

**PDF text/curve pins (ADR-039k):** standard Helvetica (WinAnsi bytes: `Ø` → `\330`, `°` → `\260`; parentheses in `(Ø.250")` are escaped `\(` `\)` in the stream — tests account for both). `sanitize_winansi` on every drawn string including DXF MTEXT (reportlab does NOT raise on `⌀`/`≤`/`→`; it silently falls back to ZapfDingbats/Symbol and draws a black box). Note-box width in the PDF = `pdfmetrics.stringWidth(line, "Helvetica", H)` (world mm, linear — no paper scale involved, so `note_box → content bbox → s` has no circularity). ARC sweep = `(end_deg − start_deg) % 360`, and ≈0 → 360 (matches `canvas_view.flatten_arc`); `canvas.arc` extent is CCW in Y-up (probed). Each callout draws its `#n` tag (list order) at the note box's top-left outside corner and in the legend.

**Sidecar JSON shape (version 1):**

```json
{ "version": 1, "dxf_name": "part.dxf", "dxf_size": 12345,
  "text_scale": 1.0, "show_inch": false, "next_seq": 4,
  "callouts": [ { "cid": "c1", "kind": "hole", "text": "4X Ø6.35 THRU", "text_auto": true,
                  "note_pos": [10.0, 20.0], "color_idx": 0,
                  "arrows": [ { "target_eid": "8A", "target_kind": "circle", "anchor": null, "hint": [1.0, 2.0] } ] } ] }
```

Deleting the last callout keeps an empty sidecar (never deletes the file).

---

## Annotate toolbar (A2b; its logic is built and tested headless in A2a)

New owner file `ui/annotate_toolbar.py` — a **thin shell**: every button calls a method on the A2a `AnnotateFSM` (`arm_note`, `arm_arrow`, `add_all_matches`, `reset_arrow`, `delete_selected`, `undo`, `redo`, `insert_symbol`). A `ttk.Frame` packed **directly above the canvas** when Annotate mode turns ON, `pack_forget` when OFF (any path: toggle, `N`, Esc-exit, sibling force-exit, clear session).

**View compensation (ADR-039a).** Packing a strip above the canvas moves the canvas's top edge down in window space while `ViewTransform` is relative to the canvas top-left, so the drawing would visibly jump. On show/hide the glue: records `before = canvas.winfo_rooty()`; packs/forgets; `update_idletasks()`; `delta = canvas.winfo_rooty() − before`; then `canvas.move("all", 0, -delta)` and `viewer.transform = viewer.transform.panned_by(0, -delta)` (the same two calls `Viewer._on_drag` makes). Result: `scale` unchanged, and any world point keeps its **root-window** pixel position. The canvas just gets shorter/taller at the top.

Widgets: `ttk.Button` with `takefocus=False`; armed state = a new `AnnotateArmed.TButton` style (accent fill, mirroring the `FoldMode.TButton` precedent in `ui/theme.py`); `RoundedButton` is not used (no disabled/selected state). Hover hint = `<Enter>`/`<Leave>` writing to the status var directly (`ToolsPanel._show_hint` is a panel-pack helper, not a hover pattern). Strings in `ui/messages.py`, colours from `ui/theme.py`.

**Left group — actions** (left → right):

| Button | Behaviour | Enabled when |
|---|---|---|
| **Add note** | Arms a one-shot: next canvas click places a **free note** (`kind="free"`, empty text, next colour) there, selects it, focuses the panel text widget. Esc / right-click disarms. | always (in mode) |
| **Add arrow** | Arms a one-shot: next click on a feature adds an arrow to the **selected** callout (Shift+click remains the shortcut). A different target kind than the callout's sets `text_auto` False (text kept). Esc / right-click disarms. | a callout is selected |
| **Add all Ø** | `matching_circle_eids(...)` from the callout's first *resolved* circle arrow; adds arrows for eids not already targeted; `text_auto` regenerates (`4X Ø6.35 THRU`). One history push. No-op (disabled) if that arrow is an orphan. | selected callout has a resolved circle arrow |
| **Reset arrow** | Clears the pin on the selected arrow. | an arrow handle is selected and pinned |
| **Delete** | Selected arrow if a handle is selected, else the selected callout (same as `Del`). | a callout or arrow is selected |
| **Undo / Redo** | Annotation history only. | `can_undo` / `can_redo` |

An armed button shows the armed style; the status line states what the next click will do (strings pinned in `ui/messages.py`).

**Right group — symbols:** `Ø  °  ±  ×  ½  ¼  ¾` (`SYMBOLS`, tooltips Diameter / Degree / Plus-minus / Times / one-half / one-quarter / three-quarters). A click inserts the glyph at the caret of the panel's note `Text` widget (`insert(INSERT, glyph)`), then returns focus to it; the first insertion clears `text_auto` and joins the current edit burst. Disabled with no selected callout.

---

## Interaction spec (A2a unless noted)

**Entry:** collapsible rail section **Annotate** (starts collapsed; expands on mode entry), toggle button + `N` key. Entering Annotate force-exits fold / trim / extend / complete / radius (and vice-versa) via the sibling-exit path, **and cancels any in-progress corner pick** (see defaults). **Two-level Esc is NEW and Annotate-only:** level 1 = disarm / clear selection / flush any text burst / take focus off the `Text` widget; level 2 = exit the mode.

**Esc / Delete seams (ADR-039d):** there is **no** `<Escape>` or `<Delete>` binding on the canvas. `<Delete>` is bound on `root` only, guarded (focus guard + Annotate-mode-ON). `App._on_escape` delegates to Annotate's two-level Esc first when the mode is ON (so one press never fires twice). The focus guard treats `ev is None` as *not* a text widget (existing tests call `_on_undo_key()` / `_on_escape(None)` with no event).

**Canvas bindings while the mode is ON (REPLACEMENT, restored on exit):** B1 press/motion/release (5 px drag threshold; empty-canvas drag pans like the Viewer); **all three** Shift sequences (`<Shift-ButtonPress-1>`, `<Shift-B1-Motion>`, `<Shift-ButtonRelease-1>`, `fold_panel` precedent); B2 press/motion/release pan (trim-panel precedent); `<Button-3>` (disarm / clear; consumed so it cannot reach the hidden corner workflow); `<Return>` (consumed). Wheel stays the Viewer's. Shift+click bypasses `hit_test` and goes straight to `target_at`.

**Keyboard-focus guard:** root bindings `<t>/<T>`, `<n>/<N>`, `<Delete>`, `<Control-z>/<Z>`, `<Control-y>/<Y>` ignore events whose widget is a `tk.Entry`, `ttk.Entry`, `ttk.Combobox` or `tk.Text` (also fixes the existing `t`/`Ctrl+Z` hazard).

**Note text widget:** `tk.Text(undo=True, autoseparators=True)`; **`edit_reset()` after every programmatic load** (selection change) so Ctrl+Z can never revert into another callout's text. Inside it Ctrl+Z/Y are the widget's own (the class binding runs; the root guard returns).

**Always-on rendering:** an overlay painter (registered once via the new `Viewer` hook) draws all callouts when "Show annotations" is checked (default ON), mode active or not. Items carry tag `annot`, rebuilt every `redraw()`; during a drag only tag `annot` is repainted.

**Fonts:** canvas annotation text uses a pixel-sized font `-clamp(round(H × view_scale), 4, 200)`; `width_fn(s) = font.measure(s)/view_scale` (world mm).

**Add (nothing armed):** click a feature → new callout with one arrow, auto-text, `default_note_pos`, next unused colour, selected. One history push.

**Move note:** press+drag on the note body → live `note_pos`; auto-anchored arrows re-slide; release = one push (press without drag = select only).

**Edit arrows:** the selected callout shows a handle at each arrowhead. Drag along its target slides + pins; released over a different feature **retargets**; click-without-drag selects `(cid, arrow_index)` for `Delete`/`Reset arrow`. Zero-arrow callouts are legal.

**Text-edit history (coalescing):** first keystroke/symbol of a burst pushes ONE snapshot and updates text live; the burst ends on FocusOut, selection change, mode exit, export, or Esc level 1; the sidecar is written at burst end — never per keystroke.

**Rail panel (Annotate section):** note text widget; preset dropdown (line kind); 8 colour swatches; text-scale slider; "Show annotations" checkbox; inch-alt checkbox (toggle regenerates every `text_auto` callout, one push); **Export PDF…** (A2b). Action buttons live in the toolbar (A2b); in A2a the FSM methods are reachable by Shift+click, `Del`, Ctrl+Z/Y and headless tests.

**Pinned geometry buttons while the mode is ON:** `App._sync_history_buttons()` greys Undo/Redo/Revert/Apply All; installed as `stack.on_change` in both `_ensure_workflow` and `_retarget_model` and called on enter/exit; on exit it restores via `workflow._notify_queue()`. `ui/apply_panel.py` untouched.

**Status / toasts:** pinned ASCII strings in `ui/messages.py` (implementing session pins and asserts them): orphan count; armed-button prompts; sidecar warning/refusal; read-only-folder save failure; PDF written/warnings; reportlab-missing message `PDF support (reportlab) is not installed. Run: pip install -r requirements.txt` (the old "run run.bat" wording is void — see run.bat below).

**PDF export dialog (A2b):** new `ui/export_pdf_dialog.py`, modelled on `ui/export_dialog.py` (`tk.Toplevel`, `grab_set` / `wait_window`): folder + Browse, filename (default `<dxf stem>_machining.pdf`), page combobox, title-block / legend / watermark (default ON) checkboxes, overwrite confirm, empty-name guard, last folder via `app.export_dir`. `pdf_io` imported lazily in the click handler.

---

## Pipeline

```text
open DXF ──► load model ──► load_sidecar(<stem>.annot.json, dxf_path) ──► AnnotationSet (+warnings → status)
                                   │
Annotate mode edits ──► AnnotationHistory.push ──► mutate AnnotationSet ──► save_sidecar (burst end)
                                   │
geometry edits (Apply/Undo/Revert) ──► ModelState changes ──► overlay re-resolves arrows by eid
                                   │
Export PDF ──► export_pdf(state, aset): prepare_export (deep copy) ──► PDF
Export DXF ──► (annotations never consulted; dxf_io never imports annotate)
```

---

## Phase A1 — headless core + PDF writer (~5–8 h)

**Owns:** `annotate/` (new: `model`, `resolve`, `hit`, `autotext`, `sidecar`, `__init__`), `pdf_io/` (new), `tests/test_annotate_*.py`, `tests/test_pdf_io_*.py`, `tests/test_architecture_import_matrix.py` (add `reportlab` to `BANNED`; `annotate` joins the pure set; assert `dxf_io/` and `ui/` do not import reportlab directly and `pdf_io/` imports neither tkinter nor ezdxf directly; `dxf_io` does not import `annotate`), `requirements.txt` (pin reportlab), **`run.bat`**, **`tools/verify_annotate.py`**, CONTRACTS section for `annotate/` + `pdf_io/` + §5 row, M-ANNOTATE A1 row, session log.

**`run.bat` (ADR-039c):** on the "Reusing existing venv" branch add a fast check `.venv\Scripts\python.exe -c "import ezdxf, reportlab" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet`, so existing venvs pick up new requirements without a launch failure. Keep every other line of `run.bat` as is.

**Do not touch:** `dxf_io/`, `rules/`, `model/`, `ui/`, `app.py`, `geometry/` (gap → STOP, log).

**First step:** `pip install reportlab` into the project venv (planning probes, 2026-11-27, Python 3.14.6: `reportlab 5.1.2` + `pillow 13.0.0` + `charset_normalizer` resolve as wheels, no numpy). Pin installed versions in `requirements.txt`; failure → **STOP**, log.

**A1 DoD (gates):**

1. `resolve_arrow`: plain eid; member eid → composite after a real `Model.apply_corner` (sample-corner fixture; `Seg.members` retention confirmed by two reviews, the test pins it); Undo-restored plain members → same full run and same `t`; stored `promoted-*` eid resolves via the strip-and-retry-both step (incl. `"promoted-m1"` when `m1` was merged under `promoted-m0`); unpromoted multi-segment run → full run; kind mismatch → orphan; missing → orphan.
2. `target_at`: tier-1 priorities; tier-2 interior pick; LINE inside a big CIRCLE pickable by direct hit; smallest containing circle; `exclude_eids`; stores raw `members[0]/eid`; miss → `None`. `matching_circle_eids`: diameter tolerance via `abs(2r−2r')`, excludes honoured, orphan ref → `[]`.
3. `canonical_run_ends` incl. the 45° / 1-ULP golden; `anchor_point` auto/pinned for circle / arc (span-clamped **including** the zero-vector fallback) / line; `anchor_param_from_point` round-trip.
4. `note_box` (empty text, multi-line, Y-up), `box_edge_point` (centre fallback), `default_note_pos` (left shift), `hit_test` priority + `selected_cid`.
5. Auto-text goldens: single hole, `4X`, mixed diameters, arc `R`, inch alt, `fmt_mm`/`fmt_in`, presets; `autotext` with zero resolved targets keeps text; `SYMBOLS` cp1252; `sanitize_winansi` table.
6. `AnnotationHistory` undo/redo/push-clears-redo/deep-copy isolation.
7. Sidecar: round-trip; atomic write; **every validation case above** (NaN/Infinity, bad types, color_idx range, duplicate cid, next_seq collision fix + warning, size cap, bad version, malformed/non-dict JSON, name/size mismatch warning); file never overwritten on refusal.
8. DXF purity (byte-identical export with/without a non-empty `AnnotationSet`; AST: `dxf_io` has no `annotate` import).
9. `export_pdf` (deterministic): `%PDF`; 1 page; ASCII part of each note **and** `\330` for `Ø` (not UTF-8), escaped parentheses handled; `#1` tag present; a stroke per primitive kind; **ARC with `end < start` sweeps the correct side**; MTEXT with `⌀` sanitized (no ZapfDingbats font resource in the PDF); orphan / empty-note / PassThrough / sanitized-glyph warnings; late-designated fold trimmed exactly as in the exported DXF; legend: no overlap with the title block in portrait **and** landscape, `+N more` for ≥ 25 callouts, both-flags-off bands absent; `scale_label` s<1 / s>1 / s=1; empty geometry → `written=False`; byte-identical across two runs; state/aset deep-equal before/after; Letter/A4/Tabloid/A3 MediaBox.
10. `run.bat` change verified by reading + a dry execution of the new line against the venv; `pytest -q` green; `verify_m2` / `verify_gui` unchanged-green.

**A1 manual check:** `tools/verify_annotate.py` builds annotations on `samples/base-rectangular-before-AI.DXF` (two holes in one callout, one line) and writes a PDF; prints path + warnings. Human glance: orientation, colours, `#n` tags, legible `Ø`, arrows land on features.

---

## Phase A2a — core UI (~6–8 h) — starts only when A1 is green

**Owns:** `ui/annotate_fsm.py` (canvas-free core incl. arm/add/delete/reset/add-all/insert-symbol/undo methods), `ui/annotate_panel.py` (rail section + canvas bindings shell), `ui/canvas_view.py` (**overlay-painter hook only**: `add_overlay_painter` / `remove_overlay_painter`, called at the end of `redraw()`), `ui/theme.py` (`annot_0..7`, `annot_ghost`, `annot_selected`), `ui/messages.py`, `app.py` glue (sidecar load/save, mode enter/exit incl. cancel-corner-pick, key-focus guard, `_sync_history_buttons`, Esc/Delete seams, `N` key), `tests/test_ui_annotate_*.py`, **`tests/test_ui_collapsible.py`** (update both assertions for the 4th section: rail order, overflow test collapses Annotate too), **`tests/test_theme.py`** (add the missing `try/except tk.TclError → pytest.skip` guard to `test_theme_apply_runs_on_throwaway_root` — that guard only), M-ANNOTATE A2a row, session log.

**Do not touch:** `annotate/` / `pdf_io/` public signatures (any change needs an ADR), `dxf_io/`, `rules/`, `model/`, `geometry/`, `ui/workflow.py`, `ui/apply_panel.py`, `ui/fold_panel.py`, `ui/trim_panel.py`, `ui/tools_panel.py` beyond the sibling-exit wiring.

**A2a DoD (gates):**

1. FSM tests (Tk-free): add by click; Shift+click arrow (bypasses hit_test); `arm_note`+click; `arm_arrow`+click; drag note (one push on release, none on press-only); drag handle slides + pins; retarget on drop; delete handle / callout; reset arrow; add-all (dedupe, orphan no-op); auto-text stops after manual edit; palette wraps after 8; ordinal tags follow list order; text-edit burst = one push, sidecar written at burst end only; `insert_symbol` clears `text_auto`.
2. **History routing:** mode ON → Ctrl+Z/Y act on annotation history only; pinned geometry Undo/Redo/Revert/Apply All disabled and **stay disabled** across `stack.on_change`, `open_path`, `clear_session`, `_retarget_model` (both `on_change` sites covered); mode OFF → geometry undo byte-unchanged (ADR-027/029 tests green), button states restored.
3. **Key/focus seams:** typing `T`, `N`, Delete, Ctrl+Z in the note `Text` / diameter entry toggles nothing; `ev is None` calls (existing tests) still work; one Esc never double-fires; Delete deletes once; Text undo cannot cross callouts (`edit_reset`).
4. Mode isolation both ways; bindings (B1, all Shift sequences, B2, Button-3, Return) restored on exit; Annotate entry cancels an in-progress corner pick and hides the dock card, queue kept; Fold/Trim entry behaviour unchanged (`test_ui_escape` green).
5. Overlay survives programmatic redraw + wheel zoom; hook removal restores plain `redraw()`; drag repaints only tag `annot`.
6. Apply-a-dogbone → line arrow still resolves; orphan styling only after a true deletion; Undo restores a non-orphan arrow with the same `t`.
7. Sidecar written after committed edits; reopen restores; unknown/invalid sidecar → refusal in status, not overwritten, **no modal** (`open_path` tests do not hang); `source_path is None` guard.
8. `test_ui_collapsible` updated and green; Tk tests: single root per module, `try/except TclError → skip` (pattern from `tests/test_ui_escape.py`); FSM tests Tk-free.
9. `pytest -q` green; `verify_gui --full` / `verify_m2` unchanged-green.
10. **Human smoke (user):** click a hole → arrow + note appear; Shift+click a second hole joins it; drag the note; type and edit text in the panel; change colour; Del; Ctrl+Z; close/reopen DXF → annotations return.

---

## Phase A2b — toolbar + PDF dialog + GUI drive (~4–6 h) — starts only when A2a is green

**Owns:** `ui/annotate_toolbar.py`, `ui/export_pdf_dialog.py`, `ui/theme.py` (toolbar keys + `AnnotateArmed.TButton`), `ui/messages.py`, `app.py` glue (toolbar show/hide **with view compensation**, Export PDF handler + lazy import + missing-package message), Export PDF button in the rail panel, `tools/verify_gui.py` (`--annotate` drive), `tests/test_ui_annotate_toolbar*.py`, `tests/test_ui_export_pdf_dialog.py`, M-ANNOTATE A2b row, session log.

**A2b DoD (gates):**

1. **Toolbar:** shown on mode ON, hidden on every exit path; **`viewer.transform.scale` unchanged and a world point's root-window pixel position unchanged (±1 px) across show and hide**; buttons call only FSM methods; enable/disable per the table; Add note / Add arrow arm and disarm (Esc, right-click, one-shot); armed style applied; symbols insert at the caret, return focus, clear `text_auto`, disabled with no selection; hover hints write to the status var.
2. **PDF dialog:** defaults, overwrite confirm, empty-name guard, cancel, `export_dir` persistence, page/checkbox plumbing into `export_pdf`; reportlab-missing path shows the pinned message (simulated `ModuleNotFoundError`); success toast with path + warnings.
3. `verify_gui --annotate`: synthetic click on hole A, **Shift+click** hole B (one 2-arrow callout), click a line (second callout), drag one note, export PDF → file exists, warnings empty; `verify_gui --full` / `verify_m2` unchanged-green; `pytest -q` green.
4. **Human checklist (user confirms):** toolbar appears/hides without the drawing moving; symbol buttons insert at the cursor; arrows land on clicked holes; notes drag smoothly; leader/note/target colours match; `#n` tags readable; colours readable on the dark canvas and on paper (try greyscale print); PDF layout matches the screen closely; legend and title block do not collide; Esc behaviour; annotations survive Apply dogbone / Undo / reopen; the dogboned DXF opened in the CAD viewer shows **no** annotations.

---

## Letters mode (v4, ADR-040)

Per-callout option for features that would otherwise need many arrows (folds, repeated holes): coloured highlight + a **letter** on each target, **no leader and no arrowhead**; the note box is the key.

- **Model:** `Callout.style` (`"arrow"` default | `"letters"`) and `Callout.tag` (`None` = auto; else 1–3 chars, cp1252, no control chars). Sidecar still `version: 1`; both keys always written, optional on load, strictly validated.
- **Labels:** auto `A…Z, AA, AB…` by position among letters-mode callouts (list order); `tag` overrides (duplicates OK); arrow callouts keep `#n`. The note box's corner tag and the PDF legend show the letter in letters mode. Note text is never altered.
- **Geometry** (`annotate/letters.py`, screen + PDF identical, world units, `H`): circle → just outside the rim toward the note (+x if undefined); line → run midpoint + left normal × `1.0·H`; arc → arc midpoint radially outward; point → up-right. Orphan → drawn at `hint`, grey (PDF omits orphans as today). Pinned anchors are ignored but kept (switching back restores leaders). PDF content bbox includes the letters.
- **Interaction:** panel "Show as: Arrows / Letters" radios + Tag entry (letters only, 3-char limit) + "Letters for all" button; each is one history push. Letters mode: no arrow handles; each letter is the selectable item (`Hit("handle", cid, arrow_index)`), Delete removes that target, Reset arrow disabled, no drag-sliding. Shift+click and "Add all holes" work in both styles.
- **Out of scope:** pocket/region highlighting, dragging letters.

## Pocket regions (v5, ADR-041)

Click-to-fill pocket highlighting layered onto Letters mode (`documentation/briefs/ANNOTATE-REGIONS.md` is the binding spec; ADR-041):

- **Model & sidecar (`annotate/model.py`, `annotate/sidecar.py`):** `Callout.kind` adds `"region"`; `Callout.seeds: tuple[Pt, ...] = ()`; `AnnotationSet.region_gap: float = 0.5` (valid `0.05..5.0`, clamped with warning). Region callouts carry `arrows == ()` and render in Letters style (fill + letter at each seed; note = key). Sidecar stays `version: 1` (new keys optional on load, always written; strict validation).
- **Raster flood fill (`annotate/regions.py`, pure stdlib + `geometry` + `annotate.model`):** rasterises `Seg`/`Arc`/`Circ` (incl. dogbone arcs/throats; skips `PointEnt`/`TextEnt`/`PassThrough`) with 1-cell dilation (`cell = max(gap/2, sqrt(bbox_w*bbox_h / MAX_CELLS))`, `MAX_CELLS = 2_000_000`), floods from seed into merged world rectangles (3000-rect coarsening cap), LRU-cached (32 entries) by `geometry_fingerprint`.
- **UI & PDF:** sticky **Pocket** toolbar button; Shift+click adds seeds to the selected region callout; rail "Pocket gap (mm)" slider (`0.1..2.0`); presets `POCKET ___ DEEP`, `POCKET THRU`, `CLEAR`, `REMOVE`. Screen draws stippled rects below geometry (`gray25` / `gray50` selected); PDF draws `setFillAlpha(0.28)` rects before geometry strokes with letters + legend parity. Visual annotation only; DXF export remains untouched.

## Risks / notes

- **Font metrics** (tk vs reportlab Helvetica) differ slightly; leaders end at the note-box edge, so a few-percent gap/overlap vs the PDF is accepted.
- **Unsupported entities** (SPLINE etc.) are not in the PDF (same as the viewer); the warning is explicit.
- **Sidecar next to the DXF**; read-only folders fail to save: toast + continue in memory.
- **Existing root key bindings** had no focus guard; A2a adds one (also covers the existing trim key).
- **Largest remaining risk:** the `app.py` glue seams (pack order, binding replacement, two `on_change` sites, Esc/Delete delegation). That is why A2 is split and every seam has a named test.
- Cut list (in order): hover highlight → inch-alt checkbox → Add-all-Ø → legend → page sizes beyond Letter/A4 → symbols beyond `Ø ° ±`.

## Estimates

A1 5–8 h, A2a 6–8 h, A2b 4–6 h; total ≈ 15–22 h.
