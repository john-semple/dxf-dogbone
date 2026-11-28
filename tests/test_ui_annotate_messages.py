"""Pinned annotate/PDF strings and palette keys (Tk-free, M-ANNOTATE A2a)."""
import re

import ui.messages as m
from ui.theme import COLORS

_NAMES = sorted(k for k in dir(m)
                if k.startswith(("ANNOT_", "PDF_")) or k == "SECTION_ANNOTATE")


def test_annotate_messages_exist_and_are_ascii():
    assert len(_NAMES) >= 28
    for name in _NAMES:
        s = getattr(m, name)
        assert isinstance(s, str) and s, name
        s.encode("ascii")  # raises on any non-ASCII char


def test_annotate_messages_format_placeholders_are_named():
    fields = {
        "ANNOT_ADD_ALL_DONE": {"n"},
        "ANNOT_GAP_READOUT": {"gap"},
        "ANNOT_LETTERS_ALL_DONE": {"n"},
        "ANNOT_ORPHANS": {"n"},
        "ANNOT_SAVE_FAILED": {"reason"},
        "ANNOT_SIDECAR_REFUSED": {"reason"},
        "ANNOT_SIDECAR_WARN": {"warnings"},
        "ANNOT_SUMMARY": {"n"},
        "ANNOT_SUMMARY_ORPHANS": {"n", "o"},
        "PDF_WRITTEN": {"path"},
        "PDF_WRITTEN_WARNINGS": {"path", "warnings"},
        "PDF_NOT_WRITTEN": {"reason"},   # A2b
        "PDF_FAILED": {"reason"},        # A2b
    }
    for name, want in fields.items():
        got = set(re.findall(r"{(\w+)}", getattr(m, name)))
        assert got == want, name
    for name in _NAMES:
        if name not in fields:
            assert "{" not in getattr(m, name), name


def test_annotate_pdf_missing_message_is_pinned():
    assert m.PDF_MISSING == ("PDF support (reportlab) is not installed. "
                             "Run: pip install -r requirements.txt")


def test_annotate_theme_palette_keys():
    keys = [f"annot_{i}" for i in range(8)]
    for k in keys + ["annot_ghost", "annot_selected"]:
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", COLORS[k]), k
    assert len({COLORS[k].lower() for k in keys}) == 8
