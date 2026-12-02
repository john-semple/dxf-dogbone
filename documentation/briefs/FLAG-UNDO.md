# FLAG-UNDO — Provisional flag answers until Apply (2026-12-01)

**Status:** done — executed 2026-12-01 (ADR-043; review must-fixes incorporated)  
**Review:** [FLAG-UNDO plan review](7be3b70d-caee-4675-bbec-840b19e6165c) — Verdict: Approve with changes.  
**Owns:** `ui/workflow.py`, `ui/apply_panel.py`, ADR-043 in `documentation/DECISIONS.md`, CONTRACTS notes for `PendingCorner` / sticky scope, tests listed below, session log `documentation/sessions/2026-12-01-FLAG-UNDO.md`.  
**Do not touch:** `annotate/`, `geometry/`, `rules/`, `model/` (unless a one-line comment), `dxf_io/`, annotation UI.

**Cite:** AGENTS.md; this brief; ADR-009/013/016(j)/021(e)/027/029 (amended by ADR-043 as below); CONTRACTS §1 `flag_decisions`, §5 pending-corner undo row; SPEC §11.5 flagged flow + §11.7 undo.

---

## Problem (user-confirmed)

Undo ladder is fine and stays:

1. Undo → rolls back Apply All (dogbones gone; those corners return to the queue).  
2. Further Undos → each queued corner drops off, newest first.  
3. Queue shows empty.

**Bug:** after step 3, re-picking one of those joints still skips Delete/Keep. The answers from the earlier preview are still in `ModelState.flag_decisions`.

Root cause: `_choose_chord` / `decide_flag` write into `model.state.flag_decisions` during preview. Those writes are not tied to the `PendingCorner`. Removing the corner from the queue does not remove the answers. Undo of Apply All restores a pre-apply snapshot that already contains those preview writes (push happens after the writes).

Annotation is unrelated (separate history; not in `ModelState`).

---

## Locked product rule

| Phase | Where Delete/Keep live | Re-prompt? |
|---|---|---|
| Preview (ghost picked, answering cards) | **Provisional** on `WorkflowFSM` + merge of **all queued** `flag_answers` + committed `ModelState.flag_decisions` | Shared eids already answered on an earlier queued or applied corner are **not** asked again |
| After Confirm (corner queued) | **`PendingCorner.flag_answers`** = every decided flag on the confirm-time `CornerResult` (not only this preview's provisional dict) | No — answers travel with that queue item |
| After successful Apply All | **`ModelState.flag_decisions`** via existing `apply_corner` copy from `res.flags` | No — sticky for later corners |
| Undo Apply All (corners restored to queue) | Answers still on those `PendingCorner`s; model back to pre-push (no new commits) | No if you Apply All again; Yes once that corner is undone off the queue **and** no other queued/committed source still carries the eid |
| Undo removes queued corner / Esc abandons preview | That corner's `flag_answers` / provisional discarded (`_clear_pick`) | Yes on a fresh pick when nothing else still supplies the eid |
| Revert-to-Original | Clear `flag_decisions` **and** strip `flag_answers={}` on every **kept** queue item | Fresh pick → re-prompt. **Queued** corners after Revert: Apply All **skips** them (`TOAST_PENDING_FLAG`) and drops them — they are **not** re-asked in place |

Sticky-across-corners stays for (a) committed post-apply decisions and (b) answers already sitting on other items still in the queue. Forgetting after the queue is fully undone is the fix.

---

## ADR-043 (required with the code)

Amends ADR-009; also amends ADR-016(j) (`PendingCorner` fields), ADR-021(e) (similar Go / sticky decide wording — no similar/tour code in tree today, doc only), ADR-027 + ADR-029 (redo-clear list: **committed** sticky flag decision / Apply push clears redo; provisional Delete/Keep does **not**). Note: ADR-042 is LONG-CASCADE; this fix is **ADR-043**.

- **Committed** decisions = `ModelState.flag_decisions`. Written only when `Model.apply_corner` persists `res.flags` (after the Apply All snapshot push). Travel in snapshots; restored by undo of applied geometry; cleared by Revert-to-Original.
- **Provisional / queued** decisions = UI-only: `WorkflowFSM.provisional_flags` + each `PendingCorner.flag_answers`. Not in `ModelState` / `SnapshotStack`. Passed into `place_corner` only via the UI merge.
- Confirm-gate / engine unchanged: one merged `flag_decisions=` dict.

CONTRACTS §1: change "sticky per session" → "sticky once applied; see ADR-043". §5 pending-corner row: name `flag_answers`. SPEC §11.5: one sentence — sticky after apply; queued answers are UI-side until then.

---

## Implementation plan

### 1. `PendingCorner` (`ui/workflow.py`)

```python
flag_answers: dict[str, str] = field(default_factory=dict, compare=False, hash=False)
```

(`frozen=True` + bare dict would break hashing / surprise `__eq__`. Never mutate the dict in place after `replace` — `on_radius_change` and batch `saved_q` may share references.)

### 2. Provisional store + decide path

- Put `provisional_flags: dict[str, str]` on **`WorkflowFSM`**. Clear it inside **`_clear_pick`** (covers Esc, restart, start, post-confirm). Document `pick_ghost` after a refusal that returns to ghosts: provisional stays cleared via `_clear_pick` / re-enter rules chosen in-session and pinned by an Esc/refuse test.
- **`decide_flag` port returns the decision string only** — no model writes in:
  - `WorkflowUI.decide_flag`
  - `ApplyAllWorkflowUI.decide_flag` (drop premature `discard_redo` on provisional)
  - `_ScriptedApplyUI.decide_flag` / `_ScriptedUI.decide_flag` in `tools/verify_gui.py`
- `_prompt_pending_flags` and `_choose_chord` write into `provisional_flags` only.
- Preview merge for `place_preview` / `recompute`:

```python
merged = dict(self.model.state.flag_decisions)
for p in self.queue.queue:          # ApplyAllWorkflowUI / ports must expose queue
    merged.update(p.flag_answers)
merged.update(self.fsm.provisional_flags)   # wins on clash
# place_corner(..., flag_decisions=merged)
```

(Exact wiring: FSM ports or shell method — implementer choice; must include **all queued** answers so shared eids are not re-asked.)

### 3. Enqueue builds `flag_answers` from `res.flags`

Copy happens in **`ApplyAllWorkflowUI.apply`** (where `replace(pending, r=...)` already runs), **not** by copying only `provisional_flags`:

```python
answers = {f.eid: f.decision for f in res.flags if f.decision is not None}
enqueue(replace(pending, r=self.radius(), flag_answers=answers))
```

That captures decisions satisfied by model sticky, other queued corners, or this provisional — so if corner A is later undone off the queue, corner B still carries the eids it relied on and Apply All does not skip B.

### 4. `ApplyQueue._place`

```python
flag_decisions={**self.model.state.flag_decisions, **pending.flag_answers}
```

Push-before-first-mutation unchanged. `apply_corner` remains the commit point.

### 5. Undo / Revert

- ADR-029 ladder unchanged; no extra flag scrub on unapplied undo if answers live only on the `PendingCorner`.
- `revert_to_original`: after `stack.revert()`, `replace` every kept pending with `flag_answers={}`. Queue kept. Document + test: Apply All then skips pending-flag corners and drops them.

### 6. Call-site audit

Grep `flag_decisions[` in `ui/` + `tools/verify_gui.py`. Pre-seed `scripted_flags` into the **model** remains valid only as **already-committed** sticky for a later corner. Pins that prove "forget after drain" must drive answers through the card / `_prompt_pending_flags`, **not** `scripted_flags`.

No similar/tour implementation in tree — ADR-021(e) text only.

### 7. Docs

ADR-043, CONTRACTS, SPEC sentence, session log + pytest paste. Do **not** edit `ISSUES.md`.

---

## Tests (DoD)

**Must stay green:** `pytest -q`; `python tools/verify_m2.py`; `python tools/verify_gui.py --full`.

**Pins:**

1. **Forget after queue drained** — answers via card / `_prompt_pending_flags` only (no `scripted_flags`) → Apply All → Undo Apply → Undo each corner → queue empty → those eids absent from `flag_decisions` → re-place shows `decision is None`.  
2. **Re-Apply All after Undo Apply** — restored `PendingCorner.flag_answers` still apply; no re-prompt.  
3. **Sticky after commit** — applied A commits eid; pick B that flags same eid → no re-prompt.  
4. **Shared flag while both queued** — confirm A with X=Delete; preview B also flags X → no prompt; undo A off queue; Apply All → B still applies (B's `flag_answers` carried X).  
5. **Esc** — Delete, Esc, re-pick → pending again; model dict byte-identical.  
6. **Revert** — committed flags cleared; kept queue items have empty `flag_answers`; Apply All → skip + drop with pending-flag toast (not silent apply, not in-place re-ask).  
7. **Undo queued corner leaves model `flag_decisions` unchanged** (incl. with a pending redo).  
8. Chord-prompt tests: card click updates provisional / preview, **not** model until apply; after apply, model has the commit.  
9. `verify_gui` apply-undo: pre-apply ModelState equality still holds; assert preview-only answers were never in that snapshot.

Update assertions at `tests/test_ui_chord_prompt.py` that currently check the model immediately after Delete.

---

## Out of scope

- Changing the Undo ladder order (ADR-029).  
- Annotate history.  
- Per–Delete/Keep geometry snapshots.  
- Clearing all committed sticky flags on every undo.  
- Keeping queued `flag_answers` through Revert (explicit non-goal; follow-up only if user asks).

---

## Effort / risk

- **Effort:** one focused session (~2–4h) including ADR + tests.  
- **Risk:** medium — shared-queue merge and enqueue-from-`res.flags` are the load-bearing bits; harness `scripted_flags` can hide or falsely fail pin 1 if misused.  
- **One-shot:** yes, with this brief (post-review) followed literally.

---

## Review must-fix (incorporated)

1. Merge every queued corner's `flag_answers` into preview decisions.  
2. Build `flag_answers` at enqueue from `res.flags` in `ApplyAllWorkflowUI.apply`.  
3. `decide_flag` returns decision only; provisional writes in `_prompt_pending_flags` / `_choose_chord`.  
4. `PendingCorner.flag_answers` uses `compare=False, hash=False` (or immutable pairs).  
5. ADR-043 also amends ADR-016(j), 021(e), 027, 029.  
6. Revert table: queued corners are skipped, not re-asked; test that.  
7. Pin 1 avoids `scripted_flags`; clear provisional in `_clear_pick` (+ pin `pick_ghost` refusal behaviour).
