"""Find the programs Shabash runs at the paths Setup saved.

They're claude, gh, git and the other agents' own. The hooks and the PR receipt run git and gh too, so both carry a copy of this module (mac/build.sh): Setup's paths
reach them through the settings file they already read, and nothing else.
"""

from __future__ import annotations

import os
import flags, own, programruns, reads

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    import subprocess
    from typing import TypedDict

    from typing_extensions import TypeGuard  # typing's own from 3.10

    class _Saved(TypedDict, total=False):
        sig: tuple[str, int, int, int]  # the settings file's path, mtime, size and inode when it was read
        tools: dict[str, str]  # {program: the path Setup saved}, each a name in TOOLS


# the key the program of the agent the person connected themselves is saved under (agents' "other"). It's no program's
# name: that program may be called anything, so it's never looked for by name, only at the path the person gave
ANY_NAME = "other-agent"
TOOLS = (
    "claude",
    "gh",
    "git",
    "codex",
    "cursor-agent",
    "grok",
    "copilot",
    "goose",
    "opencode",
    ANY_NAME,
)  # the programs Shabash runs, each at the path Setup saved (codex, cursor-agent, grok, copilot, goose, opencode: only for that agent's work)
NAMED_TOOLS = tuple(t for t in TOOLS if t != ANY_NAME)  # the ones Find them looks for, each by its name
HOMEBREW_DIRS = ["/opt/homebrew/bin", "/usr/local/bin"]  # Homebrew's, and where some installers put their programs
SYSTEM_DIRS = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]  # Apple's own programs, git from its command line tools


def tool_ok(name: str, path: object) -> TypeGuard[str]:
    """A saved path is the tool itself: an absolute path to a program with the tool's name.

    ANY_NAME's program has the name the person's own agent has, so any program counts for it.
    """
    return (
        isinstance(path, str)
        and os.path.isabs(path)
        and (name == ANY_NAME or os.path.basename(path) == name)
        and reads.is_file(path, "setup")
        and os.access(path, os.X_OK)
    )


# the step when gh isn't saved (rule 8): said by the receipt, the pilot check, the pilot report and a claim, each after
# what it couldn't do (outside the app with "In Shabash:" first). No full stop: the pilot check goes on ", then push..."
GH_UNSAVED_STEP = (
    "Open Settings → Advanced → Command-line tools and press Find them, or run `which gh` in Terminal and paste what it "
    "prints there. If it prints nothing, install gh first: brew install gh, then gh auth login"
)

# gh not found, said whole: by a press that needs it (srv_work.gh_missing, New session's Copilot cloud start)
GH_UNSAVED = f"Shabash doesn't know where gh is. {GH_UNSAVED_STEP}."

# claude not found where Shabash looks (rule 8): said by Bring main's fix and Resume in Terminal. No full stop
CLAUDE_UNSAVED = "Shabash doesn't know where `claude` is: Settings → Find them"
CODEX_UNSAVED = "Shabash doesn't know where `codex` is: Settings → Find them"  # the same, for a Codex cloud session

APPLE_GIT = "/usr/bin/git"  # Apple's: a stand-in that opens the command line tools' installer until they're there

# where Apple's developer tools put git: the command line tools, the Xcode xcode-select points at, Xcode itself
APPLE_TOOLS_GIT = (
    "/Library/Developer/CommandLineTools/usr/bin/git",
    "@xcode_select_link/usr/bin/git",
    "/Applications/Xcode.app/Contents/Developer/usr/bin/git",
)


def apple_tools() -> bool:
    """Whether Apple's command line tools or Xcode are installed, so its git is a real one.

    Without them /usr/bin/git isn't: it's their git that's looked for.

    The one check for it (the engine's notices use it too). Looked at by path only: running /usr/bin/git without them,
    or xcode-select, would open Apple's installer.
    """
    link = os.path.realpath("/var/db/xcode_select_link")
    return any(reads.is_file(p.replace("@xcode_select_link", link), "setup") for p in APPLE_TOOLS_GIT)


def runs_here(name: str, path: object) -> TypeGuard[str]:
    """Whether Shabash may start a tool at this path.

    It may at the tool itself (tool_ok), and never at Apple's /usr/bin/git before its tools are installed, saved or
    not (Find them on a Mac without them would have saved that stand-in).
    """
    return tool_ok(name, path) and (path != APPLE_GIT or apple_tools())


def pick_program(name: str, saved: dict[str, str]) -> str | None:
    """Return the one path Shabash runs a tool at, or None when there's none it may use.

    It's the one Setup saved (saved: name -> path, checked here with runs_here), else Apple's own (/usr/bin/git, only
    once its command line tools are installed).

    Never a name looked up on PATH.
    """
    p = saved.get(name)
    if p and runs_here(name, p):
        return p
    return next((q for q in (os.path.join(d, name) for d in SYSTEM_DIRS) if runs_here(name, q)), None)


_SAVED: _Saved = {}  # the settings file's signature and the tools it names: one entry, read again when it changes


def saved_paths() -> dict[str, str]:
    """Return the paths the settings file names for the programs Shabash runs, none checked yet.

    They're shabash.config.json → "tools", as it says now: read again only when the file changes.
    """
    p = os.path.join(flags.find_data_home(), "shabash.config.json")
    try:
        st = own.read_stat(p)
    except OSError:
        return {}  # no settings file yet: nothing saved
    sig = (p, st.st_mtime_ns, st.st_size, st.st_ino)
    if _SAVED.get("sig") != sig:
        t = (own.read_dict(p) or {}).get("tools")  # a settings file that doesn't read saved nothing
        _SAVED["sig"] = sig
        _SAVED["tools"] = {
            n: v for n, v in (t.items() if isinstance(t, dict) else []) if n in TOOLS and isinstance(v, str)
        }
    return _SAVED["tools"]


def saved_programs() -> dict[str, str]:
    """Return the paths Setup saved for the programs Shabash runs, leaving out any that's gone.

    They're those of TOOLS, such as claude, gh, git and codex (shabash.config.json → "tools"), as the settings file
    says
    now: only a program by that name that's still there counts.
    """
    return {n: v for n, v in saved_paths().items() if tool_ok(n, v)}


def absent_tool_notice(name: str, missing: bool) -> str:
    """Return the id of macfix's notice for a program Shabash has no path to run.

    missing: a path is saved and isn't that program any more ("gone"); otherwise none was ever saved ("none").
    macfix.find_tool_problems names its notice with it, and sources.setup_gaps points the GitHub gap at the same id."""
    return f"tool-{name}-{'gone' if missing else 'none'}"


def find_program(name: str) -> str | None:
    """Return the path Shabash runs a tool at, as the settings file says now, or None.

    pick_program picks it, None when there's none.

    Only this tool's saved path is looked at: every program Shabash runs asks here first, and a run of git that also
    checked gh, claude, codex and cursor-agent would make five looks a run, hundreds of thousands in a morning.
    """
    p = saved_paths().get(name)
    return pick_program(name, {name: p} if p else {})  # pick_program checks it's still that program (runs_here)


def list_agent_processes() -> frozenset[str]:
    """List the names a coding agent's process goes by.

    They're each profile's (procs), and the program's own name, at the path saved now, for the agent the person
    connected themselves (ANY_NAME). Read once for a whole list of processes, since each call reads the saved paths.
    """
    import agents  # lazy: start-up

    other = saved_paths().get(ANY_NAME)
    return frozenset((*agents.list_agent_processes(), *([os.path.basename(str(other))] if other else [])))


def require_program(name: str) -> str:
    """Return the path to run a tool at, or raise an error when there's none.

    It's for git or gh (or claude, codex), first in a command list: the one Setup saved, else Apple's own.

    Raises FileNotFoundError when there's neither, as starting a program that isn't there does, so a caller reads a
    missing program as "couldn't start" the same way it always has.
    """
    p = find_program(name)
    if p is None:
        import errno  # lazy: start-up

        raise FileNotFoundError(
            errno.ENOENT, f"{name} isn't saved in Setup (Find them) and isn't in {SYSTEM_DIRS[0]}", name
        )
    return p


def ask_git(
    root: str, *args: str, why: str | None, timeout: float, stdin: str | None = None, git: str | None = None
) -> subprocess.CompletedProcess[str] | None:
    """Run git in a folder and return the finished process, or None when it couldn't start or timed out.

    It's `git -C root args`, its output captured as text, recorded first (programruns.run_process). The exit code is the
    caller's to read. git: the program to run, else the one Setup saved (require_program, whose "not saved" error
    reads as couldn't start); stdin: text handed to git.
    """
    import subprocess  # lazy: start-up

    try:
        argv = [git if git is not None else require_program("git"), "-C", root, *args]
        return programruns.run_process(argv, why, capture_output=True, text=True, timeout=timeout, input=stdin)
    except (OSError, subprocess.TimeoutExpired):
        return None
