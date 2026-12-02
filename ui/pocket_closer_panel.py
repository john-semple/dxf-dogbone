"""Pocket closer panel + shell (ADR-044). Thin tkinter: events → engine."""
from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable

from geometry.entities import Arc, EditResult, Entity, Pt, Seg
from model.model import Model
from model.snapshots import SnapshotStack
from rules.filters import eps_pick_from_scale, promoted_edge_at
from rules.manual_edit import close_pocket
from ui.canvas_view import Viewer, flatten_arc
from ui.collapsible import CollapsibleSection
from ui.pocket_closer_fsm import PocketCloserFSM, PocketCloserMode
from ui.rounded_button import RoundedButton, quiet_button
from ui.theme import COLORS as THEME, font as theme_font
import ui.messages as msg

UI_PICK_PX = 10.0
FLASH_TAG = "mpocket_flash"
PREVIEW_TAG = "mpocket_prev"
PILL_TAG = "mpocket_pill"
PREVIEW_COLOR = THEME["delete"]
FLASH_COLOR = THEME["highlight"]
PREVIEW_WIDTH = 3


class PocketCloserPanel(ttk.Frame):
    def __init__(
        self, master, viewer: Viewer, model: Model | None,
        stack: SnapshotStack | None = None, on_status=None,
        on_enter=None, *, bare: bool = False, on_mode_change=None,
        get_radius_mm: Callable[[], float | None] | None = None,
    ):
        super().__init__(master, style="TFrame")
        self.viewer = viewer
        self.model = model
        self.stack = stack
        self._on_status = on_status
        self._on_enter = on_enter
        self._on_mode_change = on_mode_change
        self._get_radius_mm = get_radius_mm
        self.fsm = PocketCloserFSM(ports=self)
        self._bound = False
        self._saved_bindings: dict[str, str] = {}
        self._pan_from: tuple[float, float] | None = None
        self._pill: tk.Canvas | None = None
        self._done_btn: RoundedButton | None = None

        if bare:
            self.section = None
            body = self
        else:
            self.section = CollapsibleSection(
                self, msg.POCKET_CLOSER_MODE_TOGGLE_ON)
            self.section.pack(fill=tk.X, pady=(0, 6))
            body = self.section.body
        self.mode_btn = ttk.Button(
            body, text=msg.POCKET_CLOSER_MODE_TOGGLE_ON,
            style="TrimMode.TButton", command=self.toggle_mode)
        self.mode_btn.pack(fill=tk.X)
        self.hint = tk.Label(
            body, text=msg.POCKET_CLOSER_HINT,
            bg=THEME["bg"], fg=THEME["fg_muted"],
            font=theme_font(9), wraplength=248, justify="left", anchor="w",
        )
        self.hint.pack(anchor="w", fill=tk.X, pady=(4, 0))
        self._emit_status()

    @property
    def _primitives(self) -> list[Entity]:
        if self.model is None:
            return []
        return self.model.state.primitives

    def pick_edge(self, p_world: Pt) -> Seg | None:
        eps_pick = eps_pick_from_scale(self.viewer.transform.scale,
                                       pick_px=UI_PICK_PX)
        return promoted_edge_at(self._primitives, p_world, eps_pick)

    def propose(
        self, eid_a: str, eid_b: str, hint_a: Pt, hint_b: Pt
    ) -> EditResult:
        r = None if self._get_radius_mm is None else self._get_radius_mm()
        if r is None:
            return EditResult(
                ok=False,
                reason="POCKET_CLOSER: tool diameter entry is invalid",
                deletions=[],
                trims=[],
            )
        return close_pocket(
            self._primitives, eid_a, eid_b, hint_a, hint_b, r)

    def apply(self, res: EditResult) -> None:
        assert self.model is not None
        if self.stack is not None:
            self.stack.push()
        self.model.apply_edit(res)
        self.viewer.set_model(self.model.state, refit=False)

    def toggle_mode(self) -> None:
        if self.fsm.mode == PocketCloserMode.OFF:
            if self._on_enter is not None:
                self._on_enter()
            self.fsm.enter()
            self.bind_canvas()
        else:
            self.fsm.exit()
            self.unbind_canvas()
        self._refresh_button()
        self._emit_status()
        self._clear_overlays()
        if self._on_mode_change is not None:
            self._on_mode_change()

    def force_exit(self) -> None:
        if self.fsm.mode == PocketCloserMode.ON:
            self.fsm.exit()
            self.unbind_canvas()
            self._refresh_button()
            self._clear_overlays()
            if self._on_mode_change is not None:
                self._on_mode_change()

    def _refresh_button(self) -> None:
        on = self.fsm.mode == PocketCloserMode.ON
        self.mode_btn.config(
            text=(msg.POCKET_CLOSER_MODE_TOGGLE_OFF if on
                  else msg.POCKET_CLOSER_MODE_TOGGLE_ON))
        if self.section is not None:
            self.section.set_summary(msg.SECTION_MODE_ON if on else "")

    def _emit_status(self) -> None:
        if self._on_status is not None:
            text = self.fsm.status
            if self.fsm.inline:
                text = f"{text}    {self.fsm.inline}"
            self._on_status(text)

    def bind_canvas(self) -> None:
        if self._bound:
            return
        c = self.viewer.canvas
        handlers = {
            "<ButtonPress-1>": self._on_left,
            "<Button-3>": self._on_right,
            "<Escape>": self._on_esc,
            "<ButtonPress-2>": self._on_pan_press,
            "<B2-Motion>": self._on_pan_drag,
            "<ButtonRelease-2>": self._on_pan_release,
        }
        for seq, handler in handlers.items():
            self._saved_bindings[seq] = c.bind(seq)
            c.bind(seq, handler)
        self._show_done_button()
        self._bound = True

    def unbind_canvas(self) -> None:
        if not self._bound:
            return
        c = self.viewer.canvas
        for seq, script in self._saved_bindings.items():
            c.bind(seq, script)
        self._saved_bindings.clear()
        self._bound = False
        self._pan_from = None
        self._hide_done_button()
        self._clear_overlays()

    def _on_left(self, ev) -> None:
        w = self.viewer.transform.to_world(ev.x, ev.y)
        self.fsm.click_world(w)
        self._sync_view()
        self._emit_status()

    def _on_right(self, _ev) -> None:
        self.force_exit()
        self._emit_status()

    def _on_esc(self, _ev) -> str:
        self._on_right(None)
        return "break"

    def _on_pan_press(self, ev) -> None:
        self._pan_from = (ev.x, ev.y)

    def _on_pan_drag(self, ev) -> None:
        if self._pan_from is None:
            return
        dx, dy = ev.x - self._pan_from[0], ev.y - self._pan_from[1]
        if dx == 0 and dy == 0:
            return
        self._pan_from = (ev.x, ev.y)
        self.viewer.canvas.move("all", dx, dy)
        self.viewer.transform = self.viewer.transform.panned_by(dx, dy)

    def _on_pan_release(self, _ev) -> None:
        self._pan_from = None

    def _show_done_button(self) -> None:
        c = self.viewer.canvas
        if self._done_btn is None:
            self._done_btn = quiet_button(
                c, msg.POCKET_CLOSER_MODE_TOGGLE_OFF, self.toggle_mode)
        self._done_btn.place(relx=0.5, rely=1.0, anchor="s", y=-20)

    def _hide_done_button(self) -> None:
        if self._done_btn is not None:
            self._done_btn.place_forget()

    def _clear_overlays(self) -> None:
        c = self.viewer.canvas
        for tag in (FLASH_TAG, PREVIEW_TAG, PILL_TAG):
            c.delete(tag)
        self._destroy_pill()

    def _destroy_pill(self) -> None:
        if self._pill is not None:
            try:
                self._pill.destroy()
            except tk.TclError:
                pass
            self._pill = None

    def _draw_seg(self, seg: Seg, color: str, width: int, tag: str) -> None:
        t = self.viewer.transform
        x1, y1 = t.to_screen(seg.a)
        x2, y2 = t.to_screen(seg.b)
        self.viewer.canvas.create_line(
            x1, y1, x2, y2, fill=color, width=width, tags=(tag,))

    def _sync_view(self) -> None:
        self._clear_overlays()
        c = self.viewer.canvas
        t = self.viewer.transform
        if self.fsm.seg_a is not None:
            self._draw_seg(self.fsm.seg_a, FLASH_COLOR, 2, FLASH_TAG)
        if self.fsm.seg_b is not None:
            self._draw_seg(self.fsm.seg_b, FLASH_COLOR, 2, FLASH_TAG)
        res = self.fsm.pending
        if res is None or not res.ok:
            return
        anchor = Pt(0.0, 0.0)
        n_drawn = 0
        for ent in res.additions:
            if isinstance(ent, Arc):
                pts = flatten_arc(ent)
                if len(pts) >= 2:
                    coords: list[float] = []
                    for p in pts:
                        sx, sy = t.to_screen(p)
                        coords.extend((sx, sy))
                    c.create_line(*coords, fill=PREVIEW_COLOR,
                                  width=PREVIEW_WIDTH, tags=(PREVIEW_TAG,))
                anchor = ent.center
                n_drawn += 1
            elif isinstance(ent, Seg):
                self._draw_seg(ent, PREVIEW_COLOR, PREVIEW_WIDTH, PREVIEW_TAG)
                anchor = Pt(0.5 * (ent.a.x + ent.b.x),
                            0.5 * (ent.a.y + ent.b.y))
                n_drawn += 1
        if n_drawn:
            self._show_confirm_pill(anchor)

    def _show_confirm_pill(self, anchor: Pt) -> None:
        self._destroy_pill()
        if self.fsm.pending is None:
            return
        t = self.viewer.transform
        cx, cy = t.to_screen(anchor)
        label = msg.POCKET_CLOSER_PILL_CONFIRM
        font = tkfont.Font(root=self.viewer.canvas, font=theme_font(9))
        width = int(font.measure(label) + 36)
        height = 30
        w = max(1, self.viewer.canvas.winfo_width())
        h = max(1, self.viewer.canvas.winfo_height())
        x = min(max(cx + 12, 8), max(w - width - 8, 8))
        y = min(max(cy - height - 8, 8), max(h - height - 8, 8))
        pill = tk.Canvas(
            self.viewer.canvas, width=width, height=height,
            highlightthickness=0, bd=0, bg=THEME["canvas_bg"],
            cursor="hand2")
        _paint_pill(pill, width, height, label, hover=False)

        def _hover(on: bool) -> None:
            _paint_pill(pill, width, height, label, hover=on)

        pill.bind("<Enter>", lambda _e: _hover(True))
        pill.bind("<Leave>", lambda _e: _hover(False))
        pill.bind("<Button-1>", lambda _e: self.confirm_click())
        self.viewer.canvas.create_window(x, y, window=pill, anchor="nw",
                                         tags=(PILL_TAG,))
        self._pill = pill

    def confirm_click(self) -> EditResult | None:
        res = self.fsm.confirm()
        self._clear_overlays()
        self._emit_status()
        return res


def _rounded_points(x1, y1, x2, y2, r, steps=8):
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    pts: list[float] = []
    corners = (
        (x2 - r, y1 + r, 270, 360),
        (x2 - r, y2 - r, 0, 90),
        (x1 + r, y2 - r, 90, 180),
        (x1 + r, y1 + r, 180, 270),
    )
    for cx, cy, a0, a1 in corners:
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append(cx + r * math.cos(a))
            pts.append(cy + r * math.sin(a))
    return pts


def _paint_pill(canvas, width, height, label, *, hover):
    canvas.delete("all")
    fill = THEME["dock_btn_hover"] if hover else THEME["dock_btn"]
    canvas.create_polygon(
        _rounded_points(1, 1, width - 2, height - 2, height / 2),
        smooth=False, fill=fill, outline=THEME["dock_edge"], width=1)
    canvas.create_text(
        width / 2, height / 2, text=label,
        fill=THEME["dock_text"], font=theme_font(9))
