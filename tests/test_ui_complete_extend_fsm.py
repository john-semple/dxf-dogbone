"""Headless CompleteFSM + ExtendFSM + RadiusFSM (ADR-033 / ADR-035 / ADR-036)."""
from __future__ import annotations

from geometry.entities import Arc, Circ, EditResult, Pt, Seg
from rules.manual_edit import complete_circle, extend_to_target, fillet_two_lines
from ui.complete_fsm import CompleteFSM, CompleteMode
from ui.extend_fsm import ExtendFSM, ExtendMode
from ui.radius_fsm import RadiusFSM, RadiusMode


class _CompletePorts:
    def __init__(self, prims, dog=frozenset()):
        self.prims = list(prims)
        self.dog = dog
        self.applied: list[EditResult] = []

    def pick_arc(self, p_world: Pt):
        from rules.manual_edit import arc_at
        return arc_at(self.prims, p_world, eps_pick=2.0)

    def propose(self, eid: str) -> EditResult:
        return complete_circle(self.prims, eid, dogbone_arc_eids=self.dog)

    def apply(self, res: EditResult) -> None:
        self.applied.append(res)
        dels = set(res.deletions)
        self.prims = [e for e in self.prims if e.eid not in dels]
        self.prims.extend(res.additions)


class _ExtendPorts:
    def __init__(self, prims):
        self.prims = list(prims)
        self.applied: list[EditResult] = []

    def pick_edge(self, p_world: Pt):
        from rules.filters import promoted_edge_at
        return promoted_edge_at(self.prims, p_world, eps_pick=2.0)

    def pick_target(self, p_world: Pt):
        from rules.manual_edit import extend_target_at
        return extend_target_at(self.prims, p_world, eps_pick=2.0)

    def propose(self, p_world: Pt, subject_eid: str, target_eid: str) -> EditResult:
        return extend_to_target(self.prims, p_world, subject_eid, target_eid)

    def apply(self, res: EditResult) -> None:
        self.applied.append(res)


def test_ui_complete_fsm_pick_confirm():
    import math
    arc = Arc(eid="A1", center=Pt(0, 0), r=5.0, start_deg=0.0, end_deg=90.0)
    ports = _CompletePorts([arc])
    fsm = CompleteFSM(ports=ports)
    fsm.enter()
    assert fsm.mode == CompleteMode.ON
    p = Pt(5 * math.cos(math.radians(45)), 5 * math.sin(math.radians(45)))
    fsm.click_world(p)
    assert fsm.pending is not None and fsm.pending.ok
    res = fsm.confirm()
    assert res is not None and res.ok
    assert ports.applied
    assert any(isinstance(e, Circ) for e in ports.prims)


def test_ui_complete_fsm_refuses_dogbone():
    arc = Arc(eid="n1", center=Pt(0, 0), r=5.0, start_deg=0.0, end_deg=180.0)
    ports = _CompletePorts([arc], dog={"n1"})
    fsm = CompleteFSM(ports=ports)
    fsm.enter()
    fsm.click_world(Pt(5.0, 0.0))
    assert fsm.pending is None
    assert "DOGBONE_ARC" in (fsm.inline or "")


def test_ui_extend_fsm_two_pick_confirm():
    subj = Seg(eid="S", a=Pt(10, 0), b=Pt(20, 0))
    wall = Seg(eid="W", a=Pt(0, -5), b=Pt(0, 5))
    ports = _ExtendPorts([subj, wall])
    fsm = ExtendFSM(ports=ports)
    fsm.enter()
    assert fsm.mode == ExtendMode.ON
    fsm.click_world(Pt(10, 0))
    assert fsm.subject_eid is not None and fsm.target_eid is None
    fsm.click_world(Pt(0, 0))
    assert fsm.pending is not None and fsm.pending.ok
    res = fsm.confirm()
    assert res is not None and res.ok
    assert ports.applied


def test_ui_extend_fsm_refuses_bad_target_keeps_subject():
    subj = Seg(eid="S", a=Pt(0, 0), b=Pt(10, 0))
    other = Seg(eid="P", a=Pt(0, 5), b=Pt(10, 5))
    ports = _ExtendPorts([subj, other])
    fsm = ExtendFSM(ports=ports)
    fsm.enter()
    fsm.click_world(Pt(0, 0))
    first = fsm.subject_eid
    fsm.click_world(Pt(5, 5))
    assert fsm.subject_eid == first
    assert fsm.target_eid is None
    assert "NO_TARGET" in (fsm.inline or "")


class _RadiusPorts:
    def __init__(self, prims, r: float = 2.0):
        self.prims = list(prims)
        self.r = r
        self.applied: list[EditResult] = []

    def pick_edge(self, p_world: Pt):
        from rules.filters import promoted_edge_at
        return promoted_edge_at(self.prims, p_world, eps_pick=2.0)

    def propose(self, eid_a, eid_b, hint_a, hint_b) -> EditResult:
        return fillet_two_lines(
            self.prims, eid_a, eid_b, hint_a, hint_b, self.r)

    def apply(self, res: EditResult) -> None:
        self.applied.append(res)


def test_ui_radius_fsm_two_pick_confirm():
    h = Seg(eid="H", a=Pt(0, 0), b=Pt(20, 0))
    v = Seg(eid="V", a=Pt(0, 0), b=Pt(0, 20))
    ports = _RadiusPorts([h, v], r=2.0)
    fsm = RadiusFSM(ports=ports)
    fsm.enter()
    assert fsm.mode == RadiusMode.ON
    fsm.click_world(Pt(10, 0))
    assert fsm.eid_a is not None and fsm.eid_b is None
    fsm.click_world(Pt(0, 10))
    assert fsm.pending is not None and fsm.pending.ok
    res = fsm.confirm()
    assert res is not None and res.ok
    assert ports.applied
    assert fsm.applied_count == 1


def test_ui_radius_fsm_refuses_same_edge_keeps_first():
    h = Seg(eid="H", a=Pt(0, 0), b=Pt(20, 0))
    v = Seg(eid="V", a=Pt(0, 0), b=Pt(0, 20))
    ports = _RadiusPorts([h, v], r=2.0)
    fsm = RadiusFSM(ports=ports)
    fsm.enter()
    fsm.click_world(Pt(10, 0))
    first = fsm.eid_a
    fsm.click_world(Pt(15, 0))  # same run again
    assert fsm.eid_a == first
    assert fsm.eid_b is None
    assert "SAME_EDGE" in (fsm.inline or "")


class _PocketCloserPorts:
    def __init__(self, prims, r: float = 2.0):
        self.prims = list(prims)
        self.r = r
        self.applied: list[EditResult] = []

    def pick_edge(self, p_world: Pt):
        from rules.filters import promoted_edge_at
        return promoted_edge_at(self.prims, p_world, eps_pick=2.0)

    def propose(self, eid_a, eid_b, hint_a, hint_b) -> EditResult:
        from rules.manual_edit import close_pocket
        return close_pocket(
            self.prims, eid_a, eid_b, hint_a, hint_b, self.r)

    def apply(self, res: EditResult) -> None:
        self.applied.append(res)


def test_ui_pocket_closer_fsm_two_pick_confirm():
    from ui.pocket_closer_fsm import PocketCloserFSM, PocketCloserMode
    a = Seg(eid="A", a=Pt(0, 0), b=Pt(0, 20))
    b = Seg(eid="B", a=Pt(10, 0), b=Pt(10, 20))
    ports = _PocketCloserPorts([a, b], r=2.0)
    fsm = PocketCloserFSM(ports=ports)
    fsm.enter()
    assert fsm.mode == PocketCloserMode.ON
    fsm.click_world(Pt(0, 18))
    assert fsm.eid_a is not None and fsm.eid_b is None
    fsm.click_world(Pt(10, 18))
    assert fsm.pending is not None and fsm.pending.ok
    res = fsm.confirm()
    assert res is not None and res.ok
    assert ports.applied
    assert fsm.applied_count == 1


def test_ui_pocket_closer_fsm_refuses_same_edge_keeps_first():
    from ui.pocket_closer_fsm import PocketCloserFSM
    a = Seg(eid="A", a=Pt(0, 0), b=Pt(0, 20))
    b = Seg(eid="B", a=Pt(10, 0), b=Pt(10, 20))
    ports = _PocketCloserPorts([a, b], r=2.0)
    fsm = PocketCloserFSM(ports=ports)
    fsm.enter()
    fsm.click_world(Pt(0, 18))
    first = fsm.eid_a
    fsm.click_world(Pt(0, 15))
    assert fsm.eid_a == first
    assert fsm.eid_b is None
    assert "SAME_EDGE" in (fsm.inline or "")
