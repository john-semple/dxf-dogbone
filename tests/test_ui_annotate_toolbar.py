"""Annotate toolbar inside the real App (M-ANNOTATE A2b gate 1). ONE Tk root +
ONE App for the module (see ``test_ui_annotate_app``), mapped off-screen so
synthetic events reach the canvas. ``try/except TclError -> skip``. No modal
dialogs (autouse ``_no_modals``). The FSM stays Tk-free.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from annotate.autotext import SYMBOLS
from annotate.resolve import target_at
from geometry.entities import Circ, Pt, Seg
from ui.annotate_fsm import AnnotateMode
from ui.annotate_toolbar import STYLE_ARMED, STYLE_NORMAL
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


def open_copy(app, tmp_path: Path) -> Path:
    dst = tmp_path / "part.dxf"
    shutil.copy(_SAMPLE, dst)
    app.open_path(dst)
    app.root.update()
    return dst


def fsm(app):
    return app.annotate_panel.fsm


def tb(app):
    return app.annotate_toolbar


def circles(app):
    return [e for e in app.model.state.primitives if isinstance(e, Circ)]


def rim(c: Circ) -> Pt:
    return Pt(c.center.x + c.r, c.center.y)


def line_point(app) -> Pt:
    prims = app.model.state.primitives
    eps = app.annotate_panel.eps_pick()
    for e in prims:
        if isinstance(e, Seg):
            mid = Pt((e.a.x + e.b.x) / 2, (e.a.y + e.b.y) / 2)
            hit = target_at(prims, mid, eps)
            if hit is not None and hit.target_kind == "line":
                return mid
    raise AssertionError("no pickable line")


def screen(app, p: Pt) -> tuple[int, int]:
    sx, sy = app.viewer.transform.to_screen(p)
    return int(round(sx)), int(round(sy))


def click(app, p: Pt, shift: bool = False) -> None:
    pre = "<Shift-" if shift else "<"
    x, y = screen(app, p)
    c = app.viewer.canvas
    c.event_generate(f"{pre}ButtonPress-1>", x=x, y=y)
    c.event_generate(f"{pre}ButtonRelease-1>", x=x, y=y)
    app.root.update()


def enter(app) -> None:
    app.annotate_panel.toggle_mode()
    assert fsm(app).mode == AnnotateMode.ON
    app.root.update()


def state(btn) -> str:
    return "disabled" if btn.instate(["disabled"]) else "normal"


def shown(app) -> bool:
    return tb(app).winfo_manager() == "pack"


def root_px(app, p: Pt) -> tuple[float, float]:
    c = app.viewer.canvas
    sx, sy = app.viewer.transform.to_screen(p)
    return c.winfo_rootx() + sx, c.winfo_rooty() + sy


# ------------------------------------------------------- show / hide / view
def test_toolbar_shown_on_enter_hidden_on_every_exit_path(app, tmp_path):
    open_copy(app, tmp_path)
    assert not shown(app)
    enter(app)
    assert shown(app)
    app.annotate_panel.toggle_mode()                    # toggle
    assert not shown(app)
    enter(app)
    app._toggle_annotate_mode(None)                     # N key
    assert not shown(app)
    enter(app)
    assert app._on_escape(None) == "break"              # Esc level 2 exits
    assert fsm(app).mode == AnnotateMode.OFF and not shown(app)
    enter(app)
    app._exit_sibling_modes("fold")                     # sibling force-exit
    assert not shown(app)
    enter(app)
    app.clear_session()                                 # clear session
    assert fsm(app).mode == AnnotateMode.OFF and not shown(app)


def test_toolbar_show_hide_keeps_scale_and_world_pixels(app, tmp_path):
    open_copy(app, tmp_path)
    app.root.update()
    c0 = circles(app)[0]
    probe = [c0.center, rim(c0), Pt(0.0, 0.0)]
    scale0 = app.viewer.transform.scale
    before = [root_px(app, p) for p in probe]
    enter(app)
    assert shown(app)
    assert tb(app).winfo_height() > 10               # the strip really took space
    assert app.viewer.transform.scale == scale0
    for p, b in zip(probe, before):
        a = root_px(app, p)
        assert abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1
    app.annotate_panel.toggle_mode()
    app.root.update()
    assert not shown(app)
    assert app.viewer.transform.scale == scale0
    for p, b in zip(probe, before):
        a = root_px(app, p)
        assert abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1
    # the canvas items moved with the transform (a redraw changes nothing)
    app.viewer.redraw()
    for p, b in zip(probe, before):
        a = root_px(app, p)
        assert abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1


def test_toolbar_layout_has_all_buttons_and_symbols(app, tmp_path):
    open_copy(app, tmp_path)
    t = tb(app)
    assert {k: b.cget("text") for k, b in t.buttons.items()} == {
        "add_note": msg.ANNOT_TB_ADD_NOTE, "add_arrow": msg.ANNOT_TB_ADD_ARROW,
        "pocket": msg.ANNOT_TB_POCKET,
        "add_all": msg.ANNOT_TB_ADD_ALL, "reset": msg.ANNOT_TB_RESET,
        "delete": msg.ANNOT_TB_DELETE, "undo": msg.ANNOT_TB_UNDO,
        "redo": msg.ANNOT_TB_REDO}
    assert set(t.symbol_buttons) == {g for g, _ in SYMBOLS}
    # symbols sit in the RIGHT group, left-to-right in SYMBOLS order
    xs = [t.symbol_buttons[g].winfo_x() for g, _ in SYMBOLS]
    assert xs == sorted(xs)
    for b in list(t.buttons.values()) + list(t.symbol_buttons.values()):
        assert str(b.cget("takefocus")) in ("0", "False", "false")


# ---------------------------------------------------- buttons -> FSM methods
def test_toolbar_buttons_call_only_fsm_methods(app, tmp_path, monkeypatch):
    open_copy(app, tmp_path)
    enter(app)
    f = fsm(app)
    calls: list[str] = []
    for name in ("arm_note", "arm_arrow", "arm_pocket", "add_all_matches", "reset_arrow",
                 "delete_selected", "undo", "redo"):
        monkeypatch.setattr(f, name, lambda n=name: calls.append(n))
    monkeypatch.setattr(f, "insert_symbol", lambda g: calls.append("sym:" + g))
    t = tb(app)
    # ttk invoke() is a no-op on disabled buttons, so run each Tcl command
    # directly: this proves what the button is wired to, regardless of state.
    for key in ("add_note", "add_arrow", "pocket", "add_all", "reset", "delete", "undo", "redo"):
        app.root.tk.call(str(t.buttons[key].cget("command")))
    assert calls == ["arm_note", "arm_arrow", "arm_pocket", "add_all_matches", "reset_arrow",
                     "delete_selected", "undo", "redo"]
    calls.clear()
    app.root.tk.call(str(t.symbol_buttons["Ø"].cget("command")))
    assert calls == ["sym:Ø"]


# ------------------------------------------------------------ enable table
def test_toolbar_enable_table(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t, f = tb(app), fsm(app)
    b = t.buttons
    assert state(b["add_note"]) == "normal"
    assert state(b["pocket"]) == "normal"
    for k in ("add_arrow", "add_all", "reset", "delete", "undo", "redo"):
        assert state(b[k]) == "disabled", k
    assert all(state(x) == "disabled" for x in t.symbol_buttons.values())

    c0 = circles(app)[0]
    click(app, rim(c0))
    assert f.selected() is not None
    assert state(b["add_arrow"]) == "normal"
    assert state(b["add_all"]) == "normal"          # first resolved circle arrow
    assert state(b["delete"]) == "normal"
    assert state(b["reset"]) == "disabled"           # no handle selected
    assert state(b["undo"]) == "normal" and state(b["redo"]) == "disabled"
    assert all(state(x) == "normal" for x in t.symbol_buttons.values())

    b["undo"].invoke()                               # removes the callout again
    assert f.selected() is None or not f.aset.callouts
    assert state(b["redo"]) == "normal" and state(b["delete"]) == "disabled"
    assert all(state(x) == "disabled" for x in t.symbol_buttons.values())
    b["redo"].invoke()
    assert f.aset.callouts and state(b["undo"]) == "normal"


def test_toolbar_line_callout_disables_add_all_and_reset_follows_pinned_handle(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t, f = tb(app), fsm(app)
    click(app, line_point(app))
    assert f.selected().kind == "line"
    assert state(t.buttons["add_all"]) == "disabled"  # no circle arrow
    assert state(t.buttons["reset"]) == "disabled"    # no handle selected
    # drag the handle (slides + pins), which leaves the handle selected
    tip = f.layout()[0].arrows[0].tip
    assert f.press(tip)
    f.drag(tip)
    f.release(tip)
    assert f.aset.callouts[0].arrows[0].anchor is not None
    app.annotate_panel.repaint_annot()
    assert f.selected_arrow == 0
    assert state(t.buttons["reset"]) == "normal"
    t.buttons["reset"].invoke()
    assert f.aset.callouts[0].arrows[0].anchor is None
    assert state(t.buttons["reset"]) == "disabled"

# ------------------------------------------------------- arm / disarm
def test_toolbar_add_note_arms_places_one_shot_and_focuses_text(app, tmp_path, monkeypatch):
    open_copy(app, tmp_path)
    enter(app)
    t, f, panel = tb(app), fsm(app), app.annotate_panel
    focused: list[int] = []
    monkeypatch.setattr(panel, "focus_note_text", lambda: focused.append(1))
    t.buttons["add_note"].invoke()
    assert f.armed == "note"
    assert str(t.buttons["add_note"].cget("style")) == STYLE_ARMED
    assert str(t.buttons["add_arrow"].cget("style")) == STYLE_NORMAL
    assert app.status_var.get() == msg.ANNOT_STATUS_ARM_NOTE
    n = len(f.aset.callouts)
    click(app, Pt(0.0, 0.0))                          # empty canvas place
    assert len(f.aset.callouts) == n + 1
    co = f.aset.callouts[-1]
    assert co.kind == "free" and co.text == "" and f.selected_cid == co.cid
    assert f.armed is None                            # one-shot
    assert str(t.buttons["add_note"].cget("style")) == STYLE_NORMAL
    assert focused
    click(app, Pt(5.0, 5.0))                          # second click: no new note
    assert sum(1 for c in f.aset.callouts if c.kind == "free") == 1


def test_toolbar_add_note_disarms_on_escape_and_right_click(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t, f = tb(app), fsm(app)
    t.buttons["add_note"].invoke()
    assert f.armed == "note"
    assert app._on_escape(None) == "break"            # Esc level 1
    assert f.armed is None and f.mode == AnnotateMode.ON and shown(app)
    assert str(t.buttons["add_note"].cget("style")) == STYLE_NORMAL
    t.buttons["add_note"].invoke()
    x, y = screen(app, Pt(0.0, 0.0))
    app.viewer.canvas.event_generate("<Button-3>", x=x, y=y)
    app.root.update()
    assert f.armed is None and f.mode == AnnotateMode.ON
    assert str(t.buttons["add_note"].cget("style")) == STYLE_NORMAL
    assert not f.aset.callouts


def test_toolbar_add_arrow_needs_selection_arms_and_is_one_shot(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t, f = tb(app), fsm(app)
    holes = circles(app)
    assert len(holes) >= 2
    assert state(t.buttons["add_arrow"]) == "disabled"
    click(app, rim(holes[0]))
    assert len(f.selected().arrows) == 1
    t.buttons["add_arrow"].invoke()
    assert f.armed == "arrow"
    assert str(t.buttons["add_arrow"].cget("style")) == STYLE_ARMED
    assert str(t.buttons["add_note"].cget("style")) == STYLE_NORMAL
    assert app.status_var.get() == msg.ANNOT_STATUS_ARM_ARROW
    click(app, rim(holes[1]))                         # plain click joins (no Shift)
    assert len(f.selected().arrows) == 2 and len(f.aset.callouts) == 1
    assert f.armed is None
    assert str(t.buttons["add_arrow"].cget("style")) == STYLE_NORMAL
    # Esc disarm, and the arm can be cancelled before use
    t.buttons["add_arrow"].invoke()
    assert f.armed == "arrow"
    app._on_escape(None)
    assert f.armed is None


def test_toolbar_add_all_delete_buttons_use_fsm(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t, f = tb(app), fsm(app)
    click(app, rim(circles(app)[0]))
    same = [c for c in circles(app) if abs(c.r - circles(app)[0].r) < 1e-6]
    t.buttons["add_all"].invoke()
    assert len(f.selected().arrows) == len(same)
    t.buttons["delete"].invoke()
    assert not f.aset.callouts
    assert state(t.buttons["delete"]) == "disabled"


# ------------------------------------------------------------- symbols
def test_toolbar_symbols_insert_at_caret_clear_auto_and_refocus(app, tmp_path, monkeypatch):
    open_copy(app, tmp_path)
    enter(app)
    t, f, panel = tb(app), fsm(app), app.annotate_panel
    glyph = "Ø"
    assert state(t.symbol_buttons[glyph]) == "disabled"
    click(app, rim(circles(app)[0]))
    co = f.selected()
    assert co.text_auto is True
    base = panel.text.get("1.0", "end-1c")
    panel.text.mark_set("insert", "1.0")             # caret at the start
    focused: list[int] = []
    real_focus = panel.text.focus_set
    monkeypatch.setattr(panel.text, "focus_set",
                        lambda: (focused.append(1), real_focus())[1])
    t.symbol_buttons[glyph].invoke()
    app.root.update()
    now = f.selected()
    assert panel.text.get("1.0", "end-1c") == glyph + base
    assert now.text == glyph + base and now.text_auto is False
    assert focused                                    # focus returned to the Text
    # a second symbol joins the same edit burst: still one history step for the text
    t.symbol_buttons["°"].invoke()
    app.root.update()
    assert f.selected().text.count("°") == 1
    f.end_bursts()
    f.undo()                                          # the whole burst, not one glyph
    assert f.selected().text == base


def test_toolbar_every_symbol_button_inserts_its_glyph(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t, f, panel = tb(app), fsm(app), app.annotate_panel
    click(app, rim(circles(app)[0]))
    for glyph, _tip in SYMBOLS:
        before = f.selected().text
        t.symbol_buttons[glyph].invoke()
        app.root.update()
        assert f.selected().text.count(glyph) == before.count(glyph) + 1


# --------------------------------------------------------------- hints
def test_toolbar_hover_hints_write_to_status_and_restore(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    t = tb(app)
    app.status_var.set("baseline")
    for btn, hint in t.hints.items():
        btn.event_generate("<Enter>")
        assert app.status_var.get() == hint
        btn.event_generate("<Leave>")
        assert app.status_var.get() == "baseline"
    # glyph tooltips come from SYMBOLS
    for glyph, tip in SYMBOLS:
        assert t.hints[t.symbol_buttons[glyph]].endswith(tip)
    # an armed prompt written meanwhile is NOT overwritten by Leave
    t.buttons["add_note"].event_generate("<Enter>")
    t.buttons["add_note"].invoke()
    t.buttons["add_note"].event_generate("<Leave>")
    assert app.status_var.get() == msg.ANNOT_STATUS_ARM_NOTE


def test_rail_export_pdf_button_calls_app_handler(app, tmp_path, monkeypatch):
    open_copy(app, tmp_path)
    calls: list[int] = []
    monkeypatch.setattr(app.annotate_panel, "_on_export_pdf", lambda: calls.append(1))
    assert str(app.annotate_panel.pdf_btn.cget("text")) == msg.PDF_EXPORT_BTN
    app.annotate_panel.pdf_btn.invoke()
    assert calls == [1]
