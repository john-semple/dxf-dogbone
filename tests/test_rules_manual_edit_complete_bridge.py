"""rules.manual_edit — complete_circle + bridge_collinear (ADR-033)."""
from __future__ import annotations

from geometry.entities import Arc, Circ, Pt, Seg
from rules.manual_edit import (
    PENDING_BRIDGE_EID,
    PENDING_CIRCLE_EID,
    REFUSAL_BRIDGE_NO_GAP,
    REFUSAL_BRIDGE_NOT_COLLINEAR,
    REFUSAL_BRIDGE_OVERLAP,
    REFUSAL_BRIDGE_SAME_RUN,
    REFUSAL_DOGBONE_ARC,
    REFUSAL_UNKNOWN_ARC,
    arc_at,
    bridge_collinear,
    complete_circle,
)


def test_rules_complete_circle_happy_path():
    arc = Arc(eid="A1", center=Pt(0, 0), r=5.0, start_deg=0.0, end_deg=90.0)
    res = complete_circle([arc], "A1")
    assert res.ok
    assert res.deletions == ["A1"]
    assert len(res.additions) == 1
    c = res.additions[0]
    assert isinstance(c, Circ)
    assert c.eid == PENDING_CIRCLE_EID
    assert c.center == Pt(0, 0) and c.r == 5.0


def test_rules_complete_circle_refuses_dogbone_arc():
    arc = Arc(eid="n3", center=Pt(1, 1), r=2.0, start_deg=45.0, end_deg=225.0)
    res = complete_circle([arc], "n3", dogbone_arc_eids={"n3"})
    assert not res.ok
    assert res.reason == REFUSAL_DOGBONE_ARC.format(eid="n3")


def test_rules_complete_circle_unknown_arc():
    res = complete_circle([], "GHOST")
    assert not res.ok
    assert res.reason == REFUSAL_UNKNOWN_ARC.format(eid="GHOST")


def test_rules_arc_at_picks_nearest():
    a1 = Arc(eid="A1", center=Pt(0, 0), r=10.0, start_deg=0.0, end_deg=90.0)
    a2 = Arc(eid="A2", center=Pt(100, 0), r=10.0, start_deg=0.0, end_deg=90.0)
    # point near a1's mid-span on the curve (~45°)
    import math
    p = Pt(10 * math.cos(math.radians(45)), 10 * math.sin(math.radians(45)))
    got = arc_at([a1, a2], p, eps_pick=1.0)
    assert got is not None and got.eid == "A1"
    assert arc_at([a1, a2], Pt(50, 50), eps_pick=1.0) is None


def test_rules_bridge_collinear_happy_path():
    a = Seg(eid="L1", a=Pt(0, 0), b=Pt(10, 0))
    b = Seg(eid="L2", a=Pt(20, 0), b=Pt(30, 0))
    res = bridge_collinear([a, b], "L1", "L2")
    assert res.ok
    assert res.deletions == []
    assert len(res.additions) == 1
    bridge = res.additions[0]
    assert isinstance(bridge, Seg)
    assert bridge.eid == PENDING_BRIDGE_EID
    ends = { (bridge.a.x, bridge.a.y), (bridge.b.x, bridge.b.y) }
    assert ends == {(10.0, 0.0), (20.0, 0.0)}


def test_rules_bridge_refuses_same_run():
    a = Seg(eid="L1", a=Pt(0, 0), b=Pt(10, 0))
    b = Seg(eid="L2", a=Pt(10, 0), b=Pt(20, 0))  # touches → one promoted run
    res = bridge_collinear([a, b], "L1", "L2")
    assert not res.ok
    # either SAME_RUN (promotion merges) or NO_GAP depending on resolve
    assert res.reason in (
        REFUSAL_BRIDGE_SAME_RUN,
        REFUSAL_BRIDGE_NO_GAP,
        REFUSAL_BRIDGE_OVERLAP,
    )


def test_rules_bridge_refuses_offset_parallel():
    a = Seg(eid="L1", a=Pt(0, 0), b=Pt(10, 0))
    b = Seg(eid="L2", a=Pt(20, 5), b=Pt(30, 5))
    res = bridge_collinear([a, b], "L1", "L2")
    assert not res.ok
    assert res.reason == REFUSAL_BRIDGE_NOT_COLLINEAR


def test_rules_bridge_refuses_overlap():
    a = Seg(eid="L1", a=Pt(0, 0), b=Pt(20, 0))
    b = Seg(eid="L2", a=Pt(10, 0), b=Pt(30, 0))
    res = bridge_collinear([a, b], "L1", "L2")
    assert not res.ok
    assert res.reason in (REFUSAL_BRIDGE_OVERLAP, REFUSAL_BRIDGE_SAME_RUN)


def test_rules_bridge_vertical_gap():
    a = Seg(eid="V1", a=Pt(0, 0), b=Pt(0, 10))
    b = Seg(eid="V2", a=Pt(0, 15), b=Pt(0, 25))
    res = bridge_collinear([a, b], "V1", "V2")
    assert res.ok
    bridge = res.additions[0]
    assert isinstance(bridge, Seg)
    ys = sorted([bridge.a.y, bridge.b.y])
    assert ys[0] == 10.0 and ys[1] == 15.0
