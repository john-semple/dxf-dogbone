"""Drift guard: ``canonical_run_ends`` mirrors the canonical-direction rule
embedded in ``geometry/runs.py::chain_run`` (geometry/ is frozen for A1, so the
rule is duplicated in ``annotate/resolve.py``).

If chain_run's rule ever changes, these tests fail and the mirror must follow.
chain_run's a/b follow the CLICKED member's direction; its member ORDER
follows the canonical direction. For every unambiguous run we check:
  * canonical_run_ends(run.a, run.b) is identical whichever member is clicked
    and whichever way the members are drawn;
  * that canonical start/end agree with chain_run's canonical member order
    (members[0] touches the canonical start, members[-1] the canonical end).
Exact-45-degree ties are only pinned for canonical_run_ends itself: chain_run
keys the tie on the clicked direction (documented residual, see
tests/test_geometry_runs_extent_direction.py) so its member order is
click-dependent there while canonical_run_ends stays click-independent.
"""
import math

import pytest

from annotate.resolve import canonical_run_ends
from geometry.entities import Pt, Seg
from geometry.runs import chain_run

TOL = 1e-6


def _chain(points, *, reverse_members=False, prefix="s"):
    """Collinear run through ``points`` as separate Segs."""
    segs = []
    for i in range(len(points) - 1):
        a, b = Pt(*points[i]), Pt(*points[i + 1])
        if reverse_members:
            a, b = b, a
        segs.append(Seg(f"{prefix}{i}", a, b))
    return segs


def _touches(seg, p):
    return min(math.hypot(seg.a.x - p.x, seg.a.y - p.y), math.hypot(seg.b.x - p.x, seg.b.y - p.y)) <= TOL


def _line_points(origin, direction, n=4, step=5.0):
    ux, uy = direction
    n_ = math.hypot(ux, uy)
    return [(origin[0] + ux / n_ * step * i, origin[1] + uy / n_ * step * i) for i in range(n)]


UNAMBIGUOUS = {
    "horizontal_right": ((0.0, 0.0), (1.0, 0.0)),
    "horizontal_left": ((20.0, 3.0), (-1.0, 0.0)),
    "vertical_up": ((1.0, -4.0), (0.0, 1.0)),
    "vertical_down": ((1.0, 40.0), (0.0, -1.0)),
    "shallow_up": ((0.0, 0.0), (1.0, 0.3)),
    "shallow_down": ((0.0, 9.0), (1.0, -0.3)),
    "steep_right": ((0.0, 0.0), (0.3, 1.0)),
    "steep_left": ((5.0, 0.0), (-0.3, 1.0)),
    "steep_down_left": ((5.0, 30.0), (-0.3, -1.0)),
}


@pytest.mark.parametrize("name", sorted(UNAMBIGUOUS))
@pytest.mark.parametrize("reverse_members", [False, True])
def test_annotate_canonical_ends_consistent_with_chain_run(name, reverse_members):
    origin, direction = UNAMBIGUOUS[name]
    segs = _chain(_line_points(origin, direction), reverse_members=reverse_members)
    ends = []
    for clicked in segs:
        run, _entities = chain_run(segs, clicked)
        a, b = canonical_run_ends(run.a, run.b)
        ends.append((a, b))
        by_eid = {s.eid: s for s in segs}
        first, last = by_eid[run.members[0]], by_eid[run.members[-1]]
        assert _touches(first, a), (name, clicked.eid, "members[0] not at canonical start")
        assert _touches(last, b), (name, clicked.eid, "members[-1] not at canonical end")
        assert len(run.members) == len(segs)
    for a, b in ends[1:]:
        assert abs(a.x - ends[0][0].x) <= TOL and abs(a.y - ends[0][0].y) <= TOL, name
        assert abs(b.x - ends[0][1].x) <= TOL and abs(b.y - ends[0][1].y) <= TOL, name


def test_annotate_canonical_ends_click_independent_at_45_degrees():
    for pts in ([(0.0, 0.0), (5.0, 5.0), (10.0, 10.0)], [(0.0, 10.0), (5.0, 5.0), (10.0, 0.0)]):
        for reverse in (False, True):
            segs = _chain(pts, reverse_members=reverse)
            seen = []
            for clicked in segs:
                run, _ = chain_run(segs, clicked)
                seen.append(canonical_run_ends(run.a, run.b))
            assert all(
                abs(p.x - seen[0][i].x) <= TOL and abs(p.y - seen[0][i].y) <= TOL
                for s in seen
                for i, p in enumerate(s)
            ), (pts, reverse)
            a, b = seen[0]
            assert a.x < b.x  # tie rule: x increasing


def test_annotate_canonical_ends_45_degree_one_ulp_golden_through_chain_run():
    base = [(0.0, 0.0), (1.0, 1.0)]
    nudged = [(0.0, 0.0), (1.0, math.nextafter(1.0, 2.0))]
    ra, _ = chain_run(_chain(base), _chain(base)[0])
    rb, _ = chain_run(_chain(nudged), _chain(nudged)[0])
    ca = canonical_run_ends(ra.a, ra.b)
    cb = canonical_run_ends(rb.a, rb.b)
    for c in (ca, cb):
        assert abs(c[0].x) <= TOL and abs(c[0].y) <= TOL  # same start: (0, 0)
        assert abs(c[1].x - 1.0) <= TOL and abs(c[1].y - 1.0) <= TOL  # same end: (1, 1)


def test_annotate_canonical_ends_alternating_micro_drift_matches_chain_run():
    # the M2.2 mathematician's case: near-vertical run with opposite micro-drift
    segs = [Seg("m1", Pt(0.0, 0.0), Pt(5e-6, 5.0)), Seg("m2", Pt(5e-6, 5.0), Pt(0.0, 10.0))]
    ends = []
    for clicked in segs:
        run, _ = chain_run(segs, clicked)
        a, b = canonical_run_ends(run.a, run.b)
        ends.append((a, b))
        assert run.members == ("m1", "m2")  # chain_run: bottom-first whichever is clicked
        assert a.y < b.y
    assert abs(ends[0][0].y - ends[1][0].y) <= TOL and abs(ends[0][1].y - ends[1][1].y) <= TOL
