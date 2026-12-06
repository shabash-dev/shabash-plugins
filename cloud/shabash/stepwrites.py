"""The files a step an agent is about to take writes, as the step names them: an edit tool's (agentio.edited_paths), or
a shell step's targets (cmdwords.targets: a redirect, tee, sed -i, cp, mv, rm). The holds that refuse the write of a
file read them here: before_tool's, for the person's own files of choices, Claude Code's chat records and the three
files Shabash writes from a thread's record. Not seen: a file named through a glob, or written by a program the step
runs (python3 -c)."""

from __future__ import annotations

import os

TYPE_CHECKING = False  # typing is for the type checker only: this runs on every step an agent takes
if TYPE_CHECKING:
    from typing import Iterator, Mapping

import agentio  # every agent's edit tools, and the files each names


def written(tool: str, inp: Mapping[str, object]) -> list[str]:
    """Each path the step names as one it writes, as written there: quoted, with ~ or a variable, from its folder."""
    if tool in agentio.EDITS:
        return agentio.edited_paths(tool, inp)
    cmd = inp.get("command") if tool == "Bash" else None
    if not isinstance(cmd, str):
        return []
    import cmdwords

    return [p for w in cmdwords.commands(cmd) for p in cmdwords.targets(w)]


def whole(path: str, cwd: str | None) -> str:
    """A path as a step names it, made whole: its quotes off, ~ and $HOME written out, from the step's folder, and
    every link in it followed."""
    import cmdwords

    return os.path.realpath(os.path.join(cwd or "", cmdwords.home_written(path.strip("\"'"))))


CD_OPTIONS = ("-P", "-L", "-e", "-@")  # what cd takes before its folder; none changes which folder it goes to


def cd_folder(words: list[str]) -> str | None:
    """The folder a `cd` command's words go to (`cd x`, `cd -P x`, `cd -- x`), else None: not a cd, or one with no
    folder or more than one (`cd` alone goes home, which a hook doesn't read)."""
    if not words or words[0] != "cd":
        return None
    rest = words[1:]
    while rest and rest[0] in CD_OPTIONS:
        rest = rest[1:]
    if rest[:1] == ["--"]:
        rest = rest[1:]
    return rest[0] if len(rest) == 1 else None


def commands_in(cmd: str, cwd: str, depth: int = 0) -> Iterator[tuple[list[str], str]]:
    """Each simple command a command line runs, as (its words, the folder it runs in: the last `cd <folder>` before it,
    else cwd), the shell of a `bash -c` and then what it runs, a few levels deep: the one way a hook reads where a
    step runs (whogate's, after_tool's and paths'; the cloud hook's commandsIn reads it the same). A `cd` whose folder
    its words don't give (`cd -`, a variable) moves it nowhere that's there."""
    import cmdwords

    here = cwd
    for words in cmdwords.commands(cmd):
        inner = cmdwords.shell_c(words)
        folder = cd_folder(words)
        if folder is not None:
            here = os.path.normpath(os.path.join(here, cmdwords.home_written(folder)))
        elif inner is not None:
            yield words, here  # the shell itself: its own redirections (`bash -c '…' > f`) write where it runs
            if depth < 3:
                yield from commands_in(inner, here, depth + 1)
        else:
            yield words, here


def paths(tool: str, inp: Mapping[str, object], cwd: str | None) -> list[str]:
    """Each file the step writes, whole: a shell step's from the folder each command runs in (commands_in), so
    `cd ~/.shabash/checklists/web && sed -i … thread-x.md` names the list, and so does that line inside `bash -c`."""
    cmd = inp.get("command") if tool == "Bash" else None
    if not isinstance(cmd, str):
        return [whole(p, cwd) for p in written(tool, inp)]
    import cmdwords

    return [whole(p, here) for w, here in commands_in(cmd, cwd or "") for p in cmdwords.targets(w)]
