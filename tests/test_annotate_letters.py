"""Letters mode (ADR-040): pure helpers, hit-test and sidecar. Tk-free."""
import json
from dataclasses import replace

import pytest

from annotate.hit import hit_test
from annotate.letters import (
    callout_labels,
    letter_position,
    letter_seq,
    valid_tag,
)
from annotate.model import AnnotationSet, Arrow, Callout
from annotate.resolve import ResolvedTarget
from annotate.sidecar import SidecarError, load_sidecar, save_sidecar
from geometry.entities import Arc, Circ, PointEnt, Pt, Seg

H = 2.0


def _co(cid, style="arrow", tag=None, arrows=(), pos=Pt(50.0, 50.0), text="x"):
    return Callout(cid, "hole", text, False, pos, 0, tuple(arrows), style, tag)


# ------------------------------------------------------------ letter sequence


def test_letters_sequence_a_to_z_then_aa():
    seq = [letter_seq(i) for i in range(30)]
    assert seq[0] == "A" and seq[1] == "B" and seq[25] == "Z"
    assert seq[26:30] == ["AA", "AB", "AC", "AD"]
    assert letter_seq(26 + 25) == "AZ" and letter_seq(26 + 26) == "BA"
    assert letter_seq(26 + 26 * 26 - 1) == "ZZ" and letter_seq(26 + 26 * 26) == "AAA"
    with pytest.raises(ValueError):
        letter_seq(-1)


def test_letters_labels_count_letters_callouts_only_and_tag_overrides():
    cos = [
        _co("c1"),                       # arrow  -> #1
        _co("c2", "letters"),            # A
        _co("c3"),                       # arrow  -> #3
        _co("c4", "letters", tag="F"),   # custom F (still consumes a letter slot)
        _co("c5", "letters"),            # C
        _co("c6", "letters", tag="F"),   # duplicates allowed
    ]
    assert callout_labels(cos) == ["#1", "A", "#3", "F", "C", "F"]
    many = [_co(f"c{i}", "letters") for i in range(28)]
    labels = callout_labels(many)
    assert labels[25] == "Z" and labels[26] == "AA" and labels[27] == "AB"


@pytest.mark.parametrize("tag", ["F", "AB", "A1", "\u00d8", "\u00b0x", "abc", "1"])
def test_letters_valid_tags(tag):
    assert valid_tag(tag)


@pytest.mark.parametrize("tag", ["", " ", "abcd", "\x01", "A\nB", "\u03a9", "\u2192", None, 5, ["A"]])
def test_letters_invalid_tags(tag):
    assert not valid_tag(tag)


# ----------------------------------------------------------- letter positions


def _rt(kind, g):
    return ResolvedTarget(True, kind, g)


def test_letters_position_circle_outside_rim_toward_note_and_plus_x_when_undefined():
    c = Circ("C", Pt(20.0, 30.0), 3.0)
    p = letter_position(_rt("circle", c), Pt(100.0, 30.0), H)
    assert (p.x, p.y) == pytest.approx((20.0 + 3.0 + 0.8 * H, 30.0))
    q = letter_position(_rt("circle", c), Pt(20.0, 100.0), H)  # note straight above
    assert (q.x, q.y) == pytest.approx((20.0, 30.0 + 3.0 + 0.8 * H))
    z = letter_position(_rt("circle", c), c.center, H)  # undefined direction -> +x
    assert (z.x, z.y) == pytest.approx((20.0 + 3.0 + 0.8 * H, 30.0))


def test_letters_position_line_midpoint_plus_left_normal():
    s = Seg("L", Pt(0.0, 0.0), Pt(10.0, 0.0))
    p = letter_position(_rt("line", s), Pt(0.0, -50.0), H)  # the note side must not matter
    assert (p.x, p.y) == pytest.approx((5.0, 1.0 * H))
    v = Seg("V", Pt(0.0, 0.0), Pt(0.0, 10.0))
    q = letter_position(_rt("line", v), Pt(50.0, 5.0), H)
    assert (q.x, q.y) == pytest.approx((-1.0 * H, 5.0))
    deg = Seg("D", Pt(1.0, 1.0), Pt(1.0, 1.0))
    r = letter_position(_rt("line", deg), Pt(0.0, 0.0), H)
    assert (r.x, r.y) == pytest.approx((1.0, 1.0 + H))


def test_letters_position_arc_midpoint_outward_and_point_up_right():
    a = Arc("A", Pt(0.0, 0.0), 4.0, 0.0, 90.0)
    p = letter_position(_rt("arc", a), Pt(-9.0, -9.0), H)
    d = (4.0 + 0.8 * H) * 0.7071067811865476
    assert (p.x, p.y) == pytest.approx((d, d))
    wrap = Arc("W", Pt(0.0, 0.0), 4.0, 350.0, 10.0)  # end < start: midpoint at 0 deg
    w = letter_position(_rt("arc", wrap), Pt(0.0, 0.0), H)
    assert (w.x, w.y) == pytest.approx((4.0 + 0.8 * H, 0.0), abs=1e-9)
    pt = PointEnt("P", Pt(7.0, 8.0))
    q = letter_position(_rt("point", pt), Pt(0.0, 0.0), H)
    assert (q.x, q.y) == pytest.approx((7.0 + 0.8 * H, 8.0 + 0.8 * H))


def test_letters_position_orphan_raises():
    with pytest.raises(ValueError):
        letter_position(ResolvedTarget(False, "circle", None), Pt(0.0, 0.0), H)


# -------------------------------------------------------------------- hit test

PRIMS = [Circ("C1", Pt(20.0, 30.0), 3.0), Circ("C2", Pt(60.0, 30.0), 3.0)]


def _wf(s):
    return 1.0 * len(s)


def _letters_set(selected_style="letters"):
    arrows = (Arrow("C1", "circle", 90.0), Arrow("C2", "circle"))
    return AnnotationSet(callouts=[_co("c1", selected_style, arrows=arrows, pos=Pt(30.0, 90.0))])


def _spot(aset, i):
    co = aset.callouts[0]
    w = max(_wf(l) for l in co.text.split("\n")) + 0.6 * H
    h = 1.25 * H + 0.6 * H
    centre = Pt(co.note_pos.x + w / 2, co.note_pos.y - h / 2)
    from annotate.letters import letter_spot
    from annotate.resolve import resolve_arrow

    a = co.arrows[i]
    return letter_spot(resolve_arrow(PRIMS, a), a, centre, H)


def test_letters_hit_letter_is_a_handle_for_the_selected_callout_only():
    aset = _letters_set()
    p0, p1 = _spot(aset, 0), _spot(aset, 1)
    h = hit_test(aset, PRIMS, p1, 0.1, H, _wf, selected_cid="c1")
    assert (h.kind, h.cid, h.arrow_index) == ("handle", "c1", 1)
    h0 = hit_test(aset, PRIMS, p0, 0.1, H, _wf, selected_cid="c1")
    assert (h0.kind, h0.arrow_index) == ("handle", 0)
    assert hit_test(aset, PRIMS, p1, 0.1, H, _wf, selected_cid=None) is None
    # nearby but outside 0.7*H -> nothing
    assert hit_test(aset, PRIMS, Pt(p1.x, p1.y + 0.7 * H + 0.5), 0.1, H, _wf, selected_cid="c1") is None


def test_letters_hit_old_arrow_handle_and_leader_regions_are_gone():
    aset = _letters_set()
    # the pinned anchor point of arrow 0 (rim at 90 deg) is NOT a handle in letters mode
    assert hit_test(aset, PRIMS, Pt(20.0, 33.0), 0.1, H, _wf, selected_cid="c1") is None
    # a point on the would-be leader between note and target is not a hit either
    arrow_set = _letters_set("arrow")
    from annotate.hit import arrow_tip
    from annotate.resolve import box_edge_point, note_box, resolve_arrow

    co = arrow_set.callouts[0]
    box = note_box(co, H, _wf)
    centre = Pt((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    tip = arrow_tip(resolve_arrow(PRIMS, co.arrows[1]), co.arrows[1], centre)
    start = box_edge_point(box, tip)
    mid = Pt((start.x + tip.x) / 2, (start.y + tip.y) / 2)
    assert hit_test(arrow_set, PRIMS, mid, 0.1, H, _wf).kind == "leader"
    assert hit_test(aset, PRIMS, mid, 0.1, H, _wf) is None


def test_letters_hit_note_body_still_hits():
    aset = _letters_set()
    co = aset.callouts[0]
    h = hit_test(aset, PRIMS, Pt(co.note_pos.x + 0.5, co.note_pos.y - 0.5), 0.1, H, _wf)
    assert (h.kind, h.cid) == ("note", "c1")


# --------------------------------------------------------------------- sidecar


def _aset():
    return AnnotationSet(
        callouts=[
            _co("c1", "letters", "F", [Arrow("C1", "circle", None, Pt(1.0, 2.0))]),
            _co("c2", "letters", None, [Arrow("C2", "circle", 45.0)]),
            _co("c3", "arrow"),
        ],
        next_seq=4,
    )


def _roundtrip(tmp_path, aset):
    dxf = tmp_path / "part.dxf"
    dxf.write_text("0\nEOF\n")
    p = tmp_path / "part.annot.json"
    save_sidecar(p, aset, dxf_path=dxf)
    return p, dxf


def test_letters_sidecar_roundtrip_style_and_tag(tmp_path):
    aset = _aset()
    p, dxf = _roundtrip(tmp_path, aset)
    got = load_sidecar(p, dxf_path=dxf).aset
    assert got.callouts == aset.callouts
    assert [(c.style, c.tag) for c in got.callouts] == [
        ("letters", "F"), ("letters", None), ("arrow", None)]
    root = json.loads(p.read_text(encoding="utf-8"))
    assert root["version"] == 1
    assert all("style" in c and "tag" in c for c in root["callouts"])  # always written
    assert root["callouts"][1]["tag"] is None


def test_letters_sidecar_old_file_without_keys_loads_with_defaults(tmp_path):
    p, dxf = _roundtrip(tmp_path, _aset())
    root = json.loads(p.read_text(encoding="utf-8"))
    for c in root["callouts"]:
        del c["style"], c["tag"]
    p.write_text(json.dumps(root), encoding="utf-8")
    res = load_sidecar(p, dxf_path=dxf)
    assert [(c.style, c.tag) for c in res.aset.callouts] == [("arrow", None)] * 3
    assert res.warnings == []


@pytest.mark.parametrize(
    "key,value",
    [
        ("style", "bogus"), ("style", ""), ("style", 5), ("style", None), ("style", ["letters"]),
        ("tag", 5), ("tag", ""), ("tag", " "), ("tag", "abcd"), ("tag", "\x01"),
        ("tag", "\u03a9"), ("tag", ["F"]), ("tag", True),
    ],
)
def test_letters_sidecar_refuses_bad_style_or_tag(tmp_path, key, value):
    p, dxf = _roundtrip(tmp_path, _aset())
    root = json.loads(p.read_text(encoding="utf-8"))
    root["callouts"][0][key] = value
    text = json.dumps(root)
    p.write_text(text, encoding="utf-8")
    with pytest.raises(SidecarError):
        load_sidecar(p, dxf_path=dxf)
    assert p.read_text(encoding="utf-8") == text  # never touched


def test_letters_callout_defaults_keep_old_positional_constructions_valid():
    co = Callout("c1", "hole", "t", True, Pt(0.0, 0.0), 0, ())
    assert (co.style, co.tag) == ("arrow", None)
    assert replace(co, style="letters").style == "letters"
