"""Letters mode inside the real App (ADR-040): overlay, panel widgets, focus
guard, sidecar. ONE Tk root + ONE App for the module; TclError -> skip (same
pattern as ``tests/test_ui_annotate_app.py``)."""
from __future__ import annotations

import json

import pytest

from geometry.entities import Pt
from tests.test_ui_annotate_app import circles, click, enter, ev, fsm, gen, open_copy, rim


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


def _items(app, kind):
    c = app.viewer.canvas
    return [i for i in c.find_withtag("annot") if c.type(i) == kind]


def _texts(app):
    c = app.viewer.canvas
    return [c.itemcget(i, "text") for i in _items(app, "text")]


def _pick_style(app, style):
    panel = app.annotate_panel
    panel.style_var.set(style)
    panel._on_style()
    app.root.update()


def _depth(app):
    return len(fsm(app).history._undo)


def test_letters_overlay_draws_no_leader_or_arrowhead_only_ring_and_letter(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    fsm(app).click(rim(circles(app)[0]))
    app.root.update()
    assert len(_items(app, "polygon")) >= 1 and len(_items(app, "line")) >= 1   # leader + head
    assert "#1" in _texts(app) and "A" not in _texts(app)
    _pick_style(app, "letters")
    assert _items(app, "polygon") == [] and _items(app, "line") == []           # no leader, no head
    assert len(_items(app, "oval")) >= 1                                        # highlight ring stays
    assert _texts(app).count("A") == 2                                          # corner tag + the letter
    assert "#1" not in _texts(app)
    _pick_style(app, "arrow")                                                   # back: leaders restored
    assert len(_items(app, "polygon")) >= 1 and "A" not in _texts(app)


def test_letters_panel_widgets_style_tag_and_letters_for_all(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    panel = app.annotate_panel
    f = fsm(app)
    assert str(panel.tag_entry.cget("state")) == "disabled"
    assert str(panel.letters_all_btn.cget("state")) == "disabled"               # nothing to convert
    f.click(rim(circles(app)[0]))
    app.root.update()
    assert str(panel.style_radios["letters"].cget("state")) == "normal"
    assert str(panel.tag_entry.cget("state")) == "disabled"                     # arrows: no tag
    assert str(panel.letters_all_btn.cget("state")) == "normal"

    d0 = _depth(app)
    _pick_style(app, "letters")
    assert _depth(app) == d0 + 1 and f.selected().style == "letters"
    assert str(panel.tag_entry.cget("state")) == "normal"
    assert str(panel.letters_all_btn.cget("state")) == "disabled"               # all already letters

    panel.tag_entry.delete(0, "end")
    for ch in "ABCD":                                                           # typed: 3-char limit
        panel.tag_entry.insert("end", ch)
    assert panel.tag_var.get() == "ABC"
    panel.tag_entry.delete(0, "end")
    panel.tag_entry.insert(0, "F")
    panel.tag_entry.focus_force()
    app.root.update()
    panel.tag_entry.event_generate("<Return>")
    app.root.update()
    assert f.selected().tag == "F" and _depth(app) == d0 + 2
    panel._on_tag_commit()                                                      # unchanged -> no push
    assert _depth(app) == d0 + 2
    assert _texts(app).count("F") == 2

    # undo -> the radios / entry follow the model
    f.undo()
    assert f.selected().tag is None and panel.tag_var.get() == ""
    f.undo()
    assert panel.style_var.get() == "arrow" and str(panel.tag_entry.cget("state")) == "disabled"

    # Letters for all: one push, other callouts converted, text untouched
    f.select(None)
    f.click(rim(circles(app)[1]))
    f.click(rim(circles(app)[0]), shift=False)                                  # a second callout
    texts = [(c.text, c.text_auto, c.kind) for c in f.aset.callouts]
    d1 = _depth(app)
    panel.letters_all_btn.invoke()
    app.root.update()
    assert _depth(app) == d1 + 1
    assert all(c.style == "letters" for c in f.aset.callouts)
    assert [(c.text, c.text_auto, c.kind) for c in f.aset.callouts] == texts
    assert str(panel.letters_all_btn.cget("state")) == "disabled"
    f.undo()
    assert all(c.style == "arrow" for c in f.aset.callouts)


def test_letters_tag_entry_is_a_text_widget_for_the_root_key_guard(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    panel = app.annotate_panel
    fsm(app).click(rim(circles(app)[0]))
    _pick_style(app, "letters")
    e = ev(panel.tag_entry)
    assert app._on_delete_key(e) is None and len(fsm(app).aset.callouts) == 1
    assert app._on_undo_key(e) is None and fsm(app).selected().style == "letters"
    assert app._toggle_annotate_mode(e) is None and fsm(app).on


def test_letters_pending_tag_commits_for_its_own_callout_on_canvas_press(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    panel = app.annotate_panel
    f = fsm(app)
    f.click(rim(circles(app)[0]))
    _pick_style(app, "letters")
    panel.tag_entry.delete(0, "end")
    panel.tag_entry.insert(0, "Q")                                              # no Return, no focus-out yet
    gen(app, "<ButtonPress-1>", xy=(3, 3))                                      # empty canvas corner
    gen(app, "<ButtonRelease-1>", xy=(3, 3))
    app.root.update()
    assert [c.tag for c in f.aset.callouts] == ["Q"]


def test_letters_style_and_tag_survive_sidecar_reopen(app, tmp_path):
    dst = open_copy(app, tmp_path)
    enter(app)
    f = fsm(app)
    f.click(rim(circles(app)[0]))
    f.set_style("letters")
    f.set_tag("F")
    side = dst.with_name(dst.stem + ".annot.json")
    raw = json.loads(side.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert (raw["callouts"][0]["style"], raw["callouts"][0]["tag"]) == ("letters", "F")
    app.annotate_panel.force_exit()
    app.open_path(dst)                                                          # close/reopen
    app.root.update()
    co = fsm(app).aset.callouts[0]
    assert (co.style, co.tag) == ("letters", "F")
    assert _texts(app).count("F") == 2


def test_letters_note_stays_draggable_and_letters_never_slide(app, tmp_path):
    open_copy(app, tmp_path)
    enter(app)
    f = fsm(app)
    f.click(rim(circles(app)[0]))
    f.set_style("letters")
    v = f.layout()[0]
    box = v.box
    inside = Pt((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    old = f.selected().note_pos
    assert f.press(inside)
    f.drag(Pt(inside.x + 4, inside.y + 4))
    f.release(Pt(inside.x + 4, inside.y + 4))
    new = f.selected().note_pos
    assert (new.x, new.y) == pytest.approx((old.x + 4, old.y + 4))
    assert f.selected().arrows[0].anchor is None
    click(app, Pt(inside.x + 4, inside.y + 4))                                  # still renders
