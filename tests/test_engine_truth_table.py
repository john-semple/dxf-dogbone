"""SPEC §11.5 stray/deletion truth table rows (M2; ADR-009/012/013).

Synthetic 90 deg corner: e1 vertical, e2 horizontal, Side(+1)/flip+1 places
the circle at (1.122532, -1.122532), R = 1.5875 (window = 12.7 mm).
"""
import math

from geometry import geomops as go
from geometry.entities import Arc, Circ, Dogbone, PointEnt, Pt, Seg, Side, TextEnt
from model.model import Model
from model.state import ModelState
from rules.engine import (
    CASCADE_LONG_KEEP,
    DELETE_MAX_MM,
    _cascade,
    arc_crosses_circle,
    fold_circle_intersections,
    place_corner,
)
from geometry.tolerances import EPS_COINCIDE

C_CENTER = Pt(1.122532, -1.122532)
R = 1.5875


def base_prims(extra):
    prims = [
        Seg("e1", Pt(0.0, 0.0), Pt(0.0, -10.0)),
        Seg("e2", Pt(0.0, 0.0), Pt(10.0, 0.0)),
    ]
    prims.extend(extra)
    return prims


def place(prims, **kw):
    return place_corner(
        prims, "e1", "e2", Side(+1), R, kw.pop("folds", set()), kw.pop("dbs", []),
        side_flip=+1, **kw,
    )


def test_engine_truth_table_line_endpoint_in_and_on_circle():
    # At or under DELETE_MAX_MM the whole line is still deleted, including
    # an end that merely lies on the circle (§11.5 row 2, ADR-030).
    epin = Seg("epin", Pt(1.622532, -1.122532), Pt(3.622532, -1.122532))  # len 2
    onc = Seg("oncirc", Pt(1.122532, 0.464968), Pt(1.122532, 1.464968))  # len 1, on circle
    assert go.dist(epin.a, epin.b) <= DELETE_MAX_MM
    assert go.dist(onc.a, onc.b) <= DELETE_MAX_MM
    res = place(base_prims([epin, onc]))
    assert res.ok
    assert "epin" in res.deletions and "oncirc" in res.deletions
    assert not any(f.eid in ("epin", "oncirc") for f in res.flags)


def test_engine_truth_table_long_line_one_end_in_trims_to_circle():
    # Longer than the cap, one end inside: trim that end, keep the rest.
    far = Pt(1.622532 + DELETE_MAX_MM + 0.5, -1.122532)
    long = Seg("long", Pt(1.622532, -1.122532), far)
    assert go.dist(long.a, long.b) > DELETE_MAX_MM
    # Exactly the cap still deletes.
    capped = Seg("capped", Pt(1.622532, -2.122532), Pt(1.622532 + DELETE_MAX_MM, -2.122532))
    assert abs(go.dist(capped.a, capped.b) - DELETE_MAX_MM) < 1e-9
    # Both ends inside, and longer than the cap: the whole segment is in the cut.
    both = Seg("both", Pt(1.122532 - 1.55, -1.122532), Pt(1.122532 + 1.55, -1.122532))
    assert go.dist(both.a, both.b) > DELETE_MAX_MM
    res = place(base_prims([long, capped, both]))
    assert res.ok
    assert "long" not in res.deletions
    assert "capped" in res.deletions and "both" in res.deletions
    assert not any(f.eid == "long" for f in res.flags)
    assert len(res.trims) == 1
    trim = res.trims[0]
    assert trim.eid == "long" and trim.old == (long.a, long.b)
    assert trim.new[1] == far
    assert abs(go.dist(trim.new[0], C_CENTER) - R) < 1e-6
    assert go.dist(trim.new[0], long.a) > 1e-3


def test_engine_truth_table_long_line_on_circle_left_unchanged():
    # End already on the circle, body running away: nothing to cut.
    onc = Seg("oncirc", Pt(1.122532, 0.464968), Pt(6.0, 0.464968))
    assert go.dist(onc.a, onc.b) > DELETE_MAX_MM
    res = place(base_prims([onc]))
    assert res.ok
    assert "oncirc" not in res.deletions
    assert not any(t.eid == "oncirc" for t in res.trims)
    assert not any(f.eid == "oncirc" for f in res.flags)


def test_engine_truth_table_long_line_touching_edge_is_not_cascade_deleted():
    # The inside end lies on the vertical edge, inside the portion that
    # rebuild cuts away. Cascade must not delete the line after the trim.
    long = Seg("long", Pt(0.0, -0.5), Pt(10.0, -0.5))
    res = place(base_prims([long]))
    assert res.ok
    assert "long" not in res.deletions
    assert not any(f.eid == "long" for f in res.flags)
    assert len(res.trims) == 1 and res.trims[0].eid == "long"
    assert res.trims[0].new[1] == long.b
    assert abs(go.dist(res.trims[0].new[0], C_CENTER) - R) < 1e-6


def test_engine_truth_table_long_line_trim_applies():
    far = Pt(1.622532 + DELETE_MAX_MM + 0.5, -1.122532)
    long = Seg("long", Pt(1.622532, -1.122532), far)
    prims = base_prims([long])
    res = place(prims)
    model = Model(ModelState(primitives=list(prims)))
    model.apply_corner(res)
    got = next(e for e in model.state.primitives if isinstance(e, Seg) and e.eid == "long")
    assert got.b == far
    assert abs(go.dist(got.a, C_CENTER) - R) < 1e-6


def test_engine_truth_table_tangent_stray_no_op():
    tangent = Seg("tangent", Pt(-4.0, 0.464968), Pt(6.0, 0.464968))  # touches at top
    res = place(base_prims([tangent]))
    assert res.ok
    assert "tangent" not in res.deletions
    assert not any(f.eid == "tangent" for f in res.flags)


def test_engine_truth_table_chord_crosser_flagged_pending_delete_keep():
    chord = Seg("chord", Pt(-4.0, -1.122532), Pt(6.0, -1.122532))  # through center
    # pending: flag only
    res = place(base_prims([chord]))
    assert res.ok and "chord" not in res.deletions
    fl = {f.eid: f for f in res.flags}["chord"]
    assert fl.reason == "CHORD_CROSSER" and fl.options == frozenset({"delete", "keep"})
    assert fl.decision is None
    # scripted delete
    res2 = place(base_prims([chord]), flag_decisions={"chord": "delete"})
    assert "chord" in res2.deletions
    assert {f.eid: f for f in res2.flags}["chord"].decision == "delete"
    # scripted keep: survives, decision recorded
    res3 = place(base_prims([chord]), flag_decisions={"chord": "keep"})
    assert "chord" not in res3.deletions
    assert {f.eid: f for f in res3.flags}["chord"].decision == "keep"


def test_engine_truth_table_point_delete_only_when_inside():
    pin = PointEnt("pin", Pt(1.0, -1.0))       # dist 0.173 < R
    pout = PointEnt("pout", Pt(5.0, -5.0))     # in window, outside circle
    res = place(base_prims([pin, pout]))
    assert res.ok
    assert "pin" in res.deletions and "pout" not in res.deletions
    assert not any(f.eid in ("pin", "pout") for f in res.flags)


def test_engine_truth_table_arc_endpoint_in_delete_flagged():
    aep = Arc("aep", Pt(2.0, -1.122532), 0.8, 90.0, 270.0)  # endpoints dist 1.186 < R
    res = place(base_prims([aep]))
    assert res.ok
    assert "aep" in res.deletions
    fl = {f.eid: f for f in res.flags}["aep"]
    assert fl.reason == "ARC_ENDPOINT_IN"
    assert fl.options == frozenset({"delete", "keep"})
    assert fl.decision is None
    # scripted keep overrides the table's delete
    res2 = place(base_prims([aep]), flag_decisions={"aep": "keep"})
    assert "aep" not in res2.deletions
    assert {f.eid: f for f in res2.flags}["aep"].decision == "keep"


def test_engine_truth_table_arc_chord_crosser_trim_option():
    # arc dips into the disk near 180 deg; both endpoints outside
    achord = Arc("achord", Pt(2.9, -1.1225), 1.4, 115.0, 245.0)
    res = place(base_prims([achord]))
    assert res.ok and "achord" not in res.deletions
    fl = {f.eid: f for f in res.flags}["achord"]
    assert fl.reason == "CHORD_CROSSER"
    assert fl.options == frozenset({"delete", "keep", "trim"})  # ADR-013
    # scripted trim -> Trim to the kept-side sub-arc (midpoint farther from apex)
    res2 = place(base_prims([achord]), flag_decisions={"achord": "trim"})
    assert len(res2.trims) == 1
    t = res2.trims[0]
    assert t.eid == "achord"
    assert t.old == (115.0, 245.0)
    assert abs(t.new[0] - 238.48) < 0.05 and abs(t.new[1] - 245.0) < 1e-9
    assert "achord" not in res2.deletions
    # scripted delete
    res3 = place(base_prims([achord]), flag_decisions={"achord": "delete"})
    assert "achord" in res3.deletions


def test_engine_truth_table_intersecting_circle_and_mtext_flagged():
    """ISSUE-026: CIRCLE flagged only when it overlaps the relief disk;
    MTEXT still window-flagged. Intersecting hole at (2,-2) r=0.5."""
    hole = Circ("hole", Pt(2.0, -2.0), 0.5)
    note = TextEnt("mtext", Pt(3.0, -3.0), "NOTES")
    res = place(base_prims([hole, note]))
    assert res.ok
    fl = {f.eid: f for f in res.flags}
    assert fl["hole"].reason == "CIRCLE_IN_WINDOW"
    assert fl["hole"].options == frozenset({"delete", "keep"})
    assert fl["mtext"].reason == "MTEXT_IN_WINDOW"
    assert "hole" not in res.deletions and "mtext" not in res.deletions
    # scripted delete honored for both
    res2 = place(base_prims([hole, note]), flag_decisions={"hole": "delete", "mtext": "delete"})
    assert "hole" in res2.deletions and "mtext" in res2.deletions


def test_engine_truth_table_nearby_circle_not_flagged():
    """ISSUE-026: mounting hole inside the 4× window but clear of the
    relief disk must not raise CIRCLE_IN_WINDOW (J5 false-positive class)."""
    # Window = 12.7; rim-to-apex ~5–6 still in window. Gap to relief disk > 0.
    near = Circ("near", Pt(8.0, -8.0), 1.0)
    assert go.dist(near.center, C_CENTER) - R - near.r > 1.0
    # rim distance from apex (0,0): |c| - r ≈ 10.3 < 12.7 → would have been
    # window-flagged under the old rule
    apex = Pt(0.0, 0.0)
    assert abs(go.dist(near.center, apex) - near.r) < 12.7
    res = place(base_prims([near]))
    assert res.ok
    assert not any(f.eid == "near" for f in res.flags)
    assert "near" not in res.deletions
    # sticky delete is inert when the circle is not flagged
    res2 = place(base_prims([near]), flag_decisions={"near": "delete"})
    assert "near" not in res2.deletions


def test_engine_truth_table_tangent_circle_not_flagged():
    """Pure tangency is not beyond-tangency overlap — do not flag."""
    # Place hole center so dist(C_CENTER, hole) == R + hole.r exactly
    hole_r = 0.5
    # direction from C_CENTER toward (+1,0)
    d = R + hole_r
    hole = Circ("tan", Pt(C_CENTER.x + d, C_CENTER.y), hole_r)
    assert abs(go.dist(hole.center, C_CENTER) - (R + hole_r)) < 1e-9
    res = place(base_prims([hole]))
    assert res.ok
    assert not any(f.eid == "tan" for f in res.flags)


def test_engine_truth_table_protected_fold_exempt_and_fold_stub():
    fold = Seg("fold", Pt(-5.0, -1.122532), Pt(5.0, -1.122532))  # crosses the circle
    res = place(base_prims([fold]), folds={"fold"})
    assert res.ok
    assert "fold" not in res.deletions
    assert not any(f.eid == "fold" for f in res.flags)
    fold_trims = [t for t in res.trims if t.eid == "fold"]
    assert len(fold_trims) == 1
    moved = [
        new for new, old in zip(fold_trims[0].new, fold_trims[0].old) if new != old
    ]
    assert moved
    for end in moved:
        assert abs(go.dist(end, C_CENTER) - R) < 1e-4
    # §2 fold stub: intersection points computed for preview only
    xs = fold_circle_intersections(base_prims([fold]), {"fold"}, C_CENTER, R)
    assert len(xs["fold"]) == 2
    got = sorted(p.x for p in xs["fold"])
    assert abs(got[0] - (-0.464968)) < 1e-4 and abs(got[1] - 2.710032) < 1e-4


def test_engine_truth_table_protected_arc_crossing_refuses():
    # overlap fires first for real dogbones; a crafted record with a far
    # center but a crossing placed-arc exercises the §11.5 protected row.
    arc = Arc("pax", Pt(2.5, -1.1225), 1.0, 0.0, 360.0)
    db = Dogbone(
        db_id="db-EXIST",
        apex=Pt(50.0, -50.0),
        center=Pt(50.0, -50.0),
        r=R,
        side=Side(1),
        edge1_eid="far1",
        edge2_eid="far2",
        arc=arc,
    )
    res = place(base_prims([]), dbs=[db])
    assert not res.ok
    assert res.refusals == [
        "PROTECTED_ARC: placed arc pax crosses the dogbone circle"
    ]


def test_engine_arc_crosses_circle_helper():
    crossing = Arc("a", Pt(2.5, -1.1225), 1.0, 0.0, 360.0)
    assert arc_crosses_circle(crossing, C_CENTER, R, 1e-3)
    # tangent circle: single touch does not count
    tangent = Arc("t", Pt(3.710032, -1.122532), 1.0, 0.0, 360.0)  # d == r1 + r2
    assert not arc_crosses_circle(tangent, C_CENTER, R, 1e-3)
    # concentric: no crossing points
    conc = Arc("c", C_CENTER, 2.0, 0.0, 360.0)
    assert not arc_crosses_circle(conc, C_CENTER, R, 1e-3)


# --- ADR-042: long T-junction on rebuild overshoot (servo-class) ---


def _overshoot_prims(bend: Seg, stub: Seg | None = None):
    """Horizontal e2 overshoots +x past apex; Side(-1)/flip+1 → center in Q2.

    Bend tip on the overshoot outside the disk (dist≈1.630 > R); body away
    from the disk so the truth table does not raise CHORD_CROSSER.
    """
    prims = [
        Seg("e1", Pt(0.0, 0.0), Pt(0.0, 10.0)),
        Seg("e2", Pt(-10.0, 0.0), Pt(1.065, 0.0)),
        bend,
    ]
    if stub is not None:
        prims.append(stub)
    return prims


def _place_overshoot(prims, **kw):
    return place_corner(
        prims, "e1", "e2", Side(-1), R, kw.pop("folds", set()), kw.pop("dbs", []),
        side_flip=+1, **kw,
    )


def test_engine_truth_table_long_tjunction_outside_disk_cascade_keeps():
    # Servo pin: tip on cut-back overshoot, outside disk; short stub forces
    # a second cascade pass so the keep-warning must stay single.
    bend = Seg("bend", Pt(0.06, 0.0), Pt(0.06, -20.0))
    stub = Seg("stub", Pt(0.5, 0.0), Pt(0.5, -2.0))
    assert go.dist(bend.a, bend.b) > DELETE_MAX_MM
    assert go.dist(stub.a, stub.b) <= DELETE_MAX_MM
    res = _place_overshoot(_overshoot_prims(bend, stub))
    assert res.ok
    assert "bend" not in res.deletions
    assert "stub" in res.deletions
    assert not any(f.eid == "bend" for f in res.flags)
    assert any(f.eid == "stub" and f.reason == "CASCADE_DANGLING" for f in res.flags)
    keep_warns = [w for w in res.warnings if w.startswith(CASCADE_LONG_KEEP)]
    assert len(keep_warns) == 1
    assert "bend" in keep_warns[0]
    assert not any(t.eid == "bend" for t in res.trims)
    tip_dist = go.dist(bend.a, res.dogbone.center)
    assert tip_dist > R
    assert not go.in_disk(bend.a, res.dogbone.center, R, EPS_COINCIDE)


def test_engine_truth_table_cascade_length_boundaries():
    short = Seg("short", Pt(0.06, 0.0), Pt(0.06, -2.9))
    longish = Seg("longish", Pt(0.06, 0.0), Pt(0.06, -3.1))
    assert go.dist(short.a, short.b) < DELETE_MAX_MM
    assert go.dist(longish.a, longish.b) > DELETE_MAX_MM
    res_s = _place_overshoot(_overshoot_prims(short))
    assert res_s.ok and "short" in res_s.deletions
    assert any(f.eid == "short" and f.reason == "CASCADE_DANGLING" for f in res_s.flags)
    res_l = _place_overshoot(_overshoot_prims(longish))
    assert res_l.ok and "longish" not in res_l.deletions
    assert not any(f.eid == "longish" for f in res_l.flags)
    assert sum(1 for w in res_l.warnings if w.startswith(CASCADE_LONG_KEEP)) == 1


def test_engine_truth_table_cascade_long_sticky_delete_still_flags():
    bend = Seg("bend", Pt(0.06, 0.0), Pt(0.06, -20.0))
    res = _place_overshoot(
        _overshoot_prims(bend), flag_decisions={"bend": "delete"}
    )
    assert res.ok
    assert "bend" in res.deletions
    fl = next(f for f in res.flags if f.eid == "bend")
    assert fl.reason == "CASCADE_DANGLING" and fl.decision == "delete"
    assert not any(w.startswith(CASCADE_LONG_KEEP) for w in res.warnings)


def test_engine_truth_table_cascade_both_ends_on_removed_still_deletes():
    # Direct _cascade: both attachment points on the cut-back stub → still
    # tear-scrap behavior even when length > DELETE_MAX_MM (ADR-042 guard).
    bridge = Seg("bridge", Pt(1.0, 0.0), Pt(-2.2, 0.0))
    assert go.dist(bridge.a, bridge.b) > DELETE_MAX_MM
    deletions: list[str] = []
    flags: list = []
    warnings: list[str] = []
    removed = [(Pt(1.065, 0.0), Pt(-2.245, 0.0))]
    _cascade(
        [bridge],
        deletions,
        flags,
        warnings,
        removed,
        protected=set(),
        flag_decisions={},
        eps_coincide=EPS_COINCIDE,
        flagged=set(),
        trimmed=set(),
    )
    assert "bridge" in deletions
    assert any(f.eid == "bridge" and f.reason == "CASCADE_DANGLING" for f in flags)
    assert not any(w.startswith(CASCADE_LONG_KEEP) for w in warnings)


def test_engine_truth_table_cascade_long_keep_short_stub_still_transits():
    # Short stub shares the kept bend's tip vertex on the removed portion —
    # contact there does not count as a remaining neighbor; stub still goes.
    bend = Seg("bend", Pt(0.06, 0.0), Pt(0.06, -20.0))
    stub = Seg("stub", Pt(0.06, 0.0), Pt(0.06, -2.0))
    res = _place_overshoot(_overshoot_prims(bend, stub))
    assert res.ok
    assert "bend" not in res.deletions and "stub" in res.deletions
    assert any(f.eid == "stub" and f.reason == "CASCADE_DANGLING" for f in res.flags)


def test_engine_truth_table_cascade_long_keep_under_entry_widen():
    # Acute notch widens (ADR-032). Cascade has no capsule-specific branch;
    # a long T-junction that only butts the cut-back stub is still kept.
    from rules.engine import ENTRY_WIDENED
    from tests.test_rules_entry_widen_geometry import _acute_notch, _place_air

    prims, apex = _acute_notch(40.0)
    e1 = next(e for e in prims if isinstance(e, Seg) and e.eid == "e1")
    e2 = next(e for e in prims if isinstance(e, Seg) and e.eid == "e2")
    n = math.sqrt(1000.0)
    d1 = (30.0 / n, -10.0 / n)
    # Single Seg through apex with overshoot behind the apex (rebuild subject).
    e1_long = Seg(
        "e1",
        Pt(apex.x - 1.065 * d1[0], apex.y - 1.065 * d1[1]),
        e1.b,
    )
    tip = Pt(apex.x - 0.06 * d1[0], apex.y - 0.06 * d1[1])
    # Perpendicular to flank, away from air (+x bisector) → toward -x.
    far = Pt(tip.x - 20.0, tip.y)
    bend = Seg("bend", tip, far)
    assert go.dist(bend.a, bend.b) > DELETE_MAX_MM
    res = _place_air([e1_long, e2, bend])
    assert res.ok
    assert ENTRY_WIDENED in res.warnings
    assert "bend" not in res.deletions
    assert not any(
        f.eid == "bend" and f.reason == "CASCADE_DANGLING" and f.decision is None
        for f in res.flags
    )
