"""In a chat Shabash opened (openedchats.is_ours, by its session ID), Claude may not open a Claude Code settings file:
they can hold tokens (Robin, 3 Nov for Sort with Claude, 4 Nov for every chat Shabash opens). Refused here, by the
hook before a tool runs (before_tool.py): Read and Grep of one, a search aimed at a folder of them or at their names,
an edit of one, and a shell command that reads one (cat, grep, head and the other readers cmdwords knows). Sort with
Claude's chat also opens with Claude Code's own --disallowedTools for them. A chat the person started themselves is
untouched.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Mapping

    from session_types import Event

import os
import re

import agentio, cmdwords, openedchats, rulebook
from base import tilde  # paths as Shabash shows them: ~ for your home folder

REFUSED = (
    "Shabash opened this chat, and a chat Shabash opens never opens Claude Code's settings files ({}): they can hold "
    "tokens. Go on without it; the person can change them in a chat of their own."
)
READS = ("Read", "Grep")  # the tools that show a file's contents, by the path they're given


def _managed() -> str:
    """IT's managed settings folder, lowercased (the disk ignores case, so the check does too). gitwho is imported
    here, not at the top: it's 680 lines, and this hook runs before every tool step, most of which name no file."""
    import gitwho

    return os.path.dirname(gitwho.MANAGED).lower()


def _resolved(path: str, cwd: str | None) -> str:
    """path as the disk has it, from cwd when relative: its .. parts taken first (abspath), then its links followed."""
    return os.path.realpath(os.path.abspath(os.path.join(cwd or "", path)))


def _settings(path: str, cwd: str | None) -> str | None:
    """A Claude Code settings file (yours, a repo's, or IT's managed ones), as a person would name it; else None."""
    p = _resolved(cmdwords.home_written(path), cwd)
    if re.search(r"/\.claude/settings(\.local)?\.json$", p.lower()):
        return tilde(p)
    return p if p.lower().startswith(_managed() + os.sep) else None


def _folder(path: object, cwd: str | None) -> str | None:
    """A folder that holds Claude Code's settings files by itself (a .claude folder, ~/.claude, IT's managed folder),
    as a person would name it, when a search is aimed at it; else None. A search of a whole repo isn't refused: it would
    stop a chat's ordinary searches, and its .claude folder is hidden from them."""
    if not isinstance(path, str) or not path:
        return None
    p = _resolved(os.path.expanduser(path), cwd)  # ~ only: a $HOME here is left as written
    return tilde(p) if os.path.basename(p) == ".claude" or p.lower() == _managed() else None


def _named(glob: str) -> str | None:
    """A search pattern that picks Claude Code's settings files by name, as written; else None."""
    return glob if re.search(r"settings(\.local)?\.json|settings\*|managed-settings", glob) else None


def refusal(e: Event, tool: str, inp: Mapping[str, object], cwd: str | None) -> rulebook.Said | None:
    """Why this step is refused in a chat Shabash opened, or None (another chat, or not a settings file)."""
    if not openedchats.is_ours(agentio.session_id(e)):
        return None
    if tool in READS:
        # Claude Code names the file as file_path (Read) or path (Grep); Cursor's read tools as target_file
        p = inp.get("file_path") or inp.get("path") or inp.get("target_file")
        s = _settings(p, cwd) if isinstance(p, str) and p else None
        s = s or (_folder(p, cwd) if tool == "Grep" else None) or _named(str(inp.get("glob") or ""))
        if s:
            return rulebook.held("R-settings-files", REFUSED.format(s))
    if tool in agentio.EDITS:
        for p in agentio.edited_paths(tool, inp):
            s = _settings(p, cwd)
            if s:
                return rulebook.held("R-settings-files", REFUSED.format(s))
    if tool == "Bash" and inp.get("command"):
        for w in cmdwords.commands(str(inp["command"])):
            for a in cmdwords.files_read(w):
                a = re.sub(r"^['\"]|['\"]$", "", a)
                s = _settings(a, cwd) or _folder(a, cwd) or _named(a)
                if s:
                    return rulebook.held("R-settings-files", REFUSED.format(s))
    return None
