# Brief — Line–line Radius Tool (geometry only)

> **Status: Implemented (2026-10-31)**  
> Spec lock: 2026-10-31 (user Q&A: geometry-only = C; R from dogbone diameter = A).  
> Authority: ADR-036.  
> Session log: `documentation/sessions/2026-10-31-ADR-036.md`.

**Cite:** this brief; ADR-036; CONTRACTS §1 `EditResult` / `apply_edit` and §2 `fillet_two_lines`; AGENTS hard invariants. Reuse apex/band helpers from `rules/engine.py` where sensible — do **not** call `place_corner`.

**Out of scope:** junk/gore deletion and flag cards; entry-widen/capsule; arc–line or arc–arc fillet; own radius field on the tool; dogbone-queue / Apply All integration; registering the result as a `Dogbone`.

---

## Problem

Users sometimes need a **true fillet** (short tangent ARC between two straight edges) rather than a dogbone relief. The app already has Tools-rail edits (Trim / Extend / Complete) and a shared tool diameter on the Dogbone panel, but no line–line radiusing path.

## Goal

Add a **Radius** mode under the Tools button column that fillets two LINEs: shorten both edges to tangent points and insert one short ARC. Confirm applies immediately (one snapshot), same shape as Extend/Complete. Radius comes from the Dogbone panel tool diameter (`R = dia/2`).

---

## Locked decisions (Q&A 2026-10-31)

| # | Decision |
|---|----------|
| 1 | **Geometry only** — two edge trims + fillet ARC; no tear junk cleanup |
| 2 | **R** = Dogbone rail tool diameter ÷ 2 (live). Refuse if diameter entry invalid |
| 3 | Lives in **Tools** button column under Trim / Extend / Complete (`ui/tools_panel.py`) |
| 4 | Apply via **`EditResult`**: two trims + one Arc in `additions` → `Model.apply_edit`. Not `apply_corner`; do not append to `state.dogbones` |
| 5 | **Side** from two click hints (Connect-style): each click marks the kept portion of that edge; fillet sits on the apex side of both (unique bisector — no 4-ghost dogbone UI) |
| 6 | Confirm applies immediately; Esc cancels the pending preview. Not queued for Apply All |

### Agent defaults (also locked)

- Reuse `resolve_edge`, `compute_apex`, and the half-angle band constants/strings from the corner engine where they fit.
- Fillet center: `apex + (R / sin α) · û` with `û` the unit bisector of the two apex→hint directions; α = half-angle between those dirs.
- Tangent distance from apex along each edge: `R / tan α`.
- Arc span is the short arc between tangents that does **not** contain the apex (identity: `180° − 2α` for the usual construction).
- Refuse `NOT_HOSTABLE` when either tangent lies off the finite run extent.
- Preview draws the proposed ARC (and optional shortened-edge hints) in the Trim/Extend preview color family.

---

## Engine API

```
fillet_two_lines(primitives, eid1, eid2, hint1, hint2, r) -> EditResult
```

Implementation home: `rules/manual_edit.py` **or** a small `rules/fillet.py` imported by it / the UI. Prefer keeping Tools-rail edits discoverable next to trim/extend/complete.

### Pipeline

1. Resolve promoted runs; refuse `UNKNOWN_EDGE` / `SAME_EDGE` / `RADIUS`.
2. Apex + half-angle band (reuse engine helpers / refusal text where sensible).
3. Per edge: unit direction from apex toward the hint’s projection on the supporting line.
4. Build center and tangent points as above.
5. Hostable gate on both tangents vs run extents.
6. Build short `Arc` (placeholder eid; endpoints = tangents).
7. Two `Trim`s: each promoted-run eid keeps its far endpoint; apex-side endpoint → tangent.
8. `additions = [arc]`; `deletions = []`.

### Pinned refusal prefixes

`RADIUS` · `SAME_EDGE` · `UNKNOWN_EDGE` · `PARALLEL` / `SHALLOW` (or reused engine Refusal text) · `NOT_HOSTABLE` · degenerate-hint / bisector collapse (pin exact string at implement time).

---

## UI

| File | Role |
|------|------|
| `ui/radius_fsm.py` | Two-pick FSM (mirror `ui/connect_fsm.py`): pick A → pick B → preview → Confirm / Esc |
| `ui/radius_panel.py` | Bare Tools child: mode button, hint, canvas bind, flash edges, preview arc, Confirm pill |
| `ui/tools_panel.py` | Add `("radius", …)` to `_TOOL_CHOICES`; wire model/stack/`force_exit`/clear like siblings |
| `ui/messages.py` | `RADIUS_*` strings (toggle, hint, statuses, toast, pill) |
| `app.py` | Pass `get_radius_mm` from `ToolPanel.diameter_mm()`; expose `radius_panel`; sibling mode exit via Tools unchanged |

---

## Docs / ADR at implement time

1. Write **ADR-036** in `documentation/DECISIONS.md` (geometry-only line–line fillet under Tools; R from dogbone diameter; not a Dogbone; `EditResult` apply). *(ADR-035 was already used for extend-to-target.)*
2. Amend `documentation/CONTRACTS.md` §2 with `fillet_two_lines` + pinned refusals.
3. Session log under `documentation/sessions/`.
4. Optional one-line note in `ISSUES.md`; no junk-deletion milestone.

---

## Tests / DoD

- Headless: 90° golden (center at `R√2` from apex, tangents at distance R along edges, 90° arc); 60°/120° span identity; short-edge `NOT_HOSTABLE`; parallel / same-edge / bad R; `apply_edit` leaves two shortened runs + one Arc and does **not** append `dogbones`.
- FSM: two-pick → confirm → `applied_count` (connect/complete pattern).
- Pre-change and post-change `pytest -q` green.
- GUI: human checklist — pick two edges of a sharp corner, Confirm, undo restores.

---

## Later (explicitly not this brief)

Junk/gore deletion with dogbone-style truth table; flag cards; curve fillets; independent R field; dogbone-queue radiusing.
