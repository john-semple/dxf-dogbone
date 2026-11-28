"""tools/verify_annotate.py smoke: builds the A1 manual-check PDF headlessly."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_tool():
    spec = importlib.util.spec_from_file_location("verify_annotate", ROOT / "tools" / "verify_annotate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_annotate_verify_harness_writes_pdf_without_warnings(tmp_path, capsys):
    mod = _load_tool()
    out = tmp_path / "check.pdf"
    assert mod.main(["--out", str(out)]) == 0
    assert out.read_bytes().startswith(b"%PDF")
    text = capsys.readouterr().out
    assert "warnings:    none" in text
    assert "2X \u00d85.1 THRU" in text


def test_annotate_verify_harness_callouts_target_holes_and_line():
    mod = _load_tool()
    from dxf_io import load

    state = load(mod.SAMPLE).model_state
    aset = mod.build_annotations(state)
    assert [c.cid for c in aset.callouts] == ["c1", "c2"]
    assert [a.target_eid for a in aset.callouts[0].arrows] == ["BB", "BC"]
    assert aset.callouts[1].arrows[0].target_kind == "line"
    assert aset.next_seq == 3
