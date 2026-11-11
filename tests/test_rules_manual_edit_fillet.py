"""fillet_two_lines — ADR-036 geometry-only line–line radius."""
from __future__ import annotations

import math

from geometry.entities import Arc, Pt, Seg
from geometry import geomops as go
from model.model import Model
from model.state import ModelState
from rules.manual_edit import (
    REFUSAL_FILLET_NOT_HOSTABLE,
    REFUSAL_FILLET_SAME_EDGE,
    fillet_two_lines,
)


def _L_corner(length: float = 20.0):
    """Right angle at origin: +X and +Y legs."""
    h = Seg(eid="H", a=Pt(0, 0), b=Pt(length, 0))
    v = Seg(eid="V", a=Pt(0, 0), b=Pt(0, length))
    return [h, v]


def test_fillet_90_golden():
    r = 2.0
    prims = _L_corner()
    res = fillet_two_lines(
        prims, "H", "V", Pt(10, 0), Pt(0, 10), r)
    assert res.ok, res.reason
    assert len(res.trims) == 2
    assert len(res.additions) == 1
    assert not res.deletions
    arc = res.additions[0]
    assert isinstance(arc, Arc)
    assert abs(arc.r - r) < 1e-9
    # center at (R, R) for 90° inside corner on +X/+Y
    assert abs(arc.center.x - r) < 1e-6
    assert abs(arc.center.y - r) < 1e-6
    assert abs(go.dist(arc.center, Pt(0, 0)) - r * math.sqrt(2)) < 1e-6
    # tangents at (R,0) and (0,R)
    ends = {tr.new for tr in res.trims}
    # each trim has one endpoint at a tangent
    tangents = []
    for tr in res.trims:
        for p in tr.new:
            if abs(go.dist(p, arc.center) - r) < 1e-6:
                tangents.append(p)
    assert len(tangents) == 2
    span = go.span_len(arc.start_deg, arc.end_deg)
    assert abs(span - 90.0) < 1e-3
    # apex is outside the circle (fillet, not dogbone)
    assert go.dist(arc.center, Pt(0, 0)) > r + 1e-6


def test_fillet_60_span_identity():
    """60° corner: half-angle 30°, span = 120°."""
    r = 2.0
    # edges along +X and 60° from +X
    ang = math.radians(60)
    h = Seg(eid="H", a=Pt(0, 0), b=Pt(30, 0))
    v = Seg(eid="V", a=Pt(0, 0), b=Pt(30 * math.cos(ang), 30 * math.sin(ang)))
    res = fillet_two_lines(
        [h, v], "H", "V", Pt(20, 0),
        Pt(20 * math.cos(ang), 20 * math.sin(ang)), r)
    assert res.ok, res.reason
    arc = res.additions[0]
    assert isinstance(arc, Arc)
    span = go.span_len(arc.start_deg, arc.end_deg)
    assert abs(span - 120.0) < 1e-3
    # |c-apex| = R / sin(30°) = 2R
    assert abs(go.dist(arc.center, Pt(0, 0)) - 2.0 * r) < 1e-6


def test_fillet_120_span_identity():
    """120° corner: half-angle 60°, span = 60°."""
    r = 2.0
    ang = math.radians(120)
    h = Seg(eid="H", a=Pt(0, 0), b=Pt(30, 0))
    v = Seg(eid="V", a=Pt(0, 0), b=Pt(30 * math.cos(ang), 30 * math.sin(ang)))
    res = fillet_two_lines(
        [h, v], "H", "V", Pt(20, 0),
        Pt(20 * math.cos(ang), 20 * math.sin(ang)), r)
    assert res.ok, res.reason
    arc = res.additions[0]
    assert isinstance(arc, Arc)
    span = go.span_len(arc.start_deg, arc.end_deg)
    assert abs(span - 60.0) < 1e-3


def test_fillet_not_hostable_short_edge():
    r = 5.0
    prims = _L_corner(length=3.0)  # tangents need 5 mm along each edge
    res = fillet_two_lines(
        prims, "H", "V", Pt(2, 0), Pt(0, 2), r)
    assert not res.ok
    assert res.reason == REFUSAL_FILLET_NOT_HOSTABLE


def test_fillet_same_edge():
    prims = _L_corner()
    res = fillet_two_lines(
        prims, "H", "H", Pt(5, 0), Pt(8, 0), 2.0)
    assert not res.ok
    assert res.reason == REFUSAL_FILLET_SAME_EDGE


def test_fillet_bad_radius():
    prims = _L_corner()
    res = fillet_two_lines(
        prims, "H", "V", Pt(5, 0), Pt(0, 5), 0.0)
    assert not res.ok
    assert res.reason is not None and res.reason.startswith("RADIUS:")


def test_fillet_parallel_refused():
    a = Seg(eid="A", a=Pt(0, 0), b=Pt(10, 0))
    b = Seg(eid="B", a=Pt(0, 1), b=Pt(10, 1))
    res = fillet_two_lines(
        [a, b], "A", "B", Pt(5, 0), Pt(5, 1), 2.0)
    assert not res.ok
    assert res.reason is not None and res.reason.startswith("PARALLEL:")


def test_fillet_apply_edit_no_dogbone():
    r = 2.0
    prims = _L_corner()
    res = fillet_two_lines(
        prims, "H", "V", Pt(10, 0), Pt(0, 10), r)
    assert res.ok
    st = ModelState()
    st.primitives = list(prims)
    st.next_seq = 1
    m = Model(st)
    m.apply_edit(res)
    assert m.state.dogbones == []
    segs = [e for e in m.state.primitives if isinstance(e, Seg)]
    arcs = [e for e in m.state.primitives if isinstance(e, Arc)]
    assert len(arcs) == 1
    assert arcs[0].eid == "n1"
    assert abs(arcs[0].r - r) < 1e-9
    # both legs shortened away from origin
    for s in segs:
        assert go.dist(s.a, Pt(0, 0)) > 1e-6 or go.dist(s.b, Pt(0, 0)) > 1e-6
        assert min(go.dist(s.a, Pt(0, 0)), go.dist(s.b, Pt(0, 0))) >= r - 1e-6
