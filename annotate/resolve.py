"""Arrow target resolution, picking, anchors and note-box geometry (ADR-037/038/039g).

geometry only (no tkinter / ezdxf / reportlab). Every tolerance is an explicit
parameter with a default from ``geometry/tolerances.py`` (AGENTS invariant 2).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from annotate.model import Arrow, Callout
from geometry.entities import Arc, Circ, Entity, PointEnt, Pt, Seg, TextEnt
from geometry.runs import chain_run
from geometry.tolerances import EPS_COINCIDE, EPS_CONSTRUCTION

PROMOTED_PREFIX = "promoted-"

_KIND_TYPES: dict[str, type] = {
    "circle": Circ,
    "arc": Arc,
    "line": Seg,
    "point": PointEnt,
}
_TYPE_KIND: dict[type, str] = {v: k for k, v in _KIND_TYPES.items()}

Box = tuple[float, float, float, float]  # (x0, y0, x1, y1), Y-up: y0 < y1


@dataclass(frozen=True)
class ResolvedTarget:
    ok: bool  # False = orphan
    kind: str
    geom: Seg | Arc | Circ | PointEnt | None  # lines: the FULL resolved run Seg, canonical a->b


# ---------------------------------------------------------------- canonical run


def canonical_run_ends(a: Pt, b: Pt, eps: float = EPS_COINCIDE) -> tuple[Pt, Pt]:
    """Canonical (start, end) of a run, independent of the input order.

    Mirrors the canonical-direction rule in ``geometry/runs.py::chain_run``:
    dominant axis of the extent vector increasing, with
    ``eps_snap = eps * 1e-6 * max(1, span)``; a tie (|dx| ~ |dy| within
    eps_snap) falls back to x increasing, then y increasing. A 45-degree line
    and the same line with a 1-ULP endpoint perturbation therefore order
    identically.
    """
    ex = b.x - a.x
    ey = b.y - a.y
    span = math.hypot(ex, ey)
    eps_snap = eps * 1e-6 * max(1.0, span)
    if abs(ex) > abs(ey) + eps_snap:
        forward = ex > 0.0
    elif abs(ey) > abs(ex) + eps_snap:
        forward = ey > 0.0
    elif abs(ex) > eps_snap:  # tie: x increasing
        forward = ex > 0.0
    else:  # (near-)degenerate: y increasing
        forward = ey >= 0.0
    return (a, b) if forward else (b, a)


# -------------------------------------------------------------------- resolving


def _lookup(primitives: Sequence[Entity], eid: str) -> Entity | None:
    """Direct eid, else the Seg whose ``members`` contains it."""
    for e in primitives:
        if e.eid == eid:
            return e
    for e in primitives:
        if isinstance(e, Seg) and e.members and eid in e.members:
            return e
    return None


def _find_entity(primitives: Sequence[Entity], eid: str) -> Entity | None:
    found = _lookup(primitives, eid)
    if found is None and eid.startswith(PROMOTED_PREFIX):
        # ADR-039g: strip ONE leading "promoted-" and retry BOTH lookups.
        found = _lookup(primitives, eid[len(PROMOTED_PREFIX):])
    return found


def resolve_arrow(
    primitives: Sequence[Entity], arrow: Arrow, *, eps_coincide: float = EPS_COINCIDE
) -> ResolvedTarget:
    orphan = ResolvedTarget(False, arrow.target_kind, None)
    want = _KIND_TYPES.get(arrow.target_kind)
    if want is None:
        return orphan
    found = _find_entity(primitives, arrow.target_eid)
    if found is None or not isinstance(found, want):
        return orphan
    if isinstance(found, Seg):
        walked = chain_run(list(primitives), found, eps_coincide)
        if walked is None:
            return orphan
        run = walked[0]
        a, b = canonical_run_ends(run.a, run.b, eps_coincide)
        return ResolvedTarget(
            True,
            "line",
            Seg(eid=run.eid, a=a, b=b, members=run.members, pick_eid=run.pick_eid),
        )
    return ResolvedTarget(True, arrow.target_kind, found)  # type: ignore[arg-type]


# ---------------------------------------------------------------------- picking


def _arc_sweep(a: Arc) -> float:
    sweep = (a.end_deg - a.start_deg) % 360.0
    if sweep <= 0.0:  # matches ui/canvas_view.flatten_arc
        sweep = 360.0
    return sweep


def _dist_seg(p: Pt, a: Pt, b: Pt) -> float:
    dx, dy = b.x - a.x, b.y - a.y
    l2 = dx * dx + dy * dy
    if l2 <= 0.0:
        return math.hypot(p.x - a.x, p.y - a.y)
    t = max(0.0, min(1.0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / l2))
    return math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy))


def _dist_arc(p: Pt, arc: Arc) -> float:
    vx, vy = p.x - arc.center.x, p.y - arc.center.y
    d = math.hypot(vx, vy)
    ang = math.degrees(math.atan2(vy, vx))
    rel = (ang - arc.start_deg) % 360.0
    if rel <= _arc_sweep(arc):
        return abs(d - arc.r)
    ends = [
        Pt(arc.center.x + arc.r * math.cos(math.radians(deg)),
           arc.center.y + arc.r * math.sin(math.radians(deg)))
        for deg in (arc.start_deg, arc.end_deg)
    ]
    return min(math.hypot(p.x - q.x, p.y - q.y) for q in ends)


# rank: lower wins (CIRCLE rim > ARC > LINE > POINT)
_PICK_RANK = {Circ: 0, Arc: 1, Seg: 2, PointEnt: 3}


def target_at(
    primitives: Sequence[Entity],
    p_world: Pt,
    eps_pick: float,
    *,
    exclude_eids: Iterable[str] = frozenset(),
) -> Arrow | None:
    """Two-tier pick.

    Tier 1: direct hit within ``eps_pick`` of a curve (CIRCLE rim > ARC > LINE
    > POINT; ties by distance, then first-wins). Tier 2 (no direct hit): inside
    a CIRCLE (``d < r - eps_pick``), smallest wins. Line arrows store the RAW
    clicked entity's ``members[0]`` / ``eid`` (no promotion here).
    """
    excluded = frozenset(exclude_eids)
    best: tuple[int, float] | None = None
    best_ent: Entity | None = None
    for e in primitives:
        if e.eid in excluded:
            continue
        if isinstance(e, Circ):
            d = abs(math.hypot(p_world.x - e.center.x, p_world.y - e.center.y) - e.r)
        elif isinstance(e, Arc):
            d = _dist_arc(p_world, e)
        elif isinstance(e, Seg):
            d = _dist_seg(p_world, e.a, e.b)
        elif isinstance(e, PointEnt):
            d = math.hypot(p_world.x - e.p.x, p_world.y - e.p.y)
        else:
            continue
        if d > eps_pick:
            continue
        key = (_PICK_RANK[type(e)], d)
        if best is None or key < best:
            best, best_ent = key, e
    if best_ent is not None:
        if isinstance(best_ent, Seg):
            eid = best_ent.members[0] if best_ent.members else best_ent.eid
        else:
            eid = best_ent.eid
        return Arrow(eid, _TYPE_KIND[type(best_ent)])

    inner: Circ | None = None
    for e in primitives:
        if not isinstance(e, Circ) or e.eid in excluded:
            continue
        if math.hypot(p_world.x - e.center.x, p_world.y - e.center.y) < e.r - eps_pick:
            if inner is None or e.r < inner.r:
                inner = e
    if inner is not None:
        return Arrow(inner.eid, "circle")
    return None


def matching_circle_eids(
    primitives: Sequence[Entity],
    ref_eid: str,
    *,
    eps: float = EPS_COINCIDE,
    exclude_eids: Iterable[str] = frozenset(),
) -> list[str]:
    """Same-diameter circles (``abs(2r - 2r') <= eps``), document order.

    The reference must resolve to a CIRCLE (orphan -> ``[]``). The reference
    itself is included unless excluded. Used by "Add all Ø" (ADR-006: the
    geometry tolerance lives here, not in ui/).
    """
    excluded = frozenset(exclude_eids)
    ref = _find_entity(primitives, ref_eid)
    if not isinstance(ref, Circ):
        return []
    return [
        e.eid
        for e in primitives
        if isinstance(e, Circ)
        and e.eid not in excluded
        and abs(2.0 * e.r - 2.0 * ref.r) <= eps
    ]


# ---------------------------------------------------------------------- anchors


def _angle_toward(center: Pt, toward: Pt) -> float:
    vx, vy = toward.x - center.x, toward.y - center.y
    if math.hypot(vx, vy) <= EPS_CONSTRUCTION:
        return 0.0
    return math.degrees(math.atan2(vy, vx))


def _clamp_to_span(arc: Arc, ang: float) -> float:
    sweep = _arc_sweep(arc)
    rel = (ang - arc.start_deg) % 360.0
    if rel <= sweep:
        return ang
    # in the gap: pick the nearer end
    return arc.end_deg if (rel - sweep) < (360.0 - rel) else arc.start_deg


def _rim(center: Pt, r: float, ang_deg: float) -> Pt:
    rad = math.radians(ang_deg)
    return Pt(center.x + r * math.cos(rad), center.y + r * math.sin(rad))


def anchor_point(rt: ResolvedTarget, anchor: float | None, toward: Pt) -> Pt:
    """World point an arrow points at.

    Circle: rim at ``anchor`` degrees, auto = toward ``toward`` (zero vector ->
    angle 0). Arc: same but ALWAYS span-clamped (including the zero-vector
    fallback). Line: pinned ``t`` (clamped to [0,1]) along the canonical run,
    auto = nearest point on the run to ``toward``. Point: the point.
    """
    g = rt.geom
    if not rt.ok or g is None:
        raise ValueError("anchor_point: orphan target")
    if isinstance(g, Circ):
        ang = anchor if anchor is not None else _angle_toward(g.center, toward)
        return _rim(g.center, g.r, ang)
    if isinstance(g, Arc):
        ang = anchor if anchor is not None else _angle_toward(g.center, toward)
        return _rim(g.center, g.r, _clamp_to_span(g, ang))
    if isinstance(g, Seg):
        t = anchor if anchor is not None else anchor_param_from_point(rt, toward)
        t = max(0.0, min(1.0, t))
        return Pt(g.a.x + t * (g.b.x - g.a.x), g.a.y + t * (g.b.y - g.a.y))
    if isinstance(g, PointEnt):
        return g.p
    raise ValueError("anchor_point: unsupported geometry")


def anchor_param_from_point(rt: ResolvedTarget, p: Pt) -> float:
    g = rt.geom
    if not rt.ok or g is None:
        raise ValueError("anchor_param_from_point: orphan target")
    if isinstance(g, (Circ, Arc)):
        return _angle_toward(g.center, p) % 360.0
    if isinstance(g, Seg):
        dx, dy = g.b.x - g.a.x, g.b.y - g.a.y
        l2 = dx * dx + dy * dy
        if l2 <= 0.0:
            return 0.0
        return max(0.0, min(1.0, ((p.x - g.a.x) * dx + (p.y - g.a.y) * dy) / l2))
    return 0.0  # PointEnt


# -------------------------------------------------------------- sizes and boxes


def geometry_bbox(primitives: Iterable[Entity]) -> Box | None:
    """(minx, miny, maxx, maxy) over drawables; ``None`` when nothing to draw.

    Same convention as ``ui/canvas_view.entity_world_bbox`` (arcs/circles by
    their full-circle box; points and text by their anchor) so screen and PDF
    derive the same ``H`` (ADR-038g). Added at A1 so A2 has a single source.
    """
    xs: list[float] = []
    ys: list[float] = []
    for e in primitives:
        if isinstance(e, Seg):
            xs += [e.a.x, e.b.x]
            ys += [e.a.y, e.b.y]
        elif isinstance(e, (Arc, Circ)):
            xs += [e.center.x - e.r, e.center.x + e.r]
            ys += [e.center.y - e.r, e.center.y + e.r]
        elif isinstance(e, (PointEnt, TextEnt)):
            xs.append(e.p.x)
            ys.append(e.p.y)
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def text_height(geom_bbox: Box | None, text_scale: float) -> float:
    """``H = max(w, h, 1.0) / 60 * text_scale`` from the GEOMETRY bbox only."""
    if geom_bbox is None:
        w = h = 0.0
    else:
        w = geom_bbox[2] - geom_bbox[0]
        h = geom_bbox[3] - geom_bbox[1]
    return max(w, h, 1.0) / 60.0 * text_scale


def note_box(callout: Callout, text_h: float, width_fn: Callable[[str], float]) -> Box:
    """Note box, Y-up: ``x0 = pos.x``, ``y1 = pos.y``, ``y0 = y1 - h``.

    ``lines = text.split("\\n")`` (so ``""`` -> ``[""]``); ``h = n*1.25H + 0.6H``;
    ``w = max(max(width_fn(l)) + 0.6H, 4H if text == "" else 0)``.
    """
    lines = callout.text.split("\n")
    h = len(lines) * 1.25 * text_h + 0.6 * text_h
    w = max(width_fn(line) for line in lines) + 0.6 * text_h
    if callout.text == "":
        w = max(w, 4.0 * text_h)
    x0 = callout.note_pos.x
    y1 = callout.note_pos.y
    return (x0, y1 - h, x0 + w, y1)


def box_edge_point(box: Box, toward: Pt) -> Pt:
    """Where the ray from the box centre toward ``toward`` leaves the box.

    ``toward`` at the centre -> middle of the right edge.
    """
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    hw, hh = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    dx, dy = toward.x - cx, toward.y - cy
    if math.hypot(dx, dy) <= EPS_CONSTRUCTION:
        return Pt(x1, cy)
    tx = hw / abs(dx) if abs(dx) > EPS_CONSTRUCTION else math.inf
    ty = hh / abs(dy) if abs(dy) > EPS_CONSTRUCTION else math.inf
    t = min(tx, ty)
    return Pt(cx + dx * t, cy + dy * t)


def _ref_point(rt: ResolvedTarget) -> tuple[Pt, float]:
    """(representative point, extra clearance) for note placement."""
    g = rt.geom
    if isinstance(g, Circ):
        return g.center, g.r
    if isinstance(g, Arc):
        mid = g.start_deg + _arc_sweep(g) / 2.0
        return _rim(g.center, g.r, mid), 0.0
    if isinstance(g, Seg):
        return Pt((g.a.x + g.b.x) / 2.0, (g.a.y + g.b.y) / 2.0), 0.0
    if isinstance(g, PointEnt):
        return g.p, 0.0
    raise ValueError("default_note_pos: orphan target")


def default_note_pos(rt: ResolvedTarget, bbox: Box | None, text_h: float, note_w: float) -> Pt:
    """Top-left note position ~6H away from the target, away from the centroid.

    ``direction.x < 0`` shifts the box left by ``note_w`` (top-left anchor);
    centroid == target -> +x.
    """
    if not rt.ok or rt.geom is None:
        raise ValueError("default_note_pos: orphan target")
    ref, clearance = _ref_point(rt)
    if bbox is None:
        cx, cy = ref.x, ref.y
    else:
        cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    vx, vy = ref.x - cx, ref.y - cy
    n = math.hypot(vx, vy)
    if n <= EPS_CONSTRUCTION:
        ux, uy = 1.0, 0.0
    else:
        ux, uy = vx / n, vy / n
    dist = clearance + 6.0 * text_h
    x = ref.x + ux * dist
    y = ref.y + uy * dist
    if ux < 0.0:
        x -= note_w
    return Pt(x, y)
