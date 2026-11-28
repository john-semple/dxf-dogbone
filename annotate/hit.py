"""Annotation hit-testing (ADR-038e): handle > note > leader; handles only for
the selected callout. geometry only; ``eps_world`` is a world-unit tolerance.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Sequence

from annotate.letters import hit_radius, is_letters, letter_spot
from annotate.model import AnnotationSet, Arrow, Callout
from annotate.resolve import (
    ResolvedTarget,
    anchor_point,
    box_edge_point,
    note_box,
    resolve_arrow,
)
from geometry.entities import Entity, Pt


@dataclass(frozen=True)
class Hit:
    kind: str  # "handle" | "note" | "leader"
    cid: str
    arrow_index: int | None  # handle / leader: arrow index; note: None


def _dist_seg(p: Pt, a: Pt, b: Pt) -> float:
    dx, dy = b.x - a.x, b.y - a.y
    l2 = dx * dx + dy * dy
    if l2 <= 0.0:
        return math.hypot(p.x - a.x, p.y - a.y)
    t = max(0.0, min(1.0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / l2))
    return math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy))


def arrow_tip(
    rt: ResolvedTarget, arrow: Arrow, box_center: Pt
) -> Pt | None:
    """Where this arrow's head sits: the anchor on a resolved target, the
    cached ``hint`` for an orphan (display only), else ``None``."""
    if rt.ok and rt.geom is not None:
        return anchor_point(rt, arrow.anchor, box_center)
    return arrow.hint


def hit_test(
    aset: AnnotationSet,
    primitives: Sequence[Entity],
    p_world: Pt,
    eps_world: float,
    text_h: float,
    width_fn: Callable[[str], float],
    *,
    selected_cid: str | None = None,
) -> Hit | None:
    """Handle (selected callout only) > note body > leader.

    Later callouts are drawn on top, so ties between callouts go to the later
    one. A handle's grab radius is ``max(eps_world, 0.45 * text_h)``.

    Letters mode (ADR-040): there are no arrowheads and no leaders; the item at
    each target is its LETTER (``Hit("handle", cid, arrow_index)``, selected
    callout only, radius ``max(eps_world, 0.7 * text_h)``). Letters-mode
    callouts contribute no leader hits.
    """
    handle_r = max(eps_world, 0.45 * text_h)

    laid: list[tuple[Callout, tuple[float, float, float, float], list[Pt | None]]] = []
    for c in aset.callouts:
        box = note_box(c, text_h, width_fn)
        centre = Pt((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
        if c.kind == "region":
            tips: list[Pt | None] = list(c.seeds)
        elif is_letters(c):
            tips = [letter_spot(resolve_arrow(primitives, a), a, centre, text_h) for a in c.arrows]
        else:
            tips = [arrow_tip(resolve_arrow(primitives, a), a, centre) for a in c.arrows]
        laid.append((c, box, tips))

    # 1. handles — selected callout only
    if selected_cid is not None:
        for c, _box, tips in laid:
            if c.cid != selected_cid:
                continue
            best: tuple[float, int] | None = None
            r = hit_radius(text_h, eps_world) if is_letters(c) else handle_r
            for i, tip in enumerate(tips):
                if tip is None:
                    continue
                d = math.hypot(p_world.x - tip.x, p_world.y - tip.y)
                if d <= r and (best is None or d < best[0]):
                    best = (d, i)
            if best is not None:
                return Hit("handle", c.cid, best[1])

    # 2. note bodies (topmost = last)
    for c, box, _tips in reversed(laid):
        if box[0] <= p_world.x <= box[2] and box[1] <= p_world.y <= box[3]:
            return Hit("note", c.cid, None)

    # 3. leaders (or unselected region letters): nearest within eps (later wins ties)
    best_leader: tuple[float, str, int | None] | None = None
    letter_r = hit_radius(text_h, eps_world)
    for c, box, tips in laid:
        if c.kind == "region":
            if c.cid == selected_cid:
                continue
            for tip in tips:
                if tip is None:
                    continue
                d = math.hypot(p_world.x - tip.x, p_world.y - tip.y)
                if d <= letter_r and (best_leader is None or d <= best_leader[0]):
                    best_leader = (d, c.cid, None)
            continue
        if is_letters(c):
            continue
        for i, tip in enumerate(tips):
            if tip is None:
                continue
            start = box_edge_point(box, tip)
            d = _dist_seg(p_world, start, tip)
            if d <= eps_world and (best_leader is None or d <= best_leader[0]):
                best_leader = (d, c.cid, i)
    if best_leader is not None:
        return Hit("leader", best_leader[1], best_leader[2])
    return None
