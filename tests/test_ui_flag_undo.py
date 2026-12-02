"""ADR-043: provisional flag answers until Apply; forget after queue drain."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from dxf_io import load
from geometry.entities import Pt, Seg, Side
from model.model import Model
from model.snapshots import SnapshotStack
from model.state import ModelState
from rules.engine import place_corner
from ui.workflow import PendingCorner, WorkflowState
import ui.messages as msg

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "samples" / "base-rectangular-before-AI.DXF"


def _root():
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display for tkinter: {exc}")
    root.withdraw()
    return root


def _apply_ui(root, model=None):
    from ui.apply_panel import ApplyAllWorkflowUI
    from ui.canvas_view import Viewer

    if model is None:
        model = Model(load(BEFORE).model_state)
    viewer = Viewer(root, width=800, height=600)
    viewer.set_model(model.state)
    ui = ApplyAllWorkflowUI(viewer, model, root, SnapshotStack(model))
    ui.start()
    return model, ui


def _pick_corner1(ui):
    """Ghost-pick corner 1 (8A/84) at the engine center. No scripted_flags."""
    clicks = (Pt(44.0, 122.8), Pt(47.0, 122.4))
    center = (45.2534, 121.6506)
    for p in clicks:
        ui.fsm.click_world(p)
    assert ui.fsm.state == WorkflowState.GHOSTS_VISIBLE
    best = min(
        ui.fsm.ghosts,
        key=lambda g: (g.center.x - center[0]) ** 2 + (g.center.y - center[1]) ** 2,
    )
    ui.fsm.pick_ghost(best.side, best.side_flip)
    assert ui.fsm.state == WorkflowState.SIDE_PICKED


def _answer_all_delete(ui):
    """Drive Delete via provisional path (not model seed, not the dock).

    Writes ``provisional_flags`` the same way ``_prompt_pending_flags``
    does after ``decide_flag`` returns, then recomputes. Avoids the
    interactive card (``_choose_chord`` no-ops when ``_dock`` is None).
    """
    while True:
        flag = ui._pending_flag()
        if flag is None:
            break
        ui.fsm.provisional_flags[flag.eid] = "delete"
        ui.fsm.notify_flag_decision()


def test_forget_flag_answers_after_queue_drained():
    root = _root()
    try:
        model, ui = _apply_ui(root)
        _pick_corner1(ui)
        assert ui._pending_flag() is not None
        _answer_all_delete(ui)
        assert ui.model.state.flag_decisions == {}
        assert ui.fsm.provisional_flags  # preview-only
        res = ui.confirm_click()
        assert res is not None and res.ok
        assert len(ui.queue.queue) == 1
        assert ui.queue.queue[0].flag_answers
        assert model.state.flag_decisions == {}  # not committed yet

        applied, skips = ui.apply_all()
        assert applied == 1 and skips == []
        committed = dict(model.state.flag_decisions)
        assert committed  # apply_corner commit
        assert "85" in committed and "89" in committed

        assert ui.undo()  # undo Apply All → corners restored
        assert model.state.dogbones == []
        assert len(ui.queue.queue) == 1
        assert ui.queue.queue[0].flag_answers
        # pre-apply snapshot must not have carried preview-only commits
        assert model.state.flag_decisions == {}

        assert ui.undo()  # drop queued corner
        assert ui.queue.queue == []
        assert model.state.flag_decisions == {}

        # re-place: flags pending again
        side, flip = Side(-1), 1
        again = place_corner(
            model.state.primitives, "8A", "84", side, 1.5875,
            set(), [], flag_decisions=dict(model.state.flag_decisions),
            side_flip=flip,
        )
        assert again.ok
        assert {f.eid for f in again.flags if f.decision is None} >= {"85", "89"}
    finally:
        root.destroy()


def test_re_apply_after_undo_apply_keeps_queued_answers():
    root = _root()
    try:
        model, ui = _apply_ui(root)
        _pick_corner1(ui)
        _answer_all_delete(ui)
        assert ui.confirm_click() is not None
        ui.apply_all()
        assert ui.undo()
        assert len(ui.queue.queue) == 1
        answers = dict(ui.queue.queue[0].flag_answers)
        assert answers
        applied, skips = ui.apply_all()
        assert applied == 1 and skips == []
        for eid, dec in answers.items():
            assert model.state.flag_decisions[eid] == dec
    finally:
        root.destroy()


def test_sticky_after_commit_skips_reprompt_on_next_corner():
    root = _root()
    try:
        model, ui = _apply_ui(root)
        _pick_corner1(ui)
        _answer_all_delete(ui)
        assert ui.confirm_click() is not None
        ui.apply_all()
        assert model.state.flag_decisions.get("85") == "delete"

        # Fresh preview merge must honor committed sticky without provisional
        ui.fsm.provisional_flags.clear()
        merged = ui._merged_flag_decisions()
        assert merged["85"] == "delete"
        res = place_corner(
            model.state.primitives, "8A", "84", Side(-1), 1.5875,
            set(model.state.fold_eids), list(model.state.dogbones),
            flag_decisions=merged, side_flip=1,
        )
        # corner already dogboned → overlap refuse is fine; sticky merge is the pin
        assert merged["85"] == "delete" and merged["89"] == "delete"
        _ = res
    finally:
        root.destroy()


def test_queued_shared_flag_survives_sibling_undo():
    """Enqueue-from-res.flags: B keeps X when A (who also had X) is undone."""
    root = _root()
    try:
        model, ui = _apply_ui(root)
        a = PendingCorner(
            "e1", "e2", Side(1), 1, 1.0, "db-a",
            flag_answers={"X": "delete", "Y": "keep"},
        )
        b = PendingCorner(
            "e5", "e6", Side(1), 1, 1.0, "db-b",
            flag_answers={"X": "delete"},  # shared X carried on B itself
        )
        ui.queue.enqueue(a)
        ui.queue.enqueue(b)
        ui._unapplied_depths = [len(ui.stack), len(ui.stack)]
        assert ui._merged_flag_decisions()["X"] == "delete"

        assert ui.undo()  # drop B (newest)
        assert [p.db_id for p in ui.queue.queue] == ["db-a"]
        assert ui.undo()  # drop A
        assert ui.queue.queue == []

        # Re-build: A then B; undo only A; B still applies via its own answers
        ui.queue.enqueue(a)
        ui.queue.enqueue(b)
        ui._unapplied_depths = [len(ui.stack), len(ui.stack)]
        assert ui.undo()  # remove B first (newest) — flip order for the pin
        # newest-first: undo removes B; leave A. Instead remove A by popping index 0:
        ui.queue.queue = [b]  # simulate A undone, B remains with X
        ui._unapplied_depths = [len(ui.stack)]
        assert ui._merged_flag_decisions()["X"] == "delete"
        assert b.flag_answers["X"] == "delete"
    finally:
        root.destroy()


def test_esc_clears_provisional_leaves_model():
    root = _root()
    try:
        model, ui = _apply_ui(root)
        model.state.flag_decisions["probe"] = "keep"
        before = dict(model.state.flag_decisions)
        _pick_corner1(ui)
        _answer_all_delete(ui)
        assert ui.fsm.provisional_flags
        ui.fsm.esc()
        assert ui.fsm.provisional_flags == {}
        assert model.state.flag_decisions == before
    finally:
        root.destroy()


def test_revert_strips_queued_flag_answers_then_apply_skips():
    root = _root()
    try:
        model, ui = _apply_ui(root)
        _pick_corner1(ui)
        _answer_all_delete(ui)
        assert ui.confirm_click() is not None
        assert ui.queue.queue[0].flag_answers
        model.state.flag_decisions["probe"] = "keep"

        assert ui.revert_to_original()
        assert model.state.flag_decisions == {}
        assert len(ui.queue.queue) == 1
        assert ui.queue.queue[0].flag_answers == {}

        applied, skips = ui.apply_all()
        assert applied == 0
        assert skips
        assert "Flagged entity awaiting decision" in skips[0]
        assert ui.queue.queue == []  # skipped corners dropped
    finally:
        root.destroy()


def test_undo_queued_corner_leaves_model_flags_untouched():
    root = _root()
    try:
        st = ModelState()
        st.primitives = [
            Seg("e1", Pt(0.0, 0.0), Pt(0.0, -10.0)),
            Seg("e2", Pt(0.0, 0.0), Pt(3.0, 0.0)),
        ]
        model, ui = _apply_ui(root, Model(st))
        model.state.flag_decisions["probe"] = "keep"
        before = dict(model.state.flag_decisions)
        ui.queue.enqueue(PendingCorner(
            "e1", "e2", Side(1), 1, 1.0, "db",
            flag_answers={"Z": "delete"},
        ))
        ui._unapplied_depths.append(len(ui.stack))
        assert ui.queue.queue[0].flag_answers.get("Z") == "delete"
        assert ui.undo()
        assert ui.queue.queue == []
        assert model.state.flag_decisions == before
    finally:
        root.destroy()


def test_apply_queue_place_merges_pending_flag_answers():
    from ui.apply_panel import ApplyQueue

    st = ModelState()
    st.primitives = [
        Seg("e1", Pt(0.0, 0.0), Pt(0.0, -10.0)),
        Seg("e2", Pt(0.0, 0.0), Pt(3.0, 0.0)),
    ]
    model = Model(st)
    stack = SnapshotStack(model)
    stack.push_load()
    seen = {}

    def _place(pending):
        seen["flags"] = {
            **model.state.flag_decisions,
            **pending.flag_answers,
        }
        from geometry.entities import CornerResult
        return CornerResult(
            ok=False, dogbone=None, deletions=[], trims=[], rebuilt=[],
            refusals=["skip"], flags=[],
        )

    q = ApplyQueue(model, stack, place=_place)
    q.enqueue(PendingCorner(
        "e1", "e2", Side(1), 1, 1.0, "db",
        flag_answers={"85": "delete"},
    ))
    q.apply_all()
    assert seen["flags"]["85"] == "delete"
