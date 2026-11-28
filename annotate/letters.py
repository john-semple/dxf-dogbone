"""Letters mode helpers (ADR-040): labels, letter positions, hit radius.

Geometry only (stdlib + geometry + this package); no tkinter, no ezdxf. Both
the screen overlay and the PDF writer call these so the two agree exactly.
Everything is in world units and scales with ``H`` (``text_height``).
"""
from __future__ import annotations

import math
import unicodedata
from typing import Sequence

from annotate.model import TAG_MAX_LEN, Arrow, Callout
from annotate.resolve import ResolvedTarget, _angle_toward, _arc_sweep, _rim
from geometry.entities import Arc, Circ, PointEnt, Pt, Seg
from geometry.tolerances import EPS_CONSTRUCTION

LETTER_OFFSET_H = 0.8   # circle / arc / point: label centre this far (in H) from the feature
LINE_OFFSET_H = 1.0     # line: perpendicular offset of the label centre (in H)
HIT_RADIUS_H = 0.7      # selectable region around a letter (in H)
FONT_SCALE = 1.1        # letter glyph size relative to the note text (H)


def is_letters(callout: Callout) -> bool:
    return callout.style == "letters" or callout.kind == "region"


def letter_seq(n: int) -> str:
    """0 -> A ... 25 -> Z, 26 -> AA, 27 -> AB ... (bijective base 26)."""
    if n < 0:
        raise ValueError("letter_seq: n must be >= 0")
    out = ""
    n += 1
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(ord("A") + r) + out
    return out


def valid_tag(tag: object) -> bool:
    """1..TAG_MAX_LEN chars, cp1252-encodable, no control chars, not blank."""
    if not isinstance(tag, str) or not 1 <= len(tag) <= TAG_MAX_LEN:
        return False
    if not tag.strip():
        return False
    for ch in tag:
        if unicodedata.category(ch) == "Cc":
            return False
    try:
        tag.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def callout_labels(callouts: Sequence[Callout]) -> list[str]:
    """Per-callout key label, list order. Letters mode: custom ``tag`` else the
    auto letter by position among LETTERS-mode callouts only; arrow mode: ``#n``
    (1-based list ordinal)."""
    out: list[str] = []
    k = 0
    for i, co in enumerate(callouts):
        if is_letters(co):
            out.append(co.tag if co.tag else letter_seq(k))
            k += 1
        else:
            out.append(f"#{i + 1}")
    return out


def letter_position(rt: ResolvedTarget, toward: Pt, text_h: float) -> Pt:
    """Centre of the label for one resolved target (``toward`` = note centre)."""
    g = rt.geom
    if not rt.ok or g is None:
        raise ValueError("letter_position: orphan target")
    off = LETTER_OFFSET_H * text_h
    if isinstance(g, Circ):
        return _rim(g.center, g.r + off, _angle_toward(g.center, toward))
    if isinstance(g, Arc):
        return _rim(g.center, g.r + off, g.start_deg + _arc_sweep(g) / 2.0)
    if isinstance(g, Seg):
        mx, my = (g.a.x + g.b.x) / 2.0, (g.a.y + g.b.y) / 2.0
        dx, dy = g.b.x - g.a.x, g.b.y - g.a.y
        n = math.hypot(dx, dy)
        if n <= EPS_CONSTRUCTION:
            return Pt(mx, my + LINE_OFFSET_H * text_h)
        d = LINE_OFFSET_H * text_h / n
        return Pt(mx - dy * d, my + dx * d)  # left normal of the canonical run
    if isinstance(g, PointEnt):
        return Pt(g.p.x + off, g.p.y + off)
    raise ValueError("letter_position: unsupported geometry")


def letter_spot(rt: ResolvedTarget, arrow: Arrow, toward: Pt, text_h: float) -> Pt | None:
    """Where this arrow's letter sits: computed on a resolved target, the cached
    ``hint`` for an orphan (display only), else ``None``."""
    if rt.ok and rt.geom is not None:
        return letter_position(rt, toward, text_h)
    return arrow.hint


def hit_radius(text_h: float, eps_world: float) -> float:
    return max(eps_world, HIT_RADIUS_H * text_h)
