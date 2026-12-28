"""Read the messages an agent sends Shabash's helper, moving to the new build after an app update.

An agent starts the helper once and keeps it for as long as the session runs, days for some, so an app update would
otherwise leave each open session on the build it began with. A daemon that updates in place does the same (sshd and
nginx start themselves again from the new file, keeping their open connections): the process stays, with the agent's
two pipes, and only its code is new.

An orchestrator's call can stay open for long (session_wait.py). What answers it is waited on here too, beside the
pipe, so the helper needs no thread and no second program.
"""

from __future__ import annotations

import json, os, select, sys

import agentio, own

TYPE_CHECKING = False  # the helper never loads typing: these names are for the type checker
if TYPE_CHECKING:
    from typing import Iterator
    from session_wait import Waits

READ_BYTES = 65536  # one read of the pipe: what macOS lets a pipe hold


def read_messages(waits: Waits) -> Iterator[bytes]:
    """Give each line the agent writes until it closes the pipe, and let open calls go on.

    The pipe is waited on before it's read, and the program is looked at in between, with no part of a message in
    hand: the message that ends the wait is still in the pipe, so the new build reads it whole. A new build knows nothing
    of a call still open, so it starts once none is.
    """
    program = sys.argv[0]
    began, part = own.file_state(program), b""
    while True:
        if not part:
            # timer: L an open call's next progress note or its end, beside the agent's messages and the files it waits on
            ready = select.select([0, *waits.files()], [], [], waits.seconds_left())[0]
            if 0 not in ready:  # the agent's own message first: it may cancel the call a file has news for
                waits.go_on(ready)
                continue
            # None is the one moment an older install's bin folder is moved and its link not yet put there
            # (hookfiles._link_bin): this build answers, and the next message finds the new one
            now = own.file_state(program)
            if now not in (began, None) and not waits.files():
                _start_new_build(program)
                began = now  # it returned, so that build didn't start: the next change to the file is tried, not this one again
        got = os.read(0, READ_BYTES)
        if not got:
            break
        *lines, part = (part + got).split(b"\n")
        yield from lines
    if part:
        yield part


def _start_new_build(program: str) -> None:
    """Become the program now at this path, or go on in this build when it can't start.

    The agent is told first that the tools may have changed, so it asks for the new build's list. A build that can't
    start is tried once, as nginx's old master tries a new binary once and keeps serving until the next upgrade signal.
    """
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}) + "\n")
    sys.stdout.flush()
    try:
        own.replace_process([program, *sys.argv[1:]])
    except OSError:
        agentio.trace("helper's new build not started")
