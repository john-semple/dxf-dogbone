"""AGENTS.md hard invariant 1: geometry/, rules/, model/ import neither
tkinter nor ezdxf. Enforced via AST (no false positives from docstrings)."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BANNED = {"ezdxf", "tkinter", "numpy", "reportlab"}


def _imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                found.add(node.module.split(".")[0])
    return found


def test_architecture_geometry_rules_model_are_pure():
    offenders = []
    for pkg in ("geometry", "rules", "model"):
        for py in sorted((ROOT / pkg).glob("*.py")):
            bad = _imports_of(py) & BANNED
            if bad:
                offenders.append(f"{py.relative_to(ROOT)}: {sorted(bad)}")
    assert not offenders, f"banned imports found: {offenders}"


def test_architecture_scaffold_modules_import_clean():
    import geometry.entities  # noqa: F401
    import geometry.tolerances  # noqa: F401
    import model.state  # noqa: F401
    import rules.filters  # noqa: F401

def _pkg_files(pkg: str):
    files = sorted((ROOT / pkg).glob("*.py"))
    assert files, f"{pkg}/ has no modules"
    return files


STDLIB = set(__import__("sys").stdlib_module_names)


def test_architecture_annotate_is_pure_and_imports_only_geometry():
    allowed_local = {"annotate", "geometry"}
    offenders = []
    for py in _pkg_files("annotate"):
        found = _imports_of(py)
        bad = found & BANNED
        if bad:
            offenders.append(f"{py.relative_to(ROOT)}: banned {sorted(bad)}")
        extra = {m for m in found if m not in STDLIB and m not in allowed_local}
        if extra:
            offenders.append(f"{py.relative_to(ROOT)}: non-geometry imports {sorted(extra)}")
    assert not offenders, offenders


def test_architecture_reportlab_only_in_pdf_io():
    offenders = []
    for pkg in ("geometry", "rules", "model", "dxf_io", "annotate", "ui", "tools"):
        for py in sorted((ROOT / pkg).glob("*.py")):
            if "reportlab" in _imports_of(py):
                offenders.append(str(py.relative_to(ROOT)))
    app = ROOT / "app.py"
    if app.exists() and "reportlab" in _imports_of(app):
        offenders.append("app.py")
    assert not offenders, f"reportlab imported outside pdf_io/: {offenders}"

def test_architecture_pdf_io_imports_neither_tkinter_nor_ezdxf_directly():
    offenders = []
    for py in _pkg_files("pdf_io"):
        bad = _imports_of(py) & {"tkinter", "ezdxf", "numpy"}
        if bad:
            offenders.append(f"{py.relative_to(ROOT)}: {sorted(bad)}")
    assert not offenders, offenders
    # the allowed edges exist: pdf_io may use reportlab, geometry, model, annotate, dxf_io.export
    seen = set().union(*(_imports_of(py) for py in _pkg_files("pdf_io")))
    assert "reportlab" in seen


def test_architecture_dxf_io_never_imports_annotate_or_pdf_io():
    offenders = []
    for py in _pkg_files("dxf_io"):
        bad = _imports_of(py) & {"annotate", "pdf_io"}
        if bad:
            offenders.append(f"{py.relative_to(ROOT)}: {sorted(bad)}")
    assert not offenders, offenders


def test_architecture_pure_packages_do_not_import_annotate_or_pdf_io():
    offenders = []
    for pkg in ("geometry", "rules", "model"):
        for py in _pkg_files(pkg):
            bad = _imports_of(py) & {"annotate", "pdf_io", "reportlab"}
            if bad:
                offenders.append(f"{py.relative_to(ROOT)}: {sorted(bad)}")
    assert not offenders, offenders
