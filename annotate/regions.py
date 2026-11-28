"""Pocket region flood-fill highlighting (ADR-041, brief ANNOTATE-REGIONS.md).

Pure stdlib + ``geometry`` + ``annotate.model`` only (no tkinter / ezdxf /
reportlab / numpy). Rasterises drawn geometry (``Seg``, ``Arc``, ``Circ``;
skips ``PointEnt``, ``TextEnt``, ``PassThrough``) onto a ``bytearray`` grid
thickened to the gap tolerance, flood-fills from each seed point, and merges
filled scanline spans greedily into world-unit rectangles.

Visual annotation only: never cut geometry and never written to the DXF.
Fill edges stop ~one cell short of the line centre (documented, cosmetic).
"""
from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterable, Sequence

from geometry.entities import Arc, Circ, Entity, Pt, Seg

MAX_CELLS = 2_000_000
MAX_RECTS = 3000
REGION_CACHE_SIZE = 32
_GRID_CACHE_SIZE = 4
_PAD_CELLS = 3

# Rescue search offsets within Chebyshev distance 2, nearest Euclidean first.
_RESCUE_OFFSETS: tuple[tuple[int, int], ...] = tuple(
    sorted(
        (
            (dx, dy)
            for dy in range(-2, 3)
            for dx in range(-2, 3)
            if not (dx == 0 and dy == 0)
        ),
        key=lambda d: (d[0] * d[0] + d[1] * d[1], abs(d[0]) + abs(d[1]), d[1], d[0]),
    )
)


@dataclass(frozen=True)
class RegionFill:
    ok: bool  # False = orphan
    rects: tuple[tuple[float, float, float, float], ...]  # world (x0, y0, x1, y1), Y-up
    reason: str = ""  # "", "blocked", "unbounded", "too-large"
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _GridData:
    grid: bytes
    gw: int
    gh: int
    ox: float
    oy: float
    cell: float
    warnings: tuple[str, ...]


# LRU caches keyed by geometry fingerprint.
_GRID_CACHE: OrderedDict[tuple[int, float, int], _GridData] = OrderedDict()
_REGION_CACHE: OrderedDict[tuple[int, float, float, float, int], RegionFill] = OrderedDict()


def clear_region_cache() -> None:
    """Clear internal LRU caches (test helper)."""
    _GRID_CACHE.clear()
    _REGION_CACHE.clear()


def _q(v: float) -> int:
    val = round(float(v) * 1_000_000.0)
    return 0 if val == 0 else val


def geometry_fingerprint(primitives: Iterable[Entity]) -> int:
    """Hash of quantised ``(type, coords)`` of the rasterised entities only.

    ``PointEnt``, ``TextEnt`` and ``PassThrough`` are skipped so non-boundary
    annotations / notes do not invalidate cached region fills.
    """
    h = hashlib.blake2b(digest_size=8)
    parts: list[str] = []
    for e in primitives:
        if isinstance(e, Seg):
            parts.append(f"S:{_q(e.a.x)},{_q(e.a.y)},{_q(e.b.x)},{_q(e.b.y)}")
        elif isinstance(e, Circ):
            parts.append(f"C:{_q(e.center.x)},{_q(e.center.y)},{_q(e.r)}")
        elif isinstance(e, Arc):
            parts.append(
                f"A:{_q(e.center.x)},{_q(e.center.y)},{_q(e.r)},"
                f"{_q(e.start_deg)},{_q(e.end_deg)}"
            )
    h.update(";".join(parts).encode("ascii"))
    return int.from_bytes(h.digest(), "little")


def _raster_bbox(
    primitives: Iterable[Entity],
) -> tuple[float, float, float, float] | None:
    minx = miny = math.inf
    maxx = maxy = -math.inf
    any_geom = False
    for e in primitives:
        if isinstance(e, Seg):
            any_geom = True
            if e.a.x < minx:
                minx = e.a.x
            if e.b.x < minx:
                minx = e.b.x
            if e.a.x > maxx:
                maxx = e.a.x
            if e.b.x > maxx:
                maxx = e.b.x
            if e.a.y < miny:
                miny = e.a.y
            if e.b.y < miny:
                miny = e.b.y
            if e.a.y > maxy:
                maxy = e.a.y
            if e.b.y > maxy:
                maxy = e.b.y
        elif isinstance(e, (Circ, Arc)):
            any_geom = True
            r = max(0.0, e.r)
            if e.center.x - r < minx:
                minx = e.center.x - r
            if e.center.x + r > maxx:
                maxx = e.center.x + r
            if e.center.y - r < miny:
                miny = e.center.y - r
            if e.center.y + r > maxy:
                maxy = e.center.y + r
    if not any_geom:
        return None
    return (minx, miny, maxx, maxy)


def _flatten_circle(c: Circ, max_err: float) -> list[Pt]:
    r = c.r
    if r <= 0.0:
        return [c.center]
    if max_err >= r:
        n = 8
    else:
        half_theta = math.acos(max(-1.0, min(1.0, 1.0 - max_err / r)))
        n = max(8, math.ceil((2.0 * math.pi) / (2.0 * half_theta)))
    cx, cy = c.center.x, c.center.y
    step = (2.0 * math.pi) / n
    return [Pt(cx + r * math.cos(i * step), cy + r * math.sin(i * step)) for i in range(n)]


def _flatten_arc(a: Arc, max_err: float) -> list[Pt]:
    r = a.r
    if r <= 0.0:
        return [a.center]
    sweep_deg = (a.end_deg - a.start_deg) % 360.0
    if sweep_deg <= 0.0:
        sweep_deg = 360.0
    sweep_rad = math.radians(sweep_deg)
    if max_err >= r:
        n = 1
    else:
        half_theta = math.acos(max(-1.0, min(1.0, 1.0 - max_err / r)))
        n = max(1, math.ceil(sweep_rad / (2.0 * half_theta)))
    cx, cy = a.center.x, a.center.y
    start_rad = math.radians(a.start_deg)
    step = sweep_rad / n
    return [
        Pt(cx + r * math.cos(start_rad + i * step), cy + r * math.sin(start_rad + i * step))
        for i in range(n + 1)
    ]


def _draw_segment_dilated(
    grid: bytearray, gw: int, gh: int, x0: int, y0: int, x1: int, y1: int, ones3: bytes
) -> None:
    """Bresenham rasterisation with 1-cell Chebyshev dilation (3x3 stamp)."""
    if y0 == y1:
        if x0 > x1:
            x0, x1 = x1, x0
        lx0 = max(0, x0 - 1)
        lx1 = min(gw, x1 + 2)
        run = b"\x01" * (lx1 - lx0)
        for ry in range(max(0, y0 - 1), min(gh, y0 + 2)):
            off = ry * gw
            grid[off + lx0 : off + lx1] = run
        return

    if x0 == x1:
        lx0 = max(0, x0 - 1)
        lx1 = min(gw, x0 + 2)
        run = b"\x01" * (lx1 - lx0)
        if y0 > y1:
            y0, y1 = y1, y0
        for ry in range(max(0, y0 - 1), min(gh, y1 + 2)):
            off = ry * gw
            grid[off + lx0 : off + lx1] = run
        return

    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    x, y = x0, y0
    safe_x_hi = gw - 2
    safe_y_hi = gh - 2
    while True:
        if 1 <= x <= safe_x_hi and 1 <= y <= safe_y_hi:
            off = y * gw + x
            grid[off - gw - 1 : off - gw + 2] = ones3
            grid[off - 1 : off + 2] = ones3
            grid[off + gw - 1 : off + gw + 2] = ones3
        else:
            for ry in range(max(0, y - 1), min(gh, y + 2)):
                rx0 = max(0, x - 1)
                rx1 = min(gw, x + 2)
                off = ry * gw
                grid[off + rx0 : off + rx1] = b"\x01" * (rx1 - rx0)
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy


def _build_grid(
    primitives: Sequence[Entity], fp: int, gap: float, max_cells: int
) -> _GridData | None:
    key = (fp, float(gap), max_cells)
    cached = _GRID_CACHE.get(key)
    if cached is not None:
        _GRID_CACHE.move_to_end(key)
        return cached

    bbox = _raster_bbox(primitives)
    if bbox is None:
        return None
    minx, miny, maxx, maxy = bbox
    bw = max(0.0, maxx - minx)
    bh = max(0.0, maxy - miny)

    base_cell = gap / 2.0
    cap_cell = math.sqrt((bw * bh) / max_cells) if (bw > 0.0 and bh > 0.0) else 0.0
    cell = max(base_cell, cap_cell)
    # Degenerate 1D huge lines: ensure padded grid cannot blow past max_cells*4
    if (math.ceil(bw / cell) + 2 * _PAD_CELLS + 1) * (
        math.ceil(bh / cell) + 2 * _PAD_CELLS + 1
    ) > max(max_cells * 4, 100_000):
        cell = max(cell, (bw + bh + 1.0) / max(1.0, math.sqrt(max_cells)))

    warnings: tuple[str, ...] = ()
    if cell > base_cell * (1.0 + 1e-9):
        warnings = (
            f"Region grid coarsened to {cell:.2f} mm "
            f"(effective gap ~{2.0 * cell:.2f} mm) due to part size.",
        )

    ox = minx - _PAD_CELLS * cell
    oy = miny - _PAD_CELLS * cell
    gw = max(2 * _PAD_CELLS + 1, int(math.ceil(bw / cell)) + 2 * _PAD_CELLS + 1)
    gh = max(2 * _PAD_CELLS + 1, int(math.ceil(bh / cell)) + 2 * _PAD_CELLS + 1)

    grid = bytearray(gw * gh)
    ones3 = b"\x01\x01\x01"
    max_err = 0.25 * cell
    inv = 1.0 / cell

    for e in primitives:
        if isinstance(e, Seg):
            x0 = int(math.floor((e.a.x - ox) * inv))
            y0 = int(math.floor((e.a.y - oy) * inv))
            x1 = int(math.floor((e.b.x - ox) * inv))
            y1 = int(math.floor((e.b.y - oy) * inv))
            _draw_segment_dilated(grid, gw, gh, x0, y0, x1, y1, ones3)
        elif isinstance(e, Circ):
            pts = _flatten_circle(e, max_err)
            if len(pts) == 1:
                px = int(math.floor((pts[0].x - ox) * inv))
                py = int(math.floor((pts[0].y - oy) * inv))
                _draw_segment_dilated(grid, gw, gh, px, py, px, py, ones3)
            else:
                gpts = [
                    (int(math.floor((p.x - ox) * inv)), int(math.floor((p.y - oy) * inv)))
                    for p in pts
                ]
                for i in range(len(gpts)):
                    x0, y0 = gpts[i]
                    x1, y1 = gpts[(i + 1) % len(gpts)]
                    _draw_segment_dilated(grid, gw, gh, x0, y0, x1, y1, ones3)
        elif isinstance(e, Arc):
            pts = _flatten_arc(e, max_err)
            if len(pts) == 1:
                px = int(math.floor((pts[0].x - ox) * inv))
                py = int(math.floor((pts[0].y - oy) * inv))
                _draw_segment_dilated(grid, gw, gh, px, py, px, py, ones3)
            else:
                gpts = [
                    (int(math.floor((p.x - ox) * inv)), int(math.floor((p.y - oy) * inv)))
                    for p in pts
                ]
                for i in range(len(gpts) - 1):
                    x0, y0 = gpts[i]
                    x1, y1 = gpts[i + 1]
                    _draw_segment_dilated(grid, gw, gh, x0, y0, x1, y1, ones3)

    data = _GridData(bytes(grid), gw, gh, ox, oy, cell, warnings)
    _GRID_CACHE[key] = data
    if len(_GRID_CACHE) > _GRID_CACHE_SIZE:
        _GRID_CACHE.popitem(last=False)
    return data


def _merge_exact(spans: list[tuple[int, int, int]]) -> list[tuple[float, float, float, float]]:
    active: dict[tuple[int, int], list[int]] = {}
    rects: list[tuple[float, float, float, float]] = []
    i = 0
    n = len(spans)
    while i < n:
        gy = spans[i][0]
        j = i
        while j < n and spans[j][0] == gy:
            j += 1
        new_active: dict[tuple[int, int], list[int]] = {}
        for k in range(i, j):
            _, gx0, gx1 = spans[k]
            key = (gx0, gx1)
            prev = active.get(key)
            if prev is not None and prev[1] == gy:
                active.pop(key)
                prev[1] = gy + 1
                new_active[key] = prev
            else:
                new_active[key] = [gy, gy + 1]
        for (ax0, ax1), (ay0, ay1) in active.items():
            rects.append((float(ax0), float(ay0), float(ax1), float(ay1)))
        active = new_active
        i = j
    for (ax0, ax1), (ay0, ay1) in active.items():
        rects.append((float(ax0), float(ay0), float(ax1), float(ay1)))
    return rects


def _merge_with_tol(
    spans: list[tuple[int, int, int]], tol: int
) -> list[tuple[float, float, float, float]]:
    """Coarsened vertical (and, at larger tolerances, horizontal-gap) merge."""
    # Optional horizontal gap coalescing on each row when tol >= 4 so serrated
    # single-row spans also converge well below MAX_RECTS.
    if tol >= 4:
        h_tol = tol // 4
        merged_h: list[tuple[int, int, int]] = []
        for gy, gx0, gx1 in spans:
            if merged_h and merged_h[-1][0] == gy and gx0 - merged_h[-1][2] <= h_tol:
                py, px0, _ = merged_h[-1]
                merged_h[-1] = (py, px0, gx1)
            else:
                merged_h.append((gy, gx0, gx1))
        spans_use = merged_h
    else:
        spans_use = spans

    # Active blocks: [ref_x0, ref_x1, sum_x0, sum_x1, count, gy0, gy1]
    active: list[list[int]] = []
    rects: list[tuple[float, float, float, float]] = []
    i = 0
    n = len(spans_use)
    while i < n:
        gy = spans_use[i][0]
        j = i
        while j < n and spans_use[j][0] == gy:
            j += 1
        next_active: list[list[int]] = []
        used = [False] * len(active)
        for k in range(i, j):
            _, gx0, gx1 = spans_use[k]
            match_idx = -1
            for ai, blk in enumerate(active):
                if not used[ai] and blk[6] == gy and abs(gx0 - blk[0]) <= tol and abs(gx1 - blk[1]) <= tol:
                    match_idx = ai
                    break
            if match_idx >= 0:
                used[match_idx] = True
                blk = active[match_idx]
                blk[2] += gx0
                blk[3] += gx1
                blk[4] += 1
                blk[6] = gy + 1
                next_active.append(blk)
            else:
                next_active.append([gx0, gx1, gx0, gx1, 1, gy, gy + 1])
        for ai, blk in enumerate(active):
            if not used[ai]:
                cnt = blk[4]
                rects.append((blk[2] / cnt, float(blk[5]), blk[3] / cnt, float(blk[6])))
        active = next_active
        i = j
    for blk in active:
        cnt = blk[4]
        rects.append((blk[2] / cnt, float(blk[5]), blk[3] / cnt, float(blk[6])))
    return rects


def _merge_spans_to_world(
    spans: list[tuple[int, int, int]],
    ox: float,
    oy: float,
    cell: float,
    max_rects: int = MAX_RECTS,
) -> tuple[tuple[float, float, float, float], ...]:
    spans.sort()
    grects = _merge_exact(spans)
    tol = 1
    while len(grects) > max_rects:
        grects = _merge_with_tol(spans, tol)
        tol *= 2
    return tuple(
        (ox + rx0 * cell, oy + ry0 * cell, ox + rx1 * cell, oy + ry1 * cell)
        for rx0, ry0, rx1, ry1 in grects
    )


def _compute_region_with_fp(
    primitives: Sequence[Entity],
    fp: int,
    seed: Pt,
    gap: float,
    max_cells: int,
) -> RegionFill:
    if not math.isfinite(gap) or gap <= 0.0:
        raise ValueError(f"gap must be finite and > 0 (got {gap!r})")
    if not (math.isfinite(seed.x) and math.isfinite(seed.y)):
        return RegionFill(False, (), "unbounded")
    if max_cells < 1:
        raise ValueError(f"max_cells must be >= 1 (got {max_cells!r})")

    key = (fp, float(seed.x), float(seed.y), float(gap), int(max_cells))
    cached = _REGION_CACHE.get(key)
    if cached is not None:
        _REGION_CACHE.move_to_end(key)
        return cached

    gd = _build_grid(primitives, fp, gap, max_cells)
    if gd is None:
        res = RegionFill(False, (), "unbounded")
        return _store_region_cache(key, res)

    gw, gh, ox, oy, cell = gd.gw, gd.gh, gd.ox, gd.oy, gd.cell
    inv = 1.0 / cell
    sx = int(math.floor((seed.x - ox) * inv))
    sy = int(math.floor((seed.y - oy) * inv))
    if not (0 <= sx < gw and 0 <= sy < gh):
        return _store_region_cache(key, RegionFill(False, (), "unbounded", gd.warnings))

    grid = bytearray(gd.grid)
    if grid[sy * gw + sx] != 0:
        rescued = False
        for dx, dy in _RESCUE_OFFSETS:
            nx, ny = sx + dx, sy + dy
            if 0 <= nx < gw and 0 <= ny < gh and grid[ny * gw + nx] == 0:
                sx, sy = nx, ny
                rescued = True
                break
        if not rescued:
            return _store_region_cache(key, RegionFill(False, (), "blocked", gd.warnings))

    ones_row = b"\x01" * gw
    stack: list[tuple[int, int]] = [(sy, sx)]
    spans: list[tuple[int, int, int]] = []
    filled_cells = 0

    while stack:
        y, x = stack.pop()
        row_off = y * gw
        if grid[row_off + x] != 0:
            continue
        left = grid.rfind(1, row_off, row_off + x)
        lx = 0 if left == -1 else (left + 1 - row_off)
        right = grid.find(1, row_off + x, row_off + gw)
        rx = gw if right == -1 else (right - row_off)
        if y == 0 or y == gh - 1 or lx == 0 or rx == gw:
            return _store_region_cache(key, RegionFill(False, (), "unbounded", gd.warnings))
        span_len = rx - lx
        grid[row_off + lx : row_off + rx] = ones_row[:span_len]
        filled_cells += span_len
        if filled_cells > max_cells:
            return _store_region_cache(key, RegionFill(False, (), "too-large", gd.warnings))
        spans.append((y, lx, rx))
        for ny in (y - 1, y + 1):
            nrow = ny * gw
            cur = nrow + lx
            limit = nrow + rx
            while cur < limit:
                z = grid.find(0, cur, limit)
                if z == -1:
                    break
                stack.append((ny, z - nrow))
                w = grid.find(1, z + 1, limit)
                if w == -1:
                    break
                cur = w + 1

    rects = _merge_spans_to_world(spans, ox, oy, cell, MAX_RECTS)
    return _store_region_cache(key, RegionFill(True, rects, "", gd.warnings))


def _store_region_cache(
    key: tuple[int, float, float, float, int], res: RegionFill
) -> RegionFill:
    _REGION_CACHE[key] = res
    if len(_REGION_CACHE) > REGION_CACHE_SIZE:
        _REGION_CACHE.popitem(last=False)
    return res


def compute_region(
    primitives: Sequence[Entity],
    seed: Pt,
    gap: float,
    *,
    max_cells: int = MAX_CELLS,
) -> RegionFill:
    """Flood-fill the enclosed pocket around ``seed`` with gap tolerance ``gap``."""
    fp = geometry_fingerprint(primitives)
    return _compute_region_with_fp(primitives, fp, seed, gap, max_cells)


def _point_in_rects(p: Pt, rects: tuple[tuple[float, float, float, float], ...]) -> bool:
    for x0, y0, x1, y1 in rects:
        if x0 <= p.x <= x1 and y0 <= p.y <= y1:
            return True
    return False


def region_union(
    primitives: Sequence[Entity],
    seeds: Iterable[Pt],
    gap: float,
    *,
    max_cells: int = MAX_CELLS,
) -> tuple[RegionFill, ...]:
    """Compute one ``RegionFill`` per distinct seed area (deduped by covered area, cached)."""
    seed_list = list(seeds)
    if not seed_list:
        return ()
    fp = geometry_fingerprint(primitives)
    out: list[RegionFill] = []
    seen_rects: set[tuple[tuple[float, float, float, float], ...]] = set()
    ok_fills: list[RegionFill] = []
    for s in seed_list:
        if any(_point_in_rects(s, f.rects) for f in ok_fills):
            continue
        fill = _compute_region_with_fp(primitives, fp, s, gap, max_cells)
        if fill.ok:
            if fill.rects in seen_rects:
                continue
            seen_rects.add(fill.rects)
            ok_fills.append(fill)
        out.append(fill)
    return tuple(out)


def region_label_point(seed: Pt, fill: RegionFill) -> Pt:
    """World point for the region callout letter (the seed itself; stable)."""
    return seed
