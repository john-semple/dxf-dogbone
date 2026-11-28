"""Pocket regions inside the real App (ADR-041; DoD 6): sticky Pocket button,
Shift+click, letter hit + Delete seed, gap slider, stippled overlay below
geometry/notes surviving redraw/zoom, and binding restoration on exit."""
from __future__ import annotations

import pytest

from geometry.entities import Pt
from tests.test_ui_annotate_app import _SEQS, enter, fsm, open_copy
from ui.annotate_fsm import AnnotateMode
from ui.annotate_panel import ANNOT_FILL_TAG, ANNOT_TAG
from ui.annotate_toolbar import STYLE_ARMED, STYLE_NORMAL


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


def _click_world(app, p: Pt, shift: bool = False) -> None:
    sx, sy = app.viewer.transform.to_screen(p)
    x, y = int(round(sx)), int(round(sy))
    pre = "<Shift-" if shift else "<"
    c = app.viewer.canvas
    c.event_generate(f"{pre}ButtonPress-1>", x=x, y=y)
    c.event_generate(f"{pre}ButtonRelease-1>", x=x, y=y)
    app.root.update()


def test_app_pocket_sticky_click_shift_delete_gap_and_overlay_layering(app, tmp_path):
    open_copy(app, tmp_path)
    c = app.viewer.canvas
    saved_before = {seq: c.bind(seq) for seq in _SEQS}

    enter(app)
    tb = app.annotate_toolbar
    panel = app.annotate_panel
    f = fsm(app)

    # Toolbar Pocket button arms sticky mode
    tb.buttons["pocket"].invoke()
    app.root.update()
    assert f.armed == "pocket"
    assert tb.buttons["pocket"].cget("style") == STYLE_ARMED

    # Click inside the main plate cavity -> region callout A, stays armed
    seed1 = Pt(0.0, 80.0)
    _click_world(app, seed1)
    assert f.armed == "pocket"
    assert len(f.aset.callouts) == 1
    assert f.selected().kind == "region"

    # Shift+click inside a circular hole interior -> adds 2nd seed to same callout
    from tests.test_ui_annotate_app import circles

    hole_center = circles(app)[0].center
    _click_world(app, hole_center, shift=True)
    assert len(f.aset.callouts) == 1
    assert len(f.selected().seeds) == 2

    # Stippled fills are present, tagged annot + annot_fill, gray50 while selected,
    # and LOWERED below all geometry/note items
    fills = c.find_withtag(ANNOT_FILL_TAG)
    assert len(fills) >= 1
    assert all(ANNOT_TAG in c.gettags(fid) for fid in fills)
    assert all(c.itemcget(fid, "stipple") == "gray50" for fid in fills)
    all_items = c.find_all()
    max_fill_pos = max(all_items.index(fid) for fid in fills)
    geom_or_note = [i for i in all_items if i not in fills]
    assert geom_or_note and max_fill_pos < min(all_items.index(i) for i in geom_or_note)

    # Disarm via right click (clears selection), click letter to select callout,
    # then click seed 1 letter to select (cid, 1), and Delete removes that seed
    c.event_generate("<Button-3>", x=10, y=10)
    app.root.update()
    assert f.armed is None and f.selected_cid is None
    assert tb.buttons["pocket"].cget("style") == STYLE_NORMAL

    _click_world(app, hole_center)
    assert (f.selected_cid, f.selected_arrow) == ("c1", None)
    _click_world(app, hole_center)
    assert (f.selected_cid, f.selected_arrow) == ("c1", 1)
    c.focus_force()
    app.root.update()
    c.event_generate("<Delete>")
    app.root.update()
    assert len(f.selected().seeds) == 1
    assert abs(f.selected().seeds[0].x - seed1.x) < 1.0

    # Deselect -> stipple drops to gray25
    c.event_generate("<Escape>")
    app.root.update()
    assert f.selected_cid is None
    fills2 = c.find_withtag(ANNOT_FILL_TAG)
    assert fills2 and all(c.itemcget(fid, "stipple") == "gray25" for fid in fills2)

    # Gap slider = one push per burst + recompute on release
    d0 = len(f.history._undo)
    panel._on_gap("0.8")
    panel._on_gap("1.1")
    assert len(f.history._undo) == d0 + 1
    assert f.aset.region_gap == 1.1
    panel.gap_scale.event_generate("<ButtonRelease-1>")
    app.root.update()
    assert f._gap_burst is False and len(c.find_withtag(ANNOT_FILL_TAG)) >= 1

    # Overlay survives programmatic redraw and wheel zoom, staying below geometry
    app.viewer.redraw()
    c.event_generate("<MouseWheel>", x=300, y=300, delta=120)
    app.root.update()
    fills3 = c.find_withtag(ANNOT_FILL_TAG)
    assert fills3
    all3 = c.find_all()
    assert max(all3.index(i) for i in fills3) < min(
        all3.index(i) for i in all3 if i not in fills3
    )

    # Exit via Esc level 2 restores all canvas bindings verbatim
    assert app._on_escape(None) == "break"
    assert f.mode == AnnotateMode.OFF
    assert {seq: c.bind(seq) for seq in _SEQS} == saved_before
