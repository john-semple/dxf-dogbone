"""Annotate mode: canvas-free core (M-ANNOTATE phase A2a; ADR-037f/038/039).

Thin controller over ``annotate/`` (headless math, resolution, hit-test,
auto-text, history). No tkinter anywhere in this module's path - the FSM is
unit-tested directly against a fake ``AnnotatePorts``. All screen/world
conversion, fonts and widgets live in ``ui/annotate_panel.py``.

Every action the A2b toolbar needs is a method here (``arm_note``,
``arm_arrow``, ``add_all_matches``, ``reset_arrow``, ``delete_selected``,
``undo``, ``redo``, ``insert_symbol``) plus ``can_*`` enable predicates.

Discipline (ADR-038i): every committed edit is ``history.push()`` BEFORE the
mutation; one gesture = one push (a note/handle drag pushes once, on its first
real movement; a text-edit burst pushes once, on its first keystroke). The
sidecar is written through ``ports.persist()`` only at commit points / burst
ends - never per keystroke or per drag motion.

Rules reference entity ids only (AGENTS invariant 3); the only tolerance used
here is the one ``annotate/`` already owns (``EPS_COINCIDE`` is passed through
explicitly, ADR-006).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Callable, Protocol, Sequence

from annotate.autotext import REGION_PRESETS, apply_inch_alts, autotext
from annotate.hit import hit_test
from annotate.letters import callout_labels, is_letters, letter_spot, valid_tag
from annotate.model import (
    CALLOUT_STYLES,
    MAX_SEEDS_PER_CALLOUT,
    PALETTE_SIZE,
    REGION_GAP_MAX,
    REGION_GAP_MIN,
    AnnotationHistory,
    AnnotationSet,
    Arrow,
    Callout,
)
from annotate.regions import RegionFill, compute_region, region_label_point, region_union
from annotate.resolve import (
    ResolvedTarget,
    anchor_param_from_point,
    anchor_point,
    box_edge_point,
    default_note_pos,
    geometry_bbox,
    matching_circle_eids,
    note_box,
    resolve_arrow,
    target_at,
    text_height,
)
from geometry.entities import Entity, PointEnt, Pt
from geometry.tolerances import EPS_COINCIDE
import ui.messages as msg

TEXT_SCALE_MIN = 0.5
TEXT_SCALE_MAX = 3.0
REGION_GAP_SLIDER_MIN = 0.1
REGION_GAP_SLIDER_MAX = 2.0
_SCALE_STEP_EPS = 1e-9  # a scalar slider value, not a coordinate

_KIND_OF_TARGET = {"circle": "hole", "arc": "arc", "line": "line", "point": "point"}

Box = tuple[float, float, float, float]


class AnnotateMode(Enum):
    OFF = auto()
    ON = auto()


class AnnotatePorts(Protocol):
    """The canvas/widget boundary the FSM drives (all fakeable headless)."""

    @property
    def primitives(self) -> Sequence[Entity]: ...
    def exclude_eids(self) -> frozenset[str]: ...      # dogbone arc/throat eids
    def eps_pick(self) -> float: ...                   # world units
    def eps_hit(self) -> float: ...                    # world units
    def width_fn(self, text: str) -> float: ...        # world mm
    def persist(self) -> None: ...                     # write the sidecar
    def repaint(self) -> None: ...                     # repaint tag ``annot`` only
    def selection_changed(self) -> None: ...           # reload panel widgets
    def status(self, text: str) -> None: ...
    def insert_at_caret(self, glyph: str) -> str | None: ...  # -> full text
    def focus_note_text(self) -> None: ...


@dataclass
class _Drag:
    kind: str                      # "note" | "handle"
    cid: str
    arrow_index: int | None
    grab: tuple[float, float] = (0.0, 0.0)   # note: press offset from top-left
    pushed: bool = False


@dataclass(frozen=True)
class ArrowView:
    index: int
    rt: ResolvedTarget
    tip: Pt | None            # anchor (resolved) or cached hint (orphan); None = nothing to draw
    start: Pt | None          # leader start on the note-box edge
    orphan: bool
    selected: bool
    letter: Pt | None = None  # letters mode (ADR-040): label centre; ``start`` is None there


@dataclass(frozen=True)
class SeedView:
    index: int
    seed: Pt
    fill: RegionFill
    letter: Pt
    orphan: bool
    selected: bool


@dataclass(frozen=True)
class CalloutView:
    callout: Callout
    ordinal: int              # 1-based list order (ADR-039h)
    box: Box
    arrows: tuple[ArrowView, ...]
    selected: bool
    label: str = ""           # key label: "#n" (arrow) or the letter / custom tag (ADR-040)
    letters: bool = False
    region_fills: tuple[RegionFill, ...] = ()
    seeds: tuple[SeedView, ...] = ()


def same_target(a: ResolvedTarget, b: ResolvedTarget) -> bool:
    """True when both resolve to the same feature. Identity by eid / member
    eids only (never coordinates): a composite run and any of its members are
    the same line target."""
    if not (a.ok and b.ok and a.geom is not None and b.geom is not None):
        return False
    if a.kind != b.kind:
        return False

    def ids(rt: ResolvedTarget) -> set[str]:
        g = rt.geom
        out = {g.eid}
        out.update(getattr(g, "members", None) or ())
        return out

    return bool(ids(a) & ids(b))


class AnnotateFSM:
    def __init__(self, ports: AnnotatePorts, aset: AnnotationSet | None = None) -> None:
        self.ports = ports
        self.aset = aset if aset is not None else AnnotationSet()
        self.history = AnnotationHistory(self.aset)
        self.mode = AnnotateMode.OFF
        self.armed: str | None = None            # None | "note" | "arrow"
        self.selected_cid: str | None = None
        self.selected_arrow: int | None = None
        self.show_annotations = True             # view state, not in the sidecar
        self._drag: _Drag | None = None
        self._text_burst = False
        self._scale_burst = False
        self._gap_burst = False

    # ------------------------------------------------------------ plumbing
    @property
    def on(self) -> bool:
        return self.mode == AnnotateMode.ON

    @property
    def _prims(self) -> Sequence[Entity]:
        return self.ports.primitives

    def _resolve(self, arrow: Arrow) -> ResolvedTarget:
        return resolve_arrow(self._prims, arrow, eps_coincide=EPS_COINCIDE)

    def text_h(self) -> float:
        return text_height(geometry_bbox(self._prims), self.aset.text_scale)

    def _index(self, cid: str | None) -> int | None:
        if cid is None:
            return None
        for i, c in enumerate(self.aset.callouts):
            if c.cid == cid:
                return i
        return None

    def selected(self) -> Callout | None:
        i = self._index(self.selected_cid)
        return None if i is None else self.aset.callouts[i]

    def _set(self, cid: str, **fields) -> Callout | None:
        i = self._index(cid)
        if i is None:
            return None
        self.aset.callouts[i] = replace(self.aset.callouts[i], **fields)
        return self.aset.callouts[i]

    def ordinal(self, cid: str) -> int | None:
        i = self._index(cid)
        return None if i is None else i + 1

    def _next_color(self) -> int:
        used = Counter(c.color_idx for c in self.aset.callouts)
        for i in range(PALETTE_SIZE):
            if used[i] == 0:
                return i
        return min(range(PALETTE_SIZE), key=lambda i: (used[i], i))  # wrap

    def _regen(self, co: Callout) -> Callout:
        """Auto-text regeneration (never changes ``kind``)."""
        if not co.text_auto:
            return co
        resolved = [self._resolve(a) for a in co.arrows]
        text = autotext(co, resolved, show_inch=self.aset.show_inch, eps=EPS_COINCIDE)
        return replace(co, text=text)

    def _begin_edit(self) -> None:
        """Push-before-mutate for one discrete edit."""
        self.end_bursts()
        self.history.push()

    def _commit(self) -> None:
        self.refresh_hints()
        self.ports.persist()
        self.ports.repaint()

    # ------------------------------------------------------- hints / layout
    def refresh_hints(self) -> None:
        """Keep each arrow's display-only ``hint`` at its last resolved tip so
        an orphan can be drawn where it used to point. Not an edit: no push."""
        h = self.text_h()
        wf = self.ports.width_fn
        for i, co in enumerate(self.aset.callouts):
            box = note_box(co, h, wf)
            centre = Pt((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
            arrows = []
            for a in co.arrows:
                rt = self._resolve(a)
                if rt.ok and rt.geom is not None:
                    a = replace(a, hint=anchor_point(rt, a.anchor, centre))
                arrows.append(a)
            self.aset.callouts[i] = replace(co, arrows=tuple(arrows))

    def layout(self) -> list[CalloutView]:
        h = self.text_h()
        wf = self.ports.width_fn
        out: list[CalloutView] = []
        labels = callout_labels(self.aset.callouts)
        for n, co in enumerate(self.aset.callouts):
            letters = is_letters(co)
            box = note_box(co, h, wf)
            centre = Pt((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
            views: list[ArrowView] = []
            reg_fills: tuple[RegionFill, ...] = ()
            seed_views: list[SeedView] = []
            if co.kind == "region":
                ok_seeds: list[Pt] = []
                for idx_s, s_pt in enumerate(co.seeds):
                    rf = compute_region(self._prims, s_pt, self.aset.region_gap)
                    if rf.ok:
                        ok_seeds.append(s_pt)
                    seed_views.append(
                        SeedView(
                            idx_s,
                            s_pt,
                            rf,
                            region_label_point(s_pt, rf),
                            not rf.ok,
                            selected=(co.cid == self.selected_cid and idx_s == self.selected_arrow),
                        )
                    )
                if ok_seeds:
                    reg_fills = region_union(self._prims, ok_seeds, self.aset.region_gap)
            else:
                for i, a in enumerate(co.arrows):
                    rt = self._resolve(a)
                    if rt.ok and rt.geom is not None:
                        tip: Pt | None = anchor_point(rt, a.anchor, centre)
                    else:
                        tip = a.hint
                    start = box_edge_point(box, tip) if tip is not None and not letters else None
                    spot = letter_spot(rt, a, centre, h) if letters else None
                    views.append(ArrowView(
                        i, rt, tip, start, not rt.ok,
                        selected=(co.cid == self.selected_cid and i == self.selected_arrow),
                        letter=spot))
            out.append(CalloutView(
                co, n + 1, box, tuple(views), co.cid == self.selected_cid,
                labels[n], letters, reg_fills, tuple(seed_views),
            ))
        return out

    def orphan_count(self) -> int:
        arrow_orphans = sum(
            1 for co in self.aset.callouts for a in co.arrows if not self._resolve(a).ok
        )
        region_orphans = sum(
            1
            for co in self.aset.callouts
            if co.kind == "region"
            for s in co.seeds
            if not compute_region(self._prims, s, self.aset.region_gap).ok
        )
        return arrow_orphans + region_orphans

    # ----------------------------------------------------------- mode edges
    def enter(self) -> None:
        self.mode = AnnotateMode.ON
        self.armed = None
        self._drag = None
        self.selected_cid = None
        self.selected_arrow = None
        self.ports.status(msg.ANNOT_STATUS_ENTER)

    def exit(self) -> None:
        """Mode exit: flush any edit burst first (sidecar written at burst end)."""
        self.end_bursts()
        self.mode = AnnotateMode.OFF
        self.armed = None
        self._drag = None
        self.selected_cid = None
        self.selected_arrow = None
        self.ports.selection_changed()
        self.ports.repaint()

    def load_set(self, aset: AnnotationSet) -> None:
        """Swap in another document's set (open / close / clear session)."""
        self._text_burst = False
        self._scale_burst = False
        self._gap_burst = False
        self.aset = aset
        self.history = AnnotationHistory(aset)
        self.armed = None
        self._drag = None
        self.selected_cid = None
        self.selected_arrow = None
        self.ports.selection_changed()

    def end_bursts(self) -> None:
        """End a text-edit / slider burst; write the sidecar once."""
        if self._text_burst or self._scale_burst or self._gap_burst:
            gap_was = self._gap_burst
            self._text_burst = False
            self._scale_burst = False
            self._gap_burst = False
            if gap_was:
                self.ports.repaint()
                self.ports.selection_changed()
            self.ports.persist()

    # --------------------------------------------------------------- Esc
    def esc(self, text_focused: bool = False) -> str:
        """Two-level Esc. Level 1 (returns "level1"): disarm, clear the
        selection, flush a text burst, (the shell drops focus from the Text).
        Level 2 (returns "exit"): leave the mode."""
        if (self.armed is not None or self.selected_cid is not None
                or self._text_burst or self._scale_burst or self._gap_burst or text_focused):
            self.end_bursts()
            self.armed = None
            self._drag = None
            self._clear_selection()
            return "level1"
        self.exit()
        return "exit"

    def right_click(self) -> None:
        """Disarm / clear selection. Never exits the mode."""
        self.end_bursts()
        self.armed = None
        self._drag = None
        self._clear_selection()

    def _clear_selection(self) -> None:
        self.selected_cid = None
        self.selected_arrow = None
        self.ports.selection_changed()
        self.ports.repaint()

    def disarm(self) -> None:
        if self.armed is not None:
            self.armed = None
            self.ports.repaint()

    # ------------------------------------------------------------ selection
    def select(self, cid: str | None, arrow_index: int | None = None) -> None:
        self.end_bursts()
        if cid is not None and self._index(cid) is None:
            cid, arrow_index = None, None
        self.selected_cid = cid
        self.selected_arrow = arrow_index if cid is not None else None
        self.ports.selection_changed()
        self.ports.repaint()

    # ----------------------------------------------------- enable predicates
    @property
    def can_add_arrow(self) -> bool:
        co = self.selected()
        return self.on and co is not None and co.kind != "region"

    def _first_circle_arrow(self, co: Callout) -> Arrow | None:
        for a in co.arrows:
            if a.target_kind == "circle" and self._resolve(a).ok:
                return a
        return None

    @property
    def can_add_all(self) -> bool:
        co = self.selected()
        return self.on and co is not None and self._first_circle_arrow(co) is not None

    @property
    def can_reset_arrow(self) -> bool:
        co = self.selected()
        if not self.on or co is None or self.selected_arrow is None:
            return False
        if not (0 <= self.selected_arrow < len(co.arrows)):
            return False
        if is_letters(co):
            return False  # no pins in letters mode (ADR-040)
        return co.arrows[self.selected_arrow].anchor is not None

    @property
    def can_delete(self) -> bool:
        return self.on and self.selected() is not None

    @property
    def can_undo(self) -> bool:
        return self.history.can_undo

    @property
    def can_redo(self) -> bool:
        return self.history.can_redo

    # -------------------------------------------------------------- arming
    def arm_note(self) -> bool:
        if not self.on:
            return False
        self.armed = "note"
        self.ports.status(msg.ANNOT_STATUS_ARM_NOTE)
        self.ports.repaint()
        return True

    def arm_arrow(self) -> bool:
        if not self.on:
            return False
        if self.selected() is None:
            self.ports.status(msg.ANNOT_NEED_SELECTION)
            return False
        self.armed = "arrow"
        self.ports.status(msg.ANNOT_STATUS_ARM_ARROW)
        self.ports.repaint()
        return True

    def arm_pocket(self) -> bool:
        """Sticky Pocket tool toggle: stays armed until Esc / right-click / click again."""
        if not self.on:
            return False
        if self.armed == "pocket":
            self.armed = None
            self.ports.status(msg.ANNOT_STATUS_ENTER)
            self.ports.repaint()
            return False
        self.armed = "pocket"
        self.ports.status(msg.ANNOT_STATUS_ARM_POCKET)
        self.ports.repaint()
        return True

    # ------------------------------------------------------- pointer events
    def press(self, p: Pt, shift: bool = False) -> bool:
        """B1 press. Returns True when the FSM claims it as a drag candidate
        (note / handle) or a selection hit (leader); False = the shell treats
        it as an empty-canvas press (pan, or a click on release)."""
        if not self.on:
            return False
        self._drag = None
        if shift or self.armed is not None:
            return False  # Shift+click and armed clicks bypass hit_test
        hit = hit_test(
            self.aset, self._prims, p, self.ports.eps_hit(), self.text_h(),
            self.ports.width_fn, selected_cid=self.selected_cid)
        if hit is None:
            return False
        if hit.kind == "handle":
            self.select(hit.cid, hit.arrow_index)
            hco = self.selected()
            if hco is not None and is_letters(hco):
                return True  # a letter selects its target; it never slides (ADR-040)
            self._drag = _Drag("handle", hit.cid, hit.arrow_index)
            return True
        if hit.kind == "note":
            co = self.aset.callouts[self._index(hit.cid)]
            self.select(hit.cid)
            self._drag = _Drag("note", hit.cid, None,
                               grab=(p.x - co.note_pos.x, p.y - co.note_pos.y))
            return True
        self.select(hit.cid, hit.arrow_index)  # leader: select only
        return True

    def edit_note_at(self, p: Pt) -> bool:
        """Double-click: if ``p`` is on a note body, select that callout and put
        the caret in the panel text widget. Returns True when it did (the shell
        then swallows the click); any other hit/miss is left to the normal path."""
        if not self.on or self.armed is not None:
            return False
        hit = hit_test(
            self.aset, self._prims, p, self.ports.eps_hit(), self.text_h(),
            self.ports.width_fn, selected_cid=self.selected_cid)
        if hit is None or hit.kind != "note":
            return False
        self._drag = None
        self.select(hit.cid)
        self.ports.focus_note_text()
        return True

    def drag(self, p: Pt) -> None:
        """B1 motion past the shell's 5 px threshold. One push per gesture."""
        d = self._drag
        if d is None or not self.on:
            return
        i = self._index(d.cid)
        if i is None:
            self._drag = None
            return
        co = self.aset.callouts[i]
        if d.kind == "handle":
            if is_letters(co):
                return
            if d.arrow_index is None or d.arrow_index >= len(co.arrows):
                return
            arrow = co.arrows[d.arrow_index]
            rt = self._resolve(arrow)
            if not rt.ok:
                return  # orphan handles select/delete, they do not slide
            if not d.pushed:
                self._begin_edit()
                d.pushed = True
            pin = anchor_param_from_point(rt, p)
            arrows = list(co.arrows)
            arrows[d.arrow_index] = replace(arrow, anchor=pin)
            self.aset.callouts[i] = replace(co, arrows=tuple(arrows))
        else:
            if not d.pushed:
                self._begin_edit()
                d.pushed = True
            self.aset.callouts[i] = replace(
                co, note_pos=Pt(p.x - d.grab[0], p.y - d.grab[1]))
        self.ports.repaint()

    def release(self, p: Pt) -> None:
        """B1 release of a claimed press. Press without drag = select only."""
        d = self._drag
        self._drag = None
        if d is None or not d.pushed:
            return
        if d.kind == "handle" and d.arrow_index is not None:
            self._maybe_retarget(d, p)
        self._commit()

    def _maybe_retarget(self, d: _Drag, p: Pt) -> None:
        i = self._index(d.cid)
        if i is None or d.arrow_index is None:
            return
        co = self.aset.callouts[i]
        if d.arrow_index >= len(co.arrows):
            return
        cur = co.arrows[d.arrow_index]
        hit = target_at(self._prims, p, self.ports.eps_pick(),
                        exclude_eids=self.ports.exclude_eids())
        if hit is None:
            return
        rt_new = self._resolve(hit)
        if not rt_new.ok or same_target(self._resolve(cur), rt_new):
            return
        pin = anchor_param_from_point(rt_new, p)
        arrows = list(co.arrows)
        arrows[d.arrow_index] = Arrow(hit.target_eid, hit.target_kind, pin, None)
        new = replace(co, arrows=tuple(arrows))
        if _KIND_OF_TARGET[hit.target_kind] != co.kind:
            new = replace(new, text_auto=False)
        self.aset.callouts[i] = self._regen(new)

    def click(self, p: Pt, shift: bool = False) -> None:
        """A click (press+release without movement) on empty canvas / feature."""
        if not self.on:
            return
        if self.armed == "note":
            self._add_free_note(p)
            self.armed = None
            return
        if self.armed == "pocket":
            if shift and self.selected() is not None and self.selected().kind == "region":
                self.add_seed(p)
            else:
                self.add_region(p)
            return
        arrow = target_at(self._prims, p, self.ports.eps_pick(),
                          exclude_eids=self.ports.exclude_eids())
        if self.armed == "arrow":
            if arrow is None:
                self.ports.status(msg.ANNOT_NO_TARGET)
                return  # stay armed
            if self.add_arrow(arrow):
                self.armed = None
            return
        if shift:
            if arrow is None:
                return
            if self.selected() is not None:
                self.add_arrow(arrow)
            else:
                self.add_callout(arrow)
            return
        if arrow is None:
            self.select(None)
            return
        self.add_callout(arrow)

    # ------------------------------------------------------------- add ops
    def add_callout(self, arrow: Arrow) -> Callout | None:
        """Click a feature -> new callout with one arrow, auto-text,
        ``default_note_pos``, next unused colour, selected. One push."""
        rt = self._resolve(arrow)
        if not rt.ok:
            return None
        self._begin_edit()
        bbox = geometry_bbox(self._prims)
        h = text_height(bbox, self.aset.text_scale)
        kind = _KIND_OF_TARGET[arrow.target_kind]
        cid = f"c{self.aset.next_seq}"
        co = Callout(cid, kind, "", True, Pt(0.0, 0.0), self._next_color(), (arrow,))
        co = replace(co, text=autotext(co, [rt], show_inch=self.aset.show_inch,
                                       eps=EPS_COINCIDE))
        box = note_box(co, h, self.ports.width_fn)
        pos = default_note_pos(rt, bbox, h, box[2] - box[0])
        co = replace(co, note_pos=pos)
        self.aset.callouts.append(co)
        self.aset.next_seq += 1
        self.selected_cid, self.selected_arrow = cid, None
        self._commit()
        self.ports.selection_changed()
        self.ports.repaint()
        return co

    def _add_free_note(self, p: Pt) -> Callout:
        self._begin_edit()
        cid = f"c{self.aset.next_seq}"
        co = Callout(cid, "free", "", False, p, self._next_color(), ())
        self.aset.callouts.append(co)
        self.aset.next_seq += 1
        self.selected_cid, self.selected_arrow = cid, None
        self._commit()
        self.ports.selection_changed()
        self.ports.repaint()
        self.ports.focus_note_text()
        return co

    def add_arrow(self, arrow: Arrow) -> bool:
        """Add ``arrow`` to the SELECTED callout (Shift+click / armed arrow).
        A different target kind sets ``text_auto`` False (text kept)."""
        co = self.selected()
        if co is None:
            self.ports.status(msg.ANNOT_NEED_SELECTION)
            return False
        rt = self._resolve(arrow)
        if not rt.ok:
            return False
        if any(a.target_eid == arrow.target_eid for a in co.arrows):
            self.ports.status(msg.ANNOT_ARROW_EXISTS)
            return False
        self._begin_edit()
        new = replace(co, arrows=co.arrows + (arrow,))
        if _KIND_OF_TARGET[arrow.target_kind] != co.kind:
            new = replace(new, text_auto=False)
        self.aset.callouts[self._index(co.cid)] = self._regen(new)
        self.selected_arrow = None
        self._commit()
        self.ports.selection_changed()
        return True

    def add_all_matches(self) -> int:
        """Add arrows for every same-diameter circle not already targeted, from
        the callout's first RESOLVED circle arrow. One push. Orphan ref -> 0."""
        co = self.selected()
        if not self.on or co is None:
            return 0
        ref = self._first_circle_arrow(co)
        if ref is None:
            return 0
        ids = matching_circle_eids(self._prims, ref.target_eid, eps=EPS_COINCIDE,
                                   exclude_eids=self.ports.exclude_eids())
        have = {a.target_eid for a in co.arrows}
        fresh = [e for e in ids if e not in have]
        if not fresh:
            self.ports.status(msg.ANNOT_ADD_ALL_NONE)
            return 0
        self._begin_edit()
        new = replace(co, arrows=co.arrows + tuple(Arrow(e, "circle") for e in fresh))
        self.aset.callouts[self._index(co.cid)] = self._regen(new)
        self._commit()
        self.ports.selection_changed()
        self.ports.status(msg.ANNOT_ADD_ALL_DONE.format(n=len(fresh)))
        return len(fresh)

    # ------------------------------------------------------- pocket regions
    @staticmethod
    def _region_fail_msg(reason: str) -> str:
        if reason == "blocked":
            return msg.ANNOT_REGION_BLOCKED
        if reason == "too-large":
            return msg.ANNOT_REGION_TOO_LARGE
        return msg.ANNOT_REGION_UNBOUNDED

    def add_region(self, p: Pt) -> Callout | None:
        """Click inside an area while Pocket is armed -> new region callout. One push."""
        fill = compute_region(self._prims, p, self.aset.region_gap)
        if not fill.ok:
            self.ports.status(self._region_fail_msg(fill.reason))
            return None
        self._begin_edit()
        bbox = geometry_bbox(self._prims)
        h = text_height(bbox, self.aset.text_scale)
        cid = f"c{self.aset.next_seq}"
        co = Callout(
            cid, "region", REGION_PRESETS[0], True, Pt(0.0, 0.0),
            self._next_color(), (), style="letters", seeds=(p,),
        )
        box = note_box(co, h, self.ports.width_fn)
        rt_seed = ResolvedTarget(True, "point", PointEnt(cid, p))
        pos = default_note_pos(rt_seed, bbox, h, box[2] - box[0])
        co = replace(co, note_pos=pos)
        self.aset.callouts.append(co)
        self.aset.next_seq += 1
        self.selected_cid, self.selected_arrow = cid, None
        self._commit()
        self.ports.selection_changed()
        self.ports.repaint()
        if fill.warnings:
            self.ports.status(fill.warnings[0])
        return co

    def add_seed(self, p: Pt) -> bool:
        """Shift+click while Pocket is armed -> add seed to selected region callout."""
        co = self.selected()
        if co is None or co.kind != "region":
            return False
        if len(co.seeds) >= MAX_SEEDS_PER_CALLOUT:
            self.ports.status(msg.ANNOT_REGION_MAX_SEEDS)
            return False
        fill = compute_region(self._prims, p, self.aset.region_gap)
        if not fill.ok:
            self.ports.status(self._region_fail_msg(fill.reason))
            return False
        existing = region_union(self._prims, co.seeds, self.aset.region_gap)
        if any(f.ok and f.rects == fill.rects for f in existing):
            self.ports.status(msg.ANNOT_REGION_COVERED)
            return False
        self._begin_edit()
        self._set(co.cid, seeds=co.seeds + (p,))
        self.selected_arrow = None
        self._commit()
        self.ports.selection_changed()
        if fill.warnings:
            self.ports.status(fill.warnings[0])
        return True

    # ------------------------------------------------------ delete / reset
    def delete_selected(self) -> bool:
        """Selected arrow/seed if a handle is selected, else the selected callout."""
        co = self.selected()
        if not self.on or co is None:
            return False
        idx = self.selected_arrow
        self._begin_edit()
        if co.kind == "region" and idx is not None and 0 <= idx < len(co.seeds):
            seeds = co.seeds[:idx] + co.seeds[idx + 1:]
            self._set(co.cid, seeds=seeds)
            self.selected_arrow = None
        elif idx is not None and 0 <= idx < len(co.arrows):
            arrows = co.arrows[:idx] + co.arrows[idx + 1:]
            # autotext keeps the text while no RESOLVED target remains
            self.aset.callouts[self._index(co.cid)] = self._regen(
                replace(co, arrows=arrows))
            self.selected_arrow = None
        else:
            del self.aset.callouts[self._index(co.cid)]
            self.selected_cid, self.selected_arrow = None, None
        self._commit()
        self.ports.selection_changed()
        return True

    def reset_arrow(self) -> bool:
        """Clear the pin on the selected arrow (anchor -> auto)."""
        co = self.selected()
        if not self.can_reset_arrow or co is None:
            return False
        idx = self.selected_arrow
        assert idx is not None
        self._begin_edit()
        arrows = list(co.arrows)
        arrows[idx] = replace(arrows[idx], anchor=None)
        self.aset.callouts[self._index(co.cid)] = replace(co, arrows=tuple(arrows))
        self._commit()
        return True

    # ------------------------------------------------- letters mode (ADR-040)
    @property
    def can_set_style(self) -> bool:
        co = self.selected()
        return self.on and co is not None and co.kind != "region"

    @property
    def can_set_tag(self) -> bool:
        co = self.selected()
        return self.on and co is not None and is_letters(co)

    @property
    def can_letters_all(self) -> bool:
        return self.on and any(not is_letters(c) for c in self.aset.callouts)

    def set_style(self, style: str) -> bool:
        """Show the SELECTED callout as arrows or letters. One push. Text,
        ``text_auto``, ``kind`` and every arrow anchor are untouched."""
        co = self.selected()
        if (not self.on or co is None or co.kind == "region"
                or style not in CALLOUT_STYLES or co.style == style):
            return False
        self._begin_edit()
        self._set(co.cid, style=style)
        self._commit()
        self.ports.selection_changed()
        return True

    def set_tag(self, tag: str | None, cid: str | None = None) -> bool:
        """Custom letters label ("" / None = auto). Letters-mode callouts only.
        One push; ``cid`` lets the panel commit for the callout the entry was
        loaded for (focus-out can arrive after the selection moved)."""
        i = self._index(cid if cid is not None else self.selected_cid)
        if not self.on or i is None:
            return False
        co = self.aset.callouts[i]
        if not is_letters(co):
            return False
        new = None if tag is None or tag == "" else tag
        if new is not None and not valid_tag(new):
            self.ports.status(msg.ANNOT_TAG_INVALID)
            return False
        if new == co.tag:
            return False
        self._begin_edit()
        self._set(co.cid, tag=new)
        self._commit()
        self.ports.selection_changed()
        return True

    def letters_for_all(self) -> int:
        """Convert every arrow-mode callout to letters (one push). Never changes
        text / ``text_auto`` / ``kind``. Returns how many were converted."""
        if not self.on:
            return 0
        todo = [c.cid for c in self.aset.callouts if not is_letters(c)]
        if not todo:
            self.ports.status(msg.ANNOT_LETTERS_ALL_NONE)
            return 0
        self._begin_edit()
        for cid in todo:
            self._set(cid, style="letters")
        self._commit()
        self.ports.selection_changed()
        self.ports.status(msg.ANNOT_LETTERS_ALL_DONE.format(n=len(todo)))
        return len(todo)

    # ------------------------------------------------------- panel edits
    def edit_text(self, text: str) -> None:
        """Live note text from the panel Text widget. The first change of a
        burst pushes ONE snapshot and clears ``text_auto``; the sidecar waits
        for the burst end (FocusOut / selection change / mode exit / export /
        Esc level 1)."""
        co = self.selected()
        if co is None:
            return
        if not self._text_burst:
            if text == co.text:
                return
            if self._scale_burst or self._gap_burst:
                self.end_bursts()
            self.history.push()
            self._text_burst = True
        self.aset.callouts[self._index(co.cid)] = replace(co, text=text, text_auto=False)
        self.ports.repaint()

    def insert_symbol(self, glyph: str) -> bool:
        """Insert at the panel Text caret; joins the current burst and clears
        ``text_auto``. Disabled (False) with no selected callout."""
        if self.selected() is None:
            return False
        new = self.ports.insert_at_caret(glyph)
        if new is None:
            return False
        self.edit_text(new)
        return True

    def set_color(self, idx: int) -> bool:
        co = self.selected()
        if co is None or not (0 <= idx < PALETTE_SIZE) or co.color_idx == idx:
            return False
        self._begin_edit()
        self._set(co.cid, color_idx=idx)
        self._commit()
        self.ports.selection_changed()
        return True

    def set_preset(self, text: str) -> bool:
        """Line/region callout preset (dropdown). Keeps ``text_auto``."""
        co = self.selected()
        if co is None or co.kind not in ("line", "region"):
            return False
        self._begin_edit()
        self._set(co.cid, text=text)
        self._commit()
        self.ports.selection_changed()
        return True

    def set_text_scale(self, value: float) -> None:
        """Slider: live; one push per drag burst; sidecar at ``end_bursts``."""
        v = min(TEXT_SCALE_MAX, max(TEXT_SCALE_MIN, float(value)))
        if abs(v - self.aset.text_scale) < _SCALE_STEP_EPS:
            return
        if not self._scale_burst:
            if self._text_burst or self._gap_burst:
                self.end_bursts()
            self.history.push()
            self._scale_burst = True
        self.aset.text_scale = v
        self.ports.repaint()

    def set_region_gap(self, value: float, *, repaint: bool = True) -> None:
        """Pocket gap slider: one push per drag burst; recompute & persist at ``end_bursts``."""
        v = min(REGION_GAP_MAX, max(REGION_GAP_MIN, float(value)))
        if abs(v - self.aset.region_gap) < _SCALE_STEP_EPS:
            return
        if not self._gap_burst:
            if self._text_burst or self._scale_burst:
                self.end_bursts()
            self.history.push()
            self._gap_burst = True
        self.aset.region_gap = v
        if repaint:
            self.ports.repaint()

    def set_show_inch(self, flag: bool) -> None:
        """Toggle the inch alternate; regenerates every ``text_auto`` callout
        (one push)."""
        flag = bool(flag)
        if flag == self.aset.show_inch:
            return
        self._begin_edit()
        self.aset.show_inch = flag
        for i, co in enumerate(self.aset.callouts):
            if co.text_auto and co.kind != "region":
                self.aset.callouts[i] = self._regen(co)
            else:
                # hand-edited note (and region notes): marked-number alternates only
                self.aset.callouts[i] = replace(co, text=apply_inch_alts(co.text, flag))
        self._commit()
        self.ports.selection_changed()

    def set_show_annotations(self, flag: bool) -> None:
        self.show_annotations = bool(flag)
        self.ports.repaint()

    # ------------------------------------------------------------- history
    def undo(self) -> bool:
        return self._history_step(self.history.undo)

    def redo(self) -> bool:
        return self._history_step(self.history.redo)

    def _history_step(self, step: Callable[[], bool]) -> bool:
        self.end_bursts()
        ok = step()
        if not ok:
            return False
        if self._index(self.selected_cid) is None:
            self.selected_cid, self.selected_arrow = None, None
        else:
            co = self.selected()
            limit = len(co.seeds) if (co is not None and co.kind == "region") else (
                len(co.arrows) if co is not None else 0
            )
            if (self.selected_arrow is not None and co is not None
                    and self.selected_arrow >= limit):
                self.selected_arrow = None
        self._commit()
        self.ports.selection_changed()
        return True
