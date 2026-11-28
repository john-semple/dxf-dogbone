"""A1 gates 3-4 — canonical_run_ends, anchors, note box, edge point, default
note position, hit_test (ADR-039g, ADR-038e)."""
import math

import pytest

from annotate.hit import Hit, hit_test
from annotate.model import AnnotationSet, Arrow, Callout
from annotate.resolve import (
    ResolvedTarget,
    anchor_param_from_point,
    anchor_point,
    box_edge_point,
    canonical_run_ends,
    default_note_pos,
    geometry_bbox,
    note_box,
    resolve_arrow,
    text_height,
)
from geometry.entities import Arc, Circ, PointEnt, Pt, Seg, TextEnt


def rt_of(geom, kind):
    return ResolvedTarget(True, kind, geom)


def near(p, x, y, tol=1e-9):
    return abs(p.x - x) <= tol and abs(p.y - y) <= tol


def width_fn(s: str) -> float:
    return 0.5 * len(s)


# ------------------------------------------------------- canonical_run_ends


def test_annotate_canonical_horizontal_vertical_oblique():
    a, b = Pt(10, 0), Pt(0, 0)
    assert canonical_run_ends(a, b) == (b, a)  # x increasing
    assert canonical_run_ends(b, a) == (b, a)
    top, bot = Pt(0, 10), Pt(0, -10)
    assert canonical_run_ends(top, bot) == (bot, top)  # y increasing
    assert canonical_run_ends(bot, top) == (bot, top)
    # dominant axis: shallow -> x; steep -> y (even when y order disagrees with x)
    shallow_a, shallow_b = Pt(0, 5), Pt(10, 0)
    assert canonical_run_ends(shallow_a, shallow_b) == (shallow_a, shallow_b)
    steep_a, steep_b = Pt(0, 10), Pt(3, 0)  # y increasing => (3,0) first
    assert canonical_run_ends(steep_a, steep_b) == (steep_b, steep_a)


def test_annotate_canonical_45_degree_golden_and_one_ulp():
    a, b = Pt(0.0, 0.0), Pt(1.0, 1.0)
    base = canonical_run_ends(a, b)
    assert base == (a, b)  # tie -> x increasing
    assert canonical_run_ends(b, a) == (a, b)
    up = Pt(1.0, math.nextafter(1.0, 2.0))  # dy a hair larger
    dn = Pt(1.0, math.nextafter(1.0, 0.0))  # dy a hair smaller
    for far in (up, dn, Pt(math.nextafter(1.0, 2.0), 1.0), Pt(math.nextafter(1.0, 0.0), 1.0)):
        assert canonical_run_ends(a, far) == (a, far), far
        assert canonical_run_ends(far, a) == (a, far), far
    # falling diagonal: tie again -> x increasing
    p, q = Pt(0.0, 1.0), Pt(1.0, 0.0)
    assert canonical_run_ends(q, p) == (p, q)
    assert canonical_run_ends(q, Pt(0.0, math.nextafter(1.0, 2.0))) == (Pt(0.0, math.nextafter(1.0, 2.0)), q)


def test_annotate_canonical_degenerate_is_stable():
    p = Pt(2.0, 2.0)
    assert canonical_run_ends(p, p) == (p, p)


# ------------------------------------------------------------------ anchors


def test_annotate_anchor_point_circle_auto_and_pinned():
    rt = rt_of(Circ("C", Pt(10, 20), 5.0), "circle")
    assert near(anchor_point(rt, None, Pt(30, 20)), 15.0, 20.0)  # toward +x
    assert near(anchor_point(rt, None, Pt(10, 0)), 10.0, 15.0)  # toward -y
    assert near(anchor_point(rt, 90.0, Pt(-99, -99)), 10.0, 25.0)  # pinned wins
    assert near(anchor_point(rt, None, Pt(10, 20)), 15.0, 20.0)  # zero vector -> angle 0


def test_annotate_anchor_point_arc_span_clamped_including_zero_vector():
    arc = Arc("A", Pt(0, 0), 10.0, 90.0, 180.0)  # upper-left quadrant
    rt = rt_of(arc, "arc")
    assert near(anchor_point(rt, None, Pt(-10, 10)), -7.0710678118654755, 7.0710678118654755, 1e-9)  # in span
    # toward +x (angle 0, in the gap): nearer end is start (90) -> (0, 10)
    assert near(anchor_point(rt, None, Pt(50, 0)), 0.0, 10.0, 1e-9)
    # toward -y (angle -90 = 270): nearer end is end (180) -> (-10, 0)
    assert near(anchor_point(rt, None, Pt(0, -50)), -10.0, 0.0, 1e-9)
    # zero vector: angle 0 STILL clamped
    assert near(anchor_point(rt, None, Pt(0, 0)), 0.0, 10.0, 1e-9)
    # pinned out-of-span angle is clamped too; pinned in-span is honoured
    assert near(anchor_point(rt, 0.0, Pt(0, 0)), 0.0, 10.0, 1e-9)
    assert near(anchor_point(rt, 135.0, Pt(0, 0)), -7.0710678118654755, 7.0710678118654755, 1e-9)
    # wrapping arc (end < start)
    wrap = rt_of(Arc("W", Pt(0, 0), 10.0, 300.0, 60.0), "arc")
    assert near(anchor_point(wrap, None, Pt(50, 0)), 10.0, 0.0, 1e-9)  # 0 deg is inside
    assert near(anchor_point(wrap, None, Pt(-86.60254037844386, 50.0)), 5.0, 8.660254037844386, 1e-9)  # 150 -> end 60
    assert near(anchor_point(wrap, None, Pt(-86.60254037844386, -50.0)), 5.0, -8.660254037844386, 1e-9)  # 210 -> start 300


def test_annotate_anchor_point_line_auto_pinned_and_clamped():
    run = Seg("L", Pt(0, 0), Pt(10, 0))
    rt = rt_of(run, "line")
    assert near(anchor_point(rt, None, Pt(4.0, 9.0)), 4.0, 0.0)  # nearest point
    assert near(anchor_point(rt, None, Pt(-5.0, 2.0)), 0.0, 0.0)  # clamped
    assert near(anchor_point(rt, 0.25, Pt(99, 99)), 2.5, 0.0)  # pinned t
    assert near(anchor_point(rt, 7.0, Pt(0, 0)), 10.0, 0.0)  # t clamped to 1


def test_annotate_anchor_point_point_ignores_anchor_and_orphan_raises():
    rt = rt_of(PointEnt("P", Pt(3, 4)), "point")
    assert near(anchor_point(rt, 123.0, Pt(0, 0)), 3.0, 4.0)
    with pytest.raises(ValueError):
        anchor_point(ResolvedTarget(False, "circle", None), None, Pt(0, 0))
    with pytest.raises(ValueError):
        anchor_param_from_point(ResolvedTarget(False, "circle", None), Pt(0, 0))


def test_annotate_anchor_param_roundtrip():
    circ = rt_of(Circ("C", Pt(1, 2), 3.0), "circle")
    for ang in (0.0, 33.0, 180.0, 271.5):
        p = anchor_point(circ, ang, Pt(0, 0))
        assert abs(anchor_param_from_point(circ, p) - ang) < 1e-9
    arc = rt_of(Arc("A", Pt(0, 0), 4.0, 20.0, 100.0), "arc")
    p = anchor_point(arc, 60.0, Pt(0, 0))
    assert abs(anchor_param_from_point(arc, p) - 60.0) < 1e-9
    line = rt_of(Seg("L", Pt(0, 0), Pt(10, 10)), "line")
    for t in (0.0, 0.3, 1.0):
        p = anchor_point(line, t, Pt(0, 0))
        assert abs(anchor_param_from_point(line, p) - t) < 1e-9
    assert anchor_param_from_point(line, Pt(-50, -50)) == 0.0  # clamped
    assert anchor_param_from_point(rt_of(PointEnt("P", Pt(1, 1)), "point"), Pt(9, 9)) == 0.0
    zero = rt_of(Seg("Z", Pt(1, 1), Pt(1, 1)), "line")
    assert anchor_param_from_point(zero, Pt(5, 5)) == 0.0


# ------------------------------------------------------- text height + boxes


def test_annotate_text_height_formula_and_floor():
    assert abs(text_height((0, 0, 120, 60), 1.0) - 2.0) < 1e-12
    assert abs(text_height((0, 0, 60, 120), 2.0) - 4.0) < 1e-12
    assert abs(text_height((0, 0, 0.3, 0.3), 1.0) - 1.0 / 60.0) < 1e-12  # floor of 1.0
    assert abs(text_height(None, 1.5) - 1.5 / 60.0) < 1e-12


def _co(text, pos=Pt(10.0, 20.0)):
    return Callout("c1", "free", text, False, pos, 0, ())


def test_annotate_geometry_bbox_matches_canvas_convention():
    prims = [Seg("a", Pt(0, 0), Pt(4, 1)), Circ("c", Pt(10, 10), 2.0), TextEnt("t", Pt(-3, 5), "x"), PointEnt("p", Pt(1, 9))]
    assert geometry_bbox(prims) == (-3.0, 0.0, 12.0, 12.0)
    assert geometry_bbox([]) is None


def test_annotate_note_box_single_line_y_up():
    H = 2.0
    x0, y0, x1, y1 = note_box(_co("abcd"), H, width_fn)
    assert (x0, y1) == (10.0, 20.0)  # top-left anchor
    assert abs((y1 - y0) - (1 * 1.25 * H + 0.6 * H)) < 1e-12
    assert y0 < y1
    assert abs((x1 - x0) - (width_fn("abcd") + 0.6 * H)) < 1e-12


def test_annotate_note_box_multiline_uses_widest_line():
    H = 1.0
    x0, y0, x1, y1 = note_box(_co("ab\nabcdefgh\nabc"), H, width_fn)
    assert abs((y1 - y0) - (3 * 1.25 + 0.6)) < 1e-12
    assert abs((x1 - x0) - (width_fn("abcdefgh") + 0.6)) < 1e-12


def test_annotate_note_box_empty_text_has_min_width_and_one_line():
    H = 1.5
    x0, y0, x1, y1 = note_box(_co(""), H, width_fn)
    assert abs((y1 - y0) - (1.25 * H + 0.6 * H)) < 1e-12  # [""] -> one line, never zero
    assert abs((x1 - x0) - 4.0 * H) < 1e-12  # 4H minimum
    # whitespace-only text is NOT "empty": no minimum width
    x0, _, x1, _ = note_box(_co(" "), H, width_fn)
    assert abs((x1 - x0) - (width_fn(" ") + 0.6 * H)) < 1e-12


def test_annotate_box_edge_point_ray_and_centre_fallback():
    box = (0.0, 0.0, 10.0, 4.0)  # centre (5, 2)
    assert near(box_edge_point(box, Pt(100.0, 2.0)), 10.0, 2.0)  # right edge
    assert near(box_edge_point(box, Pt(-100.0, 2.0)), 0.0, 2.0)  # left edge
    assert near(box_edge_point(box, Pt(5.0, 100.0)), 5.0, 4.0)  # top edge
    assert near(box_edge_point(box, Pt(5.0, -100.0)), 5.0, 0.0)  # bottom edge
    p = box_edge_point(box, Pt(105.0, 102.0))  # 45 deg -> hits top edge first (hh < hw)
    assert near(p, 7.0, 4.0)
    assert near(box_edge_point(box, Pt(5.0, 2.0)), 10.0, 2.0)  # centre -> middle of right edge


def test_annotate_default_note_pos_away_from_centroid_and_left_shift():
    bbox = (0.0, 0.0, 100.0, 100.0)  # centroid (50, 50)
    H = 2.0
    right = rt_of(Circ("C", Pt(80, 50), 5.0), "circle")  # direction +x
    p = default_note_pos(right, bbox, H, note_w=30.0)
    assert near(p, 80.0 + 5.0 + 6 * H, 50.0)  # r clearance + 6H, no shift
    left = rt_of(Circ("C", Pt(20, 50), 5.0), "circle")  # direction -x
    p = default_note_pos(left, bbox, H, note_w=30.0)
    assert near(p, 20.0 - (5.0 + 6 * H) - 30.0, 50.0)  # shifted left by note_w
    up = rt_of(PointEnt("P", Pt(50, 90)), "point")
    assert near(default_note_pos(up, bbox, H, 30.0), 50.0, 90.0 + 6 * H)  # ux == 0: no shift


def test_annotate_default_note_pos_centroid_equals_target_goes_plus_x():
    bbox = (0.0, 0.0, 100.0, 100.0)
    rt = rt_of(PointEnt("P", Pt(50, 50)), "point")
    p = default_note_pos(rt, bbox, 2.0, 30.0)
    assert near(p, 50.0 + 12.0, 50.0)
    with pytest.raises(ValueError):
        default_note_pos(ResolvedTarget(False, "point", None), bbox, 2.0, 30.0)


# ------------------------------------------------------------------ hit_test


def _scene():
    prims = [Circ("C1", Pt(0, 0), 5.0), Circ("C2", Pt(40, 0), 5.0)]
    c1 = Callout("c1", "hole", "AAAA", True, Pt(10.0, 20.0), 0, (Arrow("C1", "circle", anchor=90.0),))
    c2 = Callout("c2", "hole", "BBBB", True, Pt(30.0, 20.0), 1, (Arrow("C2", "circle", anchor=90.0),))
    return prims, AnnotationSet([c1, c2], 3)


def _tip(prims, callout, i=0):
    rt = resolve_arrow(prims, callout.arrows[i])
    return anchor_point(rt, callout.arrows[i].anchor, Pt(0, 0))


def test_annotate_hit_test_priority_handle_note_leader():
    prims, aset = _scene()
    H = 1.0
    eps = 0.2
    c1 = aset.callouts[0]
    tip1 = _tip(prims, c1)  # (0, 5)
    # handle for the selected callout wins
    assert hit_test(aset, prims, tip1, eps, H, width_fn, selected_cid="c1") == Hit("handle", "c1", 0)
    # same point, nothing selected: the tip is on the leader end -> leader
    assert hit_test(aset, prims, tip1, eps, H, width_fn) == Hit("leader", "c1", 0)
    # inside a note body -> note
    x0, y0, x1, y1 = note_box(c1, H, width_fn)
    inside = Pt((x0 + x1) / 2, (y0 + y1) / 2)
    assert hit_test(aset, prims, inside, eps, H, width_fn) == Hit("note", "c1", None)
    # a selected callout's note still beats its own handle if the handle is not under the cursor
    assert hit_test(aset, prims, inside, eps, H, width_fn, selected_cid="c1") == Hit("note", "c1", None)
    # far away -> None
    assert hit_test(aset, prims, Pt(500, 500), eps, H, width_fn) is None


def test_annotate_hit_test_handles_only_for_selected_callout():
    prims, aset = _scene()
    tip2 = _tip(prims, aset.callouts[1])
    got = hit_test(aset, prims, tip2, 0.2, 1.0, width_fn, selected_cid="c1")
    assert got is not None and got.kind != "handle"
    assert hit_test(aset, prims, tip2, 0.2, 1.0, width_fn, selected_cid="c2") == Hit("handle", "c2", 0)


def test_annotate_hit_test_note_beats_leader_and_later_callout_on_top():
    prims, aset = _scene()
    H = 1.0
    # overlap the two notes: later callout (c2) is drawn on top
    c1 = aset.callouts[0]
    c2 = Callout("c2", "hole", "BBBB", True, c1.note_pos, 1, c2_arrows(aset))
    aset2 = AnnotationSet([c1, c2], 3)
    x0, y0, x1, y1 = note_box(c1, H, width_fn)
    inside = Pt((x0 + x1) / 2, (y0 + y1) / 2)
    assert hit_test(aset2, prims, inside, 0.2, H, width_fn) == Hit("note", "c2", None)


def c2_arrows(aset):
    return aset.callouts[1].arrows


def test_annotate_hit_test_leader_midpoint_and_orphan_hint():
    prims, aset = _scene()
    H = 1.0
    c1 = aset.callouts[0]
    tip = _tip(prims, c1)
    box = note_box(c1, H, width_fn)
    start = box_edge_point(box, tip)
    mid = Pt((start.x + tip.x) / 2, (start.y + tip.y) / 2)
    assert hit_test(aset, prims, mid, 0.2, H, width_fn) == Hit("leader", "c1", 0)
    # an orphan arrow is still hit-testable at its display hint (so it can be deleted)
    orphan = Callout(
        "c3", "hole", "XX", True, Pt(60.0, 20.0), 2, (Arrow("gone", "circle", hint=Pt(70.0, 3.0)),)
    )
    aset3 = AnnotationSet([orphan], 4)
    assert hit_test(aset3, prims, Pt(70.0, 3.0), 0.2, H, width_fn, selected_cid="c3") == Hit("handle", "c3", 0)
    no_hint = Callout("c4", "hole", "XX", True, Pt(60.0, 20.0), 2, (Arrow("gone", "circle"),))
    assert hit_test(AnnotationSet([no_hint], 5), prims, Pt(70.0, 3.0), 0.2, H, width_fn, selected_cid="c4") is None
