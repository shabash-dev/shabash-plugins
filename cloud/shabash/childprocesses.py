"""Wait on the processes Shabash starts, and stop them when they run over or Shabash ends.

A process waited on is listed while it runs (waited, run_grouped), so the engine's end stops them all (stop_waited);
one started in its own group is stopped with everything it started (kill_process_group).

Standard library only, and nothing of Shabash's: the hooks (plugin/hooks) and the receipt (plugin/scripts) carry a
byte copy of this file (mac/build.sh).
"""

from __future__ import annotations

import _thread, os

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import subprocess, types
    from typing import Literal, Mapping, Optional, TypedDict, Union

    Ran = Union["subprocess.CompletedProcess[str]", "subprocess.CompletedProcess[bytes]"]  # a run of either kind

    # subprocess.run's options as programruns.run_process takes them: here, not in a record file, as nothing else reads
    # them and the page's types (tools/gen_types.py) have no bytes
    class RunOptions(TypedDict, total=False):
        """The options a program run can be given, beyond the folder it runs in.

        They're subprocess.run's own, for a program run through run_process.
        """

        capture_output: bool
        timeout: Optional[float]
        env: Mapping[str, str]
        stdin: Optional[int]  # subprocess.DEVNULL and the like; None, its default
        umask: int
        errors: str
        start_new_session: bool  # a run with no terminal to ask at: its time limit ends what it started (run_grouped)

    class _TextOn(TypedDict):
        text: Literal[True]  # its output decoded: a CompletedProcess[str]

    class TextRun(RunOptions, _TextOn, total=False):
        """A run whose input and output are text."""

        input: Optional[str]

    class BytesRun(RunOptions, total=False):
        """A run whose input and output are bytes."""

        input: Optional[bytes]

    class AnyRun(RunOptions, total=False):
        """The options of a run whose input and output are either text or bytes.

        It's how run_process hands them to subprocess.run.
        """

        text: bool
        input: Union[str, bytes, None]


# every started process Shabash waits on now (waited, run_grouped), so the engine's end stops them all (stop_waited)
_WAITED: set[subprocess.Popen[str] | subprocess.Popen[bytes]] = set()
_WAITED_LOCK = _thread.allocate_lock()  # _thread: a builtin module, so a hook's start imports nothing more
_ENDING = False  # stop_waited has run: a process started from then on is stopped as it's listed


def _waiting(p: subprocess.Popen[str] | subprocess.Popen[bytes], on: bool) -> None:
    with _WAITED_LOCK:
        if on:
            _WAITED.add(p)
        else:
            _WAITED.discard(p)
        late = on and _ENDING
    if late:
        kill_process_group(p)


def is_ending() -> bool:
    """Whether this process is ending, so work that would start another program stops instead."""
    return _ENDING


def stop_waited() -> None:
    """Kill every started process this process waits on now.

    Each goes with what it started in a session of its own (kill_process_group). For the engine's end
    (server.end_on_term), so a background run or an AI call never outlives the app; each waiter then ends as a killed
    process makes it end. One that starts after this, by a thread still running while the engine writes what it kept
    for its end, is killed as it's listed.
    """
    global _ENDING
    with _WAITED_LOCK:
        _ENDING = True
        live = list(_WAITED)
    for p in live:
        kill_process_group(p)


class waited:
    """A started process that is always waited for and closed when its block ends, however it ends.

    It's used as `with waited(p) as p:` (p from own.start_process, programruns.start_process): at the block's end, on
    every path, its pipes are closed and it is waited for (Popen's own with), and when the block raises it is
    killed first, as subprocess.run does, so a step whose output handling fails is never left running or unreaped.
    While the block runs the engine's end stops it (stop_waited).
    """

    def __init__(self, p: subprocess.Popen[str]) -> None:
        self.p = p

    def __enter__(self) -> subprocess.Popen[str]:
        _waiting(self.p, True)
        return self.p

    def __exit__(
        self, kind: type[BaseException] | None, err: BaseException | None, tb: types.TracebackType | None
    ) -> None:
        try:
            if kind is not None:
                kill_process_group(self.p)
            self.p.__exit__(kind, err, tb)
        finally:
            _waiting(self.p, False)


def stop_process(p: subprocess.Popen[str]) -> None:
    """Kill a started process now, close its pipes and wait for it to end.

    It's killed by kill_process_group, then closed and waited for as waited's end does on a raise.
    """
    kill_process_group(p)
    with waited(p):
        pass


def kill_process_group(p: subprocess.Popen[str] | subprocess.Popen[bytes]) -> None:
    """Kill a started process, and every program it started in turn when it leads a group of its own.

    It leads one when it was started with start_new_session. Popen.kill reaches only p, so a program p started (an
    agent's tool, a compressor) would keep running and keep p's output open (Python's subprocess docs; os.killpg).
    Every kill of a started process comes here. A p that already ended has no group to reach: it's killed as
    Popen.kill does, which does nothing then.
    """
    import signal  # lazy: start-up

    if p.returncode is not None:
        return  # waited for already: its pid may be another program's now (Popen.send_signal's own check)
    try:
        if os.getpgid(p.pid) == p.pid:
            os.killpg(p.pid, signal.SIGKILL)
            return
    except OSError:  # gone already (ProcessLookupError): no group left to reach
        if p.poll() is not None:
            return
    p.kill()


def run_grouped(
    argv: list[str],
    *,
    timeout: float | None = None,
    input: str | bytes | None = None,
    capture_output: bool = False,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    stdin: int | None = None,
    umask: int = -1,
    text: bool = False,
    errors: str | None = None,
) -> Ran:
    """Run a program to its end, and kill everything it started if its time runs out.

    It's subprocess.run(argv, ...) for a run with no terminal to ask at, in a session of its own
    (start_new_session), so when its time runs out, or the wait for it raises, every program it started goes with
    it (kill_process_group): subprocess.run kills only the program it started. Raises TimeoutExpired as
    subprocess.run does. programruns.run_process and own's runs come here for a run given start_new_session.
    """
    import subprocess  # lazy: start-up

    out_to = subprocess.PIPE if capture_output else None
    with subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if input is not None else stdin,
        stdout=out_to,
        stderr=out_to,
        cwd=cwd,
        env=env,
        umask=umask,
        text=text,
        errors=errors,
        start_new_session=True,
    ) as p:
        _waiting(p, True)  # the engine's end stops it (stop_waited)
        try:
            out, err = p.communicate(input, timeout=timeout)
        except BaseException:
            kill_process_group(p)
            p.wait()
            raise
        finally:
            _waiting(p, False)
        return subprocess.CompletedProcess(p.args, p.returncode, out, err)
