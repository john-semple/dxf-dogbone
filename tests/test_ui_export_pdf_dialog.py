"""Export PDF dialog + App handler (M-ANNOTATE A2b gate 2). One Tk root per
module, ``TclError -> skip``. NO real modals: ``messagebox`` is replaced by
recorders per test. reportlab-missing is simulated with a ``None`` entry in
``sys.modules`` (``ModuleNotFoundError``) and with a raising ``run_export``.
"""
from __future__ import annotations

import shutil
import sys
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from ui.export_pdf_dialog import (
    ExportPdfDialog,
    PdfOptions,
    default_pdf_filename,
)
import ui.messages as msg

_SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "base-rectangular-before-AI.DXF"
_ROOT: tk.Tk | None = None


def _root() -> tk.Tk:
    global _ROOT
    if _ROOT is None or not _ROOT.winfo_exists():
        try:
            _ROOT = tk.Tk()
        except tk.TclError as exc:
            pytest.skip(f"no display for tkinter: {exc}")
        _ROOT.withdraw()
    return _ROOT


@dataclass
class Boxes:
    errors: list = field(default_factory=list)
    asks: list = field(default_factory=list)
    answer: bool = True


@pytest.fixture
def boxes(monkeypatch):
    from tkinter import messagebox

    b = Boxes()

    def fail(*a, **k):
        raise AssertionError("unexpected modal")

    monkeypatch.setattr(messagebox, "showinfo", fail)
    monkeypatch.setattr(messagebox, "showwarning", fail)
    monkeypatch.setattr(messagebox, "askokcancel", fail)
    monkeypatch.setattr(messagebox, "showerror",
                        lambda title, body, **k: b.errors.append((title, body)))
    monkeypatch.setattr(messagebox, "askyesno",
                        lambda title, body, **k: (b.asks.append((title, body)), b.answer)[1])
    return b


@dataclass
class FakeResult:
    written: bool = True
    warnings: list = field(default_factory=list)


class Runner:
    def __init__(self, result=None, exc=None):
        self.calls: list[tuple[Path, PdfOptions]] = []
        self.result = result if result is not None else FakeResult()
        self.exc = exc

    def __call__(self, out: Path, opts: PdfOptions):
        self.calls.append((out, opts))
        if self.exc is not None:
            raise self.exc
        out.write_bytes(b"%PDF-fake")
        return self.result


def make(tmp_path, runner=None, name="part.dxf"):
    runner = runner or Runner()
    dlg = ExportPdfDialog(_root(), tmp_path / name, tmp_path, runner)
    return dlg, runner


def test_pdf_dialog_defaults(tmp_path, boxes):
    dlg, _ = make(tmp_path)
    try:
        assert default_pdf_filename(Path("base-rect.DXF")) == "base-rect_machining.pdf"
        assert dlg._filename.get() == "part_machining.pdf"
        assert dlg._folder.get() == str(tmp_path)
        assert dlg._page.get() == "Letter"
        assert list(dlg._page_box.cget("values")) == ["Letter", "A4", "Tabloid", "A3"]
        assert dlg._title_block.get() and dlg._legend.get() and dlg._remove.get()
        assert dlg.options() == PdfOptions("letter", True, True, True)
        assert dlg.saved_path is None and dlg.result is None
    finally:
        dlg.cancel()


def test_pdf_dialog_cancel_writes_nothing(tmp_path, boxes):
    dlg, runner = make(tmp_path)
    dlg.cancel()
    assert not dlg.winfo_exists()
    assert runner.calls == [] and dlg.saved_path is None
    assert not (tmp_path / "part_machining.pdf").exists()


def test_pdf_dialog_empty_name_guard(tmp_path, boxes):
    dlg, runner = make(tmp_path)
    try:
        dlg._filename.set("   ")
        dlg.ok()
        assert runner.calls == []
        assert boxes.errors == [(msg.PDF_DIALOG_TITLE, msg.PDF_NO_NAME)]
        assert dlg.winfo_exists() and dlg.saved_path is None
    finally:
        if dlg.winfo_exists():
            dlg.cancel()


def test_pdf_dialog_plumbs_page_and_checkboxes_and_saves(tmp_path, boxes):
    dlg, runner = make(tmp_path)
    dlg._page.set("A4")
    dlg._title_block.set(False)
    dlg._legend.set(False)
    dlg._remove.set(False)
    dlg._filename.set("out.pdf")
    dlg.ok()
    assert runner.calls == [(tmp_path / "out.pdf", PdfOptions("a4", False, False, False))]
    assert dlg.saved_path == tmp_path / "out.pdf"
    assert (tmp_path / "out.pdf").exists()
    assert isinstance(dlg.result, FakeResult)
    assert not dlg.winfo_exists()
    assert boxes.errors == [] and boxes.asks == []


@pytest.mark.parametrize("label,key", [("Letter", "letter"), ("A4", "a4"),
                                       ("Tabloid", "tabloid"), ("A3", "a3")])
def test_pdf_dialog_page_labels_map_to_export_pdf_keys(tmp_path, boxes, label, key):
    dlg, _ = make(tmp_path)
    try:
        dlg._page.set(label)
        assert dlg.options().page == key
    finally:
        dlg.cancel()


def test_pdf_dialog_overwrite_confirm_no_then_yes(tmp_path, boxes):
    existing = tmp_path / "part_machining.pdf"
    existing.write_bytes(b"old")
    dlg, runner = make(tmp_path)
    try:
        boxes.answer = False
        dlg.ok()
        assert boxes.asks == [(msg.PDF_EXISTS_TITLE, msg.PDF_EXISTS)]
        assert runner.calls == [] and existing.read_bytes() == b"old"
        assert dlg.winfo_exists()
        boxes.answer = True
        dlg.ok()
        assert len(runner.calls) == 1 and existing.read_bytes() == b"%PDF-fake"
        assert dlg.saved_path == existing
    finally:
        if dlg.winfo_exists():
            dlg.cancel()


def test_pdf_dialog_reportlab_missing_shows_pinned_message(tmp_path, boxes):
    dlg, runner = make(tmp_path, Runner(exc=ModuleNotFoundError("reportlab")))
    try:
        dlg.ok()
        assert dlg.missing is True and dlg.saved_path is None
        assert boxes.errors == [(msg.PDF_DIALOG_TITLE, msg.PDF_MISSING)]
        assert dlg.winfo_exists()
    finally:
        dlg.cancel()


def test_pdf_dialog_not_written_and_oserror_stay_open(tmp_path, boxes):
    dlg, _ = make(tmp_path, Runner(result=FakeResult(False, ["nothing to draw"])))
    try:
        dlg.ok()
        assert dlg.saved_path is None and dlg.winfo_exists()
        assert boxes.errors[-1] == (
            msg.PDF_DIALOG_TITLE, msg.PDF_NOT_WRITTEN.format(reason="nothing to draw"))
    finally:
        dlg.cancel()
    dlg2, _ = make(tmp_path, Runner(exc=PermissionError("locked")))
    try:
        dlg2.ok()
        assert dlg2.saved_path is None
        assert boxes.errors[-1][1] == msg.PDF_FAILED.format(reason="locked")
    finally:
        dlg2.cancel()


def test_pdf_dialog_empty_folder_falls_back_to_source_folder(tmp_path, boxes):
    dlg, runner = make(tmp_path)
    dlg._folder.set("")
    dlg.ok()
    assert runner.calls[0][0] == tmp_path / "part_machining.pdf"


# ------------------------------------------------------------ App handler
@pytest.fixture(scope="module")
def app():
    root = _root()          # ONE root for the whole module
    from app import App

    try:
        a = App(root)
    except tk.TclError as exc:  # pragma: no cover - environment
        pytest.skip(f"cannot build the app: {exc}")
    yield a
    a.root.destroy()


class _FakeDialog:
    """Stands in for ExportPdfDialog so ``wait_window`` never blocks."""
    last: "_FakeDialog | None" = None
    plan = ("ok",)

    def __init__(self, master, source, folder, run):
        type(self).last = self
        self.run, self.source, self.folder = run, source, folder
        self.saved_path = None
        self.result = None
        self.missing = False

    def go(self, out: Path, opts):
        self.result = self.run(out, opts)
        self.saved_path = out


def _patch_dialog(monkeypatch, app, action):
    import ui.export_pdf_dialog as mod

    class D(_FakeDialog):
        def __init__(self, *a):
            super().__init__(*a)
            action(self)

    monkeypatch.setattr(mod, "ExportPdfDialog", D)
    monkeypatch.setattr(app.root, "wait_window", lambda w: None)


def _open(app, tmp_path) -> Path:
    dst = tmp_path / "part.dxf"
    shutil.copy(_SAMPLE, dst)
    app.open_path(dst)
    return dst


def test_app_export_pdf_needs_a_file(app, boxes):
    app.clear_session()
    app.export_pdf_dialog()
    assert app.status_var.get() == msg.PDF_NEED_FILE


def test_app_export_pdf_missing_package_message(app, tmp_path, boxes, monkeypatch):
    _open(app, tmp_path)
    monkeypatch.setitem(sys.modules, "pdf_io.export_pdf", None)  # -> ModuleNotFoundError
    opened: list[int] = []
    _patch_dialog(monkeypatch, app, lambda d: opened.append(1))
    app.export_pdf_dialog()
    assert app.status_var.get() == msg.PDF_MISSING
    assert opened == []            # no dialog for an export that cannot run


def test_app_export_pdf_writes_pdf_ends_bursts_and_remembers_folder(
        app, tmp_path, boxes, monkeypatch):
    src = _open(app, tmp_path)
    out_dir = tmp_path / "pdfs"
    out_dir.mkdir()
    fsm = app.annotate_panel.fsm
    order: list[str] = []
    real_end = fsm.end_bursts
    monkeypatch.setattr(fsm, "end_bursts", lambda: (order.append("end"), real_end())[1])

    def act(d: _FakeDialog):
        order.append("dialog")
        assert d.folder == src.parent and d.source == src
        d.go(out_dir / "part_machining.pdf",
             PdfOptions("a4", True, False, True))

    _patch_dialog(monkeypatch, app, act)
    before = app.model.snapshot()
    app.export_pdf_dialog()
    assert order[:2] == ["end", "dialog"]            # bursts flushed BEFORE export
    pdf = out_dir / "part_machining.pdf"
    assert pdf.exists() and pdf.read_bytes().startswith(b"%PDF")
    assert app.export_dir == out_dir                 # last folder persists
    assert app.status_var.get().startswith(f"PDF written: {pdf}")
    assert app.model.snapshot() == before            # export is read-only
    # the next dialog opens in the remembered folder
    seen: list[Path] = []
    _patch_dialog(monkeypatch, app, lambda d: seen.append(d.folder))
    app.export_pdf_dialog()
    assert seen == [out_dir]


def test_app_export_pdf_warnings_in_toast(app, tmp_path, boxes, monkeypatch):
    _open(app, tmp_path)
    from annotate.model import Arrow, Callout
    from geometry.entities import Pt

    fsm = app.annotate_panel.fsm
    fsm.aset.callouts.append(Callout("c1", "free", "", False, Pt(0, 0), 0, ()))
    fsm.aset.next_seq = 2                              # an empty note -> warning

    def act(d):
        d.go(tmp_path / "w.pdf", PdfOptions("letter", True, True, True))

    _patch_dialog(monkeypatch, app, act)
    app.export_pdf_dialog()
    status = app.status_var.get()
    assert status.startswith(f"PDF written: {tmp_path / 'w.pdf'}  Warnings: ")
    assert "empty-text" in status
    del Arrow


def test_app_export_pdf_dialog_missing_flag_sets_status(app, tmp_path, boxes, monkeypatch):
    _open(app, tmp_path)

    def act(d):
        d.missing = True

    _patch_dialog(monkeypatch, app, act)
    app.export_pdf_dialog()
    assert app.status_var.get() == msg.PDF_MISSING
