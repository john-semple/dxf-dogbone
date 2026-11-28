"""Pocket regions headless core tests (ADR-041; DoD 1-4; Tk-free)."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest

from annotate.autotext import REGION_PRESETS, apply_inch_alts, autotext
from annotate.hit import Hit, hit_test
from annotate.letters import callout_labels, is_letters
from annotate.model import (
    MAX_SEEDS_PER_CALLOUT,
    REGION_GAP_DEFAULT,
    REGION_GAP_MAX,
    REGION_GAP_MIN,
    AnnotationHistory,
    AnnotationSet,
    Arrow,
    Callout,
)
from annotate.regions import (
    MAX_RECTS,
    RegionFill,
    _merge_spans_to_world,
    clear_region_cache,
    compute_region,
    geometry_fingerprint,
    region_label_point,
    region_union,
)
from annotate.sidecar import SidecarError, load_sidecar, save_sidecar
from dxf_io.load import load
from geometry.entities import Arc, Circ, PassThrough, PointEnt, Pt, Seg, TextEnt
from model.model import Model
from model.state import ModelState
from rules.engine import ghost_candidates, place_corner

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def _rect_segs(x0: float, y0: float, x1: float, y1: float, prefix: str = "r") -> list[Seg]:
    return [
        Seg(f"{prefix}1", Pt(x0, y0), Pt(x1, y0)),
        Seg(f"{prefix}2", Pt(x1, y0), Pt(x1, y1)),
        Seg(f"{prefix}3", Pt(x1, y1), Pt(x0, y1)),
        Seg(f"{prefix}4", Pt(x0, y1), Pt(x0, y0)),
    ]


def _rects_area(rects: tuple[tuple[float, float, float, float], ...]) -> float:
    return sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in rects)


def _pt_in_rects(p: Pt, rects: tuple[tuple[float, float, float, float], ...]) -> bool:
    return any(x0 <= p.x <= x1 and y0 <= p.y <= y1 for x0, y0, x1, y1 in rects)


@pytest.fixture(autouse=True)
def _clean_cache():
    clear_region_cache()
    yield
    clear_region_cache()


# ------------------------------------------------------------------ DoD 1


def test_region_closed_rectangle_area_within_one_cell_ring():
    prims = _rect_segs(0.0, 0.0, 40.0, 20.0)
    fill = compute_region(prims, Pt(20.0, 10.0), 0.5)
    assert fill.ok and fill.reason == ""
    assert len(fill.rects) == 1  # greedy merge collapses uniform rows to 1 rect
    cell = 0.25
    area = _rects_area(fill.rects)
    # 1-cell dilation removes ~1 cell inward from each wall (with floor rounding <= 2 cells)
    min_expected = (40.0 - 4.0 * cell) * (20.0 - 4.0 * cell)
    assert min_expected <= area <= 40.0 * 20.0


def test_region_small_gap_seals_and_large_gap_is_unbounded():
    # Pocket 40x20 with a gap on the right wall at y in [9.85, 10.15] (0.3 mm gap)
    small_gap = [
        Seg("b", Pt(0.0, 0.0), Pt(40.0, 0.0)),
        Seg("r1", Pt(40.0, 0.0), Pt(40.0, 9.85)),
        Seg("r2", Pt(40.0, 10.15), Pt(40.0, 20.0)),
        Seg("t", Pt(40.0, 20.0), Pt(0.0, 20.0)),
        Seg("l", Pt(0.0, 20.0), Pt(0.0, 0.0)),
    ]
    assert compute_region(small_gap, Pt(20.0, 10.0), 0.5).ok
    # Narrow tolerance (0.1 mm) does NOT seal a 0.3 mm gap -> unbounded orphan
    narrow = compute_region(small_gap, Pt(20.0, 10.0), 0.1)
    assert not narrow.ok and narrow.reason == "unbounded"

    # 2.0 mm gap at default 0.5 mm gap -> unbounded orphan
    large_gap = [
        Seg("b", Pt(0.0, 0.0), Pt(40.0, 0.0)),
        Seg("r1", Pt(40.0, 0.0), Pt(40.0, 9.0)),
        Seg("r2", Pt(40.0, 11.0), Pt(40.0, 20.0)),
        Seg("t", Pt(40.0, 20.0), Pt(0.0, 20.0)),
        Seg("l", Pt(0.0, 20.0), Pt(0.0, 0.0)),
    ]
    orphan = compute_region(large_gap, Pt(20.0, 10.0), 0.5)
    assert not orphan.ok and orphan.reason == "unbounded"


def test_region_island_circle_is_excluded():
    prims = _rect_segs(0.0, 0.0, 60.0, 40.0) + [Circ("isl", Pt(30.0, 20.0), 8.0)]
    fill = compute_region(prims, Pt(10.0, 10.0), 0.5)
    assert fill.ok
    assert not _pt_in_rects(Pt(30.0, 20.0), fill.rects)
    assert _pt_in_rects(Pt(10.0, 10.0), fill.rects)
    area = _rects_area(fill.rects)
    assert area < 60.0 * 40.0 - math.pi * 7.0 * 7.0


def test_region_t_junction_and_crossing_lines():
    # Outer 60x40 box with crossing vertical (x=30, extending past) and T-junction horizontal (y=20, x=0..30)
    prims = _rect_segs(0.0, 0.0, 60.0, 40.0) + [
        Seg("vcross", Pt(30.0, -5.0), Pt(30.0, 45.0)),
        Seg("ht", Pt(0.0, 20.0), Pt(30.0, 20.0)),
    ]
    fill = compute_region(prims, Pt(15.0, 10.0), 0.5)
    assert fill.ok
    assert _pt_in_rects(Pt(15.0, 10.0), fill.rects)
    assert not _pt_in_rects(Pt(15.0, 30.0), fill.rects)
    assert not _pt_in_rects(Pt(45.0, 10.0), fill.rects)
    assert _rects_area(fill.rects) < 30.0 * 20.0


def test_region_arc_cornered_dogbone_pocket_and_circle_interior():
    # Pocket with an arc corner (quarter circle at NE corner)
    arc_pocket = [
        Seg("s1", Pt(0.0, 0.0), Pt(30.0, 0.0)),
        Seg("s2", Pt(30.0, 0.0), Pt(30.0, 15.0)),
        Arc("a1", Pt(25.0, 15.0), 5.0, 0.0, 90.0),
        Seg("s3", Pt(25.0, 20.0), Pt(0.0, 20.0)),
        Seg("s4", Pt(0.0, 20.0), Pt(0.0, 0.0)),
    ]
    fill = compute_region(arc_pocket, Pt(10.0, 10.0), 0.5)
    assert fill.ok
    assert _pt_in_rects(Pt(10.0, 10.0), fill.rects)
    assert not _pt_in_rects(Pt(29.5, 19.5), fill.rects)

    # Pure circle interior
    circ_only = [Circ("c1", Pt(50.0, 50.0), 12.0)]
    cfill = compute_region(circ_only, Pt(50.0, 50.0), 0.5)
    assert cfill.ok
    assert abs(_rects_area(cfill.rects) - math.pi * 12.0 * 12.0) < 40.0


def test_region_seed_on_line_rescues_or_blocks():
    prims = _rect_segs(0.0, 0.0, 40.0, 20.0)
    # Seed exactly on top wall (within 2 cells of interior -> rescued)
    rescued = compute_region(prims, Pt(20.0, 20.0), 0.5)
    assert rescued.ok

    # Dense parallel bars covering >= 5x5 cells -> seed at center cannot rescue within 2 cells -> blocked
    dense = _rect_segs(0.0, 0.0, 20.0, 20.0) + [
        Seg(f"bar{k}", Pt(0.0, 9.0 + 0.25 * k), Pt(20.0, 9.0 + 0.25 * k)) for k in range(9)
    ]
    blocked = compute_region(dense, Pt(10.0, 10.0), 0.5)
    assert not blocked.ok and blocked.reason == "blocked"


def test_region_plate_body_legal_and_outside_part_unbounded():
    outer = _rect_segs(0.0, 0.0, 100.0, 80.0, "out")
    pocket = _rect_segs(20.0, 20.0, 40.0, 40.0, "pkt")
    prims = outer + pocket
    plate = compute_region(prims, Pt(75.0, 60.0), 0.5)
    assert plate.ok
    assert not _pt_in_rects(Pt(30.0, 30.0), plate.rects)
    outside = compute_region(prims, Pt(150.0, 40.0), 0.5)
    assert not outside.ok and outside.reason == "unbounded"


def test_region_skips_point_text_passthrough_and_fingerprint_ignores_them():
    prims_base = _rect_segs(0.0, 0.0, 30.0, 30.0)
    prims_extra = prims_base + [
        PointEnt("pt1", Pt(15.0, 15.0)),
        TextEnt("tx1", Pt(5.0, 5.0), "NOTE"),
        PassThrough("ps1", "SPLINE"),
    ]
    assert geometry_fingerprint(prims_base) == geometry_fingerprint(prims_extra)
    assert compute_region(prims_extra, Pt(15.0, 15.0), 0.5).ok


# ------------------------------------------------------------------ DoD 2


def test_region_union_multi_seed_and_dedup():
    prims = _rect_segs(0.0, 0.0, 100.0, 40.0, "o") + [
        Seg("div", Pt(50.0, 0.0), Pt(50.0, 40.0)),
    ]
    s1 = Pt(20.0, 20.0)
    s2 = Pt(75.0, 20.0)
    s1_dup = Pt(30.0, 15.0)

    both = region_union(prims, [s1, s2], 0.5)
    assert len(both) == 2 and all(f.ok for f in both)
    assert region_label_point(s1, both[0]) == s1

    deduped = region_union(prims, [s1, s1_dup], 0.5)
    assert len(deduped) == 1

    # Remove one seed -> other remains
    after_remove = region_union(prims, [s2], 0.5)
    assert len(after_remove) == 1 and _pt_in_rects(s2, after_remove[0].rects)


# ------------------------------------------------------------------ DoD 3


def test_region_max_cells_cap_coarsens_and_warns():
    prims = _rect_segs(0.0, 0.0, 200.0, 200.0)
    # 200x200 at gap=0.5 would need ~640,000 cells; cap to 10,000 -> cell ~2.0 > 0.25
    fill = compute_region(prims, Pt(100.0, 100.0), 0.5, max_cells=10_000)
    assert fill.ok
    assert fill.warnings and "coarsened" in fill.warnings[0].lower()


def test_region_rect_cap_coarsens_never_fails():
    # Generate >3000 disjoint vertical spans (e.g. diagonal / stepped spans)
    spans = [(gy, gy % 50, (gy % 50) + 10) for gy in range(4500)]
    rects = _merge_spans_to_world(spans, 0.0, 0.0, 0.25, max_rects=MAX_RECTS)
    assert 0 < len(rects) <= MAX_RECTS

    # Also test a multi-tooth single-row comb that exceeds max_rects=20 horizontally
    comb = [(0, x * 2, x * 2 + 1) for x in range(100)]
    rects_h = _merge_spans_to_world(comb, 0.0, 0.0, 0.25, max_rects=20)
    assert 0 < len(rects_h) <= 20


def test_region_perf_gate_and_cache_hit():
    for fname, seed in (
        ("base-rectangular-before-AI.DXF", Pt(0.0, 80.0)),
        ("base-rectangular - partially radiused.DXF", Pt(0.0, 80.0)),
    ):
        prims = load(SAMPLES / fname).model_state.primitives
        clear_region_cache()
        t0 = time.perf_counter()
        fill1 = compute_region(prims, seed, 0.5)
        cold_s = time.perf_counter() - t0
        assert fill1.ok
        assert cold_s < 0.5, f"{fname} cold {cold_s:.3f}s >= 0.5s"

        t1 = time.perf_counter()
        fill2 = compute_region(prims, seed, 0.5)
        cached_s = time.perf_counter() - t1
        assert fill2 is fill1  # cache hit returns exact object
        assert cached_s < 0.02, f"{fname} cached {cached_s:.4f}s >= 0.02s"


def test_region_cache_invalidates_after_dogbone_apply():
    # Closed outer rectangle with an internal L-notch pocket? Simpler: closed 60x40 pocket,
    # apply a dogbone at corner (0, 0) using Model.apply_corner, verify fingerprint changes & fill stays ok.
    prims = _rect_segs(0.0, 0.0, 60.0, 40.0)
    seed = Pt(30.0, 20.0)
    f_before = compute_region(prims, seed, 0.5)
    fp_before = geometry_fingerprint(prims)
    assert f_before.ok

    state = ModelState(list(prims), [], set(), {}, 1)
    model = Model(state)
    cands = ghost_candidates(model.state.primitives, "r1", "r4", 2.0)
    assert not isinstance(cands, type(None)) and isinstance(cands, list)
    # Pick candidate inside the box (center > 0 in x and y)
    side, sflip, _ = next((s, sf, c) for s, sf, c in cands if c.x > 0 and c.y > 0)
    res = place_corner(
        model.state.primitives, "r1", "r4", side, 2.0, set(), [], side_flip=sflip
    )
    assert res.ok
    model.apply_corner(res)

    fp_after = geometry_fingerprint(model.state.primitives)
    assert fp_after != fp_before
    f_after = compute_region(model.state.primitives, seed, 0.5)
    assert f_after.ok and f_after is not f_before


# ------------------------------------------------------------------ DoD 4


def test_region_model_history_autotext_labels_hit():
    aset = AnnotationSet()
    hist = AnnotationHistory(aset)
    assert aset.region_gap == REGION_GAP_DEFAULT
    hist.push()
    aset.region_gap = 1.25
    co = Callout(
        "c1", "region", "", True, Pt(45.0, 25.0), 0, (),
        style="letters", seeds=(Pt(10.0, 10.0), Pt(30.0, 10.0)),
    )
    aset.callouts.append(co)
    assert is_letters(co)
    assert callout_labels([co]) == ["A"]
    assert autotext(co, [], show_inch=False) == REGION_PRESETS[0]
    assert autotext(
        Callout("c2", "region", "CLEAR", True, Pt(0, 0), 0, (), seeds=(Pt(1, 1),)),
        [],
        show_inch=False,
    ) == "CLEAR"
    assert apply_inch_alts("POCKET 3mm DEEP", True) == 'POCKET 3mm (.118") DEEP'

    assert hist.undo()
    assert aset.region_gap == REGION_GAP_DEFAULT and aset.callouts == []
    assert hist.redo()
    assert aset.region_gap == 1.25 and len(aset.callouts) == 1

    # hit_test: unselected letter -> leader hit (selects callout); selected letter -> handle with seed_idx
    prims = _rect_segs(0.0, 0.0, 40.0, 20.0)
    wf = lambda s: 1.0 * len(s)
    h_unselected = hit_test(aset, prims, Pt(30.0, 10.0), 0.2, 2.0, wf, selected_cid=None)
    assert h_unselected == Hit("leader", "c1", None)
    h_selected = hit_test(aset, prims, Pt(30.0, 10.0), 0.2, 2.0, wf, selected_cid="c1")
    assert h_selected == Hit("handle", "c1", 1)


def test_region_sidecar_roundtrip_old_files_and_strict_validation(tmp_path):
    dxf = tmp_path / "part.dxf"
    dxf.write_text("0\nEOF\n", encoding="utf-8")
    sp = tmp_path / "part.annot.json"

    aset = AnnotationSet(
        callouts=[
            Callout(
                "c1", "region", "POCKET 5mm DEEP", True, Pt(50.0, 40.0), 2, (),
                style="letters", tag="P1", seeds=(Pt(10.0, 12.5), Pt(25.0, 30.0)),
            )
        ],
        next_seq=2,
        region_gap=0.85,
    )
    save_sidecar(sp, aset, dxf_path=dxf)
    raw = json.loads(sp.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert raw["region_gap"] == 0.85
    assert raw["callouts"][0]["seeds"] == [[10.0, 12.5], [25.0, 30.0]]

    loaded = load_sidecar(sp, dxf_path=dxf)
    assert loaded.warnings == []
    assert loaded.aset.region_gap == 0.85
    assert loaded.aset.callouts[0].seeds == (Pt(10.0, 12.5), Pt(25.0, 30.0))

    # Old sidecar without region_gap or seeds loads unchanged
    del raw["region_gap"]
    raw["callouts"][0] = {
        "cid": "c1",
        "kind": "free",
        "text": "OLD",
        "text_auto": False,
        "note_pos": [1.0, 2.0],
        "color_idx": 0,
        "arrows": [],
    }
    sp_old = tmp_path / "old.annot.json"
    sp_old.write_text(json.dumps(raw), encoding="utf-8")
    res_old = load_sidecar(sp_old, dxf_path=dxf)
    assert res_old.aset.region_gap == REGION_GAP_DEFAULT
    assert res_old.aset.callouts[0].seeds == ()

    # region_gap clamped with warning
    for bad_gap, want in ((0.01, REGION_GAP_MIN), (12.0, REGION_GAP_MAX)):
        g_raw = json.loads(sp.read_text(encoding="utf-8"))
        g_raw["region_gap"] = bad_gap
        p_g = tmp_path / f"gap_{bad_gap}.json"
        p_g.write_text(json.dumps(g_raw), encoding="utf-8")
        r_g = load_sidecar(p_g)
        assert r_g.aset.region_gap == want and any("region_gap" in w for w in r_g.warnings)

    # Validation refusals -> SidecarError, file untouched
    base_bytes = sp.read_bytes()

    def expect_refuse(mutator):
        obj = json.loads(base_bytes.decode("utf-8"))
        mutator(obj)
        bad_p = tmp_path / "bad.annot.json"
        payload = json.dumps(obj)
        bad_p.write_text(payload, encoding="utf-8")
        with pytest.raises(SidecarError):
            load_sidecar(bad_p)
        assert bad_p.read_text(encoding="utf-8") == payload

    expect_refuse(lambda o: o.__setitem__("region_gap", True))
    expect_refuse(lambda o: o.__setitem__("region_gap", "0.5"))
    expect_refuse(lambda o: o["callouts"][0].__setitem__("kind", "pocket_bogus"))
    expect_refuse(lambda o: o["callouts"][0].__setitem__("seeds", "bad"))
    expect_refuse(lambda o: o["callouts"][0].__setitem__("seeds", [[1.0]]))
    expect_refuse(lambda o: o["callouts"][0].__setitem__("seeds", [[True, 2.0]]))
    expect_refuse(
        lambda o: o["callouts"][0].__setitem__(
            "seeds", [[float(i), 0.0] for i in range(MAX_SEEDS_PER_CALLOUT + 1)]
        )
    )
    expect_refuse(
        lambda o: o["callouts"][0].__setitem__(
            "arrows", [{"target_eid": "1", "target_kind": "circle", "anchor": None, "hint": None}]
        )
    )
    expect_refuse(lambda o: o["callouts"][0].__setitem__("kind", "free"))

    # NaN / Infinity text check
    nan_p = tmp_path / "nan.annot.json"
    nan_text = base_bytes.decode("utf-8").replace("0.85", "NaN")
    nan_p.write_text(nan_text, encoding="utf-8")
    with pytest.raises(SidecarError):
        load_sidecar(nan_p)
    assert nan_p.read_text(encoding="utf-8") == nan_text
