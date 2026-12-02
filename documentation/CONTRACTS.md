# Interface Contracts

> **Status: Mostly completed**

Single source of truth for module boundaries and function signatures. Agents implement these; they do not redesign them. All signatures use Python type hints; all tolerances are explicit parameters with defaults from `geometry/tolerances.py`.

**Ownership:** changes to this file require a new ADR entry in DECISIONS.md.

---

## 1. Core dataclasses (`geometry/entities.py`, stdlib-only)

Primitive entity dataclasses live in `geometry/` (NOT `model/` — see ADR-008, not ADR-006). Every primitive carries an immutable `eid: str` (DXF handle at load; minted as `n<seq>` for new entities). IDs are stable across Apply/Undo/Revert; all rules reference `eid`, never object references or raw coordinates.

```python
@dataclass(frozen=True)
class Pt:
    x: float
    y: float

@dataclass(frozen=True)
class Seg:            # LINE primitive
    eid: str
    a: Pt             # endpoint in world coords
    b: Pt

@dataclass(frozen=True)
class Arc:            # ARC primitive (CCW from start_angle to end_angle)
    eid: str
    center: Pt
    r: float
    start_deg: float  # CCW, degrees
    end_deg: float

@dataclass(frozen=True)
class Circ:
    eid: str
    center: Pt
    r: float

@dataclass(frozen=True)
class PointEnt:       # POINT primitive
    eid: str
    p: Pt

@dataclass(frozen=True)
class TextEnt:        # MTEXT (render as text at insertion point; ignore formatting)
    eid: str
    p: Pt
    text: str

Primitive = Seg | Arc | Circ | PointEnt | TextEnt
Entity = union of Primitive and PassThrough   # PassThrough: eid + raw kind string, never modified

@dataclass(frozen=True)
class Dogbone:
    db_id: str        # minted per placement
    apex: Pt
    center: Pt
    r: float
    side: Side        # enum: LEFT_OF_EDGE1_AB | RIGHT_OF_EDGE1_AB (ghost-pick result)
    edge1_eid: str
    edge2_eid: str
    arc: Arc          # classic: endpoints == rebuilt; widened: undercut semicircle (through apex) endpoints == throat t_i
    throat: tuple[Seg, Seg] | None = None
                      # ADR-032: None = classic; both throat LINEs (q_i→t_i) when entry-widened.
                      # Pending eids "throat-pending-<db_id>-1/2"; Model.apply_corner mints n<seq>.

@dataclass(frozen=True)
class Side:
    sign: int             # +1 | -1 — which of the two bisector constructions (ghost-pick result);
                          # engine computes both and tags them; UI forwards the picked Side object

@dataclass(frozen=True)
class Rebuild:            # one edge endpoint moved by a placement (ADR-003 ops; member eids per ADR-012)
    eid: str              # member (or composite) eid whose endpoint moved
    old: Pt
    new: Pt               # classic: == arc endpoint; widened (ADR-032): == throat junction q_i

@dataclass(frozen=True)
class Trim:               # endpoint repositioned without deletion (strays, folds, flag-trim)
    eid: str
    old: tuple            # (a, b) before — Seg: (Pt, Pt); Arc: (start_deg, end_deg) per ADR-015(d)
    new: tuple            # (a, b) after — Seg: (Pt, Pt); Arc: (start_deg, end_deg) per ADR-015(d)

@dataclass(frozen=True)
class Refusal:            # ADR-015(a): the type CONTRACTS §2 references but never defined
    reason: str

@dataclass(frozen=True)
class Flag:               # ADR-009/013: explicit-user-decision entity
    eid: str
    reason: str           # "CIRCLE_IN_WINDOW" (legacy name: means CIRCLE intersects relief, ISSUE-026)
                          # | "MTEXT_IN_WINDOW" | "ARC_ENDPOINT_IN" | "CHORD_CROSSER" | "CASCADE_DANGLING"
    options: frozenset    # subset of {"delete","keep","trim"} — allowed outcomes for this case
    decision: str | None  # None while pending; else "delete"|"keep"|"trim"; sticky per session

@dataclass
class CornerResult:
    ok: bool
    dogbone: Dogbone | None
    deletions: list[str]      # member eids to delete (promoted edges carry member lists, ADR-012)
    trims: list[Trim]         # from strays / folds / flag-trims
    rebuilt: list[Rebuild]    # per-endpoint, member eids; ADR-003 ops:
                              # rebuilt endpoint = UNIQUE NON-APEX intersection of the edge's
                              # supporting line with the dogbone circle; endpoint-moved uniqueness
                              # proven by §11.4 post-condition (kept segment interior misses circle)
    refusals: list[str]       # human-readable refusal reasons (shallow angle, tangent line, overlap...)
    flags: list[Flag]         # flagged entities awaiting/holding user decisions
    warnings: list[str] = field(default_factory=list)
                              # ADR-016(b): non-blocking, human-readable; ADR-009 keep-warning
                              # carrier (KEPT_CROSSER / KEPT_INTERSECTS / FLAG_DECISION ...)

@dataclass
class EditResult:            # ADR-025 / ADR-033: trim / stray-delete / bridge / complete-circle
    ok: bool                  # False => reason carries the refusal verbatim
    reason: str | None         # pinned refusal strings | None on ok
    deletions: list[str]      # stray-delete / arc-replaced: ENTITY-level eids
    trims: list[Trim]         # at most one; trims[0].eid = the promoted-run eid; Seg (Pt,Pt)
    additions: list[Entity] = field(default_factory=list)
                              # ADR-033: bridge Seg / completed Circ; placeholder eids;
                              # Model.apply_edit mints n<seq> and appends
    warnings: list[str] = field(default_factory=list)
```

Model state (owned by `model/`, stdlib + geometry imports allowed per SPEC §11.1 amendment ADR-008):

```python
@dataclass
class ModelState:
    primitives: list[Entity]          # ordered; includes PassThrough; promoted composites registered
    dogbones: list[Dogbone]
    fold_eids: set[str]               # designated fold lines
    flag_decisions: dict[str, str]    # eid -> "keep"|"delete"|"trim"; sticky once applied (ADR-043 amends ADR-009/013)
    next_seq: int                     # for minting eids

class Model:
    def snapshot(self) -> ModelState          # deep copy
    def restore(self, s: ModelState) -> None  # swap; ID↔entity mapping preserved
    def get(self, eid: str) -> Entity | None
    def apply_corner(self, res: CornerResult) -> None  # mutate per result
    def apply_edit(self, res: EditResult) -> None      # ADR-025/033: manual edits (trim/stray/
                                                        # bridge/complete-circle); deletions scrub
                                                        # primitives+fold_eids+flag_decisions;
                                                        # additions mint n<seq> (never fold);
                                                        # trims Seg-only; deletion eids must exist
```

**Adjacency (ADR-012, loop-2 amendment):** the model maintains an endpoint-keyed adjacency map (each eid → set of member eids sharing an endpoint within EPS_COINCIDE), built at load, traveling inside snapshots. *(ADR-015(e): the map is a pure derived function `geometry/adjacency.py: build_adjacency(entities, eps_coincide)` of the snapshot's primitives — "maintained/traveling" is satisfied by derivation; no ModelState field is added.)* Cascade trigger: attachment endpoint in a rebuilt edge's removed portion AND no remaining attached neighbor after that portion is removed — **a surviving entity's contact at a vertex inside the removed portion does NOT count as a remaining attached neighbor; the cascade is evaluated transitively (truth-table deletions first, then iterate to fixed-point).** Both criteria required.

---

## 2. Engine API (`rules/engine.py` — headless; may import geometry only)

```python
TOL = tolerances  # single source; predicates never roll their own

def compute_apex(seg1: Seg, seg2: Seg, eps_construction: float) -> tuple[Pt, float] | Refusal
    # returns (apex, half_angle_deg) or Refusal for parallel/collinear/half-angle outside [15,165]

def apex_proximity_ok(apex: Pt, seg1: Seg, seg2: Seg, k: float, r: float) -> bool
    # point-to-SEGMENT distance (perpendicular; interior apex passes at 0, T-cap apex passes);
    # overshoot past segment end allowed if ≤ k*r (tear-truncated edges)

def resolve_edge(primitives: list[Entity], eid: str,
                 eps_coincide: float = EPS_COINCIDE) -> tuple[Seg, Seg] | None
    # ADR-016(a)/(g): (promoted run Seg, seed Seg) | None. The seed is the
    # deepest eid present in primitives (member pre-apply, registered
    # composite post-apply). M2.2: the run is re-derived by walking
    # geometry/runs.chain_run FROM THE SEED — never a proximity pick at the
    # seed's midpoint (X-crossing defect); keeps the seed-membership guard.

def ghost_candidates(primitives: list[Entity], edge1_eid: str, edge2_eid: str, r: float,
                     eps_construction: float = EPS_CONSTRUCTION,
                     eps_coincide: float = EPS_COINCIDE) -> list[tuple[Side, int, Pt]] | Refusal
    # ADR-015(m)/016(a): the four (Side, side_flip, center) ghost rays for a
    # picked edge pair; refusal propagates the apex/band gate.

def place_corner(primitives: list[Entity], edge1_eid: str, edge2_eid: str, side: Side,
                 r: float, fold_eids: set[str], dogbones: list[Dogbone]) -> CornerResult
                 # ADR-015(b): + kw-only eps_construction=EPS_CONSTRUCTION, eps_coincide=EPS_COINCIDE,
                 # flag_decisions: dict[str, str] = {}, db_id: str | None = None (deterministic default
                 # "db-<edge1>+<edge2>"). ADR-015(c): placed arc eid = "arc-pending-<db_id>";
                 # Model.apply_corner mints the real n<seq> eid. ADR-015(g): compute_apex returns half
                 # of the smaller angle; per-side half/bisector/span derived inside.
                 # ADR-016(b): CornerResult.warnings carries the ADR-009 keep-warnings
                 # (KEPT_CROSSER / KEPT_INTERSECTS / FLAG_DECISION) — see the §1 dataclass.
                 # ADR-016: + kw-only side_flip: int = +1 (one sign bit cannot address all four
                 # ghost rays); radius validation refusal "RADIUS: ..." pinned; UNKNOWN_EDGE string
                 # unified as "UNKNOWN_EDGE: <eid> is not resolvable in primitives"; flag_decisions
                 # validated per-case against Flag.options (invalid -> pending/default + warning).
                 # M2.2 (decomposition, no signature change): pipeline stages are
                 # _validate_inputs -> _plan_relief -> _truth_table -> _rebuild_and_arc over an
                 # internal _Ctx dataclass — public API and all refusal/warning strings byte-identical
                 # for the classic path.
                 # ADR-032 entry widen: after classic p1/p2, if mouth |p1−p2| < 2R − EPS_COINCIDE and
                 # both edges host q_i = apex + (R/sin α)·ê on the promoted run extent, propose
                 # parallel throat (walls // bisector at ±R, rebuild to q_i, insert throat LINEs
                 # q→t, undercut semicircle 180° through apex). Not hostable → classic + warning ENTRY_WIDEN_HOST.
                 # Widened: Dogbone.throat set; deletions use capsule (disk ∪ throat rectangle);
                 # folds resolve against final contour (arc + throat segs); throat-vs-protected
                 # overlap refuses THROAT_OVERLAP. Pending throat eids throat-pending-<db_id>-{1,2};
                 # apply mints both with the arc in one snapshot.
                 # full rule pipeline, in order: radius validation -> apex gate -> overlap vs existing dogbones ->
                 # circle construction → entry-widen plan (ADR-032) → deletion truth table (SPEC §11.5;
                 # capsule when widened; ADR-030: an undesignated LINE longer than 3 mm with only one
                 # end inside the relief is trimmed to the relief boundary instead of deleted. Both
                 # ends inside, or length ≤ 3 mm, still deletes. A longer line whose end already lies
                 # on the boundary and whose body stays outside is left unchanged. ADR-042: attachment
                 # cascade never default-deletes an undesignated Seg longer than 3 mm when ≥1 end is
                 # off the cut-back stub — keep + warning lead-in CASCADE_LONG_KEEP (once); both ends
                 # on the stub still CASCADE_DANGLING+delete; sticky delete still flags. Designated
                 # folds are never deleted; place_corner trims them to the final relief contour with
                 # the export rule (ADR-031 / ADR-032). ISSUE-026/ADR-002: CIRCLE flagged iff it
                 # intersects the removed region beyond tangency (disk / capsule); 4× window is not
                 # a CIRCLE prefilter. MTEXT still window-flagged. KEPT_INTERSECTS shares that
                 # predicate.) → edge rebuild (ADR-003 ops; classic: UNIQUE
                 # NON-APEX line∩circle; widened: retarget to q_i) → fold interaction
                 # (extend/trim to arc and/or throat first-hit)

def promoted_edge_at(primitives: list[Entity], p_world: Pt, eps_pick: float,
                     eps_coincide: float) -> Seg | None
    # pick: clicked entity = nearest segment within eps_pick; promotion: extend along
    # collinear neighbors (endpoint gaps ≤ eps_coincide, direction dot ≥ 0.999 same dir
    # or ≥ -0.999 reversed) until non-collinear neighbor; returns the promoted Seg (eid
    # per geometry/runs.chain_run: promoted-<first entity eid>, composite's own eid kept
    # on re-promotion — ADR-016(f); M2.2: canonical direction derives from the run
                  # EXTENT, snapped to the dominant axis) — Seg carries fields members: list[str]
                  # (ordered member eids merged, ADR-012) and pick_eid (the clicked member eid)

def trim_to_closest(primitives: list[Entity], p_world: Pt, eid: str,
                    eps_construction: float = EPS_CONSTRUCTION,
                    eps_coincide: float = EPS_COINCIDE) -> EditResult
                  # ADR-025 manual trim-to-closest. ``eid`` is a promoted_edge_at Seg's eid
                  # (plain member or promoted-* composite); the run is re-derived via
                  # chain_run from the seed (X-crossing discipline, ADR-016(f)). The moving
                  # endpoint = the run-extent endpoint nearest the click (within EPS_COINCIDE
                  # of the clicked entity's own end when the click lands interior). It snaps
                  # to its CLOSEST supporting-geometry intersection among candidate targets
                  # (LINE supporting line; ARC/CIRCLE supporting circle, arc-span-filtered
                  # via span_contains when the arc actually spans the crossing; POINT
                  # location) — candidates exclude the run's own member eids; extend-when-
                  # short, trim-when-past. Zero EXTERNAL attachments (build_adjacency minus
                  # run members, EPS_COINCIDE) => stray => propose deleting the run's
                  # entity-level eids (deletions, no trims). ADR-028: when the click
                  # sits in a collinear span with an intersection on both sides
                  # (external attachment at a piece endpoint, or a finite crossing
                  # through the piece interior), remove that span instead of
                  # rotating onto a perpendicular foot. Members wholly inside are
                  # a deletion carrying SPAN_DELETE. A member that runs past both
                  # bounds is deleted whole; collinear geometry past either
                  # intersection is kept. A member that runs past exactly one
                  # bound is one on-axis Trim of the surviving stub. One open
                  # side keeps the foot path above. Refusals (verbatim, pinned):
                  # "UNKNOWN_EDGE: <eid> is not resolvable in primitives" /
                  # "NO_TARGET: no supporting-geometry intersection found". Pure engine:
                  # imports geometry only.

def arc_at(primitives: list[Entity], p_world: Pt, eps_pick: float) -> Arc | None
                  # ADR-033: nearest ARC within eps_pick (curve distance); first-wins ties.

def complete_circle(primitives: list[Entity], eid: str,
                    dogbone_arc_eids: frozenset[str] | set[str] = frozenset(),
                    eps_construction: float = EPS_CONSTRUCTION) -> EditResult
                  # ADR-033: Arc → Circ (same center/r). deletions=[eid] + Circ addition
                  # (pending-circle). Refusals: UNKNOWN_ARC / DOGBONE_ARC / DEGENERATE_ARC.

def bridge_collinear(primitives: list[Entity], eid_a: str, eid_b: str,
                     eps_construction: float = EPS_CONSTRUCTION,
                     eps_coincide: float = EPS_COINCIDE) -> EditResult
                  # ADR-033: insert Seg bridging facing gap of two collinear promoted runs.
                  # Keeps originals. Refusals: UNKNOWN_EDGE / SAME_RUN / NOT_COLLINEAR /
                  # OVERLAP / NO_GAP. (Engine retained; Tools UI superseded by extend.)

def extend_target_at(primitives: list[Entity], p_world: Pt,
                     eps_pick: float) -> Seg | Arc | None
                  # ADR-035: nearest LINE or ARC within eps_pick (extend target pick).

def extend_to_target(primitives: list[Entity], p_world: Pt,
                     subject_eid: str, target_eid: str,
                     eps_construction: float = EPS_CONSTRUCTION,
                     eps_coincide: float = EPS_COINCIDE) -> EditResult
                  # ADR-035: grow the clicked subject run-end along its supporting line
                  # until it meets the user-picked LINE (supporting line) or ARC
                  # (span-filtered circle). Never shortens. No hit on that target →
                  # "NO_TARGET: no intersection ahead with the selected geometry".

def fillet_two_lines(primitives: list[Entity], eid1: str, eid2: str,
                     hint1: Pt, hint2: Pt, r: float,
                     *,
                     eps_construction: float = EPS_CONSTRUCTION,
                     eps_coincide: float = EPS_COINCIDE) -> EditResult
                  # ADR-036: line–line fillet (geometry only). Hints mark kept sides;
                  # short Arc + two trims (apex ends → tangents). additions=[Arc]
                  # (pending-fillet). Not a Dogbone. Refusals: RADIUS / SAME_EDGE /
                  # UNKNOWN_EDGE / PARALLEL / SHALLOW / NOT_HOSTABLE /
                  # DEGENERATE_HINT / TANGENT.

def close_pocket(primitives: list[Entity], eid1: str, eid2: str,
                 hint1: Pt, hint2: Pt, r: float,
                 *,
                 eps_construction: float = EPS_CONSTRUCTION,
                 eps_coincide: float = EPS_COINCIDE) -> EditResult
                  # ADR-044: pocket closer (geometry only, add-only). Each hint
                  # picks which wall endpoint is on the close side. Adds two
                  # tangent Arcs (radius r) + one connector Seg; no trims /
                  # deletions; walls unchanged. Not a Dogbone. Non-parallel OK
                  # if finite segments do not intersect. Refusals: POCKET_CLOSER /
                  # SAME_EDGE / UNKNOWN_EDGE / DEGENERATE_HINT / INTERSECT /
                  # TOO_NARROW / STRIP / TANGENT.
```

**Promotion/reconciliation rules (ADR-012):** every `Rebuild/Trim/Deletion` references member eids; `Model.apply_corner` replaces the member run with the rebuilt composite (registered under the promoted eid), migrates protected-set references from members to the composite, and asserts no member eid is referenced twice. Entities whose attachment endpoint lands on a rebuilt edge's removed portion (± EPS_COINCIDE) are deleted by the attachment-cascade rule and flagged (editable, sticky).

## 3. IO API (`dxf_io/` — headless; may import ezdxf, geometry)

```python
def load(path: Path) -> LoadResult            # raises LoadRefused(reason) for §11.3 cases
class LoadResult:
    model_state: ModelState                   # primitives with DXF handles as eids
    header: dict                              # $INSUNITS, $ACADVER (for version-matched export)
    warnings: list[str]                       # census passthrough list, duplicate-merge count, fold-on-contour warnings

def export(state: ModelState, header: dict, out_path: Path, fold_layer: str = "FOLD_LINES",
           fold_color: int = FOLD_COLOR_CONST, *, eps: float = EPS_COINCIDE,
           remove_watermark: bool = True, original: ModelState | None = None) -> ExportResult
    # PURE: operates on a deep copy (ADR-004). Pipeline: fold extend/trim (idempotent:
    # skip if endpoint on arc within eps_coincide; extend to FIRST circle intersection,
    # max 2× deletion-window reach else unchanged+warn) → watermark filter (ADR-017:
    # exact WATERMARK_TEXTS match on the copy only; default on) → move folds to
    # FOLD_LINES layer → ezdxf.audit pre-check (must be clean, else export aborts
    # with a human-readable report and writes neither the DXF nor the log) → save
    # → write <out>.export_log.md. `original` is the load-time drawing, used only
    # for the log's deletion list. ExportResult: warnings, audit_summary,
    # deleted_entity_count (watermark notes removed by this call), written.
```

## 4. Verification API (`tools/verify_*.py`)

```python
# M2 golden, corner-local (per revised M2 gate): for each sample corner with the
# documented golden radii (2× R=3.175, 1× R=1.5875 — see SAMPLES.md):
def verify_corner(out: list[Entity], expected_corner_block: list[tuple]) -> bool
# normalization recipe (SPEC §11.9 amendment): compare only tuples
#   (type, layer, color, round(coord,3)) for LINE/ARC/CIRCLE/POINT,
#   sorted by (type, rounded sortpoint, rounded end) where sortpoint =
#   start Pt for Seg/PointEnt, center for Arc/Circ; exclude header, tables,
#   handles, timestamps, MTEXT styling. Whole-file normalized diff deferred to M6.

# GUI harness (no human eyes): drive tkinter canvas with synthetic events
def run_corner_workflow_clicks(canvas, click_seq: list[tuple[float, float]]) -> ModelState
# asserts on MODEL state after synthetic clicks (edge picks → ghosts → side → preview →
# confirm); human then does 2-min visual checklist per GUI milestone (briefs cite it)
```

**Test runner:** pytest (pinned in requirements.txt per M0 brief; SPEC §11.9).

## 5. Ownership matrix (supplements SPEC §11.1)

| Concern | Module | Note |
|---|---|---|
| hit-testing, EPS_PICK derivation, edge promotion | `rules/` | headless-testable; UI only converts screen→world |
| snapshot/undo/redo/revert, flag-decision persistence | `model/` | committed flags travel in snapshots (sticky once applied per ADR-043; Revert-to-Original clears). Redo (ADR-027/043) keeps the state undo leaves; a new push, revert, fold designation, or **committed** sticky flag decision clears it. The pending queue is not in the snapshot |
| pending-corner undo | `ui/` | ADR-016(j)/043: `PendingCorner` carries `flag_answers`; ADR-029 history: confirm depth, Apply All batch restore, newest-first removal. Revert keeps the queue, strips `flag_answers`, and drops that history |
| zoom transform (px↔world) | `ui/` | but EPS_PICK derivation (px→world formula) lives in `rules/filters.py` |
| annotation model + history, arrow resolution, picking, auto-text, note geometry, hit-test, sidecar JSON | `annotate/` | ADR-037/038/039; pure: imports stdlib + `geometry` only; ALL geometry tolerances live here (`matching_circle_eids`), never in `ui/` (ADR-006); never imported by `dxf_io/` |
| PDF drawing writer (reportlab) | `pdf_io/` | ADR-037e/038f/039; the ONLY reportlab importer; may import reportlab, `geometry`, `model`, `annotate`, `dxf_io.export`; never tkinter, never `ezdxf` directly (transitive via `dxf_io.export` accepted); `ui/` imports it lazily |

Rule: `geometry/` + `rules/` + `model/` are tkinter-free and ezdxf-free; `dxf_io/` + `ui/` may import their respective libraries. `annotate/` is additionally reportlab-free and imports only `geometry`; `reportlab` is imported by `pdf_io/` only; `dxf_io/` never imports `annotate/` or `pdf_io/` (AST-enforced by `tests/test_architecture_import_matrix.py`).

## 6. Annotation + PDF API (`annotate/`, `pdf_io/`) — ADR-037 / ADR-038 / ADR-039

Pinned by M-ANNOTATE phase A1 (binding brief `documentation/briefs/ANNOTATE.md` v3). Annotations are a separate document layer: NOT in `ModelState`, snapshots, or the exported DXF. Arrows reference entity ids (invariant 3); every tolerance is an explicit parameter (invariant 2). Signatures below are exactly as implemented; items marked **(A1 addition)** are additive to the brief and are the single source for A2.

```python
# annotate/model.py  (stdlib + geometry)
PALETTE_SIZE = 8; CALLOUT_KINDS = ("hole","arc","line","point","free","region"); TARGET_KINDS = ("circle","arc","line","point")
@dataclass(frozen=True) class Arrow:   target_eid: str; target_kind: str; anchor: float | None = None; hint: Pt | None = None
@dataclass(frozen=True) class Callout: cid: str; kind: str; text: str; text_auto: bool; note_pos: Pt  # TOP-LEFT, Y-up
                                       color_idx: int; arrows: tuple[Arrow, ...]
                                       style: str = "arrow"; tag: str | None = None   # ADR-040 (trailing, defaulted)
                                       seeds: tuple[Pt, ...] = ()                     # ADR-041 (trailing, defaulted)
CALLOUT_STYLES = ("arrow","letters"); TAG_MAX_LEN = 3                                  # ADR-040
REGION_GAP_MIN = 0.05; REGION_GAP_MAX = 5.0; REGION_GAP_DEFAULT = 0.5; MAX_SEEDS_PER_CALLOUT = 500  # ADR-041
@dataclass class AnnotationSet:        callouts: list[Callout]; next_seq: int = 1; text_scale: float = 1.0; show_inch: bool = False; region_gap: float = 0.5
class AnnotationHistory:               # push BEFORE mutate; push clears redo; deep-copy snapshots;
    def __init__(self, aset); push(); undo() -> bool; redo() -> bool; can_undo; can_redo   # restores the set IN PLACE (incl. region_gap)

# annotate/resolve.py  (geometry only)
@dataclass(frozen=True) class ResolvedTarget: ok: bool; kind: str; geom: Seg | Arc | Circ | PointEnt | None  # lines: FULL run, canonical a->b
def canonical_run_ends(a, b, eps=EPS_COINCIDE) -> (Pt, Pt)   # mirror of geometry/runs.py chain_run canonical rule; input-order independent
def resolve_arrow(primitives, arrow, *, eps_coincide=EPS_COINCIDE) -> ResolvedTarget
def target_at(primitives, p_world, eps_pick, *, exclude_eids=frozenset()) -> Arrow | None
def matching_circle_eids(primitives, ref_eid, *, eps=EPS_COINCIDE, exclude_eids=frozenset()) -> list[str]  # includes ref itself
def anchor_point(rt, anchor, toward) -> Pt;  def anchor_param_from_point(rt, p) -> float   # orphan rt -> ValueError
def text_height(geom_bbox, text_scale) -> float;  def note_box(callout, text_h, width_fn) -> (x0, y0, x1, y1)
def box_edge_point(box, toward) -> Pt;  def default_note_pos(rt, bbox, text_h, note_w) -> Pt
def geometry_bbox(primitives) -> (minx, miny, maxx, maxy) | None      # (A1 addition) same convention as ui/canvas_view.entity_world_bbox

# annotate/letters.py  (ADR-040; geometry only, no tk) - Letters mode helpers shared by overlay + PDF
def letter_seq(n) -> str                      # 0 A ... 25 Z, 26 AA, 27 AB ... (bijective base 26)
def valid_tag(tag) -> bool                    # str, 1..3 chars, cp1252-encodable, no control chars, not blank
def callout_labels(callouts) -> list[str]     # letters mode: tag or auto letter by position among LETTERS callouts; arrow mode: "#<list ordinal>"
def letter_position(rt, toward, text_h) -> Pt # circle: rim+0.8H toward note (+x if undefined); line: midpoint + left normal*1.0H;
                                              # arc: mid-angle radially out 0.8H; point: +(0.8H,0.8H).  orphan rt -> ValueError
def letter_spot(rt, arrow, toward, text_h) -> Pt | None   # letter_position on a resolved target, else the orphan `hint`
def hit_radius(text_h, eps_world) -> float    # max(eps, 0.7*H);  is_letters(callout) -> bool;  FONT_SCALE = 1.1

# annotate/hit.py
@dataclass(frozen=True) class Hit: kind: str; cid: str; arrow_index: int | None   # kind: "handle" | "note" | "leader"
def hit_test(aset, primitives, p_world, eps_world, text_h, width_fn, *, selected_cid=None) -> Hit | None
def arrow_tip(rt, arrow, box_center) -> Pt | None                      # (A1 addition) anchor if resolved, else the orphan `hint`

# annotate/autotext.py
MM_PER_IN = 25.4; SYMBOLS; LINE_PRESETS; REGION_PRESETS
def fmt_mm(v) -> str; def fmt_in(v_mm) -> str; def hole_text(diameters_mm, *, show_inch, eps=EPS_COINCIDE) -> str
def arc_text(r_mm, *, show_inch) -> str; def autotext(callout, resolved, *, show_inch, eps=EPS_COINCIDE) -> str
def sanitize_winansi(text) -> (clean, n)
def apply_inch_alts(text, show_inch) -> str   # (A2a addition) inch alternates on HAND-EDITED text: marked numbers only (Ø<n>, R<n>, <n>mm); idempotent, strips when off

# annotate/regions.py  (ADR-041; stdlib + geometry + annotate.model only)
MAX_CELLS = 2_000_000; MAX_RECTS = 3000; REGION_CACHE_SIZE = 32
@dataclass(frozen=True) class RegionFill: ok: bool; rects: tuple[tuple[float, float, float, float], ...]; reason: str = ""; warnings: tuple[str, ...] = ()
def geometry_fingerprint(primitives) -> int
def compute_region(primitives, seed: Pt, gap: float, *, max_cells: int = MAX_CELLS) -> RegionFill
def region_union(primitives, seeds, gap: float, *, max_cells: int = MAX_CELLS) -> tuple[RegionFill, ...]
def region_label_point(seed: Pt, fill: RegionFill) -> Pt

# annotate/sidecar.py  (stdlib json)
class SidecarError(Exception); @dataclass class SidecarResult: aset: AnnotationSet; warnings: list[str]
def sidecar_path(dxf_path) -> Path; def save_sidecar(path, aset, *, dxf_path) -> None; def load_sidecar(path, *, dxf_path=None) -> SidecarResult

# pdf_io/export_pdf.py  (reportlab, geometry, model, annotate, dxf_io.export)
@dataclass class PdfResult: written: bool; warnings: list[str]; page: str; scale_label: str
def export_pdf(state, aset, out_path, *, title, page="letter", remove_watermark=True, show_legend=True,
               show_title_block=True, today=None, deterministic=False) -> PdfResult
# (A1 additions — layout seam shared with tests)
PAGE_MM: {"letter","a4","tabloid","a3"} -> portrait (w, h) mm;  PRINT_PALETTE: 8 RGB float tuples
def plan_layout(page, content_w, content_h, n_legend, *, show_legend=True, show_title_block=True) -> PageLayout
def scale_label_for(s) -> str
```

**Pinned behaviours (A1)**

- **Resolution (ADR-039g):** direct eid → `Seg` whose `members` contains it → strip ONE leading `promoted-` and retry BOTH → type must equal `target_kind` (else orphan) → lines: `chain_run(primitives, found, eps_coincide)` → full run → `canonical_run_ends`. Pinned line `t` is along the canonical run (dominant axis increasing; tie → x then y; `eps_snap = eps·1e-6·max(1, span)`). `canonical_run_ends` is a hand-kept MIRROR of `chain_run`'s rule (geometry/ is frozen for A1); `tests/test_annotate_runs_drift.py` fails if they diverge. Known residual: at an exact tie (45°) `chain_run`'s member ORDER keys on the clicked direction; `canonical_run_ends` does not, so `t` is still click-independent.
- **Pick:** tier 1 = direct hit within `eps_pick` (CIRCLE rim > ARC (span-aware, `(end−start) % 360`, ≤0 → 360) > LINE > POINT; ties by distance then first-wins); tier 2 = inside a CIRCLE (`d < r − eps_pick`), smallest wins. TextEnt / PassThrough never picked. Line arrows store raw `members[0] if members else eid`.
- **Anchors / boxes:** circle/arc auto anchor = rim point toward `toward` (zero vector → angle 0; Arc ALWAYS clamped to its span, nearer end wins, tie → start); line auto = nearest point on the canonical run, pinned `t` clamped to [0,1]; PointEnt ignores the anchor. `box_edge_point` = where the ray from the box centre toward the target leaves the box (centre → middle of the right edge). `default_note_pos` offsets `6H` (+ `r` for circles) away from the bbox centroid; `direction.x < 0` shifts left by `note_w`; centroid == target → +x.
- **Letters mode (ADR-040):** `style="letters"` callouts have NO leader and NO arrowhead (screen + PDF); each resolved target keeps its highlight and gets its label (`callout_labels`) at `letter_position`; a pinned `anchor` is ignored but never discarded. `hit_test` for a letters callout: handles = the letters (`Hit("handle", cid, arrow_index)`, radius `max(eps, 0.7H)`, selected callout only), no leader hits; the FSM never slides a letter and `can_reset_arrow` is False. `Callout.tag` overrides the auto letter (position still consumes the auto slot). Sidecar stays `version: 1`: `style`/`tag` always written, OPTIONAL on load (missing -> `"arrow"`/`None`); `style` not in `CALLOUT_STYLES` or `tag` not None/valid -> `SidecarError`. PDF: the note-box corner tag and the legend show the label; the content bbox includes the letters.
- **hit_test:** handle (selected callout only; radius `max(eps_world, 0.45·text_h)`; orphan arrows get a handle at their `hint`, none if no hint) > note body (later callout on top) > leader (nearest within `eps_world`).
- **Auto-text:** `hole`: `Ø6.35 THRU`, `4X Ø6.35 THRU`; mixed diameters = one line per diameter group in first-appearance order joined by `\n`; inch alt appended per line as ` (Ø.250")`. `arc`: `R3.175` / `nX R3.175`, inch ` (R.125")`. `line`: keeps any non-blank text, else `LINE_PRESETS[0]` (regenerate never clobbers a chosen preset). `point`/`free`: unchanged. Zero resolved targets (or none of the callout's kind) → `callout.text` unchanged. `sanitize_winansi` returns `n` = number of characters substituted (mapped or `?`).
- **Sidecar:** save = temp file in the same folder + `os.replace` (temp removed on failure; `OSError` propagates, `ValueError` on non-finite). Load refusals (all `SidecarError`, file untouched): size > 5 MB, OS/Unicode/JSON errors (incl. `RecursionError`), `NaN`/`Infinity`, non-dict root, missing keys (all root, callout and arrow keys required), wrong types (bool is not an int/number), non-finite floats, `version != 1`, `color_idx` ∉ 0..7, unknown `kind`/`target_kind`, duplicate `cid`, > 5000 callouts. Soft + warning: `text_scale` clamped to [0.5, 3.0]; `next_seq` ≤ max numeric `c<n>` raised to `max+1`; `dxf_name` (case-insensitive) / `dxf_size` mismatch.
- **PDF:** `prepare_export` on a deep copy; geometry, fold dashing, watermark filter and arrow resolution all use `prepared.state.primitives`. Layout in paper mm (margin 12, title 18, legend `rows·4.5+4`; legend directly above title; orientation from content bbox; `fit_rect = page − margins − bands`; `s = min(avail_w/bw, avail_h/bh)`; content bbox = geometry ∪ note boxes (+ `#n` tag) ∪ anchors ∪ MTEXT extents (`0.6·2.5·len`, text hangs down from the insertion point), +3 % of the larger side). Empty callouts omitted (ordinals keep LIST order); orphan arrows omitted. Warnings (exact lead-ins): `N unsupported entities (PassThrough)…`, `N orphan arrow(s)…`, `N empty-text callout(s)…`, `N character(s) not supported by the PDF font were replaced`, `nothing to draw…` (written=False), plus `prepare_export` warnings. `deterministic=True` → `Canvas(invariant=1, pageCompression=0)`. DXF byte-purity is pinned modulo ezdxf's own per-save timestamp/GUID stamps (`tests/test_annotate_dxf_purity.py` masks exactly those tokens).

**UI helpers added for Letters mode (ADR-040; `ui/` only)**

```python
# ui/annotate_fsm.py: AnnotateFSM.set_style(style) -> bool; set_tag(tag, cid=None) -> bool; letters_for_all() -> int   # each ONE push
#   can_set_style / can_set_tag / can_letters_all;  ArrowView.letter: Pt | None;  CalloutView.label: str, .letters: bool
# ui/annotate_panel.py: style_var / style_radios{"arrow","letters"}, tag_var / tag_entry (ttk.Entry, 3-char validate), letters_all_btn
```

**UI helpers added for Pocket regions (ADR-041; `ui/` only)**

```python
# ui/annotate_fsm.py: AnnotateFSM.arm_pocket() -> bool; add_region(p) -> Callout | None; add_seed(p) -> bool;
#   set_region_gap(value, *, repaint=True) -> None; SeedView(index, seed, fill, letter, orphan, selected);
#   CalloutView.region_fills: tuple[RegionFill, ...], .seeds: tuple[SeedView, ...]; REGION_GAP_SLIDER_MIN = 0.1; REGION_GAP_SLIDER_MAX = 2.0
# ui/annotate_panel.py: gap_scale (ttk.Scale 0.1..2.0) / gap_label; stippled region fills lowered below geometry/notes
# ui/annotate_toolbar.py: buttons["pocket"] -> arm_pocket (sticky AnnotateArmed.TButton while armed == "pocket")
```

**UI helpers added in A2b (additive; `ui/` only, annotate/ and pdf_io/ signatures unchanged)**

```python
# ui/annotate_toolbar.py  (thin shell; every button -> one AnnotateFSM method, looked up at click time)
class AnnotateToolbar(ttk.Frame):  __init__(master, fsm, status_var); refresh()   # pulls can_*/armed from the FSM
    buttons: dict[str, ttk.Button]  # add_note add_arrow add_all reset delete undo redo
    symbol_buttons: dict[str, ttk.Button]  # one per annotate.autotext.SYMBOLS glyph;  hints: dict[Button, str]
STYLE_NORMAL = "TButton"; STYLE_ARMED = "AnnotateArmed.TButton"
# ui/annotate_panel.py (A2b additions)
AnnotatePanel(..., on_export_pdf=None); .pdf_btn; add_state_listener(cb)   # cb() runs after every chrome refresh + after release/right-click/Esc
# ui/export_pdf_dialog.py  (never imports pdf_io; the App passes run_export)
@dataclass(frozen=True) class PdfOptions: page; show_title_block; show_legend; remove_watermark   # page in {"letter","a4","tabloid","a3"}
class ExportPdfDialog(tk.Toplevel): __init__(master, source_path, initial_dir, run_export: (Path, PdfOptions) -> PdfResult-like)
    .saved_path / .result / .missing;  ok() / cancel();  default_pdf_filename(source) = "<stem>_machining.pdf"
# app.py: App._set_annotate_toolbar(show)  # view compensation: rooty delta -> canvas.move("all",0,-delta) + transform.panned_by(0,-delta)
#         App.export_pdf_dialog()          # lazy `from pdf_io.export_pdf import export_pdf`; ImportError -> msg.PDF_MISSING; fsm.end_bursts() first
# ui/theme.py: COLORS["annot_toolbar_bg"], ["annot_toolbar_sep"]; styles "AnnotateBar.TFrame", "AnnotateArmed.TButton"
```
