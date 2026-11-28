"""Pocket regions through the Tk-free FSM (ADR-041; DoD 6)."""
from __future__ import annotations

import sys

from annotate.autotext import REGION_PRESETS
from annotate.model import REGION_GAP_DEFAULT
from geometry.entities import Circ, Pt, Seg
from tests.test_ui_annotate_fsm import depth, make
from ui.annotate_fsm import AnnotateMode
import ui.messages as msg

# Plate 120x80 with two distinct pockets and one circle inside pocket 1
POCKET_PRIMS = [
    Seg("o1", Pt(0, 0), Pt(120, 0)),
    Seg("o2", Pt(120, 0), Pt(120, 80)),
    Seg("o3", Pt(120, 80), Pt(0, 80)),
    Seg("o4", Pt(0, 80), Pt(0, 0)),
    # Pocket 1: [10..50] x [10..70]
    Seg("p1a", Pt(10, 10), Pt(50, 10)),
    Seg("p1b", Pt(50, 10), Pt(50, 70)),
    Seg("p1c", Pt(50, 70), Pt(10, 70)),
    Seg("p1d", Pt(10, 70), Pt(10, 10)),
    # Pocket 2: [65..105] x [10..70]
    Seg("p2a", Pt(65, 10), Pt(105, 10)),
    Seg("p2b", Pt(105, 10), Pt(105, 70)),
    Seg("p2c", Pt(105, 70), Pt(65, 70)),
    Seg("p2d", Pt(65, 70), Pt(65, 10)),
    # Circle inside pocket 2 rim (for precedence test)
    Circ("c1", Pt(85, 40), 5.0),
]

S1 = Pt(30.0, 40.0)
S1_ALT = Pt(20.0, 20.0)
S2 = Pt(72.0, 40.0)
OUTSIDE = Pt(200.0, 200.0)
C1_RIM = Pt(90.0, 40.0)


def test_fsm_pocket_sticky_arm_and_disarm_paths():
    fsm, _ = make(POCKET_PRIMS)
    assert fsm.armed is None
    assert fsm.arm_pocket() is True
    assert fsm.armed == "pocket"
    # Clicking again disarms
    assert fsm.arm_pocket() is False
    assert fsm.armed is None

    # Esc level 1 disarms without exiting mode; Esc level 2 exits
    assert fsm.arm_pocket() is True
    assert fsm.esc() == "level1"
    assert fsm.on and fsm.armed is None
    assert fsm.esc() == "exit"
    assert fsm.mode == AnnotateMode.OFF

    # Right click disarms without exiting
    fsm.enter()
    assert fsm.arm_pocket() is True
    fsm.right_click()
    assert fsm.on and fsm.armed is None


def test_fsm_pocket_plain_click_shift_click_and_covered_noop():
    fsm, ports = make(POCKET_PRIMS)
    fsm.arm_pocket()

    # Outside click -> no callout, stays armed, status reported
    d0 = depth(fsm)
    fsm.click(OUTSIDE)
    assert depth(fsm) == d0 and fsm.aset.callouts == [] and fsm.armed == "pocket"
    assert ports.statuses[-1] == msg.ANNOT_REGION_UNBOUNDED

    # Plain click inside pocket 1 -> new region callout, stays armed
    fsm.click(S1)
    assert depth(fsm) == d0 + 1
    assert fsm.armed == "pocket"
    co = fsm.selected()
    assert co is not None and co.kind == "region" and co.style == "letters"
    assert co.text == REGION_PRESETS[0]
    assert co.seeds == (S1,) and co.arrows == ()
    assert not fsm.can_add_arrow and not fsm.can_set_style and fsm.can_set_tag

    # Shift+click already covered pocket 1 -> no-op + status
    d1 = depth(fsm)
    fsm.click(S1_ALT, shift=True)
    assert depth(fsm) == d1 and len(fsm.selected().seeds) == 1
    assert ports.statuses[-1] == msg.ANNOT_REGION_COVERED

    # Shift+click pocket 2 -> adds seed to selected callout (one push)
    fsm.click(S2, shift=True)
    assert depth(fsm) == d1 + 1
    assert fsm.selected().seeds == (S1, S2)
    v = fsm.layout()[0]
    assert v.label == "A" and len(v.region_fills) == 2 and len(v.seeds) == 2

    # Shift+click with no selection -> behaves as plain click (creates c2)
    fsm.select(None)
    d2 = depth(fsm)
    fsm.click(S1, shift=True)
    assert depth(fsm) == d2 + 1 and len(fsm.aset.callouts) == 2
    assert fsm.selected().cid == "c2" and fsm.selected().color_idx != co.color_idx


def test_fsm_pocket_takes_precedence_over_feature_picking_and_unarmed_unchanged():
    fsm, _ = make(POCKET_PRIMS)
    # Unarmed click on circle rim -> creates a hole callout as usual
    fsm.click(C1_RIM)
    assert fsm.selected().kind == "hole"

    # Armed Pocket click at C1_RIM (or Shift+click when hole callout selected) -> region, not hole
    fsm.arm_pocket()
    assert fsm.press(C1_RIM) is False  # armed bypasses hit_test
    fsm.click(C1_RIM, shift=True)      # selected is "hole", so acts as plain region click
    assert fsm.selected().kind == "region"
    assert len(fsm.aset.callouts) == 2


def test_fsm_regions_module_does_not_import_tkinter():
    import subprocess

    code = "import sys, ui.annotate_fsm, annotate.regions; assert 'tkinter' not in sys.modules"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_fsm_region_letter_hit_delete_seed_reset_noop_and_presets():
    fsm, _ = make(POCKET_PRIMS)
    fsm.arm_pocket()
    fsm.click(S1)
    fsm.click(S2, shift=True)
    fsm.arm_pocket()  # disarm

    # Unselected region letter hit -> selects callout (cid, None)
    fsm.select(None)
    assert fsm.press(S2) is True
    assert (fsm.selected_cid, fsm.selected_arrow) == ("c1", None)

    # Selected region letter hit -> selects (cid, seed_idx), no drag, Reset arrow is no-op
    assert fsm.press(S2) is True
    assert (fsm.selected_cid, fsm.selected_arrow) == ("c1", 1)
    assert not fsm.can_reset_arrow and not fsm.reset_arrow()

    # Delete removes that one seed; other remains
    d0 = depth(fsm)
    assert fsm.delete_selected() is True
    assert depth(fsm) == d0 + 1
    assert fsm.selected().seeds == (S1,) and fsm.selected_arrow is None

    # Region preset dropdown & inch toggle work
    assert fsm.set_preset("POCKET 4mm DEEP") is True
    fsm.set_show_inch(True)
    assert fsm.selected().text == 'POCKET 4mm (.157") DEEP'


def test_fsm_gap_slider_one_push_per_burst_and_recompute():
    # Pocket with a 0.3 mm gap on right wall
    gap_prims = [
        Seg("b", Pt(0, 0), Pt(40, 0)),
        Seg("r1", Pt(40, 0), Pt(40, 9.85)),
        Seg("r2", Pt(40, 10.15), Pt(40, 20)),
        Seg("t", Pt(40, 20), Pt(0, 20)),
        Seg("l", Pt(0, 20), Pt(0, 0)),
    ]
    fsm, ports = make(gap_prims)
    fsm.arm_pocket()
    fsm.click(Pt(20, 10))
    assert fsm.orphan_count() == 0

    d0 = depth(fsm)
    p0 = ports.persists
    fsm.set_region_gap(0.25, repaint=False)
    fsm.set_region_gap(0.10, repaint=False)  # 0.3 mm gap opens up -> orphan after recompute
    assert depth(fsm) == d0 + 1
    assert ports.persists == p0  # not persisted until burst ends
    fsm.end_bursts()
    assert ports.persists == p0 + 1
    assert fsm.aset.region_gap == 0.10
    assert fsm.orphan_count() == 1
    assert fsm.undo() is True
    assert fsm.aset.region_gap == REGION_GAP_DEFAULT
    assert fsm.orphan_count() == 0
