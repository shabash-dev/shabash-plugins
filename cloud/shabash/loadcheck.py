"""Tell an agent to take turns with the other sessions on this Mac before its first heavy job.

The rule is R-share-load. Ten sessions that each start a test run, a build or a headless browser at once run the Mac
hot and make every one of them slower, and no session sees the others. Well-built tools share a machine by handing
out turns, not by watching its temperature: make's jobserver gives every make under one build the same few job
slots (GNU make manual, "Job Slots"), cargo waits on a lock on its build folder ("Blocking waiting for file lock"),
and a CI concurrency group runs one job of the group at a time (GitHub Actions, `concurrency:`). On a Mac the same
turn is a lock on one file: `/usr/bin/lockf` (BSD's lockf(1), on every Mac) holds it while its command runs and the
next one waits, released when its command ends however it ends, even if a child it left still runs. So the note
names one lock for every session, LOCK in Shabash's data folder, made here as the note is said: lockf only opens a
file that's there to read, so an agent whose sandbox can't write Shabash's folder can still take its turn.

Turns go in the order they were asked for: lockf's man page says -k guarantees it, and tests/test_loadcheck.py holds
it. So the note has the job wait in the background, where no step limit ends the wait and sends it to the back
(the heavy-jobs record in docs/decisions/). Codex and Cursor can both keep a command running past
its step, but `codex exec` ends it with the turn and Cursor may, so the note says to wait there. To see the queue,
`ps -axo pid,etime,command | grep '[l]ockf.*heavy.lock'` lists each job with the time since it asked, and the lockf
that `pgrep -P <pid>` finds a child of has the turn.

Turned down: a few slots or a queue of Shabash's own, which need a program to hand out the turns, where Shabash runs
no commands and lockf is on every Mac; running the job at background priority (macOS `taskpolicy -b`, the background
QoS class in Apple's Energy Efficiency Guide for Mac Apps), since that class throttles disk I/O as well as CPU and a
test with a time limit then fails for no fault of its own; and `nice`, which moves no work off the performance cores.
Either of the last two keeps every job running at once; the lock keeps one.

What counts as heavy, read from each simple command a line runs (cmdwords' split, wrappers such as `env`, `timeout`
and `npx` taken off, and each line handed to `bash -c` or `eval` read too):

  RUNNERS                 a test runner or build tool run by itself (pytest, jest, xcodebuild, gradle...)
  TEST_STEMS              a script named for tests (./test.sh, tools/test.py), run itself or through an interpreter
  SUBCOMMANDS             a launcher's test or build command (npm test, cargo build, go test, swift build...)
  LAUNCHED                `uv run`, `poetry run`, `bundle exec`...: the command after them is read
  --headless              a headless browser, by its flag

Left alone: a command already under `lockf` (its first word is lockf, so the job after it isn't read), and a watcher
(a word that starts with --watch), which would hold the lock until stopped. Said once a session (fixcheck.once), so
it's read and not tuned out, and once for each subagent, whose context is its own; guidance only, never a hold (trust
rule 3): the step runs either way. Hook-only."""

from __future__ import annotations

import os, re, shlex

import agentio, kinds  # an event's tool input, whatever the agent; the package managers' names
import cmdwords  # a command line's simple commands, as before_tool reads them

TYPE_CHECKING = False  # typing is for the type checker only: this loads on every shell step
if TYPE_CHECKING:
    from rulebook import Said, Yes
    from session_types import Event

LOCKF = "/usr/bin/lockf"  # BSD lockf(1): on every Mac, not on Linux, where a cloud session runs alone on its machine
LOCK = "heavy.lock"  # in the data folder: one turn for every session on this Mac, whatever its repo or agent
TOLD = "heavy-told"  # ~/.shabash/heavy-told/<session>.jsonl: who in the session was told (fixcheck.once, told_key)

RUNNERS = frozenset(
    "pytest py.test jest vitest mocha ava rspec phpunit tox nox ctest xcodebuild webpack gradle gradlew mvn mvnw "
    "bazel bazelisk".split()
)
TEST_STEMS = frozenset("test tests run_tests runtests".split())
# a launcher and the commands of its that test or build; for the package managers, `run <script>` too, when the
# script's name starts with one of RUN_SCRIPTS
SUBCOMMANDS: dict[str, frozenset[str]] = {
    **{pm: frozenset("test t build".split()) for pm in kinds.NODE_PACKAGE_MANAGERS},
    "cargo": frozenset("test build bench nextest".split()),
    "go": frozenset("test build".split()),
    "swift": frozenset("test build".split()),
    "dotnet": frozenset("test build".split()),
    "deno": frozenset("test".split()),
    "docker": frozenset("build".split()),
    "make": frozenset("test check build all".split()),
    "playwright": frozenset("test".split()),
    "cypress": frozenset("run".split()),
}
RUN_SCRIPTS = ("test", "build", "e2e")
LAUNCHED = {"uv": "run", "poetry": "run", "pipenv": "run", "pdm": "run", "hatch": "run", "bundle": "exec"}
INTERPRETER = re.compile(r"(python[\d.]*|node|ruby|bash|sh|zsh)")
PYTHON_MODULES = ("pytest", "unittest")  # python -m <one of these>


def _stem(word: str) -> str:
    """A program or script's name without its folder or extension.

    tools/test.py and ./test.sh both give test."""
    return os.path.basename(word).split(".", 1)[0]


def _first_arg(words: list[str]) -> str:
    """The first word after a command's name that isn't an option, "" for none."""
    return next((w for w in words[1:] if not w.startswith("-")), "")


def heavy_words(words: list[str]) -> bool:
    """Say whether one simple command starts a heavy job: a test run, a build or a headless browser.

    Its wrappers are off already. The module's table says which commands do; a watcher never counts."""
    w = cmdwords.plain(words)
    if not w or any(a.startswith("--watch") for a in w):
        return False
    prog = os.path.basename(w[0])
    if prog in LAUNCHED and len(w) > 2 and w[1] == LAUNCHED[prog]:
        return heavy_words(cmdwords.strip(w[2:]))
    if any(a.startswith("--headless") for a in w):
        return True
    if prog in RUNNERS or _stem(prog) in TEST_STEMS:
        return True
    sub = _first_arg(w)
    if prog in SUBCOMMANDS:
        if sub in SUBCOMMANDS[prog]:
            return True
        script = w[w.index(sub) + 1] if sub == "run" and w.index(sub) + 1 < len(w) else ""
        return prog in kinds.NODE_PACKAGE_MANAGERS and script.startswith(RUN_SCRIPTS)
    if INTERPRETER.fullmatch(prog):
        if "-m" in w[:-1]:
            return w[w.index("-m") + 1] in PYTHON_MODULES
        return bool(sub) and _stem(sub) in TEST_STEMS
    return False


def runs_heavy(cmd: str) -> bool:
    """Say whether a command line starts a heavy job that isn't already under lockf.

    Each line handed to a shell (`bash -c`, `eval`) is read the same way."""
    for words in cmdwords.split(cmdwords.without_heredocs(cmd)):
        w = cmdwords.led(cmdwords.strip(words))
        handed = cmdwords.handed(w) if w else None
        if handed is not None:
            if runs_heavy(handed):
                return True
        elif w and heavy_words(w):
            return True
    return False


def lock_path(home: str) -> str:
    """Make the shared lock's file in the data folder if it isn't there, and return its path.

    The file is empty and stays: lockf -k keeps it, and its only use is to be locked."""
    import own  # lazy: only a heavy step loads it

    p = os.path.join(home, LOCK)
    os.close(own.os_open(p, os.O_RDONLY | os.O_CREAT, 0o600))
    return p


def share_note(yes: Yes, lock: str) -> Said:
    """What the agent is told before its first heavy job in a session."""
    import levers  # lazy: only a heavy step loads it

    wait, step_wait = levers.HEAVY_LOCK_WAIT_SECONDS, levers.HEAVY_LOCK_STEP_WAIT_SECONDS
    return yes.tell(
        "Shabash: other sessions on this Mac run heavy jobs too. Take turns: run each test, build or headless browser "
        f"in the background with `{LOCKF} -k -t {wait} {shlex.quote(lock)} <command>`. If it can't run there, use "
        f"`-t {step_wait}` and a step limit covering wait and job. If ending your turn would stop it, wait. Exit 75 "
        "means no turn: run it again. Skip servers and watch modes. Don't mention this note unless asked."
    )


def told_key(e: Event) -> str:
    """Name who in a session hears the note: the session's own agent, or one of its subagents.

    A subagent's steps carry its session's id and its own agent_id (Claude Code), and it reads none of the session's
    context: a note said once a session reached only whichever of them ran a heavy job first, while the helpers that
    run tests side by side heard nothing."""
    agent = e.get("agent_id")
    return f"agent {agent}" if isinstance(agent, str) and agent else "told"


def note(e: Event, home: str, sid: str) -> Said | None:
    """Return the note for a session's first heavy shell step outside the shared lock, else None.

    The note is share_note, rule R-share-load: on for everyone, as R-wait-own is, since a heavy job at the same time
    as others slows everyone on the Mac. Once for each context of a session (fixcheck.once, kind TOLD, told_key). Said
    only where LOCKF is installed: a cloud session on Linux has no lockf, and no other session on its machine to take
    turns with."""
    if e.get("tool_name") != "Bash" or not os.access(LOCKF, os.X_OK):
        return None
    cmd = agentio.tool_input(e).get("command")
    if not (isinstance(cmd, str) and sid and runs_heavy(cmd)):
        return None
    import fixcheck, rulebook

    if not fixcheck.once(home, TOLD, sid, told_key(e)):
        return None
    return share_note(rulebook.get_always_yes("R-share-load"), lock_path(home))
