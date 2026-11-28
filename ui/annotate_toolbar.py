"""Annotate toolbar (M-ANNOTATE phase A2b; ADR-037 / ADR-039a).

A THIN SHELL over ``ui/annotate_fsm.py`` (ADR-006): every button calls one
FSM method and every enable state comes from an FSM predicate. No decisions
live here. The strip is a ``ttk.Frame`` the App packs directly above the canvas
while Annotate mode is ON (``App._set_annotate_toolbar`` owns pack/forget and
the view compensation).

Left group (actions): Add note, Add arrow, Add all holes, Reset arrow, Delete,
Undo, Redo. Right group: the ``SYMBOLS`` glyphs (insert at the note caret).
Add note / Add arrow are one-shot arms; the armed one wears
``AnnotateArmed.TButton``. Hover hints write straight to the status variable
(``<Enter>`` / ``<Leave>``); ``ToolsPanel._show_hint`` is a pack helper, not a
hover pattern.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from annotate.autotext import SYMBOLS
from ui.annotate_fsm import AnnotateFSM
import ui.messages as msg

STYLE_NORMAL = "TButton"
STYLE_ARMED = "AnnotateArmed.TButton"


class AnnotateToolbar(ttk.Frame):
    def __init__(self, master, fsm: AnnotateFSM, status_var: tk.StringVar) -> None:
        super().__init__(master, style="AnnotateBar.TFrame")
        self.fsm = fsm
        self.status_var = status_var
        self._hint_shown: str | None = None
        self._before_hint = ""
        self.buttons: dict[str, ttk.Button] = {}
        self.hints: dict[ttk.Button, str] = {}
        self.symbol_buttons: dict[str, ttk.Button] = {}

        left = ttk.Frame(self, style="AnnotateBar.TFrame")
        left.pack(side=tk.LEFT, padx=(8, 0), pady=4)
        actions: tuple[tuple[str, str, str, str], ...] = (
            ("add_note", msg.ANNOT_TB_ADD_NOTE, msg.ANNOT_TB_HINT_ADD_NOTE, "arm_note"),
            ("add_arrow", msg.ANNOT_TB_ADD_ARROW, msg.ANNOT_TB_HINT_ADD_ARROW, "arm_arrow"),
            ("pocket", msg.ANNOT_TB_POCKET, msg.ANNOT_TB_HINT_POCKET, "arm_pocket"),
            ("add_all", msg.ANNOT_TB_ADD_ALL, msg.ANNOT_TB_HINT_ADD_ALL, "add_all_matches"),
            ("reset", msg.ANNOT_TB_RESET, msg.ANNOT_TB_HINT_RESET, "reset_arrow"),
            ("delete", msg.ANNOT_TB_DELETE, msg.ANNOT_TB_HINT_DELETE, "delete_selected"),
            ("undo", msg.ANNOT_TB_UNDO, msg.ANNOT_TB_HINT_UNDO, "undo"),
            ("redo", msg.ANNOT_TB_REDO, msg.ANNOT_TB_HINT_REDO, "redo"),
        )
        for i, (key, label, hint, method) in enumerate(actions):
            if key == "undo":  # small gap between the edit actions and history
                ttk.Frame(left, width=10, style="AnnotateBar.TFrame").pack(side=tk.LEFT)
            btn = ttk.Button(left, text=label, style=STYLE_NORMAL, takefocus=False,
                             command=lambda m=method: self._invoke(m))
            btn.pack(side=tk.LEFT, padx=(0 if i == 0 else 4, 0))
            self._hover(btn, hint)
            self.buttons[key] = btn

        right = ttk.Frame(self, style="AnnotateBar.TFrame")
        right.pack(side=tk.RIGHT, padx=(0, 8), pady=4)
        for glyph, tip in reversed(SYMBOLS):  # packed RIGHT, so reverse = left-to-right
            btn = ttk.Button(right, text=glyph, width=3, style=STYLE_NORMAL,
                             takefocus=False,
                             command=lambda g=glyph: self._insert(g))
            btn.pack(side=tk.RIGHT, padx=(4, 0))
            self._hover(btn, msg.ANNOT_TB_HINT_SYMBOL + tip)
            self.symbol_buttons[glyph] = btn

        self.refresh()

    # ------------------------------------------------------------ actions
    def _invoke(self, method: str) -> None:
        getattr(self.fsm, method)()  # the FSM method, looked up at click time
        self.refresh()

    def _insert(self, glyph: str) -> None:
        self.fsm.insert_symbol(glyph)
        self.refresh()

    # ------------------------------------------------------------- state
    @staticmethod
    def _enable(btn: ttk.Button, flag: bool) -> None:
        btn.state(["!disabled"] if flag else ["disabled"])

    def refresh(self) -> None:
        """Pull every enable / armed state from the FSM (cheap; called from
        the panel's chrome refresh and after each toolbar click)."""
        f = self.fsm
        has_sel = f.selected() is not None
        b = self.buttons
        self._enable(b["add_note"], f.on)
        self._enable(b["add_arrow"], f.can_add_arrow)
        self._enable(b["pocket"], f.on)
        self._enable(b["add_all"], f.can_add_all)
        self._enable(b["reset"], f.can_reset_arrow)
        self._enable(b["delete"], f.can_delete)
        self._enable(b["undo"], f.can_undo)
        self._enable(b["redo"], f.can_redo)
        b["add_note"].configure(style=STYLE_ARMED if f.armed == "note" else STYLE_NORMAL)
        b["add_arrow"].configure(style=STYLE_ARMED if f.armed == "arrow" else STYLE_NORMAL)
        b["pocket"].configure(style=STYLE_ARMED if f.armed == "pocket" else STYLE_NORMAL)
        for btn in self.symbol_buttons.values():
            self._enable(btn, f.on and has_sel)

    # ------------------------------------------------------------- hints
    def _hover(self, btn: ttk.Button, hint: str) -> None:
        self.hints[btn] = hint
        btn.bind("<Enter>", lambda _e, h=hint: self._show_hint(h), add="+")
        btn.bind("<Leave>", lambda _e, h=hint: self._clear_hint(h), add="+")

    def _show_hint(self, hint: str) -> None:
        if self._hint_shown is None:
            self._before_hint = self.status_var.get()
        self._hint_shown = hint
        self.status_var.set(hint)

    def _clear_hint(self, hint: str) -> None:
        """Restore the status line only if our hint is still what it shows."""
        if self._hint_shown is None:
            return
        if self.status_var.get() == self._hint_shown:
            self.status_var.set(self._before_hint)
        self._hint_shown = None
