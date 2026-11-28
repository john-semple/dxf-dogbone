"""A1 gates 1-2 — resolve_arrow, target_at, matching_circle_eids (ADR-039g).

ADR-012 applies: arrows reference MEMBER eids; after a real apply_corner the
registered composite is found through ``Seg.members``.
"""
import copy

from annotate.model import Arrow
from annotate.resolve import (
    anchor_point,
    matching_circle_eids,
    resolve_arrow,
    target_at,
)
from geometry.entities import Arc, Circ, PassThrough, PointEnt, Pt, Seg, Side
from model.model import Model
from model.state import ModelState
from rules.engine import place_corner

CORNER = [
    Seg("B8", Pt(45.0, 51.5118), Pt(45.0, -95.0)),
    Seg("63", Pt(124.7552, 51.5168), Pt(44.2484, 51.5168)),
    Seg("B9", Pt(44.2484, 51.5118), Pt(45.0, 51.5118)),
    Seg("BA", Pt(44.2484, 51.5118), Pt(44.2484, 51.5168)),
]
RUN = [
    Seg("m1", Pt(0.0, 0.0), Pt(0.0, -5.0)),
    Seg("m2", Pt(0.0, -5.0), Pt(0.0, -10.0)),
    Seg("e2", Pt(0.0, 0.0), Pt(10.0, 0.0)),
]


def _close(p, q, tol=1e-9):
    return abs(p.x - q.x) <= tol and abs(p.y - q.y) <= tol


# ------------------------------------------------------------------ gate 1


def test_annotate_resolve_plain_eid():
    c = Circ("C1", Pt(5.0, 5.0), 2.0)
    rt = resolve_arrow([c, Seg("L", Pt(0, 0), Pt(1, 0))], Arrow("C1", "circle"))
    assert rt.ok and rt.kind == "circle" and rt.geom == c


def test_annotate_resolve_arc_and_point_kinds():
    a = Arc("A1", Pt(0, 0), 3.0, 10.0, 80.0)
    p = PointEnt("P1", Pt(1.0, 2.0))
    prims = [a, p]
    assert resolve_arrow(prims, Arrow("A1", "arc")).geom == a
    assert resolve_arrow(prims, Arrow("P1", "point")).geom == p


def test_annotate_resolve_member_eid_to_composite_after_real_apply_corner():
    res = place_corner(CORNER, "B8", "63", Side(-1), 1.5875, set(), [], side_flip=+1)
    assert res.ok
    arrow = Arrow("B8", "line", anchor=0.5)  # member eid, pinned t
    before = resolve_arrow(CORNER, arrow)
    assert before.ok and before.geom.eid == "promoted-B8"

    m = Model(ModelState(primitives=list(CORNER), next_seq=1))
    m.apply_corner(res)
    got = {e.eid: e for e in m.state.primitives}
    assert "B8" not in got and got["promoted-B8"].members == ("B8",)  # members retained

    after = resolve_arrow(m.state.primitives, arrow)
    assert after.ok and after.kind == "line"
    assert after.geom.eid == "promoted-B8" and after.geom.members == ("B8",)
    # the run was trimmed by the dogbone: far end unchanged, near end moved
    assert _close(after.geom.a, Pt(45.0, -95.0))
    assert abs(after.geom.b.y - 49.271736) < 1e-5


def test_annotate_resolve_undo_restored_members_give_same_run_and_t():
    arrow = Arrow("m1", "line", anchor=0.4)
    toward = Pt(5.0, -5.0)
    before = resolve_arrow(RUN, arrow)
    res = place_corner(RUN, "promoted-m2", "e2", Side(+1), 1.5875, set(), [], side_flip=+1)
    assert res.ok
    m = Model(ModelState(primitives=list(RUN), next_seq=1))
    snap = m.snapshot()
    m.apply_corner(res)
    mid = resolve_arrow(m.state.primitives, arrow)
    assert mid.ok and mid.geom.eid == "promoted-m2" and mid.geom.members == ("m2", "m1")
    m.restore(snap)
    after = resolve_arrow(m.state.primitives, arrow)
    assert after.ok
    assert after.geom == before.geom  # same full run (same canonical ends)
    assert _close(anchor_point(after, arrow.anchor, toward), anchor_point(before, arrow.anchor, toward))


def test_annotate_resolve_unpromoted_multisegment_run_gives_full_run():
    rt = resolve_arrow(RUN, Arrow("m1", "line"))
    assert rt.ok
    assert _close(rt.geom.a, Pt(0.0, -10.0)) and _close(rt.geom.b, Pt(0.0, 0.0))  # canonical: y increasing
    assert set(rt.geom.members) == {"m1", "m2"}
    # clicking the other member resolves the same run
    assert resolve_arrow(RUN, Arrow("m2", "line")).geom == rt.geom


def test_annotate_resolve_stored_promoted_eid_strip_and_retry():
    # composite registered as promoted-m0 with members m0, m1 (m1 merged under it)
    comp = Seg("promoted-m0", Pt(0, 0), Pt(0, 10), members=("m0", "m1"))
    prims = [comp, Circ("C", Pt(50, 50), 1.0)]
    direct = resolve_arrow(prims, Arrow("promoted-m0", "line"))
    assert direct.ok and direct.geom.eid == "promoted-m0"
    # "promoted-m1": direct fails, members fails, strip -> "m1" found via members
    via_members = resolve_arrow(prims, Arrow("promoted-m1", "line"))
    assert via_members.ok and via_members.geom.eid == "promoted-m0"
    # strip -> direct plain eid
    plain = [Seg("B8", Pt(0, 0), Pt(0, 5))]
    via_direct = resolve_arrow(plain, Arrow("promoted-B8", "line"))
    assert via_direct.ok and via_direct.geom.members == ("B8",)
    # only ONE promoted- is stripped
    assert not resolve_arrow(plain, Arrow("promoted-promoted-B8", "line")).ok


def test_annotate_resolve_kind_mismatch_and_missing_are_orphans():
    prims = [Circ("C1", Pt(0, 0), 1.0), Seg("L1", Pt(0, 0), Pt(1, 1)), PassThrough("PT", "SPLINE")]
    for arrow in (
        Arrow("C1", "line"),
        Arrow("L1", "circle"),
        Arrow("L1", "arc"),
        Arrow("PT", "line"),
        Arrow("nope", "circle"),
        Arrow("promoted-nope", "line"),
        Arrow("C1", "bogus-kind"),
    ):
        rt = resolve_arrow(prims, arrow)
        assert not rt.ok and rt.geom is None, arrow
        assert rt.kind == arrow.target_kind


def test_annotate_resolve_is_read_only():
    prims = copy.deepcopy(RUN)
    before = copy.deepcopy(prims)
    resolve_arrow(prims, Arrow("m1", "line"))
    assert prims == before


# ------------------------------------------------------------------ gate 2

P = Pt(10.0, 0.0)
EPS = 0.05


def _stack():
    """Circle rim, arc, line and point ALL within EPS of P."""
    return [
        Circ("C", Pt(0.0, 0.0), 10.0),
        Arc("A", Pt(20.0, 0.0), 10.0, 90.0, 270.0),
        Seg("L", Pt(10.0, -5.0), Pt(10.0, 5.0)),
        PointEnt("PT", Pt(10.0, 0.0)),
    ]


def test_annotate_target_at_tier1_priority_circle_arc_line_point():
    prims = _stack()
    got = target_at(prims, P, EPS)
    assert got == Arrow("C", "circle")
    prims = [e for e in prims if e.eid != "C"]
    assert target_at(prims, P, EPS) == Arrow("A", "arc")
    prims = [e for e in prims if e.eid != "A"]
    assert target_at(prims, P, EPS) == Arrow("L", "line")
    prims = [e for e in prims if e.eid != "L"]
    assert target_at(prims, P, EPS) == Arrow("PT", "point")


def test_annotate_target_at_tier1_ties_by_distance_then_first_wins():
    near = Circ("near", Pt(0, 0), 10.0)
    far = Circ("far", Pt(0, 0), 10.03)
    assert target_at([far, near], P, EPS).target_eid == "near"
    twin_a = Circ("a", Pt(0, 0), 10.0)
    twin_b = Circ("b", Pt(0, 0), 10.0)
    assert target_at([twin_a, twin_b], P, EPS).target_eid == "a"
    assert target_at([twin_b, twin_a], P, EPS).target_eid == "b"


def test_annotate_target_at_arc_only_hits_within_span():
    arc = Arc("A", Pt(0, 0), 10.0, 0.0, 90.0)
    assert target_at([arc], Pt(10.0, 0.0), EPS) == Arrow("A", "arc")
    assert target_at([arc], Pt(-10.0, 0.0), EPS) is None  # on the circle, off the span
    wrap = Arc("W", Pt(0, 0), 10.0, 300.0, 60.0)  # end < start
    assert target_at([wrap], Pt(10.0, 0.0), EPS) == Arrow("W", "arc")
    assert target_at([wrap], Pt(-10.0, 0.0), EPS) is None


def test_annotate_target_at_tier2_interior_and_smallest_containing_circle():
    big = Circ("big", Pt(0, 0), 20.0)
    small = Circ("small", Pt(0, 0), 8.0)
    assert target_at([big], Pt(0, 0), EPS) == Arrow("big", "circle")
    assert target_at([big, small], Pt(1.0, 1.0), EPS) == Arrow("small", "circle")
    assert target_at([small, big], Pt(1.0, 1.0), EPS) == Arrow("small", "circle")
    # outside the small one but inside the big one
    assert target_at([big, small], Pt(14.0, 0.0), EPS) == Arrow("big", "circle")
    # on the small rim: tier 1 wins over a containing big circle
    assert target_at([big, small], Pt(8.0, 0.0), EPS) == Arrow("small", "circle")


def test_annotate_target_at_line_inside_big_circle_is_pickable_by_direct_hit():
    big = Circ("big", Pt(0, 0), 50.0)
    line = Seg("L", Pt(-5.0, 0.0), Pt(5.0, 0.0))
    assert target_at([big, line], Pt(0.0, 0.01), EPS) == Arrow("L", "line")
    assert target_at([big, line], Pt(0.0, 3.0), EPS) == Arrow("big", "circle")  # tier 2 fallback


def test_annotate_target_at_exclude_eids():
    big = Circ("big", Pt(0, 0), 20.0)
    small = Circ("small", Pt(0, 0), 8.0)
    arc = Arc("db-arc", Pt(0, 0), 8.0, 0.0, 180.0)
    assert target_at([big, small], Pt(1, 1), EPS, exclude_eids={"small"}) == Arrow("big", "circle")
    assert target_at([big, small], Pt(1, 1), EPS, exclude_eids={"small", "big"}) is None
    assert target_at([arc], Pt(8.0, 0.0), EPS, exclude_eids=frozenset({"db-arc"})) is None
    assert target_at([arc], Pt(8.0, 0.0), EPS) == Arrow("db-arc", "arc")


def test_annotate_target_at_stores_raw_members0_or_eid_no_promotion():
    composite = Seg("promoted-m2", Pt(0, 0), Pt(0, -10), members=("m2", "m1"))
    plain = Seg("n7", Pt(5, 0), Pt(5, 10))
    assert target_at([composite, plain], Pt(0.0, -4.0), EPS) == Arrow("m2", "line")
    assert target_at([composite, plain], Pt(5.0, 4.0), EPS) == Arrow("n7", "line")
    # a plain member of an unpromoted run stores itself (no chain walk at click)
    prims = [Seg("m1", Pt(0, 0), Pt(0, -5)), Seg("m2", Pt(0, -5), Pt(0, -10))]
    assert target_at(prims, Pt(0.0, -8.0), EPS) == Arrow("m2", "line")


def test_annotate_target_at_miss_returns_none_and_ignores_text_passthrough():
    prims = [Circ("C", Pt(0, 0), 5.0), PassThrough("PT", "SPLINE")]
    assert target_at(prims, Pt(100.0, 100.0), EPS) is None
    assert target_at([], Pt(0, 0), EPS) is None


def test_annotate_matching_circle_eids_tolerance_excludes_orphan():
    prims = [
        Circ("a", Pt(0, 0), 3.175),
        Circ("b", Pt(10, 0), 3.175),
        Circ("c", Pt(20, 0), 3.1752),  # diameter differs by 4e-4 (< eps 1e-3)
        Circ("d", Pt(30, 0), 4.0),
        Seg("L", Pt(0, 0), Pt(1, 1)),
        Circ("e", Pt(40, 0), 3.176),  # diameter differs by 2e-3 (> eps)
    ]
    assert matching_circle_eids(prims, "a") == ["a", "b", "c"]
    assert matching_circle_eids(prims, "d") == ["d"]
    # excludes honoured
    assert matching_circle_eids(prims, "a", exclude_eids={"b"}) == ["a", "c"]
    # tolerance is a parameter (diameter delta test: abs(2r - 2r'))
    assert matching_circle_eids(prims, "a", eps=5e-3) == ["a", "b", "c", "e"]
    assert matching_circle_eids(prims, "a", eps=0.0) == ["a", "b"]
    # orphan / non-circle reference -> []
    assert matching_circle_eids(prims, "missing") == []
    assert matching_circle_eids(prims, "L") == []
