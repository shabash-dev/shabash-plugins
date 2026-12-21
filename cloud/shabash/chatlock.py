"""What a session Shabash opened may not open or change, such as Claude Code's settings files.

Such a chat is known by its session ID (openedchats.is_ours). The settings files can hold tokens.

Refused here, by the hook before a tool runs (before_tool.py): Read and Grep of one, a search aimed at a folder of
them or at their names, an edit of one, and a shell command that reads one (cat, grep, head and the other readers
cmdwords knows). Sort with Claude's chat also opens with Claude Code's own --disallowedTools for them. A chat the
person started themselves is untouched.

A chat that copies a person's docs for Shabash may write only that copy (openedchats.only_file), since Shabash
never touches a person's files: an edit of any other file is refused, and its shell runs only commands that read
(SHELL_READS, _only_reads). What a command writes can't all be told from its words (a script, `for`, `git rm`), so
the ones let through are listed, never the ones refused.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Mapping

    from session_types import Event

import os
import re

import agentio, cmdwords, flags, openedchats, rulebook
from base import shorten_home_path  # paths as Shabash shows them: ~ for your home folder

REFUSED = (
    "Shabash opened this chat, and a chat Shabash opens never opens Claude Code's settings files ({}): they can hold "
    "tokens. Go on without it; the person can change them in a chat of their own."
)
COPY_ONLY = (
    "Shabash opened this chat to write one file, and it writes only that file (`{}`), never `{}`. Leave every other "
    "file as it is; the person can change files in a chat of their own."
)
SHELL_ONLY_READS = (
    "Shabash opened this chat to write one file, and its shell only reads: {}, with nothing sent to a file. Write that "
    "file (`{}`) with your edit tool, and leave every other file as it is."
)
# the shell commands a chat that writes one file (docs copied, a write-up) may run: none can write a file or run another command, whatever its
# options (so no find, sed, sort or rg)
SHELL_READS = ("cat", "cd", "diff", "echo", "grep", "head", "jq", "ls", "nl", "pwd", "stat", "tail", "wc")
QUIET = re.compile(r"(?:\d|&)?>\s*/dev/null(?![^\s;&|])|2>&1(?![^\s;&|])")  # output thrown away or joined: no file's
WRITES_OR_RUNS = re.compile(r"[<>`]|\$[(']")  # a redirection, or a command inside another
READS = ("Read", "Grep")  # the tools that show a file's contents, by the path they're given


def _managed() -> str:
    """Return the folder of the settings an IT team manages, in lower case.

    The disk ignores case, so the check does too. gitwho is imported here, not at the top: it's 680 lines, and this
    hook runs before every tool step, most of which name no file.
    """
    import gitallowed

    return os.path.dirname(gitallowed.MANAGED).lower()


def _resolved(path: str, cwd: str | None) -> str:
    """Return a path as the disk has it, with its links followed.

    It's taken from cwd when relative: its .. parts taken first (abspath), then its links followed.
    """
    return os.path.realpath(os.path.abspath(os.path.join(cwd or "", path)))


def _claude() -> str:
    """Claude Code's folder, the one chosen in Setup included, as the disk has it and lowercased."""
    return os.path.realpath(flags.claude_dir()).lower()


def _settings(path: str, cwd: str | None) -> str | None:
    """Return a Claude Code settings file's path as a person would name it, or None for any other file.

    It's one of yours, a repo's, or IT's managed ones.
    """
    p = _resolved(cmdwords.home_written(path), cwd)
    folder, name = os.path.split(p.lower())
    if re.match(r"settings(\.local)?\.json$", name) and (os.path.basename(folder) == ".claude" or folder == _claude()):
        return shorten_home_path(p)
    return p if p.lower().startswith(_managed() + os.sep) else None


def _folder(path: object, cwd: str | None) -> str | None:
    """Return the folder a search is aimed at when it holds Claude Code's settings files, or None.

    It's a folder that holds them by itself (a .claude folder, the one chosen in Setup, IT's), as a person would name
    it.

    A search of a whole repo isn't refused: it would stop a chat's ordinary searches, and its .claude folder is hidden
    from them.
    """
    if not isinstance(path, str) or not path:
        return None
    p = _resolved(os.path.expanduser(path), cwd)  # ~ only: a $HOME here is left as written
    return shorten_home_path(p) if os.path.basename(p) == ".claude" or p.lower() in (_managed(), _claude()) else None


def _named(glob: str) -> str | None:
    """A search pattern that picks Claude Code's settings files by name, as written; else None."""
    return glob if re.search(r"settings(\.local)?\.json|settings\*|managed-settings", glob) else None


def _only_reads(cmd: str) -> bool:
    """Whether a shell step only reads.

    Every command in it is one of SHELL_READS and none sends anything to a file.

    A > or ` inside quotes counts too: the step is refused, and the agent reads another way.
    """
    plain = QUIET.sub(" ", cmd)
    return not WRITES_OR_RUNS.search(plain) and all(w[0] in SHELL_READS for w in cmdwords.split(plain) if w)


def _not_the_copy(e: Event, tool: str, inp: Mapping[str, object], cwd: str | None) -> rulebook.Said | None:
    """Return the refusal of a step that does more than write the session's one file, or None.

    It's for a chat Shabash opened to write one file (docs copied, a write-up), and refuses an edit of any other file,
    or a shell step that does more than read. None for any other chat or step.
    """
    only = openedchats.only_file(agentio.session_id(e))
    if not only:
        return None
    import stepwrites

    copy = stepwrites.whole(only, cwd)
    if tool == "Bash":
        if _only_reads(str(inp.get("command") or "")):
            return None
        return rulebook.get_always_yes("R-docs-copy").refuse(
            SHELL_ONLY_READS.format(", ".join(SHELL_READS), shorten_home_path(copy))
        )
    for p in stepwrites.paths(tool, inp, cwd):
        if p != copy:
            return rulebook.get_always_yes("R-docs-copy").refuse(
                COPY_ONLY.format(shorten_home_path(copy), shorten_home_path(p))
            )
    return None


def _refuse_settings(name: str) -> rulebook.Said:
    """Return the refusal for a step that opens one of Claude Code's settings files."""
    return rulebook.get_always_yes("R-settings-files").refuse(REFUSED.format(name))


def refusal(e: Event, tool: str, inp: Mapping[str, object], cwd: str | None) -> rulebook.Said | None:
    """Say why a step is refused in a session Shabash opened, or None.

    None for another chat, or a step it may take.
    """
    if not openedchats.is_ours(agentio.session_id(e)):
        return None
    other = _not_the_copy(e, tool, inp, cwd)
    if other:
        return other
    if tool in READS:
        # Claude Code names the file as file_path (Read) or path (Grep); Cursor's read tools as target_file
        p = inp.get("file_path") or inp.get("path") or inp.get("target_file")
        s = _settings(p, cwd) if isinstance(p, str) and p else None
        s = s or (_folder(p, cwd) if tool == "Grep" else None) or _named(str(inp.get("glob") or ""))
        if s:
            return _refuse_settings(s)
    if tool in agentio.EDITS:
        for p in agentio.edited_paths(tool, inp):
            s = _settings(p, cwd)
            if s:
                return _refuse_settings(s)
    if tool == "Bash" and inp.get("command"):
        for w in cmdwords.commands(str(inp["command"])):
            for a in cmdwords.files_read(w):
                a = re.sub(r"^['\"]|['\"]$", "", a)
                s = _settings(a, cwd) or _folder(a, cwd) or _named(a)
                if s:
                    return _refuse_settings(s)
    return None
