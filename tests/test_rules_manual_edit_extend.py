"""rules.manual_edit.extend_to_target — ADR-035."""
from __future__ import annotations

from geometry.entities import Arc, Circ, Pt, Seg
from rules.manual_edit import (
    REFUSAL_BAD_TARGET,
    REFUSAL_NO_EXTEND,
    REFUSAL_SELF_TARGET,
    extend_to_target,
)


def test_rules_extend_to_crossing_line():
    subj = Seg(eid="S", a=Pt(10, 0), b=Pt(20, 0))
    wall = Seg(eid="W", a=Pt(0, -5), b=Pt(0, 5))
    res = extend_to_target([subj, wall], Pt(10, 0), "S", "W")
    assert res.ok
    new_a, new_b = res.trims[0].new
    assert new_a.x == 0.0 and new_a.y == 0.0
    assert new_b == Pt(20, 0)


def test_rules_extend_refuses_when_target_misses_ray():
    subj = Seg(eid="S", a=Pt(0, 0), b=Pt(10, 0))
    # Parallel — no supporting-line intersection.
    other = Seg(eid="P", a=Pt(0, 5), b=Pt(10, 5))
    res = extend_to_target([subj, other], Pt(0, 0), "S", "P")
    assert not res.ok
    assert res.reason == REFUSAL_NO_EXTEND


def test_rules_extend_does_not_shorten_to_interior_target():
    # Target sits between ends; click right end — hit is behind the ray.
    subj = Seg(eid="S", a=Pt(0, 0), b=Pt(20, 0))
    wall = Seg(eid="W", a=Pt(15, -5), b=Pt(15, 5))
    res = extend_to_target([subj, wall], Pt(20, 0), "S", "W")
    assert not res.ok
    assert res.reason == REFUSAL_NO_EXTEND


def test_rules_extend_to_spanned_arc():
    subj = Seg(eid="S", a=Pt(0, 0), b=Pt(5, 0))
    arc = Arc(eid="A", center=Pt(20, 0), r=5.0, start_deg=180.0, end_deg=360.0)
    res = extend_to_target([subj, arc], Pt(5, 0), "S", "A")
    assert res.ok
    _a, new_b = res.trims[0].new
    assert abs(new_b.x - 15.0) < 1e-9


def test_rules_extend_refuses_circle_target():
    subj = Seg(eid="S", a=Pt(0, 0), b=Pt(5, 0))
    circ = Circ(eid="C", center=Pt(20, 0), r=5.0)
    res = extend_to_target([subj, circ], Pt(5, 0), "S", "C")
    assert not res.ok
    assert res.reason == REFUSAL_BAD_TARGET.format(eid="C")


def test_rules_extend_refuses_self_target():
    subj = Seg(eid="S", a=Pt(0, 0), b=Pt(10, 0))
    res = extend_to_target([subj], Pt(0, 0), "S", "S")
    assert not res.ok
    assert res.reason == REFUSAL_SELF_TARGET
