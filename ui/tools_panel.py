"""Tools rail section — Trim / Extend / Complete / Radius / Pocket Closer.

Presentation only: one button per tool, stacked top-to-bottom. Click
toggles that tool's mode (sibling tools exit first). The active tool's
hint sits under the column. Canvas bindings and FSMs stay on the child
panels.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from model.model import Model
from model.snapshots import SnapshotStack
from ui.canvas_view import Viewer
from ui.collapsible import CollapsibleSection
from ui.complete_panel import CompletePanel
from ui.extend_panel import ExtendPanel
from ui.pocket_closer_panel import PocketCloserPanel
from ui.radius_panel import RadiusPanel
from ui.trim_panel import TrimPanel
import ui.messages as msg

# (key, idle label) — top-to-bottom button order
_TOOL_CHOICES: tuple[tuple[str, str], ...] = (
    ("trim", msg.TRIM_MODE_TOGGLE_ON),
    ("extend", msg.EXTEND_MODE_TOGGLE_ON),
    ("complete", msg.COMPLETE_MODE_TOGGLE_ON),
    ("radius", msg.RADIUS_MODE_TOGGLE_ON),
    ("pocket_closer", msg.POCKET_CLOSER_MODE_TOGGLE_ON),
)


class ToolsPanel(ttk.Frame):
    """One collapsible ``Tools`` section with a column of tool buttons."""

    def __init__(self, master, viewer: Viewer, model: Model | None,
                 on_status=None, on_enter_tool=None,
                 get_radius_mm: Callable[[], float | None] | None = None):
        super().__init__(master, style="TFrame")
        self.viewer = viewer
        self._on_status = on_status
        self._on_enter_tool = on_enter_tool

        self.section = CollapsibleSection(self, msg.SECTION_TOOLS)
        self.section.pack(fill=tk.X, pady=(0, 6))
        body = self.section.body

        self._btn_col = ttk.Frame(body, style="TFrame")
        self._btn_col.pack(fill=tk.X)

        self._buttons: dict[str, ttk.Button] = {}
        for i, (key, label) in enumerate(_TOOL_CHOICES):
            btn = ttk.Button(
                self._btn_col, text=label, style="TrimMode.TButton",
                command=lambda k=key: self._on_tool_click(k))
            btn.pack(fill=tk.X, pady=(0 if i == 0 else 4, 0))
            self._buttons[key] = btn

        self._host = ttk.Frame(body, style="TFrame")
        self._host.pack(fill=tk.X, pady=(6, 0))

        self.trim_panel = TrimPanel(
            self._host, viewer, model, on_status=on_status,
            on_enter=lambda: self._child_entering("trim"),
            bare=True, on_mode_change=self._sync_chrome)
        self.extend_panel = ExtendPanel(
            self._host, viewer, model, on_status=on_status,
            on_enter=lambda: self._child_entering("extend"),
            bare=True, on_mode_change=self._sync_chrome)
        self.complete_panel = CompletePanel(
            self._host, viewer, model, on_status=on_status,
            on_enter=lambda: self._child_entering("complete"),
            bare=True, on_mode_change=self._sync_chrome)
        self.radius_panel = RadiusPanel(
            self._host, viewer, model, on_status=on_status,
            on_enter=lambda: self._child_entering("radius"),
            bare=True, on_mode_change=self._sync_chrome,
            get_radius_mm=get_radius_mm)
        self.pocket_closer_panel = PocketCloserPanel(
            self._host, viewer, model, on_status=on_status,
            on_enter=lambda: self._child_entering("pocket_closer"),
            bare=True, on_mode_change=self._sync_chrome,
            get_radius_mm=get_radius_mm)

        self._slots = {
            "trim": self.trim_panel,
            "extend": self.extend_panel,
            "complete": self.complete_panel,
            "radius": self.radius_panel,
            "pocket_closer": self.pocket_closer_panel,
        }
        # Column buttons own Start/Done; hide each panel's own mode button.
        for panel in self._slots.values():
            panel.mode_btn.pack_forget()
            panel.pack(fill=tk.X)
            panel.pack_forget()

        self._active_key = "trim"
        self._show_hint("trim")
        self._sync_chrome()

    @property
    def model(self) -> Model | None:
        return self.trim_panel.model

    @model.setter
    def model(self, value: Model | None) -> None:
        self.trim_panel.model = value
        self.extend_panel.model = value
        self.complete_panel.model = value
        self.radius_panel.model = value
        self.pocket_closer_panel.model = value

    @property
    def stack(self) -> SnapshotStack | None:
        return self.trim_panel.stack

    @stack.setter
    def stack(self, value: SnapshotStack | None) -> None:
        self.trim_panel.stack = value
        self.extend_panel.stack = value
        self.complete_panel.stack = value
        self.radius_panel.stack = value
        self.pocket_closer_panel.stack = value

    def selected_key(self) -> str:
        return self._active_key

    def force_exit_all(self) -> None:
        self.trim_panel.force_exit()
        self.extend_panel.force_exit()
        self.complete_panel.force_exit()
        self.radius_panel.force_exit()
        self.pocket_closer_panel.force_exit()
        self._sync_chrome()

    def clear_previews(self) -> None:
        for panel in self._slots.values():
            panel.fsm._clear_pick()
            panel._clear_overlays()

    def select_tool(self, key: str) -> None:
        """Show that tool's hint and remember it (does not enter mode)."""
        if key not in self._slots:
            return
        self._active_key = key
        self._show_hint(key)
        self._sync_chrome()

    def _on_tool_click(self, key: str) -> None:
        panel = self._slots[key]
        if panel.fsm.mode.name == "ON":
            panel.toggle_mode()
            self._show_hint(key)
            self._sync_chrome()
            return
        self._active_key = key
        self._show_hint(key)
        panel.toggle_mode()
        self._sync_chrome()

    def _child_entering(self, key: str) -> None:
        for k, panel in self._slots.items():
            if k != key:
                panel.force_exit()
        if self._on_enter_tool is not None:
            self._on_enter_tool(key)
        self._active_key = key
        self._show_hint(key)
        self._sync_chrome()

    def _show_hint(self, key: str) -> None:
        for k, panel in self._slots.items():
            if k == key:
                if not panel.winfo_manager():
                    panel.pack(fill=tk.X)
            else:
                panel.pack_forget()

    def _sync_chrome(self) -> None:
        """Button labels/styles + section summary from live FSM modes."""
        active_on = None
        for key, label in _TOOL_CHOICES:
            panel = self._slots[key]
            on = panel.fsm.mode.name == "ON"
            btn = self._buttons[key]
            if on:
                active_on = key
                btn.configure(text=msg.TRIM_MODE_TOGGLE_OFF,  # "Done"
                              style="Selected.TButton")
            else:
                btn.configure(text=label, style="TrimMode.TButton")
        if active_on is not None:
            self._active_key = active_on
            self._show_hint(active_on)
            name = dict(_TOOL_CHOICES).get(active_on, "")
            self.section.set_summary(name if name else msg.SECTION_MODE_ON)
        else:
            self.section.set_summary("")
