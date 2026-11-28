"""A1 manual check: build annotations on the sample and write a PDF.

    python tools/verify_annotate.py [--out PATH] [--page letter|a4|tabloid|a3]

Loads ``samples/base-rectangular-before-AI.DXF``, adds two callouts the way the
UI will (pick -> resolve -> auto-text -> default note position):

  * c1: two holes (BB, BC) in ONE callout  -> ``2X Ø5.1 THRU``
  * c2: one LINE (top edge)                -> V-GROOVE preset

round-trips them through the sidecar writer, exports the PDF and prints the
path + warnings. Human glance (not automated): orientation, colours, ``#n``
tags, legible ``Ø``, arrows land on the features.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from annotate.autotext import LINE_PRESETS, autotext  # noqa: E402
from annotate.model import AnnotationSet, Callout  # noqa: E402
from annotate.resolve import (  # noqa: E402
    box_edge_point,
    default_note_pos,
    geometry_bbox,
    note_box,
    resolve_arrow,
    target_at,
    text_height,
)
from annotate.sidecar import load_sidecar, save_sidecar  # noqa: E402
from dxf_io import load as dxf_load  # noqa: E402
from geometry.entities import Circ, Pt, Seg  # noqa: E402

SAMPLE = ROOT / "samples" / "base-rectangular-before-AI.DXF"
EPS_PICK = 0.5  # world mm; a stand-in for the UI's ~3 px pick radius


def _by_eid(prims, eid):
    return next(e for e in prims if e.eid == eid)


def build_annotations(state) -> AnnotationSet:
    prims = state.primitives
    bbox = geometry_bbox(prims)
    h = text_height(bbox, 1.0)

    def width_fn(s: str) -> float:  # tk/reportlab-free stand-in for note sizing
        return 0.55 * h * len(s)

    aset = AnnotationSet()

    # c1 — two holes, one callout (rim-click each hole, like the UI)
    arrows = []
    for eid in ("BB", "BC"):
        c = _by_eid(prims, eid)
        assert isinstance(c, Circ)
        arrow = target_at(prims, Pt(c.center.x + c.r, c.center.y), EPS_PICK)
        assert arrow is not None and arrow.target_eid == eid, (eid, arrow)
        arrows.append(arrow)
    rts = [resolve_arrow(prims, a) for a in arrows]
    assert all(r.ok for r in rts)
    proto = Callout("c1", "hole", "", True, Pt(0, 0), 0, tuple(arrows))
    text = autotext(proto, rts, show_inch=False)
    shown = Callout("c1", "hole", text, True, Pt(0, 0), 0, tuple(arrows))
    w = note_box(shown, h, width_fn)
    pos = default_note_pos(rts[0], bbox, h, w[2] - w[0])
    aset.callouts.append(Callout("c1", "hole", text, True, pos, 0, tuple(arrows)))

    # c2 — one line (the top edge), V-GROOVE preset
    seg = _by_eid(prims, "8B")
    assert isinstance(seg, Seg)
    mid = Pt((seg.a.x + seg.b.x) / 2.0, (seg.a.y + seg.b.y) / 2.0)
    arrow = target_at(prims, mid, EPS_PICK)
    assert arrow is not None and arrow.target_kind == "line", arrow
    rt = resolve_arrow(prims, arrow)
    assert rt.ok
    line_text = LINE_PRESETS[0].replace("___", "3")
    shown = Callout("c2", "line", line_text, False, Pt(0, 0), 1, (arrow,))
    w = note_box(shown, h, width_fn)
    pos = default_note_pos(rt, bbox, h, w[2] - w[0])
    aset.callouts.append(Callout("c2", "line", line_text, False, pos, 1, (arrow,)))

    aset.next_seq = 3
    return aset


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=None, help="PDF path (default: temp folder)")
    ap.add_argument("--page", default="letter")
    args = ap.parse_args(argv)

    from pdf_io.export_pdf import export_pdf  # lazy: reportlab may be missing

    lr = dxf_load(SAMPLE)
    state = lr.model_state
    aset = build_annotations(state)

    out_dir = Path(tempfile.gettempdir()) / "dxf-dogbone-verify"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out or (out_dir / "verify_annotate.pdf")

    side = out_dir / "verify_annotate.annot.json"
    save_sidecar(side, aset, dxf_path=SAMPLE)
    back = load_sidecar(side, dxf_path=SAMPLE)
    assert back.aset == aset and not back.warnings, back.warnings

    res = export_pdf(state, aset, out, title=SAMPLE.stem, page=args.page)
    print(f"written:     {res.written}")
    print(f"pdf:         {out}")
    print(f"sidecar:     {side}")
    print(f"page/scale:  {res.page} / {res.scale_label} (fit)")
    print(f"callouts:    {[(c.cid, c.text.replace(chr(10), ' | ')) for c in aset.callouts]}")
    if res.warnings:
        print("warnings:")
        for w in res.warnings:
            print(f"  - {w}")
    else:
        print("warnings:    none")
    return 0 if res.written else 1


if __name__ == "__main__":
    raise SystemExit(main())
