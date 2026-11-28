"""Annotate mode inside the real App (A2a gates 2-8). ONE Tk root + ONE App for
the whole module (a later ``Tk()`` in the same process can stop delivering
events, see ``test_ui_escape``), mapped off-screen so synthetic events reach
the canvas. ``try/except TclError -> skip`` like ``tests/test_ui_escape.py``.
"""
from __future__ import annotations

import json
import shutil
import types
from pathlib import Path

import pytest

from annotate.model import AnnotationSet, Arrow, Callout
from annotate.resolve import target_at
from annotate.sidecar import save_sidecar, sidecar_path
from geometry.entities import Arc, Circ, CornerResult, Dogbone, Pt, Seg, Side
from ui.annotate_fsm import AnnotateMode
from ui.annotate_panel import _SEQS
from ui.apply_panel import ToolPanel  # noqa: F401  (import check only)
from ui.fold_panel import FoldMode
from ui.trim_panel import TrimMode
from ui.workflow import PendingCorner, WorkflowState
import ui.messages as msg

_SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "base-rectangular-before-AI.DXF"


@pytest.fixture(scope="module")
def app():
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display for tkinter: {exc}")
    root.withdraw()
    from app import App

    try:
        a = App(root)
        root.overrideredirect(True)
        root.geometry("1200x800+-2400+-2400")
        root.deiconify()
        root.update()
    except tk.TclError as exc:  # pragma: no cover - environment
        root.destroy()
        pytest.skip(f"cannot map a window: {exc}")
    yield a
    root.destroy()


@pytest.fixture(autouse=True)
def _no_modals(monkeypatch):
    """A sidecar problem must never open a modal (gate 7)."""
    from tkinter import messagebox

    def boom(*a, **k):
        raise AssertionError("a modal dialog was opened")

    for name in ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel"):
        monkeypatch.setattr(messagebox, name, boom)


@pytest.fixture(autouse=True)
def _reset(app):
    app.annotate_panel.force_exit()
    yield
    app.annotate_panel.force_exit()


def open_copy(app, tmp_path: Path, name: str = "part.dxf") -> Path:
    dst = tmp_path / name
    shutil.copy(_SAMPLE, dst)
    app.open_path(dst)
    app.root.update()
    return dst


def circles(app):
    return [e for e in app.model.state.primitives if isinstance(e, Circ)]


def rim(c: Circ) -> Pt:
    return Pt(c.center.x + c.r, c.center.y)


def line_point(app) -> Pt:
    """A point on a straight edge that picks as a LINE (not a hole)."""
    prims = app.model.state.primitives
    eps = app.annotate_panel.eps_pick()
    for e in prims:
        if isinstance(e, Seg):
            mid = Pt((e.a.x + e.b.x) / 2, (e.a.y + e.b.y) / 2)
            hit = target_at(prims, mid, eps)
            if hit is not None and hit.target_kind == "line":
                return mid
    raise AssertionError("no pickable line in the sample")


def screen(app, p: Pt) -> tuple[int, int]:
    sx, sy = app.viewer.transform.to_screen(p)
    return int(round(sx)), int(round(sy))


def gen(app, seq: str, p: Pt | None = None, xy: tuple[int, int] | None = None, **kw):
    x, y = xy if xy is not None else screen(app, p)
    app.viewer.canvas.event_generate(seq, x=x, y=y, **kw)


def click(app, p: Pt, shift: bool = False) -> None:
    pre = "<Shift-" if shift else "<"
    gen(app, f"{pre}ButtonPress-1>", p)
    gen(app, f"{pre}ButtonRelease-1>", p)
    app.root.update()


def enter(app) -> None:
    app.annotate_panel.toggle_mode()
    assert app.annotate_panel.fsm.mode == AnnotateMode.ON


def fsm(app):
    return app.annotate_panel.fsm


def ev(widget):
    return types.SimpleNamespace(widget=widget)


def btn_state(btn) -> str:
    return str(btn.cget("state"))


# ------------------------------------------------------------------ rail
def test_annotate_rail_section_starts_collapsed_and_entry_needs_a_file(app, tmp_path):
    app.clear_session()
    panel = app.annotate_panel
    assert panel.section.title == msg.SECTION_ANNOTATE and panel.section.expanded is False
    panel.toggle_mode()                      # no source file -> refused with a toast
    assert fsm(app).mode == AnnotateMode.OFF
    assert app.status_var.get() == msg.ANNOT_NEED_FILE
    app._toggle_annotate_mode(None)          # N key: same refusal
    assert fsm(app).mode == AnnotateMode.OFF
    app._save_annotations()                  # source_path is None: no-op, no crash

    open_copy(app, tmp_path)
    assert panel.section.expanded is False
    enter(app)
    assert panel.section.expanded is True    # expands on entry
    assert panel.mode_btn.cget("text") == msg.ANNOT_MODE_TOGGLE_OFF
    app._toggle_annotate_mode(None)          # N toggles off
    assert fsm(app).mode == AnnotateMode.OFF
    assert panel.mode_btn.cget("text") == msg.ANNOT_MODE_TOGGLE_ON


# --------------------------------------------------- gate 2: history routing
def test_annotate_history_routing_buttons_and_keys(app, tmp_path):
    open_copy(app, tmp_path)
    panel = app.panel
    app.workflow.stack.push()
    app.model.state.flag_decisions["probe"] = "keep"
    app.workflow.queue.enqueue(
        PendingCorner("e1", "e2", Side(1), 1, 1.5875, "dbx"))
    app.workflow._notify_queue()
    assert btn_state(panel.undo_btn) == "normal" and btn_state(panel.revert_btn) == "normal"
    assert btn_state(panel.apply_btn) == "normal"

    enter(app)
    for b in (panel.undo_btn, panel.redo_btn, panel.revert_btn, panel.apply_btn):
        assert btn_state(b) == "disabled"

    def all_disabled():
        return all(btn_state(b) == "disabled" for b in (
            panel.undo_btn, panel.redo_btn, panel.revert_btn, panel.apply_btn))

    # stack.on_change (site 1: _ensure_workflow; site 2: _retarget_model)
    assert app.workflow.stack.on_change == app._sync_history_buttons
    app.workflow.stack.push()
    assert all_disabled()
    app._retarget_model(app.model, start=False, layer_of=None)
    assert app.workflow.stack.on_change == app._sync_history_buttons
    assert all_disabled()
    app.workflow.stack.push()
    assert all_disabled()
    # _retarget_model cleared the queue: queue a corner again while ON
    app.workflow.queue.enqueue(
        PendingCorner("e1", "e2", Side(1), 1, 1.5875, "dbx"))
    app._sync_history_buttons()
    assert all_disabled()

    # Ctrl+Z / Ctrl+Y act on annotation history only
    app.model.state.flag_decisions["probe"] = "keep"
    c = circles(app)[0]
    fsm(app).click(rim(c))
    assert len(fsm(app).aset.callouts) == 1
    depth = len(app.workflow.stack)
    assert app._on_undo_key() == "break"
    assert fsm(app).aset.callouts == []
    assert app.model.state.flag_decisions["probe"] == "keep"   # geometry untouched
    assert len(app.workflow.stack) == depth
    assert app._on_redo_key() == "break"
    assert len(fsm(app).aset.callouts) == 1

    # exit restores every button from the real geometry state
    app.annotate_panel.toggle_mode()
    assert btn_state(panel.undo_btn) == "normal"
    assert btn_state(panel.revert_btn) == "normal"
    assert btn_state(panel.apply_btn) == "normal"       # queue still has the corner
    assert btn_state(panel.redo_btn) == ("normal" if app.workflow.stack.can_redo() else "disabled")

    # mode OFF: Ctrl+Z is the byte-unchanged geometry undo (ADR-027/029)
    before = len(app.workflow.stack)
    assert app._on_undo_key() == "break"
    assert len(app.workflow.stack) == before - 1 or app.workflow.stack.can_redo()


def test_annotate_open_and_clear_session_exit_the_mode_and_restore_buttons(app, tmp_path):
    open_copy(app, tmp_path)
    app.workflow.stack.push()
    enter(app)
    assert btn_state(app.panel.undo_btn) == "disabled"
    dst2 = tmp_path / "second.dxf"
    shutil.copy(_SAMPLE, dst2)
    app.open_path(dst2)                       # mode exits; buttons follow the NEW stack
    assert fsm(app).mode == AnnotateMode.OFF
    assert btn_state(app.panel.undo_btn) == ("normal" if app.workflow.stack.can_undo() else "disabled")
    assert btn_state(app.panel.revert_btn) == "normal"
    enter(app)
    assert all(btn_state(b) == "disabled" for b in (app.panel.undo_btn, app.panel.revert_btn))
    app.clear_session()
    assert fsm(app).mode == AnnotateMode.OFF
    assert app.annotate_panel._bound is False
    assert btn_state(app.panel.revert_btn) == "normal"   # empty model still has a load snapshot


# --------------------------------------------------- gate 3: key/focus seams
def test_annotate_key_focus_guard_ignores_text_widgets(app, tmp_path):
    from tkinter import ttk

    open_copy(app, tmp_path)
    panel = app.annotate_panel
    entry = app.panel.dia_entry
    combo = panel.preset
    text = panel.text
    for w in (text, entry, combo):
        e = ev(w)
        assert app._toggle_annotate_mode(e) is None
        assert fsm(app).mode == AnnotateMode.OFF
        assert app._on_undo_key(e) is None and app._on_redo_key(e) is None
        app._toggle_trim_mode(e)
        assert app.trim_panel.fsm.mode == TrimMode.OFF
    assert isinstance(combo, ttk.Combobox)

    enter(app)
    fsm(app).click(rim(circles(app)[0]))
    for w in (text, entry, combo):
        e = ev(w)
        assert app._on_delete_key(e) is None          # nothing deleted
        assert len(fsm(app).aset.callouts) == 1
        assert app._on_undo_key(e) is None            # annotation history untouched
        assert len(fsm(app).aset.callouts) == 1
        assert app._toggle_annotate_mode(e) is None
        assert fsm(app).mode == AnnotateMode.ON

    # ev is None (direct calls from existing tests) is NOT a text widget
    assert app._on_undo_key() == "break" and fsm(app).aset.callouts == []
    # non-text widget (the canvas) is acted on
    fsm(app).click(rim(circles(app)[0]))
    assert app._on_delete_key(ev(app.viewer.canvas)) == "break"
    assert fsm(app).aset.callouts == []


def test_annotate_delete_deletes_once_and_is_root_only(app, tmp_path):
    open_copy(app, tmp_path)
    assert "_on_delete_key" in app.root.bind("<Delete>")
    assert app.viewer.canvas.bind("<Delete>") == ""
    assert app._on_delete_key(None) is None            # mode OFF: ignored
    enter(app)
    assert app.viewer.canvas.bind("<Delete>") == ""     # still none on the canvas
    fsm(app).click(rim(circles(app)[0]))
    fsm(app).click(rim(circles(app)[1]))
    assert len(fsm(app).aset.callouts) == 2 and fsm(app).selected_cid == "c2"
    app.viewer.canvas.focus_force()
    app.root.update()
    app.viewer.canvas.event_generate("<Delete>")        # real key event, root binding only
    app.root.update()
    assert [c.cid for c in fsm(app).aset.callouts] == ["c1"]   # exactly one deletion
    assert fsm(app).selected_cid is None
    app.viewer.canvas.event_generate("<Delete>")        # nothing selected: no more deletes
    app.root.update()
    assert [c.cid for c in fsm(app).aset.callouts] == ["c1"]


def test_annotate_escape_is_two_level_and_fires_once(app, tmp_path):
    open_copy(app, tmp_path)
    c = app.viewer.canvas
    before_esc = c.bind("<Escape>")
    assert "_on_esc" in before_esc                       # the workflow's script
    enter(app)
    assert c.bind("<Escape>") == ""                      # no Escape script on the canvas
    fsm(app).click(rim(circles(app)[0]))
    fsm(app).arm_note()
    c.focus_force()
    app.root.update()
    c.event_generate("<Escape>")                          # real event: root binding only
    app.root.update()
    assert fsm(app).mode == AnnotateMode.ON               # level 1 only (one press)
    assert fsm(app).armed is None and fsm(app).selected_cid is None
    assert app._on_escape(None) == "break"                # level 2
    assert fsm(app).mode == AnnotateMode.OFF
    assert c.bind("<Escape>") == before_esc               # restored verbatim
    # level 1 also takes focus off the Text widget and ends its burst
    enter(app)
    fsm(app).click(rim(circles(app)[0]))
    panel = app.annotate_panel
    panel.text.focus_force()
    app.root.update()
    panel.text.insert("end", "x")
    app.root.update()
    assert fsm(app)._text_burst is True
    assert app._on_escape(None) == "break"
    assert fsm(app)._text_burst is False and fsm(app).mode == AnnotateMode.ON
    assert app.root.focus_get() is not panel.text
    assert fsm(app).selected_cid is None
    app._on_escape(None)
    assert fsm(app).mode == AnnotateMode.OFF


def test_annotate_note_text_undo_cannot_cross_callouts(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    panel = app.annotate_panel
    fsm(app).click(rim(circles(app)[0]))
    fsm(app).click(rim(circles(app)[1]))
    fsm(app).select("c1")
    panel.text.insert("end", " first")
    app.root.update()
    fsm(app).select("c2")                  # programmatic load -> edit_reset
    assert panel.text.get("1.0", "end-1c") == fsm(app).selected().text
    import tkinter as tk
    with pytest.raises(tk.TclError):
        panel.text.edit_undo()             # nothing to undo: cannot revert into c1's text
    assert panel.text.get("1.0", "end-1c") == fsm(app).selected().text
    assert fsm(app).aset.callouts[0].text.endswith(" first")


# ------------------------------------ gate 4: isolation, bindings, corner pick
def test_annotate_bindings_replaced_then_restored_and_modes_are_isolated(app, tmp_path):
    open_copy(app, tmp_path)
    c = app.viewer.canvas
    assert set(_SEQS) == {
        "<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>",
        "<Shift-ButtonPress-1>", "<Shift-B1-Motion>", "<Shift-ButtonRelease-1>",
        "<ButtonPress-2>", "<B2-Motion>", "<ButtonRelease-2>",
        "<Button-3>", "<Return>", "<Escape>", "<Double-ButtonPress-1>"}
    before = {s: c.bind(s) for s in _SEQS}
    enter(app)
    during = {s: c.bind(s) for s in _SEQS}
    for s in _SEQS:
        assert during[s] != before[s], s
    assert during["<Escape>"] == ""
    for s in ("<Button-3>", "<Return>"):
        assert "_on_" in during[s] and "workflow" not in during[s]
    app.annotate_panel.toggle_mode()
    assert {s: c.bind(s) for s in _SEQS} == before          # restored verbatim

    # mode isolation both ways
    enter(app)
    app.fold_panel.toggle_mode()
    assert fsm(app).mode == AnnotateMode.OFF and app.fold_panel.fsm.mode == FoldMode.ON
    assert app.annotate_panel._bound is False
    enter(app)
    assert app.fold_panel.fsm.mode == FoldMode.OFF
    app.tools_panel._on_tool_click("trim")
    assert fsm(app).mode == AnnotateMode.OFF and app.trim_panel.fsm.mode == TrimMode.ON
    enter(app)
    assert app.trim_panel.fsm.mode == TrimMode.OFF
    app._toggle_trim_mode(None)                              # T switches over
    assert fsm(app).mode == AnnotateMode.OFF and app.trim_panel.fsm.mode == TrimMode.ON
    app.trim_panel.force_exit()
    assert {s: c.bind(s) for s in _SEQS} == before


def test_annotate_entry_cancels_corner_pick_hides_dock_keeps_queue(app, tmp_path):
    open_copy(app, tmp_path)
    wf = app.workflow
    wf.queue.enqueue(PendingCorner("e1", "e2", Side(1), 1, 1.5875, "dbx"))
    # a half-finished pick
    wf.fsm.state = WorkflowState.PICK_EDGE2
    wf.fsm.edge1_eid = "edge-1"
    enter(app)
    assert wf.fsm.state == WorkflowState.PICK_EDGE1 and wf.fsm.edge1_eid is None
    assert len(wf.queue.queue) == 1
    app.annotate_panel.toggle_mode()

    # a side-picked preview with the dock card on screen
    wf.fsm.state = WorkflowState.SIDE_PICKED
    wf.fsm.edge1_eid = "edge-1"
    wf.fsm.preview = CornerResult(
        ok=True,
        dogbone=Dogbone(
            db_id="t", apex=Pt(10.0, 10.0), center=Pt(11.0, 11.0), r=1.5,
            side=Side(1), edge1_eid="a", edge2_eid="b",
            arc=Arc(eid="arc", center=Pt(11.0, 11.0), r=1.5, start_deg=0.0, end_deg=90.0)),
        deletions=[], trims=[], rebuilt=[], refusals=[], flags=[])
    wf._sync_view()
    assert wf._dock is not None
    enter(app)
    assert wf._dock is None
    assert wf.fsm.state == WorkflowState.PICK_EDGE1 and wf.fsm.preview is None
    assert len(wf.queue.queue) == 1                          # queued corners kept
    app.annotate_panel.toggle_mode()
    assert wf.fsm.state == WorkflowState.PICK_EDGE1

    # fold / trim entry behaviour is untouched: they do NOT cancel a pick
    wf.fsm.state = WorkflowState.PICK_EDGE2
    wf.fsm.edge1_eid = "edge-1"
    app.fold_panel.toggle_mode()
    assert wf.fsm.state == WorkflowState.PICK_EDGE2
    app.fold_panel.toggle_mode()
    wf.fsm.esc()
    wf.queue.clear()


# ----------------------------------------- shell events through real bindings
def test_annotate_canvas_events_add_shift_drag_pan_and_right_click(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    cs = circles(app)
    f = fsm(app)
    click(app, rim(cs[0]))
    assert [c.cid for c in f.aset.callouts] == ["c1"] and f.selected_cid == "c1"
    click(app, rim(cs[1]), shift=True)                       # Shift+click joins c1
    assert [a.target_eid for a in f.aset.callouts[0].arrows] == [cs[0].eid, cs[1].eid]
    assert len(f.aset.callouts) == 1

    # drag the note body: one push, note_pos moves, geometry transform unchanged
    box = f.layout()[0].box
    inside = Pt(box[0] + 0.5 * (box[2] - box[0]), box[3] - 0.3 * (box[3] - box[1]))
    depth = len(f.history._undo)
    t0 = app.viewer.transform
    sx, sy = screen(app, inside)
    gen(app, "<ButtonPress-1>", xy=(sx, sy))
    gen(app, "<B1-Motion>", xy=(sx + 3, sy))                  # under the 5 px threshold
    assert len(f.history._undo) == depth
    gen(app, "<B1-Motion>", xy=(sx + 40, sy + 20))
    gen(app, "<ButtonRelease-1>", xy=(sx + 40, sy + 20))
    app.root.update()
    assert len(f.history._undo) == depth + 1
    assert app.viewer.transform == t0
    new_box = f.layout()[0].box
    assert abs((new_box[0] - box[0]) - 40 / t0.scale) < 1e-6

    # empty-canvas drag pans like the Viewer and adds nothing
    n = len(f.aset.callouts)
    ox = app.viewer.transform.ox
    f.select(None)
    gen(app, "<ButtonPress-1>", xy=(20, 20))   # canvas corner: nothing there
    gen(app, "<B1-Motion>", xy=(60, 45))
    gen(app, "<ButtonRelease-1>", xy=(60, 45))
    app.root.update()
    assert len(f.aset.callouts) == n
    assert abs(app.viewer.transform.ox - (ox + 40)) < 1e-9

    # B2 pan
    ox = app.viewer.transform.ox
    gen(app, "<ButtonPress-2>", xy=(500, 400))
    gen(app, "<B2-Motion>", xy=(530, 400))
    gen(app, "<ButtonRelease-2>", xy=(530, 400))
    app.root.update()
    assert abs(app.viewer.transform.ox - (ox + 30)) < 1e-9

    # Button-3: disarm/clear, consumed (mode stays ON)
    f.select("c1")
    f.arm_note()
    gen(app, "<Button-3>", xy=(300, 300))
    app.root.update()
    assert f.armed is None and f.selected_cid is None and f.mode == AnnotateMode.ON

    # Return is consumed: the workflow's Confirm must not run
    app.workflow.confirm_click = lambda: (_ for _ in ()).throw(AssertionError("confirm ran"))
    app.viewer.canvas.focus_force()
    app.root.update()
    app.viewer.canvas.event_generate("<Return>")
    app.root.update()
    del app.workflow.confirm_click

    # armed note: next click places a free note
    f.arm_note()
    click(app, Pt(0, 0))
    assert f.selected().kind == "free" and f.armed is None


def test_annotate_handle_drag_through_events_pins_and_retargets(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    cs = circles(app)
    f = fsm(app)
    click(app, rim(cs[0]))
    tip = f.layout()[0].arrows[0].tip
    sx, sy = screen(app, tip)
    gen(app, "<ButtonPress-1>", xy=(sx, sy))
    gen(app, "<B1-Motion>", xy=(sx + 8, sy + 8))
    gen(app, "<ButtonRelease-1>", xy=(sx + 8, sy + 8))
    app.root.update()
    assert f.selected_arrow == 0 and f.aset.callouts[0].arrows[0].anchor is not None
    assert f.aset.callouts[0].arrows[0].target_eid == cs[0].eid       # slid, not retargeted
    # drop on a different hole -> retarget
    tip = f.layout()[0].arrows[0].tip
    sx, sy = screen(app, tip)
    dx, dy = screen(app, rim(cs[1]))
    gen(app, "<ButtonPress-1>", xy=(sx, sy))
    gen(app, "<B1-Motion>", xy=(dx, dy))
    gen(app, "<ButtonRelease-1>", xy=(dx, dy))
    app.root.update()
    assert f.aset.callouts[0].arrows[0].target_eid == cs[1].eid


# --------------------------------------------------- gate 5: overlay survival
def test_annotate_overlay_survives_redraw_zoom_and_hook_removal(app, tmp_path):
    open_copy(app, tmp_path)
    v = app.viewer
    c = v.canvas
    plain = v.item_count()
    fsm(app).load_set(fsm(app).aset)
    enter(app)
    fsm(app).click(rim(circles(app)[0]))
    assert len(c.find_withtag("annot")) > 0
    app.annotate_panel.toggle_mode()                          # mode OFF still renders
    assert len(c.find_withtag("annot")) > 0
    v.redraw()                                                # programmatic redraw
    assert len(c.find_withtag("annot")) > 0
    scale = v.transform.scale
    v._on_wheel(types.SimpleNamespace(x=300, y=300, delta=120))
    assert v.transform.scale > scale and len(c.find_withtag("annot")) > 0
    geometry_ids = set(c.find_all()) - set(c.find_withtag("annot"))
    assert len(geometry_ids) == plain

    # drag repaints ONLY tag annot
    enter(app)
    f = fsm(app)
    box = f.layout()[0].box
    inside = Pt((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    old_annot = set(c.find_withtag("annot"))
    f.press(inside)
    f.drag(Pt(inside.x + 5, inside.y))
    assert set(c.find_all()) - set(c.find_withtag("annot")) == geometry_ids
    assert set(c.find_withtag("annot")) != old_annot
    f.release(Pt(inside.x + 5, inside.y))

    # hook removal restores plain redraw()
    v.remove_overlay_painter(app.annotate_panel.paint)
    try:
        v.redraw()
        assert len(c.find_withtag("annot")) == 0 and v.item_count() == plain
    finally:
        v.add_overlay_painter(app.annotate_panel.paint)
    v.redraw()
    assert len(c.find_withtag("annot")) > 0
    v.add_overlay_painter(app.annotate_panel.paint)           # idempotent
    assert v._overlay_painters.count(app.annotate_panel.paint) == 1

    # "Show annotations" off hides them (mode or not)
    app.annotate_panel.show_var.set(False)
    app.annotate_panel._on_show()
    assert len(c.find_withtag("annot")) == 0
    v.redraw()
    assert len(c.find_withtag("annot")) == 0
    app.annotate_panel.show_var.set(True)
    app.annotate_panel._on_show()
    assert len(c.find_withtag("annot")) > 0


# ---------------------------------------------------- panel widgets (gate 1/3)
def test_annotate_panel_widgets_follow_selection(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    panel = app.annotate_panel
    f = fsm(app)
    assert str(panel.text.cget("state")) == "disabled"        # nothing selected
    f.click(rim(circles(app)[0]))
    assert str(panel.text.cget("state")) == "normal"
    assert panel.text.get("1.0", "end-1c") == f.selected().text
    assert str(panel.preset.cget("state")) == "disabled"      # hole, not a line
    # swatch click recolours (one push) and highlights
    panel._on_swatch(3)
    assert f.selected().color_idx == 3
    from ui.theme import COLORS
    assert panel.swatches[3].cget("highlightbackground") == COLORS["annot_selected"]
    # typing = one push; symbol insertion clears text_auto
    d = len(f.history._undo)
    panel.text.insert("end", "ab")
    app.root.update()
    panel.text.insert("end", "c")
    app.root.update()
    assert len(f.history._undo) == d + 1 and f.selected().text.endswith("abc")
    assert f.selected().text_auto is False
    # a line callout enables the preset dropdown
    f.click(line_point(app))
    assert str(panel.preset.cget("state")) == "readonly"
    assert panel.preset_var.get() == "V-GROOVE 90\u00b0 x ___ DEEP"
    panel.preset_var.set("DEBURR")
    panel._on_preset()
    assert f.selected().text == "DEBURR"
    # symbol insertion through the real widget
    assert f.insert_symbol("\u00d8") and f.selected().text.endswith("\u00d8")
    assert panel.text.get("1.0", "end-1c") == f.selected().text
    # inch checkbox regenerates auto-text callouts (hole c1 is manual now: text kept)
    panel.inch_var.set(True)
    panel._on_inch()
    assert f.aset.show_inch is True
    # text-size slider is clamped and burst-coalesced
    d = len(f.history._undo)
    panel._on_scale("2.0")
    panel._on_scale("2.5")
    assert f.aset.text_scale == 2.5 and len(f.history._undo) == d + 1
    f.end_bursts()
    # FocusOut of the Text ends a burst
    f.select("c1")
    panel.text.insert("end", "z")
    app.root.update()
    assert f._text_burst is True
    panel._on_text_focus_out()
    assert f._text_burst is False


# --------------------------------------------------------- gate 7: sidecar
def test_annotate_sidecar_written_at_commits_only_and_reopen_restores(app, tmp_path):
    dst = open_copy(app, tmp_path)
    sp = sidecar_path(dst)
    assert not sp.exists()
    enter(app)
    f = fsm(app)
    cs = circles(app)
    f.click(rim(cs[0]))
    assert sp.exists()
    on_disk = json.loads(sp.read_text(encoding="utf-8"))
    assert [c["cid"] for c in on_disk["callouts"]] == ["c1"]
    # typing does not rewrite the sidecar; the burst end does
    app.annotate_panel.text.insert("end", " NOTE")
    app.root.update()
    app.annotate_panel.text.insert("end", "!")
    app.root.update()
    assert json.loads(sp.read_text(encoding="utf-8"))["callouts"][0]["text"] == "\u00d85.1 THRU"
    f.end_bursts()
    assert json.loads(sp.read_text(encoding="utf-8"))["callouts"][0]["text"].endswith(" NOTE!")
    app.annotate_panel.toggle_mode()

    app.clear_session()
    assert fsm(app).aset.callouts == []
    app.open_path(dst)
    got = fsm(app).aset.callouts
    assert len(got) == 1 and got[0].text.endswith(" NOTE!") and got[0].arrows[0].target_eid == cs[0].eid
    assert len(app.viewer.canvas.find_withtag("annot")) > 0   # overlay present before entering
    # mode exit flushes a pending burst to the (still current) file
    enter(app)
    f.select("c1")
    app.annotate_panel.text.insert("end", "?")
    app.root.update()
    app.annotate_panel.toggle_mode()
    assert json.loads(sp.read_text(encoding="utf-8"))["callouts"][0]["text"].endswith("!?")


@pytest.mark.parametrize("payload", [
    b"{ not json",
    json.dumps({"version": 2, "dxf_name": "part.dxf", "dxf_size": 1, "text_scale": 1.0,
                "show_inch": False, "next_seq": 1, "callouts": []}).encode(),
    b'{"version": 1, "callouts": NaN}',
])
def test_annotate_invalid_sidecar_refused_not_overwritten_no_modal(app, tmp_path, payload):
    dst = tmp_path / "part.dxf"
    shutil.copy(_SAMPLE, dst)
    sp = sidecar_path(dst)
    sp.write_bytes(payload)
    app.open_path(dst)                         # a modal would raise (autouse fixture)
    assert "not loaded" in app.status_var.get() and msg.ANNOT_SIDECAR_REFUSED.split("{")[0] in app.status_var.get()
    assert fsm(app).aset.callouts == [] and app._sidecar_refused is True
    enter(app)
    fsm(app).click(rim(circles(app)[0]))      # edit in memory
    assert len(fsm(app).aset.callouts) == 1
    assert sp.read_bytes() == payload          # never overwritten
    assert app.status_var.get() == msg.ANNOT_SAVE_BLOCKED
    app.annotate_panel.toggle_mode()


def test_annotate_sidecar_warnings_and_orphans_go_to_status(app, tmp_path):
    dst = tmp_path / "part.dxf"
    shutil.copy(_SAMPLE, dst)
    aset = AnnotationSet(
        callouts=[Callout("c1", "hole", "T", False, Pt(0, 0), 0,
                          (Arrow("NO-SUCH-EID", "circle", None, Pt(1, 1)),))],
        next_seq=2, text_scale=1.0, show_inch=False)
    save_sidecar(sidecar_path(dst), aset, dxf_path=dst)
    # name mismatch -> warning only
    other = tmp_path / "renamed.dxf"
    shutil.copy(_SAMPLE, other)
    shutil.copy(sidecar_path(dst), sidecar_path(other))
    app.open_path(other)
    st = app.status_var.get()
    assert "entities loaded" in st
    assert msg.ANNOT_SIDECAR_WARN.split("{")[0] in st
    assert msg.ANNOT_ORPHANS.format(n=1) in st
    assert len(fsm(app).aset.callouts) == 1 and app._sidecar_refused is False
    assert fsm(app).orphan_count() == 1
    # orphan drawn at its hint
    assert len(app.viewer.canvas.find_withtag("annot")) > 0


def test_annotate_save_failure_toasts_and_continues_in_memory(app, tmp_path, monkeypatch):
    import app as app_module

    open_copy(app, tmp_path)
    enter(app)

    def fail(*a, **k):
        raise PermissionError("read-only folder")

    monkeypatch.setattr(app_module, "save_sidecar", fail)
    fsm(app).click(rim(circles(app)[0]))
    assert len(fsm(app).aset.callouts) == 1                      # kept in memory
    assert msg.ANNOT_SAVE_FAILED.format(reason="read-only folder") == app.status_var.get()


def test_annotate_edits_never_touch_the_model(app, tmp_path):
    """Annotation edits never touch the model: geometry state is identical
    before and after a burst of annotation work (invariant 4 spirit)."""
    open_copy(app, tmp_path)
    before = (len(app.model.state.primitives), len(app.workflow.stack),
              set(app.model.state.fold_eids))
    enter(app)
    f = fsm(app)
    f.click(rim(circles(app)[0]))
    f.add_all_matches()
    f.undo()
    f.redo()
    app.annotate_panel.toggle_mode()
    assert before == (len(app.model.state.primitives), len(app.workflow.stack),
                      set(app.model.state.fold_eids))


def test_annotate_double_click_note_focuses_text_box_and_leaves_state(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    f = fsm(app)
    panel = app.annotate_panel
    click(app, rim(circles(app)[0]))
    cid = f.selected_cid
    box = f.layout()[0].box
    inside = Pt(box[0] + 0.5 * (box[2] - box[0]), box[1] + 0.5 * (box[3] - box[1]))
    f.select(None)
    app.viewer.canvas.focus_force()
    app.root.update()
    depth0, pos0 = len(f.history._undo), f.aset.callouts[0].note_pos
    gen(app, "<ButtonPress-1>", p=inside)      # Tk synthesises the Double from two quick clicks
    gen(app, "<ButtonRelease-1>", p=inside)
    gen(app, "<ButtonPress-1>", p=inside)
    gen(app, "<ButtonRelease-1>", p=inside)
    app.root.update()
    assert f.selected_cid == cid
    assert panel.focus_get() is panel.text
    assert len(f.history._undo) == depth0 and f.aset.callouts[0].note_pos == pos0
    assert panel._press is None and panel._claimed is False
    # double-click on empty canvas behaves like a plain second press (no crash, no edit)
    n = len(f.aset.callouts)
    gen(app, "<ButtonPress-1>", xy=(20, 20))
    gen(app, "<ButtonRelease-1>", xy=(20, 20))
    gen(app, "<ButtonPress-1>", xy=(20, 20))
    gen(app, "<ButtonRelease-1>", xy=(20, 20))
    app.root.update()
    assert len(f.aset.callouts) == n and f.selected_cid is None
