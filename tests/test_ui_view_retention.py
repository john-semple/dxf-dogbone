"""Confirms never yank the view (user request 2026-11-04).

Dogbone: after the preview's close-up auto-zoom, Confirm returns to the
view from BEFORE that close-up (the same restore Esc performs) — the
2026-10-07 zoom-out-to-fit is reversed. Apply All / Undo / Redo keep the
view; Revert is the one deliberate refit. Tools column (trim / extend /
complete / radius): Confirm redraws at the current view, no refit
anywhere. (connect_panel.py is an ADR-034 orphan — not constructible,
not wired — so it has no test here; its apply also passes refit=False.)
"""
from __future__ import annotations

import math

import pytest

from geometry.entities import Arc, Pt, Seg
from model.model import Model
from model.snapshots import SnapshotStack
from model.state import ModelState
from ui.canvas_view import Viewer
from ui.transform import ViewTransform
from ui.workflow import WorkflowState

# a view that is clearly NOT any fit() result
_USER_VIEW = ViewTransform(scale=5.0, ox=123.0, oy=45.0)


def _root():
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display for tkinter: {exc}")
    root.withdraw()
    return root


def _corner_model() -> Model:
    return Model(ModelState(primitives=[
        Seg(eid="H", a=Pt(0.0, 0.0), b=Pt(20.0, 0.0)),
        Seg(eid="V", a=Pt(0.0, 0.0), b=Pt(0.0, 20.0)),
    ]))


def test_ui_dogbone_confirm_restores_view_before_closeup():
    """Confirm enqueues, then lands back on the user's pre-close-up view
    (was: fit-the-whole-part). Apply All / Undo / Redo keep that view;
    Revert deliberately refits."""
    from ui.apply_panel import ApplyAllWorkflowUI

    root = _root()
    try:
        viewer = Viewer(root, width=1100, height=750)
        model = _corner_model()
        viewer.set_model(model.state)
        viewer.transform = _USER_VIEW
        ui = ApplyAllWorkflowUI(
            viewer, model, root, SnapshotStack(model),
            on_status=lambda _s: None)
        ui.start()
        assert ui.fsm.state == WorkflowState.PICK_EDGE1

        # two edge picks on the 90-degree corner
        ui.fsm.click_world(Pt(10.0, 0.5))
        assert ui.fsm.state == WorkflowState.PICK_EDGE2
        ui.fsm.click_world(Pt(0.5, 10.0))
        assert ui.fsm.state == WorkflowState.GHOSTS_VISIBLE
        assert ui.fsm.ghosts

        # side pick -> SIDE_PICKED -> the shell's sync auto-zooms close-up
        g = ui.fsm.ghosts[0]
        ui.fsm.pick_ghost(g.side, g.side_flip)
        ui._sync_view()
        assert ui.fsm.state == WorkflowState.SIDE_PICKED
        assert ui.viewer.transform != _USER_VIEW, "close-up did not zoom"
        assert ui._view_before_zoom == _USER_VIEW

        # defensive: pre-decide any pending flag so confirm is not gated
        if ui.fsm.preview is not None:
            seeded = False
            for f in ui.fsm.preview.flags:
                if f.decision is None:
                    model.state.flag_decisions[f.eid] = "keep"
                    seeded = True
            if seeded:
                ui.fsm.recompute()
                ui._sync_view()

        res = ui.confirm_click()
        assert res is not None and res.ok
        assert len(ui.queue.queue) == 1
        assert ui.viewer.transform == _USER_VIEW, \
            "confirm must return to the pre-close-up view, not fit"

        # Apply All keeps the view
        applied, skips = ui.apply_all()
        assert applied == 1 and skips == []
        assert len(model.state.dogbones) == 1
        assert ui.viewer.transform == _USER_VIEW, "apply all must not refit"

        # Undo (batch) keeps the view; corners back on the queue
        assert ui.undo()
        assert len(model.state.dogbones) == 0
        assert len(ui.queue.queue) == 1
        assert ui.viewer.transform == _USER_VIEW, "undo must not refit"

        # Redo keeps the view
        assert ui.redo()
        assert len(model.state.dogbones) == 1
        assert ui.viewer.transform == _USER_VIEW, "redo must not refit"

        # Revert deliberately refits: fit() afterwards changes nothing
        assert ui.revert_to_original()
        assert ui.viewer.transform != _USER_VIEW, "revert should refit"
        fitted = viewer.transform
        viewer.fit()
        assert viewer.transform == fitted, \
            "revert must leave the view already fitted"
    finally:
        root.destroy()


def test_ui_radius_confirm_keeps_view():
    from ui.radius_panel import RadiusPanel

    root = _root()
    try:
        viewer = Viewer(root, width=1100, height=750)
        model = _corner_model()
        viewer.set_model(model.state)
        panel = RadiusPanel(root, viewer, model, stack=SnapshotStack(model),
                            get_radius_mm=lambda: 2.0)
        panel.toggle_mode()
        viewer.transform = _USER_VIEW
        panel.fsm.click_world(Pt(10.0, 0.5))
        panel.fsm.click_world(Pt(0.5, 10.0))
        assert panel.fsm.pending is not None and panel.fsm.pending.ok
        res = panel.confirm_click()
        assert res is not None and res.ok
        assert panel.fsm.applied_count == 1
        assert viewer.transform == _USER_VIEW, "radius confirm must not zoom"
    finally:
        root.destroy()


def test_ui_extend_confirm_keeps_view():
    from ui.extend_panel import ExtendPanel

    root = _root()
    try:
        viewer = Viewer(root, width=1100, height=750)
        model = Model(ModelState(primitives=[
            Seg(eid="S", a=Pt(10.0, 0.0), b=Pt(20.0, 0.0)),
            Seg(eid="W", a=Pt(0.0, -5.0), b=Pt(0.0, 5.0)),
        ]))
        viewer.set_model(model.state)
        panel = ExtendPanel(root, viewer, model, stack=SnapshotStack(model))
        panel.toggle_mode()
        viewer.transform = _USER_VIEW
        panel.fsm.click_world(Pt(10.0, 0.0))
        panel.fsm.click_world(Pt(0.0, 0.0))
        assert panel.fsm.pending is not None and panel.fsm.pending.ok
        res = panel.confirm_click()
        assert res is not None and res.ok
        assert panel.fsm.applied_count == 1
        assert viewer.transform == _USER_VIEW, "extend confirm must not zoom"
    finally:
        root.destroy()


def test_ui_trim_confirm_keeps_view():
    from ui.trim_panel import TrimPanel

    root = _root()
    try:
        viewer = Viewer(root, width=1100, height=750)
        model = Model(ModelState(primitives=[
            Seg(eid="L1", a=Pt(0.0, 0.0), b=Pt(20.0, 0.0)),
            Seg(eid="W", a=Pt(0.0, 0.0), b=Pt(0.0, 5.0)),
            Seg(eid="T", a=Pt(10.0, -5.0), b=Pt(10.0, 5.0)),
        ]))
        viewer.set_model(model.state)
        panel = TrimPanel(root, viewer, model, stack=SnapshotStack(model))
        panel.toggle_mode()
        viewer.transform = _USER_VIEW
        panel.fsm.click_world(Pt(19.9, 0.05))
        assert panel.fsm.pending is not None and panel.fsm.pending.ok
        res = panel.confirm_click()
        assert res is not None and res.ok
        assert panel.fsm.applied_count == 1
        assert viewer.transform == _USER_VIEW, "trim confirm must not zoom"
    finally:
        root.destroy()


def test_ui_complete_confirm_keeps_view():
    from ui.complete_panel import CompletePanel

    root = _root()
    try:
        viewer = Viewer(root, width=1100, height=750)
        model = Model(ModelState(primitives=[
            Arc(eid="A1", center=Pt(0.0, 0.0), r=5.0,
                start_deg=0.0, end_deg=90.0),
        ]))
        viewer.set_model(model.state)
        panel = CompletePanel(root, viewer, model,
                              stack=SnapshotStack(model))
        panel.toggle_mode()
        viewer.transform = _USER_VIEW
        panel.fsm.click_world(Pt(
            5.0 * math.cos(math.radians(45)),
            5.0 * math.sin(math.radians(45)),
        ))
        assert panel.fsm.pending is not None and panel.fsm.pending.ok
        res = panel.confirm_click()
        assert res is not None and res.ok
        assert panel.fsm.applied_count == 1
        assert viewer.transform == _USER_VIEW, "complete confirm must not zoom"
    finally:
        root.destroy()
