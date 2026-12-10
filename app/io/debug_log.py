"""Debug log — captures stderr, uncaught exceptions and Qt messages.

The log lives at ``%APPDATA%/WargameMapTool/bug_log.txt``.  ``install()``
should be called ONCE at program start (from ``main.py``).  The About
dialog exposes a Debug button that reads the file via ``read_log()``.
"""

from __future__ import annotations

import datetime
import os
import sys
import threading
import traceback
from typing import TextIO

from app.io.user_data import get_app_data_dir

_LOG_FILENAME = "bug_log.txt"
_MAX_BYTES = 2 * 1024 * 1024  # 2 MB; truncated-from-top when exceeded

_installed = False
_lock = threading.Lock()
_original_excepthook = None
_original_stderr: TextIO | None = None
_original_stdout: TextIO | None = None


def log_file_path() -> str:
    return os.path.join(get_app_data_dir(), _LOG_FILENAME)


def _timestamp() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _truncate_if_needed(path: str) -> None:
    try:
        if os.path.getsize(path) <= _MAX_BYTES:
            return
        with open(path, "rb") as f:
            f.seek(-_MAX_BYTES // 2, os.SEEK_END)
            tail = f.read()
        # Drop partial first line so the kept content starts cleanly.
        nl = tail.find(b"\n")
        if 0 <= nl < len(tail) - 1:
            tail = tail[nl + 1 :]
        with open(path, "wb") as f:
            f.write(b"[... older entries truncated ...]\n")
            f.write(tail)
    except OSError:
        pass


def _write_raw(text: str) -> None:
    if not text:
        return
    path = log_file_path()
    with _lock:
        try:
            with open(path, "a", encoding="utf-8", errors="replace") as f:
                f.write(text)
            _truncate_if_needed(path)
        except OSError:
            pass


def write_entry(header: str, body: str = "") -> None:
    """Append a timestamped block to the log."""
    msg = f"\n[{_timestamp()}] {header}\n"
    if body:
        msg += body.rstrip() + "\n"
    _write_raw(msg)


class _StreamTee:
    """File-like object that forwards writes to the original stream AND
    appends them to the bug log.  Catches ``print()`` (stdout) and
    ``print(..., file=stderr)``/un-caught tracebacks (stderr) alike.
    """

    def __init__(self, original: TextIO | None, label: str):
        self._original = original
        self._label = label
        self._pending = ""

    def write(self, data: str) -> int:
        if self._original is not None:
            try:
                self._original.write(data)
            except Exception:
                pass
        # Buffer until newline so multi-write tracebacks land as one block.
        self._pending += data
        if "\n" in self._pending:
            flush_now, _, rest = self._pending.rpartition("\n")
            self._pending = rest
            _write_raw(f"[{_timestamp()}] [{self._label}] " + flush_now.replace(
                "\n", "\n                    "
            ) + "\n")
        return len(data)

    def flush(self) -> None:
        if self._original is not None:
            try:
                self._original.flush()
            except Exception:
                pass
        if self._pending:
            _write_raw(f"[{_timestamp()}] [{self._label}] {self._pending}\n")
            self._pending = ""

    def isatty(self) -> bool:  # Qt / IPython probe this
        try:
            return bool(self._original and self._original.isatty())
        except Exception:
            return False

    def fileno(self) -> int:
        if self._original is None or not hasattr(self._original, "fileno"):
            raise OSError("no fileno")
        return self._original.fileno()


# Backward-compat alias so any external callers still work.
_StderrTee = _StreamTee


def _excepthook(exc_type, exc_value, exc_tb) -> None:
    body = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    write_entry(f"UNCAUGHT {exc_type.__name__}: {exc_value}", body)
    if _original_excepthook is not None:
        try:
            _original_excepthook(exc_type, exc_value, exc_tb)
        except Exception:
            pass


def _threading_excepthook(args) -> None:
    body = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    write_entry(
        f"THREAD {args.thread.name if args.thread else '?'}: "
        f"{args.exc_type.__name__}: {args.exc_value}",
        body,
    )


def _install_qt_handler() -> None:
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return

    level_map = {
        QtMsgType.QtDebugMsg: "Qt-Debug",
        QtMsgType.QtInfoMsg: "Qt-Info",
        QtMsgType.QtWarningMsg: "Qt-Warning",
        QtMsgType.QtCriticalMsg: "Qt-Critical",
        QtMsgType.QtFatalMsg: "Qt-Fatal",
    }

    # Substrings that identify Qt's OpenGL advanced-blend shader fallback
    # chatter.  These fire once per paintEvent when the user runs the
    # canvas as QOpenGLWidget AND an Image Layer uses a composition mode
    # that needs GL_KHR_blend_equation_advanced (e.g. Soft Light).  Qt
    # silently falls back to CPU blending, so the warnings are harmless
    # noise — but they flood the log and make real errors unfindable.
    # If the user turns GPU Rendering off (Performance dialog), the
    # messages stop appearing at the source anyway.
    _GL_SHADER_NOISE = (
        "blend_support_",              # layout(blend_support_softlight) etc.
        "GL_KHR_blend_equation_advanced",
        "QOpenGLShader::compile",
        "QOpenGLShaderProgram::uniformLocation",
        "Shader program failed to link",
        "*** Problematic Fragment shader source code ***",
    )
    # Collapse repeats: Qt sometimes emits the same shader-dump many
    # times in a row (once per frame).  Keep only the first in a 5-second
    # window so the log stays readable even when the filter is off.
    _dedup_state = {"last_msg": "", "last_ts": 0.0, "suppressed": 0}

    def handler(msg_type, context, message):
        if any(token in message for token in _GL_SHADER_NOISE):
            return  # drop the whole GL shader cascade
        label = level_map.get(msg_type, "Qt-?")
        location = ""
        try:
            if context and context.file:
                location = f"  ({context.file}:{context.line})"
        except Exception:
            pass
        # De-dup burst of identical messages (common for Qt warnings).
        import time as _t
        now = _t.monotonic()
        if message == _dedup_state["last_msg"] and now - _dedup_state["last_ts"] < 5.0:
            _dedup_state["suppressed"] += 1
            _dedup_state["last_ts"] = now
            return
        if _dedup_state["suppressed"] > 0:
            write_entry(
                f"Qt-?: (previous message repeated "
                f"{_dedup_state['suppressed']} more time(s))"
            )
            _dedup_state["suppressed"] = 0
        _dedup_state["last_msg"] = message
        _dedup_state["last_ts"] = now
        write_entry(f"{label}: {message}{location}")

    qInstallMessageHandler(handler)


def install() -> None:
    """Install stdout/stderr tees, excepthook and Qt message handler.

    Safe to call multiple times — subsequent calls are no-ops.
    """
    global _installed, _original_excepthook, _original_stderr, _original_stdout
    if _installed:
        return
    _installed = True

    # Mark startup
    write_entry("=== Wargame Map Tool session start ===")

    # stdout tee — captures plain print() so diagnostic prints added
    # anywhere in the codebase land in the in-app Debug log.
    _original_stdout = sys.stdout
    sys.stdout = _StreamTee(_original_stdout, "stdout")  # type: ignore[assignment]

    # stderr tee
    _original_stderr = sys.stderr
    sys.stderr = _StreamTee(_original_stderr, "stderr")  # type: ignore[assignment]

    # uncaught exception hook
    _original_excepthook = sys.excepthook
    sys.excepthook = _excepthook

    # threaded exceptions (Python 3.8+)
    try:
        threading.excepthook = _threading_excepthook  # type: ignore[assignment]
    except Exception:
        pass

    # Qt messages
    _install_qt_handler()


def read_log() -> str:
    path = log_file_path()
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        return f"(could not read log file: {e})"


def clear_log() -> None:
    path = log_file_path()
    with _lock:
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
    write_entry("=== Log cleared ===")
