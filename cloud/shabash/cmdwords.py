"""Read a shell command the way Shabash's hook before a tool runs needs it.

before_tool.py is that hook. It gets the commands a line runs (commands), the files each writes to (targets)
and the files each reads (files_read).

The lock on chats Shabash opened (chatlock.py) and the commit checks' file (repochoices.json, before_tool.py) read
commands through it.
"""

from __future__ import annotations

import os, re
import shwords  # a command's words as shlex reads them (a copy of the engine's)
from gitcmd import GIT_VALUED  # git's own options that take the next word: one list for every reader

TYPE_CHECKING = False  # typing is for the type checker only: this loads on a step before it runs
if TYPE_CHECKING:
    from typing import Sequence


# what runs the command after it, with each one's options that take the next word (env -i takes none, stdbuf's -i does)
WRAPPERS: dict[str, tuple[str, ...]] = {
    "env": ("-u", "-C", "-P"),
    "command": (),
    "builtin": (),
    "exec": ("-a",),
    "time": ("-f", "-o"),
    "timeout": ("-k", "-s", "--kill-after", "--signal"),
    "nohup": (),
    "nice": ("-n",),
    "sudo": ("-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t"),
    "doas": ("-u", "-C"),
    "caffeinate": ("-t", "-w"),
    "stdbuf": ("-i", "-o", "-e"),
    "xargs": ("-I", "-J", "-L", "-n", "-P", "-R", "-S", "-s", "-E", "-d", "-a"),
    "npx": (),
    "pnpx": (),
    "bunx": (),
}


def split(cmd: str) -> list[list[str]]:
    """The simple commands in a command line, as word lists, split on ; && || | & outside quotes, per line."""
    return [w for w in _split(cmd)[0] if w]


def split_joined(cmd: str) -> tuple[list[list[str]], list[str]]:
    """Split a command line into its commands and what joins each to the next.

    The commands are split's, an empty one kept, and a new line joins as `;`: enough to write the command line
    again (restpr.as_gh).
    """
    return _split(cmd)


def chained(cmd: str) -> bool:
    """Whether a command line's exit code is 0 only when every one of its commands passed.

    That's so for simple commands joined by `&&` alone (a leading `cd <dir> &&` too).

    False for a pipe, `;`, `||`, `&`, a second line, a heredoc, a `!` in front, a function or a subshell, where a
    failed command can leave 0; for a command run inside another's words (`$(...)`, backquotes, `<(...)`), whose exit
    code is the outer command's; for a command line handed to a shell or `eval` as text, which isn't read here; and
    for no command.
    """
    if without_heredocs(cmd) != cmd or SUBSTITUTED.search(cmd):
        return False
    found, joins = _split(cmd)
    whole = all(w and w[0] != "!" and _inner_command(strip(w)) == strip(w) for w in found)
    as_text = any(shell_c(strip(w)) is not None or strip(w)[:1] == ["eval"] for w in found)
    return bool(found) and whole and not as_text and all(j == "&&" for j in joins)


# a command run inside another's words, or as a file it reads or writes: $(...), `...`, <(...), >(...)
SUBSTITUTED = re.compile(r"`|\$\(|[<>]\(")


def runs(cmd: str) -> list[tuple[int, int, str]]:
    """List the outermost command substitutions a command line runs, with where each starts and ends.

    Each $(...) and `...` is given as (where it starts, where it ends, the command line inside it).

    Its own quotes, parentheses, comments and case patterns are read, so a ) in one doesn't end it; none in single
    quotes. One that doesn't close is text, and those inside it are given. The line is read once, however many are
    open: a hook has 5 seconds.
    """
    out: list[tuple[int, int, str]] = []
    opened: list[_Open] = []  # the $(...) and "..." being read, the innermost last
    i = 0
    while i < len(cmd):
        ch, top = cmd[i], opened[-1] if opened else None
        if top and not top.quoted and ch not in "\\$`\"'":
            i, closed = top.read(cmd, i)
            if closed:
                del out[top.before :]  # those inside it are its own
                out.append((top.start, i, cmd[top.start + 2 : i - 1]))
                opened.pop()
            continue
        if top and cmd[i : i + 2] != "\\\n":
            top.in_word()
        end = _ticks_end(cmd, i) if ch == "`" else 0
        if end:
            out.append((i, end, cmd[i + 1 : end - 1]))
            i = end
        elif cmd.startswith("$(", i):
            opened.append(_Open(i, len(out), quoted=False))
            i += 2
        elif ch == "'" and not (top and top.quoted):
            i = cmd.find("'", i + 1) + 1 or len(cmd)
        else:
            if ch == '"' and top and top.quoted:
                opened.pop()
            elif ch == '"':
                opened.append(_Open(i, len(out), quoted=True))
            i += 2 if ch == "\\" else 1
    return out


def _ticks_end(cmd: str, i: int) -> int:
    """Return where the backquoted command that starts at a position ends, or 0 when it doesn't.

    i is where its first ` is.
    """
    i += 1
    while i < len(cmd) and cmd[i] != "`":
        i += 2 if cmd[i] == "\\" else 1
    return i + 1 if i < len(cmd) else 0


# a shell's own words where a command starts: a case's two, and those a command follows
OWN = re.compile(r"(?:(case|esac)|do|then|else|elif|if|while|until)(?![^\s;&|()])")


class _Open:
    """A command substitution or double-quoted text still open while a command line is read.

    It's a $(...) or "..." that runs is inside of: where it starts, how many runs were found before it, and, for
    a $(...), its open parentheses and cases and whether the next character starts a word, and that word a
    command.
    """

    def __init__(self, start: int, before: int, quoted: bool) -> None:
        self.start, self.before, self.quoted = start, before, quoted
        self.parens = self.cases = 0
        self.fresh = self.command = True

    def in_word(self) -> None:
        self.command = self.command and not self.fresh
        self.fresh = False

    def read(self, cmd: str, i: int) -> tuple[int, bool]:
        """Read one piece of a command substitution and say whether it closes there.

        Gives (where to read on from after what's at i, whether it closes this $(...)).
        """
        ch = cmd[i]
        if self.fresh and ch == "#":
            end = cmd.find("\n", i)
            return (len(cmd) if end < 0 else end), False
        if ch == ")" and not self.parens and not self.cases:
            return i + 1, True
        if ch in "\n;&|()":
            # a ) with no ( open ends a case's pattern
            self.parens = max(0, self.parens + (ch == "(") - (ch == ")"))
            self.fresh = self.command = True
            return i + 1, False
        if ch.isspace():
            self.command = self.command and self.fresh
            self.fresh = True
            return i + 1, False
        own = OWN.match(cmd, i) if self.fresh and self.command else None
        if own and own[1]:
            self.cases = max(0, self.cases + (1 if own[1] == "case" else -1))
        if own and own[1] or not own and not (self.fresh and ch in "!{"):
            self.in_word()  # else still fresh: the command is next
        return own.end() if own else i + 1, False


def uncommented(cmd: str) -> str:
    """Return a command line without its comments.

    Each goes from a # that starts a word, outside quotes, to the end of its line.

    A # inside a word (fix#3, ${URL##*/}) is the word's own, where shlex ends the line at it.
    """
    out: list[str] = []
    q, i = "", 0
    inside = False  # in a word: an escaped space is the word's own, and a \ at a line's end is nothing
    while i < len(cmd):
        ch = cmd[i]
        if q != "'" and ch == "\\":
            out.append(cmd[i : i + 2])
            inside = inside or cmd[i + 1 : i + 2] != "\n"
            i += 2
            continue
        if not q and ch == "#" and not inside:
            end = cmd.find("\n", i)
            i = len(cmd) if end < 0 else end
            continue
        if ch == q:
            q = ""
        elif not q and ch in "'\"":
            q = ch
        out.append(ch)
        inside = bool(q) or ch not in " \t\r\n;&|()"
        i += 1
    return "".join(out)


def _split(cmd: str) -> tuple[list[list[str]], list[str]]:
    """Split a command line into each command's words and the operators between them.

    The commands are split's, an empty one kept, and each operator is as it's written (`;` for a new line).
    """
    cmd = uncommented(cmd)  # before a new line is written as `;`, where a comment would take the lines after it too
    out: list[list[str]]
    joins: list[str] = []
    text: list[str]
    out, q, text = [], None, []
    for i, ch in enumerate(cmd):
        if q:
            if ch == q and (q == "'" or cmd[i - 1] != "\\"):
                q = None
        elif ch in "'\"" and (i == 0 or cmd[i - 1] != "\\"):
            q = ch
        elif ch == "\n":
            ch = " " if text and text[-1] == "\\" else ";"
            if ch == " ":
                text.pop()
        text.append(ch)
    whole = "".join(text)
    parts = [whole] if q is None else None  # an unclosed quote: fall back to one line at a time
    for n, line in enumerate(parts or cmd.split("\n")):
        joins += [";"] if n else []
        try:
            toks = shwords.split_words(uncommented(line), ";&|")
        except ValueError:  # a quote that doesn't close, or a backslash at the end: split on the operators by hand
            toks = re.sub(r"(;|&&|\|\||\||&)", r" \1 ", line.replace('"', " ").replace("'", " ")).split()
        cur: list[str] = []
        glue = False  # the next word belongs to the redirection before it (2>&1, >&2)
        for i, t in enumerate(toks):
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            if glue:
                cur[-1] += t
                glue = False
            elif t == "&" and cur and cur[-1].endswith(">"):  # 2>&1, >&2: one redirection, not a command sent off
                cur[-1] += t
                glue = bool(nxt) and not set(nxt) <= set(";&|")
            elif t == "&" and nxt.startswith(">"):  # &>file, &>> file: both outputs to a file
                cur.append(t)
                glue = True
            elif t and set(t) <= set(";&|"):
                out.append(cur)
                joins.append(t)
                cur = []
            else:
                cur.append(t)
        out.append(cur)
    return out, joins


REDIRECT = re.compile(r"(\d*|&)(>>|>\||>&|>|<<<|<&|<>|<)")  # a redirection's operator, its file descriptor before it


def plain(w: Sequence[str]) -> list[str]:
    """Return a command's words without its redirections, as the program itself is given them.

    Redirections are 2>&1, > out.txt, 2>/dev/null, &> log, < in. The hooks that read a command's arguments read
    what's left (whogate.commands_in).
    """
    out: list[str] = []
    skip = False
    for t in w:
        if skip:
            skip = False
            continue
        m = REDIRECT.match(t)
        if m and m.end() == len(t):  # the operator alone: its file is the next word
            skip = True
        elif not m:
            out.append(t)
    return out


def strip(w: Sequence[str]) -> list[str]:
    """Take wrappers off a command: VAR=x, env -u X, timeout 60, command, sudo, npx... so git is git."""
    w = list(w)
    while w:
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\+?=.*", w[0]):
            w = w[1:]
            continue
        b = os.path.basename(w[0])
        if b == "env" and len(w) == 1:
            break  # env on its own prints everything
        if b in WRAPPERS:
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[2:] if w[0] in WRAPPERS[b] and len(w) > 1 else w[1:]
            if b == "timeout" and w and re.fullmatch(r"[\d.]+[smhd]?", w[0]):
                w = w[1:]
            continue
        break
    return w


def _redirected(w: list[str]) -> list[str]:
    """List the files a command's redirects write, never the null device.

    They're found in the command's words after shlex: an operator alone with its file the next word (`> f`, `>>
    f`, `>| f`, `&> f`, and a numbered one, `2> err`), or joined to it (`>f`). The null device is /dev/null.
    """
    out: list[str] = []
    for i, t in enumerate(w):
        if re.fullmatch(r"(?:\d|&)?>(?:>|\|)?", t) and i + 1 < len(w) and w[i + 1] != "/dev/null":
            out.append(w[i + 1])
        m = re.fullmatch(r"(?:\d|&)?(>{1,2})([^&>].*)", t)
        if m and m.group(2) != "/dev/null":
            out.append(m.group(2))
    return out


def _sed_files(rest: list[str]) -> list[str]:
    """List the files an in-place sed edits.

    They're read from the words of `sed -i` after `sed`: never the editing script (the first argument, or what
    follows -e/-f), nor macOS's -i ''.
    """
    out: list[str] = []
    given = any(t in ("-e", "-f", "--expression", "--file") for t in rest)
    skip = seen = False
    for t in rest:
        if skip:
            skip = False
            continue
        if t in ("-e", "-f", "--expression", "--file"):
            skip = True
            continue
        if t.startswith("-") or t == "":
            continue
        if not given and not seen:
            seen = True
            continue
        out.append(t)
    return out


def targets(w: list[str]) -> list[str]:
    """Each file a command writes, moves or deletes."""
    out = _redirected(w)
    w = plain(w)  # the program's own words: a redirection's file (`tee t.md < in`, `cp a b > log`) is none of them
    if not w:
        return out
    cmd = os.path.basename(w[0])
    rest = w[1:]
    args = [a for a in rest if not a.startswith("-")]
    flags = [a for a in rest if a.startswith("-")]
    if cmd == "tee":
        out += args
    elif cmd == "sed" and any(a.startswith("-i") or a == "--in-place" for a in flags):
        out += _sed_files(rest)
    elif cmd == "perl" and any(re.fullmatch(r"-\w*i\w*", a) for a in flags):
        out += [a for a in args if not re.search(r"[;{}$]|^s/|^y/", a)]
    elif cmd in ("awk", "gawk") and "inplace" in rest:
        out += args[-1:]
    elif cmd in ("ed", "ex", "patch", "truncate", "shred", "unlink", "touch", "chmod", "chown"):
        out += [a for a in args if not a.startswith("+")]
    elif cmd in ("cp", "ln", "install", "rsync") and args:
        out.append(args[-1])
    elif cmd == "mv" and args:
        out += args  # both ends: moving a file away changes it too
    elif cmd in ("rm", "rmdir"):
        out += args
    elif cmd == "dd":
        out += [a[3:] for a in rest if a.startswith("of=")]
    elif cmd == "git" and len(w) > 2:
        out += _git_writes(rest)
    return out


def _git_writes(words: list[str]) -> list[str]:
    """List the files a git command writes back from git's own copy.

    words are the command's after `git`, and each file is in the folder its `-C`s go to (`git -C web restore
    app.py` names web/app.py): `git restore`'s every word but its options (`git restore app.py`), and `git
    checkout`'s only after `--` or with --source (`git checkout main` is a branch). `git restore --staged`
    without --worktree writes git's index alone, never a file.

    --git-dir and --work-tree are passed over: what they name is git's own folder, and a file is still named from the
    folder the command runs in.
    """
    at, i = "", 0
    while i < len(words) and words[i].startswith("-"):
        if words[i] == "-C" and i + 1 < len(words):
            at = os.path.join(at, words[i + 1])  # each -C from the one before it, as git reads them
        i += 2 if words[i] in GIT_VALUED else 1
    rest = words[i:]
    return [os.path.join(at, f) if at else f for f in _git_files(rest[0], rest)] if rest else []


def _git_files(sub: str, rest: list[str]) -> list[str]:
    """List the files one git command writes back, as its own words name them.

    It's _git_writes' answer before any `-C`. rest: the words from the command's name.
    """
    args = [a for a in rest if not a.startswith("-")]
    if sub == "restore":
        given = rest[: rest.index("--")] if "--" in rest else rest
        if any(a in ("--staged", "-S") for a in given) and not any(a in ("--worktree", "-W") for a in given):
            return []
        return rest[rest.index("--") + 1 :] if "--" in rest else _restored(rest[1:])
    if sub == "checkout" and ("--" in rest or any(a.startswith("--source") for a in rest)):
        return rest[rest.index("--") + 1 :] if "--" in rest else [a for a in args[1:] if a != "checkout"]
    return []


def _restored(words: list[str]) -> list[str]:
    """List the files a git restore names when no double dash marks where they start.

    words are the ones after `restore`: each is a file but an option and the tree that -s or --source takes as
    its next word.
    """
    out: list[str] = []
    skip = False
    for a in words:
        if skip or a.startswith("-"):
            skip = not skip and a in ("-s", "--source")
            continue
        out.append(a)
    return out


SHELLS = ("bash", "sh", "zsh")  # what runs the command its -c names (shell_c)
HOME_VAR = re.compile(r"\$\{?HOME\}?")  # the home folder as a variable in a path: $HOME or ${HOME}


def home_written(path: str) -> str:
    """Write out the home folder in a path, as the shell would read it.

    That's its $HOME, ${HOME} and leading ~.
    """
    return os.path.expanduser(HOME_VAR.sub(lambda _m: os.path.expanduser("~"), path))


def shell_c(w: list[str]) -> str | None:
    """Return the command line a shell is told to run as text, or None when the words aren't that.

    It's what a shell's -c runs (`bash -c '<this>'`).

    Each caller (whogate, mergeroutes, commitchecks) reads it the way it reads the outer line.
    """
    if w and w[0].rsplit("/", 1)[-1] in SHELLS and "-c" in w[:-1]:
        return w[w.index("-c") + 1]
    return None


WITH_C = re.compile(r"-[a-zA-Z]*c[a-zA-Z]*")  # a shell's short flags with -c among them: -c, -lc, -ec


def handed(words: list[str]) -> str | None:
    """Return the command line handed as text to a shell or to eval, else None.

    A shell takes it as `bash -c`, `bash -lc` or `bash -e -c`.
    """
    if words[:1] == ["eval"]:
        return " ".join(words[1:])
    if not words or words[0].rsplit("/", 1)[-1] not in SHELLS:
        return None
    at = next((i for i, w in enumerate(words) if i and WITH_C.fullmatch(w)), None)
    return None if at is None else next((w for w in words[at + 1 :] if not w.startswith("-")), None)


# a shell's own words before the command they run
BEFORE = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "("}


def led(words: list[str]) -> list[str]:
    """Return a command's words without the shell's own words before it.

    `then gh pr merge 5` and `case x in x) gh pr merge 5` both give `gh pr merge 5`.
    """
    if words[:1] == ["case"] and "in" in words:
        words = words[words.index("in") + 1 :]
    while words and (words[0] in BEFORE or words[0].endswith(")")):  # x) starts a case's command
        words = strip(words[1:])
    return words


# <<E, <<-E or <<'E', never the <<< before a word given as input
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][\w-]*)\2")


def without_heredocs(cmd: str) -> str:
    """The command with each heredoc's body taken out, so a body's lines aren't read as commands."""
    lines, out, i = cmd.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            while i < len(lines) and lines[i].strip() != m.group(3):
                i += 1
            i += 1
    return "\n".join(out)


def commands(cmd: str) -> list[list[str]]:
    """List each simple command a command line runs, as its words.

    Heredoc bodies are out, it's split on ; && || | &, wrappers are off, and the command inside a function or
    subshell is given; an empty one is left out.
    """
    out = []
    for w0 in split(without_heredocs(cmd)):
        w = _inner_command(strip(w0))
        if w:
            out.append(w)
    return out


def _inner_command(w: list[str]) -> list[str]:
    """Return the command a word list really runs, from inside a function definition or a subshell.

    Such as q(){ curl ...; function q { ...; (cd site && ...). Wrappers are taken off again (strip); empty when
    nothing's left.
    """
    while w:
        if w[0] == "function":
            w = w[2:]
        elif re.fullmatch(r"[\w-]+\(\)\{?|\{|\(+", w[0]):
            w = w[1:]
        elif re.fullmatch(r"\(+[^()]+", w[0]):
            w = [w[0].lstrip("(")] + w[1:]
        else:
            break
    if w and w[-1].endswith((")", "}")) and w[-1].count(")") + w[-1].count("}") > w[-1].count("(") + w[-1].count("{"):
        w = w[:-1] + [w[-1][:-1]]
    return strip(w) if w else w


# the commands that print or send a file's contents
READERS = {
    "cat",
    "less",
    "more",
    "head",
    "tail",
    "bat",
    "grep",
    "rg",
    "ag",
    "awk",
    "strings",
    "xxd",
    "od",
    "base64",
    "nl",
    "sort",
    "uniq",
    "jq",
    "yq",
    "diff",
    "scp",
    "open",
    "pbcopy",
    "sed",
    "cut",
    "tr",
    "wc",
    "hexdump",
    "view",
    "vim",
    "nano",
    "code",
}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "awk", "jq", "yq"}
GLUED_E = re.compile(r"-[a-zA-Z]*?e(.*)$")  # -e in a cluster of short flags (-ie PAT, -ecLIENT): the pattern follows it


def files_read(w: list[str]) -> list[str]:
    """Files a command reads, including git show REV:path and git diff -- path."""
    if not w:
        return []
    cmd, rest = os.path.basename(w[0]), w[1:]
    got = [w[i + 1] for i, t in enumerate(w[:-1]) if t == "<"]
    if cmd in READERS:
        pos = [a for a in rest if not a.startswith("-")]
        if cmd in PATTERN_FIRST and not any(
            a in ("-e", "-f", "--regexp", "--file")
            or a.startswith(("--regexp=", "--file="))
            or cmd in ("grep", "egrep", "fgrep", "rg")
            and GLUED_E.match(a)
            for a in rest
        ):
            pos = pos[1:]
        got += pos
    if cmd == "git" and rest[:1] == ["show"]:
        got += [a.split(":", 1)[1] for a in rest if ":" in a]
    if cmd == "git" and rest[:1] in (["diff"], ["log"]) and "--" in rest:
        got += rest[rest.index("--") + 1 :]
    return got
