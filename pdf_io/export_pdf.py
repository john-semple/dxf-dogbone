"""PDF drawing of the final (dogboned) geometry + machining callouts.

ADR-037e, ADR-038f/g, ADR-039f/h/k; binding brief ``documentation/briefs/ANNOTATE.md``.

* Geometry AND arrow resolution come from ``prepare_export(state, ...)`` on a
  deep copy, so the PDF equals the exported DXF geometry (late-designated
  folds trimmed, watermark MTEXT filtered).
* READ-ONLY on ``state`` and ``aset``.
* All page geometry is computed in millimetres of PAPER; the world drawing is
  placed under one uniform ``translate/scale`` so note sizes are world mm
  (``H``) exactly as on screen.
"""
from __future__ import annotations

import io
import math
import os
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from annotate.autotext import sanitize_winansi
from annotate.letters import FONT_SCALE, callout_labels, is_letters, letter_position
from annotate.model import AnnotationSet, Callout
from annotate.regions import RegionFill, compute_region, region_label_point, region_union
from annotate.resolve import (
    ResolvedTarget,
    anchor_point,
    box_edge_point,
    geometry_bbox,
    note_box,
    resolve_arrow,
    text_height,
)
from dxf_io.export import prepare_export
from geometry.entities import Arc, Circ, PassThrough, PointEnt, Pt, Seg, TextEnt
from model.state import ModelState

PT_PER_MM = 72.0 / 25.4

# portrait (width, height) in mm; orientation is chosen from the content aspect
PAGE_MM: dict[str, tuple[float, float]] = {
    "letter": (215.9, 279.4),
    "a4": (210.0, 297.0),
    "tabloid": (279.4, 431.8),
    "a3": (297.0, 420.0),
}

MARGIN_MM = 12.0
TITLE_H_MM = 18.0
LEGEND_ROW_MM = 4.5
LEGEND_PAD_MM = 4.0
LEGEND_MAX_ROWS = 8
LEGEND_FONT_PT = 7.0
LEGEND_FONT_MM = LEGEND_FONT_PT * 25.4 / 72.0
PAD_FRAC = 0.03
MIN_EXTENT = 1e-6

W_GEOM = 0.25  # paper mm
W_LEADER = 0.35
W_RING = 0.6
W_RUN = 0.8
REGION_FILL_ALPHA = 0.28
POINT_CROSS_MM = 1.5
MTEXT_CHAR_H = 2.5  # dxf_io/export.py::_build_doc char_height
FONT = "Helvetica"
FONT_BOLD = "Helvetica-Bold"

# Print palette (white paper): 8 darkened colour-blind-safe hues, RGB 0..1.
PRINT_PALETTE: tuple[tuple[float, float, float], ...] = (
    (0.00, 0.35, 0.60),  # blue
    (0.75, 0.20, 0.00),  # vermillion
    (0.00, 0.45, 0.32),  # bluish green
    (0.62, 0.22, 0.50),  # reddish purple
    (0.78, 0.48, 0.00),  # orange
    (0.18, 0.48, 0.72),  # sky
    (0.45, 0.45, 0.00),  # olive
    (0.30, 0.30, 0.30),  # grey
)


@dataclass
class PdfResult:
    written: bool
    warnings: list[str] = field(default_factory=list)
    page: str = "letter"
    scale_label: str = ""


@dataclass(frozen=True)
class PageLayout:
    """Page plan in paper mm (origin bottom-left, Y-up)."""

    page_w: float
    page_h: float
    landscape: bool
    fit_rect: tuple[float, float, float, float]  # x0, y0, x1, y1
    legend_rect: tuple[float, float, float, float] | None
    title_rect: tuple[float, float, float, float] | None
    legend_cols: int
    legend_rows: int


def plan_layout(
    page: str,
    content_w: float,
    content_h: float,
    n_legend: int,
    *,
    show_legend: bool = True,
    show_title_block: bool = True,
) -> PageLayout:
    """ADR-039f: legend strip directly above the title strip; both reserved
    BEFORE the fit rect; orientation from the content aspect."""
    key = page.lower()
    if key not in PAGE_MM:
        raise ValueError(f"unknown page size '{page}' (expected one of {sorted(PAGE_MM)})")
    pw, ph = PAGE_MM[key]
    landscape = content_w >= content_h
    if landscape:
        pw, ph = ph, pw
    y = MARGIN_MM
    x0, x1 = MARGIN_MM, pw - MARGIN_MM
    title_rect = None
    if show_title_block:
        title_rect = (x0, y, x1, y + TITLE_H_MM)
        y += TITLE_H_MM
    legend_rect = None
    cols = 3 if landscape else 2
    rows = 0
    if show_legend and n_legend >= 1:
        rows = min(LEGEND_MAX_ROWS, math.ceil(n_legend / cols))
        legend_h = rows * LEGEND_ROW_MM + LEGEND_PAD_MM
        legend_rect = (x0, y, x1, y + legend_h)
        y += legend_h
    fit = (x0, y, x1, ph - MARGIN_MM)
    return PageLayout(pw, ph, landscape, fit, legend_rect, title_rect, cols, rows)


def scale_label_for(s: float) -> str:
    """mm paper per mm world: ``1:N`` (s<1), ``N:1`` (s>1), ``1:1``; 3 s.f."""

    def three(v: float) -> str:
        return f"{float(f'{v:.3g}'):.12g}"

    if s >= 1.0:
        n = three(s)
        return "1:1" if n == "1" else f"{n}:1"
    n = three(1.0 / s)
    return "1:1" if n == "1" else f"1:{n}"


def _w(text: str, size: float, font: str = FONT) -> float:
    return stringWidth(text, font, size)


def _truncate(text: str, size: float, max_w: float, font: str = FONT) -> str:
    if _w(text, size, font) <= max_w:
        return text
    t = text
    while t and _w(t + "...", size, font) > max_w:
        t = t[:-1]
    return t + "..."


@dataclass
class _Item:
    ordinal: int
    callout: Callout
    text: str  # sanitised
    box: tuple[float, float, float, float]
    color: tuple[float, float, float]
    tips: list[tuple[ResolvedTarget, Pt]]  # resolved arrows only
    label: str = ""  # key label: "#n" (arrow) or the letter / tag (ADR-040)
    letters: list[Pt] = field(default_factory=list)  # letters mode: label centres (resolved only)
    region_fills: tuple[RegionFill, ...] = ()  # pocket region fills (ADR-041)


def _bbox_union(box: list[float] | None, x0: float, y0: float, x1: float, y1: float) -> list[float]:
    if box is None:
        return [x0, y0, x1, y1]
    return [min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)]


def _arc_sweep(a: Arc) -> float:
    sweep = (a.end_deg - a.start_deg) % 360.0
    if sweep <= 0.0:  # matches ui/canvas_view.flatten_arc
        sweep = 360.0
    return sweep


def _stroke_arc(c: Canvas, a: Arc) -> None:
    c.arc(
        a.center.x - a.r, a.center.y - a.r, a.center.x + a.r, a.center.y + a.r,
        startAng=a.start_deg, extent=_arc_sweep(a),
    )


def _mtext_lines(e: TextEnt) -> tuple[list[str], int]:
    clean, n = sanitize_winansi(e.text)
    return clean.split("\n"), n


def export_pdf(
    state: ModelState,
    aset: AnnotationSet,
    out_path: Path,
    *,
    title: str,
    page: str = "letter",
    remove_watermark: bool = True,
    show_legend: bool = True,
    show_title_block: bool = True,
    today: date | None = None,
    deterministic: bool = False,
) -> PdfResult:
    page_key = page.lower()
    if page_key not in PAGE_MM:
        raise ValueError(f"unknown page size '{page}' (expected one of {sorted(PAGE_MM)})")
    out_path = Path(out_path)

    prepared = prepare_export(state, remove_watermark=remove_watermark)
    prims = prepared.state.primitives
    warnings: list[str] = list(prepared.warnings)

    n_pass = sum(1 for e in prims if isinstance(e, PassThrough))
    if n_pass:
        warnings.append(f"{n_pass} unsupported entities (PassThrough) are not drawn in the PDF")

    gbbox = geometry_bbox(prims)
    if gbbox is None:
        warnings.append("nothing to draw: the drawing has no drawable geometry; PDF not written")
        return PdfResult(False, warnings, page_key, "")

    sanitized = 0
    h = text_height(gbbox, aset.text_scale)

    def width_fn(s: str) -> float:
        return stringWidth(s, FONT, h)

    # ---- callouts -> items (list order gives the ordinal tag) ----
    items: list[_Item] = []
    n_empty = n_orphans = n_orphan_regions = 0
    labels = callout_labels(aset.callouts)  # over the FULL list (ordinals / letters keep list order)
    for idx, co in enumerate(aset.callouts):
        if not co.text.strip():
            n_empty += 1
            continue
        clean, k = sanitize_winansi(co.text)
        sanitized += k
        shown = replace(co, text=clean)
        box = note_box(shown, h, width_fn)
        centre = Pt((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
        tips: list[tuple[ResolvedTarget, Pt]] = []
        spots: list[Pt] = []
        reg_fills: tuple[RegionFill, ...] = ()
        if co.kind == "region":
            ok_seeds: list[Pt] = []
            for s_pt in co.seeds:
                rf = compute_region(prims, s_pt, aset.region_gap)
                if not rf.ok:
                    n_orphan_regions += 1
                    continue
                ok_seeds.append(s_pt)
                spots.append(region_label_point(s_pt, rf))
            if ok_seeds:
                reg_fills = region_union(prims, ok_seeds, aset.region_gap)
        else:
            for a in co.arrows:
                rt = resolve_arrow(prims, a)
                if not rt.ok:
                    n_orphans += 1
                    continue
                if is_letters(co):
                    spots.append(letter_position(rt, centre, h))
                tips.append((rt, anchor_point(rt, a.anchor, centre)))  # letters: highlight only
        items.append(
            _Item(idx + 1, shown, clean, box, PRINT_PALETTE[co.color_idx % len(PRINT_PALETTE)], tips,
                  labels[idx], spots, reg_fills)
        )
    if n_orphans:
        warnings.append(f"{n_orphans} orphan arrow(s) (target no longer in the drawing) omitted from the PDF")
    if n_orphan_regions:
        warnings.append(f"{n_orphan_regions} orphan region(s) (seed no longer inside a bounded area) omitted from the PDF")
    if n_empty:
        warnings.append(f"{n_empty} empty-text callout(s) omitted from the PDF")

    # ---- MTEXT / title sanitising ----
    mtexts: list[tuple[TextEnt, list[str]]] = []
    for e in prims:
        if isinstance(e, TextEnt):
            lines, k = _mtext_lines(e)
            sanitized += k
            mtexts.append((e, lines))
    clean_title, k = sanitize_winansi(title)
    sanitized += k
    if sanitized:
        warnings.append(f"{sanitized} character(s) not supported by the PDF font were replaced")

    # ---- content bbox ----
    cb: list[float] | None = list(gbbox)
    for e, lines in mtexts:
        wd = 0.6 * MTEXT_CHAR_H * max(len(s) for s in lines)
        cb = _bbox_union(cb, e.p.x, e.p.y - 1.25 * MTEXT_CHAR_H * len(lines), e.p.x + wd, e.p.y)
    for it in items:
        cb = _bbox_union(cb, it.box[0], it.box[1], it.box[2], it.box[3] + 1.3 * h)  # + #n tag
        if is_letters(it.callout):
            half = 0.35 * FONT_SCALE * h * max(1, len(it.label))
            for sp in it.letters:
                cb = _bbox_union(cb, sp.x - half, sp.y - 0.6 * FONT_SCALE * h,
                                 sp.x + half, sp.y + 0.6 * FONT_SCALE * h)
            continue
        for _rt, tip in it.tips:
            cb = _bbox_union(cb, tip.x, tip.y, tip.x, tip.y)
    assert cb is not None
    pad = PAD_FRAC * max(cb[2] - cb[0], cb[3] - cb[1])
    cb = [cb[0] - pad, cb[1] - pad, cb[2] + pad, cb[3] + pad]
    bw = max(cb[2] - cb[0], MIN_EXTENT)
    bh = max(cb[3] - cb[1], MIN_EXTENT)

    lay = plan_layout(
        page_key, bw, bh, len(items), show_legend=show_legend, show_title_block=show_title_block
    )
    fx0, fy0, fx1, fy1 = lay.fit_rect
    avail_w, avail_h = fx1 - fx0, fy1 - fy0
    s = min(avail_w / bw, avail_h / bh)
    label = scale_label_for(s)
    # content centre -> fit-rect centre
    tx = (fx0 + fx1) / 2.0 - s * (cb[0] + cb[2]) / 2.0
    ty = (fy0 + fy1) / 2.0 - s * (cb[1] + cb[3]) / 2.0

    buf = io.BytesIO()
    kw = {"pageCompression": 0, "invariant": 1} if deterministic else {}
    c = Canvas(buf, pagesize=(lay.page_w * PT_PER_MM, lay.page_h * PT_PER_MM), **kw)
    c.setTitle(clean_title or "dogbone drawing")
    c.setCreator("dxf-dogbone")
    c.scale(PT_PER_MM, PT_PER_MM)  # everything below is in paper mm

    # ---- world drawing ----
    c.saveState()
    c.translate(tx, ty)
    c.scale(s, s)
    c.setLineCap(1)
    c.setLineJoin(1)
    folds = prepared.state.fold_eids

    # Pocket region fills drawn BEFORE geometry strokes (ADR-041)
    region_fills_any = False
    for it in items:
        if not it.region_fills:
            continue
        if not region_fills_any:
            c.setFillAlpha(REGION_FILL_ALPHA)
            region_fills_any = True
        rr, gg, bb = it.color
        c.setFillColorRGB(rr, gg, bb)
        for rf in it.region_fills:
            if not rf.ok:
                continue
            for rx0, ry0, rx1, ry1 in rf.rects:
                c.rect(rx0, ry0, rx1 - rx0, ry1 - ry0, stroke=0, fill=1)
    if region_fills_any:
        c.setFillAlpha(1.0)

    c.setStrokeColorRGB(0, 0, 0)
    c.setFillColorRGB(0, 0, 0)
    c.setLineWidth(W_GEOM / s)
    for e in prims:
        if isinstance(e, (Seg, Arc, Circ)):
            if e.eid in folds:
                c.setDash(3.0 / s, 1.5 / s)
            else:
                c.setDash()
            if isinstance(e, Seg):
                c.line(e.a.x, e.a.y, e.b.x, e.b.y)
            elif isinstance(e, Arc):
                _stroke_arc(c, e)
            else:
                c.circle(e.center.x, e.center.y, e.r, stroke=1, fill=0)
        elif isinstance(e, PointEnt):
            c.setDash()
            half = POINT_CROSS_MM / 2.0 / s
            c.line(e.p.x - half, e.p.y, e.p.x + half, e.p.y)
            c.line(e.p.x, e.p.y - half, e.p.x, e.p.y + half)
    c.setDash()
    for e, lines in mtexts:
        c.setFont(FONT, MTEXT_CHAR_H)
        for i, line in enumerate(lines):
            c.drawString(e.p.x, e.p.y - MTEXT_CHAR_H - i * 1.25 * MTEXT_CHAR_H, line)

    # annotations: highlights, leaders, boxes, tags
    for it in items:
        r, g, b = it.color
        c.setStrokeColorRGB(r, g, b)
        c.setFillColorRGB(r, g, b)
        c.setDash()
        for rt, _tip in it.tips:
            geom = rt.geom
            if isinstance(geom, Circ):
                c.setLineWidth(W_RING / s)
                c.circle(geom.center.x, geom.center.y, geom.r, stroke=1, fill=0)
            elif isinstance(geom, Arc):
                c.setLineWidth(W_RUN / s)
                _stroke_arc(c, geom)
            elif isinstance(geom, Seg):
                c.setLineWidth(W_RUN / s)
                c.line(geom.a.x, geom.a.y, geom.b.x, geom.b.y)
            elif isinstance(geom, PointEnt):
                c.setLineWidth(W_RING / s)
                c.circle(geom.p.x, geom.p.y, 1.2 / s, stroke=1, fill=0)
        c.setLineWidth(W_LEADER / s)
        for _rt, tip in ([] if is_letters(it.callout) else it.tips):  # letters: no leader/arrowhead
            start = box_edge_point(it.box, tip)
            dx, dy = tip.x - start.x, tip.y - start.y
            dist = math.hypot(dx, dy)
            if dist <= 0.0:
                continue
            ux, uy = dx / dist, dy / dist
            head = min(0.9 * h, dist)
            base = Pt(tip.x - ux * head, tip.y - uy * head)
            c.line(start.x, start.y, base.x, base.y)
            half_w = 0.3 * h
            p = c.beginPath()
            p.moveTo(tip.x, tip.y)
            p.lineTo(base.x - uy * half_w, base.y + ux * half_w)
            p.lineTo(base.x + uy * half_w, base.y - ux * half_w)
            p.close()
            c.drawPath(p, stroke=0, fill=1)
        x0, y0, x1, y1 = it.box
        c.setFillColorRGB(1, 1, 1)
        c.setLineWidth(W_LEADER / s)
        c.rect(x0, y0, x1 - x0, y1 - y0, stroke=1, fill=1)
        c.setFillColorRGB(r, g, b)
        c.setFont(FONT, h)
        for i, line in enumerate(it.text.split("\n")):
            centre_y = y1 - 0.3 * h - 1.25 * h * (i + 0.5)
            c.drawString(x0 + 0.3 * h, centre_y - 0.35 * h, line)
        c.setFont(FONT_BOLD, 0.85 * h)
        c.drawString(x0, y1 + 0.2 * h, it.label)
        if it.letters:
            c.setFont(FONT_BOLD, FONT_SCALE * h)
            for sp in it.letters:
                c.drawCentredString(sp.x, sp.y - 0.35 * FONT_SCALE * h, it.label)
    c.restoreState()

    # ---- legend strip ----
    if lay.legend_rect is not None:
        lx0, ly0, lx1, ly1 = lay.legend_rect
        c.setStrokeColorRGB(0, 0, 0)
        c.setLineWidth(0.25)
        c.rect(lx0, ly0, lx1 - lx0, ly1 - ly0, stroke=1, fill=0)
        cols = lay.legend_cols
        cell_w = (lx1 - lx0) / cols
        capacity = cols * LEGEND_MAX_ROWS
        shown = items
        more = 0
        if len(items) > capacity:
            shown = items[: capacity - 1]
            more = len(items) - (capacity - 1)
        entries: list[tuple[_Item | None, str]] = [(it, it.text.split("\n")[0]) for it in shown]
        if more:
            entries.append((None, f"+{more} more"))
        for k, (it, line) in enumerate(entries):
            row, col = divmod(k, cols)
            cx = lx0 + col * cell_w
            cy = ly1 - 2.0 - (row + 1) * LEGEND_ROW_MM + 1.2  # baseline
            if it is None:
                c.setFillColorRGB(0, 0, 0)
                c.setFont(FONT, LEGEND_FONT_MM)
                c.drawString(cx + 1.5, cy, line)
                continue
            r, g, b = it.color
            c.setFillColorRGB(r, g, b)
            c.rect(cx + 1.5, cy - 0.3, 3.0, 3.0, stroke=0, fill=1)
            c.setFillColorRGB(0, 0, 0)
            c.setFont(FONT_BOLD, LEGEND_FONT_MM)
            tag = it.label
            c.drawString(cx + 5.5, cy, tag)
            tag_w = _w(tag, LEGEND_FONT_MM, FONT_BOLD)
            avail = cell_w - 5.5 - tag_w - 1.5 - 1.0
            c.setFont(FONT, LEGEND_FONT_MM)
            c.drawString(cx + 5.5 + tag_w + 1.5, cy, _truncate(line, LEGEND_FONT_MM, avail))

    # ---- title block strip ----
    if lay.title_rect is not None:
        tx0, ty0, tx1, ty1 = lay.title_rect
        c.setStrokeColorRGB(0, 0, 0)
        c.setFillColorRGB(0, 0, 0)
        c.setLineWidth(0.35)
        c.rect(tx0, ty0, tx1 - tx0, ty1 - ty0, stroke=1, fill=0)
        split = tx0 + 0.6 * (tx1 - tx0)
        c.line(split, ty0, split, ty1)
        c.setFont(FONT_BOLD, 6.0)
        c.drawString(tx0 + 3.0, ty0 + 7.0, _truncate(clean_title, 6.0, split - tx0 - 6.0, FONT_BOLD))
        c.setFont(FONT, 3.5)
        stamp = (today or date.today()).isoformat()
        c.drawString(split + 3.0, ty0 + 12.0, f"Date {stamp}")
        c.drawString(split + 3.0, ty0 + 7.0, "Units mm")
        c.drawString(split + 3.0, ty0 + 2.0, f"Scale {label} (fit)")

    c.showPage()
    c.save()

    tmp = out_path.with_name(out_path.name + ".tmp")
    try:
        tmp.write_bytes(buf.getvalue())
        os.replace(tmp, out_path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return PdfResult(True, warnings, page_key, label)
