"""Complete-circle headless FSM (ADR-033) — canvas-free, no tkinter.

One-pick + Confirm: click an ARC → preview full CIRCLE → apply_edit
(delete Arc + mint Circ). Dogbone relief arcs are refused by the engine
when the ports pass ``dogbone_arc_eids``.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Protocol

from geometry.entities import Arc, EditResult, Pt
import ui.messages as msg


class CompleteMode(Enum):
    OFF = auto()
    ON = auto()


class CompletePorts(Protocol):
    def pick_arc(self, p_world: Pt) -> Arc | None: ...
    def propose(self, eid: str) -> EditResult: ...
    def apply(self, res: EditResult) -> None: ...


@dataclass
class CompleteFSM:
    ports: CompletePorts
    mode: CompleteMode = CompleteMode.OFF
    picked_eid: str | None = None
    picked_arc: Arc | None = None
    pending: EditResult | None = None
    inline: str | None = None
    status: str = ""
    applied_count: int = 0

    def _set_status(self, text: str, inline: str | None = None) -> None:
        self.status = text
        self.inline = inline

    def _clear_pick(self) -> None:
        self.picked_eid = None
        self.picked_arc = None
        self.pending = None
        self.inline = None

    def enter(self) -> None:
        self.mode = CompleteMode.ON
        self._clear_pick()
        self._set_status(msg.COMPLETE_MODE_ENTER)

    def exit(self) -> None:
        self.mode = CompleteMode.OFF
        self._clear_pick()
        self._set_status(msg.COMPLETE_MODE_EXIT)

    def click_world(self, p_world: Pt) -> None:
        if self.mode != CompleteMode.ON:
            return
        arc = self.ports.pick_arc(p_world)
        if arc is None:
            return
        self.picked_eid = arc.eid
        self.picked_arc = arc
        res = self.ports.propose(arc.eid)
        self.pending = res
        if not res.ok:
            assert res.reason is not None
            self._clear_pick()
            self._set_status(
                msg.COMPLETE_PICK_STATUS,
                inline=msg.COMPLETE_TOAST_REFUSED.format(reason=res.reason))
            return
        self._set_status(msg.COMPLETE_PREVIEW_STATUS)

    def confirm(self) -> EditResult | None:
        if self.mode != CompleteMode.ON or self.picked_eid is None:
            return None
        res = self.ports.propose(self.picked_eid)
        if not res.ok:
            assert res.reason is not None
            self._clear_pick()
            self._set_status(
                msg.COMPLETE_PICK_STATUS,
                inline=msg.COMPLETE_TOAST_REFUSED.format(reason=res.reason))
            return None
        self.ports.apply(res)
        self.applied_count += 1
        self._clear_pick()
        self._set_status(msg.COMPLETE_TOAST_APPLIED + "  " + msg.COMPLETE_PICK_STATUS)
        return res
