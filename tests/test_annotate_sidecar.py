"""A1 gate 7 — sidecar round-trip, atomic write, strict validation (ADR-039i).

Every refusal is a clean SidecarError and the file is never overwritten.
"""
import copy
import json
import os

import pytest

from annotate import sidecar
from annotate.model import AnnotationSet, Arrow, Callout
from annotate.sidecar import (
    SidecarError,
    SidecarResult,
    load_sidecar,
    save_sidecar,
    sidecar_path,
)
from geometry.entities import Pt


def _aset():
    return AnnotationSet(
        callouts=[
            Callout(
                "c1", "hole", "4X \u00d86.35 THRU", True, Pt(10.0, 20.0), 0,
                (
                    Arrow("8A", "circle", None, Pt(1.0, 2.0)),
                    Arrow("8B", "circle", 135.5, None),
                ),
            ),
            Callout("c3", "line", "V-GROOVE 90\u00b0 x ___ DEEP", False, Pt(-5.5, 7.25), 7,
                    (Arrow("L1", "line", 0.25, Pt(0.0, 0.0)),)),
            Callout("c2", "free", "", False, Pt(0.0, 0.0), 3, ()),
        ],
        next_seq=4,
        text_scale=1.5,
        show_inch=True,
    )


def _valid() -> dict:
    return {
        "version": 1, "dxf_name": "part.dxf", "dxf_size": 10,
        "text_scale": 1.0, "show_inch": False, "next_seq": 3,
        "callouts": [
            {"cid": "c1", "kind": "hole", "text": "x", "text_auto": True,
             "note_pos": [1.0, 2.0], "color_idx": 0,
             "arrows": [{"target_eid": "8A", "target_kind": "circle", "anchor": None, "hint": [1.0, 2.0]}]},
            {"cid": "c2", "kind": "free", "text": "", "text_auto": False,
             "note_pos": [3, 4], "color_idx": 7, "arrows": []},
        ],
    }


@pytest.fixture
def dxf(tmp_path):
    p = tmp_path / "part.dxf"
    p.write_bytes(b"0" * 10)
    return p


def _write(tmp_path, obj, name="part.annot.json", raw=None):
    p = tmp_path / name
    if raw is not None:
        p.write_bytes(raw)
    else:
        p.write_text(json.dumps(obj), encoding="utf-8")
    return p


def _refuses(tmp_path, obj=None, raw=None, match=None, **kw):
    p = _write(tmp_path, obj, raw=raw)
    before = p.read_bytes()
    with pytest.raises(SidecarError, match=match):
        load_sidecar(p, **kw)
    assert p.read_bytes() == before  # never overwritten / modified


def test_annotate_sidecar_path():
    from pathlib import Path

    assert sidecar_path(Path("C:/x/part.dxf")) == Path("C:/x/part.annot.json")
    assert sidecar_path(Path("a/base-AI.DXF")) == Path("a/base-AI.annot.json")


def test_annotate_sidecar_roundtrip(tmp_path, dxf):
    a = _aset()
    p = sidecar_path(dxf)
    save_sidecar(p, a, dxf_path=dxf)
    res = load_sidecar(p, dxf_path=dxf)
    assert isinstance(res, SidecarResult)
    assert res.warnings == []
    assert res.aset == a
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw["version"] == 1 and raw["dxf_name"] == "part.dxf" and raw["dxf_size"] == 10
    assert raw["callouts"][0]["arrows"][0]["hint"] == [1.0, 2.0]
    assert raw["callouts"][0]["arrows"][1]["anchor"] == 135.5
    # unicode is stored as-is (utf-8), not mangled
    assert "\u00d8" in p.read_text(encoding="utf-8")


def test_annotate_sidecar_empty_set_roundtrips_and_is_kept(tmp_path, dxf):
    p = sidecar_path(dxf)
    save_sidecar(p, AnnotationSet(), dxf_path=dxf)
    assert p.exists()
    res = load_sidecar(p, dxf_path=dxf)
    assert res.aset == AnnotationSet() and res.warnings == []


def test_annotate_sidecar_atomic_write_leaves_old_file_and_no_temp_on_failure(tmp_path, dxf, monkeypatch):
    p = sidecar_path(dxf)
    save_sidecar(p, _aset(), dxf_path=dxf)
    good = p.read_bytes()

    def boom(src, dst):
        raise PermissionError("simulated sharing violation")

    monkeypatch.setattr(sidecar.os, "replace", boom)
    changed = _aset()
    changed.text_scale = 2.0
    with pytest.raises(PermissionError):
        save_sidecar(p, changed, dxf_path=dxf)
    assert p.read_bytes() == good
    assert sorted(x.name for x in tmp_path.iterdir()) == ["part.annot.json", "part.dxf"]  # temp removed


def test_annotate_sidecar_atomic_write_replaces_existing(tmp_path, dxf):
    p = sidecar_path(dxf)
    save_sidecar(p, _aset(), dxf_path=dxf)
    b = _aset()
    b.callouts.clear()
    save_sidecar(p, b, dxf_path=dxf)
    assert load_sidecar(p).aset.callouts == []
    assert [x.name for x in tmp_path.iterdir() if x.name.endswith(".tmp")] == []


def test_annotate_sidecar_save_rejects_non_finite(tmp_path, dxf):
    a = _aset()
    a.text_scale = float("nan")
    p = sidecar_path(dxf)
    with pytest.raises(ValueError):
        save_sidecar(p, a, dxf_path=dxf)
    assert not p.exists() and not (tmp_path / "part.annot.json.tmp").exists()


def test_annotate_sidecar_valid_minimal_loads(tmp_path):
    res = load_sidecar(_write(tmp_path, _valid()))
    assert [c.cid for c in res.aset.callouts] == ["c1", "c2"]
    assert res.aset.callouts[1].note_pos == Pt(3.0, 4.0)  # ints accepted
    assert res.warnings == []


# ------------------------------------------------------------ refusals


def test_annotate_sidecar_refuses_missing_file(tmp_path):
    with pytest.raises(SidecarError, match="cannot read"):
        load_sidecar(tmp_path / "nope.annot.json")


def test_annotate_sidecar_refuses_oversize(tmp_path, monkeypatch):
    p = _write(tmp_path, _valid())
    monkeypatch.setattr(sidecar, "MAX_BYTES", 10)
    with pytest.raises(SidecarError, match="too large"):
        load_sidecar(p)
    p2 = tmp_path / "big.annot.json"
    p2.write_bytes(b" " * (5 * 1024 * 1024 + 1))
    monkeypatch.setattr(sidecar, "MAX_BYTES", 5 * 1024 * 1024)
    with pytest.raises(SidecarError, match="too large"):
        load_sidecar(p2)


def test_annotate_sidecar_refuses_malformed_json_and_encoding(tmp_path):
    _refuses(tmp_path, raw=b"{not json", match="not valid JSON")
    _refuses(tmp_path, raw=b"", match="not valid JSON")
    _refuses(tmp_path, raw=b"\xff\xfe\x00bad", match="UTF-8")
    _refuses(tmp_path, raw=b"[" * 100000, match="not valid JSON")  # RecursionError path


def test_annotate_sidecar_refuses_non_dict_root(tmp_path):
    for root in ([], [1, 2], "str", 5, None, True):
        _refuses(tmp_path, root, match="root must be an object")


@pytest.mark.parametrize("const", ["NaN", "Infinity", "-Infinity"])
def test_annotate_sidecar_refuses_nan_infinity_constants(tmp_path, const):
    text = json.dumps(_valid()).replace('"text_scale": 1.0', f'"text_scale": {const}')
    assert const in text
    _refuses(tmp_path, raw=text.encode(), match="not valid JSON")


def test_annotate_sidecar_refuses_overflowed_float_literal(tmp_path):
    text = json.dumps(_valid()).replace('"note_pos": [1.0, 2.0]', '"note_pos": [1e999, 2.0]')
    _refuses(tmp_path, raw=text.encode(), match="finite")


def _mutations():
    def top(key, value):
        def f(d):
            d[key] = value
        return f

    def drop(key):
        def f(d):
            del d[key]
        return f

    def co(key, value):
        def f(d):
            d["callouts"][0][key] = value
        return f

    def co_drop(key):
        def f(d):
            del d["callouts"][0][key]
        return f

    def arrow(key, value):
        def f(d):
            d["callouts"][0]["arrows"][0][key] = value
        return f

    def arrow_drop(key):
        def f(d):
            del d["callouts"][0]["arrows"][0][key]
        return f

    cases = {
        "missing_version": drop("version"),
        "version_2": top("version", 2),
        "version_0": top("version", 0),
        "version_str": top("version", "1"),
        "version_bool": top("version", True),
        "missing_callouts": drop("callouts"),
        "missing_dxf_name": drop("dxf_name"),
        "missing_dxf_size": drop("dxf_size"),
        "missing_text_scale": drop("text_scale"),
        "missing_show_inch": drop("show_inch"),
        "missing_next_seq": drop("next_seq"),
        "callouts_not_list": top("callouts", {}),
        "callouts_with_non_dict": top("callouts", [5]),
        "dxf_name_not_str": top("dxf_name", 5),
        "dxf_size_float": top("dxf_size", 1.5),
        "dxf_size_bool": top("dxf_size", True),
        "text_scale_str": top("text_scale", "1"),
        "text_scale_bool": top("text_scale", True),
        "text_scale_null": top("text_scale", None),
        "show_inch_int": top("show_inch", 1),
        "next_seq_float": top("next_seq", 3.0),
        "next_seq_str": top("next_seq", "3"),
        "kind_unknown": co("kind", "spline"),
        "kind_not_str": co("kind", 3),
        "cid_not_str": co("cid", 7),
        "text_not_str": co("text", None),
        "text_auto_not_bool": co("text_auto", "yes"),
        "note_pos_not_list": co("note_pos", "1,2"),
        "note_pos_wrong_len": co("note_pos", [1.0]),
        "note_pos_three": co("note_pos", [1.0, 2.0, 3.0]),
        "note_pos_str_item": co("note_pos", ["1", 2.0]),
        "note_pos_null_item": co("note_pos", [None, 2.0]),
        "color_idx_8": co("color_idx", 8),
        "color_idx_neg": co("color_idx", -1),
        "color_idx_float": co("color_idx", 1.0),
        "color_idx_bool": co("color_idx", True),
        "color_idx_str": co("color_idx", "1"),
        "color_idx_big": co("color_idx", 10**20),
        "co_missing_cid": co_drop("cid"),
        "co_missing_kind": co_drop("kind"),
        "co_missing_text": co_drop("text"),
        "co_missing_text_auto": co_drop("text_auto"),
        "co_missing_note_pos": co_drop("note_pos"),
        "co_missing_color": co_drop("color_idx"),
        "co_missing_arrows": co_drop("arrows"),
        "arrows_not_list": co("arrows", {}),
        "arrow_not_dict": co("arrows", [3]),
        "target_kind_unknown": arrow("target_kind", "polyline"),
        "target_kind_not_str": arrow("target_kind", None),
        "target_eid_not_str": arrow("target_eid", 8),
        "anchor_str": arrow("anchor", "90"),
        "anchor_bool": arrow("anchor", False),
        "hint_not_list": arrow("hint", "1,2"),
        "hint_wrong_len": arrow("hint", [1.0]),
        "hint_str_item": arrow("hint", ["a", "b"]),
        "arrow_missing_eid": arrow_drop("target_eid"),
        "arrow_missing_kind": arrow_drop("target_kind"),
        "arrow_missing_anchor": arrow_drop("anchor"),
        "arrow_missing_hint": arrow_drop("hint"),
    }
    return cases


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_annotate_sidecar_refuses_bad_shape_and_types(tmp_path, name):
    d = copy.deepcopy(_valid())
    _mutations()[name](d)
    _refuses(tmp_path, d)


def test_annotate_sidecar_refuses_duplicate_cid(tmp_path):
    d = _valid()
    d["callouts"][1]["cid"] = "c1"
    _refuses(tmp_path, d, match="duplicate")


def test_annotate_sidecar_refuses_too_many_callouts(tmp_path):
    d = _valid()
    proto = d["callouts"][1]
    d["callouts"] = [dict(proto, cid=f"c{i}") for i in range(1, 5002)]
    d["next_seq"] = 6000
    _refuses(tmp_path, d, match="too many")
    d["callouts"] = d["callouts"][:5000]  # exactly the cap is fine
    p = _write(tmp_path, d)
    assert len(load_sidecar(p).aset.callouts) == 5000


def test_annotate_sidecar_refusal_is_never_an_unexpected_exception_type(tmp_path):
    # hostile-but-parseable junk must not leak KeyError/TypeError/ValueError
    for junk in ({}, {"version": 1}, {"version": 1, "callouts": [None]}, {"version": {}}):
        p = _write(tmp_path, junk)
        with pytest.raises(SidecarError):
            load_sidecar(p)


# --------------------------------------------------------- soft fixes


def test_annotate_sidecar_text_scale_clamped_with_warning(tmp_path):
    for raw, want in ((9.0, 3.0), (0.01, 0.5), (-4, 0.5)):
        d = _valid()
        d["text_scale"] = raw
        res = load_sidecar(_write(tmp_path, d))
        assert res.aset.text_scale == want
        assert any("text_scale" in w for w in res.warnings)
    d = _valid()
    d["text_scale"] = 3.0
    assert load_sidecar(_write(tmp_path, d)).warnings == []  # in range (inclusive)


def test_annotate_sidecar_next_seq_collision_raised_with_warning(tmp_path):
    d = _valid()
    d["next_seq"] = 1  # collides with c1, c2
    d["callouts"][1]["cid"] = "c12"
    res = load_sidecar(_write(tmp_path, d))
    assert res.aset.next_seq == 13
    assert any("next_seq" in w for w in res.warnings)
    d["next_seq"] = 13
    res = load_sidecar(_write(tmp_path, d))
    assert res.aset.next_seq == 13 and res.warnings == []
    # non-numeric cids never collide
    d["callouts"][0]["cid"] = "custom"
    d["next_seq"] = 13
    assert load_sidecar(_write(tmp_path, d)).warnings == []
    # no callouts, nonsense next_seq -> raised to 1
    d = _valid()
    d["callouts"] = []
    d["next_seq"] = -5
    res = load_sidecar(_write(tmp_path, d))
    assert res.aset.next_seq == 1


def test_annotate_sidecar_name_and_size_mismatch_warn_only(tmp_path, dxf):
    d = _valid()  # dxf_name part.dxf, size 10 -> matches dxf fixture
    p = _write(tmp_path, d)
    assert load_sidecar(p, dxf_path=dxf).warnings == []
    d["dxf_size"] = 999
    res = load_sidecar(_write(tmp_path, d), dxf_path=dxf)
    assert len(res.aset.callouts) == 2 and any("size" in w for w in res.warnings)
    d["dxf_size"] = 10
    d["dxf_name"] = "other.dxf"
    res = load_sidecar(_write(tmp_path, d), dxf_path=dxf)
    assert len(res.aset.callouts) == 2 and any("other.dxf" in w for w in res.warnings)
    # case-only difference is not a mismatch (Windows)
    d["dxf_name"] = "PART.DXF"
    assert load_sidecar(_write(tmp_path, d), dxf_path=dxf).warnings == []
    # without dxf_path nothing is compared
    assert load_sidecar(_write(tmp_path, d)).warnings == []


def test_annotate_sidecar_file_not_overwritten_by_load(tmp_path):
    p = _write(tmp_path, _valid())
    stamp = (p.stat().st_mtime_ns, p.read_bytes())
    load_sidecar(p)
    assert (p.stat().st_mtime_ns, p.read_bytes()) == stamp
    assert os.listdir(tmp_path) == ["part.annot.json"]
