"""A1 gate 6 — AnnotationHistory: undo/redo, push clears redo, deep-copy isolation."""
from annotate.model import AnnotationHistory, AnnotationSet, Arrow, Callout
from geometry.entities import Pt


def _co(cid="c1", text="R3"):
    return Callout(cid, "arc", text, True, Pt(1.0, 2.0), 0, (Arrow("a1", "arc"),))


def test_annotate_history_undo_redo_roundtrip():
    s = AnnotationSet()
    h = AnnotationHistory(s)
    assert not h.can_undo and not h.can_redo
    assert h.undo() is False and h.redo() is False

    h.push()
    s.callouts.append(_co("c1"))
    s.next_seq = 2
    h.push()
    s.callouts.append(_co("c2"))
    s.next_seq = 3
    assert h.can_undo and not h.can_redo

    assert h.undo() is True
    assert [c.cid for c in s.callouts] == ["c1"] and s.next_seq == 2
    assert h.can_redo
    assert h.undo() is True
    assert s.callouts == [] and s.next_seq == 1
    assert h.undo() is False

    assert h.redo() is True
    assert [c.cid for c in s.callouts] == ["c1"]
    assert h.redo() is True
    assert [c.cid for c in s.callouts] == ["c1", "c2"] and s.next_seq == 3
    assert h.redo() is False


def test_annotate_history_push_clears_redo():
    s = AnnotationSet()
    h = AnnotationHistory(s)
    h.push()
    s.callouts.append(_co("c1"))
    h.undo()
    assert h.can_redo
    h.push()
    s.callouts.append(_co("c9"))
    assert not h.can_redo
    assert h.redo() is False


def test_annotate_history_restores_in_place_and_all_fields():
    s = AnnotationSet()
    ref = s  # caller's reference must stay valid
    h = AnnotationHistory(s)
    h.push()
    s.text_scale = 2.5
    s.show_inch = True
    s.callouts.append(_co())
    h.undo()
    assert ref is s
    assert s.text_scale == 1.0 and s.show_inch is False and s.callouts == []
    h.redo()
    assert s.text_scale == 2.5 and s.show_inch is True and len(s.callouts) == 1


def test_annotate_history_deep_copy_isolation():
    s = AnnotationSet(callouts=[_co("c1", "one")])
    h = AnnotationHistory(s)
    h.push()
    # mutate the live list AFTER the push: the snapshot must not change
    s.callouts.append(_co("c2"))
    s.callouts[0] = _co("c1", "edited")
    h.undo()
    assert [c.text for c in s.callouts] == ["one"]
    # mutating the restored live set must not corrupt the stored redo snapshot
    s.callouts.append(_co("zz"))
    assert h.redo() is True
    assert [c.cid for c in s.callouts] == ["c1", "c2"]
    assert [c.text for c in s.callouts] == ["edited", "R3"]
