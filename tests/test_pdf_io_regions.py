"""Pocket regions in the PDF (ADR-041; DoD 5). Streams uncompressed with deterministic=True."""
from __future__ import annotations

import copy
from datetime import date

import pdf_io.export_pdf as epdf
from annotate.letters import FONT_SCALE
from annotate.model import AnnotationSet, Callout
from annotate.resolve import text_height
from geometry.entities import Pt, Seg
from model.state import ModelState
from pdf_io.export_pdf import export_pdf

TODAY = date(2026, 11, 27)
PRIMS = [
    Seg("L1", Pt(0, 0), Pt(100, 0)),
    Seg("L2", Pt(100, 0), Pt(100, 60)),
    Seg("L3", Pt(100, 60), Pt(0, 60)),
    Seg("L4", Pt(0, 60), Pt(0, 0)),
    # internal pocket [20..50] x [15..45]
    Seg("P1", Pt(20, 15), Pt(50, 15)),
    Seg("P2", Pt(50, 15), Pt(50, 45)),
    Seg("P3", Pt(50, 45), Pt(20, 45)),
    Seg("P4", Pt(20, 45), Pt(20, 15)),
]


def _stream(path) -> str:
    raw = path.read_bytes().decode("latin-1")
    i = raw.index("stream\n") + len("stream\n")
    return raw[i : raw.index("\nendstream", i)]


def _region_co(
    cid="c1",
    seeds=(Pt(35.0, 30.0),),
    text="POCKET 3mm DEEP",
    pos=Pt(60.0, 50.0),
    tag=None,
    color=0,
):
    return Callout(
        cid, "region", text, True, pos, color, (), style="letters", tag=tag, seeds=tuple(seeds)
    )


def test_pdf_region_rects_before_strokes_and_alpha_set(tmp_path):
    aset = AnnotationSet(callouts=[_region_co()])
    out = tmp_path / "r.pdf"
    res = export_pdf(
        ModelState(primitives=list(PRIMS), next_seq=1),
        aset,
        out,
        title="part",
        deterministic=True,
        today=TODAY,
    )
    assert res.written and res.warnings == []
    raw = out.read_bytes().decode("latin-1")
    # Fill alpha 0.28 must be declared in graphics state resource
    assert "/ca 0.28" in raw or "/ca .28" in raw or ".28" in raw
    s = _stream(out)
    # Region fill rectangle (re f*) and alpha gs must appear BEFORE the first black stroke (0 0 0 RG ... S)
    first_gs = s.index(" gs\n")
    first_fill = s.index("re f*\n")
    first_black_stroke = s.index("0 0 0 RG")
    assert first_gs < first_fill < first_black_stroke


def test_pdf_region_letter_winansi_and_legend(tmp_path):
    aset = AnnotationSet(
        callouts=[
            _region_co("c1", text="POCKET \u00d86.35", tag=None),
            _region_co("c2", seeds=(Pt(75.0, 30.0),), text="CLEAR", tag="\u00d8"),
        ]
    )
    out = tmp_path / "l.pdf"
    res = export_pdf(
        ModelState(primitives=list(PRIMS), next_seq=1),
        aset,
        out,
        title="part",
        deterministic=True,
        today=TODAY,
    )
    assert res.written
    s = _stream(out)
    # c1 auto letter A (seed + corner tag + legend = 3), c2 WinAnsi Ø tag (seed + corner tag + legend = 3)
    assert s.count("(A) Tj") == 3
    assert s.count("(\\330) Tj") == 3
    assert "POCKET \\3306.35" in s
    legend = s[s.index("\nQ\n") :]
    assert "(A) Tj" in legend and "(\\330) Tj" in legend


def test_pdf_region_content_bbox_includes_seeds(tmp_path, monkeypatch):
    seen = {}
    real = epdf.plan_layout

    def spy(page, cw, ch, n, **kw):
        seen["w"], seen["h"] = cw, ch
        return real(page, cw, ch, n, **kw)

    monkeypatch.setattr(epdf, "plan_layout", spy)
    # Seed right near top-right corner of outer plate so its letter box extends past (100, 60)
    seed = Pt(99.0, 59.0)
    aset = AnnotationSet(callouts=[_region_co(seeds=(seed,), pos=Pt(20.0, 30.0), text="PLATE")])
    out = tmp_path / "bbox.pdf"
    res = export_pdf(
        ModelState(primitives=list(PRIMS), next_seq=1),
        aset,
        out,
        title="part",
        deterministic=True,
        today=TODAY,
    )
    assert res.written
    h = text_height((0, 0, 100, 60), 1.0)
    assert seen["w"] > (seed.x + 0.3 * FONT_SCALE * h) * 1.0
    assert seen["h"] > (seed.y + 0.6 * FONT_SCALE * h) * 1.0


def test_pdf_region_orphan_warning_omitted_and_deterministic(tmp_path):
    aset = AnnotationSet(
        callouts=[
            _region_co("c1", seeds=(Pt(35.0, 30.0), Pt(250.0, 250.0))),  # 1 ok + 1 orphan
        ]
    )
    snap = copy.deepcopy(aset)
    out1 = tmp_path / "d1.pdf"
    out2 = tmp_path / "d2.pdf"
    r1 = export_pdf(
        ModelState(primitives=list(PRIMS), next_seq=1),
        aset,
        out1,
        title="part",
        deterministic=True,
        today=TODAY,
    )
    r2 = export_pdf(
        ModelState(primitives=list(PRIMS), next_seq=1),
        aset,
        out2,
        title="part",
        deterministic=True,
        today=TODAY,
    )
    assert r1.written and r2.written
    assert any("orphan" in w and "region" in w for w in r1.warnings)
    assert _stream(out1).count("(A) Tj") == 3  # 1 valid seed + corner tag + legend (orphan omitted)
    assert out1.read_bytes() == out2.read_bytes()
    assert aset == snap
