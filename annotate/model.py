"""Annotation data model + its own undo/redo history (ADR-037a/c, brief A1).

stdlib + geometry only. Targets are entity ids (AGENTS invariant 3); the
optional ``hint`` is display-only (orphan drawing) and never used in logic.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from geometry.entities import Pt

PALETTE_SIZE = 8

CALLOUT_KINDS: tuple[str, ...] = ("hole", "arc", "line", "point", "free", "region")
TARGET_KINDS: tuple[str, ...] = ("circle", "arc", "line", "point")
CALLOUT_STYLES: tuple[str, ...] = ("arrow", "letters")  # ADR-040
TAG_MAX_LEN = 3
REGION_GAP_DEFAULT = 0.5
REGION_GAP_MIN = 0.05
REGION_GAP_MAX = 5.0
MAX_SEEDS_PER_CALLOUT = 500


@dataclass(frozen=True)
class Arrow:
    target_eid: str  # lines: clicked.members[0] if clicked.members else clicked.eid
    target_kind: str  # "circle" | "arc" | "line" | "point"
    anchor: float | None = None  # circle/arc: angle_deg on rim; line: t in [0,1] along the CANONICAL run; None = auto
    hint: Pt | None = None  # last-known anchor (orphan display ONLY; never logic)


@dataclass(frozen=True)
class Callout:
    cid: str  # "c<seq>"
    kind: str  # "hole" | "arc" | "line" | "point" | "free" | "region"
    text: str
    text_auto: bool
    note_pos: Pt  # world; TOP-LEFT of the note box (Y-up)
    color_idx: int  # 0..PALETTE_SIZE-1
    arrows: tuple[Arrow, ...]
    style: str = "arrow"  # ADR-040: "arrow" | "letters" (highlight + letter, no leader)
    tag: str | None = None  # ADR-040: custom letters label (1-3 chars, cp1252); None = auto
    seeds: tuple[Pt, ...] = ()  # ADR-041: world seed points for "region" callouts


@dataclass
class AnnotationSet:
    callouts: list[Callout] = field(default_factory=list)
    next_seq: int = 1
    text_scale: float = 1.0
    show_inch: bool = False
    region_gap: float = REGION_GAP_DEFAULT


class AnnotationHistory:
    """Deep-copy snapshot history over one ``AnnotationSet``.

    Discipline mirrors ``SnapshotStack``: ``push()`` BEFORE mutating the set;
    a push clears redo. ``undo``/``redo`` restore the set's fields IN PLACE so
    the caller's reference stays valid.
    """

    def __init__(self, aset: AnnotationSet) -> None:
        self._aset = aset
        self._undo: list[AnnotationSet] = []
        self._redo: list[AnnotationSet] = []

    def _snap(self) -> AnnotationSet:
        return copy.deepcopy(self._aset)

    def _restore(self, snap: AnnotationSet) -> None:
        snap = copy.deepcopy(snap)  # the stored snapshot must stay isolated
        self._aset.callouts = snap.callouts
        self._aset.next_seq = snap.next_seq
        self._aset.text_scale = snap.text_scale
        self._aset.show_inch = snap.show_inch
        self._aset.region_gap = snap.region_gap

    def push(self) -> None:
        self._undo.append(self._snap())
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._snap())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._snap())
        self._restore(self._redo.pop())
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)
