"""Manual edits — CONTRACTS §2 ``trim_to_closest`` / ``extend_to_target`` /
``complete_circle`` / ``bridge_collinear`` / ``fillet_two_lines`` /
``close_pocket`` (ADR-025, ADR-028, ADR-033, ADR-034, ADR-035, ADR-036,
ADR-044).

Headless pure engine (ADR-006): imports geometry ONLY — never tkinter,
never ezdxf. The UI picks entities, converts screen to world, and calls
in; the engine proposes an ``EditResult`` (trim / delete / insert).

Pinned refusal strings (toast carries them verbatim):
  "UNKNOWN_EDGE: <eid> is not resolvable in primitives"
  "NO_TARGET: no supporting-geometry intersection found"
  ADR-033/034/035/036/044 complete_circle / bridge / extend / fillet /
  pocket-closer — see constants below.

Semantics locked by the user's spec answers (2026-10-07):
  * moving endpoint = run-extent endpoint nearest the click;
  * closest = min world distance from the moving endpoint's PRE-move
    position over candidate target intersections; supporting geometry
    counts (LINE supporting line, ARC/CIRCLE supporting circle, POINT
    location) — the target need not reach;
  * whole promoted run is the subject; run's own members are never
    candidates; folds fully allowed both ways;
  * no attachment cascade (manual fix = explicit; neighbors untouched).
  * ADR-028: a click between intersections on both sides removes that
    collinear span (deletion, or one on-axis trim of a one-sided stub)
    instead of rotating onto a perpendicular foot.
"""
from __future__ import annotations

import math

from geometry import geomops as go
from geometry.adjacency import attachment_points, build_adjacency
from geometry.entities import (
    Arc,
    Circ,
    EditResult,
    Entity,
    PointEnt,
    Pt,
    Seg,
    TextEnt,
    Trim,
)
from geometry.runs import chain_run
from geometry.tolerances import EPS_COINCIDE, EPS_CONSTRUCTION

REFUSAL_UNKNOWN = "UNKNOWN_EDGE: {eid} is not resolvable in primitives"
REFUSAL_NO_TARGET = "NO_TARGET: no supporting-geometry intersection found"
REFUSAL_UNKNOWN_ARC = "UNKNOWN_ARC: {eid} is not an ARC in primitives"
REFUSAL_DOGBONE_ARC = "DOGBONE_ARC: {eid} is a placed dogbone relief (cannot complete)"
REFUSAL_DEGENERATE_ARC = "DEGENERATE_ARC: {eid} has non-positive radius"
REFUSAL_BRIDGE_SAME_RUN = "SAME_RUN: both picks resolve to the same collinear run"
REFUSAL_BRIDGE_NOT_COLLINEAR = "NOT_COLLINEAR: the two runs are not on the same supporting line"
REFUSAL_BRIDGE_OVERLAP = "OVERLAP: the two runs overlap or abut on the supporting line"
REFUSAL_BRIDGE_NO_GAP = "NO_GAP: facing ends already meet within eps"
# ADR-034 / ADR-035: extend ray finds no hit on the chosen target.
REFUSAL_NO_EXTEND = (
    "NO_TARGET: no intersection ahead with the selected geometry"
)
REFUSAL_BAD_TARGET = "BAD_TARGET: {eid} is not a LINE or ARC to extend to"
REFUSAL_SELF_TARGET = "SELF_TARGET: cannot extend a line to itself"
# ADR-036: line–line fillet (geometry only).
REFUSAL_FILLET_SAME_EDGE = "SAME_EDGE: both picks reference the same edge"
REFUSAL_FILLET_NOT_HOSTABLE = (
    "NOT_HOSTABLE: edge too short for fillet radius"
)
REFUSAL_FILLET_DEGENERATE_HINT = (
    "DEGENERATE_HINT: click too close to the corner apex"
)
# ADR-044: pocket closer (geometry only, add-only).
REFUSAL_POCKET_SAME_EDGE = "SAME_EDGE: both picks reference the same edge"
REFUSAL_POCKET_DEGENERATE_HINT = (
    "DEGENERATE_HINT: click too close to the run midpoint"
)
REFUSAL_POCKET_INTERSECT = (
    "INTERSECT: selected walls intersect or closer hits a wall"
)
REFUSAL_POCKET_TOO_NARROW = (
    "TOO_NARROW: gap too tight for bit-radius pocket closer"
)
REFUSAL_POCKET_STRIP = (
    "STRIP: walls do not form an open strip (crossing or collinear)"
)
REFUSAL_POCKET_TANGENT = (
    "TANGENT: no oriented common tangent (mixed ends or degenerate)"
)
PENDING_CIRCLE_EID = "pending-circle"
PENDING_BRIDGE_EID = "pending-bridge"
PENDING_FILLET_EID = "pending-fillet"
PENDING_POCKET_ARC_A = "pending-pocket-arc-a"
PENDING_POCKET_ARC_B = "pending-pocket-arc-b"
PENDING_POCKET_CONN = "pending-pocket-connector"
# ADR-028: pinned on a both-sides span deletion so the UI does not reuse
# the stray sentence. The foot path and the stray rule leave warnings empty.
SPAN_DELETE_WARNING = (
    "SPAN_DELETE: the collinear span up to the nearest intersection on each side"
)
_DOT_PARALLEL = 0.999


def _refused(reason: str) -> EditResult:
    return EditResult(ok=False, reason=reason, deletions=[], trims=[])


def _member_ids(s: Seg) -> set[str]:
    return set(s.members) if s.members else {s.eid}


def _resolve_run(
    primitives: list[Entity], eid: str, eps_coincide: float
) -> tuple[Seg, tuple[str, ...]] | None:
    """Resolve eid (plain member or promoted-* composite) to the promoted
    run + entity-level eids, the resolve_edge way (ADR-016(f) single walk;
    at most one prefix unroll)."""
    seed_eid = eid
    seed = None
    stripped = False
    while True:
        seed = next(
            (e for e in primitives if isinstance(e, Seg) and e.eid == seed_eid),
            None,
        )
        if seed is not None:
            break
        if not stripped and seed_eid.startswith("promoted-"):
            seed_eid = seed_eid[len("promoted-"):]
            stripped = True
        else:
            break
    if seed is None:
        return None
    chained = chain_run(primitives, seed, eps_coincide)
    if chained is None:
        return None
    run, ent_eids = chained
    members = run.members if run.members else (run.eid,)
    seed_member = seed.members[0] if seed.members else seed.eid
    if seed_member not in members and seed.eid not in members:
        return None
    return run, ent_eids


def _external_attachments(
    primitives: list[Entity],
    run: Seg,
    ent_eids: tuple[str, ...],
    eps_coincide: float,
) -> set[str]:
    """eids NOT part of the run that share an attachment point with any
    run endpoint (build_adjacency minus the run's own entities)."""
    adj = build_adjacency(primitives, eps_coincide)
    own = set(ent_eids) | _member_ids(run)
    own.add(run.eid)
    attached: set[str] = set()
    for eid in (*ent_eids, run.eid):
        attached |= adj.get(eid, frozenset())
    return attached - own


def _record_stop(stops: list[float], t: float, eps: float) -> None:
    for existing in stops:
        if abs(existing - t) <= eps:
            return
    stops.append(t)


def _on_segment(a: Pt, b: Pt, p: Pt, eps: float) -> bool:
    return go.point_seg_dist(p, a, b) <= eps


def _strict_interior(a: Pt, b: Pt, p: Pt, eps: float) -> bool:
    """True when ``p`` lies on segment a-b and is farther than ``eps`` from
    both endpoints. Endpoint hits are attachment stops, not interior crossings."""
    if not _on_segment(a, b, p, eps):
        return False
    return go.dist(p, a) > eps and go.dist(p, b) > eps


def _span_delete(ent_eids: tuple[str, ...], kill: set[str]) -> EditResult:
    return EditResult(
        ok=True,
        reason=None,
        deletions=[eid for eid in ent_eids if eid in kill],
        trims=[],
        warnings=[SPAN_DELETE_WARNING],
    )


def _end_on_entity(end: Pt, e: Entity, eps_coincide: float,
                   eps_construction: float) -> bool:
    """True when ``end`` lies on ``e``'s drawable geometry (not merely at
    an attachment endpoint). Covers mid-edge / mid-arc T-junctions that
    adjacency (endpoint-keyed) cannot see."""
    if isinstance(e, Seg):
        return _on_segment(e.a, e.b, end, eps_coincide)
    if isinstance(e, Circ):
        return abs(go.dist(end, e.center) - e.r) <= eps_coincide
    if isinstance(e, Arc):
        if abs(go.dist(end, e.center) - e.r) > eps_coincide:
            return False
        return go.span_contains(
            e.start_deg, e.end_deg,
            go.pt_angle_deg(e.center, end),
            eps_construction,
        )
    if isinstance(e, (PointEnt, TextEnt)):
        return go.dist(end, e.p) <= eps_coincide
    return False


def _span_between_intersections(
    primitives: list[Entity],
    p_world: Pt,
    run: Seg,
    ent_eids: tuple[str, ...],
    eps_construction: float,
    eps_coincide: float,
) -> EditResult | None:
    """ADR-028. The collinear piece is the chain run. Walk both ways from
    the click and stop at the first intersection on each side.

    An intersection is an external attachment at a piece endpoint, a piece
    endpoint that lands mid-edge / mid-arc on other geometry (T-junction
    after an extend), or a finite crossing through the piece interior.
    Collinear neighbors joined only by an endpoint gap stay in the piece.
    Returns None when either side is open — that click stays on the
    ADR-025 perpendicular-foot path.
    """
    rx = run.b.x - run.a.x
    ry = run.b.y - run.a.y
    run_len = math.hypot(rx, ry)
    if run_len <= eps_construction:
        return None
    ux, uy = rx / run_len, ry / run_len

    def proj(p: Pt) -> float:
        return (p.x - run.a.x) * ux + (p.y - run.a.y) * uy

    def point_at(t: float) -> Pt:
        return Pt(run.a.x + ux * t, run.a.y + uy * t)

    segs = {e.eid: e for e in primitives if isinstance(e, Seg)}
    members = [segs[eid] for eid in ent_eids if eid in segs]
    if not members:
        return None
    piece = set(ent_eids)

    stops: list[float] = []
    for member in members:
        for end in (member.a, member.b):
            for e in primitives:
                if e.eid in piece:
                    continue
                hit_end = False
                for ax, ay in attachment_points(e):
                    if math.hypot(end.x - ax, end.y - ay) <= eps_coincide:
                        hit_end = True
                        break
                if not hit_end and not _end_on_entity(
                        end, e, eps_coincide, eps_construction):
                    continue
                _record_stop(stops, proj(end), eps_coincide)
                break

    for e in primitives:
        if e.eid in piece:
            continue
        for member in members:
            if isinstance(e, Seg):
                hit = go.line_intersection(
                    member.a, member.b, e.a, e.b, eps_construction)
                if hit is None:
                    continue
                if _strict_interior(member.a, member.b, hit, eps_coincide) \
                        and _on_segment(e.a, e.b, hit, eps_coincide):
                    _record_stop(stops, proj(hit), eps_coincide)
            elif isinstance(e, (Arc, Circ)):
                for hit in go.line_circle_intersections(
                        member.a, member.b, e.center, e.r):
                    if not _strict_interior(
                            member.a, member.b, hit, eps_coincide):
                        continue
                    if isinstance(e, Arc) and not go.span_contains(
                            e.start_deg, e.end_deg,
                            go.pt_angle_deg(e.center, hit),
                            eps_construction):
                        continue
                    _record_stop(stops, proj(hit), eps_coincide)
            elif isinstance(e, (PointEnt, TextEnt)):
                p = e.p
                if _strict_interior(member.a, member.b, p, eps_coincide):
                    _record_stop(stops, proj(p), eps_coincide)

    t_click = proj(p_world)
    left = [t for t in stops if t < t_click - eps_coincide]
    right = [t for t in stops if t > t_click + eps_coincide]
    if not left or not right:
        return None
    t_lo, t_hi = max(left), min(right)

    overlap: list[Seg] = []
    past_lo: list[Seg] = []
    past_hi: list[Seg] = []
    inside: list[Seg] = []
    for member in members:
        s0, s1 = sorted((proj(member.a), proj(member.b)))
        if not (s1 > t_lo + eps_coincide and s0 < t_hi - eps_coincide):
            continue
        overlap.append(member)
        lo_past = s0 < t_lo - eps_coincide
        hi_past = s1 > t_hi + eps_coincide
        if lo_past and hi_past:
            past_lo.append(member)
            past_hi.append(member)
        elif lo_past:
            past_lo.append(member)
        elif hi_past:
            past_hi.append(member)
        else:
            inside.append(member)

    past_both = [m for m in past_lo if m in past_hi]
    if past_both or (past_lo and past_hi):
        # A window through one segment cannot be cut with one Trim.
        # Delete each such segment whole. Members that merely begin at an
        # intersection and run outward are not in ``overlap``.
        if past_both:
            kill = {m.eid for m in past_both} | {m.eid for m in inside}
        else:
            kill = {m.eid for m in overlap}
        if not kill:
            return None
        return _span_delete(ent_eids, kill)

    if past_lo or past_hi:
        # Surviving stub is on one side only. One on-axis Trim; apply_edit
        # shortens the straddler and drops members wholly in the removed span.
        if past_hi:
            new_a, new_b = point_at(t_hi), run.b
        else:
            new_a, new_b = run.a, point_at(t_lo)
        return EditResult(
            ok=True,
            reason=None,
            deletions=[],
            trims=[Trim(eid=run.eid, old=(run.a, run.b), new=(new_a, new_b))],
        )

    if not inside:
        return None
    return _span_delete(ent_eids, {m.eid for m in inside})


def _closest_on_line(run: Seg, target: Seg) -> Pt | None:
    """Deprecated helper kept out of the pipeline (unused); see the inline
    candidate loop. Left as documentation of the perpendicular-foot rule."""
    raise NotImplementedError


def trim_to_closest(
    primitives: list[Entity],
    p_world: Pt,
    eid: str,
    eps_construction: float = EPS_CONSTRUCTION,
    eps_coincide: float = EPS_COINCIDE,
) -> EditResult:
    """CONTRACTS §2 / ADR-025: propose the manual trim/extend/stray-delete
    for the run under ``eid`` given the click ``p_world``."""
    resolved = _resolve_run(primitives, eid, eps_coincide)
    if resolved is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid))
    run, ent_eids = resolved

    # -- stray rule: zero EXTERNAL attachments => delete the whole run --
    if not _external_attachments(primitives, run, ent_eids, eps_coincide):
        return EditResult(
            ok=True,
            reason=None,
            deletions=list(ent_eids) or [run.eid],
            trims=[],
        )

    # ADR-028: both sides of the click closed by an intersection. Otherwise
    # fall through to the perpendicular-foot path below.
    spanned = _span_between_intersections(
        primitives, p_world, run, ent_eids, eps_construction, eps_coincide)
    if spanned is not None:
        return spanned

    # -- which extent endpoint moves: the one nearest the click --
    d_a = go.dist(p_world, run.a)
    d_b = go.dist(p_world, run.b)
    moving_end = "a" if d_a <= d_b else "b"
    moving_pt = run.a if moving_end == "a" else run.b
    other_pt = run.b if moving_end == "a" else run.a

    # run direction along the moving->other axis (for the flip guard)
    rx = other_pt.x - moving_pt.x
    ry = other_pt.y - moving_pt.y
    run_len = math.hypot(rx, ry)
    if run_len <= eps_construction:
        return _refused(REFUSAL_NO_TARGET)  # degenerate run: nothing to trim
    ux, uy = rx / run_len, ry / run_len

    def _valid(cand: Pt) -> bool:
        """A candidate must project onto the moving->other axis BELOW the
        far endpoint (proj < run_len): snapping the moving endpoint PAST
        the other endpoint would collapse/flip the run. EXTENSION
        (proj < 0, candidate beyond the moving end away from the run)
        is allowed — user answer 2: falls-short EXTENDS. A candidate AT
        the other endpoint (proj ~ run_len) is invalid."""
        proj = (cand.x - moving_pt.x) * ux + (cand.y - moving_pt.y) * uy
        return proj < run_len - eps_construction

    own = set(ent_eids) | _member_ids(run)
    own.add(run.eid)

    best: tuple[float, Pt] | None = None

    def _consider(cand: Pt) -> None:
        nonlocal best
        if go.dist(cand, moving_pt) <= eps_construction:
            return  # no-op move (already there)
        if not _valid(cand):
            return
        d = go.dist(moving_pt, cand)
        if best is None or d < best[0]:
            best = (d, cand)

    for e in primitives:
        if e.eid in own:
            continue
        if isinstance(e, Seg):
            vx, vy = e.b.x - e.a.x, e.b.y - e.a.y
            L2 = vx * vx + vy * vy
            if L2 <= 0.0:
                _consider(e.a)
            else:
                wx, wy = moving_pt.x - e.a.x, moving_pt.y - e.a.y
                t = (wx * vx + wy * vy) / L2
                _consider(Pt(e.a.x + t * vx, e.a.y + t * vy))
        elif isinstance(e, Arc):
            # supporting circle, arc-span-filtered. Candidate selection:
            # 1. the RADIAL projection of the moving endpoint onto the
            #    supporting circle, when its angle lies in the arc's span;
            # 2. otherwise, the NEAREST spanned TRUE crossing of the run's
            #    supporting line with the circle (reach path — the arc
            #    actually crosses the run/extension there).
            dn = math.hypot(moving_pt.x - e.center.x, moving_pt.y - e.center.y)
            if dn <= eps_construction:
                continue
            ux2 = (moving_pt.x - e.center.x) / dn
            uy2 = (moving_pt.y - e.center.y) / dn
            radial = Pt(e.center.x + e.r * ux2, e.center.y + e.r * uy2)
            ang = go.pt_angle_deg(e.center, radial)
            if go.span_contains(e.start_deg, e.end_deg, ang, eps_construction):
                _consider(radial)
                continue
            # reach path: the arc is a candidate only when the moving
            # endpoint can reach a SPANNED crossing WITHOUT passing
            # through unspanned circle. Rule: the FIRST crossing along
            # the ray FROM the moving endpoint must itself be spanned
            # (the entry is on the arc). If that entry is unspanned,
            # every farther spanned crossing lies past unspanned circle
            # (a disk-crossing snap) — refused.
            crossings = sorted(
                go.line_circle_intersections(
                    moving_pt, other_pt, e.center, e.r),
                key=lambda p: -((p.x - moving_pt.x) * ux
                                + (p.y - moving_pt.y) * uy),
            )
            for p in crossings:
                proj = ((p.x - moving_pt.x) * ux
                        + (p.y - moving_pt.y) * uy)
                if proj > run_len + eps_construction:
                    continue  # past the OTHER endpoint: unreached
                if go.span_contains(e.start_deg, e.end_deg,
                                    go.pt_angle_deg(e.center, p),
                                    eps_construction):
                    _consider(p)  # entry (or sole crossing) is spanned
                break  # the FIRST crossing decides; later ones cross the disk
        elif isinstance(e, Circ):
            dn = math.hypot(moving_pt.x - e.center.x, moving_pt.y - e.center.y)
            if dn <= eps_construction:
                continue
            ux2 = (moving_pt.x - e.center.x) / dn
            uy2 = (moving_pt.y - e.center.y) / dn
            _consider(Pt(e.center.x + e.r * ux2, e.center.y + e.r * uy2))
        elif isinstance(e, PointEnt):
            _consider(e.p)

    if best is None:
        return _refused(REFUSAL_NO_TARGET)

    new_pt = best[1]
    old_a, old_b = run.a, run.b
    if moving_end == "a":
        new_a, new_b = new_pt, old_b
    else:
        new_a, new_b = old_a, new_pt
    return EditResult(
        ok=True,
        reason=None,
        deletions=[],
        trims=[Trim(eid=run.eid, old=(old_a, old_b), new=(new_a, new_b))],
    )


# ---------------------------------------------------------------------------
# ADR-034 / ADR-035 — extend subject end to a user-picked LINE/ARC target
# ---------------------------------------------------------------------------


def extend_to_target(
    primitives: list[Entity],
    p_world: Pt,
    subject_eid: str,
    target_eid: str,
    eps_construction: float = EPS_CONSTRUCTION,
    eps_coincide: float = EPS_COINCIDE,
) -> EditResult:
    """Grow the clicked subject end along its run until it meets ``target_eid``.

    ``p_world`` picks which run end moves (nearest extent endpoint).
    ``target_eid`` is a LINE (plain or promoted) or ARC. Intersection uses
    the target's supporting line (LINE) or span-filtered circle (ARC).
    Only hits strictly beyond the moving end count. No hit →
    ``REFUSAL_NO_EXTEND``.
    """
    resolved = _resolve_run(primitives, subject_eid, eps_coincide)
    if resolved is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=subject_eid))
    run, ent_eids = resolved
    own = set(ent_eids) | _member_ids(run)
    own.add(run.eid)

    if target_eid in own or target_eid == run.eid:
        return _refused(REFUSAL_SELF_TARGET)

    target = next((e for e in primitives if e.eid == target_eid), None)
    # Promoted target: resolve to the run Seg for supporting-line math.
    if target is None and target_eid.startswith("promoted-"):
        tr = _resolve_run(primitives, target_eid, eps_coincide)
        if tr is not None:
            target = tr[0]
    if target is None:
        return _refused(REFUSAL_BAD_TARGET.format(eid=target_eid))
    if not isinstance(target, (Seg, Arc)):
        return _refused(REFUSAL_BAD_TARGET.format(eid=target_eid))
    if isinstance(target, Seg):
        t_members = set(target.members) if target.members else {target.eid}
        if t_members & own:
            return _refused(REFUSAL_SELF_TARGET)

    d_a = go.dist(p_world, run.a)
    d_b = go.dist(p_world, run.b)
    moving_end = "a" if d_a <= d_b else "b"
    moving_pt = run.a if moving_end == "a" else run.b
    other_pt = run.b if moving_end == "a" else run.a

    ex = moving_pt.x - other_pt.x
    ey = moving_pt.y - other_pt.y
    elen = math.hypot(ex, ey)
    if elen <= eps_construction:
        return _refused(REFUSAL_NO_EXTEND)
    ux, uy = ex / elen, ey / elen

    def _ahead(cand: Pt) -> float | None:
        dx = cand.x - moving_pt.x
        dy = cand.y - moving_pt.y
        along = dx * ux + dy * uy
        if along <= eps_coincide:
            return None
        lateral = abs(dx * uy - dy * ux)
        if lateral > eps_coincide:
            return None
        return along

    best: tuple[float, Pt] | None = None

    def _consider(cand: Pt) -> None:
        nonlocal best
        along = _ahead(cand)
        if along is None:
            return
        if best is None or along < best[0]:
            best = (along, cand)

    line_a, line_b = run.a, run.b
    if isinstance(target, Seg):
        hit = go.line_intersection(
            line_a, line_b, target.a, target.b, eps_construction)
        if hit is not None:
            _consider(hit)
    else:
        assert isinstance(target, Arc)
        for p in go.line_circle_intersections(
                line_a, line_b, target.center, target.r):
            if go.span_contains(
                    target.start_deg, target.end_deg,
                    go.pt_angle_deg(target.center, p), eps_construction):
                _consider(p)

    if best is None:
        return _refused(REFUSAL_NO_EXTEND)

    new_pt = best[1]
    old_a, old_b = run.a, run.b
    if moving_end == "a":
        new_a, new_b = new_pt, old_b
    else:
        new_a, new_b = old_a, new_pt
    return EditResult(
        ok=True,
        reason=None,
        deletions=[],
        trims=[Trim(eid=run.eid, old=(old_a, old_b), new=(new_a, new_b))],
    )


def extend_target_at(
    primitives: list[Entity],
    p_world: Pt,
    eps_pick: float,
) -> Seg | Arc | None:
    """Nearest LINE or ARC within ``eps_pick`` (for the extend target pick)."""
    best: Seg | Arc | None = None
    best_d = 0.0
    for e in primitives:
        if isinstance(e, Seg):
            d = go.point_seg_dist(p_world, e.a, e.b)
        elif isinstance(e, Arc):
            d = go.arc_min_center_dist(e, p_world)
        else:
            continue
        if d > eps_pick:
            continue
        if best is None or d < best_d:
            best = e
            best_d = d
    return best


# ---------------------------------------------------------------------------
# ADR-033 — complete circle / bridge collinear
# ---------------------------------------------------------------------------


def arc_at(
    primitives: list[Entity],
    p_world: Pt,
    eps_pick: float,
) -> Arc | None:
    """Nearest ARC whose curve is within ``eps_pick`` of ``p_world``.

    Distance = radial residual when the angle is spanned, else distance to
    the nearer arc endpoint (same predicate as ``arc_min_center_dist``).
    First-wins on exact ties. CIRCLE subjects are ignored (already complete).
    """
    best: Arc | None = None
    best_d = 0.0
    for e in primitives:
        if not isinstance(e, Arc):
            continue
        d = go.arc_min_center_dist(e, p_world)
        if d > eps_pick:
            continue
        if best is None or d < best_d:
            best = e
            best_d = d
    return best


def complete_circle(
    primitives: list[Entity],
    eid: str,
    dogbone_arc_eids: frozenset[str] | set[str] = frozenset(),
    eps_construction: float = EPS_CONSTRUCTION,
) -> EditResult:
    """Replace an ARC with a CIRCLE of the same center and radius (ADR-033).

    Proposes ``deletions=[eid]`` + one ``Circ`` addition with placeholder
    eid ``pending-circle`` (minted at ``apply_edit``). Refuses placed
    dogbone relief arcs and non-positive radii.
    """
    arc = next(
        (e for e in primitives if isinstance(e, Arc) and e.eid == eid),
        None,
    )
    if arc is None:
        return _refused(REFUSAL_UNKNOWN_ARC.format(eid=eid))
    if eid in dogbone_arc_eids:
        return _refused(REFUSAL_DOGBONE_ARC.format(eid=eid))
    if arc.r <= eps_construction:
        return _refused(REFUSAL_DEGENERATE_ARC.format(eid=eid))
    return EditResult(
        ok=True,
        reason=None,
        deletions=[eid],
        trims=[],
        additions=[Circ(eid=PENDING_CIRCLE_EID, center=arc.center, r=arc.r)],
    )


def bridge_collinear(
    primitives: list[Entity],
    eid_a: str,
    eid_b: str,
    eps_construction: float = EPS_CONSTRUCTION,
    eps_coincide: float = EPS_COINCIDE,
) -> EditResult:
    """Insert a LINE bridging the facing gap between two collinear runs.

    Both eids are promoted-run or plain member eids (``promoted_edge_at``).
    Keeps the originals; proposes one ``Seg`` addition with placeholder
    eid ``pending-bridge``. Refuses same-run, non-collinear, overlapping,
    or already-touching pairs.
    """
    ra = _resolve_run(primitives, eid_a, eps_coincide)
    if ra is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid_a))
    rb = _resolve_run(primitives, eid_b, eps_coincide)
    if rb is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid_b))
    run_a, ents_a = ra
    run_b, ents_b = rb
    if set(ents_a) & set(ents_b) or run_a.eid == run_b.eid:
        return _refused(REFUSAL_BRIDGE_SAME_RUN)

    try:
        ua = go.unit((run_a.b.x - run_a.a.x, run_a.b.y - run_a.a.y))
        ub = go.unit((run_b.b.x - run_b.a.x, run_b.b.y - run_b.a.y))
    except ValueError:
        return _refused(REFUSAL_BRIDGE_NOT_COLLINEAR)
    dot = abs(ua[0] * ub[0] + ua[1] * ub[1])
    if dot < _DOT_PARALLEL:
        return _refused(REFUSAL_BRIDGE_NOT_COLLINEAR)

    ax, ay = run_a.a.x, run_a.a.y
    dx, dy = ua

    def proj(p: Pt) -> float:
        return (p.x - ax) * dx + (p.y - ay) * dy

    def lateral(p: Pt) -> float:
        return (p.x - ax) * dy - (p.y - ay) * dx

    for p in (run_b.a, run_b.b):
        if abs(lateral(p)) > eps_coincide:
            return _refused(REFUSAL_BRIDGE_NOT_COLLINEAR)

    lo_a, hi_a = sorted((proj(run_a.a), proj(run_a.b)))
    lo_b, hi_b = sorted((proj(run_b.a), proj(run_b.b)))
    # Order intervals along the axis: first ends before second starts.
    if hi_a < lo_b - eps_coincide:
        gap_lo, gap_hi = hi_a, lo_b
    elif hi_b < lo_a - eps_coincide:
        gap_lo, gap_hi = hi_b, lo_a
    elif abs(hi_a - lo_b) <= eps_coincide or abs(hi_b - lo_a) <= eps_coincide:
        return _refused(REFUSAL_BRIDGE_NO_GAP)
    else:
        return _refused(REFUSAL_BRIDGE_OVERLAP)

    if gap_hi - gap_lo <= eps_coincide:
        return _refused(REFUSAL_BRIDGE_NO_GAP)
    if gap_hi - gap_lo <= eps_construction:
        return _refused(REFUSAL_BRIDGE_NO_GAP)

    def at(t: float) -> Pt:
        return Pt(ax + t * dx, ay + t * dy)

    bridge = Seg(eid=PENDING_BRIDGE_EID, a=at(gap_lo), b=at(gap_hi))
    return EditResult(
        ok=True,
        reason=None,
        deletions=[],
        trims=[],
        additions=[bridge],
    )


# ---------------------------------------------------------------------------
# ADR-036 — line–line fillet (geometry only)
# ---------------------------------------------------------------------------


def _project_on_line(p: Pt, a: Pt, b: Pt) -> Pt:
    dx, dy = b.x - a.x, b.y - a.y
    len2 = dx * dx + dy * dy
    if len2 <= 0.0:
        return Pt(a.x, a.y)
    t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2
    return Pt(a.x + t * dx, a.y + t * dy)


def _dir_from_apex_toward_hint(
    run: Seg, apex: Pt, hint: Pt, eps: float
) -> tuple[float, float] | str:
    """Unit dir apex→hint projection on the supporting line, or refusal."""
    proj = _project_on_line(hint, run.a, run.b)
    d = go.sub(proj, apex)
    if math.hypot(d[0], d[1]) <= eps:
        return REFUSAL_FILLET_DEGENERATE_HINT
    return go.unit(d)


def _on_run_extent(p: Pt, run: Seg, eps: float) -> bool:
    return go.point_seg_dist(p, run.a, run.b) <= eps


def fillet_two_lines(
    primitives: list[Entity],
    eid1: str,
    eid2: str,
    hint1: Pt,
    hint2: Pt,
    r: float,
    *,
    eps_construction: float = EPS_CONSTRUCTION,
    eps_coincide: float = EPS_COINCIDE,
) -> EditResult:
    """ADR-036: fillet two straight edges — two trims + short Arc addition.

    Each hint marks the kept portion of that edge; the fillet sits on the
    apex side of both. Geometry only (no junk deletion). Does not register
    a Dogbone.
    """
    from rules.engine import (
        HALF_ANGLE_MAX_DEG,
        HALF_ANGLE_MIN_DEG,
        compute_apex,
    )

    if r < eps_coincide:
        return _refused(
            f"RADIUS: tool radius must exceed EPS_COINCIDE (got {r:.6f})"
        )
    if eid1 == eid2:
        return _refused(REFUSAL_FILLET_SAME_EDGE)

    resolved1 = _resolve_run(primitives, eid1, eps_coincide)
    resolved2 = _resolve_run(primitives, eid2, eps_coincide)
    if resolved1 is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid1))
    if resolved2 is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid2))
    run1, _ents1 = resolved1
    run2, _ents2 = resolved2
    if run1.eid == run2.eid:
        return _refused(REFUSAL_FILLET_SAME_EDGE)

    ap = compute_apex(run1, run2, eps_construction)
    if not isinstance(ap, tuple):
        return _refused(ap.reason)
    apex, _half_band = ap

    d1 = _dir_from_apex_toward_hint(run1, apex, hint1, eps_coincide)
    if isinstance(d1, str):
        return _refused(d1)
    d2 = _dir_from_apex_toward_hint(run2, apex, hint2, eps_coincide)
    if isinstance(d2, str):
        return _refused(d2)

    theta = go.angle_between_unit_dirs(d1, d2)
    alpha_deg = theta / 2.0
    if (alpha_deg < HALF_ANGLE_MIN_DEG - 1e-9
            or alpha_deg > HALF_ANGLE_MAX_DEG + 1e-9):
        return _refused(
            f"SHALLOW: corner half-angle {alpha_deg:.3f} deg outside "
            f"[{HALF_ANGLE_MIN_DEG:.3f}, {HALF_ANGLE_MAX_DEG:.3f}] "
            f"(near-collinear edges)"
        )

    u_hat = go.bisector_unit(d1, d2, +1)
    if u_hat is None:
        return _refused(
            "PARALLEL: edges are parallel or collinear "
            "(no supporting-line intersection)"
        )

    alpha = math.radians(alpha_deg)
    sin_a = math.sin(alpha)
    tan_a = math.tan(alpha)
    if sin_a <= 1e-15 or abs(tan_a) <= 1e-15:
        return _refused(
            "PARALLEL: edges are parallel or collinear "
            "(no supporting-line intersection)"
        )

    dist_c = r / sin_a
    dist_t = r / tan_a
    center = Pt(apex.x + dist_c * u_hat[0], apex.y + dist_c * u_hat[1])
    t1 = Pt(apex.x + dist_t * d1[0], apex.y + dist_t * d1[1])
    t2 = Pt(apex.x + dist_t * d2[0], apex.y + dist_t * d2[1])

    if not (_on_run_extent(t1, run1, eps_coincide)
            and _on_run_extent(t2, run2, eps_coincide)):
        return _refused(REFUSAL_FILLET_NOT_HOSTABLE)

    # Short fillet arc between tangents (span = 180° − 2α). The apex shares
    # that angular sector but lies *outside* the circle (|c−apex| = R/sin α >
    # R), so do not use span_contains(apex) the way dogbones do.
    a1 = go.pt_angle_deg(center, t1)
    a2 = go.pt_angle_deg(center, t2)
    expected_span = 180.0 - 2.0 * alpha_deg
    if abs(go.span_len(a1, a2) - expected_span) <= 1e-3:
        start_deg, end_deg = a1, a2
    elif abs(go.span_len(a2, a1) - expected_span) <= 1e-3:
        start_deg, end_deg = a2, a1
    else:
        return _refused(
            "TANGENT: fillet arc span mismatch (degenerate construction)"
        )
    # Tangency identity: endpoints at distance R from center.
    if (abs(go.dist(center, t1) - r) > 1e-6
            or abs(go.dist(center, t2) - r) > 1e-6):
        return _refused(
            "TANGENT: fillet endpoints not on circle (degenerate construction)"
        )

    arc = Arc(
        eid=PENDING_FILLET_EID,
        center=center,
        r=r,
        start_deg=start_deg,
        end_deg=end_deg,
    )

    def _trim_for(run: Seg, tangent: Pt) -> Trim:
        # Apex-side end moves to the tangent; far end stays.
        if go.dist(run.a, apex) <= go.dist(run.b, apex):
            new_a, new_b = tangent, run.b
        else:
            new_a, new_b = run.a, tangent
        return Trim(eid=run.eid, old=(run.a, run.b), new=(new_a, new_b))

    return EditResult(
        ok=True,
        reason=None,
        deletions=[],
        trims=[_trim_for(run1, t1), _trim_for(run2, t2)],
        additions=[arc],
    )


def _side_of_line(p: Pt, origin: Pt, direction: tuple[float, float]) -> float:
    """Signed cross (p−origin)×direction — >0 left of dir, <0 right."""
    return ((p.x - origin.x) * direction[1]
            - (p.y - origin.y) * direction[0])


def _unit_or_none(dx: float, dy: float) -> tuple[float, float] | None:
    n = math.hypot(dx, dy)
    if n <= 0.0:
        return None
    return dx / n, dy / n


def _project_t(p: Pt, a: Pt, b: Pt) -> float:
    """Unbounded projection parameter of p onto line a→b (0 at a, 1 at b)."""
    vx, vy = b.x - a.x, b.y - a.y
    len2 = vx * vx + vy * vy
    if len2 <= 0.0:
        return 0.0
    return ((p.x - a.x) * vx + (p.y - a.y) * vy) / len2


def _segments_intersect_or_overlap(
    a: Pt, b: Pt, c: Pt, d: Pt, eps: float
) -> bool:
    """True if finite segments AB and CD properly cross or overlap."""
    ab = _unit_or_none(b.x - a.x, b.y - a.y)
    cd = _unit_or_none(d.x - c.x, d.y - c.y)
    if ab is None or cd is None:
        return False
    o1 = _side_of_line(c, a, ab)
    o2 = _side_of_line(d, a, ab)
    o3 = _side_of_line(a, c, cd)
    o4 = _side_of_line(b, c, cd)
    # Proper crossing (opposite sides, not merely touching at an endpoint).
    if (o1 * o2 < -eps * eps) and (o3 * o4 < -eps * eps):
        return True
    # Collinear overlap: both pairs nearly zero cross and projections overlap.
    if (abs(o1) <= eps and abs(o2) <= eps
            and abs(o3) <= eps and abs(o4) <= eps):
        t0 = _project_t(c, a, b)
        t1 = _project_t(d, a, b)
        lo, hi = (t0, t1) if t0 <= t1 else (t1, t0)
        # Overlap of [lo,hi] with [0,1] has positive length.
        return min(hi, 1.0) - max(lo, 0.0) > eps
    return False


def _arc_hits_seg_except_p(
    center: Pt, r: float, start_deg: float, end_deg: float,
    seg_a: Pt, seg_b: Pt, allowed: Pt, eps: float,
) -> bool:
    """True if the CCW arc intersects seg (beyond allowed endpoint)."""
    # Sample denser than worst 180° sweep; also check analytic near-hits via
    # line∩circle filtered by span.
    hits = go.line_circle_intersections(seg_a, seg_b, center, r)
    for h in hits:
        if go.dist(h, allowed) <= eps:
            continue
        # Must lie on the finite segment.
        t = _project_t(h, seg_a, seg_b)
        if t < -eps or t > 1.0 + eps:
            continue
        if go.point_seg_dist(h, seg_a, seg_b) > eps:
            continue
        ang = go.pt_angle_deg(center, h)
        if go.span_contains(start_deg, end_deg, ang, eps):
            return True
    # Endpoints of the arc (except allowed) on the segment.
    p0, p1 = go.arc_endpoints(Arc(
        eid="_", center=center, r=r,
        start_deg=start_deg, end_deg=end_deg))
    for p in (p0, p1):
        if go.dist(p, allowed) <= eps:
            continue
        if go.point_seg_dist(p, seg_a, seg_b) <= eps:
            return True
    return False


def _connector_hits_seg(
    t0: Pt, t1: Pt, seg_a: Pt, seg_b: Pt, allowed: Pt, eps: float,
) -> bool:
    if _segments_intersect_or_overlap(t0, t1, seg_a, seg_b, eps):
        # Shared only at allowed endpoint is OK (shouldn't happen for connector).
        if (go.dist(t0, allowed) <= eps or go.dist(t1, allowed) <= eps):
            # Still refuse if they properly overlap beyond the point.
            if go.point_seg_dist(t0, seg_a, seg_b) <= eps and go.dist(t0, allowed) > eps:
                return True
            if go.point_seg_dist(t1, seg_a, seg_b) <= eps and go.dist(t1, allowed) > eps:
                return True
            # Pure touch at allowed only — not a hit for our purposes.
            mid = Pt(0.5 * (t0.x + t1.x), 0.5 * (t0.y + t1.y))
            return go.point_seg_dist(mid, seg_a, seg_b) <= eps
        return True
    return False


def close_pocket(
    primitives: list[Entity],
    eid1: str,
    eid2: str,
    hint1: Pt,
    hint2: Pt,
    r: float,
    *,
    eps_construction: float = EPS_CONSTRUCTION,
    eps_coincide: float = EPS_COINCIDE,
) -> EditResult:
    """ADR-044: close one end of two walls — two arcs + connector, add-only.

    Each hint marks which endpoint of that wall is on the close side.
    Walls are not trimmed. Not a Dogbone.
    """
    if r < eps_coincide:
        return _refused(
            f"POCKET_CLOSER: tool radius must exceed EPS_COINCIDE (got {r:.6f})"
        )
    if eid1 == eid2:
        return _refused(REFUSAL_POCKET_SAME_EDGE)

    resolved1 = _resolve_run(primitives, eid1, eps_coincide)
    resolved2 = _resolve_run(primitives, eid2, eps_coincide)
    if resolved1 is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid1))
    if resolved2 is None:
        return _refused(REFUSAL_UNKNOWN.format(eid=eid2))
    run1, _ents1 = resolved1
    run2, _ents2 = resolved2
    if run1.eid == run2.eid:
        return _refused(REFUSAL_POCKET_SAME_EDGE)

    def _pick_end(run: Seg, hint: Pt) -> tuple[Pt, Pt, tuple[float, float]] | str:
        length = go.dist(run.a, run.b)
        if length <= eps_coincide:
            return REFUSAL_POCKET_DEGENERATE_HINT
        t = _project_t(hint, run.a, run.b)
        if abs(t - 0.5) * length < eps_coincide:
            return REFUSAL_POCKET_DEGENERATE_HINT
        if t >= 0.5:
            p, unchosen = run.b, run.a
        else:
            p, unchosen = run.a, run.b
        d_hat = _unit_or_none(p.x - unchosen.x, p.y - unchosen.y)
        if d_hat is None:
            return REFUSAL_POCKET_DEGENERATE_HINT
        return p, unchosen, d_hat

    end1 = _pick_end(run1, hint1)
    if isinstance(end1, str):
        return _refused(end1)
    end2 = _pick_end(run2, hint2)
    if isinstance(end2, str):
        return _refused(end2)
    p1, _u1, d1 = end1
    p2, _u2, d2 = end2

    if _segments_intersect_or_overlap(run1.a, run1.b, run2.a, run2.b, eps_coincide):
        return _refused(REFUSAL_POCKET_INTERSECT)

    def _inward_normal(run: Seg, other: Seg) -> tuple[float, float] | str:
        direction = _unit_or_none(run.b.x - run.a.x, run.b.y - run.a.y)
        if direction is None:
            return REFUSAL_POCKET_STRIP
        s_a = _side_of_line(other.a, run.a, direction)
        s_b = _side_of_line(other.b, run.a, direction)
        # _side_of_line = (p−origin)×dir; >0 means other is to the right of dir.
        if s_a > eps_coincide and s_b > eps_coincide:
            n = (direction[1], -direction[0])  # CW rotate → toward +side
        elif s_a < -eps_coincide and s_b < -eps_coincide:
            n = (-direction[1], direction[0])  # CCW rotate → toward −side
        else:
            return REFUSAL_POCKET_STRIP
        return n

    n1 = _inward_normal(run1, run2)
    if isinstance(n1, str):
        return _refused(n1)
    n2 = _inward_normal(run2, run1)
    if isinstance(n2, str):
        return _refused(n2)

    c1 = Pt(p1.x + r * n1[0], p1.y + r * n1[1])
    c2 = Pt(p2.x + r * n2[0], p2.y + r * n2[1])

    # Centers must not have crossed past each other (parallel W < 2R, etc.).
    sep = (c2.x - c1.x, c2.y - c1.y)
    if (sep[0] * n1[0] + sep[1] * n1[1] <= eps_coincide
            or (-sep[0]) * n2[0] + (-sep[1]) * n2[1] <= eps_coincide):
        return _refused(REFUSAL_POCKET_TOO_NARROW)

    u_hat = _unit_or_none(sep[0], sep[1])
    if u_hat is None:
        return _refused(REFUSAL_POCKET_TANGENT)
    # Two unit normals to û.
    m_cand = ((-u_hat[1], u_hat[0]), (u_hat[1], -u_hat[0]))
    d_sum = (d1[0] + d2[0], d1[1] + d2[1])
    m_hat = None
    best_dot = 0.0
    for m in m_cand:
        dot = m[0] * d_sum[0] + m[1] * d_sum[1]
        if dot > best_dot:
            best_dot = dot
            m_hat = m
    if m_hat is None or best_dot <= eps_construction:
        return _refused(REFUSAL_POCKET_TANGENT)

    t1 = Pt(c1.x + r * m_hat[0], c1.y + r * m_hat[1])
    t2 = Pt(c2.x + r * m_hat[0], c2.y + r * m_hat[1])
    conn_len = go.dist(t1, t2)
    if conn_len <= eps_coincide:
        return _refused(REFUSAL_POCKET_TOO_NARROW)

    def _build_arc(center: Pt, p: Pt, t: Pt, d_hat: tuple[float, float],
                   n_hat: tuple[float, float], eid: str) -> Arc | str:
        # Turning direction: sign of d×n (CCW if >0).
        cross = d_hat[0] * n_hat[1] - d_hat[1] * n_hat[0]
        a_p = go.pt_angle_deg(center, p)
        a_t = go.pt_angle_deg(center, t)
        if cross > eps_construction:
            # CCW from P to T
            start_deg, end_deg = a_p, a_t
        elif cross < -eps_construction:
            # CW from P to T → store CCW from T to P
            start_deg, end_deg = a_t, a_p
        else:
            return REFUSAL_POCKET_TOO_NARROW
        sweep = go.span_len(start_deg, end_deg)
        if sweep <= eps_construction or sweep >= 180.0 - eps_construction:
            return REFUSAL_POCKET_TOO_NARROW
        return Arc(eid=eid, center=center, r=r,
                   start_deg=start_deg, end_deg=end_deg)

    arc1 = _build_arc(c1, p1, t1, d1, n1, PENDING_POCKET_ARC_A)
    if isinstance(arc1, str):
        return _refused(arc1)
    arc2 = _build_arc(c2, p2, t2, d2, n2, PENDING_POCKET_ARC_B)
    if isinstance(arc2, str):
        return _refused(arc2)

    # Arcs/connector must not hit either wall except at own P.
    for arc, allowed, other in (
        (arc1, p1, run2),
        (arc2, p2, run1),
        (arc1, p1, run1),  # own wall: only at P
        (arc2, p2, run2),
    ):
        if _arc_hits_seg_except_p(
            arc.center, arc.r, arc.start_deg, arc.end_deg,
            other.a, other.b, allowed, eps_coincide,
        ):
            return _refused(REFUSAL_POCKET_INTERSECT)
    if (_connector_hits_seg(t1, t2, run1.a, run1.b, p1, eps_coincide)
            or _connector_hits_seg(t1, t2, run2.a, run2.b, p2, eps_coincide)):
        return _refused(REFUSAL_POCKET_INTERSECT)

    connector = Seg(eid=PENDING_POCKET_CONN, a=t1, b=t2)
    return EditResult(
        ok=True,
        reason=None,
        deletions=[],
        trims=[],
        additions=[arc1, arc2, connector],
    )
