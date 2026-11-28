"""Sidecar JSON persistence (`<dxf-stem>.annot.json`) — ADR-037d, ADR-039i.

stdlib json only. Load is STRICT: every failure is a clean ``SidecarError``
and the file is never touched (callers must not overwrite a refused file).
Save is atomic (temp + ``os.replace``).
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from annotate.letters import valid_tag
from annotate.model import (
    CALLOUT_KINDS,
    CALLOUT_STYLES,
    MAX_SEEDS_PER_CALLOUT,
    PALETTE_SIZE,
    REGION_GAP_DEFAULT,
    REGION_GAP_MAX,
    REGION_GAP_MIN,
    TARGET_KINDS,
    AnnotationSet,
    Arrow,
    Callout,
)
from geometry.entities import Pt

SIDECAR_VERSION = 1
MAX_BYTES = 5 * 1024 * 1024
MAX_CALLOUTS = 5000
TEXT_SCALE_MIN = 0.5
TEXT_SCALE_MAX = 3.0

_CID_RE = re.compile(r"^c(\d+)$")


class SidecarError(Exception):
    """Sidecar refused (unreadable, hostile or damaged). File left untouched."""


@dataclass
class SidecarResult:
    aset: AnnotationSet
    warnings: list[str] = field(default_factory=list)


def sidecar_path(dxf_path: Path) -> Path:
    """``part.dxf`` -> ``part.annot.json`` (same folder)."""
    dxf_path = Path(dxf_path)
    return dxf_path.with_name(dxf_path.stem + ".annot.json")


# ------------------------------------------------------------------------ save


def _pt_json(p: Pt | None):
    return None if p is None else [p.x, p.y]


def _to_json(aset: AnnotationSet, dxf_path: Path) -> dict:
    try:
        size = int(Path(dxf_path).stat().st_size)
    except OSError:
        size = 0
    return {
        "version": SIDECAR_VERSION,
        "dxf_name": Path(dxf_path).name,
        "dxf_size": size,
        "text_scale": aset.text_scale,
        "show_inch": aset.show_inch,
        "region_gap": aset.region_gap,
        "next_seq": aset.next_seq,
        "callouts": [
            {
                "cid": c.cid,
                "kind": c.kind,
                "text": c.text,
                "text_auto": c.text_auto,
                "note_pos": [c.note_pos.x, c.note_pos.y],
                "color_idx": c.color_idx,
                "style": c.style,
                "tag": c.tag,
                "seeds": [[p.x, p.y] for p in c.seeds],
                "arrows": [
                    {
                        "target_eid": a.target_eid,
                        "target_kind": a.target_kind,
                        "anchor": a.anchor,
                        "hint": _pt_json(a.hint),
                    }
                    for a in c.arrows
                ],
            }
            for c in aset.callouts
        ],
    }


def save_sidecar(path: Path, aset: AnnotationSet, *, dxf_path: Path) -> None:
    """Atomic write (temp file in the same folder, then ``os.replace``).

    Raises ``OSError`` on I/O failure (callers toast + continue in memory) and
    ``ValueError`` for non-finite numbers. A failure leaves any existing file
    intact and removes the temp file.
    """
    path = Path(path)
    payload = json.dumps(_to_json(aset, dxf_path), indent=2, allow_nan=False, ensure_ascii=False)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


# ------------------------------------------------------------------------ load


def _reject_constant(name: str):
    raise ValueError(f"non-finite JSON constant {name}")


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(v, what: str) -> float:
    if not _is_num(v):
        raise SidecarError(f"{what} must be a number")
    f = float(v)
    if not math.isfinite(f):
        raise SidecarError(f"{what} must be finite")
    return f


def _int(v, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise SidecarError(f"{what} must be an integer")
    return v


def _str(v, what: str) -> str:
    if not isinstance(v, str):
        raise SidecarError(f"{what} must be a string")
    return v


def _bool(v, what: str) -> bool:
    if not isinstance(v, bool):
        raise SidecarError(f"{what} must be true or false")
    return v


def _pt(v, what: str) -> Pt:
    if not isinstance(v, list) or len(v) != 2:
        raise SidecarError(f"{what} must be [x, y]")
    return Pt(_num(v[0], f"{what}[0]"), _num(v[1], f"{what}[1]"))


def _need(d: dict, key: str, what: str):
    if key not in d:
        raise SidecarError(f"{what}: missing '{key}'")
    return d[key]


def _parse_arrow(raw, where: str) -> Arrow:
    if not isinstance(raw, dict):
        raise SidecarError(f"{where} must be an object")
    tk = _str(_need(raw, "target_kind", where), f"{where}.target_kind")
    if tk not in TARGET_KINDS:
        raise SidecarError(f"{where}: unknown target_kind '{tk}'")
    anchor = _need(raw, "anchor", where)
    hint = _need(raw, "hint", where)
    return Arrow(
        target_eid=_str(_need(raw, "target_eid", where), f"{where}.target_eid"),
        target_kind=tk,
        anchor=None if anchor is None else _num(anchor, f"{where}.anchor"),
        hint=None if hint is None else _pt(hint, f"{where}.hint"),
    )


def _parse_callout(raw, index: int) -> Callout:
    where = f"callouts[{index}]"
    if not isinstance(raw, dict):
        raise SidecarError(f"{where} must be an object")
    kind = _str(_need(raw, "kind", where), f"{where}.kind")
    if kind not in CALLOUT_KINDS:
        raise SidecarError(f"{where}: unknown kind '{kind}'")
    color_idx = _int(_need(raw, "color_idx", where), f"{where}.color_idx")
    if not 0 <= color_idx < PALETTE_SIZE:
        raise SidecarError(f"{where}: color_idx {color_idx} out of range 0..{PALETTE_SIZE - 1}")
    arrows_raw = _need(raw, "arrows", where)
    if not isinstance(arrows_raw, list):
        raise SidecarError(f"{where}.arrows must be a list")
    style = raw.get("style", "arrow")  # optional (ADR-040): missing -> default
    if not isinstance(style, str) or style not in CALLOUT_STYLES:
        raise SidecarError(f"{where}: unknown style {style!r}")
    tag = raw.get("tag")  # optional: missing / null -> auto
    if tag is not None and (not isinstance(tag, str) or not valid_tag(tag)):
        raise SidecarError(f"{where}: invalid tag {tag!r} (1-3 printable WinAnsi characters)")
    if "seeds" in raw:
        seeds_raw = raw["seeds"]
        if not isinstance(seeds_raw, list):
            raise SidecarError(f"{where}.seeds must be a list")
        if len(seeds_raw) > MAX_SEEDS_PER_CALLOUT:
            raise SidecarError(
                f"{where}: too many seeds ({len(seeds_raw)}; limit {MAX_SEEDS_PER_CALLOUT})"
            )
        seeds = tuple(_pt(s, f"{where}.seeds[{j}]") for j, s in enumerate(seeds_raw))
    else:
        seeds = ()
    if kind == "region" and arrows_raw:
        raise SidecarError(f"{where}: region callout cannot have arrows")
    if kind != "region" and seeds:
        raise SidecarError(f"{where}: only region callouts may have seeds")
    return Callout(
        cid=_str(_need(raw, "cid", where), f"{where}.cid"),
        kind=kind,
        text=_str(_need(raw, "text", where), f"{where}.text"),
        text_auto=_bool(_need(raw, "text_auto", where), f"{where}.text_auto"),
        note_pos=_pt(_need(raw, "note_pos", where), f"{where}.note_pos"),
        color_idx=color_idx,
        arrows=tuple(_parse_arrow(a, f"{where}.arrows[{j}]") for j, a in enumerate(arrows_raw)),
        style=style,
        tag=tag,
        seeds=seeds,
    )


def load_sidecar(path: Path, *, dxf_path: Path | None = None) -> SidecarResult:
    """Strict load. Raises ``SidecarError`` for any problem (see ADR-039i)."""
    path = Path(path)
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise SidecarError(f"sidecar is too large ({size} bytes; limit {MAX_BYTES})")
        text = path.read_bytes().decode("utf-8")
        root = json.loads(text, parse_constant=_reject_constant)
    except SidecarError:
        raise
    except OSError as exc:
        raise SidecarError(f"cannot read sidecar: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise SidecarError(f"sidecar is not valid UTF-8: {exc}") from exc
    except (ValueError, RecursionError) as exc:  # JSONDecodeError is a ValueError
        raise SidecarError(f"sidecar is not valid JSON: {exc}") from exc

    if not isinstance(root, dict):
        raise SidecarError("sidecar root must be an object")
    version = _need(root, "version", "sidecar")
    if isinstance(version, bool) or version != SIDECAR_VERSION:
        raise SidecarError(f"unsupported sidecar version {version!r} (this app reads version {SIDECAR_VERSION})")
    dxf_name = _str(_need(root, "dxf_name", "sidecar"), "dxf_name")
    dxf_size = _int(_need(root, "dxf_size", "sidecar"), "dxf_size")
    text_scale = _num(_need(root, "text_scale", "sidecar"), "text_scale")
    show_inch = _bool(_need(root, "show_inch", "sidecar"), "show_inch")
    region_gap = (
        _num(root["region_gap"], "region_gap")
        if "region_gap" in root
        else REGION_GAP_DEFAULT
    )
    next_seq = _int(_need(root, "next_seq", "sidecar"), "next_seq")
    callouts_raw = _need(root, "callouts", "sidecar")
    if not isinstance(callouts_raw, list):
        raise SidecarError("callouts must be a list")
    if len(callouts_raw) > MAX_CALLOUTS:
        raise SidecarError(f"too many callouts ({len(callouts_raw)}; limit {MAX_CALLOUTS})")

    callouts = [_parse_callout(c, i) for i, c in enumerate(callouts_raw)]
    seen: set[str] = set()
    max_n = 0
    for c in callouts:
        if c.cid in seen:
            raise SidecarError(f"duplicate callout id '{c.cid}'")
        seen.add(c.cid)
        m = _CID_RE.match(c.cid)
        if m:
            max_n = max(max_n, int(m.group(1)))

    warnings: list[str] = []
    if not TEXT_SCALE_MIN <= text_scale <= TEXT_SCALE_MAX:
        clamped = max(TEXT_SCALE_MIN, min(TEXT_SCALE_MAX, text_scale))
        warnings.append(f"text_scale {text_scale:g} out of range; clamped to {clamped:g}")
        text_scale = clamped
    if not REGION_GAP_MIN <= region_gap <= REGION_GAP_MAX:
        clamped_gap = max(REGION_GAP_MIN, min(REGION_GAP_MAX, region_gap))
        warnings.append(f"region_gap {region_gap:g} out of range; clamped to {clamped_gap:g}")
        region_gap = clamped_gap
    if next_seq <= max_n:
        warnings.append(f"next_seq {next_seq} collided with existing ids; raised to {max_n + 1}")
        next_seq = max_n + 1
    if next_seq < 1:
        next_seq = 1
    if dxf_path is not None:
        dxf_path = Path(dxf_path)
        if dxf_path.name.casefold() != dxf_name.casefold():
            warnings.append(f"sidecar was made for '{dxf_name}', not '{dxf_path.name}'")
        else:
            try:
                actual = dxf_path.stat().st_size
            except OSError:
                actual = None
            if actual is not None and actual != dxf_size:
                warnings.append("the DXF has changed size since these annotations were saved")

    aset = AnnotationSet(
        callouts=callouts,
        next_seq=next_seq,
        text_scale=text_scale,
        show_inch=show_inch,
        region_gap=region_gap,
    )
    return SidecarResult(aset, warnings)
