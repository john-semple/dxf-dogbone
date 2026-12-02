# Plan — Long undesignated bends must not die in CASCADE_DANGLING

**Date:** 2026-12-01  
**Trigger:** `L1-servo-holder-6mm-1.3.DXF` — dogbones near (-57.8,-19) and (-51,18) delete the 36.8 mm unmarked bend `64`.  
**Status:** executed 2026-12-01 — see `2026-12-01-LONG-CASCADE.md`.  
**Contracts read:** CONTRACTS §2 `place_corner` (ADR-030/031 notes), SPEC §11.5 LINE rows, ADR-012(b) cascade, ADR-030, ADR-031.  
**Reviews:** [pass 1](b76653c5-fe05-4eeb-a4c3-d3240901fbea) 5.8 revise → [pass 2](be5d6f85-6a92-4bd6-8753-ec1877e57c23) **7.9 ship**.

---

## 1. Problem (verified)

ADR-030 already says: undesignated LINE longer than `DELETE_MAX_MM` (3 mm) with only one end in the relief → **trim**, not delete; cascade then **skips** that trim eid.

On this part the bend T-junctions into a rebuilt edge **mid-segment**, on the **overshoot past the apex**, **outside the disk**:

| Corner | Edges | Apex | Victim | Length | Flag |
|--------|-------|------|--------|--------|------|
| Top | `D2`+`D5` | (-51.89, 18.4) | `64` | 36.8 mm | `CASCADE_DANGLING` |
| Bottom | `C4`+`C1` | (-51.89, -18.4) | `64` | 36.8 mm | `CASCADE_DANGLING` |

Geometry (top corner, R=1.5875):

- Rebuild removed portion on `D2`: x=-50.825 → -54.135 (crosses apex at -51.89; ~1.07 mm overshoot past apex).
- Bend tip at (-51.83, 18.4) lies on that stub (`point_seg_dist == 0`).
- Tip dist-to-center **1.630** > R **1.5875** → not “end in relief.”
- Body does **not** enter the disk interior (else truth table would have raised `CHORD_CROSSER`, not cascade). So “bend crosses the cut” is false for this part; the tip only sits on the cut-back overshoot.

Why ADR-030 never fires / cascade kills it:

1. Truth table: neither end in relief; segment does not hit disk interior → no trim, no chord flag.
2. Cascade: tip on removed portion + **no adjacency neighbor** (T-junction mid-edge; adjacency uses endpoints only) → default delete. **No length guard.**
3. Layer `0` → fold auto-preselect never marks `64`. Designating protects + ADR-031 trim — but unmarked bends are in ADR-030’s original intent.

Contour `66` (L=16.96 on some picks) can hit the same cascade length hole; keeping it may leave an open profile — accepted V1 consequence (manual trim/delete); do **not** invent mid-edge snap topology here (AGENTS #6).

---

## 2. Goal

Close the hole: a straight undesignated line longer than `DELETE_MAX_MM` must not be cascade-deleted when it butts into a cut-back edge portion. Short tear stubs (≤ 3 mm) keep today’s cascade delete.

Non-goals:

- Do not change designated-fold protection (ADR-031).
- Do not change `DELETE_MAX_MM` without a new ADR.
- Do not invent mid-segment adjacency / T-junction topology.
- Do not require fold designation to keep long bends.
- Do not cut deletion preview (AGENTS #5).
- Do **not** attempt relief-trim inside cascade (unreachable — see §3).

---

## 3. Why cascade trim is unreachable (review finding)

Pipeline order: truth table → rebuild → cascade.

- One end in relief → truth table already trimmed (eid in `trimmed`) or deleted → cascade skips.
- Segment hits relief interior → `CHORD_CROSSER` → eid in `flagged` → cascade skips.
- Therefore any `Seg` that reaches the cascade dangling branch is **not** trim-eligible by ADR-030 helpers. Calling `_trim_long_line` again returns `None`.

**Servo outcome under a correct fix:** **keep + warning**, not trim.

---

## 4. Recommended design (revised Option A)

### 4.1 Code — one branch in `_cascade` (`rules/engine.py`)

Keep `_cascade` signature unchanged. Add a local `long_kept: set[str]` and include it in the top-of-loop skip conditions (alongside `deleted` / `protected` / `flagged` / `cascade_flagged` / `trimmed`). After `if not remaining:`, before the existing flag code:

```text
if (
    raw is None
    and isinstance(e, Seg)
    and go.dist(e.a, e.b) > DELETE_MAX_MM
    and any(  # at least one end OFF the cut-back portions
        all(go.point_seg_dist(Pt(*p), old, new) > eps_coincide
            for (old, new) in removed_portions)
        for p in attachment_points(e)
    )
):
    warnings.append(f"CASCADE_LONG_KEEP: {e.eid} length > {DELETE_MAX_MM}; left unchanged")
    long_kept.add(e.eid)
    continue
# else: existing CASCADE_DANGLING flag + delete/keep/invalid semantics
```

Length split must stay byte-identical to the truth table (`>` vs `<= DELETE_MAX_MM`). Scope: `Seg` only (ADR-030); promoted members already protected before this branch.

**Both-ends-on-removed:** long Seg whose **every** attachment point lies on a removed portion → today’s flag-and-delete (not rescued). Covers collinear scrap / bridge along the stub.

**Sticky decisions (ADR-009 / ADR-016):**

- Absent decision + long Seg + ≥1 end off removed → keep + warning once (via `long_kept`).
- `flag_decisions[eid] == "delete"` → still emit `CASCADE_DANGLING` with that decision (never silent delete).
- `"keep"` → unchanged (survives with flag).

Protected / already-flagged / already-trimmed paths unchanged. No widen/capsule branching needed in cascade.

### 4.2 Docs

- **ADR-042** amending **ADR-012(b)** (cascade) and **ADR-030**: cascade never default-deletes undesignated LINE longer than `DELETE_MAX_MM` when ≥1 end is off the cut-back stub; keep + `CASCADE_LONG_KEEP` warning (once); explicit stored `delete` still surfaces as `CASCADE_DANGLING`.
- Note open-contour-gap consequence for long non-fold lines (manual tools).
- Record that **Apply All does not surface engine warnings** (only refusals / pending flags); single-corner preview already shows `res.warnings` via `Workflow.summary_line()` — no UI change required for the single-corner path.
- SPEC §11.5 attachment/cascade note; CONTRACTS §2 `place_corner` one-liner; pin warning lead-in if CONTRACTS lists warning strings.
- Update `_cascade` docstring ADR-030 sentence.
- Session log with pre/post pytest. Do not edit `ISSUES.md` unless promoted to a mini-sprint row.

### 4.3 UX

- Single-corner: `CASCADE_LONG_KEEP` already appears in `Workflow.summary_line()` (`refusals + warnings`) while `SIDE_PICKED` — **no toast / no UI patch**.
- Apply All: accept silent keep; document in ADR-042 (adding an info list would be scope creep).
- Tour mode: confirm no dependence on cascade flag count; run `tools/verify_gui.py` as gate.
- Deletion preview: fewer red deletions — nothing cut from preview pipeline (AGENTS #5).
- Warning is preview-lifetime only (cleared after Confirm/Apply); same as other engine warnings today.

### 4.4 Tests

**Engine** (`tests/test_engine_truth_table.py`):

1. **Synthetic servo pin:** 90° corner; edge1 overshoots past apex; vertical LINE > 3 mm tip on overshoot **outside** disk, body away from disk. Expect: not in `deletions`, no flag on that eid, `CASCADE_LONG_KEEP` warning **exactly once** (fixture must force a second cascade pass via another short deletion), **no trim**.
2. Boundary: 2.9 mm T-junction stub still cascade-deletes; 3.1 mm kept + warning once.
3. Sticky `delete` on long eid → `CASCADE_DANGLING` flagged (visible), not silent.
4. Widen (retarget-to-`q`, longer removed portion): long line still kept, no capsule-specific cascade code.
5. Both ends on removed portion (long bridge/scrap along stub): still `CASCADE_DANGLING` + delete.
6. Transitivity: short stub attached to a kept long line at a removed-portion vertex still dangles + deletes.
7. Existing ADR-030 / designated-fold tests stay green.

**UI / Apply All** (existing ApplyQueue test file, not the engine truth-table file):

8. Two-corner Apply All style: `applied == 2`, `skips == []`, long bend eid still in model after both applies.

**CI:** no Documents-path servo DXF. Manual servo check in session log only.

### 4.5 Gates

1. Pre-change `pytest -q` pasted in session log (AGENTS).
2. Implement; `pytest -q` green.
3. `tools/verify_gui.py` (at least existing drives; folds/cascade paths if applicable).
4. Architecture matrix green.
5. Manual: servo DXF, both T-junction dogbones — `64` kept, Confirm not blocked by CASCADE on `64`, warning visible.

---

## 5. Implementation order

1. Pre-change pytest → session log header.
2. Failing tests (§4.4).
3. One-branch cascade patch.
4. ADR-042 + SPEC/CONTRACTS / docstring.
5. pytest + verify_gui; manual servo note.
6. Final session log.

---

## 6. Risks (revised)

1. ~~Trim in cascade~~ — **dropped**; unreachable after truth table.
2. Stale sticky `delete` — must remain flagged/visible (covered in §4.1).
3. Open contour gap when keeping long non-fold lines (e.g. `66`) — accepted V1; manual edit; do not grow into topology work.
4. Warning invisibility — UX check required (§4.3).
5. Long true orphan scrap kept with warning — user deletes via trim tool; OK.

---

## 7. Acceptance

- Undesignated LINE > 3 mm with ≥1 end off the cut-back stub is never removed solely by default `CASCADE_DANGLING`.
- Servo-style unmarked bend at both T-junctions: **kept**, `CASCADE_LONG_KEEP` once, not deleted, not flagged.
- Long LINE with **both** ends on removed portions: still cascade-deleted with flag.
- Tear stubs ≤ 3 mm: still cascade-deleted with flag.
- Explicit sticky `delete` on a long line: still flagged (visible), not silent.
- Designated folds: still never deleted; ADR-031 trim unchanged.
- Docs: ADR-042 + SPEC/CONTRACTS; session log; pytest green.

---

## Appendix — Reviewer scorecards

### Pass 1 — [plan review](b76653c5-fe05-4eeb-a4c3-d3240901fbea) — 5.8 revise

| Factor | Score |
|--------|------:|
| Problem fidelity | 7 |
| Correctness of proposed behavior | 5 |
| Contract / ADR fit | 6 |
| Minimal scope | 6 |
| API / layering | 7 |
| Edge-case coverage | 5 |
| Test plan quality | 5 |
| UX / Confirm blocking | 6 |
| Risk honesty | 5 |
| Implementability | 6 |

Main fix applied: drop unreachable cascade-trim → keep+warn; ADR-042 amends 012b+030.

### Pass 2 — [plan review](be5d6f85-6a92-4bd6-8753-ec1877e57c23) — 7.9 ship

| Factor | Score | Δ |
|--------|------:|---|
| Problem fidelity | 9 | +2 |
| Correctness of proposed behavior | 7 | +2 |
| Contract / ADR fit | 9 | +3 |
| Minimal scope | 9 | +3 |
| API / layering | 9 | +2 |
| Edge-case coverage | 7 | +2 |
| Test plan quality | 7 | +2 |
| UX / Confirm blocking | 7 | +1 |
| Risk honesty | 8 | +3 |
| Implementability | 8 | +2 |

Implementer must still fold in (now in §4.1–4.4):

1. `long_kept` set so the warning emits once across cascade loop passes.
2. Rescue only if ≥1 end is off removed portions; both-ends-on-stub stays delete.
3. UX: single-corner summary already shows warnings; ADR notes Apply All stays silent; Apply All test lives in UI test file.
