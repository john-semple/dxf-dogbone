"""User-facing strings for the corner workflow (M3 brief: ui/messages.py).

Single home for every string the workflow shows (status line, prompts,
toasts, deletion summary). The summary format is pinned byte-exact by the
brief: "Deleting: N LINE, N ARC — Trimming: N — Flagged: N CIRCLE, N MTEXT"
(N=0 terms included verbatim per the format string, separators are the
em dash U+2014 with single spaces).

Refusal strings are NOT defined here — they come verbatim from the engine's
``CornerResult.refusals`` / ``Refusal.reason`` (brief item 5: no UI
reinterpretation). This module only carries the boilerplate around them.
"""
from __future__ import annotations

DASH = " — "


# -- status line / prompts (state entry texts) -------------------------------
STATUS_IDLE = "Click two edges to place a dogbone corner."
STATUS_PICK_EDGE1 = (
    "Click edge 1 (the click promotes to the full collinear run). "
    "Press Esc to cancel."
)
STATUS_PICK_EDGE2 = "Click edge 2. Press Esc to cancel."
STATUS_GHOSTS = (
    "Click a ghost preview to choose the dogbone side. Press Esc to cancel."
)
STATUS_PREVIEW = "Review the deletion preview, then Confirm or press Esc to restart."
STATUS_PREVIEW_WIDENED = (
    "Entry widened to bit diameter (mouth was too tight). "
    "Review the deletion preview, then Confirm or press Esc to restart."
)

# -- flash / restart ---------------------------------------------------------
PROMOTED_FLASH = "Edge promoted: {eid}"
SAME_EDGE_INLINE = "That is the same edge — pick a DIFFERENT second edge."
RESTARTED = "Pick restarted."

# -- toasts ------------------------------------------------------------------
TOAST_REFUSED = "Corner refused: {reason}"
TOAST_APPLIED = "Corner applied."
TOAST_PENDING_FLAG = ("Flagged entity awaiting decision — "
                      "use the flag buttons before confirming ({reasons}).")

# -- apply all / undo / revert (M4) -------------------------------------------
ENQUEUED_TOAST = "Corner queued ({n} pending) — Apply All to apply."
STATUS_PENDING_COUNT = "Pending: {n}"
STATUS_QUEUE_EMPTY = "No pending corners — click two edges to place one."
APPLY_ALL_TOAST = "Applied {n} corner{s}."
APPLY_ALL_NONE = "No pending corners to apply."
APPLY_ALL_SKIPPED = "Skipped {n} corner{s}: {reasons}"
UNDO_TOAST = "Undo — restored the previous state."
UNDO_APPLIED = "Undo — Apply All undone. Queued corners are back."
UNDO_QUEUED = "Undo — removed the last queued corner."
UNDO_EMPTY = "Nothing to undo."
REDO_TOAST = "Redo — restored the undone state."
REDO_EMPTY = "Nothing to redo."
REVERT_TOAST = "Reverted to the original DXF."
REVERT_CONFIRM = ("Revert to Original discards every applied dogbone and "
                  "flag decision. Continue?")
REVERT_TITLE = "Revert to Original"
BTN_APPLY_ALL = "Apply All"
BTN_UNDO = "Undo"
BTN_REDO = "Redo"
BTN_REVERT = "Revert to Original"
# Left-rail section titles (collapsible). Order in the shell is
# Dogbone, Folds, Tools (button column). Undo/Redo/Revert are pinned above.
SECTION_DOGBONE = "Dogbone"
SECTION_FOLDS = "Folds"
SECTION_TRIM = "Trim"
SECTION_TOOLS = "Tools"
SECTION_MODE_ON = "on"
PANEL_TITLE = SECTION_DOGBONE
LABEL_DIAMETER = "Tool diameter:"
UNIT_MM = "mm"
UNIT_IN = "inch"
DIA_READOUT = "Dia {dia:.4f} {unit} → R {r:.4f} mm"
MM_PER_IN = 25.4

# -- buttons -----------------------------------------------------------------
BTN_CONFIRM = "Confirm"
BTN_CANCEL = "Cancel"

# -- flag prompt (first-occurrence yes/no, ADR-009 sticky) -------------------
# The brief's flow says "yes/no"; CAM part-owners think in keep/delete, so
# the buttons carry both words.
FLAG_PROMPT_TITLE = "Flagged entity near the corner"
FLAG_PROMPT_TEXT = (
    "{kind} {eid} ({reason}) — delete it?\n"
    "Your choice is remembered for this session."
)
FLAG_PROMPT_YES = "Delete — yes"
FLAG_PROMPT_NO = "Keep — no"

# Flag card (fixed dock on the canvas). One line above Delete and Keep.
# Buttons stay in fixed rectangles so a second click hits the same control.
CHORD_CARD_BODY = "This {kind} crosses the relief."
CHORD_CARD_DELETE = "Delete"
CHORD_CARD_KEEP = "Keep"
CHORD_CARD_KIND = {
    "LINE": "line",
    "ARC": "arc",
    "CIRCLE": "circle",
    "POINT": "point",
    "MTEXT": "note",
}
FLAG_CARD_COUNT = "{n}/{m}"
FLAG_CARD_BODY = {
    "CHORD_CROSSER": CHORD_CARD_BODY,
    "CASCADE_DANGLING": "This {kind} is no longer attached to the part.",
    "CIRCLE_IN_WINDOW": "This circle intersects the relief.",
    "MTEXT_IN_WINDOW": "This note lies in the relief.",
    "ARC_ENDPOINT_IN": "This arc ends inside the relief.",
}

# -- fold designation (M5b) ---------------------------------------------------
FOLD_MODE_ENTER = ("Fold mode: click a line to designate / undesignate it. "
                   "Drag pans; right-drag box-selects; Esc exits.")
FOLD_BOX_HINT = "Right-drag to box-select"
FOLD_MODE_EXIT = "Exited fold mode."
FOLD_MODE_TOGGLE_ON = "Designate Folds"
FOLD_MODE_TOGGLE_OFF = "Save Selection"
FOLD_BADGE = "{n} of {m} straight lines designated"
FOLD_PATTERN_LABEL = "Bend import keywords"
FOLD_PATTERN_HINT = (
    "On import, straight lines on layers whose names contain these words "
    "are marked as bends."
)
FOLD_PATTERN_DEFAULTS = "bend, fold, centerline"
FOLD_LAYER_HEADING = "Layers with straight lines"
FOLD_LAYER_HINT = "Click a layer to set it as a fold layer."
FOLD_LAYER_ROW = "{name} ({count})"
FOLD_DESIGNATED_WARNING = "fold {eid} runs within {eps} mm of contour edge {other}"

# -- manual trim tool (ADR-025) ----------------------------------------------
TRIM_MODE_ENTER = ("Trim mode: click the LINE end you want to move — it snaps "
                   "to its closest intersection. Esc exits.")
TRIM_MODE_EXIT = "Exited trim mode."
TRIM_MODE_TOGGLE_ON = "Trim to Closest"
TRIM_MODE_TOGGLE_OFF = "Done"
TRIM_HINT = (
    "Click a line near the end you want to trim or extend. Ctrl+Z undoes."
)
TRIM_PICK_STATUS = "Click a line near the end you want to trim or extend."
TRIM_TOAST_REFUSED = "Trim refused: {reason}"
TRIM_PREVIEW_STATUS = "Review the trim preview, then Confirm or Esc to cancel."
TRIM_TOAST_APPLIED = "Trim applied."
TRIM_DELETE_APPLIED = "Stray line deleted."
TRIM_PREVIEW_DELETE = "Stray line (no attachments) — the whole run will be deleted."
TRIM_PREVIEW_SPAN_DELETE = (
    "The collinear span up to the nearest intersection on each side will be deleted."
)
TRIM_SPAN_DELETE_APPLIED = "Collinear span deleted."
TRIM_PILL_CONFIRM = "Confirm trim"

# -- complete circle (ADR-033) -----------------------------------------------
COMPLETE_MODE_ENTER = ("Complete-circle mode: click an ARC to turn it into a "
                       "full CIRCLE. Esc exits.")
COMPLETE_MODE_EXIT = "Exited complete-circle mode."
COMPLETE_MODE_TOGGLE_ON = "Complete Circle"
COMPLETE_MODE_TOGGLE_OFF = "Done"
COMPLETE_HINT = "Click an arc, then Confirm. Dogbone reliefs are refused."
COMPLETE_PICK_STATUS = "Click an arc to complete into a circle."
COMPLETE_TOAST_REFUSED = "Complete refused: {reason}"
COMPLETE_PREVIEW_STATUS = "Review the circle preview, then Confirm or Esc."
COMPLETE_TOAST_APPLIED = "Circle completed."
COMPLETE_PILL_CONFIRM = "Confirm circle"

# -- extend line (ADR-035: subject end, then target LINE/ARC) ---------------
EXTEND_MODE_ENTER = ("Extend mode: click near a LINE end, then click the "
                     "LINE or ARC to meet. Esc exits.")
EXTEND_MODE_EXIT = "Exited extend mode."
EXTEND_MODE_TOGGLE_ON = "Extend Line"
EXTEND_MODE_TOGGLE_OFF = "Done"
EXTEND_HINT = (
    "Click the line end to grow, then the line or arc it should reach. "
    "Ctrl+Z undoes."
)
EXTEND_PICK_STATUS = "Click near the line end you want to extend."
EXTEND_PICK_TARGET = "Click the LINE or ARC to extend to."
EXTEND_TOAST_REFUSED = "Extend refused: {reason}"
EXTEND_PREVIEW_STATUS = "Review the extend preview, then Confirm or Esc."
EXTEND_TOAST_APPLIED = "Line extended."
EXTEND_PILL_CONFIRM = "Confirm extend"

# -- connect lines (ADR-033; engine kept, UI superseded by Extend) -----------
CONNECT_MODE_TOGGLE_ON = "Connect Lines"  # retained for older tests/logs

# -- radius / line–line fillet (ADR-036) ------------------------------------
RADIUS_MODE_ENTER = ("Radius mode: click two LINEs near the corner to fillet. "
                     "Uses the Dogbone tool diameter. Esc exits.")
RADIUS_MODE_EXIT = "Exited radius mode."
RADIUS_MODE_TOGGLE_ON = "Radius"
RADIUS_MODE_TOGGLE_OFF = "Done"
RADIUS_HINT = (
    "Click two lines near the corner, then Confirm. "
    "Radius = tool diameter ÷ 2. Ctrl+Z undoes."
)
RADIUS_PICK_STATUS = "Click the first line near the corner to fillet."
RADIUS_PICK_SECOND = "Click the second line near the same corner."
RADIUS_TOAST_REFUSED = "Radius refused: {reason}"
RADIUS_PREVIEW_STATUS = "Review the fillet preview, then Confirm or Esc."
RADIUS_TOAST_APPLIED = "Fillet applied."
RADIUS_PILL_CONFIRM = "Confirm radius"

# -- pocket closer (ADR-044) ------------------------------------------------
POCKET_CLOSER_MODE_ENTER = (
    "Pocket closer: click each wall near the end to close. "
    "Uses the Dogbone tool diameter. Esc exits."
)
POCKET_CLOSER_MODE_EXIT = "Exited pocket closer."
POCKET_CLOSER_MODE_TOGGLE_ON = "Pocket Closer"
POCKET_CLOSER_MODE_TOGGLE_OFF = "Done"
POCKET_CLOSER_HINT = (
    "Click each wall near the end to close, then Confirm. "
    "Adds bit-radius arcs + a connector. Opposite ends stay sharp. "
    "Ctrl+Z undoes."
)
POCKET_CLOSER_PICK_SECOND = "Click the second wall near the same end to close."
POCKET_CLOSER_TOAST_REFUSED = "Pocket closer refused: {reason}"
POCKET_CLOSER_PREVIEW_STATUS = (
    "Review the closer preview, then Confirm or Esc."
)
POCKET_CLOSER_TOAST_APPLIED = "Pocket closer applied."
POCKET_CLOSER_PILL_CONFIRM = "Confirm closer"

# -- export dialog (M6 + M6.5 watermark checkbox) ----------------------------
EXPORT_MENU = "Export DXF..."
EXPORT_TITLE = "Export DXF"
EXPORT_NEED_FILE = "Open a DXF before exporting."
EMPTY_CANVAS = "Add a DXF to get started"
EMPTY_OPEN = "Add a DXF"
CLOSE_DXF_TITLE = "Close current DXF?"
CLOSE_DXF_BODY = (
    "This clears the drawing from the session. The file on disk is not deleted."
)
EXPORT_FOLDER = "Folder"
EXPORT_BROWSE = "Browse..."
EXPORT_FILENAME = "File name"
EXPORT_WATERMARK = "Remove SolidWorks Educational watermark"
EXPORT_OK = "OK"
EXPORT_BACK = "Back"
EXPORT_EXISTS = "A file with that name already exists. Replace it?"
EXPORT_EXISTS_TITLE = "Replace file"
EXPORT_NO_NAME = "Enter a file name."
EXPORT_SAVED = "Exported {name}."
EXPORT_AUDIT_PENDING = "The health check runs when you press OK."


def _counts(pairs: list[tuple[str, int]]) -> str:
    return ", ".join(f"{n} {name}" for name, n in pairs)


def deletion_summary(
    del_lines: int,
    del_arcs: int,
    trim_count: int,
    flag_circles: int,
    flag_mtexts: int,
) -> str:
    """Exact brief format:
    ``Deleting: N LINE, N ARC — Trimming: N — Flagged: N CIRCLE, N MTEXT``.
    """
    return (
        f"Deleting: {del_lines} LINE, {del_arcs} ARC"
        f"{DASH}Trimming: {trim_count}"
        f"{DASH}Flagged: {flag_circles} CIRCLE, {flag_mtexts} MTEXT"
    )


def reasons_text(reasons: list[str]) -> str:
    """Bullet-less reason list appended to the summary line."""
    return " | ".join(reasons)

# -- machining annotations (ADR-037/038/039; ASCII only, pinned by tests) ----
SECTION_ANNOTATE = "Annotate"
ANNOT_MODE_TOGGLE_ON = "Annotate"
ANNOT_MODE_TOGGLE_OFF = "Done annotating"
ANNOT_HINT = (
    "Click a hole, arc or line to add a callout. Shift+click adds an arrow "
    "to the selected callout. Drag a note or an arrowhead to move it."
)
ANNOT_NOTE_LABEL = "Note text"
ANNOT_PRESET_LABEL = "Line preset"
ANNOT_COLOR_LABEL = "Colour"
ANNOT_SCALE_LABEL = "Text size"
ANNOT_SHOW = "Show annotations"
ANNOT_INCH = "Add inch alternates"
ANNOT_SUMMARY = "{n} callout(s)"
ANNOT_SUMMARY_ORPHANS = "{n} callout(s), {o} orphan"
# status line prompts
ANNOT_STATUS_ENTER = (
    "Annotate: click a hole, arc or line to add a callout. "
    "Shift+click adds an arrow. Esc clears; Esc again exits."
)
ANNOT_STATUS_EXIT = "Exited annotate mode."
ANNOT_STATUS_ARM_NOTE = "Click the drawing to place a free note. Esc or right-click cancels."
ANNOT_STATUS_ARM_ARROW = (
    "Click a hole, arc or line to add an arrow to the selected callout. "
    "Esc or right-click cancels."
)
ANNOT_NEED_SELECTION = "Select a callout first."
ANNOT_NO_TARGET = "Nothing to point at there. Click a hole, arc, line or point."
ANNOT_ARROW_EXISTS = "That feature already has an arrow in this callout."
ANNOT_ADD_ALL_NONE = "No more holes of that diameter to add."
ANNOT_ADD_ALL_DONE = "Added {n} arrow(s)."
ANNOT_ORPHANS = "{n} annotation arrow(s) point at geometry that no longer exists."
ANNOT_NEED_FILE = "Open a DXF before annotating."
# sidecar
ANNOT_SIDECAR_REFUSED = (
    "Annotation file not loaded ({reason}). It was not changed and "
    "annotations will not be saved for this drawing."
)
ANNOT_SIDECAR_WARN = "Annotation file: {warnings}"
ANNOT_SAVE_FAILED = "Could not save annotations ({reason}). Continuing in memory."
ANNOT_SAVE_BLOCKED = (
    "Annotations not saved: the existing annotation file could not be read."
)
# PDF (A2b wires the dialog; strings are pinned here)
PDF_MISSING = "PDF support (reportlab) is not installed. Run: pip install -r requirements.txt"
PDF_WRITTEN = "PDF written: {path}"
PDF_WRITTEN_WARNINGS = "PDF written: {path}  Warnings: {warnings}"

# toolbar (A2b; ASCII only, hover hints go to the status line)
ANNOT_TB_ADD_NOTE = "Add note"
ANNOT_TB_ADD_ARROW = "Add arrow"
ANNOT_TB_ADD_ALL = "Add all holes"
ANNOT_TB_RESET = "Reset arrow"
ANNOT_TB_DELETE = "Delete"
ANNOT_TB_UNDO = "Undo"
ANNOT_TB_REDO = "Redo"
ANNOT_TB_HINT_ADD_NOTE = (
    "Arm a free note: the next click on the drawing places it. Esc or right-click cancels."
)
ANNOT_TB_HINT_ADD_ARROW = (
    "Arm an arrow: the next click on a feature adds it to the selected callout "
    "(Shift+click does the same)."
)
ANNOT_TB_HINT_ADD_ALL = (
    "Add arrows to every hole with the same diameter as this callout's hole."
)
ANNOT_TB_HINT_RESET = "Clear the pin on the selected arrowhead (back to automatic placement)."
ANNOT_TB_HINT_DELETE = "Delete the selected arrow, or the selected callout (same as Del)."
ANNOT_TB_HINT_UNDO = "Undo the last annotation edit (annotations only; Ctrl+Z)."
ANNOT_TB_HINT_REDO = "Redo the last undone annotation edit (annotations only; Ctrl+Y)."
ANNOT_TB_HINT_SYMBOL = "Insert at the cursor in the note text: "
# PDF export (rail button + dialog)
PDF_EXPORT_BTN = "Export PDF..."
PDF_DIALOG_TITLE = "Export PDF"
PDF_PAGE = "Page"
PDF_TITLE_BLOCK = "Title block"
PDF_LEGEND = "Legend"
PDF_WATERMARK = "Remove SolidWorks Educational watermark"
PDF_NEED_FILE = "Open a DXF before exporting a PDF."
PDF_NO_NAME = "Enter a file name."
PDF_EXISTS = "A file with that name already exists. Replace it?"
PDF_EXISTS_TITLE = "Replace file"
PDF_NOT_WRITTEN = "PDF not written: {reason}"
PDF_FAILED = "PDF export failed ({reason})."
# --- Letters mode (ADR-040) ---
ANNOT_STYLE_LABEL = "Show as:"
ANNOT_STYLE_ARROWS = "Arrows"
ANNOT_STYLE_LETTERS = "Letters"
ANNOT_TAG_LABEL = "Tag:"
ANNOT_LETTERS_ALL = "Letters for all"
ANNOT_TAG_INVALID = "Tag must be 1-3 printable characters (WinAnsi)."
ANNOT_LETTERS_ALL_DONE = "Showing {n} callout(s) as letters."
ANNOT_LETTERS_ALL_NONE = "Every callout is already shown as letters."
# --- Pocket regions (ADR-041) ---
ANNOT_TB_POCKET = "Pocket"
ANNOT_TB_HINT_POCKET = (
    "Pocket mode (sticky): click inside a pocket to highlight it, "
    "Shift+click to add another. Esc or right-click cancels."
)
ANNOT_STATUS_ARM_POCKET = (
    "Pocket mode: click inside a pocket to highlight it. "
    "Shift+click adds to the selected region. Esc or right-click cancels."
)
ANNOT_GAP_LABEL = "Pocket gap (mm)"
ANNOT_GAP_READOUT = "{gap} mm"
ANNOT_REGION_HINT = (
    "Fill edges stop ~1 cell short of line centres "
    "(highlight only, not cut data)."
)
ANNOT_REGION_UNBOUNDED = "Area is not enclosed (outside part or gap wider than pocket gap)."
ANNOT_REGION_BLOCKED = "Clicked on a line -- click inside the pocket."
ANNOT_REGION_TOO_LARGE = "Region is too large to fill."
ANNOT_REGION_COVERED = "That area is already covered by this region callout."
ANNOT_REGION_MAX_SEEDS = "Maximum number of pocket seeds per callout reached."

