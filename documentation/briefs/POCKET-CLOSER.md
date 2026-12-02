# Brief — Pocket Closer Tool (geometry only)

> **Status: Implemented (2026-12-01)**  
> Spec lock: 2026-12-01 (user Q&A in chat: R = dia/2; add-only; arcs on strip interior; leave unchosen ends alone; non-parallel allowed if segments do not intersect).  
> Authority: ADR-044.  
> Session log: `documentation/sessions/2026-12-01-POCKET-CLOSER.md`.

**Cite:** this brief; ADR-044 (at implement); CONTRACTS §1 `EditResult` / `apply_edit` and §2 new `close_pocket`; AGENTS hard invariants. Mirror the Tools-rail pattern of ADR-036 (`fillet_two_lines`) — do **not** call `place_corner`, do **not** register a `Dogbone`.

**Out of scope:** replacing or deleting an existing closer on that side (if a cap already joins the chosen ends, add-only still inserts arcs+connector — expected triple-meet at each `P_i`; no refusal); trimming/editing the unchosen ends of the selected walls; junk/gore deletion and flag cards; entry-widen/capsule; arc-subject walls; own diameter field on the tool; dogbone-queue / Apply All; fused-line / VCarve micro-gap export; auto-detect pockets; Annotate “Pocket” regions (ADR-041 — unrelated).

---

## Problem

Sheet-metal flat patterns often leave **open or sharp-ended pockets** bounded by two walls. The user wants to **close one end** with bit-radius tangent arcs joined by a straight segment, sized from the existing Dogbone tool diameter, without running a dogbone or a line–line fillet on that end. The opposite ends of the same walls stay sharp for a later manual Radius or dogbone.

## Goal

Add a **Pocket Closer** mode under the Tools button column. Operator picks two straight edges and which end to close; the engine **adds** two tangent ARCs (radius `R = dia/2`) off those ends plus one connecting LINE between the arc free-ends. Confirm applies immediately (one snapshot) via `EditResult` / `apply_edit`. Walls are not trimmed. Unchosen ends are untouched.

---

## Locked decisions (Q&A 2026-12-01)

| # | Decision |
|---|----------|
| 1 | **Add-only** — insert 2 arcs + 1 connector; no trims, no deletions, no rebuild of the selected walls |
| 2 | **R** = Dogbone rail tool diameter ÷ 2 (live). Refuse if diameter entry invalid / `R < EPS_COINCIDE` |
| 3 | Lives in **Tools** button column after Radius (`ui/tools_panel.py`) |
| 4 | Apply via **`EditResult`**: `trims=[]`, `deletions=[]`, `additions=[arc_a, arc_b, connector_seg]` → `Model.apply_edit`. Not `apply_corner`; do not append `state.dogbones` |
| 5 | **Side** from two click hints (Radius/Connect-style): each click selects a wall and marks **which endpoint** of that wall is on the close side. Unchosen endpoints stay as-is |
| 6 | Confirm applies immediately; Esc cancels the pending preview. Not queued for Apply All |
| 7 | Walls need **not** be parallel. Refuse if the finite segments **intersect** (including proper crossings and overlapping collinear spans). Near-collinear / strip-collapse → refuse |
| 8 | Arcs lie on the **interior of the strip** between the two walls. Connector is the equal-radius common external tangent oriented by `m̂ · (d̂_a + d̂_b) > 0` (Geometry §4) |

### Agent defaults (also locked)

- Resolve promoted runs via the same `_resolve_run` / `resolve_edge` path as other Tools edits.
- Construction (see Geometry): hint-half endpoint → strip-side normals → centers → oriented external tangent → arcs + connector.
- Parallel walls are the special case of that construction (90° arcs when walls are perpendicular to the connector).
- Preview draws both arcs + the connector in the Trim/Extend/Radius preview color family; flash the two picked walls.
- One Confirm = one undo snapshot (atomic with the three additions).

---

## Geometry (construction)

```text
        chosen ends P_a, P_b
   wall A |                    | wall B
          P_a                  P_b
            \                  /     arcs, radius R, tangent to walls at P
             T_a ---------- T_b     connector = far common external tangent
```

Given promoted runs `run_a`, `run_b`, hints that select endpoints `P_a`, `P_b`, and radius `R`:

1. **Endpoints:** `P_i` = the run-extent endpoint on the hint’s half of the run (compare the hint’s projection parameter `t` against 0.5). Refuse `DEGENERATE_HINT` if `|t − 0.5|·len < EPS_COINCIDE`. `d̂_i` = unit vector from the unchosen end to `P_i`.
2. **Inward normals:** both endpoints of the other run must lie strictly (`> EPS_COINCIDE`) on one side of this run’s supporting line; `n̂_i` points to that side. Otherwise refuse `STRIP`. (Also catches the other wall crossing this supporting line beyond the finite segment, which the segment-intersection check misses.)
3. **Centers:** `C_i = P_i + R · n̂_i`.
4. **Far common external tangent (equal radii):** let `û = unit(C_b − C_a)` and let `m̂` be the unit normal to `û` with `m̂ · (d̂_a + d̂_b) > 0`. Then `T_i = C_i + R · m̂`. Refuse `TANGENT` if `|C_b − C_a| ≤ EPS_COINCIDE` or `|m̂ · (d̂_a + d̂_b)| ≤ EPS_CONSTRUCTION` (includes mixed-end hints: one top + one bottom).
5. **Hostable / clearance:** circle overlap is irrelevant for equal radii. Require connector length `|T_b − T_a| > EPS_COINCIDE` and both arc sweeps (step 6) in `(0°, 180°)` exclusive. Otherwise refuse `TOO_NARROW`. For parallel walls this means `W > 2R`; semicircle-only (`W = 2R`) is deferred to Later. Also refuse `INTERSECT` if either arc or the connector touches either selected wall except at its own `P_i`.
6. **Arcs:** turning direction = the rotation that takes `d̂_i` to `n̂_i`. Sweep from `P_i` to `T_i` in that direction; require `0 < sweep < 180°`, otherwise refuse `TOO_NARROW`. Assign `start_deg`/`end_deg` so the counter-clockwise `Arc` covers that sweep (start at `P_i` if the turn is CCW, at `T_i` if CW — same span-assignment spirit as `fillet_two_lines`). Parallel walls perpendicular to the connector → 90° sweeps.
7. **Connector:** `Seg(T_a → T_b)` (placeholder eid).
8. **No wall mutation.** Selected runs unchanged.

### Invariants (tests)

- Each arc endpoint matches the chosen wall endpoint within `EPS_COINCIDE` (no `==` on coordinates — AGENTS invariant 2); `|C_i − P_i| = R`; `|C_i − T_i| = R` (within construction eps).
- Arc tangent at `P_i` is parallel to the wall (dot of radius `C_i→P_i` with wall unit ≈ 0).
- Connector is perpendicular to both radii `C_i→T_i` (tangent identity).
- Unchosen wall endpoints unchanged under `apply_edit`.
- `state.dogbones` length unchanged.

---

## Engine API

```
close_pocket(primitives, eid1, eid2, hint1, hint2, r) -> EditResult
```

Implementation home: `rules/manual_edit.py` (next to `fillet_two_lines`) **or** a small `rules/pocket_closer.py` imported by it / the UI. Prefer discoverability beside other Tools-rail edits.

### Pipeline

1. Validate `r`; resolve promoted runs; refuse `UNKNOWN_EDGE` / `SAME_EDGE`.
2. Resolve `P_a`, `P_b` from hints; refuse `DEGENERATE_HINT`.
3. Refuse finite-segment intersection / overlap (`INTERSECT`).
4. Build inward normals + centers; refuse `STRIP`.
5. Far common external tangent → `T_a`, `T_b`; refuse `TANGENT` / `TOO_NARROW`; refuse `INTERSECT` if arcs/connector touch a selected wall except at `P_i`.
6. Build two `Arc`s + one `Seg` (placeholder eids).
7. `trims = []`; `deletions = []`; `additions = [arc_a, arc_b, connector]`.

### Pinned refusal prefixes

`POCKET_CLOSER` (bad R) · `SAME_EDGE` · `UNKNOWN_EDGE` · `DEGENERATE_HINT` · `INTERSECT` · `TOO_NARROW` · `STRIP` · `TANGENT` · pin exact ASCII strings at implement time in `rules/` + `ui/messages.py`.

---

## UI

| File | Role |
|------|------|
| `ui/pocket_closer_fsm.py` | Two-pick FSM (mirror `ui/radius_fsm.py`): pick A → pick B → preview → Confirm / Esc |
| `ui/pocket_closer_panel.py` | Bare Tools child: mode button, hint, canvas bind, flash walls, preview arcs+connector, Confirm pill |
| `ui/tools_panel.py` | Add `("pocket_closer", …)` to `_TOOL_CHOICES` after `radius`; wire model/stack/`force_exit`/clear like siblings |
| `ui/messages.py` | `POCKET_CLOSER_*` strings (toggle, hint, statuses, toast, pill) |
| `app.py` | Forward the existing `get_radius_mm` into `ToolsPanel` (already wired for Radius); expose the new panel; sibling mode exit via Tools unchanged |

Hint copy (pin at implement): e.g. click each wall **near the end to close**.

---

## Docs / ADR at implement time

1. Write **ADR-044** in `documentation/DECISIONS.md` (Tools-rail pocket closer; add-only; R from dogbone diameter; not a Dogbone; `EditResult` apply; non-parallel allowed).
2. Amend `documentation/CONTRACTS.md` §2 with `close_pocket` + pinned refusals.
3. Session log under `documentation/sessions/YYYY-MM-DD-POCKET-CLOSER.md` (brief read, contracts section read, pre/post `pytest -q`).
4. Optional one-line note in `ISSUES.md` (implementing session owns any new row; do not edit other sessions’ rows).

---

## Tests / DoD

- Headless parallel 90° golden: walls distance `W > 2R` (including a case with `2R < W < 4R`); arcs 90°; connector length `W − 2R` (±eps); centers inset `R` from walls; unchosen ends unchanged after `apply_edit`.
- Non-parallel (e.g. 10° relative yaw), non-intersecting: tangent identities hold; connector length > 0.
- Promoted multi-member wall: arc attaches at the run-extent endpoint; member eids unchanged (ADR-012).
- Refusals: same edge; bad R; intersecting segments; `W < 2R` (`TOO_NARROW`); near-collinear `STRIP`; mid-span click `DEGENERATE_HINT`; mixed-end hints → `TANGENT`; staggered ends with non-positive connector / sweep ≥ 180° → `TOO_NARROW`.
- `apply_edit` adds exactly 2 arcs + 1 seg; does **not** append `dogbones`; undo restores.
- FSM: two-pick → confirm → `applied_count` (Radius pattern).
- Pre-change and post-change `pytest -q` green.
- GUI human checklist: pick two pocket walls near the open end, Confirm, arcs+bar appear, opposite ends still sharp, undo restores.

---

## Later (explicitly not this brief)

Replace/delete existing closer on that side; split-at-T / VCarve micro-gap export; auto pocket detection; closing with a semicircle only (no connector); arc or polyline walls; independent R field; dogbone-queue integration.
