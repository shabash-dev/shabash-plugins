"""Note on this Mac when Shabash's own code fails, only after the person said yes to crash reports.

They say it in Setup or Settings (shabash.config.json → consent.reports).

A crash is kept as its error's type (KeyError, never its message), the frames of Shabash's own code it went through,
innermost first (the file inside Shabash, the line, the function; a frame outside Shabash's code is left out), when,
and which part failed: the engine, a hook or the window. That's one line in ~/.shabash/crash-inbox.jsonl (0600) and
the version of the code that failed (code_version), and nothing else: the engine (reports.py) gathers the lines, adds
macOS's version and this install's random id, and sends them through Shabash's server. The version is written with the
crash, never added when it's gathered: a hook's crash waits in the inbox until the engine's next pass, and a crash in
the engine's own quit is gathered by the next engine that starts, maybe after an update. The fields are supabase/functions/reports/schema.json's, and so are the patterns and
the signature's recipe below (tests/test_reports.py checks they agree).

Standard library only, and nothing of Shabash's imported but base, flags, levers and own: the hooks carry a copy
(plugin/hooks/crashes.py, mac/build.sh) and call record_crash() from their except blocks, where it must never raise
and costs nothing until something fails.
"""

from __future__ import annotations

# nothing here runs until record() or write_crash() is called: a hook pays only for this file's import
TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import datetime, hashlib, json, os, re, sys, traceback
import base, flags, levers, own

if TYPE_CHECKING:
    import types
    from typing import Callable, Sequence

    from typing_extensions import TypeGuard  # typing's own from 3.10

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
VERSION_PATTERN = r"[0-9]+(\.[0-9]+){0,3}([-+][0-9A-Za-z.]+)?"
VERSION_MAX = 40
UNKNOWN_VERSION = "0"  # the schema's way to say a version isn't known: it fits VERSION_PATTERN and no build is 0
NAME_MAX = 120  # characters in a file, function or error type
FRAMES_MAX = 30
SIGNATURE_FRAMES = 8


def code_version() -> str:
    """Return the version of the Shabash build this file came from, or 0 when it can't be read.

    0 is UNKNOWN_VERSION. In the app it's the VERSION file mac/build.sh writes beside the compiled engine (0.1.539), which
    hookfiles.copy_compiled_engine copies with it into ~/.shabash/bin, so a hook's crash names the build the hook came
    from. In a checkout it's mac/VERSION with +source; a plugin copy outside a checkout has no version to read.
    """

    path = os.path.join(CODE, "VERSION") if COMPILED else os.path.join(base.root_of(CODE), "mac", "VERSION")
    try:
        with own.open_text(path) as fh:  # Shabash's own build's version
            v = fh.read().strip() + ("" if COMPILED else "+source")
    except OSError:
        return UNKNOWN_VERSION  # not written by this build, or no checkout around this copy: not known, said as 0
    return v if valid_version(v) else UNKNOWN_VERSION


def has_said_yes() -> bool:
    """Whether the person said yes to crash reports, private mode or not.

    A config that's missing or doesn't read is no.
    """
    c = (flags.read_settings() or {}).get("consent")  # no config, or one that doesn't read: not allowed
    return isinstance(c, dict) and c.get("reports") is True


def is_reporting_on() -> bool:
    """Whether the person said yes to crash reports and private mode is off."""
    return has_said_yes() and not flags.is_private_mode()


def _fits(pattern: str, s: object) -> bool:

    return isinstance(s, str) and len(s) <= NAME_MAX and re.fullmatch(pattern, s) is not None


def valid_file(s: object) -> TypeGuard[str]:
    return _fits(FILE_PATTERN, s)


def valid_fn(s: object) -> TypeGuard[str]:
    return _fits(FN_PATTERN, s)


def valid_type(s: object) -> TypeGuard[str]:
    return _fits(TYPE_PATTERN, s)


def valid_version(s: object) -> TypeGuard[str]:
    return isinstance(s, str) and len(s) <= VERSION_MAX and _fits(VERSION_PATTERN, s)


def shabash_file(path: str) -> str | None:
    """Return a code file's path inside Shabash, or None for a file that isn't Shabash's.

    It's engine/work.py or plugin/hooks/gates.py, say. None is for Python's own library, a package, or any path on the
    Mac outside Shabash's code.

    From a checkout it's the path below base.root_of this file's folder (the repo's root for engine/, the folder
    itself for a plugin copy); the compiled app keeps one folder of modules, so there it's the file's name, when it's
    one of Shabash's.
    """
    if not isinstance(path, str) or not path:
        return None
    if COMPILED:
        try:
            import engine_hashes  # lazy: optional, the compiled app's list of its own files (mac/compile_engine.sh)
        except ImportError:
            return None  # no list: nothing can be told apart, so no frame is kept
        name = os.path.basename(path)
        return name if name in engine_hashes.HASHES and _fits(FILE_PATTERN, name) else None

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
    """Return the class an exception is named as wherever its type is said.

    It's the built-in a Problem marker stands for, else its own (STANDS_FOR).
    """
    return STANDS_FOR.get((cls.__module__, cls.__qualname__), cls)


def error_type(exc: BaseException) -> str:
    """Return an exception's class name, never its message.

    It's KeyError or json.decoder.JSONDecodeError, say.
    """
    cls = stands_for(type(exc))
    name = cls.__qualname__ if cls.__module__ in ("builtins", "__main__") else f"{cls.__module__}.{cls.__qualname__}"
    if _fits(TYPE_PATTERN, name):
        return name
    return cls.__name__ if _fits(TYPE_PATTERN, cls.__name__) else "Exception"


def frames_of(tb: types.TracebackType | None) -> list[CrashFrame]:
    """List a traceback's frames in Shabash's own code, innermost first.

    Each is {file, line, fn}, at most FRAMES_MAX.
    """

    out: list[CrashFrame] = []
    for f in reversed(traceback.extract_tb(tb)):
        file = shabash_file(f.filename)
        if file is None:
            continue
        out.append({"file": file, "line": int(f.lineno or 0), "fn": f.name if _fits(FN_PATTERN, f.name) else "<fn>"})
        if len(out) == FRAMES_MAX:
            break
    return out


def make_crash_signature(etype: str, frames: Sequence[CrashFrame]) -> str:
    """Hash a crash's error type and first frames into the signature that groups the same crash.

    It's schema.json's recipe: sha256 of the error type, then each of the first 8 frames as file:fn, one per line.
    """

    text = "\n".join([etype] + [f"{f['file']}:{f['fn']}" for f in frames[:SIGNATURE_FRAMES]])
    return hashlib.sha256(text.encode()).hexdigest()


def make_crash(part: str, etype: str, frames: list[CrashFrame]) -> Crash:
    """One crash as it's written down: which part, the type, the frames and their signature."""
    return {"part": part, "error_type": etype, "frames": frames, "signature": make_crash_signature(etype, frames)}


def of_exception(part: str, exc: BaseException) -> Crash:
    return make_crash(part, error_type(exc), frames_of(exc.__traceback__))


def now_utc() -> str:
    """Now, as the server reads a time: 2026-10-05T09:30:00Z."""

    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_WRITTEN: list[Callable[[], None]] = []  # called in this process after write_crash() writes a crash (when_written)


def when_written(fn: Callable[[], None]) -> None:
    """Register a function to run each time this process writes a crash to the inbox.

    It's the engine's sender (reports.wake_sender), so a crash the engine writes goes at once.

    A hook's process has none: its crashes wait for the engine's next pass.
    """
    if fn not in _WRITTEN:
        _WRITTEN.append(fn)


def write_crash(c: Crash) -> bool:
    """Write one crash to the inbox unless the inbox is full, and return whether it was written.

    It's added without waiting for a lock (0600), and a gather running meanwhile never loses it
    (base.append_log_bytes). Full is at levers.REPORTS_INBOX_BYTES_MAX already (the engine hasn't gathered it in a
    while).
    """

    p = os.path.join(flags.find_data_home(), INBOX)
    try:
        if own.read_file_size(p) >= levers.REPORTS_INBOX_BYTES_MAX:
            return False
    except FileNotFoundError:
        pass  # no inbox yet: this line starts it
    except OSError:
        base.log_failure("crashes.inbox_size")  # anything else is a failure, said; the same fallback follows
    line = json.dumps({"at": now_utc(), "app_version": code_version(), **c}, separators=(",", ":")) + "\n"
    base.append_log_bytes(p, line.encode())
    for fn in _WRITTEN:
        fn()
    return True


def record_crash(part: str, exc: BaseException | None = None) -> None:
    """Record the exception being handled as a crash, when crash reports are on.

    It's noted as a crash of this part; exc, when given, is noted instead.

    Called from an except block or an excepthook: never raises, since a crash report must never become a second
    failure.
    """
    try:
        if exc is None:
            exc = sys.exc_info()[1]
        if exc is None or part not in PARTS or not is_reporting_on():
            return
        write_crash(of_exception(part, exc))
    except Exception:  # not a shortcut: this is where failures are written down, and that must never fail its caller
        pass  # see the docstring: noting a crash must never fail whatever called it
