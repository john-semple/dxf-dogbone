"""Pocket closer headless FSM (ADR-044) — canvas-free, no tkinter.

Two-pick + Confirm: click wall A near close end → click wall B near
close end → preview arcs+connector → apply_edit (additions only).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Protocol

from geometry.entities import EditResult, Pt, Seg
import ui.messages as msg


class PocketCloserMode(Enum):
    OFF = auto()
    ON = auto()


class PocketCloserPorts(Protocol):
    def pick_edge(self, p_world: Pt) -> Seg | None: ...
    def propose(
        self, eid_a: str, eid_b: str, hint_a: Pt, hint_b: Pt
    ) -> EditResult: ...
    def apply(self, res: EditResult) -> None: ...


@dataclass
class PocketCloserFSM:
    ports: PocketCloserPorts
    mode: PocketCloserMode = PocketCloserMode.OFF
    eid_a: str | None = None
    seg_a: Seg | None = None
    hint_a: Pt | None = None
    eid_b: str | None = None
    seg_b: Seg | None = None
    hint_b: Pt | None = None
    pending: EditResult | None = None
    inline: str | None = None
    status: str = ""
    applied_count: int = 0

    def _set_status(self, text: str, inline: str | None = None) -> None:
        self.status = text
        self.inline = inline

    def _clear_pick(self) -> None:
        self.eid_a = None
        self.seg_a = None
        self.hint_a = None
        self.eid_b = None
        self.seg_b = None
        self.hint_b = None
        self.pending = None
        self.inline = None

    def enter(self) -> None:
        self.mode = PocketCloserMode.ON
        self._clear_pick()
        self._set_status(msg.POCKET_CLOSER_MODE_ENTER)

    def exit(self) -> None:
        self.mode = PocketCloserMode.OFF
        self._clear_pick()
        self._set_status(msg.POCKET_CLOSER_MODE_EXIT)

    def click_world(self, p_world: Pt) -> None:
        if self.mode != PocketCloserMode.ON:
            return
        seg = self.ports.pick_edge(p_world)
        if seg is None:
            return
        if self.eid_a is None:
            self.eid_a = seg.eid
            self.seg_a = seg
            self.hint_a = p_world
            self._set_status(msg.POCKET_CLOSER_PICK_SECOND)
            return
        self.eid_b = seg.eid
        self.seg_b = seg
        self.hint_b = p_world
        assert self.eid_a is not None and self.hint_a is not None
        res = self.ports.propose(
            self.eid_a, self.eid_b, self.hint_a, self.hint_b)
        self.pending = res
        if not res.ok:
            assert res.reason is not None
            self.eid_b = None
            self.seg_b = None
            self.hint_b = None
            self.pending = None
            self._set_status(
                msg.POCKET_CLOSER_PICK_SECOND,
                inline=msg.POCKET_CLOSER_TOAST_REFUSED.format(
                    reason=res.reason))
            return
        self._set_status(msg.POCKET_CLOSER_PREVIEW_STATUS)

    def confirm(self) -> EditResult | None:
        if (self.mode != PocketCloserMode.ON
                or self.eid_a is None or self.eid_b is None
                or self.hint_a is None or self.hint_b is None):
            return None
        res = self.ports.propose(
            self.eid_a, self.eid_b, self.hint_a, self.hint_b)
        if not res.ok:
            assert res.reason is not None
            self.eid_b = None
            self.seg_b = None
            self.hint_b = None
            self.pending = None
            self._set_status(
                msg.POCKET_CLOSER_PICK_SECOND,
                inline=msg.POCKET_CLOSER_TOAST_REFUSED.format(
                    reason=res.reason))
            return None
        self.ports.apply(res)
        self.applied_count += 1
        self._clear_pick()
        self._set_status(
            msg.POCKET_CLOSER_TOAST_APPLIED + "  "
            + msg.POCKET_CLOSER_MODE_ENTER)
        return res
