"""Auto-generated callout text + WinAnsi sanitising (ADR-038l, ADR-039g).

geometry only. All formats are pinned by tests/test_annotate_autotext.py.
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

from annotate.model import Callout
from annotate.resolve import ResolvedTarget
from geometry.entities import Arc, Circ
from geometry.tolerances import EPS_COINCIDE

MM_PER_IN = 25.4

# (glyph, tooltip) — every glyph is cp1252 / WinAnsi encodable (ADR-038n).
SYMBOLS: tuple[tuple[str, str], ...] = (
    ("\u00d8", "Diameter"),
    ("\u00b0", "Degree"),
    ("\u00b1", "Plus-minus"),
    ("\u00d7", "Times"),
    ("\u00bd", "one-half"),
    ("\u00bc", "one-quarter"),
    ("\u00be", "three-quarters"),
)

# First entry is the default auto-text of a new line callout (ADR-037i).
LINE_PRESETS: tuple[str, ...] = (
    "V-GROOVE 90\u00b0 x ___ DEEP",
    "CHAMFER ___ x 45\u00b0",
    "DEBURR",
    "BEND",
    "PROFILE 1/8 IN ENDMILL",
)

# First entry is the default auto-text of a new region callout (ADR-041).
REGION_PRESETS: tuple[str, ...] = (
    "POCKET ___ DEEP",
    "POCKET THRU",
    "CLEAR",
    "REMOVE",
)

_DIA = "\u00d8"


def fmt_mm(v: float) -> str:
    """3 decimals, trailing zeros stripped: 6.35, 10, 3.175."""
    s = f"{float(v):.3f}"
    s = s.rstrip("0").rstrip(".")
    if s in ("", "-0", "-"):
        return "0"
    return s


def fmt_in(v_mm: float) -> str:
    """``v/25.4`` to 3 decimals, zeros kept, leading 0 dropped: .250, 1.250."""
    s = f"{float(v_mm) / MM_PER_IN:.3f}"
    if s.startswith("0."):
        s = s[1:]
    elif s.startswith("-0."):
        s = "-" + s[2:]
    return s


def _group(values: Iterable[float], eps: float) -> list[tuple[float, int]]:
    """Group equal values (within ``eps``), first-appearance order."""
    groups: list[list[float]] = []  # [representative, count]
    for v in values:
        for g in groups:
            if abs(v - g[0]) <= eps:
                g[1] += 1
                break
        else:
            groups.append([v, 1])
    return [(g[0], int(g[1])) for g in groups]


def _count_prefix(n: int) -> str:
    return f"{n}X " if n > 1 else ""


def hole_text(diameters_mm: Sequence[float], *, show_inch: bool, eps: float = EPS_COINCIDE) -> str:
    """``Ø6.35 THRU`` / ``4X Ø6.35 THRU``; mixed diameters = one line per
    diameter group (first-appearance order, joined by a newline)."""
    lines = []
    for d, n in _group(diameters_mm, eps):
        line = f"{_count_prefix(n)}{_DIA}{fmt_mm(d)} THRU"
        if show_inch:
            line += f' ({_DIA}{fmt_in(d)}")'
        lines.append(line)
    return "\n".join(lines)


def arc_text(r_mm: float, *, show_inch: bool) -> str:
    """``R3.175`` (inch alt: ``R3.175 (R.125")``)."""
    s = f"R{fmt_mm(r_mm)}"
    if show_inch:
        s += f' (R{fmt_in(r_mm)}")'
    return s


def autotext(
    callout: Callout,
    resolved: Sequence[ResolvedTarget],
    *,
    show_inch: bool,
    eps: float = EPS_COINCIDE,
) -> str:
    """Auto text for ``callout`` from its resolved arrow targets.

    Zero RESOLVED targets (free note / all orphans) -> ``callout.text`` UNCHANGED.
    The callout's ``kind`` drives the format and is never changed here:
    ``hole`` -> ``hole_text`` over resolved circles; ``arc`` -> ``[nX ]R..``
    per radius group; ``line`` -> keeps non-blank text, else ``LINE_PRESETS[0]``
    (so a regenerate never clobbers a chosen preset); ``point`` / ``free`` ->
    unchanged. A kind whose resolved targets contain no matching geometry also
    returns the text unchanged.
    """
    if callout.kind == "region":
        return callout.text if callout.text.strip() else REGION_PRESETS[0]
    live = [r for r in resolved if r.ok and r.geom is not None]
    if not live:
        return callout.text
    if callout.kind == "hole":
        dias = [2.0 * r.geom.r for r in live if isinstance(r.geom, Circ)]
        return hole_text(dias, show_inch=show_inch, eps=eps) if dias else callout.text
    if callout.kind == "arc":
        radii = [r.geom.r for r in live if isinstance(r.geom, Arc)]
        if not radii:
            return callout.text
        return "\n".join(
            f"{_count_prefix(n)}{arc_text(rv, show_inch=show_inch)}" for rv, n in _group(radii, eps)
        )
    if callout.kind == "line":
        return callout.text if callout.text.strip() else LINE_PRESETS[0]
    return callout.text


# --- inch alternates on HAND-EDITED text (additive helper, CONTRACTS section 6) ---
# Only "marked" numbers are converted: Ø<n>, R<n> (optionally followed by mm) and
# <n>mm / <n> mm. Bare numbers, counts (4X) and angles (90°) are never touched.
_NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
_ALT_RE = re.compile(r' \((?:\u00d8|R)?-?\d*\.\d+"\)')
_MARKED_RE = re.compile(
    rf"(?P<dia>\u00d8)(?P<dn>{_NUM})(?P<dmm>\s?mm\b)?"
    rf"|(?<![A-Za-z])(?P<rad>R)(?P<rn>{_NUM})(?P<rmm>\s?mm\b)?"
    rf"|(?<![\w.])(?P<mn>{_NUM})(?P<mmm>\s?mm\b)"
)


def apply_inch_alts(text: str, show_inch: bool) -> str:
    """Add (``show_inch``) or strip our ``(Ø.250")``-style alternates on a
    manually edited note. Always strips first, so it is idempotent and refreshes
    alternates whose number the user changed. ``Ø6.35`` -> ``Ø6.35 (Ø.250")``,
    ``R3.175`` -> ``R3.175 (R.125")``, ``6.35mm`` -> ``6.35mm (.250")``."""
    base = _ALT_RE.sub("", text)
    if not show_inch:
        return base

    def alt(m: re.Match[str]) -> str:
        if m.group("dia"):
            val, prefix = m.group("dn"), "\u00d8"
        elif m.group("rad"):
            val, prefix = m.group("rn"), "R"
        else:
            val, prefix = m.group("mn"), ""
        return f'{m.group(0)} ({prefix}{fmt_in(float(val))}")'

    return _MARKED_RE.sub(alt, base)


_SANITIZE_MAP = {
    "\u2300": "\u00d8",  # DIAMETER SIGN -> Ø
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2192": "->",
}


def sanitize_winansi(text: str) -> tuple[str, int]:
    """Make ``text`` safe for standard Helvetica (cp1252 / WinAnsi).

    ``⌀``->``Ø``, ``≤``->``<=``, ``≥``->``>=``, ``→``->``->``; any other
    non-cp1252 character -> ``?``. Returns ``(clean, n)`` where ``n`` counts the
    characters that were substituted (mapped or ``?``).
    """
    out: list[str] = []
    n = 0
    for ch in text:
        if ch in _SANITIZE_MAP:
            out.append(_SANITIZE_MAP[ch])
            n += 1
            continue
        try:
            ch.encode("cp1252")
        except UnicodeEncodeError:
            out.append("?")
            n += 1
        else:
            out.append(ch)
    return "".join(out), n

