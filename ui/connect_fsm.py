"""Connect-lines headless FSM (ADR-033) — canvas-free, no tkinter.

Two-pick + Confirm: click LINE A → click LINE B → preview bridge Seg →
apply_edit (insert minted Seg). Collinear / gap validation is the engine's.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Protocol

from geometry.entities import EditResult, Pt, Seg
import ui.messages as msg


class ConnectMode(Enum):
    OFF = auto()
    ON = auto()


class ConnectPorts(Protocol):
    def pick_edge(self, p_world: Pt) -> Seg | None: ...
    def propose(self, eid_a: str, eid_b: str) -> EditResult: ...
    def apply(self, res: EditResult) -> None: ...


@dataclass
class ConnectFSM:
    ports: ConnectPorts
    mode: ConnectMode = ConnectMode.OFF
    eid_a: str | None = None
    seg_a: Seg | None = None
    eid_b: str | None = None
    seg_b: Seg | None = None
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
        self.eid_b = None
        self.seg_b = None
        self.pending = None
        self.inline = None

    def enter(self) -> None:
        self.mode = ConnectMode.ON
        self._clear_pick()
        self._set_status(msg.CONNECT_MODE_ENTER)

    def exit(self) -> None:
        self.mode = ConnectMode.OFF
        self._clear_pick()
        self._set_status(msg.CONNECT_MODE_EXIT)

    def click_world(self, p_world: Pt) -> None:
        if self.mode != ConnectMode.ON:
            return
        seg = self.ports.pick_edge(p_world)
        if seg is None:
            return
        if self.eid_a is None:
            self.eid_a = seg.eid
            self.seg_a = seg
            self._set_status(msg.CONNECT_PICK_SECOND)
            return
        # second pick (or re-pick after a refused pair)
        self.eid_b = seg.eid
        self.seg_b = seg
        res = self.ports.propose(self.eid_a, self.eid_b)
        self.pending = res
        if not res.ok:
            assert res.reason is not None
            # keep first pick; drop second so the user can try another line
            self.eid_b = None
            self.seg_b = None
            self.pending = None
            self._set_status(
                msg.CONNECT_PICK_SECOND,
                inline=msg.CONNECT_TOAST_REFUSED.format(reason=res.reason))
            return
        self._set_status(msg.CONNECT_PREVIEW_STATUS)

    def confirm(self) -> EditResult | None:
        if (self.mode != ConnectMode.ON
                or self.eid_a is None or self.eid_b is None):
            return None
        res = self.ports.propose(self.eid_a, self.eid_b)
        if not res.ok:
            assert res.reason is not None
            self.eid_b = None
            self.seg_b = None
            self.pending = None
            self._set_status(
                msg.CONNECT_PICK_SECOND,
                inline=msg.CONNECT_TOAST_REFUSED.format(reason=res.reason))
            return None
        self.ports.apply(res)
        self.applied_count += 1
        self._clear_pick()
        self._set_status(msg.CONNECT_TOAST_APPLIED + "  " + msg.CONNECT_MODE_ENTER)
        return res
