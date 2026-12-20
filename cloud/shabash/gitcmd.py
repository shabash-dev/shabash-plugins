"""Read the git steps in a shell command an agent ran.

One pattern each, shared by the hooks (plugin/hooks/after_tool.py and others) and the engine (gitsteps.py,
marks.py), so they never read one command two ways. Standalone (the standard library only): the hooks carry a
copy, made by mac/build.sh.
"""

from __future__ import annotations

import os, re

# a command that runs `git commit`: git, its own options (-C <dir>, -c <key=value>, --git-dir <p>, --no-pager), then
# commit as the subcommand. `git log --grep commit`, `git diff -- commit.py` and `git commit-tree` commit nothing
_VALUE = r"""(?:[^\s;&|'"]|'[^']*'|"[^"]*")+"""  # an option's value: plain, quoted, or both (user.name='A B')
# git's own options that take the next word as their value, as git reads them (git.c handle_options): every other
# option of git's is one word, its value after = where it takes one (`--git-dir=.git`, `--exec-path=…`). The one
# list every reader of a git step skips them by (git_args, _git), so none reads `git --work-tree w --git-dir w/.git
# commit` as anything but a commit
GIT_VALUED = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")


def _git(sub: str) -> re.Pattern[str]:
    """Build the pattern that finds a command running one git subcommand.

    It matches `git <sub>`: git, its own options (GIT_VALUED's with their next word), then sub as the subcommand.
    """
    option = (
        r"(?:" + "|".join(re.escape(o) for o in GIT_VALUED) + r")\s+" + _VALUE + r"|--?[\w.-]+(?:=" + _VALUE + r")?"
    )
    return re.compile(r"\bgit(?:\s+(?:" + option + r"))*\s+" + sub + r"(?![\w-])")


def git_args(words: list[str], here: str) -> tuple[list[str], str] | None:
    """Split a git command into its subcommand with arguments and the folder of the repo it works on.

    words are the command's own, wrappers such as `env` and VAR=value already off (cmdwords.plain). None when it
    isn't a git command, or names no subcommand. git's own options are passed over, GIT_VALUED's with their
    value. The folder: here after each -C, then the work tree --work-tree names, else the folder holding the
    `.git` --git-dir names (the repo whose index a commit takes), a relative one from the folder after every -C,
    wherever it stands among them, as git reads them (it keeps both as given and finds them once every -C has
    moved it). The one reading of a git step's words every hook shares.
    """
    if not words or words[0].rsplit("/", 1)[-1] != "git":
        return None
    rest, tree, gitdir = words[1:], None, None
    while rest and rest[0].startswith("-"):
        name, eq, value = rest[0].partition("=")
        if not eq and name in GIT_VALUED and len(rest) > 1:
            value = rest[1]
        if name == "-C" and not eq and len(rest) > 1:
            here = os.path.normpath(os.path.join(here, os.path.expanduser(value)))
        elif name == "--work-tree" and value:
            tree = value
        elif name == "--git-dir" and value:
            gitdir = value
        rest = rest[2:] if not eq and name in GIT_VALUED else rest[1:]
    tree, gitdir = (os.path.normpath(os.path.join(here, os.path.expanduser(x))) if x else x for x in (tree, gitdir))
    if tree is None and gitdir is not None:
        tree = os.path.dirname(gitdir) if os.path.basename(gitdir) == ".git" else gitdir
    return (rest, tree or here) if rest else None


COMMIT_CMD = _git("commit")
PUSH_CMD = _git("push")  # `git push`: sends a branch to the remote
_PUSH_SENDS_NONE = {"--delete", "-d", "--tags", "--all", "--mirror", "--branches"}  # no one branch's commit
# git push's options that take the next word as their value (`-o ci.skip`): neither is a refspec
PUSH_VALUED = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
UNREAD = "unread"  # read_pushed_branches: a refspec the shell makes ($VAR, $(...), backticks): unknowable which branch


def _without_redirects(words: list[str]) -> list[str]:
    """Drop the shell's redirects and the files they name from a command's words.

    They're `2>`, `> log` or `<in`, and none is a refspec.
    """
    out, target = [], False
    for w in words:
        if target:
            target = False  # the file a bare `>` sends to
            continue
        bare = w.lstrip("0123456789")
        if bare[:1] in ("<", ">"):
            target = bare.strip("<>&") == ""  # `>` or `2>` alone: the next word is its file
            continue
        out.append(w)
    return out


def read_pushed_branches(cmd: str, m: re.Match[str]) -> list[tuple[str, str]] | str | None:
    """List the branches a push sends and where each lands, or None when it names none.

    The push is the `git push` PUSH_CMD matched at m in cmd. Each is a (local branch or HEAD, the remote branch
    it lands on) pair from its refspecs (`origin feat`, `origin HEAD:main`, `+a:refs/heads/b`). None (`git push`,
    `git push -u origin`) means the branch checked out. [] for a push no one branch's checks run for (a delete,
    tags, --all). Read from the command's words up to the next ; & | or line; a redirect (`2>&1`, `> log`) isn't
    a refspec, and a refspec the shell makes (`$(...)`, `$VAR`, backticks) can't be read: UNREAD then, never a
    guess that it's the branch checked out.
    """
    words = _without_redirects(re.split(r"[;&|\n]", cmd[m.end() :], maxsplit=1)[0].split())
    if any(w in _PUSH_SENDS_NONE for w in words):
        return []
    args, value, remote = [], False, True  # remote: the first word left is the remote, unless --repo named it
    for w in words:
        if value:
            value = False
        elif w in PUSH_VALUED:
            value, remote = True, remote and w != "--repo"
        elif w.startswith("--repo="):
            remote = False
        elif not w.startswith("-"):
            args.append(w.strip("'\""))
    if any("$" in w or "`" in w for w in args):
        return UNREAD  # made by the shell: which branch went isn't in the text
    specs = args[1:] if remote else args
    if not specs:
        return None  # the remote alone, or nothing: the branch checked out
    out = []
    for spec in specs:
        spec = spec.lstrip("+")  # a force push (`+feat`, `+a:b`) sends the same branch
        src, _, dst = spec.partition(":") if ":" in spec else (spec, "", spec)
        src, dst = (x[len("refs/heads/") :] if x.startswith("refs/heads/") else x for x in (src, dst or src))
        if src:  # ":old" deletes old: nothing sent
            out.append((src, dst))
    return out


HEREDOC_WORD = re.compile(r"\w+")


def heredoc_word(cmd: str, q: int) -> re.Match[str] | None:
    """Find the word that ends a heredoc, or return None when no word follows.

    It's the word a `<<` at q names, as `<<-?\\s*['"]?(\\w+)` reads it: after an optional -, spaces or line breaks
    and an optional quote.
    """
    i = q + 2 + cmd.startswith("-", q + 2)
    while i < len(cmd) and cmd[i].isspace():
        i += 1
    i += i < len(cmd) and cmd[i] in "'\""
    return HEREDOC_WORD.match(cmd, i)
