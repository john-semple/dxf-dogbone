"""Extend-line headless FSM (ADR-035) — canvas-free, no tkinter.

Two-pick + Confirm: click near a LINE end (subject) → click a LINE or ARC
(target) → preview → apply_edit. No intersection ahead → toast, keep subject.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Protocol

from geometry.entities import Arc, EditResult, Pt, Seg
import ui.messages as msg


class ExtendMode(Enum):
    OFF = auto()
    ON = auto()


class ExtendPorts(Protocol):
    def pick_edge(self, p_world: Pt) -> Seg | None: ...
    def pick_target(self, p_world: Pt) -> Seg | Arc | None: ...
    def propose(
        self, p_world: Pt, subject_eid: str, target_eid: str
    ) -> EditResult: ...
    def apply(self, res: EditResult) -> None: ...


@dataclass
class ExtendFSM:
    ports: ExtendPorts
    mode: ExtendMode = ExtendMode.OFF
    subject_eid: str | None = None
    subject_seg: Seg | None = None
    subject_click: Pt | None = None
    target_eid: str | None = None
    target_ent: Seg | Arc | None = None
    pending: EditResult | None = None
    inline: str | None = None
    status: str = ""
    applied_count: int = 0

    def _set_status(self, text: str, inline: str | None = None) -> None:
        self.status = text
        self.inline = inline

    def _clear_pick(self) -> None:
        self.subject_eid = None
        self.subject_seg = None
        self.subject_click = None
        self.target_eid = None
        self.target_ent = None
        self.pending = None
        self.inline = None

    def enter(self) -> None:
        self.mode = ExtendMode.ON
        self._clear_pick()
        self._set_status(msg.EXTEND_MODE_ENTER)

    def exit(self) -> None:
        self.mode = ExtendMode.OFF
        self._clear_pick()
        self._set_status(msg.EXTEND_MODE_EXIT)

    def click_world(self, p_world: Pt) -> None:
        if self.mode != ExtendMode.ON:
            return
        if self.subject_eid is None:
            seg = self.ports.pick_edge(p_world)
            if seg is None:
                return
            self.subject_eid = seg.eid
            self.subject_seg = seg
            self.subject_click = p_world
            self._set_status(msg.EXTEND_PICK_TARGET)
            return

        # second pick: target LINE or ARC (not the subject run)
        target = self.ports.pick_target(p_world)
        if target is None:
            return
        self.target_eid = target.eid
        self.target_ent = target
        assert self.subject_click is not None and self.subject_eid is not None
        res = self.ports.propose(
            self.subject_click, self.subject_eid, target.eid)
        self.pending = res
        if not res.ok:
            assert res.reason is not None
            self.target_eid = None
            self.target_ent = None
            self.pending = None
            self._set_status(
                msg.EXTEND_PICK_TARGET,
                inline=msg.EXTEND_TOAST_REFUSED.format(reason=res.reason))
            return
        self._set_status(msg.EXTEND_PREVIEW_STATUS)

    def confirm(self) -> EditResult | None:
        if (self.mode != ExtendMode.ON
                or self.subject_eid is None
                or self.target_eid is None
                or self.subject_click is None):
            return None
        res = self.ports.propose(
            self.subject_click, self.subject_eid, self.target_eid)
        if not res.ok:
            assert res.reason is not None
            self.target_eid = None
            self.target_ent = None
            self.pending = None
            self._set_status(
                msg.EXTEND_PICK_TARGET,
                inline=msg.EXTEND_TOAST_REFUSED.format(reason=res.reason))
            return None
        self.ports.apply(res)
        self.applied_count += 1
        self._clear_pick()
        self._set_status(msg.EXTEND_TOAST_APPLIED + "  " + msg.EXTEND_MODE_ENTER)
        return res
