"""Crash reports: what Shabash notes on this Mac when its own code fails, only after the person said yes in Setup or
Settings (shabash.config.json → consent.reports).

A crash is kept as its error's type (KeyError, never its message), the frames of Shabash's own code it went through,
innermost first (the file inside Shabash, the line, the function; a frame outside Shabash's code is left out), when,
and which part failed: the engine, a hook or the window. That's one line in ~/.shabash/crash-inbox.jsonl (0600) and
nothing else: the engine (reports.py) gathers the lines, adds the versions and this install's random id, and sends
them through Shabash's server. The fields are supabase/functions/reports/schema.json's, and so are the patterns and
the signature's recipe below (tests/test_reports.py checks they agree).

Standard library only, and nothing of Shabash's imported but flags and levers (themselves standard library only): the
hooks carry a copy (plugin/hooks/crashes.py, mac/build.sh) and call record() from their except blocks, where it must
never raise and costs nothing until something fails.
"""

from __future__ import annotations

# nothing here runs until record() or write_crash() is called: a hook pays only for this file's import
TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import os

if TYPE_CHECKING:
    import types
    from typing import Callable, Sequence

    from records_files import Crash, CrashFrame

PARTS = ("engine", "hook", "page")
INBOX = "crash-inbox.jsonl"
CODE = os.path.dirname(os.path.abspath(__file__))
COMPILED = "__compiled__" in globals()
# schema.json's patterns and limits: a value that doesn't fit is never written down, so it can never be sent
FILE_PATTERN = (
    r"[A-Za-z0-9_][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*(/[A-Za-z0-9_][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*)*\.(py|js|mjs|html)"
)
FN_PATTERN = r"[A-Za-z0-9_$<>.-]+"
TYPE_PATTERN = r"[A-Za-z_][A-Za-z0-9_.]*"
NAME_MAX = 120  # characters in a file, function or error type
FRAMES_MAX = 30
SIGNATURE_FRAMES = 8


def is_reporting_on() -> bool:
    """Whether the person said yes to crash reports, and private mode is off (flags.private). A config that's missing
    or doesn't read is no."""
    import flags

    c = (flags.settings() or {}).get("consent")  # no config, or one that doesn't read: not allowed
    return isinstance(c, dict) and c.get("reports") is True and not flags.private()


def _fits(pattern: str, s: object) -> bool:
    import re

    return isinstance(s, str) and len(s) <= NAME_MAX and re.fullmatch(pattern, s) is not None


def shabash_file(path: str) -> str | None:
    """A code file's path inside Shabash (engine/work.py, plugin/hooks/gates.py), or None for anything else: Python's
    own library, a package, or any path on the Mac outside Shabash's code. From a checkout it's the path below
    base.root_of this file's folder (the repo's root for engine/, the folder itself for a plugin copy); the compiled
    app keeps one folder of modules, so there it's the file's name, when it's one of Shabash's."""
    if not isinstance(path, str) or not path:
        return None
    if COMPILED:
        try:
            import engine_hashes  # the compiled app's list of its own files (mac/compile_engine.sh)
        except ImportError:
            return None  # no list: nothing can be told apart, so no frame is kept
        name = os.path.basename(path)
        return name if name in engine_hashes.HASHES and _fits(FILE_PATTERN, name) else None
    import base  # a checkout's files: engine/ and plugin/ under the repo's root

    root = base.root_of(CODE)
    rp = os.path.realpath(path)
    if not rp.startswith(root + os.sep):
        return None
    rel = os.path.relpath(rp, root).replace(os.sep, "/")
    return rel if _fits(FILE_PATTERN, rel) else None


# base's ValueProblem and RuntimeProblem only mark a ValueError or RuntimeError whose words are for the person: a
# crash names the built-in they stand for, so it groups with that built-in's crashes
STANDS_FOR = {("base", "ValueProblem"): ValueError, ("base", "RuntimeProblem"): RuntimeError}


def stands_for(cls: type[BaseException]) -> type[BaseException]:
    """The class an exception is named as wherever its type is said: the built-in a Problem marker stands for, else
    its own (STANDS_FOR)."""
    return STANDS_FOR.get((cls.__module__, cls.__qualname__), cls)


def error_type(exc: BaseException) -> str:
    """The exception's class name (KeyError, json.decoder.JSONDecodeError), never its message."""
    cls = stands_for(type(exc))
    name = cls.__qualname__ if cls.__module__ in ("builtins", "__main__") else f"{cls.__module__}.{cls.__qualname__}"
    if _fits(TYPE_PATTERN, name):
        return name
    return cls.__name__ if _fits(TYPE_PATTERN, cls.__name__) else "Exception"


def frames_of(tb: types.TracebackType | None) -> list[CrashFrame]:
    """The traceback's frames in Shabash's own code, innermost first: {file, line, fn}, at most FRAMES_MAX."""
    import traceback

    out: list[CrashFrame] = []
    for f in reversed(traceback.extract_tb(tb)):
        file = shabash_file(f.filename)
        if file is None:
            continue
        out.append({"file": file, "line": int(f.lineno or 0), "fn": f.name if _fits(FN_PATTERN, f.name) else "<fn>"})
        if len(out) == FRAMES_MAX:
            break
    return out


def signature(etype: str, frames: Sequence[CrashFrame]) -> str:
    """schema.json's recipe: sha256 of the error type, then each of the first 8 frames as file:fn, one per line."""
    import hashlib

    text = "\n".join([etype] + [f"{f['file']}:{f['fn']}" for f in frames[:SIGNATURE_FRAMES]])
    return hashlib.sha256(text.encode()).hexdigest()


def crash(part: str, etype: str, frames: list[CrashFrame]) -> Crash:
    """One crash as it's written down: which part, the type, the frames and their signature."""
    return {"part": part, "error_type": etype, "frames": frames, "signature": signature(etype, frames)}


def of_exception(part: str, exc: BaseException) -> Crash:
    return crash(part, error_type(exc), frames_of(exc.__traceback__))


def now_utc() -> str:
    """Now, as the server reads a time: 2026-10-05T09:30:00Z."""
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_WRITTEN: list[Callable[[], None]] = []  # called in this process after write_crash() writes a crash (when_written)


def when_written(fn: Callable[[], None]) -> None:
    """fn runs each time this process writes a crash to the inbox: the engine's sender (reports.wake), so a crash the
    engine writes goes at once. A hook's process has none: its crashes wait for the engine's next pass."""
    if fn not in _WRITTEN:
        _WRITTEN.append(fn)


def write_crash(c: Crash) -> bool:
    """Writes one crash to the inbox (0600, appended), unless the inbox is already at levers.REPORTS_INBOX_BYTES_MAX
    (the engine hasn't gathered it in a while). Returns whether it was written."""
    import json, flags, levers, own

    p = os.path.join(flags.home(), INBOX)
    try:
        if own.getsize(p) >= levers.REPORTS_INBOX_BYTES_MAX:
            return False
    except FileNotFoundError:
        pass  # no inbox yet: this line starts it
    except OSError:
        import base

        base.log_failure("crashes.inbox_size")  # anything else is a failure, said; the same fallback follows
    line = json.dumps({"at": now_utc(), **c}, separators=(",", ":")) + "\n"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line.encode())  # one write, so two hooks failing at once don't interleave their lines
    finally:
        os.close(fd)
    for fn in _WRITTEN:
        fn()
    return True


def record(part: str, exc: BaseException | None = None) -> None:
    """Notes the exception being handled (or exc) as a crash of this part, when crash reports are on. Called from an
    except block or an excepthook: never raises, since a crash report must never become a second failure."""
    try:
        if exc is None:
            import sys

            exc = sys.exc_info()[1]
        if exc is None or part not in PARTS or not is_reporting_on():
            return
        write_crash(of_exception(part, exc))
    except Exception:  # not a shortcut: this is where failures are written down, and that must never fail its caller
        pass  # see the docstring: noting a crash must never fail whatever called it
