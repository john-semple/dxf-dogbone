"""Annotate FSM (A2a gate 1 + the headless part of gate 6). Tk-free: the FSM is
driven through a fake ``AnnotatePorts``; no tkinter import anywhere here."""
from __future__ import annotations

import sys

from annotate.model import AnnotationSet, Arrow
from geometry.entities import Arc, Circ, PointEnt, Pt, Seg, Side
from model.model import Model
from model.state import ModelState
from rules.engine import place_corner
from ui.annotate_fsm import AnnotateFSM, AnnotateMode, same_target

PART = [
    Seg("L1", Pt(0, 0), Pt(100, 0)),
    Seg("L2", Pt(100, 0), Pt(100, 60)),
    Seg("L3", Pt(100, 60), Pt(0, 60)),
    Seg("L4", Pt(0, 60), Pt(0, 0)),
    Circ("C1", Pt(20, 30), 3.0),
    Circ("C2", Pt(50, 30), 3.0),
    Circ("C3", Pt(80, 30), 5.0),
    Arc("A1", Pt(10, 50), 4.0, 0.0, 90.0),
    PointEnt("P1", Pt(70, 10)),
]
# rim pick points
C1 = Pt(23, 30)
C2 = Pt(53, 30)
C3 = Pt(85, 30)
ON_L1 = Pt(40, 0.1)
ON_ARC = Pt(14, 50)
ON_P1 = Pt(70, 10)
EMPTY = Pt(30, 45)


class FakePorts:
    def __init__(self, prims=None, model=None):
        self._prims = list(PART) if prims is None else prims
        self.model = model
        self.fsm: AnnotateFSM | None = None
        self.persists = 0
        self.repaints = 0
        self.sel_changes = 0
        self.focus_calls = 0
        self.statuses: list[str] = []
        self.excluded: frozenset[str] = frozenset()

    @property
    def primitives(self):
        return self.model.state.primitives if self.model is not None else self._prims

    def exclude_eids(self):
        return self.excluded

    def eps_pick(self):
        return 0.5

    def eps_hit(self):
        return 0.5

    def width_fn(self, text):
        return 1.0 * len(text)

    def persist(self):
        self.persists += 1

    def repaint(self):
        self.repaints += 1

    def selection_changed(self):
        self.sel_changes += 1

    def status(self, text):
        self.statuses.append(text)

    def insert_at_caret(self, glyph):
        co = self.fsm.selected()
        return None if co is None else co.text + glyph

    def focus_note_text(self):
        self.focus_calls += 1


def make(prims=None, model=None, on=True):
    ports = FakePorts(prims, model)
    fsm = AnnotateFSM(ports)
    ports.fsm = fsm
    if on:
        fsm.enter()
    return fsm, ports


def depth(fsm):
    return len(fsm.history._undo)


def click_add(fsm, p):
    fsm.click(p)
    return fsm.selected()


def note_centre(fsm, cid):
    v = next(v for v in fsm.layout() if v.callout.cid == cid)
    b = v.box
    return Pt((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def tip_of(fsm, cid, i=0):
    v = next(v for v in fsm.layout() if v.callout.cid == cid)
    return v.arrows[i].tip


# ----------------------------------------------------------------- add
def test_fsm_is_tk_free():
    """A fresh interpreter importing the FSM must not pull in tkinter."""
    import subprocess

    code = ("import sys, ui.annotate_fsm; "
            "assert 'tkinter' not in sys.modules, 'tkinter imported'")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_fsm_click_feature_adds_callout_with_autotext_one_push():
    fsm, ports = make()
    co = click_add(fsm, C1)
    assert co is not None and co.cid == "c1"
    assert co.kind == "hole" and co.text_auto and co.text == "\u00d86 THRU"
    assert co.color_idx == 0 and co.arrows == (co.arrows[0],)
    assert co.arrows[0].target_eid == "C1" and co.arrows[0].anchor is None
    assert fsm.selected_cid == "c1" and fsm.aset.next_seq == 2
    assert depth(fsm) == 1 and ports.persists == 1
    assert fsm.undo() and fsm.aset.callouts == []


def test_fsm_click_line_arc_point_kinds_and_text():
    fsm, _ = make()
    line = click_add(fsm, ON_L1)
    assert line.kind == "line" and line.text == "V-GROOVE 90\u00b0 x ___ DEEP"
    arc = click_add(fsm, ON_ARC)
    assert arc.kind == "arc" and arc.text == "R4"
    pt = click_add(fsm, ON_P1)
    assert pt.kind == "point" and pt.text == ""


def test_fsm_miss_clears_selection_and_adds_nothing():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.click(EMPTY)
    assert fsm.selected_cid is None and len(fsm.aset.callouts) == 1


def test_fsm_shift_click_adds_arrow_and_bypasses_hit_test():
    fsm, _ = make()
    co = click_add(fsm, C1)
    # the click point on C2 sits INSIDE c1's note box -> a plain press would hit the note
    box = next(v for v in fsm.layout()).box
    fsm.aset.callouts[0] = type(co)(
        co.cid, co.kind, co.text, co.text_auto, Pt(C2.x - 1.0, C2.y + 1.0),
        co.color_idx, co.arrows)
    assert fsm.press(C2) is True          # plain press: hits the note
    fsm.release(C2)
    assert fsm.press(C2, shift=True) is False   # Shift bypasses hit_test
    before = depth(fsm)
    fsm.click(C2, shift=True)
    got = fsm.selected()
    assert [a.target_eid for a in got.arrows] == ["C1", "C2"]
    assert got.text == "2X \u00d86 THRU"
    assert depth(fsm) == before + 1
    assert box  # layout was computed


def test_fsm_shift_click_with_nothing_selected_adds_a_callout():
    fsm, _ = make()
    fsm.click(C1, shift=True)
    assert len(fsm.aset.callouts) == 1
    fsm.select(None)
    fsm.click(EMPTY, shift=True)  # miss: no-op
    assert len(fsm.aset.callouts) == 1


def test_fsm_arm_note_then_click_places_free_note():
    fsm, ports = make()
    assert fsm.arm_note() and fsm.armed == "note"
    fsm.click(EMPTY)
    co = fsm.selected()
    assert co.kind == "free" and co.text == "" and not co.text_auto
    assert co.arrows == () and co.note_pos == EMPTY
    assert fsm.armed is None and ports.focus_calls == 1
    assert depth(fsm) == 1


def test_fsm_arm_arrow_requires_selection_then_adds_one_shot():
    fsm, ports = make()
    assert fsm.arm_arrow() is False and fsm.armed is None
    click_add(fsm, C1)
    assert fsm.arm_arrow() and fsm.armed == "arrow"
    fsm.click(EMPTY)                      # miss: stays armed
    assert fsm.armed == "arrow"
    fsm.click(C2)
    assert fsm.armed is None
    assert [a.target_eid for a in fsm.selected().arrows] == ["C1", "C2"]
    # duplicate target: refused, no push
    d = depth(fsm)
    fsm.selected_cid = "c1"
    assert fsm.arm_arrow()
    fsm.click(C2)
    assert depth(fsm) == d and fsm.armed == "arrow"
    fsm.disarm()


def test_fsm_arrow_of_a_different_kind_clears_text_auto_keeps_text():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.arm_arrow()
    fsm.click(ON_L1)
    co = fsm.selected()
    assert co.kind == "hole" and co.text == "\u00d86 THRU" and co.text_auto is False


# ----------------------------------------------------------------- drag
def test_fsm_drag_note_one_push_on_release_none_on_press_only():
    fsm, ports = make()
    co = click_add(fsm, C1)
    start = co.note_pos
    box = next(v for v in fsm.layout()).box
    inside = Pt(box[0] + 0.5, box[3] - 0.5)
    d0, p0 = depth(fsm), ports.persists
    assert fsm.press(inside) is True
    fsm.release(inside)                       # press only
    assert depth(fsm) == d0 and ports.persists == p0
    assert fsm.selected_cid == "c1"
    assert fsm.press(inside) is True
    fsm.drag(Pt(inside.x + 3, inside.y - 2))
    fsm.drag(Pt(inside.x + 6, inside.y - 4))
    assert depth(fsm) == d0 + 1 and ports.persists == p0   # nothing written yet
    fsm.release(Pt(inside.x + 6, inside.y - 4))
    assert depth(fsm) == d0 + 1 and ports.persists == p0 + 1
    moved = fsm.selected().note_pos
    assert abs(moved.x - (start.x + 6)) < 1e-9 and abs(moved.y - (start.y - 4)) < 1e-9
    assert fsm.undo()
    assert abs(fsm.selected().note_pos.x - start.x) < 1e-9


def test_fsm_drag_handle_slides_and_pins_then_reset():
    fsm, ports = make()
    click_add(fsm, ON_L1)                       # line arrow on L1 (runs L1 only)
    tip = tip_of(fsm, "c1")
    assert fsm.press(tip) is True
    assert fsm.selected_arrow == 0
    d0 = depth(fsm)
    fsm.drag(Pt(25, 0.0))
    fsm.release(Pt(25, 0.0))
    assert depth(fsm) == d0 + 1
    pinned = fsm.selected().arrows[0].anchor
    assert pinned is not None and abs(pinned - 0.25) < 1e-9
    assert fsm.can_reset_arrow
    d1 = depth(fsm)
    assert fsm.reset_arrow()
    assert fsm.selected().arrows[0].anchor is None and depth(fsm) == d1 + 1
    assert not fsm.can_reset_arrow
    assert fsm.undo() and abs(fsm.selected().arrows[0].anchor - 0.25) < 1e-9


def test_fsm_drag_handle_on_circle_pins_angle():
    fsm, _ = make()
    click_add(fsm, C1)
    tip = tip_of(fsm, "c1")
    fsm.press(tip)
    fsm.drag(Pt(20, 40))                        # straight up from the centre
    fsm.release(Pt(20, 40))
    assert abs(fsm.selected().arrows[0].anchor - 90.0) < 1e-9


def test_fsm_handle_dropped_on_another_feature_retargets():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.press(tip_of(fsm, "c1"))
    fsm.drag(C3)
    d0 = depth(fsm)
    fsm.release(C3)
    co = fsm.selected()
    assert co.arrows[0].target_eid == "C3"
    assert co.arrows[0].anchor is not None        # pinned where it was dropped
    assert co.kind == "hole" and co.text_auto and co.text == "\u00d810 THRU"
    assert depth(fsm) == d0                       # still the single push of the drag
    # to a line: kind differs -> text_auto cleared, text kept
    fsm.press(tip_of(fsm, "c1"))
    fsm.drag(ON_L1)
    fsm.release(ON_L1)
    co = fsm.selected()
    assert co.arrows[0].target_eid == "L1" and co.text_auto is False
    assert co.text == "\u00d810 THRU"


def test_fsm_orphan_handle_selects_but_does_not_slide():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.aset.callouts[0] = type(fsm.selected())(
        "c1", "hole", "x", False, Pt(10, 10), 0, (Arrow("GONE", "circle", None, Pt(5, 5)),))
    d0 = depth(fsm)
    assert fsm.press(Pt(5, 5)) is True and fsm.selected_arrow == 0
    fsm.drag(Pt(9, 9))
    fsm.release(Pt(9, 9))
    assert depth(fsm) == d0 and fsm.selected().arrows[0].anchor is None


def test_fsm_leader_press_selects_arrow_only():
    fsm, _ = make()
    click_add(fsm, C1)
    v = fsm.layout()[0]
    av = v.arrows[0]
    mid = Pt((av.start.x + av.tip.x) / 2, (av.start.y + av.tip.y) / 2)
    fsm.select(None)
    assert fsm.press(mid) is True
    fsm.release(mid)
    assert fsm.selected_cid == "c1" and fsm.selected_arrow == 0


# ----------------------------------------------------------- delete etc.
def test_fsm_delete_handle_then_callout():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.arm_arrow()
    fsm.click(C2)
    fsm.press(tip_of(fsm, "c1", 1))
    fsm.release(tip_of(fsm, "c1", 1))
    assert fsm.selected_arrow == 1 and fsm.can_delete
    assert fsm.delete_selected()
    co = fsm.selected()
    assert [a.target_eid for a in co.arrows] == ["C1"] and co.text == "\u00d86 THRU"
    assert fsm.selected_arrow is None
    assert fsm.delete_selected()                 # no handle -> the callout
    assert fsm.aset.callouts == [] and fsm.selected_cid is None
    assert fsm.delete_selected() is False
    assert fsm.undo() and len(fsm.aset.callouts) == 1


def test_fsm_zero_arrow_callout_is_legal_and_keeps_text():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.press(tip_of(fsm, "c1"))
    fsm.release(tip_of(fsm, "c1"))
    assert fsm.delete_selected()
    co = fsm.selected()
    assert co.arrows == () and co.text == "\u00d86 THRU"


def test_fsm_add_all_dedupes_and_orphan_is_noop():
    fsm, _ = make()
    click_add(fsm, C1)
    assert fsm.can_add_all
    d0 = depth(fsm)
    assert fsm.add_all_matches() == 1            # C2 shares C1's diameter; C3 does not
    co = fsm.selected()
    assert [a.target_eid for a in co.arrows] == ["C1", "C2"] and co.text == "2X \u00d86 THRU"
    assert depth(fsm) == d0 + 1
    assert fsm.add_all_matches() == 0 and depth(fsm) == d0 + 1   # nothing new: no push
    # orphan first circle arrow: no-op, not enabled
    fsm2, _ = make()
    click_add(fsm2, C1)
    co2 = fsm2.selected()
    fsm2.aset.callouts[0] = type(co2)(
        co2.cid, co2.kind, co2.text, co2.text_auto, co2.note_pos, co2.color_idx,
        (Arrow("GONE", "circle", None, Pt(1, 1)),))
    d = depth(fsm2)
    assert not fsm2.can_add_all and fsm2.add_all_matches() == 0 and depth(fsm2) == d


def test_fsm_add_all_honours_exclude_eids():
    fsm, ports = make()
    ports.excluded = frozenset({"C2"})
    click_add(fsm, C1)
    assert fsm.add_all_matches() == 0


# ------------------------------------------------------------ text edits
def test_fsm_manual_edit_stops_autotext():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.edit_text("my note")
    fsm.end_bursts()
    assert fsm.selected().text_auto is False
    fsm.arm_arrow()
    fsm.click(C2)
    assert fsm.selected().text == "my note"


def test_fsm_text_burst_is_one_push_and_sidecar_only_at_burst_end():
    fsm, ports = make()
    click_add(fsm, C1)
    d0, p0 = depth(fsm), ports.persists
    for t in ("a", "ab", "abc", "abcd"):
        fsm.edit_text(t)
    assert depth(fsm) == d0 + 1 and ports.persists == p0
    assert fsm.selected().text == "abcd"
    fsm.end_bursts()
    assert ports.persists == p0 + 1
    fsm.end_bursts()                              # idempotent
    assert ports.persists == p0 + 1
    fsm.edit_text("abcd")                         # unchanged text: not a burst
    assert depth(fsm) == d0 + 1


def test_fsm_burst_ends_on_selection_change_esc_exit_and_next_edit():
    fsm, ports = make()
    click_add(fsm, C1)
    click_add(fsm, C2)
    for how in ("select", "esc", "exit"):
        fsm.enter() if how == "exit" else None
        fsm.select("c1") if how != "exit" else fsm.select("c1")
        p0 = ports.persists
        fsm.edit_text(f"{how}-text")
        assert ports.persists == p0
        if how == "select":
            fsm.select("c2")
        elif how == "esc":
            assert fsm.esc() == "level1"
        else:
            fsm.exit()
        assert ports.persists == p0 + 1


def test_fsm_insert_symbol_clears_text_auto_and_joins_burst():
    fsm, ports = make()
    click_add(fsm, C1)
    d0, p0 = depth(fsm), ports.persists
    assert fsm.insert_symbol("\u00b0")
    assert fsm.selected().text_auto is False and fsm.selected().text.endswith("\u00b0")
    assert fsm.insert_symbol("\u00b1")
    assert depth(fsm) == d0 + 1 and ports.persists == p0
    fsm.end_bursts()
    assert ports.persists == p0 + 1
    fsm.select(None)
    assert fsm.insert_symbol("\u00d8") is False


def test_fsm_color_preset_scale_inch_edits():
    fsm, ports = make()
    click_add(fsm, ON_L1)
    assert fsm.set_color(3) and fsm.selected().color_idx == 3
    assert fsm.set_color(3) is False and fsm.set_color(9) is False
    assert fsm.set_preset("DEBURR") and fsm.selected().text == "DEBURR"
    fsm.set_show_inch(True)
    assert fsm.aset.show_inch and fsm.selected().text == "DEBURR"   # line text kept
    click_add(fsm, C1)
    d0 = depth(fsm)
    fsm.set_show_inch(False)
    fsm.set_show_inch(True)
    assert fsm.selected().text == '\u00d86 THRU (\u00d8.236")'
    assert depth(fsm) == d0 + 2
    p0 = ports.persists
    d1 = depth(fsm)
    fsm.set_text_scale(1.5)
    fsm.set_text_scale(2.5)
    fsm.set_text_scale(9.0)
    assert fsm.aset.text_scale == 3.0 and depth(fsm) == d1 + 1 and ports.persists == p0
    fsm.end_bursts()
    assert ports.persists == p0 + 1
    fsm.set_text_scale(0.01)
    assert fsm.aset.text_scale == 0.5


def test_fsm_set_preset_only_for_line_callouts():
    fsm, _ = make()
    click_add(fsm, C1)
    assert fsm.set_preset("DEBURR") is False


# --------------------------------------------------------------- palette
def test_fsm_palette_picks_next_unused_and_wraps_after_eight():
    fsm, _ = make()
    for _i in range(9):
        fsm.click(C1)
    assert [c.color_idx for c in fsm.aset.callouts] == [0, 1, 2, 3, 4, 5, 6, 7, 0]
    fsm.select("c3")
    fsm.delete_selected()
    fsm.click(C1)
    assert fsm.aset.callouts[-1].color_idx == 2   # lowest freed index... c1 and c9 both hold 0


def test_fsm_ordinals_follow_list_order():
    fsm, _ = make()
    for p in (C1, C2, C3):
        fsm.click(p)
    assert [v.ordinal for v in fsm.layout()] == [1, 2, 3]
    fsm.select("c2")
    fsm.delete_selected()
    views = fsm.layout()
    assert [(v.callout.cid, v.ordinal) for v in views] == [("c1", 1), ("c3", 2)]
    assert fsm.ordinal("c3") == 2 and fsm.ordinal("c2") is None


# ----------------------------------------------------------- mode / esc
def test_fsm_events_ignored_while_mode_off():
    fsm, _ = make(on=False)
    assert fsm.press(C1) is False
    fsm.click(C1)
    assert fsm.aset.callouts == [] and fsm.arm_note() is False and fsm.arm_arrow() is False


def test_fsm_two_level_esc_and_right_click():
    fsm, ports = make()
    click_add(fsm, C1)
    fsm.arm_note()
    assert fsm.esc() == "level1" and fsm.armed is None and fsm.selected_cid is None
    assert fsm.mode == AnnotateMode.ON
    assert fsm.esc(text_focused=True) == "level1"   # focus drop is level 1
    assert fsm.esc() == "exit" and fsm.mode == AnnotateMode.OFF
    fsm.enter()
    click_add(fsm, C1)
    fsm.arm_arrow()
    fsm.right_click()
    assert fsm.armed is None and fsm.selected_cid is None and fsm.mode == AnnotateMode.ON


def test_fsm_undo_redo_route_selection_and_persist():
    fsm, ports = make()
    click_add(fsm, C1)
    click_add(fsm, C2)
    p0 = ports.persists
    assert fsm.undo()
    assert fsm.selected_cid is None and len(fsm.aset.callouts) == 1
    assert fsm.can_redo and ports.persists == p0 + 1
    assert fsm.redo() and len(fsm.aset.callouts) == 2
    assert fsm.undo() and fsm.undo() and not fsm.undo()
    assert not fsm.can_undo


def test_fsm_load_set_swaps_document_and_history():
    fsm, _ = make()
    click_add(fsm, C1)
    other = AnnotationSet()
    fsm.load_set(other)
    assert fsm.aset is other and fsm.selected_cid is None and not fsm.can_undo


# ------------------------------------------------- resolve / orphan (gate 6)
def test_fsm_orphan_flagged_only_after_true_deletion_hint_kept():
    prims = list(PART)
    fsm, _ = make(prims)
    click_add(fsm, C1)
    assert fsm.orphan_count() == 0
    fsm.refresh_hints()
    assert fsm.selected().arrows[0].hint is not None
    prims[:] = [e for e in prims if e.eid != "C1"]
    assert fsm.orphan_count() == 1
    v = fsm.layout()[0].arrows[0]
    assert v.orphan and v.tip is not None and v.start is not None   # drawn at the hint
    fsm.refresh_hints()                                              # keeps the last hint
    assert fsm.selected().arrows[0].hint is not None


CORNER = [
    Seg("B8", Pt(45.0, 51.5118), Pt(45.0, -95.0)),
    Seg("63", Pt(124.7552, 51.5168), Pt(44.2484, 51.5168)),
    Seg("B9", Pt(44.2484, 51.5118), Pt(45.0, 51.5118)),
    Seg("BA", Pt(44.2484, 51.5118), Pt(44.2484, 51.5168)),
]


def test_fsm_line_arrow_survives_apply_dogbone_and_undo_same_t():
    model = Model(ModelState(primitives=list(CORNER), next_seq=1))
    fsm, _ = make(model=model)
    fsm.click(Pt(45.0, -20.0))                           # on B8 (raw clicked member)
    co = fsm.selected()
    assert co.kind == "line" and co.arrows[0].target_eid == "B8"
    fsm.press(tip_of(fsm, "c1"))
    fsm.drag(Pt(45.0, -50.0))
    fsm.release(Pt(45.0, -50.0))
    t = fsm.selected().arrows[0].anchor
    assert t is not None

    res = place_corner(CORNER, "B8", "63", Side(-1), 1.5875, set(), [], side_flip=+1)
    assert res.ok
    snap = model.snapshot()
    model.apply_corner(res)
    assert fsm.orphan_count() == 0                       # still resolves (member -> composite)
    assert not fsm.layout()[0].arrows[0].orphan
    assert abs(fsm.selected().arrows[0].anchor - t) < 1e-12   # fractional t untouched
    model.restore(snap)
    assert fsm.orphan_count() == 0
    assert abs(fsm.selected().arrows[0].anchor - t) < 1e-12
    assert same_target(
        fsm.layout()[0].arrows[0].rt,
        type(fsm.layout()[0].arrows[0].rt)(True, "line", fsm.layout()[0].arrows[0].rt.geom))


def test_fsm_inch_toggle_converts_hand_edited_marked_numbers_only():
    fsm, _ = make()
    click_add(fsm, C1)
    fsm.edit_text("\u00d86 THRU\nSLOT R3.175 x 3 DEEP 90\u00b0")
    fsm.end_bursts()
    assert fsm.selected().text_auto is False
    d0 = depth(fsm)
    fsm.set_show_inch(True)
    assert fsm.selected().text == (
        '\u00d86 (\u00d8.236") THRU\nSLOT R3.175 (R.125") x 3 DEEP 90\u00b0')
    assert fsm.selected().text_auto is False and depth(fsm) == d0 + 1
    fsm.set_show_inch(False)
    assert fsm.selected().text == "\u00d86 THRU\nSLOT R3.175 x 3 DEEP 90\u00b0"
    assert fsm.undo()
    assert fsm.selected().text.count('"') == 2


def test_fsm_edit_note_at_selects_and_focuses_only_on_note_body():
    fsm, ports = make()
    co = click_add(fsm, C1)
    fsm.select(None)
    f0 = ports.focus_calls
    assert fsm.edit_note_at(EMPTY) is False and ports.focus_calls == f0
    assert fsm.edit_note_at(note_centre(fsm, co.cid)) is True
    assert fsm.selected_cid == co.cid and ports.focus_calls == f0 + 1
    assert depth(fsm) == 1                       # selecting/focusing is not an edit
    fsm.arm_note()
    assert fsm.edit_note_at(note_centre(fsm, co.cid)) is False   # armed clicks bypass
