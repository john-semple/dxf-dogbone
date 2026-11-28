"""Pytest test-infrastructure guard for intermittent Windows Tk/Tcl init flakes.

On Windows (Python 3.14 + Tk 8.6), ``tkinter.Tk()`` can intermittently fail with
transient file-read errors on Tcl/Tk library scripts (e.g. ``init.tcl``,
``tk.tcl``, ``ttk/combobox.tcl``), causing UI tests with ``try/except TclError
-> pytest.skip`` to silently skip.

This conftest:
1. Pins ``TCL_LIBRARY`` / ``TK_LIBRARY`` when unset and present under
   ``sys.base_prefix/tcl/``.
2. Runs one early ``tkinter.Tk()`` probe at session startup with retries
   (up to 5 attempts, 0.5 s backoff) and records the outcome.
3. Wraps ``tkinter.Tk.__init__`` to retry transient ``TclError`` failures when
   Tk was confirmed available at startup.
4. Emits a clear terminal summary whenever the probe fails, retries occur, or
   any Tk-related test skip happens.
5. Honors ``TK_STRICT=1``: fails the pytest session instead of allowing Tk
   unavailability or Tk-related skips to pass silently.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

_MAX_TRIES = 5
_RETRY_SLEEP_S = 0.5

_tk_probe_ok: bool | None = None
_tk_probe_error: str | None = None
_tk_probe_attempts: int = 0
_tk_init_retries_recovered: int = 0
_tk_skips: list[tuple[str, str]] = []
_tk_wrapped: bool = False


def _is_tk_strict() -> bool:
    val = os.environ.get("TK_STRICT", "").strip().lower()
    return val in {"1", "true", "yes", "on"}


def _pin_tcl_tk_env() -> None:
    """Pin TCL_LIBRARY and TK_LIBRARY when unset and the standard dirs exist."""
    tcl_root = Path(sys.base_prefix) / "tcl"
    if not tcl_root.is_dir():
        return
    if not os.environ.get("TCL_LIBRARY"):
        tcl_dir = tcl_root / "tcl8.6"
        if (tcl_dir / "init.tcl").is_file():
            os.environ["TCL_LIBRARY"] = str(tcl_dir)
    if not os.environ.get("TK_LIBRARY"):
        tk_dir = tcl_root / "tk8.6"
        if (tk_dir / "tk.tcl").is_file():
            os.environ["TK_LIBRARY"] = str(tk_dir)


def _probe_tk() -> tuple[bool, str | None, int]:
    """Try creating and destroying one Tk root, retrying transient failures."""
    try:
        import tkinter as tk
    except Exception as exc:  # pragma: no cover - environment
        return False, f"import tkinter failed: {exc}", 1

    last_err: str | None = None
    for attempt in range(1, _MAX_TRIES + 1):
        root = None
        try:
            root = tk.Tk()
            root.withdraw()
            root.update_idletasks()
            return True, None, attempt
        except tk.TclError as exc:
            last_err = str(exc)
            if attempt < _MAX_TRIES:
                time.sleep(_RETRY_SLEEP_S)
        finally:
            if root is not None:
                try:
                    root.destroy()
                except Exception:
                    pass
    return False, last_err, _MAX_TRIES


def _install_tk_init_retry() -> None:
    """Wrap ``tkinter.Tk.__init__`` to retry transient TclError during init."""
    global _tk_wrapped
    if _tk_wrapped:
        return
    import tkinter as tk

    orig_init = tk.Tk.__init__

    def _retrying_init(self, *args, **kwargs):
        global _tk_init_retries_recovered
        last_exc: tk.TclError | None = None
        for attempt in range(1, _MAX_TRIES + 1):
            try:
                orig_init(self, *args, **kwargs)
                if attempt > 1:
                    _tk_init_retries_recovered += 1
                return
            except tk.TclError as exc:
                last_exc = exc
                # Clean up any partial interpreter state before retrying.
                if getattr(self, "tk", None) is not None:
                    try:
                        self.destroy()
                    except Exception:
                        pass
                if attempt < _MAX_TRIES:
                    time.sleep(_RETRY_SLEEP_S)
        assert last_exc is not None
        raise last_exc

    tk.Tk.__init__ = _retrying_init  # type: ignore[method-assign]
    _tk_wrapped = True


def _is_tk_skip_reason(reason: str) -> bool:
    low = reason.lower()
    return any(
        needle in low
        for needle in (
            "tkinter",
            "tclerror",
            "init.tcl",
            "tk.tcl",
            "cannot map a window",
            "no display for tk",
        )
    )


def pytest_configure(config: pytest.Config) -> None:
    global _tk_probe_ok, _tk_probe_error, _tk_probe_attempts
    _pin_tcl_tk_env()
    ok, err, attempts = _probe_tk()
    _tk_probe_ok = ok
    _tk_probe_error = err
    _tk_probe_attempts = attempts

    if ok:
        _install_tk_init_retry()
    elif _is_tk_strict():
        pytest.exit(
            f"TK_STRICT=1: Tk unavailable after {attempts} attempts: {err}",
            returncode=1,
        )


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    outcome = yield
    rep = outcome.get_result()
    if rep.skipped and isinstance(rep.longrepr, tuple) and len(rep.longrepr) == 3:
        reason = str(rep.longrepr[2])
        if _is_tk_skip_reason(reason):
            _tk_skips.append((item.nodeid, reason))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if _is_tk_strict() and (_tk_probe_ok is False or _tk_skips):
        if session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(
    terminalreporter, exitstatus: int, config: pytest.Config
) -> None:
    if _tk_probe_ok is False:
        terminalreporter.write_sep(
            "!",
            f"Tk startup probe FAILED ({_tk_probe_attempts} attempts): {_tk_probe_error}",
        )
    if _tk_init_retries_recovered > 0:
        terminalreporter.write_line(
            f"[tk-guard] recovered from {_tk_init_retries_recovered} transient "
            f"TclError(s) during Tk() init."
        )
    if _tk_skips:
        label = "TK_STRICT FAILURE" if _is_tk_strict() else "Tk skip warning"
        terminalreporter.write_sep(
            "!",
            f"{label}: {len(_tk_skips)} test(s) skipped due to Tk/Tcl",
        )
        seen: dict[str, int] = {}
        for _, reason in _tk_skips:
            seen[reason] = seen.get(reason, 0) + 1
        for reason, count in seen.items():
            terminalreporter.write_line(f"  ({count}x) {reason}")
