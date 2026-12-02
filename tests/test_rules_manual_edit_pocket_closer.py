"""close_pocket — ADR-044 geometry-only pocket closer."""
from __future__ import annotations

import math

from geometry.entities import Arc, Pt, Seg
from geometry import geomops as go
from geometry.tolerances import EPS_COINCIDE
from model.model import Model
from model.state import ModelState
from rules.manual_edit import (
    REFUSAL_POCKET_DEGENERATE_HINT,
    REFUSAL_POCKET_INTERSECT,
    REFUSAL_POCKET_SAME_EDGE,
    REFUSAL_POCKET_STRIP,
    REFUSAL_POCKET_TANGENT,
    REFUSAL_POCKET_TOO_NARROW,
    close_pocket,
)


def _parallel_walls(width: float = 10.0, height: float = 20.0):
    """Vertical walls at x=0 and x=width, from y=0 to y=height."""
    a = Seg(eid="A", a=Pt(0.0, 0.0), b=Pt(0.0, height))
    b = Seg(eid="B", a=Pt(width, 0.0), b=Pt(width, height))
    return [a, b]


def test_pocket_closer_parallel_90_golden():
    r = 2.0
    w = 10.0  # 2R < W < 4R? 4 < 10 < 8? No — 10 > 8. Use W=6: 4 < 6 < 8.
    w = 6.0
    prims = _parallel_walls(width=w, height=20.0)
    res = close_pocket(
        prims, "A", "B", Pt(0.0, 18.0), Pt(w, 18.0), r)
    assert res.ok, res.reason
    assert res.trims == []
    assert res.deletions == []
    assert len(res.additions) == 3
    arcs = [e for e in res.additions if isinstance(e, Arc)]
    segs = [e for e in res.additions if isinstance(e, Seg)]
    assert len(arcs) == 2 and len(segs) == 1
    for arc in arcs:
        assert abs(arc.r - r) < 1e-9
        assert abs(go.span_len(arc.start_deg, arc.end_deg) - 90.0) < 1e-3
    conn = segs[0]
    assert abs(go.dist(conn.a, conn.b) - (w - 2.0 * r)) < 1e-6
    # centers inset R from walls at the chosen end y=20
    centers = sorted((a.center.x, a.center.y) for a in arcs)
    assert abs(centers[0][0] - r) < 1e-6
    assert abs(centers[1][0] - (w - r)) < 1e-6
    assert abs(centers[0][1] - 20.0) < 1e-6
    assert abs(centers[1][1] - 20.0) < 1e-6


def test_pocket_closer_nonparallel_tangent_identity():
    r = 2.0
    # Left vertical; right tilted ~10° outward at top (non-intersecting).
    a = Seg(eid="A", a=Pt(0.0, 0.0), b=Pt(0.0, 30.0))
    ang = math.radians(10.0)
    b = Seg(
        eid="B",
        a=Pt(12.0, 0.0),
        b=Pt(12.0 + 30.0 * math.sin(ang), 30.0 * math.cos(ang)),
    )
    res = close_pocket(
        [a, b], "A", "B", Pt(0.0, 28.0), Pt(b.b.x, b.b.y - 1.0), r)
    assert res.ok, res.reason
    arcs = [e for e in res.additions if isinstance(e, Arc)]
    conn = next(e for e in res.additions if isinstance(e, Seg))
    assert go.dist(conn.a, conn.b) > EPS_COINCIDE
    for arc in arcs:
        # each arc endpoint set includes a wall end and a connector end
        p0, p1 = go.arc_endpoints(arc)
        assert abs(go.dist(arc.center, p0) - r) < 1e-6
        assert abs(go.dist(arc.center, p1) - r) < 1e-6
        # connector end is tangent: radius to T ⟂ connector
        for t in (conn.a, conn.b):
            if min(go.dist(t, p0), go.dist(t, p1)) <= 1e-5:
                rx, ry = t.x - arc.center.x, t.y - arc.center.y
                cx, cy = conn.b.x - conn.a.x, conn.b.y - conn.a.y
                assert abs(rx * cx + ry * cy) < 1e-4


def test_pocket_closer_promoted_run_unchanged_members():
    r = 2.0
    m0 = Seg(eid="m0", a=Pt(0.0, 0.0), b=Pt(0.0, 10.0))
    m1 = Seg(eid="m1", a=Pt(0.0, 10.0), b=Pt(0.0, 20.0))
    # primitives are members; close_pocket resolves via chain_run from seed
    b = Seg(eid="B", a=Pt(8.0, 0.0), b=Pt(8.0, 20.0))
    prims = [m0, m1, b]
    res = close_pocket(
        prims, "m1", "B", Pt(0.0, 19.0), Pt(8.0, 19.0), r)
    assert res.ok, res.reason
    st = ModelState()
    st.primitives = list(prims)
    st.next_seq = 1
    model = Model(st)
    before = {e.eid: e for e in model.state.primitives if isinstance(e, Seg)}
    model.apply_edit(res)
    after_segs = {e.eid: e for e in model.state.primitives if isinstance(e, Seg)}
    for eid in ("m0", "m1", "B"):
        assert eid in after_segs
        assert go.dist(after_segs[eid].a, before[eid].a) < 1e-9
        assert go.dist(after_segs[eid].b, before[eid].b) < 1e-9
    arcs = [e for e in model.state.primitives if isinstance(e, Arc)]
    assert len(arcs) == 2


def test_pocket_closer_same_edge():
    prims = _parallel_walls()
    res = close_pocket(
        prims, "A", "A", Pt(0, 18), Pt(0, 15), 2.0)
    assert not res.ok
    assert res.reason == REFUSAL_POCKET_SAME_EDGE


def test_pocket_closer_bad_radius():
    prims = _parallel_walls()
    res = close_pocket(
        prims, "A", "B", Pt(0, 18), Pt(10, 18), 0.0)
    assert not res.ok
    assert res.reason is not None and res.reason.startswith("POCKET_CLOSER:")


def test_pocket_closer_intersecting():
    a = Seg(eid="A", a=Pt(0, 0), b=Pt(10, 10))
    b = Seg(eid="B", a=Pt(0, 10), b=Pt(10, 0))
    res = close_pocket(
        [a, b], "A", "B", Pt(9, 9), Pt(9, 1), 1.0)
    assert not res.ok
    assert res.reason == REFUSAL_POCKET_INTERSECT


def test_pocket_closer_too_narrow():
    r = 2.0
    prims = _parallel_walls(width=3.0)  # W < 2R
    res = close_pocket(
        prims, "A", "B", Pt(0, 18), Pt(3, 18), r)
    assert not res.ok
    assert res.reason == REFUSAL_POCKET_TOO_NARROW


def test_pocket_closer_strip_collinear():
    a = Seg(eid="A", a=Pt(0, 0), b=Pt(10, 0))
    b = Seg(eid="B", a=Pt(0, 0.0005), b=Pt(10, 0.0005))  # nearly collinear / strip collapse via side eps?
    # Both nearly on same line — sides may fail STRIP if within eps of line.
    # Use exact collinear offset 0:
    b = Seg(eid="B", a=Pt(20, 0), b=Pt(30, 0))
    res = close_pocket(
        [a, b], "A", "B", Pt(9, 0), Pt(29, 0), 1.0)
    assert not res.ok
    assert res.reason == REFUSAL_POCKET_STRIP


def test_pocket_closer_degenerate_hint_midspan():
    prims = _parallel_walls(height=20.0)
    res = close_pocket(
        prims, "A", "B", Pt(0, 10), Pt(10, 18), 2.0)
    assert not res.ok
    assert res.reason == REFUSAL_POCKET_DEGENERATE_HINT


def test_pocket_closer_mixed_ends_tangent():
    prims = _parallel_walls()
    # top of A, bottom of B
    res = close_pocket(
        prims, "A", "B", Pt(0, 18), Pt(10, 2), 2.0)
    assert not res.ok
    assert res.reason == REFUSAL_POCKET_TANGENT


def test_pocket_closer_apply_edit_no_dogbone_unchosen_ends():
    r = 2.0
    w = 10.0
    prims = _parallel_walls(width=w)
    res = close_pocket(
        prims, "A", "B", Pt(0, 18), Pt(w, 18), r)
    assert res.ok, res.reason
    st = ModelState()
    st.primitives = list(prims)
    st.next_seq = 1
    m = Model(st)
    m.apply_edit(res)
    assert m.state.dogbones == []
    segs = {e.eid: e for e in m.state.primitives if isinstance(e, Seg)}
    arcs = [e for e in m.state.primitives if isinstance(e, Arc)]
    assert len(arcs) == 2
    assert "A" in segs and "B" in segs
    # unchosen ends at y=0 unchanged
    assert abs(segs["A"].a.y) < 1e-9 or abs(segs["A"].b.y) < 1e-9
    bottom_a = segs["A"].a if abs(segs["A"].a.y) < abs(segs["A"].b.y) else segs["A"].b
    bottom_b = segs["B"].a if abs(segs["B"].a.y) < abs(segs["B"].b.y) else segs["B"].b
    assert abs(bottom_a.y) < 1e-9 and abs(bottom_b.y) < 1e-9
    assert go.dist(segs["A"].a, prims[0].a) < 1e-9
    assert go.dist(segs["A"].b, prims[0].b) < 1e-9
