"""Run a program a hook leaves running after it returns, and write it down when it fails.

own.start_detached_process starts this, with the program's command after its own, in a session of its own. The hook
is gone before the program ends, so this waits for it in the hook's place, as a supervisor does: launchd keeps a job's
stderr at its StandardErrorPath, and systemd's journal keeps a unit's stderr and its exit status. A program that
exits 0 leaves nothing. One that exits otherwise, or can't start, gets an entry in hook-errors.log (base.HOOK_LOG,
kept small by its cap): the command, its exit code and everything it wrote to stderr. Its stdout goes nowhere, as
before.

Standard library only, and base and own of Shabash's: the hooks (plugin/hooks) carry a byte copy of this file
(mac/build.sh), and the compiled engine runs it by name (mac/compile_engine.sh).
"""

from __future__ import annotations

import os, shlex, subprocess, sys

os.umask(0o077)  # the log it may make in ~/.shabash, and what the program writes there, are the person's alone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import base, own

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Sequence

WHERE = "background"  # the heading of its entries in hook-errors.log


def run_program(argv: Sequence[str]) -> None:
    """Run a program to its end, and log it in the hooks' error log when it fails or can't start.

    The entry is the command, a line `exit code <n>` (a negative n: the signal that ended it, as Popen's
    returncode) and its stderr. Raises OSError when the log can't be written: nobody is left to tell, so the
    error ends this process, whose own stderr goes nowhere.
    """
    home = base.data_home()
    command = shlex.join(argv)
    try:
        p = own.start_process(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, errors="replace"
        )
    except OSError:  # not there, or not a program: the start's own error is the entry
        base.append_error(home, f"{WHERE} {command}", base.HOOK_LOG)
        return
    _, err = p.communicate()  # waits on the program's exit, the real condition, with no time limit: it never had one
    if p.returncode != 0:
        said = f"{command}\nexit code {p.returncode}\n{err}"
        base.append_entry(home, WHERE, said if said.endswith("\n") else said + "\n", base.HOOK_LOG)


def program_main() -> None:
    """Run the program this one's arguments name, logging it if it fails."""
    run_program(sys.argv[1:])


if __name__ == "__main__":
    program_main()
