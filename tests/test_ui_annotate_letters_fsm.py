"""Letters mode through the Tk-free FSM (ADR-040): layout, hit, undo, anchors."""
from __future__ import annotations

import sys
from dataclasses import replace

from annotate.letters import callout_labels
from geometry.entities import Pt
from tests.test_ui_annotate_fsm import C1, C2, C3, ON_L1, depth, make


def _view(fsm, cid="c1"):
    return next(v for v in fsm.layout() if v.callout.cid == cid)


def _letters_callout(fsm):
    """c1 with two hole targets (C1 + C2), letters style, selected."""
    fsm.click(C1)
    fsm.click(C2, shift=True)
    assert fsm.set_style("letters")
    return fsm.selected()


def test_fsm_letters_style_switch_is_one_undo_step_and_redoable():
    fsm, ports = make()
    fsm.click(C1)
    d0 = depth(fsm)
    assert fsm.set_style("letters")
    assert depth(fsm) == d0 + 1
    assert fsm.selected().style == "letters"
    assert not fsm.set_style("letters")          # unchanged -> no push
    assert not fsm.set_style("bogus")
    assert depth(fsm) == d0 + 1
    assert fsm.undo() and fsm.selected().style == "arrow"
    assert fsm.redo() and fsm.selected().style == "letters"
    assert ports.persists >= 1


def test_fsm_letters_layout_has_no_leader_and_a_letter_per_target():
    fsm, _ = make()
    _letters_callout(fsm)
    v = _view(fsm)
    assert v.letters and v.label == "A"
    assert [av.start for av in v.arrows] == [None, None]
    assert all(av.letter is not None for av in v.arrows)
    fsm.click(C3)
    labels = [x.label for x in fsm.layout()]
    assert labels == ["A", "#2"]                 # arrow callouts keep their ordinal


def test_fsm_letters_anchors_survive_arrows_to_letters_and_back():
    fsm, _ = make()
    fsm.click(C1)
    co = fsm.selected()
    pinned = replace(co.arrows[0], anchor=90.0)
    fsm.aset.callouts[0] = replace(co, arrows=(pinned,))
    before = _view(fsm).arrows[0].tip
    fsm.set_style("letters")
    assert fsm.selected().arrows[0].anchor == 90.0
    assert _view(fsm).arrows[0].start is None
    fsm.set_style("arrow")
    assert fsm.selected().arrows[0].anchor == 90.0
    after = _view(fsm).arrows[0]
    assert after.start is not None
    assert (after.tip.x, after.tip.y) == (before.x, before.y)


def test_fsm_letters_press_on_letter_selects_target_no_drag_and_delete_removes_one():
    fsm, ports = make()
    _letters_callout(fsm)
    v = _view(fsm)
    spot1 = v.arrows[1].letter
    assert fsm.press(spot1) is True
    assert (fsm.selected_cid, fsm.selected_arrow) == ("c1", 1)
    d0 = depth(fsm)
    fsm.drag(Pt(spot1.x + 5, spot1.y + 5))       # no sliding / pinning in letters mode
    fsm.release(Pt(spot1.x + 5, spot1.y + 5))
    assert depth(fsm) == d0
    assert fsm.selected().arrows[1].anchor is None
    assert not fsm.can_reset_arrow
    assert not fsm.reset_arrow()
    assert fsm.delete_selected()
    co = fsm.selected()
    assert co is not None and [a.target_eid for a in co.arrows] == ["C1"]
    assert co.style == "letters"


def test_fsm_letters_reset_arrow_disabled_even_for_a_pinned_arrow():
    fsm, _ = make()
    fsm.click(C1)
    co = fsm.selected()
    fsm.aset.callouts[0] = replace(co, arrows=(replace(co.arrows[0], anchor=10.0),))
    fsm.select("c1", 0)
    assert fsm.can_reset_arrow
    fsm.set_style("letters")
    assert fsm.selected_arrow == 0 and not fsm.can_reset_arrow


def test_fsm_letters_shift_click_and_add_all_work_in_letters_style():
    fsm, _ = make()
    fsm.click(C1)
    fsm.set_style("letters")
    fsm.click(C3, shift=True)
    assert [a.target_eid for a in fsm.selected().arrows] == ["C1", "C3"]
    fsm.select("c1")
    n = fsm.add_all_matches()
    assert n == 1                                 # C2 (same diameter as C1)
    assert fsm.selected().style == "letters"
    assert len(_view(fsm).arrows) == 3
    assert all(av.start is None for av in _view(fsm).arrows)


def test_fsm_letters_for_all_one_push_keeps_text_auto_kind():
    fsm, _ = make()
    fsm.click(C1)
    fsm.click(ON_L1)                              # a line callout
    fsm.click(C3)
    fsm.set_style("letters")                      # c3 already letters
    before = [(c.text, c.text_auto, c.kind) for c in fsm.aset.callouts]
    d0 = depth(fsm)
    assert fsm.letters_for_all() == 2
    assert depth(fsm) == d0 + 1
    assert all(c.style == "letters" for c in fsm.aset.callouts)
    assert [(c.text, c.text_auto, c.kind) for c in fsm.aset.callouts] == before
    assert callout_labels(fsm.aset.callouts) == ["A", "B", "C"]
    assert fsm.letters_for_all() == 0 and depth(fsm) == d0 + 1
    assert not fsm.can_letters_all
    assert fsm.undo()
    assert [c.style for c in fsm.aset.callouts] == ["arrow", "arrow", "letters"]


def test_fsm_letters_tag_edit_one_push_validation_and_arrow_mode_refused():
    fsm, ports = make()
    fsm.click(C1)
    assert not fsm.can_set_tag and not fsm.set_tag("F")       # arrow mode
    fsm.set_style("letters")
    assert fsm.can_set_tag
    d0 = depth(fsm)
    assert fsm.set_tag("F")
    assert depth(fsm) == d0 + 1 and fsm.selected().tag == "F"
    assert _view(fsm).label == "F"
    assert not fsm.set_tag("F") and depth(fsm) == d0 + 1       # unchanged
    assert not fsm.set_tag("toolong") and fsm.selected().tag == "F"
    assert ports.statuses[-1]
    assert fsm.set_tag("") and fsm.selected().tag is None and _view(fsm).label == "A"
    assert fsm.undo() and fsm.selected().tag == "F"
    assert fsm.set_tag("Z9", cid="c1") and fsm.selected().tag == "Z9"


def test_fsm_letters_module_still_does_not_import_tkinter():
    import subprocess

    code = "import sys, ui.annotate_fsm, annotate.letters; assert 'tkinter' not in sys.modules"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
