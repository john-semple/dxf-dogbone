"""Export PDF dialog (M-ANNOTATE phase A2b; ADR-038f, modelled on export_dialog).

Modal ``tk.Toplevel`` (``grab_set`` / ``wait_window``): folder + Browse, file
name (default ``<dxf stem>_machining.pdf``), page combobox, title-block /
legend / watermark checkboxes (all default ON), overwrite confirm, empty-name
guard. This module is a thin form: it never imports ``pdf_io`` (the App's click
handler does, lazily, and passes ``run_export``); it never touches the model.

``run_export(out_path, options) -> PdfResult``-like (``.written``,
``.warnings``). A ``ModuleNotFoundError`` from it (reportlab missing) shows the
pinned ``PDF_MISSING`` message and leaves the dialog open.
"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from ui.theme import COLORS
import ui.messages as msg

PAGES: tuple[tuple[str, str], ...] = (
    ("Letter", "letter"), ("A4", "a4"), ("Tabloid", "tabloid"), ("A3", "a3"),
)
_PAGE_KEY = dict(PAGES)


def default_pdf_filename(source: Path) -> str:
    """``<dxf stem>_machining.pdf``."""
    return f"{Path(source).stem}_machining.pdf"


@dataclass(frozen=True)
class PdfOptions:
    page: str                 # "letter" | "a4" | "tabloid" | "a3"
    show_title_block: bool
    show_legend: bool
    remove_watermark: bool


class ExportPdfDialog(tk.Toplevel):
    """``saved_path`` / ``result`` are set after a successful export."""

    def __init__(
        self,
        master: tk.Misc,
        source_path: Path,
        initial_dir: Path,
        run_export: Callable[[Path, PdfOptions], object],
    ) -> None:
        super().__init__(master)
        self.title(msg.PDF_DIALOG_TITLE)
        self.source_path = Path(source_path)
        self._run_export = run_export
        self.saved_path: Path | None = None
        self.result: object | None = None
        self.missing = False
        self._folder = tk.StringVar(master=self, value=str(initial_dir))
        self._filename = tk.StringVar(
            master=self, value=default_pdf_filename(self.source_path))
        self._page = tk.StringVar(master=self, value=PAGES[0][0])
        self._title_block = tk.BooleanVar(master=self, value=True)
        self._legend = tk.BooleanVar(master=self, value=True)
        self._remove = tk.BooleanVar(master=self, value=True)

        self.transient(master)
        self.configure(bg=COLORS["bg"])

        buttons = ttk.Frame(self)
        buttons.pack(fill=tk.X, side=tk.BOTTOM, padx=12, pady=8)
        ttk.Button(buttons, text=msg.EXPORT_BACK, command=self.cancel).pack(side=tk.RIGHT)
        ttk.Button(buttons, text=msg.EXPORT_OK, style="Accent.TButton",
                   command=self.ok).pack(side=tk.RIGHT, padx=(0, 8))

        form = ttk.Frame(self)
        form.pack(fill=tk.X, side=tk.TOP, padx=12, pady=(12, 4))
        ttk.Label(form, text=msg.EXPORT_FOLDER).grid(row=0, column=0, sticky="w")
        ttk.Entry(form, textvariable=self._folder, width=60).grid(
            row=0, column=1, sticky="ew", padx=8)
        ttk.Button(form, text=msg.EXPORT_BROWSE, command=self._browse).grid(row=0, column=2)
        ttk.Label(form, text=msg.EXPORT_FILENAME).grid(
            row=1, column=0, sticky="w", pady=(8, 0))
        self._name = ttk.Entry(form, textvariable=self._filename, width=60)
        self._name.grid(row=1, column=1, columnspan=2, sticky="ew", padx=8, pady=(8, 0))
        ttk.Label(form, text=msg.PDF_PAGE).grid(row=2, column=0, sticky="w", pady=(8, 0))
        self._page_box = ttk.Combobox(
            form, textvariable=self._page, values=[p for p, _ in PAGES],
            state="readonly", width=12)
        self._page_box.grid(row=2, column=1, sticky="w", padx=8, pady=(8, 0))
        for i, (text, var) in enumerate((
            (msg.PDF_TITLE_BLOCK, self._title_block),
            (msg.PDF_LEGEND, self._legend),
            (msg.PDF_WATERMARK, self._remove),
        )):
            ttk.Checkbutton(form, text=text, variable=var).grid(
                row=3 + i, column=0, columnspan=3, sticky="w", pady=(8 if i == 0 else 2, 0))
        form.columnconfigure(1, weight=1)

        self._name.selection_range(0, "end")
        self._name.focus_set()
        try:
            self.grab_set()
        except tk.TclError:  # not viewable (headless tests); the App path maps it
            pass

    # ----------------------------------------------------------- plumbing
    def options(self) -> PdfOptions:
        return PdfOptions(
            page=_PAGE_KEY.get(self._page.get(), "letter"),
            show_title_block=bool(self._title_block.get()),
            show_legend=bool(self._legend.get()),
            remove_watermark=bool(self._remove.get()),
        )

    def out_path(self) -> Path | None:
        name = self._filename.get().strip()
        if not name:
            return None
        folder = Path(self._folder.get().strip() or str(self.source_path.parent))
        return folder / name

    def _browse(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self, title=msg.EXPORT_FOLDER,
            initialdir=self._folder.get() or str(self.source_path.parent))
        if chosen:
            self._folder.set(chosen)

    def cancel(self) -> None:
        """Close without writing anything."""
        self._close()

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def ok(self) -> None:
        out = self.out_path()
        if out is None:
            messagebox.showerror(msg.PDF_DIALOG_TITLE, msg.PDF_NO_NAME, parent=self)
            return
        if out.exists():
            if not messagebox.askyesno(msg.PDF_EXISTS_TITLE, msg.PDF_EXISTS, parent=self):
                return
        try:
            result = self._run_export(out, self.options())
        except ModuleNotFoundError:
            self.missing = True
            messagebox.showerror(msg.PDF_DIALOG_TITLE, msg.PDF_MISSING, parent=self)
            return
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                msg.PDF_DIALOG_TITLE, msg.PDF_FAILED.format(reason=exc), parent=self)
            return
        if not getattr(result, "written", False):
            reason = "; ".join(getattr(result, "warnings", [])) or "nothing to draw"
            messagebox.showerror(
                msg.PDF_DIALOG_TITLE, msg.PDF_NOT_WRITTEN.format(reason=reason), parent=self)
            return
        self.result = result
        self.saved_path = out
        self._close()
