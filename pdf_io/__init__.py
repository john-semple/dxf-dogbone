"""PDF output (reportlab) — ADR-037e/038f/039f/039k.

``pdf_io`` is the ONLY package that imports reportlab. It may import
reportlab, geometry, model, annotate and ``dxf_io.export``; never tkinter,
never ezdxf directly. Import it lazily from UI handlers so a missing
reportlab does not stop the app from starting.
"""
