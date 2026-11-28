"""Annotate rail section + canvas shell (M-ANNOTATE phase A2a; ADR-037f).

Thin tkinter shell ONLY (ADR-006): screen<->world conversion, fonts, widgets
and canvas bindings. Every decision lives in ``ui/annotate_fsm.py`` and
``annotate/``. This class is the FSM's ``AnnotatePorts``.

* Rail section **Annotate** (starts collapsed; expands on mode entry): mode
  toggle, note ``tk.Text`` (``undo=True``, ``autoseparators=True``,
  ``edit_reset()`` after every programmatic load), line-preset dropdown, 8
  colour swatches, text-size slider, "Show annotations" and inch-alternate
  checkboxes. Export PDF... and the toolbar are A2b.
* Always-on overlay: ``paint`` is registered once with the ``Viewer`` overlay
  hook, so callouts survive every ``redraw()`` (programmatic redraws and wheel
  zoom). Items carry tag ``annot``; a drag repaints only that tag.
* Mode isolation by binding REPLACEMENT (ADR-025/033(d)): while the mode is ON
  the B1 / all three Shift-B1 / B2 / Button-3 / Return scripts are replaced
  (saved + restored verbatim on exit) and the canvas ``<Escape>`` script is
  BLANKED - there is no Escape handler on the canvas, so Esc reaches the root
  binding (``App._on_escape``) exactly once (ADR-039d).
"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from annotate.autotext import LINE_PRESETS, REGION_PRESETS
from annotate.letters import FONT_SCALE, is_letters
from annotate.model import PALETTE_SIZE, REGION_GAP_DEFAULT, TAG_MAX_LEN
from annotate.resolve import geometry_bbox, text_height
from geometry.entities import Arc, Circ, Entity, PointEnt, Pt, Seg
from rules.filters import eps_pick_from_scale
from ui.annotate_fsm import (
    REGION_GAP_SLIDER_MAX,
    REGION_GAP_SLIDER_MIN,
    TEXT_SCALE_MAX,
    TEXT_SCALE_MIN,
    AnnotateFSM,
    AnnotateMode,
    CalloutView,
)
from ui.canvas_view import flatten_arc
from ui.collapsible import CollapsibleSection
from ui.theme import COLORS, FONT_FAMILY, font as theme_font
import ui.messages as msg

ANNOT_TAG = "annot"
ANNOT_FILL_TAG = "annot_fill"
DRAG_PX = 5.0          # B1 drag threshold (brief: 5 px; below = a click)
PICK_PX = 10.0         # feature pick radius (matches the corner workflow)
HIT_PX = 6.0           # leader / note hit radius
FONT_PX_MIN, FONT_PX_MAX = 4, 200
_UNSET = object()

# canvas sequences replaced while the mode is ON. "<Escape>" is blanked.
_SEQS = (
    "<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>",
    "<Shift-ButtonPress-1>", "<Shift-B1-Motion>", "<Shift-ButtonRelease-1>",
    "<ButtonPress-2>", "<B2-Motion>", "<ButtonRelease-2>",
    "<Button-3>", "<Return>", "<Escape>",
    "<Double-ButtonPress-1>",
)


class AnnotatePanel(ttk.Frame):
    def __init__(self, master, viewer, model, on_status=None, can_enter=None,
                 on_enter=None, on_mode_change=None, persist=None,
                 on_export_pdf=None):
        super().__init__(master, style="TFrame")
        self._on_export_pdf = on_export_pdf  # A2b: App's PDF handler
        self._state_listeners: list = []     # A2b: toolbar refresh hooks
        self.viewer = viewer
        self.model = model  # may be None; the App keeps it current
        self._on_status = on_status
        self._can_enter = can_enter        # () -> bool (refuses + toasts itself)
        self._on_enter = on_enter          # App exits sibling modes, cancels a corner pick
        self._on_mode_change = on_mode_change
        self._persist = persist
        self.fsm = AnnotateFSM(ports=self)
        self._bound = False
        self._saved: dict[str, str] = {}
        self._fonts: dict[tuple[int, bool], tkfont.Font] = {}
        self._bbox_cache = _UNSET
        self._loading = False
        self._loaded_cid: str | None = None
        self._press: tuple[float, float] | None = None
        self._claimed = False
        self._moved = False
        self._shift = False
        self._pan_from: tuple[float, float] | None = None

        self.section = CollapsibleSection(self, msg.SECTION_ANNOTATE, expanded=False)
        self.section.pack(fill=tk.X, pady=(0, 6))
        body = self.section.body

        self.mode_btn = ttk.Button(body, text=msg.ANNOT_MODE_TOGGLE_ON,
                                   style="FoldMode.TButton", takefocus=False,
                                   command=self.toggle_mode)
        self.mode_btn.pack(fill=tk.X, pady=(0, 6))
        self.hint = tk.Label(
            body, text=msg.ANNOT_HINT, bg=COLORS["bg"], fg=COLORS["fg_muted"],
            font=theme_font(9), wraplength=248, justify="left", anchor="w")
        self.hint.pack(anchor="w", fill=tk.X)

        ttk.Label(body, text=msg.ANNOT_NOTE_LABEL, style="TLabel").pack(
            anchor="w", pady=(8, 0))
        self.text = tk.Text(
            body, height=4, width=24, wrap="none", undo=True,
            autoseparators=True, maxundo=-1, bg=COLORS["bg_sunken"],
            fg=COLORS["fg"], insertbackground=COLORS["fg"], relief="flat",
            font=theme_font(10), highlightthickness=1,
            highlightbackground=COLORS["separator"],
            highlightcolor=COLORS["accent"], state="disabled")
        self.text.pack(fill=tk.X, pady=(2, 0))
        self.text.bind("<<Modified>>", self._on_text_modified)
        self.text.bind("<FocusOut>", self._on_text_focus_out)

        # Letters mode (ADR-040): per-callout style radios + custom tag + convenience button
        ttk.Label(body, text=msg.ANNOT_STYLE_LABEL, style="TLabel").pack(
            anchor="w", pady=(8, 0))
        srow = ttk.Frame(body, style="TFrame")
        srow.pack(anchor="w", pady=(2, 0))
        self.style_var = tk.StringVar(master=self, value="arrow")
        self.style_radios: dict[str, ttk.Radiobutton] = {}
        for val, label in (("arrow", msg.ANNOT_STYLE_ARROWS), ("letters", msg.ANNOT_STYLE_LETTERS)):
            rb = ttk.Radiobutton(srow, text=label, value=val, variable=self.style_var,
                                 command=self._on_style, takefocus=False, state="disabled")
            rb.pack(side=tk.LEFT, padx=(0, 10))
            self.style_radios[val] = rb
        trow = ttk.Frame(body, style="TFrame")
        trow.pack(anchor="w", pady=(4, 0))
        ttk.Label(trow, text=msg.ANNOT_TAG_LABEL, style="TLabel").pack(side=tk.LEFT, padx=(0, 4))
        self.tag_var = tk.StringVar(master=self, value="")
        self.tag_entry = ttk.Entry(
            trow, width=5, textvariable=self.tag_var, validate="key",
            validatecommand=(self.register(self._validate_tag), "%P"), state="disabled")
        self.tag_entry.pack(side=tk.LEFT)
        self.tag_entry.bind("<Return>", self._on_tag_commit)
        self.tag_entry.bind("<FocusOut>", self._on_tag_commit)
        self._tag_cid: str | None = None
        self.letters_all_btn = ttk.Button(body, text=msg.ANNOT_LETTERS_ALL, takefocus=False,
                                          command=self._on_letters_all, state="disabled")
        self.letters_all_btn.pack(fill=tk.X, pady=(6, 0))

        ttk.Label(body, text=msg.ANNOT_PRESET_LABEL, style="TLabel").pack(
            anchor="w", pady=(8, 0))
        self.preset_var = tk.StringVar(master=self, value="")
        self.preset = ttk.Combobox(body, textvariable=self.preset_var,
                                   values=LINE_PRESETS, state="disabled",
                                   font=theme_font(9))
        self.preset.pack(fill=tk.X, pady=(2, 0))
        self.preset.bind("<<ComboboxSelected>>", self._on_preset)
        # no wheel changes on the closed dropdown (would silently alter the tag);
        # the opened list still scrolls normally.
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.preset.bind(seq, lambda _e: "break")

        ttk.Label(body, text=msg.ANNOT_COLOR_LABEL, style="TLabel").pack(
            anchor="w", pady=(8, 0))
        row = ttk.Frame(body, style="TFrame")
        row.pack(anchor="w", pady=(2, 0))
        self.swatches: list[tk.Frame] = []
        for i in range(PALETTE_SIZE):
            sw = tk.Frame(row, width=22, height=22, bg=COLORS[f"annot_{i}"],
                          highlightthickness=2, highlightbackground=COLORS["bg"],
                          cursor="hand2")
            sw.pack(side=tk.LEFT, padx=1)
            sw.bind("<Button-1>", lambda _e, k=i: self._on_swatch(k))
            self.swatches.append(sw)

        ttk.Label(body, text=msg.ANNOT_SCALE_LABEL, style="TLabel").pack(
            anchor="w", pady=(8, 0))
        self.scale = ttk.Scale(body, from_=TEXT_SCALE_MIN, to=TEXT_SCALE_MAX,
                               orient=tk.HORIZONTAL, command=self._on_scale)
        self.scale.set(1.0)
        self.scale.pack(fill=tk.X, pady=(2, 0))
        self.scale.bind("<ButtonRelease-1>", lambda _e: self.fsm.end_bursts())
        self.scale.bind("<FocusOut>", lambda _e: self.fsm.end_bursts())

        gap_hdr = ttk.Frame(body, style="TFrame")
        gap_hdr.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(gap_hdr, text=msg.ANNOT_GAP_LABEL, style="TLabel").pack(side=tk.LEFT)
        self.gap_readout_var = tk.StringVar(
            master=self, value=msg.ANNOT_GAP_READOUT.format(gap=f"{REGION_GAP_DEFAULT:.2f}")
        )
        ttk.Label(gap_hdr, textvariable=self.gap_readout_var, style="TLabel").pack(side=tk.RIGHT)
        self.gap_scale = ttk.Scale(
            body, from_=REGION_GAP_SLIDER_MIN, to=REGION_GAP_SLIDER_MAX,
            orient=tk.HORIZONTAL, command=self._on_gap,
        )
        self.gap_scale.set(REGION_GAP_DEFAULT)
        self.gap_scale.pack(fill=tk.X, pady=(2, 0))
        self.gap_scale.bind("<ButtonRelease-1>", lambda _e: self.fsm.end_bursts())
        self.gap_scale.bind("<FocusOut>", lambda _e: self.fsm.end_bursts())
        self.region_hint = tk.Label(
            body, text=msg.ANNOT_REGION_HINT, bg=COLORS["bg"], fg=COLORS["fg_muted"],
            font=theme_font(8), wraplength=248, justify="left", anchor="w",
        )
        self.region_hint.pack(anchor="w", fill=tk.X, pady=(2, 0))

        self.show_var = tk.BooleanVar(master=self, value=True)
        ttk.Checkbutton(body, text=msg.ANNOT_SHOW, variable=self.show_var,
                        command=self._on_show).pack(anchor="w", pady=(8, 0))
        self.inch_var = tk.BooleanVar(master=self, value=False)
        ttk.Checkbutton(body, text=msg.ANNOT_INCH, variable=self.inch_var,
                        command=self._on_inch).pack(anchor="w")

        # A2b: Export PDF... lives here (user ruling); Export DXF stays put.
        self.pdf_btn = ttk.Button(body, text=msg.PDF_EXPORT_BTN, takefocus=False,
                                  command=self._click_export_pdf)
        self.pdf_btn.pack(fill=tk.X, pady=(10, 0))

        self._refresh_chrome()

    # ------------------------------------------------------------- ports
    @property
    def primitives(self) -> list[Entity]:
        return [] if self.model is None else self.model.state.primitives

    def exclude_eids(self) -> frozenset[str]:
        """Dogbone arcs / throat segments are never picked (ADR-038d)."""
        if self.model is None:
            return frozenset()
        out: set[str] = set()
        for db in self.model.state.dogbones:
            out.add(db.arc.eid)
            if db.throat is not None:
                out.update(s.eid for s in db.throat)
        return frozenset(out)

    def eps_pick(self) -> float:
        return eps_pick_from_scale(self.viewer.transform.scale, pick_px=PICK_PX)

    def eps_hit(self) -> float:
        return eps_pick_from_scale(self.viewer.transform.scale, pick_px=HIT_PX)

    def _bbox(self):
        if self._bbox_cache is _UNSET:
            self._bbox_cache = geometry_bbox(self.primitives)
        return self._bbox_cache

    def _text_h(self) -> float:
        return text_height(self._bbox(), self.fsm.aset.text_scale)

    def _px(self) -> int:
        px = round(self._text_h() * self.viewer.transform.scale)
        return max(FONT_PX_MIN, min(FONT_PX_MAX, px))

    def _font(self, px: int, bold: bool = False) -> tkfont.Font:
        key = (px, bold)
        f = self._fonts.get(key)
        if f is None:
            f = tkfont.Font(root=self.viewer.canvas, family=FONT_FAMILY,
                            size=-px, weight="bold" if bold else "normal")
            self._fonts[key] = f
        return f

    def width_fn(self, text: str) -> float:
        """World-mm width of ``text`` in the current canvas font (ADR-038k)."""
        return self._font(self._px()).measure(text) / self.viewer.transform.scale

    def persist(self) -> None:
        if self._persist is not None:
            self._persist()

    def repaint(self) -> None:
        self.repaint_annot()

    def status(self, text: str) -> None:
        if self._on_status is not None:
            self._on_status(text)

    def insert_at_caret(self, glyph: str) -> str | None:
        if self.fsm.selected() is None:
            return None
        self.text.configure(state="normal")
        self.text.insert("insert", glyph)
        self.text.focus_set()
        return self.text.get("1.0", "end-1c")

    def focus_note_text(self) -> None:
        self.text.focus_set()
        self.text.mark_set("insert", "end-1c")

    def selection_changed(self) -> None:
        self._sync_widgets()

    # --------------------------------------------------------- mode toggle
    def toggle_mode(self) -> None:
        if self.fsm.mode == AnnotateMode.OFF:
            if self.model is None:
                self.status(msg.ANNOT_NEED_FILE)
                return
            if self._can_enter is not None and not self._can_enter():
                return
            if self._on_enter is not None:
                self._on_enter()
            self.fsm.enter()
            self.bind_canvas()
            if not self.section.expanded:
                self.section.toggle()
            self._refresh_chrome()
            self.repaint_annot()
            if self._on_mode_change is not None:
                self._on_mode_change(True)
        else:
            self.fsm.exit()
            self._after_exit()

    def force_exit(self) -> None:
        """Sibling / session exits (idempotent)."""
        if self.fsm.mode == AnnotateMode.ON:
            self.fsm.exit()
        self._after_exit()

    def _after_exit(self) -> None:
        if not self._bound:
            return
        self.unbind_canvas()
        self._refresh_chrome()
        self.repaint_annot()
        if self._on_mode_change is not None:
            self._on_mode_change(False)

    def on_escape(self) -> str:
        """Two-level Esc, called by ``App._on_escape`` (never bound on the canvas)."""
        text_focused = self._text_has_focus()
        result = self.fsm.esc(text_focused=text_focused)
        if result == "level1":
            if text_focused:
                self.viewer.canvas.focus_set()
        else:
            self._after_exit()
            self.status(msg.ANNOT_STATUS_EXIT)
        self._notify_state()
        return "break"

    def _text_has_focus(self) -> bool:
        try:
            return self.focus_get() in (self.text, self.tag_entry)
        except (KeyError, tk.TclError):
            return False

    # ------------------------------------------------------ canvas events
    def bind_canvas(self) -> None:
        if self._bound:
            return
        c = self.viewer.canvas
        handlers = {
            "<ButtonPress-1>": self._on_press,
            "<B1-Motion>": self._on_motion,
            "<ButtonRelease-1>": self._on_release,
            "<Shift-ButtonPress-1>": self._on_press,
            "<Shift-B1-Motion>": self._on_motion,
            "<Shift-ButtonRelease-1>": self._on_release,
            "<ButtonPress-2>": self._on_pan_press,
            "<B2-Motion>": self._on_pan_drag,
            "<ButtonRelease-2>": self._on_pan_release,
            "<Button-3>": self._on_right,
            "<Return>": self._on_consume,
            "<Escape>": "",       # blanked: Esc reaches the root binding once
            "<Double-ButtonPress-1>": self._on_double,
        }
        assert set(handlers) == set(_SEQS)
        for seq, handler in handlers.items():
            self._saved[seq] = c.bind(seq)
            c.bind(seq, handler)  # replace (never add=True)
        self._bound = True

    def unbind_canvas(self) -> None:
        if not self._bound:
            return
        c = self.viewer.canvas
        for seq, script in self._saved.items():
            c.bind(seq, script)
        self._saved.clear()
        self._bound = False
        self._press = None
        self._pan_from = None
        self._claimed = False

    def _world(self, ev) -> Pt:
        return self.viewer.transform.to_world(ev.x, ev.y)

    def _on_press(self, ev) -> None:
        self._on_tag_commit()  # synchronous: before focus moves or the selection changes
        self.viewer.canvas.focus_set()  # takes focus off the Text: FocusOut ends a burst
        self._press = (float(ev.x), float(ev.y))
        self._moved = False
        self._pan_from = None
        self._shift = bool(ev.state & 0x1)
        self._claimed = self.fsm.press(self._world(ev), shift=self._shift)

    def _on_double(self, ev) -> None:
        """Double-click on a note = edit it (caret into the panel text box).
        Anywhere else (or with Shift) it behaves exactly like a second press."""
        if not (ev.state & 0x1) and self.fsm.edit_note_at(self._world(ev)):
            self._press = None
            self._pan_from = None
            self._claimed = False
            self._moved = False
            return
        self._on_press(ev)

    def _on_motion(self, ev) -> None:
        if self._press is None:
            return
        if not self._moved:
            if math.hypot(ev.x - self._press[0], ev.y - self._press[1]) < DRAG_PX:
                return
            self._moved = True
            if not self._claimed:
                self._pan_from = self._press
        if self._claimed:
            self.fsm.drag(self._world(ev))
        else:
            self._pan_to(ev)

    def _on_release(self, ev) -> None:
        if self._press is None:
            return
        claimed, moved, shift = self._claimed, self._moved, self._shift
        self._press = None
        self._pan_from = None
        self._claimed = False
        p = self._world(ev)
        if claimed:
            self.fsm.release(p)
        elif not moved:
            self.fsm.click(p, shift=shift)
        self._notify_state()  # a one-shot arm is cleared after the click

    def _pan_to(self, ev) -> None:
        if self._pan_from is None:
            return
        dx, dy = ev.x - self._pan_from[0], ev.y - self._pan_from[1]
        if dx == 0 and dy == 0:
            return
        self._pan_from = (float(ev.x), float(ev.y))
        self.viewer.canvas.move("all", dx, dy)
        self.viewer.transform = self.viewer.transform.panned_by(dx, dy)

    def _on_pan_press(self, ev) -> None:
        self._pan_from = (float(ev.x), float(ev.y))

    def _on_pan_drag(self, ev) -> None:
        self._pan_to(ev)

    def _on_pan_release(self, _ev) -> None:
        self._pan_from = None

    def _on_right(self, _ev) -> str:
        self.fsm.right_click()
        self._notify_state()
        return "break"

    def _on_consume(self, _ev) -> str:
        return "break"

    # ------------------------------------------------------- panel widgets
    def _note_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def _on_text_modified(self, _ev=None) -> None:
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        if self._loading:
            return
        self.fsm.edit_text(self._note_text())

    def _on_text_focus_out(self, _ev=None) -> None:
        self.fsm.end_bursts()

    @staticmethod
    def _validate_tag(proposed: str) -> bool:
        return len(proposed) <= TAG_MAX_LEN

    def _on_style(self) -> None:
        if self._loading:
            return
        self.fsm.set_style(self.style_var.get())

    def _on_tag_commit(self, _ev=None) -> None:
        """Entry Return / FocusOut / canvas press: commit for the callout the
        entry was loaded for (one push; no-op when unchanged)."""
        if self._loading or self._tag_cid is None:
            return
        self.fsm.set_tag(self.tag_var.get(), cid=self._tag_cid)

    def _on_letters_all(self) -> None:
        self.fsm.letters_for_all()

    def _on_swatch(self, idx: int) -> None:
        self.fsm.set_color(idx)

    def _on_preset(self, _ev=None) -> None:
        self.fsm.set_preset(self.preset_var.get())

    def _on_scale(self, value) -> None:
        if self._loading:
            return
        self.fsm.set_text_scale(float(value))

    def _on_gap(self, value) -> None:
        if self._loading:
            return
        val = float(value)
        self.gap_readout_var.set(msg.ANNOT_GAP_READOUT.format(gap=f"{val:.2f}"))
        self.fsm.set_region_gap(val, repaint=False)

    def _on_show(self) -> None:
        self.fsm.set_show_annotations(self.show_var.get())

    def _on_inch(self) -> None:
        self.fsm.set_show_inch(self.inch_var.get())

    def _sync_widgets(self) -> None:
        """Reload the panel from the FSM (selection / document change).
        ``edit_reset()`` after every programmatic load so the widget's own
        Ctrl+Z can never revert into another callout's text."""
        self._loading = True
        try:
            co = self.fsm.selected()
            cid = None if co is None else co.cid
            want = "" if co is None else co.text
            if cid != self._loaded_cid or want != self._note_text():
                self.text.configure(state="normal")
                self.text.delete("1.0", "end")
                self.text.insert("1.0", want)
                self.text.edit_reset()
                self.text.edit_modified(False)
            self._loaded_cid = cid
            self.text.configure(state="normal" if co is not None else "disabled")
            is_line = co is not None and co.kind == "line"
            is_region = co is not None and co.kind == "region"
            if is_region:
                self.preset.configure(values=REGION_PRESETS, state="readonly")
                self.preset_var.set(co.text if co.text in REGION_PRESETS else "")
            elif is_line:
                self.preset.configure(values=LINE_PRESETS, state="readonly")
                self.preset_var.set(co.text if co.text in LINE_PRESETS else "")
            else:
                self.preset.configure(state="disabled")
                self.preset_var.set("")
            for i, sw in enumerate(self.swatches):
                sw.configure(highlightbackground=(
                    COLORS["annot_selected"] if co is not None and co.color_idx == i
                    else COLORS["bg"]))
            self.scale.set(self.fsm.aset.text_scale)
            self.gap_scale.set(self.fsm.aset.region_gap)
            self.gap_readout_var.set(
                msg.ANNOT_GAP_READOUT.format(gap=f"{self.fsm.aset.region_gap:.2f}")
            )
            self.inch_var.set(self.fsm.aset.show_inch)
            letters = co is not None and is_letters(co)
            self.style_var.set("letters" if letters else (co.style if co is not None else "arrow"))
            for rb in self.style_radios.values():
                rb.configure(state="normal" if self.fsm.can_set_style else "disabled")
            self._tag_cid = co.cid if letters and co is not None else None
            self.tag_var.set(co.tag or "" if letters and co is not None else "")
            self.tag_entry.configure(state="normal" if self.fsm.can_set_tag else "disabled")
            self.letters_all_btn.configure(
                state="normal" if self.fsm.can_letters_all else "disabled")
        finally:
            self._loading = False
        self._refresh_chrome()

    def load_document(self) -> None:
        """The App swapped the set (open / close / clear): reset every widget."""
        self._bbox_cache = _UNSET
        self._loaded_cid = object()  # force a text reload
        self._sync_widgets()
        self.repaint_annot()

    def _refresh_chrome(self) -> None:
        on = self.fsm.mode == AnnotateMode.ON
        self.mode_btn.config(
            text=msg.ANNOT_MODE_TOGGLE_OFF if on else msg.ANNOT_MODE_TOGGLE_ON)
        n = len(self.fsm.aset.callouts)
        o = self.fsm.orphan_count() if self.model is not None and n else 0
        summary = (msg.ANNOT_SUMMARY_ORPHANS.format(n=n, o=o) if o
                   else msg.ANNOT_SUMMARY.format(n=n)) if n else ""
        if on:
            summary = (summary + "  ·  " if summary else "") + msg.SECTION_MODE_ON
        self.section.set_summary(summary)
        self._notify_state()

    def add_state_listener(self, listener) -> None:
        """A2b: ``listener()`` runs after every chrome refresh (toolbar enable
        / armed states). Additive; the FSM and its ports are unchanged."""
        if listener not in self._state_listeners:
            self._state_listeners.append(listener)

    def _notify_state(self) -> None:
        for listener in list(self._state_listeners):
            listener()

    def _click_export_pdf(self) -> None:
        if self._on_export_pdf is not None:
            self._on_export_pdf()

    # ----------------------------------------------------------- rendering
    def paint(self, _viewer=None) -> None:
        """Overlay painter (Viewer hook): runs after every ``redraw()``."""
        self._bbox_cache = _UNSET  # geometry may have changed under this redraw
        self.viewer.canvas.delete(ANNOT_TAG)
        self._paint()

    def repaint_annot(self) -> None:
        """Repaint only tag ``annot`` (drags, selection, edits)."""
        self.viewer.canvas.delete(ANNOT_TAG)
        self._paint()
        self._refresh_chrome()

    def _paint(self) -> None:
        fsm = self.fsm
        if self.model is None or not fsm.show_annotations or not fsm.aset.callouts:
            return
        fsm.refresh_hints()
        h = self._text_h()
        px = self._px()
        t = self.viewer.transform
        on = fsm.mode == AnnotateMode.ON
        any_fill = False
        for v in fsm.layout():
            if v.region_fills:
                any_fill = True
            self._paint_callout(v, h, px, t, on)
        if any_fill:
            self.viewer.canvas.tag_lower(ANNOT_FILL_TAG)

    def _paint_callout(self, v: CalloutView, h: float, px: int, t, on: bool) -> None:
        c = self.viewer.canvas
        co = v.callout
        col = COLORS[f"annot_{co.color_idx % PALETTE_SIZE}"]
        ghost = COLORS["annot_ghost"]
        sel_col = COLORS["annot_selected"]
        tag = (ANNOT_TAG,)
        scale = t.scale

        if v.region_fills:
            stip = "gray50" if (v.selected and on) else "gray25"
            ftag = (ANNOT_TAG, ANNOT_FILL_TAG)
            for rf in v.region_fills:
                if not rf.ok:
                    continue
                for rx0, ry0, rx1, ry1 in rf.rects:
                    fx0, fy0 = t.to_screen(Pt(rx0, ry1))
                    fx1, fy1 = t.to_screen(Pt(rx1, ry0))
                    c.create_rectangle(
                        fx0, fy0, fx1, fy1, fill=col, outline="", stipple=stip, tags=ftag
                    )

        for av in v.arrows:
            if av.orphan:
                continue
            self._paint_highlight(av.rt.geom, col, t)
        # note box
        x0, y0, x1, y1 = v.box
        sx0, sy0 = t.to_screen(Pt(x0, y1))
        sx1, sy1 = t.to_screen(Pt(x1, y0))
        if v.selected and on:
            c.create_rectangle(sx0 - 3, sy0 - 3, sx1 + 3, sy1 + 3, outline=sel_col,
                               width=2, tags=tag)
        # leaders (under the box so the box edge stays clean); none in letters mode
        for av in v.arrows:
            if v.letters or av.tip is None or av.start is None:
                continue
            lc = ghost if av.orphan else col
            dash = (4, 3) if av.orphan else None
            self._paint_leader(av.start, av.tip, lc, dash, h, scale, t)
        c.create_rectangle(
            sx0, sy0, sx1, sy1, outline=col, fill=COLORS["canvas_bg"], width=2,
            dash=(5, 3) if co.text == "" else None, tags=tag)
        font = self._font(px)
        for i, line in enumerate(co.text.split("\n")):
            if not line:
                continue
            lx, ly = t.to_screen(Pt(x0 + 0.3 * h, y1 - 0.3 * h - i * 1.25 * h))
            c.create_text(lx, ly, text=line, anchor="nw", fill=col, font=font, tags=tag)
        c.create_text(sx0, sy0 - 1, text=v.label, anchor="sw", fill=col,
                      font=self._font(max(FONT_PX_MIN, round(0.85 * px)), True), tags=tag)
        if v.letters:
            self._paint_letters(v, col, ghost, sel_col, px, t, on)
        elif on and v.selected:
            for av in v.arrows:
                if av.tip is None:
                    continue
                hx, hy = t.to_screen(av.tip)
                r = 5
                c.create_rectangle(
                    hx - r, hy - r, hx + r, hy + r,
                    fill=sel_col if av.selected else col,
                    outline=sel_col if av.selected else COLORS["canvas_bg"],
                    width=2, tags=tag)

    def _paint_letters(self, v: CalloutView, col: str, ghost: str, sel_col: str,
                       px: int, t, on: bool) -> None:
        """Letters mode (ADR-040) & pocket regions (ADR-041): the label on each
        target/seed, in the callout colour (grey for an orphan); the selected
        callout gets a frame round each letter (the selectable item) and the
        selected target/seed a stronger one."""
        c = self.viewer.canvas
        font = self._font(max(FONT_PX_MIN, round(FONT_SCALE * px)), True)
        hw = max(7.0, 0.36 * px * len(v.label) + 4.0)
        hh = max(7.0, 0.62 * px)
        items: list[tuple[Pt | None, bool, bool]] = [
            (av.letter, av.orphan, av.selected) for av in v.arrows
        ] + [
            (sv.letter, sv.orphan, sv.selected) for sv in v.seeds
        ]
        for spot, orphan, sel in items:
            if spot is None:
                continue
            x, y = t.to_screen(spot)
            c.create_text(x, y, text=v.label, anchor="center",
                          fill=ghost if orphan else col, font=font, tags=(ANNOT_TAG,))
            if on and v.selected:
                c.create_rectangle(
                    x - hw, y - hh, x + hw, y + hh,
                    outline=sel_col if sel else col,
                    width=2 if sel else 1, tags=(ANNOT_TAG,))

    def _paint_leader(self, a: Pt, b: Pt, color: str, dash, h: float,
                      scale: float, t) -> None:
        c = self.viewer.canvas
        ax, ay = t.to_screen(a)
        bx, by = t.to_screen(b)
        dx, dy = bx - ax, by - ay
        n = math.hypot(dx, dy)
        tag = (ANNOT_TAG,)
        c.create_line(ax, ay, bx, by, fill=color, width=2, dash=dash, tags=tag)
        if n <= 1e-6:
            return
        ux, uy = dx / n, dy / n
        length = min(0.9 * h * scale, n)           # arrowhead 0.9*H, capped to the leader
        half = 0.3 * h * scale
        bx0, by0 = bx - ux * length, by - uy * length
        c.create_polygon(
            bx, by, bx0 - uy * half, by0 + ux * half, bx0 + uy * half, by0 - ux * half,
            fill=color, outline=color, tags=tag)

    def _paint_highlight(self, geom, color: str, t) -> None:
        c = self.viewer.canvas
        tag = (ANNOT_TAG,)
        if isinstance(geom, Circ):
            x1, y1 = t.to_screen(Pt(geom.center.x - geom.r, geom.center.y + geom.r))
            x2, y2 = t.to_screen(Pt(geom.center.x + geom.r, geom.center.y - geom.r))
            c.create_oval(x1, y1, x2, y2, outline=color, width=2, tags=tag)
        elif isinstance(geom, Seg):
            x1, y1 = t.to_screen(geom.a)
            x2, y2 = t.to_screen(geom.b)
            c.create_line(x1, y1, x2, y2, fill=color, width=3, tags=tag)
        elif isinstance(geom, Arc):
            pts = [t.to_screen(p) for p in flatten_arc(geom)]
            c.create_line(*[q for p in pts for q in p], fill=color, width=3, tags=tag)
        elif isinstance(geom, PointEnt):
            x, y = t.to_screen(geom.p)
            c.create_oval(x - 6, y - 6, x + 6, y + 6, outline=color, width=2, tags=tag)
