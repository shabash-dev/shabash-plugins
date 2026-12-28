"""Wait on the processes Shabash starts, and stop them when they run over or Shabash ends.

A process waited on is listed while it runs (waited, run_grouped), so the engine's end stops them all (stop_waited);
one started in its own group is stopped with everything it started (kill_process_group).

Standard library only, and nothing of Shabash's: the hooks (plugin/hooks) and the receipt (plugin/scripts) carry a
byte copy of this file (mac/build.sh).
"""

from __future__ import annotations

import _thread, os, sys

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import select, subprocess, types
    from typing import Iterable, Literal, Mapping, Optional, TypedDict, Union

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
GROUP_END_S = 2.0  # the most seconds a stop waits for what it killed to end: a kill takes a few ms, on a busy Mac too
PROC_PGRP_ONLY = 2  # macOS's <sys/proc_info.h>: proc_listpids answers for one process group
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

    Each goes with what it started in a session of its own (_kill_groups). For the engine's end
    (server.end_on_term), so a background run or an AI call never outlives the app; each waiter then ends as a killed
    process makes it end. One that starts after this, by a thread still running while the engine writes what it kept
    for its end, is killed as it's listed.
    """
    global _ENDING
    with _WAITED_LOCK:
        _ENDING = True
        live = list(_WAITED)
    _kill_groups(live)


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
    Every kill of a started process comes here. On macOS it returns once everything in the group has ended or is ending:
    one that has begun its exit runs none of its code again, but can still be listed for a moment (_end_group, which
    also says when it stops waiting). What p started is ended when p itself ended first, too, as long as nothing has
    waited for p. A program that moved to a group or session of its own is no longer in p's, and isn't reached.
    """
    _kill_groups([p])


def _kill_groups(ps: Iterable[subprocess.Popen[str] | subprocess.Popen[bytes]]) -> None:
    """Kill each started process with its group: every one is sent its kill before any is waited on."""
    led = [p.pid for p in ps if _signal_group(p)]
    if sys.platform != "darwin":
        return  # Linux makes no child while its parent has a signal waiting (kernel/fork.c copy_process): none is missed
    import time  # lazy: start-up

    end = time.monotonic() + GROUP_END_S
    for group in led:
        try:
            _end_group(group, end)
        except OSError as e:  # the kill sent above stands; the kernel wouldn't say what's left (no file to spare, say)
            print(f"stopped process group {group}, but couldn't check that all of it ended: {e}", file=sys.stderr)


def _signal_group(p: subprocess.Popen[str] | subprocess.Popen[bytes]) -> bool:
    """Send the kill to a started process and its group, and return whether it leads one."""
    if p.returncode is not None:
        return False  # waited for already: its pid may be another program's now (Popen.send_signal's own check)
    # no other group can have p's number: a pid is never given out while a group holds it, and p has its pid until it's
    # waited for
    if _send_kill(p.pid):
        return True
    p.kill()
    return False


def _send_kill(group: int) -> bool:
    """Send the kill to a process group, and return whether there is such a group."""
    import signal  # lazy: start-up

    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        return False
    except PermissionError:  # macOS says this of a group too when it reached none: each has ended, or is being made
        return sys.platform == "darwin"
    return True


def exit_event(pid: int) -> select.kevent:
    """Return the event that tells, once, that a process has ended.

    It's kqueue's NOTE_EXIT on pid: macOS sends it as the process ends.
    """
    import select  # lazy: start-up

    return select.kevent(
        pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT, fflags=select.KQ_NOTE_EXIT
    )


def _end_group(group: int, end: float) -> None:
    """Kill what's left in a process group, again and again until every process in it has ended.

    macOS's killpg passes over a child still being made: fork puts it in its parent's group before the kernel can find
    it by its pid (xnu's forkproc, pgrp_iterate and proc_find), so it runs on. Its parent can't end until that fork is
    done, so once everything listed has begun its exit (kqueue's NOTE_EXIT), the next list has every such child. The
    group is over when a list names only processes told of before it was taken, the rule systemd's cg_kill has. Each
    pass ends at least one more process, and none starts after `end`, a time.monotonic(): a process the kernel can't
    end yet (stuck in a disk read) is left to its kill.
    """
    import select, time  # lazy: start-up

    ended: set[int] = set()
    while left := _group_members(group) - ended:
        kq = select.kqueue()
        try:
            watched = set()
            for pid in left:
                try:
                    kq.control([exit_event(pid)], 0, 0)
                    watched.add(pid)
                except ProcessLookupError:  # ended, waited for or not
                    ended.add(pid)
            # The number is this group's while it has a member or its leader isn't waited for. Nothing holds it past that:
            # if another thread waits for the leader (at quit, its own waiter does) and the group empties, a new group
            # given the number before the list above or this kill would be killed. Taking turns with that wait isn't
            # possible: Popen.wait holds its lock until the leader ends.
            if watched:
                _send_kill(group)
            while watched:
                # timer: L a process the kernel can't end yet is left to its kill
                told = {e.ident for e in kq.control(None, len(watched), max(0.0, end - time.monotonic()))}
                if not told:
                    return
                watched -= told
                ended |= told
        finally:
            kq.close()


def _group_members(group: int) -> set[int]:
    """Return the pid of each process in a group, those that ended but aren't waited for yet too.

    It's the kernel's own list, taken under one lock (libproc's proc_listpids); OSError when it won't say.
    """
    import ctypes  # lazy: start-up, and only a stop needs it

    libc = ctypes.CDLL(None, use_errno=True)
    room = 256
    while True:
        pids = (ctypes.c_int * room)()
        ctypes.set_errno(0)
        got = libc.proc_listpids(PROC_PGRP_ONLY, ctypes.c_uint32(group), pids, ctypes.sizeof(pids))
        if got <= 0 and ctypes.get_errno():  # 0 is also its answer for a group with nothing in it
            raise OSError(ctypes.get_errno(), "proc_listpids")
        if got < ctypes.sizeof(pids):
            return set(pids[: got // ctypes.sizeof(ctypes.c_int)])
        room *= 2  # full: there may be more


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
