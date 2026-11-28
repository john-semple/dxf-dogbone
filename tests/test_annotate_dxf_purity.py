"""A1 gate 8 — DXF purity: annotations never reach the exported DXF (ADR-037a).

ezdxf stamps every save with a Julian-date timestamp, fresh GUIDs and a
version/timestamp comment, so two exports of the SAME state already differ in
raw bytes with no annotations anywhere. The comparison therefore masks exactly
those volatile tokens (documented deviation from "byte-identical"); everything
else — every entity, table, handle, header value — must match exactly.
"""
import ast
import copy
import re
from pathlib import Path

from annotate.model import AnnotationSet, Arrow, Callout
from dxf_io import export, load
from geometry.entities import Pt

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "samples" / "base-rectangular-before-AI.DXF"

_VOLATILE = [
    (re.compile(rb"\d{7}\.\d+"), b"<JULIAN>"),
    (re.compile(rb"\{[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\}"), b"<GUID>"),
    (re.compile(rb"\d+\.\d+\.\d+ @ \d{4}-\d\d-\d\dT[0-9:.+\-]+"), b"<EZDXF-STAMP>"),
]


def _normalized(path: Path) -> bytes:
    data = path.read_bytes()
    for rx, repl in _VOLATILE:
        data = rx.sub(repl, data)
    return data


def _big_aset(state) -> AnnotationSet:
    eids = [e.eid for e in state.primitives][:5]
    callouts = [
        Callout(f"c{i + 1}", "line", f"NOTE {i} \u00d86.35", False, Pt(10.0 * i, 5.0), i % 8,
                (Arrow(eid, "line", 0.5, Pt(1.0, 2.0)),))
        for i, eid in enumerate(eids)
    ]
    return AnnotationSet(callouts=callouts, next_seq=len(callouts) + 1, text_scale=2.0, show_inch=True)


def test_annotate_dxf_export_identical_with_and_without_annotations(tmp_path):
    lr = load(SAMPLE)
    state = lr.model_state
    before = copy.deepcopy(state)
    aset = _big_aset(state)
    assert aset.callouts  # non-empty set exists while exporting
    aset_before = copy.deepcopy(aset)

    out_a = tmp_path / "plain.dxf"
    out_b = tmp_path / "with_annotations.dxf"
    ra = export(state, lr.header, out_a)
    rb = export(state, lr.header, out_b)  # export has no annotation input at all
    assert ra.written and rb.written
    assert _normalized(out_a) == _normalized(out_b)
    # the export log is timestamp-free and must match byte for byte (modulo the file name line, if any)
    log_a = Path(str(out_a) + ".export_log.md").read_text(encoding="utf-8")
    log_b = Path(str(out_b) + ".export_log.md").read_text(encoding="utf-8")
    assert log_a == log_b
    # no annotation text leaked into the DXF
    assert b"NOTE" not in out_b.read_bytes()
    assert b"annot" not in out_b.read_bytes().lower()
    # export is pure with respect to both documents
    assert state.primitives == before.primitives and state.next_seq == before.next_seq
    assert aset == aset_before


def test_annotate_dxf_io_never_imports_annotate_or_pdf_io():
    banned = {"annotate", "pdf_io"}
    offenders = []
    for py in sorted((ROOT / "dxf_io").glob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                if n in banned:
                    offenders.append(f"{py.name}: {n}")
    assert not offenders, offenders
