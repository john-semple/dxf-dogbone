"""Letters mode in the PDF (ADR-040): no leader/arrowhead, letter text, legend,
content bbox, determinism. Streams are uncompressed (``deterministic=True``)."""
import re
from datetime import date

import pytest

import pdf_io.export_pdf as epdf
from annotate.letters import FONT_SCALE, letter_position
from annotate.model import AnnotationSet, Arrow, Callout
from annotate.resolve import ResolvedTarget, text_height
from geometry.entities import Circ, PointEnt, Pt, Seg
from model.state import ModelState
from pdf_io.export_pdf import export_pdf

TODAY = date(2026, 11, 27)
RECT = [
    Seg("L1", Pt(0, 0), Pt(100, 0)),
    Seg("L2", Pt(100, 0), Pt(100, 60)),
    Seg("L3", Pt(100, 60), Pt(0, 60)),
    Seg("L4", Pt(0, 60), Pt(0, 0)),
]
PRIMS = RECT + [Circ("C1", Pt(30, 30), 4.0), Circ("C2", Pt(60, 30), 4.0)]
ARROWS = (Arrow("C1", "circle"), Arrow("C2", "circle"))


def _co(cid="c1", style="letters", tag=None, arrows=ARROWS, pos=Pt(40.0, 52.0), text="2X D8", color=0):
    return Callout(cid, "hole", text, False, pos, color, tuple(arrows), style, tag)


def _pdf(tmp_path, aset, prims=PRIMS, name="o.pdf", **kw):
    out = tmp_path / name
    res = export_pdf(ModelState(primitives=list(prims), next_seq=1), aset, out,
                     title="part", deterministic=True, today=TODAY, **kw)
    assert res.written
    return res, out


def _stream(path) -> str:
    raw = path.read_bytes().decode("latin-1")
    i = raw.index("stream\n") + len("stream\n")
    return raw[i:raw.index("\nendstream", i)]


_STR = re.compile(r"\((?:\\.|[^\\)])*\)")


def _opcount(stream: str, op: str) -> int:
    toks = _STR.sub("()", stream).split()
    return sum(1 for t in toks if t == op)


def test_pdf_letters_no_leader_stroke_and_no_arrowhead(tmp_path):
    _, arrow_pdf = _pdf(tmp_path, AnnotationSet(callouts=[_co(style="arrow")]), name="a.pdf")
    _, letters_pdf = _pdf(tmp_path, AnnotationSet(callouts=[_co(style="letters")]), name="l.pdf")
    sa, sl = _stream(arrow_pdf), _stream(letters_pdf)
    # the arrow version has one extra stroked line + one extra filled path PER target
    assert _opcount(sa, "S") - _opcount(sl, "S") == 2
    assert _opcount(sa, "f*") - _opcount(sl, "f*") == 2   # the arrowhead triangles


def test_pdf_letters_letter_text_per_target_corner_tag_and_legend(tmp_path):
    _, p = _pdf(tmp_path, AnnotationSet(callouts=[_co()]))
    s = _stream(p)
    # 2 target letters + the note-box corner tag + 1 legend entry
    assert s.count("(A) Tj") == 4
    assert "(#1)" not in s
    _, q = _pdf(tmp_path, AnnotationSet(callouts=[_co(style="arrow")]), name="a.pdf")
    sq = _stream(q)
    assert "(#1) Tj" in sq and "(A) Tj" not in sq


def test_pdf_letters_auto_sequence_by_letters_position_and_custom_tag_winansi(tmp_path):
    aset = AnnotationSet(callouts=[
        _co("c1", style="arrow", text="ONE"),
        _co("c2", tag="F", arrows=(Arrow("C1", "circle"),), text="TWO"),
        _co("c3", arrows=(Arrow("C2", "circle"),), text="THREE"),          # 2nd letters callout -> B
        _co("c4", tag="\u00d8", arrows=(Arrow("C2", "circle"),), text="FOUR"),
    ])
    _, p = _pdf(tmp_path, aset)
    s = _stream(p)
    assert "(#1) Tj" in s
    assert "(F) Tj" in s and "(B) Tj" in s
    assert "(A) Tj" not in s and "(C) Tj" not in s       # auto letters are by POSITION among letters callouts
    assert "(\\330) Tj" in s                              # WinAnsi, not UTF-8
    assert "\xc3\x98" not in p.read_bytes().decode("latin-1")


def test_pdf_letters_legend_entry_uses_the_letter(tmp_path):
    aset = AnnotationSet(callouts=[_co(tag="K")])
    _, p = _pdf(tmp_path, aset)
    s = _stream(p)
    # legend tag is drawn in paper mm after the world block (after the first "Q")
    legend = s[s.index("\nQ\n"):]
    assert "(K) Tj" in legend and "(#1)" not in legend


def test_pdf_letters_content_bbox_includes_the_letter(tmp_path, monkeypatch):
    seen = {}
    real = epdf.plan_layout

    def spy(page, cw, ch, n, **kw):
        seen["w"], seen["h"] = cw, ch
        return real(page, cw, ch, n, **kw)

    monkeypatch.setattr(epdf, "plan_layout", spy)
    prims = RECT + [PointEnt("P", Pt(100, 60))]      # point on the top-right corner
    pt = Arrow("P", "point")
    note = Pt(20.0, 30.0)                            # inside the part: nothing else sticks out
    _pdf(tmp_path, AnnotationSet(callouts=[_co(arrows=(pt,), pos=note, text="X")]), prims=prims)
    h = text_height((0, 0, 100, 60), 1.0)
    spot = letter_position(ResolvedTarget(True, "point", PointEnt("P", Pt(100, 60))), note, h)
    assert spot.x > 100 and spot.y > 60
    # width/height (before the 3 % padding) must reach past the letter's far edge
    pad_scale = 1.0 + 2 * epdf.PAD_FRAC
    assert seen["w"] >= (spot.x + 0.3 * FONT_SCALE * h) * 1.0
    assert seen["w"] > 100 * pad_scale
    assert seen["h"] >= (spot.y + 0.6 * FONT_SCALE * h)
    assert seen["h"] > 60 * pad_scale


def test_pdf_letters_deterministic_byte_identical_and_aset_untouched(tmp_path):
    import copy

    aset = AnnotationSet(callouts=[_co(), _co("c2", tag="F", arrows=(Arrow("C1", "circle"),))])
    snap = copy.deepcopy(aset)
    _, a = _pdf(tmp_path, aset, name="a.pdf")
    _, b = _pdf(tmp_path, aset, name="b.pdf")
    assert a.read_bytes() == b.read_bytes()
    assert aset == snap


def test_pdf_letters_orphan_target_is_omitted_with_the_usual_warning(tmp_path):
    aset = AnnotationSet(callouts=[_co(arrows=(Arrow("C1", "circle"), Arrow("GONE", "circle")))])
    res, p = _pdf(tmp_path, aset)
    assert any("orphan" in w for w in res.warnings)
    assert _stream(p).count("(A) Tj") == 3          # one target letter + corner tag + legend
