"""Run a program, recorded first with why, for the engine and the hooks.

Every program Shabash starts goes through here, so reads.record_run lists each one in the privacy report. The command
never goes through a shell. The hooks (plugin/hooks) and the receipt (plugin/scripts) carry a byte copy of this file
(mac/build.sh).
"""

from __future__ import annotations

import os
import childprocesses, reads

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Mapping
    from typing import Callable, Optional, Sequence, TypedDict, overload

    from typing_extensions import Unpack

    from childprocesses import AnyRun, BytesRun, Ran, TextRun

    class _Wrapper(TypedDict, total=False):
        """The options Shabash adds to a program run, beyond Python's own.

        They're run_process's, past subprocess.run's (its signature says what each does).
        """

        cwd: Optional[str]
        name_only: bool
        under: Sequence[str]
        find: Optional[Callable[[str], str]]

    class TextCall(TextRun, _Wrapper, total=False):
        """Every option of a program run whose input and output are text.

        The run is run_process's.
        """

    class BytesCall(BytesRun, _Wrapper, total=False):
        """Every option of a program run whose input and output are bytes.

        The run is run_process's.
        """


def run_captured(
    argv: Sequence[str], why: str | None, timeout: float, *, input: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a program, recorded first, and capture its output as text.

    argv never goes through a shell, and record_run records it. It's the hooks' one way of asking git or ps a
    question. input: text for its stdin, as for git's --stdin.

    Raises what subprocess.run raises (OSError, TimeoutExpired).
    """
    done: subprocess.CompletedProcess[str] = run_process(
        argv, why, capture_output=True, text=True, input=input, timeout=timeout
    )
    return done


def failed_run(
    argv: Sequence[str], why: str | None, timeout: float, *, input: str | None = None, cwd: str | None = None
) -> str | None:
    """Run a program to its end and say why it failed, or None when it worked.

    For a step whose only answer is whether it happened (open, pbcopy, osascript): its exit code is read, never
    assumed. The words are the last line it wrote (its errors first), else that it exited with its code; a program that
    couldn't start or didn't answer in time says that. input: text for its stdin (pbcopy's)."""
    import subprocess  # lazy: start-up

    name = os.path.basename(argv[0])
    try:
        r = run_process(argv, why, cwd=cwd, capture_output=True, text=True, input=input, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"{name} didn't answer in {timeout:g} seconds"
    except OSError as e:
        return f"{name} couldn't start: {e.strerror or e}"
    if r.returncode == 0:
        return None
    said = (r.stderr or r.stdout or "").strip().splitlines()
    return said[-1].strip()[-300:] if said else f"{name} exited {r.returncode}"


if TYPE_CHECKING:  # the two ways it's called, for the type checker: text in and out, or bytes

    @overload
    def run_process(
        argv: Sequence[str], why: str | None, **kw: Unpack[TextCall]
    ) -> subprocess.CompletedProcess[str]: ...
    @overload
    def run_process(
        argv: Sequence[str], why: str | None, **kw: Unpack[BytesCall]
    ) -> subprocess.CompletedProcess[bytes]: ...


def run_process(
    argv: Sequence[str],
    why: str | None,
    *,
    cwd: str | None = None,
    name_only: bool = False,
    under: Sequence[str] = (),
    find: Callable[[str], str] | None = None,
    **kw: Unpack[AnyRun],
) -> Ran:
    """Run a program to its end, recorded first.

    It's subprocess.run(argv, cwd=cwd, **kw), never through a shell, recorded by record_run. Raises what it raises.

    Under: what argv runs under at a lower priority (taskpolicy -b, nice): started first, the record naming argv.
    find: where the program named argv[0] is (programpaths.require_program: the path Setup saved), asked once the run is
    recorded, so a run of a program that isn't there is said as asked for, and find's error raised.
    """
    return _started(argv, why, cwd, name_only, kw, under, find)


def start_process(
    argv: Sequence[str],
    why: str | None,
    *,
    cwd: str | None = None,
    find: Callable[[str], str] | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.Popen[str]:
    """Start a program that keeps going while Shabash reads what it prints.

    What it prints is text, its errors among it, and it has no input (gh's sign-in, ghsignin.py).

    Never through a shell, recorded first as run_process records a run. It starts in a session of its own, so a kill
    (childprocesses.kill_process_group: a cancel, the engine's end) ends what it started too, not only the program.
    """
    import subprocess  # lazy: start-up

    found, env = _prep(argv, why, cwd, False, find, env)
    return subprocess.Popen(
        found,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
        start_new_session=True,
    )


def _prep(
    argv: Sequence[str],
    why: str | None,
    cwd: str | None,
    name_only: bool,
    find: Callable[[str], str] | None,
    env: Mapping[str, str] | None,
) -> tuple[list[str], Mapping[str, str] | None]:
    """Record a program about to run or start, and return it as it will run.

    That's argv with its program found, and the environment it gets (env as given, or for git one without the locks it
    only wants, and with no signature lines in its logs). record_run records it.
    """
    reads.record_run(argv, why, cwd, name_only)
    found = [find(str(argv[0])), *argv[1:]] if find and argv else list(argv)
    if found and os.path.basename(str(found[0])) == "git":
        # git takes no lock it only wants (GIT_OPTIONAL_LOCKS=0), the engine's git and the hooks' alike: a `git
        # status` stopped at its time limit can't leave .git/index.lock behind, which stops every later git in that
        # checkout until someone deletes it. Locks a write needs
        # are still taken
        env = {**(os.environ if env is None else env), "GIT_OPTIONAL_LOCKS": "0"}
        # a person's log.showSignature prints a line about each signature among the fields a log's reader splits
        found[1:1] = ["-c", "log.showSignature=false"]
    return found, env


def _started(
    argv: Sequence[str],
    why: str | None,
    cwd: str | None,
    name_only: bool,
    kw: AnyRun,
    under: Sequence[str] = (),
    find: Callable[[str], str] | None = None,
) -> Ran:
    import subprocess  # lazy: start-up, most processes that record a read never start a program here

    found, env = _prep(argv, why, cwd, name_only, find, kw.get("env"))
    if env is not None:
        kw = {**kw, "env": env}
    if kw.get("start_new_session"):  # no terminal to ask at: its time limit ends what it started too
        return childprocesses.run_grouped(
            [*under, *found],
            cwd=cwd,
            timeout=kw.get("timeout"),
            input=kw.get("input"),
            capture_output=kw.get("capture_output", False),
            env=kw.get("env"),
            stdin=kw.get("stdin"),
            umask=kw.get("umask", -1),
            text=kw.get("text", False),
            errors=kw.get("errors"),
        )
    return subprocess.run([*under, *found], cwd=cwd, **kw)
