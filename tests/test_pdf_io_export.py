"""A1 gate 9 — pdf_io.export_pdf (ADR-038f/g, ADR-039f/h/k).

All PDFs are written with ``deterministic=True`` (uncompressed streams) so the
content stream can be parsed. World coordinates appear raw in the stream (the
world drawing sits under one ``cm``); paper-mm items sit after ``Q``.
Text is WinAnsi: ``Ø`` is the octal escape ``\\330`` and parentheses in a
string are escaped ``\\(`` ``\\)``.
"""
import copy
import re
from datetime import date

import ezdxf
import pytest

from annotate.model import AnnotationSet, Arrow, Callout
from dxf_io import export
from geometry.entities import Arc, Circ, Dogbone, PassThrough, PointEnt, Pt, Seg, Side, TextEnt
from model.state import ModelState
from pdf_io.export_pdf import (
    MARGIN_MM,
    PAGE_MM,
    TITLE_H_MM,
    PRINT_PALETTE,
    export_pdf,
    plan_layout,
    scale_label_for,
)

TODAY = date(2026, 11, 27)


# ----------------------------------------------------------------- helpers


def _state(prims, **kw):
    return ModelState(primitives=list(prims), next_seq=1, **kw)


def _co(cid, text, pos, color=0, arrows=(), kind="hole", auto=False):
    return Callout(cid, kind, text, auto, pos, color, tuple(arrows))


def _pdf(tmp_path, state, aset=None, name="o.pdf", **kw):
    kw.setdefault("title", "part")
    kw.setdefault("deterministic", True)
    kw.setdefault("today", TODAY)
    out = tmp_path / name
    res = export_pdf(state, aset if aset is not None else AnnotationSet(), out, **kw)
    return res, out


def _raw(path) -> str:
    return path.read_bytes().decode("latin-1")


def _stream(path) -> str:
    raw = _raw(path)
    i = raw.index("stream\n") + len("stream\n")
    j = raw.index("\nendstream", i)
    return raw[i:j]


_STR = re.compile(r"\((?:\\.|[^\\)])*\)")


def _ops(stream: str):
    """[(operator, [float operands])] with string literals blanked."""
    tokens = _STR.sub("()", stream).split()
    out, nums = [], []
    for t in tokens:
        try:
            nums.append(float(t))
            continue
        except ValueError:
            pass
        if t.startswith("[") or t.endswith("]") or t.startswith("/") or t == "()":
            continue  # dash arrays, font names, blanked strings: not operators
        out.append((t, nums))
        nums = []
    return out


def _world_ops(path):
    """Operators of the world drawing only (between the world cm and Q)."""
    s = _stream(path)
    # world block starts at the "q" and ends at the first "\nQ\n"
    i = s.index("\nq\n")
    j = s.index("\nQ\n", i)
    return _ops(s[i:j])


def _media_box(path):
    m = re.search(r"/MediaBox \[ ([\d. ]+) \]", _raw(path))
    x0, y0, x1, y1 = (float(v) for v in m.group(1).split())
    return x1 - x0, y1 - y0


def _rect_state():
    return _state(
        [
            Seg("L1", Pt(0, 0), Pt(100, 0)),
            Seg("L2", Pt(100, 0), Pt(100, 60)),
            Circ("C1", Pt(50, 30), 5.0),
            Arc("A1", Pt(20, 20), 8.0, 300.0, 60.0),
            PointEnt("P1", Pt(10, 50)),
        ]
    )


# ------------------------------------------------------------------ basics


def test_pdf_io_writes_one_page_pdf(tmp_path):
    res, out = _pdf(tmp_path, _rect_state())
    assert res.written is True and res.page == "letter"
    raw = out.read_bytes()
    assert raw.startswith(b"%PDF")
    assert raw.rstrip().endswith(b"%%EOF")
    assert re.search(rb"/Count 1\b", raw)
    assert not list(tmp_path.glob("*.tmp"))


def test_pdf_io_strokes_one_of_each_primitive_kind(tmp_path):
    res, out = _pdf(tmp_path, _rect_state(), show_title_block=False)
    ops = _world_ops(out)
    pts = [(op, args) for op, args in ops]

    def has_move_line(x0, y0, x1, y1, tol=1e-3):
        for (op1, a1), (op2, a2) in zip(pts, pts[1:]):
            if op1 == "m" and op2 == "l" and len(a1) == 2 and len(a2) == 2:
                if all(abs(u - v) <= tol for u, v in zip(a1 + a2, [x0, y0, x1, y1])):
                    return True
        return False

    assert has_move_line(0, 0, 100, 0)  # LINE
    assert has_move_line(100, 0, 100, 60)  # LINE
    # CIRCLE: starts at (cx+r, cy) and is closed by 4 curves
    ci = next(i for i, (op, a) in enumerate(pts) if op == "m" and abs(a[0] - 55) < 1e-3 and abs(a[1] - 30) < 1e-3)
    assert [op for op, _ in pts[ci + 1: ci + 5]] == ["c", "c", "c", "c"]
    # ARC: starts at the 300 degree point (24, 13.0718)
    assert any(op == "m" and abs(a[0] - 24.0) < 1e-3 and abs(a[1] - 13.0718) < 1e-3 for op, a in pts)
    # POINT: a crosshair of two short strokes centred on (10, 50)
    horiz = [a for (op1, a1), (op2, a2) in zip(pts, pts[1:]) if op1 == "m" and op2 == "l"
             for a in [a1 + a2] if abs(a[1] - 50) < 1e-4 and abs(a[3] - 50) < 1e-4 and abs((a[0] + a[2]) / 2 - 10) < 1e-4]
    vert = [a for (op1, a1), (op2, a2) in zip(pts, pts[1:]) if op1 == "m" and op2 == "l"
            for a in [a1 + a2] if abs(a[0] - 10) < 1e-4 and abs(a[2] - 10) < 1e-4 and abs((a[1] + a[3]) / 2 - 50) < 1e-4]
    assert horiz and vert


def _arc_xs(path):
    xs = []
    for op, args in _world_ops(path):
        if op == "m":
            xs.append(args[0])
        elif op == "c":
            xs += args[0::2]
    return xs


def test_pdf_io_arc_with_end_before_start_sweeps_the_correct_side(tmp_path):
    # 300 -> 60 degrees CCW passes through 0 degrees: right-hand side only (x >= r cos 60)
    st = _state([Arc("A", Pt(0, 0), 10.0, 300.0, 60.0)])
    _res, out = _pdf(tmp_path, st, show_title_block=False)
    xs = _arc_xs(out)
    assert xs and min(xs) >= 4.9 and max(xs) >= 9.9
    # the complementary arc 60 -> 300 passes through 180 degrees: left side
    st2 = _state([Arc("B", Pt(0, 0), 10.0, 60.0, 300.0)])
    _res, out2 = _pdf(tmp_path, st2, name="o2.pdf", show_title_block=False)
    xs2 = _arc_xs(out2)
    assert min(xs2) <= -9.9 and max(xs2) <= 5.1


def test_pdf_io_arc_with_zero_sweep_is_a_full_circle(tmp_path):
    st = _state([Arc("A", Pt(0, 0), 10.0, 90.0, 90.0)])
    _res, out = _pdf(tmp_path, st, show_title_block=False)
    xs = _arc_xs(out)
    assert min(xs) <= -9.9 and max(xs) >= 9.9


# --------------------------------------------------------------------- text


def test_pdf_io_note_text_is_winansi_with_escapes_and_ordinal_tag(tmp_path):
    st = _rect_state()
    a = AnnotationSet(
        [_co("c1", '4X \u00d86.35 THRU (\u00d8.250")', Pt(60, 50), arrows=[Arrow("C1", "circle")])],
        next_seq=2,
    )
    res, out = _pdf(tmp_path, st, a)
    raw = out.read_bytes()
    text = raw.decode("latin-1")
    assert b"\xc3\x98" not in raw  # not UTF-8 for O-slash
    assert '(4X \\3306.35 THRU \\(\\330.250"\\))' in text  # ASCII + \330 + escaped parens
    assert "(#1)" in text  # ordinal tag
    assert res.warnings == []


def test_pdf_io_degree_symbol_is_octal_260(tmp_path):
    a = AnnotationSet([_co("c1", "V 90\u00b0", Pt(60, 50), kind="line")], next_seq=2)
    _res, out = _pdf(tmp_path, _rect_state(), a)
    assert "(V 90\\260)" in _raw(out)


def test_pdf_io_mtext_diameter_sign_sanitised_no_zapfdingbats(tmp_path):
    st = _state([Seg("L", Pt(0, 0), Pt(50, 0)), TextEnt("T1", Pt(5, 10), "DIA \u2300 6.35 \u2264 7 \u2192 x")])
    res, out = _pdf(tmp_path, st)
    raw = _raw(out)
    assert "ZapfDingbats" not in raw and "/Symbol" not in raw
    assert "(DIA \\330 6.35 <= 7 -> x)" in raw
    assert any("character" in w and "replaced" in w for w in res.warnings)


def test_pdf_io_multiline_note_and_mtext(tmp_path):
    st = _state([Seg("L", Pt(0, 0), Pt(80, 0)), TextEnt("T1", Pt(5, 30), "first\nsecond")])
    a = AnnotationSet([_co("c1", "2X \u00d86\n\u00d88 THRU", Pt(40, 20))], 2)
    _res, out = _pdf(tmp_path, st, a)
    raw = _raw(out)
    for needle in ("(first)", "(second)", "(2X \\3306)", "(\\3308 THRU)"):
        assert needle in raw


# ----------------------------------------------------------------- warnings


def test_pdf_io_warnings_orphan_empty_passthrough_sanitized(tmp_path):
    st = _state(
        [Seg("L", Pt(0, 0), Pt(100, 0)), Circ("C1", Pt(50, 30), 5.0), PassThrough("S1", "SPLINE"), PassThrough("S2", "SPLINE")]
    )
    a = AnnotationSet(
        [
            _co("c1", "OK", Pt(10, 20), arrows=[Arrow("C1", "circle"), Arrow("gone", "circle"), Arrow("gone2", "line")]),
            _co("c2", "", Pt(30, 20), arrows=[Arrow("gone", "circle")]),  # empty: omitted, orphans not counted
            _co("c3", "   ", Pt(30, 30)),  # whitespace-only counts as empty
            _co("c4", "bad \u2603 \u4e2d", Pt(60, 20)),
        ],
        5,
    )
    res, out = _pdf(tmp_path, st, a)
    assert res.written
    joined = "\n".join(res.warnings)
    assert "2 orphan arrow(s)" in joined
    assert "2 empty-text callout(s)" in joined
    assert "2 unsupported entities (PassThrough)" in joined
    assert "2 character(s)" in joined  # snowman + CJK
    raw = _raw(out)
    assert "(#1)" in raw and "(#4)" in raw  # ordinals keep LIST order even when #2/#3 are omitted
    assert "(#2)" not in raw and "(#3)" not in raw
    assert "bad ? ?" in raw.replace("\\", "")  # sanitised text drawn


def test_pdf_io_no_warnings_on_clean_input(tmp_path):
    res, _out = _pdf(tmp_path, _rect_state())
    assert res.warnings == []


# ------------------------------------------------------- fold = exported DXF


def _fold_state():
    arc = Arc("arc1", Pt(46.12253, 50.39427), 1.5875, 45.0, 225.0)
    db = Dogbone(
        db_id="db1", apex=Pt(45.0, 51.5168), center=Pt(46.12253, 50.39427), r=1.5875,
        side=Side(-1), edge1_eid="e1", edge2_eid="e2", arc=arc,
    )
    fold = Seg("F1", Pt(40.0, 51.2634), Pt(0.0, 51.2634))
    contour = Seg("C1", Pt(0.0, 80.0), Pt(100.0, 80.0))
    return ModelState(primitives=[fold, contour, arc], dogbones=[db], fold_eids={"F1"}, next_seq=2)


def test_pdf_io_late_designated_fold_is_trimmed_exactly_like_the_exported_dxf(tmp_path):
    state = _fold_state()
    out_dxf = tmp_path / "out.dxf"
    export(state, {"$ACADVER": "AC1015", "$INSUNITS": 4}, out_dxf)
    doc = ezdxf.readfile(str(out_dxf))
    fold = [e for e in doc.modelspace().query("LINE") if e.dxf.layer == "FOLD_LINES"]
    assert len(fold) == 1
    dxf_ends = sorted([fold[0].dxf.start.x, fold[0].dxf.end.x])
    assert abs(dxf_ends[1] - 40.0) > 0.5  # the fold really was trimmed in the DXF

    res, out = _pdf(tmp_path, state)
    assert res.written
    ops = _world_ops(out)
    ends = None
    for (op1, a1), (op2, a2) in zip(ops, ops[1:]):
        if op1 == "m" and op2 == "l" and abs(a1[1] - 51.2634) < 1e-3 and abs(a2[1] - 51.2634) < 1e-3:
            ends = sorted([a1[0], a2[0]])
    assert ends is not None, "fold line not found in the PDF stream"
    assert abs(ends[0] - dxf_ends[0]) < 1e-3 and abs(ends[1] - dxf_ends[1]) < 1e-3
    # folds are dashed, other geometry is not: the dash operator precedes the fold stroke
    assert re.search(r"\[[\d. ]+\] 0 d\s+n [\d.]+ 51\.2634 m", _stream(out))


def test_pdf_io_watermark_mtext_is_filtered_like_the_dxf(tmp_path):
    st = _state([Seg("L", Pt(0, 0), Pt(50, 0)), TextEnt("W", Pt(5, 5), "SOLIDWORKS Educational Product."), TextEnt("K", Pt(5, 20), "KEEP ME")])
    _r, out = _pdf(tmp_path, st)
    raw = _raw(out)
    assert "KEEP ME" in raw and "SOLIDWORKS" not in raw
    _r, out2 = _pdf(tmp_path, st, name="wm.pdf", remove_watermark=False)
    assert "SOLIDWORKS" in _raw(out2)


# -------------------------------------------------------------------- layout


@pytest.mark.parametrize("page", sorted(PAGE_MM))
@pytest.mark.parametrize("landscape", [False, True])
def test_pdf_io_layout_legend_directly_above_title_no_overlap(page, landscape):
    cw, ch = (200.0, 100.0) if landscape else (100.0, 200.0)
    for n in (1, 3, 8, 9, 16, 17, 24, 25, 100):
        lay = plan_layout(page, cw, ch, n)
        assert lay.landscape is landscape
        assert lay.legend_cols == (3 if landscape else 2)
        pw, ph = PAGE_MM[page]
        if landscape:
            pw, ph = ph, pw
        assert (lay.page_w, lay.page_h) == (pw, ph)
        tx0, ty0, tx1, ty1 = lay.title_rect
        lx0, ly0, lx1, ly1 = lay.legend_rect
        fx0, fy0, fx1, fy1 = lay.fit_rect
        assert (tx0, ty0, tx1) == (MARGIN_MM, MARGIN_MM, pw - MARGIN_MM)
        assert abs((ty1 - ty0) - TITLE_H_MM) < 1e-9
        assert ly0 >= ty1 - 1e-9  # legend sits ON the title block, never inside it
        assert abs(ly0 - ty1) < 1e-9  # ...directly
        assert fy0 >= ly1 - 1e-9  # fit rect starts above the legend
        assert abs(fy0 - ly1) < 1e-9
        assert abs(fy1 - (ph - MARGIN_MM)) < 1e-9 and fx0 == MARGIN_MM and fx1 == pw - MARGIN_MM
        rows = min(8, -(-n // lay.legend_cols))
        assert lay.legend_rows == rows
        assert abs((ly1 - ly0) - (rows * 4.5 + 4.0)) < 1e-9
        assert fy1 - fy0 > 0


def test_pdf_io_layout_flags_remove_bands():
    both_off = plan_layout("letter", 200, 100, 5, show_legend=False, show_title_block=False)
    assert both_off.legend_rect is None and both_off.title_rect is None
    assert both_off.fit_rect == (MARGIN_MM, MARGIN_MM, 279.4 - MARGIN_MM, 215.9 - MARGIN_MM)
    only_title = plan_layout("letter", 200, 100, 5, show_legend=False)
    assert only_title.legend_rect is None and only_title.fit_rect[1] == MARGIN_MM + TITLE_H_MM
    only_legend = plan_layout("letter", 200, 100, 5, show_title_block=False)
    assert only_legend.title_rect is None and only_legend.legend_rect[1] == MARGIN_MM
    no_notes = plan_layout("letter", 200, 100, 0)
    assert no_notes.legend_rect is None  # nothing to list


def test_pdf_io_layout_unknown_page_raises(tmp_path):
    with pytest.raises(ValueError):
        plan_layout("legal", 1, 1, 0)
    with pytest.raises(ValueError):
        export_pdf(_rect_state(), AnnotationSet(), tmp_path / "x.pdf", title="t", page="legal")
    assert not (tmp_path / "x.pdf").exists()


def _strip_rects(path):
    """Stroke-only rectangles drawn in paper mm (legend + title borders)."""
    s = _stream(path)
    tail = s[s.index("\nQ\n"):]
    return [tuple(float(v) for v in m.groups()) for m in re.finditer(r"n ([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re S", tail)]


def _wide_state():
    return _state([Seg("L1", Pt(0, 0), Pt(200, 0)), Seg("L2", Pt(200, 0), Pt(200, 100)), Seg("L3", Pt(200, 100), Pt(0, 100))])


def _tall_state():
    return _state([Seg("L1", Pt(0, 0), Pt(100, 0)), Seg("L2", Pt(100, 0), Pt(100, 200)), Seg("L3", Pt(100, 200), Pt(0, 200))])


def _many(n, region=(10.0, 10.0)):
    return AnnotationSet(
        [_co(f"c{i + 1}", f"NOTE NUMBER {i + 1}", Pt(region[0] + (i % 5) * 20.0, region[1] + (i // 5) * 12.0), color=i % 8)
         for i in range(n)],
        next_seq=n + 1,
    )


@pytest.mark.parametrize("make,landscape", [(_wide_state, True), (_tall_state, False)])
def test_pdf_io_drawn_legend_and_title_strips_do_not_overlap(tmp_path, make, landscape):
    res, out = _pdf(tmp_path, make(), _many(10))
    w, h = _media_box(out)
    assert (w > h) is landscape
    rects = _strip_rects(out)
    assert len(rects) == 2  # legend border + title border
    legend = next(r for r in rects if r[3] != TITLE_H_MM)
    title = next(r for r in rects if abs(r[3] - TITLE_H_MM) < 1e-6)
    assert legend[1] >= title[1] + title[3] - 1e-6  # legend entirely above the title strip
    cols = 3 if landscape else 2
    rows = -(-10 // cols)
    assert abs(legend[3] - (rows * 4.5 + 4.0)) < 1e-6
    st = _stream(out)
    assert "(Scale " in st and ("(part)" in st)


def test_pdf_io_legend_overflow_plus_n_more_for_25_callouts(tmp_path):
    # landscape: 3 cols x 8 rows = 24 cells -> 23 entries + "+2 more"
    _r, out = _pdf(tmp_path, _wide_state(), _many(25))
    st = _stream(out)
    assert "(+2 more)" in st
    assert "(#23)" in st and st.count("(#24)") == 1  # #24 is the note-box tag only, not a legend entry
    # portrait: 2 cols x 8 rows = 16 cells -> 15 entries + "+10 more"
    _r, out2 = _pdf(tmp_path, _tall_state(), _many(25), name="p.pdf")
    st2 = _stream(out2)
    assert "(+10 more)" in st2
    # exactly at capacity: no overflow marker
    _r, out3 = _pdf(tmp_path, _wide_state(), _many(24), name="e.pdf")
    assert "more)" not in _stream(out3)


def test_pdf_io_legend_truncates_by_measured_width_with_ascii_ellipsis(tmp_path):
    a = AnnotationSet([_co("c1", "LONG " + "W" * 120, Pt(20, 20))], 2)
    _r, out = _pdf(tmp_path, _wide_state(), a)
    st = _stream(out)
    m = re.findall(r"\((LONG W+\.\.\.)\)", st)
    assert len(m) == 1  # legend entry truncated + ellipsis...
    assert ("(LONG " + "W" * 120 + ")") in st  # ...while the note itself is complete


def test_pdf_io_both_flags_off_removes_both_bands(tmp_path):
    res, out = _pdf(tmp_path, _wide_state(), _many(3), show_legend=False, show_title_block=False)
    st = _stream(out)
    assert _strip_rects(out) == []
    assert "(Scale" not in st and "Units mm" not in st
    assert "(#1)" in st  # note tags still drawn on the notes
    _r, out2 = _pdf(tmp_path, _wide_state(), _many(3), name="l.pdf", show_title_block=False)
    assert len(_strip_rects(out2)) == 1
    _r, out3 = _pdf(tmp_path, _wide_state(), _many(3), name="t.pdf", show_legend=False)
    rects = _strip_rects(out3)
    assert len(rects) == 1 and abs(rects[0][3] - TITLE_H_MM) < 1e-6


def test_pdf_io_title_block_contents(tmp_path):
    res, out = _pdf(tmp_path, _wide_state(), title="Bracket \u00d8 plate")
    st = _stream(out)
    assert "(Bracket \\330 plate)" in st
    assert "(Date 2026-11-27)" in st and "(Units mm)" in st
    assert f"(Scale {res.scale_label} \\(fit\\))" in st


@pytest.mark.parametrize("page", sorted(PAGE_MM))
def test_pdf_io_mediabox_per_page_size_and_orientation(tmp_path, page):
    pw, ph = PAGE_MM[page]
    _r, out = _pdf(tmp_path, _tall_state(), page=page)
    w, h = _media_box(out)
    assert abs(w - pw * 72 / 25.4) < 0.01 and abs(h - ph * 72 / 25.4) < 0.01
    _r, out2 = _pdf(tmp_path, _wide_state(), name="w.pdf", page=page)
    w2, h2 = _media_box(out2)
    assert abs(w2 - ph * 72 / 25.4) < 0.01 and abs(h2 - pw * 72 / 25.4) < 0.01


def test_pdf_io_mediabox_pinned_letter_a4_tabloid_a3_points(tmp_path):
    expect = {"letter": (612.0, 792.0), "a4": (595.28, 841.89), "tabloid": (792.0, 1224.0), "a3": (841.89, 1190.55)}
    for page, (w, h) in expect.items():
        _r, out = _pdf(tmp_path, _tall_state(), name=f"{page}.pdf", page=page)
        gw, gh = _media_box(out)
        assert abs(gw - w) < 0.02 and abs(gh - h) < 0.02, page


# --------------------------------------------------------------- scale label


def test_pdf_io_scale_label_for_unit_cases():
    assert scale_label_for(0.4) == "1:2.5"
    assert scale_label_for(2.5) == "2.5:1"
    assert scale_label_for(1.0) == "1:1"
    assert scale_label_for(1.0004) == "1:1" and scale_label_for(0.9996) == "1:1"
    assert scale_label_for(1.0 / 8.1) == "1:8.1"
    assert scale_label_for(1.0 / 1234.0) == "1:1230"
    assert scale_label_for(18.14) == "18.1:1"
    assert scale_label_for(0.5) == "1:2"


def test_pdf_io_scale_label_reduce_enlarge_and_unity(tmp_path):
    big = _state([Seg("a", Pt(0, 0), Pt(1000, 0)), Seg("b", Pt(0, 0), Pt(0, 1000)), Seg("c", Pt(1000, 0), Pt(1000, 1000))])
    r_big, out = _pdf(tmp_path, big, show_title_block=False)
    assert re.fullmatch(r"1:\d+(\.\d+)?", r_big.scale_label) and r_big.scale_label != "1:1"
    tiny = _state([Seg("a", Pt(0, 0), Pt(10, 0)), Seg("b", Pt(0, 0), Pt(0, 10)), Seg("c", Pt(10, 0), Pt(10, 10))])
    r_tiny, _ = _pdf(tmp_path, tiny, name="t.pdf", show_title_block=False)
    assert re.fullmatch(r"\d+(\.\d+)?:1", r_tiny.scale_label) and r_tiny.scale_label != "1:1"
    # unity: square part sized so the fit scale is exactly 1 on landscape Letter, no bands
    side = (215.9 - 2 * MARGIN_MM) / 1.06
    sq = _state([Seg("a", Pt(0, 0), Pt(side, 0)), Seg("b", Pt(0, 0), Pt(0, side)), Seg("c", Pt(side, 0), Pt(side, side))])
    r_one, out1 = _pdf(tmp_path, sq, name="u.pdf", show_legend=False, show_title_block=False)
    assert r_one.scale_label == "1:1"
    # label is echoed in the title block
    r_tb, out_tb = _pdf(tmp_path, big, name="tb.pdf")
    assert f"Scale {r_tb.scale_label} \\(fit\\)" in _stream(out_tb)


# --------------------------------------------------- empty / purity / determinism


def test_pdf_io_empty_geometry_is_not_written(tmp_path):
    out = tmp_path / "e.pdf"
    res = export_pdf(ModelState(), AnnotationSet(), out, title="t")
    assert res.written is False and not out.exists()
    assert any("nothing to draw" in w for w in res.warnings)
    only_pass = _state([PassThrough("S", "SPLINE")])
    res = export_pdf(only_pass, AnnotationSet(), out, title="t")
    assert res.written is False and not out.exists()
    assert any("PassThrough" in w for w in res.warnings)
    # watermark-only drawing is empty once the watermark is removed
    wm = _state([TextEnt("W", Pt(0, 0), "For Instructional Use Only.")])
    res = export_pdf(wm, AnnotationSet(), out, title="t", remove_watermark=True)
    assert res.written is False and not out.exists()


def test_pdf_io_deterministic_runs_are_byte_identical(tmp_path):
    a = AnnotationSet([_co("c1", "4X \u00d86.35 THRU", Pt(60, 50), arrows=[Arrow("C1", "circle")])], 2)
    _r1, o1 = _pdf(tmp_path, _rect_state(), a, name="1.pdf")
    _r2, o2 = _pdf(tmp_path, _rect_state(), a, name="2.pdf")
    assert o1.read_bytes() == o2.read_bytes()


def test_pdf_io_is_read_only_on_state_and_aset(tmp_path):
    st = _fold_state()
    st.primitives.append(TextEnt("W", Pt(5, 5), "SOLIDWORKS Educational Product."))
    a = AnnotationSet(
        [_co("c1", "note", Pt(10, 10), arrows=[Arrow("F1", "line", 0.3), Arrow("zz", "circle")])], 2, 1.5, True
    )
    st0, a0 = copy.deepcopy(st), copy.deepcopy(a)
    _res, _out = _pdf(tmp_path, st, a)
    assert st == st0 and a == a0
    assert st.fold_eids == {"F1"}  # fold NOT trimmed in the working model
    assert any(isinstance(e, TextEnt) and e.eid == "W" for e in st.primitives)  # watermark still there


def test_pdf_io_highlight_uses_the_callout_print_colour(tmp_path):
    a = AnnotationSet([_co("c1", "X", Pt(60, 50), color=2, arrows=[Arrow("C1", "circle")])], 2)
    _r, out = _pdf(tmp_path, _rect_state(), a)
    r, g, b = PRINT_PALETTE[2]

    def fmt(v):
        return f"{v:.3f}".rstrip("0").rstrip(".").lstrip("0") or "0"

    want = " ".join(fmt(v) for v in (r, g, b)) + " RG"
    assert want in _stream(out)
    assert len(PRINT_PALETTE) == 8 and len(set(PRINT_PALETTE)) == 8
