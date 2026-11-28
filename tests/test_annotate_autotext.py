"""A1 gate 5 — auto-text goldens, SYMBOLS cp1252, sanitize_winansi table."""
import pytest

from annotate.autotext import (
    LINE_PRESETS,
    MM_PER_IN,
    SYMBOLS,
    arc_text,
    autotext,
    fmt_in,
    fmt_mm,
    hole_text,
    sanitize_winansi,
)
from annotate.model import Arrow, Callout
from annotate.resolve import ResolvedTarget
from geometry.entities import Arc, Circ, PointEnt, Pt, Seg


def test_annotate_fmt_mm_goldens():
    assert fmt_mm(6.35) == "6.35"
    assert fmt_mm(10) == "10"
    assert fmt_mm(10.0) == "10"
    assert fmt_mm(3.175) == "3.175"
    assert fmt_mm(0.5) == "0.5"
    assert fmt_mm(1.23449) == "1.234"
    assert fmt_mm(0.0004) == "0"
    assert fmt_mm(-0.0004) == "0"  # never "-0"
    assert fmt_mm(100.0) == "100"


def test_annotate_fmt_in_goldens():
    assert MM_PER_IN == 25.4
    assert fmt_in(6.35) == ".250"
    assert fmt_in(31.75) == "1.250"
    assert fmt_in(3.175) == ".125"
    assert fmt_in(0.0) == ".000"
    assert fmt_in(25.4) == "1.000"


def test_annotate_hole_text_single_and_counted():
    assert hole_text([6.35], show_inch=False) == "\u00d86.35 THRU"
    assert hole_text([6.35] * 4, show_inch=False) == "4X \u00d86.35 THRU"
    assert hole_text([6.35, 6.3504], show_inch=False) == "2X \u00d86.35 THRU"  # within eps
    assert hole_text([], show_inch=False) == ""


def test_annotate_hole_text_mixed_diameters_one_line_per_group():
    assert hole_text([6.35, 8.0, 6.35, 6.35], show_inch=False) == "3X \u00d86.35 THRU\n\u00d88 THRU"
    assert hole_text([8.0, 6.35], show_inch=False) == "\u00d88 THRU\n\u00d86.35 THRU"  # first-appearance order


def test_annotate_hole_text_inch_alt():
    assert hole_text([6.35], show_inch=True) == '\u00d86.35 THRU (\u00d8.250")'
    assert hole_text([6.35, 6.35], show_inch=True) == '2X \u00d86.35 THRU (\u00d8.250")'
    assert hole_text([6.35, 31.75], show_inch=True) == (
        '\u00d86.35 THRU (\u00d8.250")\n\u00d831.75 THRU (\u00d81.250")'
    )


def test_annotate_arc_text_goldens():
    assert arc_text(3.175, show_inch=False) == "R3.175"
    assert arc_text(10.0, show_inch=False) == "R10"
    assert arc_text(3.175, show_inch=True) == 'R3.175 (R.125")'


def test_annotate_line_presets():
    assert LINE_PRESETS[0].startswith("V-GROOVE")
    assert any(p.startswith("CHAMFER") for p in LINE_PRESETS)
    assert "DEBURR" in LINE_PRESETS and "BEND" in LINE_PRESETS
    for p in LINE_PRESETS:
        p.encode("cp1252")


def test_annotate_symbols_all_cp1252():
    glyphs = [g for g, _tip in SYMBOLS]
    assert glyphs == ["\u00d8", "\u00b0", "\u00b1", "\u00d7", "\u00bd", "\u00bc", "\u00be"]
    assert [t for _g, t in SYMBOLS][0] == "Diameter"
    for g, tip in SYMBOLS:
        assert len(g) == 1 and tip
        g.encode("cp1252")


def _co(kind, text="", n=1):
    arrows = tuple(Arrow(f"e{i}", "circle") for i in range(n))
    return Callout("c1", kind, text, True, Pt(0, 0), 0, arrows)


def _circ(d):
    return ResolvedTarget(True, "circle", Circ("c", Pt(0, 0), d / 2.0))


def test_annotate_autotext_hole_single_counted_mixed_inch():
    assert autotext(_co("hole"), [_circ(6.35)], show_inch=False) == "\u00d86.35 THRU"
    assert autotext(_co("hole"), [_circ(6.35)] * 4, show_inch=False) == "4X \u00d86.35 THRU"
    assert autotext(_co("hole"), [_circ(6.35), _circ(8.0)], show_inch=False) == "\u00d86.35 THRU\n\u00d88 THRU"
    assert autotext(_co("hole"), [_circ(6.35)], show_inch=True) == '\u00d86.35 THRU (\u00d8.250")'


def test_annotate_autotext_skips_orphans_in_count():
    orphan = ResolvedTarget(False, "circle", None)
    got = autotext(_co("hole"), [_circ(6.35), orphan, _circ(6.35)], show_inch=False)
    assert got == "2X \u00d86.35 THRU"


def test_annotate_autotext_arc_and_line_and_point():
    arc = ResolvedTarget(True, "arc", Arc("a", Pt(0, 0), 3.175, 0, 90))
    assert autotext(_co("arc"), [arc], show_inch=False) == "R3.175"
    assert autotext(_co("arc"), [arc, arc], show_inch=False) == "2X R3.175"
    line = ResolvedTarget(True, "line", Seg("l", Pt(0, 0), Pt(1, 0)))
    assert autotext(_co("line", ""), [line], show_inch=False) == LINE_PRESETS[0]
    # a chosen preset / typed note is never clobbered by regeneration
    assert autotext(_co("line", "DEBURR"), [line], show_inch=False) == "DEBURR"
    pt = ResolvedTarget(True, "point", PointEnt("p", Pt(0, 0)))
    assert autotext(_co("point", "CSK"), [pt], show_inch=False) == "CSK"


def test_annotate_autotext_zero_resolved_targets_keeps_text():
    orphan = ResolvedTarget(False, "circle", None)
    assert autotext(_co("free", "hand written"), [], show_inch=False) == "hand written"
    assert autotext(_co("hole", "Ø6.35 THRU"), [orphan, orphan], show_inch=True) == "Ø6.35 THRU"
    assert autotext(_co("hole", "keep me"), [], show_inch=False) == "keep me"
    # kind never changes; a hole callout whose resolved targets are not circles keeps its text
    line = ResolvedTarget(True, "line", Seg("l", Pt(0, 0), Pt(1, 0)))
    assert autotext(_co("hole", "keep"), [line], show_inch=False) == "keep"


@pytest.mark.parametrize(
    "raw,clean,n",
    [
        ("plain ASCII 123", "plain ASCII 123", 0),
        ("\u2300 6.35", "\u00d8 6.35", 1),  # diameter sign -> Ø
        ("a \u2264 b", "a <= b", 1),
        ("a \u2265 b", "a >= b", 1),
        ("x \u2192 y", "x -> y", 1),
        ("\u00d8 \u00b0 \u00b1 \u00d7 \u00bd \u00bc \u00be", "\u00d8 \u00b0 \u00b1 \u00d7 \u00bd \u00bc \u00be", 0),
        ("caf\u00e9 \u20ac", "caf\u00e9 \u20ac", 0),  # cp1252 has e-acute and euro
        ("snow \u2603 man", "snow ? man", 1),
        ("\u4e2d\u6587", "??", 2),
        ("\u2300\u2264\u2265\u2192!", "\u00d8<=>=->!", 4),
        ("line1\nline2", "line1\nline2", 0),
        ("\u0081", "?", 1),  # undefined cp1252 slot
        ("", "", 0),
    ],
)
def test_annotate_sanitize_winansi_table(raw, clean, n):
    got, count = sanitize_winansi(raw)
    assert (got, count) == (clean, n)
    got.encode("cp1252")  # always encodable afterwards


# ---- inch alternates on hand-edited text (apply_inch_alts) ----
def test_annotate_apply_inch_alts_marked_numbers_only():
    from annotate.autotext import apply_inch_alts

    D = "\u00d8"
    assert apply_inch_alts(f"{D}6.35 THRU", True) == f'{D}6.35 ({D}.250") THRU'
    assert apply_inch_alts("R3.175", True) == 'R3.175 (R.125")'
    assert apply_inch_alts("DEPTH 6.35mm", True) == 'DEPTH 6.35mm (.250")'
    assert apply_inch_alts("DEPTH 12.7 mm", True) == 'DEPTH 12.7 mm (.500")'
    # counts, angles, bare numbers, words containing R are untouched
    for s in ("4X 90\u00b0 x 3 DEEP", "DEBURR 3", "CHAMFER 2 x 45\u00b0", "#2"):
        assert apply_inch_alts(s, True) == s


def test_annotate_apply_inch_alts_idempotent_and_reversible():
    from annotate.autotext import apply_inch_alts

    D = "\u00d8"
    src = f"2X {D}8 THRU\nR3.175 and 6.35mm"
    on = apply_inch_alts(src, True)
    assert on.count('"') == 3
    assert apply_inch_alts(on, True) == on          # idempotent
    assert apply_inch_alts(on, False) == src        # exact round trip
    assert apply_inch_alts(src, False) == src
    # a changed number refreshes its alternate
    assert apply_inch_alts(on.replace(f"{D}8 ", f"{D}9 "), True).count(f'{D}.354"') == 1
    # auto-text's own alternates strip cleanly too
    assert apply_inch_alts(f'{D}6.35 THRU ({D}.250")', False) == f"{D}6.35 THRU"
