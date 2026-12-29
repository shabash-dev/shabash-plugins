"""Read a shell command line by the shell's own rules, into the steps it runs.

Those rules cover its quotes, $(...), heredocs, subshells, ifs and loops.

read_steps() gives what it runs in order, for a hold that has to know each command and the folder it runs in (ghsteps.py),
and for the jobs a command leaves running (bgjobs.py).
It runs nothing and reads no file. The line is read once, left to right: a hook has 5 seconds.
"""

from __future__ import annotations

import re

TYPE_CHECKING = False  # typing is for the type checker only: this loads on a step before it runs
if TYPE_CHECKING:
    from typing import Literal

    Kind = Literal["run", "sub", "maybe", "group", "else", "end"]

ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")
REDIRECT = re.compile(r"(?:\d*|&)(?:>>|>\||>&|>|<<<|<&|<>|<)")
JOINS = re.compile(r";;&|;;|;&|&&|\|\||\|&|[;&|]")
CASE_ENDS = (";;", ";&", ";;&")
NO_ARGUMENTS = re.compile(r"\([ \t]*\)")  # after a function's name
HEREDOC = re.compile(r"\d{0,4}<<(?!<)(-?)[ \t]*")
OPENS = ("if", "while", "until", "for", "select", "case")  # what's inside may not run
CLOSES = ("fi", "done", "esac")
BEFORE = ("then", "do", "!", "coproc")  # the shell's words a command follows
RUN_IN_FOR = re.compile(r"\$\([^(]|`|[\n'\"]")  # what a for ((...)) that's only arithmetic doesn't hold
# nor any other sum: ((gh pr merge 5)) is two subshells
RUN_IN_SUM = re.compile(r"\$\([^(]|`|[\n'\";]|[a-z][ \t]+[\w-]")
DEEPEST = 20  # $(...) and ( inside each other


class Unread(Exception):
    """Raised for a command line that can't be read.

    It's one the shell couldn't read either (a quote that doesn't close), or one nested past DEEPEST.
    """


class Word:
    """One word of a command, as the program is given it.

    What only the shell knows is left as it's written ($n, $(cat n)). It also holds what each $(...), `...` and
    <(...) in it runs, and whether any of it was in quotes.
    """

    __slots__ = ("token", "runs", "quoted")

    def __init__(self) -> None:
        self.token, self.quoted = "", False
        self.runs: list[list[Step]] = []


class Step:
    """One thing a command line does, such as run a command or start a subshell.

    Its kind: "run" a command (its words, redirections out), start a "sub"shell, a { "group" or something that
    may not run ("maybe": an if, a loop, a case, a function), go to its other part ("else"), or "end" it. join:
    what joins it to the one before (&&, ||, |, &; ";" for a new line). ended: the operator written after it ("&"
    for a job in the background), "" when a new line or the text's end is. docs: the text it's given as input, by a
    heredoc or <<<. files: those its output goes to. reads: those its input comes from.

    A function's "maybe" has its name as its word, and a for's words are given as its variable's values (n=5).
    """

    __slots__ = ("kind", "words", "docs", "files", "reads", "join", "ended")

    def __init__(self, kind: Kind, join: str = ";") -> None:
        self.kind, self.join, self.ended = kind, join, ""
        self.words: list[Word] = []
        self.docs: list[Word] = []
        self.files: list[str] = []
        self.reads: list[str] = []


def read_steps(line: str) -> list[Step]:
    """List what a command line runs, in order. Unread when the shell couldn't read it."""
    r = _Reader(line)
    out = r.steps(0)
    if r.i < len(line):
        raise Unread
    return out


class _Reading:
    """How far a line has been read: its steps so far, and what's open."""

    __slots__ = ("out", "opened", "cur", "last", "join", "function")

    def __init__(self) -> None:
        self.out: list[Step] = []
        self.opened: list[str] = []  # each if, loop, case, function, group and subshell being read, the innermost last
        self.cur: Step | None = None  # the command being read
        self.last: Step | None = None  # what a redirection after a ) or a done is given to
        self.join = ";"
        self.function: Word | None = None  # a function's name just read: its body is next

    def new_line(self) -> None:
        if self.cur is not None or self.last is not None:
            self.join = ";"  # a line that ends in &&, || or | goes on to the next instead
        self.cur = self.last = None

    def close(self, name: str) -> None:
        if self.opened[-1:] != [name]:
            raise Unread
        self.opened.pop()
        self.cur, self.last = None, Step("end")
        self.out.append(self.last)

    def start(self) -> Step:
        self.cur = Step("run", self.join)
        self.out.append(self.cur)
        return self.cur

    def add(self, w: Word) -> None:
        (self.cur or self.start()).words.append(w)


class _Reader:
    def __init__(self, s: str, deep: int = 0) -> None:
        self.s, self.i, self.deep = s, 0, deep  # deep: how many $(...) this text is already inside
        self.unended: set[str] = set()  # heredoc words with no line that ends them from here on
        self.waiting: list[tuple[str, bool, bool, Word]] = []  # heredocs whose text starts on the next line

    def steps(self, depth: int) -> list[Step]:
        """Read the steps up to the end of the line, or of the command substitution being read.

        The ) that closes such a $(...) is left to the caller.
        """
        self._deep(depth)
        s, on = self.s, _Reading()
        while True:
            self._blank()
            if self.i >= len(s):
                break
            ch = s[self.i]
            if ch == ")" and depth and not on.opened:
                break  # the $(...)'s own
            if ch == "\n":
                self.i += 1
                self._bodies()
                on.new_line()
            elif ch in ";&|" and not s.startswith("&>", self.i):
                self._operator(on, depth)
            elif ch == ")":
                on.close("(")
                self.i += 1
            elif ch == "(":
                self._open(on, depth)
            elif not self._redirection(on, depth):
                w = self._word(depth)
                if on.cur is not None or w.quoted or not self._shells_own(on, w.token, depth):
                    on.add(w)
        if on.opened:
            raise Unread
        if not depth:
            self._bodies()
        return on.out

    def _operator(self, on: _Reading, depth: int) -> None:
        """Read past the operator that ends a command, or past the end of a case's branch.

        It's the ;, &&, || or | at self.i, or a case's ;; and its next pattern.
        """
        op = JOINS.match(self.s, self.i)
        if not op:
            raise Unread
        self.i = op.end()
        ends = on.cur or on.last
        if ends:
            ends.ended = op[0]
        on.cur = on.last = None
        on.join = "|" if op[0] == "|&" else op[0]
        if op[0] in CASE_ENDS:
            if on.opened[-1:] != ["case"]:
                raise Unread
            on.join = ";"
            on.out.append(Step("else"))
            self._pattern(depth)

    def _open(self, on: _Reading, depth: int) -> None:
        """Read past an opening parenthesis, by what it opens.

        It's the ( at self.i: a function's (), a list's or a test's inside a command, a sum, or a subshell's.
        """
        if on.cur is not None and self._named(on.cur):
            on.function, on.cur = on.cur.words.pop(), None
        elif on.cur is not None:
            self._paren(on.cur, depth)
        elif not (self.s.startswith("((", self.i) and self._sums()):
            self.i += 1
            self._start(on, "sub", "(")

    def _start(self, on: _Reading, kind: Kind, name: str) -> None:
        on.opened.append(name)
        self._deep(len(on.opened))
        on.out.append(Step(kind, on.join))
        on.out[-1].words += [on.function] if on.function else []
        on.join, on.function = ";", None

    def _shells_own(self, on: _Reading, token: str, depth: int) -> bool:
        """Follow a word of the shell's own where a command could start, or return False for any other.

        The shell's own are such as if, done and {; any other is a command's name.
        """
        if token == "{":
            self._start(on, "maybe" if on.function else "group", token)
            return True
        on.function = None
        if token == "}" and on.opened[-1:] == ["{"] or token in CLOSES and on.opened and on.opened[-1] in OPENS:
            on.close(on.opened[-1])
        elif token == "function":
            self._blank()
            on.function = self._word(depth)
            self._blank()
            empty = NO_ARGUMENTS.match(self.s, self.i)
            self.i = empty.end() if empty else self.i
        elif token in OPENS:
            self._start(on, "maybe", token)
            if token in ("for", "select", "case"):
                self._head(token, depth, on.out)
        elif token in ("else", "elif"):
            on.out.append(Step("else"))
        else:
            return token in BEFORE
        return True

    def _deep(self, depth: int) -> None:
        if self.deep + depth > DEEPEST:
            raise Unread

    def _named(self, cur: Step) -> bool:
        """Whether the command being read is a function's name, reading past its empty parentheses if so.

        They're the () at self.i.
        """
        empty = NO_ARGUMENTS.match(self.s, self.i) if len(cur.words) == 1 else None
        if not empty or ASSIGN.match(cur.words[0].token):  # a=() is an empty list
            return False
        self.i = empty.end()
        return True

    def _paren(self, cur: Step, depth: int) -> None:
        """Read past a parenthesis inside a command, keeping what it runs.

        It's a list's words, a=(x y), or a test's, [[ ( a ) ]].
        """
        self.i += 1
        (cur.words or [Word()])[-1].runs.append(self.steps_inside(depth))

    def steps_inside(self, depth: int) -> list[Step]:
        """Read the steps up to the parenthesis that closes what's being read, and go past it."""
        got = self.steps(depth + 1)
        if not self.s.startswith(")", self.i):
            raise Unread
        self.i += 1
        return got

    def _blank(self) -> None:
        """Past spaces, a line joined to the next by a backslash, and a comment."""
        s = self.s
        while self.i < len(s):
            if s[self.i] in " \t\r":
                self.i += 1
            elif s.startswith("\\\n", self.i):
                self.i += 2
            elif s[self.i] == "#":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            else:
                return

    def _sums(self, for_: bool = False) -> bool:
        """Read past double parentheses when they hold arithmetic, or return False when they don't.

        It's a ((...)) at self.i, and it's arithmetic when closed by two ) together, with no command in it. for_: a
        for's, which has ; in it.
        """
        s, i, n = self.s, self.i, 0
        while i < len(s):
            n += (s[i] == "(") - (s[i] == ")")
            if n == 1 and s[i] == ")":
                if s.startswith("))", i) and not (RUN_IN_FOR if for_ else RUN_IN_SUM).search(s, self.i, i):
                    self.i = i + 2
                    return True
                return False
            i += 1
        return False

    def _head(self, kind: str, depth: int, out: list[Step]) -> None:
        """Read past the words that open a for, a select or a case, keeping what they run.

        A for's are kept as what its variable is set to, and each $(...) in a case's as run by a command with no
        name.
        """
        s, step, variable = self.s, Step("run"), ""
        self._blank()
        if kind == "for" and s.startswith("((", self.i):
            if not self._sums(for_=True):
                raise Unread
            return
        while self.i < len(s) and s[self.i] not in ";&|()" and (s[self.i] != "\n" or kind == "case"):
            if s[self.i] == "\n":
                self.i += 1
                self._blank()
                continue
            w = self._word(depth)
            if kind == "case":
                w.token, w.quoted = "", False
                step.words += [w] if w.runs else []
            elif not variable:
                variable = w.token
            elif step.words or w.quoted or w.token != "in":
                w.token = variable + "=" + w.token
                step.words.append(w)
            at_in = s[self.i - 2 : self.i] == "in" and kind == "case"
            self._blank()
            if at_in:
                break
        out += [step] if step.words else []
        if kind == "case":
            self._pattern(depth)

    def _pattern(self, depth: int) -> None:
        """Read past a case's next pattern, unless the case ends there.

        Its ) is read too. The case ends when its esac is next.
        """
        s = self.s
        while True:
            self._blank()
            if not s.startswith("\n", self.i):
                break
            self.i += 1
            self._bodies()
        if re.compile(r"esac(?![\w-])").match(s, self.i):
            return
        self.i += s.startswith("(", self.i)
        while self.i < len(s) and s[self.i] != ")":
            if s[self.i] in "|& \t\n":
                self.i += 1
            else:
                self._word(depth)
                if self.i < len(s) and s[self.i] in ";(<>":
                    raise Unread
        self.i += 1

    def _redirection(self, on: _Reading, depth: int) -> bool:
        """Read past a redirection, or return False when there's none here.

        It's read at self.i; its text is kept for the step it's given to, if it's a heredoc or a <<<.
        """
        s = self.s
        doc = HEREDOC.match(s, self.i)
        op = doc or REDIRECT.match(s, self.i)
        if not op or s.startswith(("<(", ">("), self.i):
            return False
        self.i = op.end()
        to = on.cur or on.last or on.start()  # none: `<f cmd`, written before the command it's given to
        self._blank()
        w = self._word(depth)
        if doc:
            body = Word()
            to.docs.append(body)
            self.waiting.append((w.token, bool(doc[1]), w.quoted, body))
        elif op[0].endswith("<<<"):
            to.docs.append(w)
        else:
            if "<" in op[0]:
                to.reads.append(w.token)
            elif op[0][0] in ">&1":  # not 2>, its errors
                to.files.append(w.token)
            if w.runs:
                w.token = ""
                to.docs.append(w)  # > "$(...)": what names the file is run
        return True

    def _bodies(self) -> None:
        """Past the text of each heredoc opened on the line that just ended."""
        s = self.s
        waiting, self.waiting = self.waiting, []
        for end, tabs, quoted, body in waiting:
            at = None if end in self.unended else self._end_line(end, tabs)
            if not at:  # nothing ends it: the lines after it are read as commands, never passed over
                self.unended.add(end)
                continue
            body.token = s[self.i : at[0]]
            self.i = at[1] + s.startswith("\n", at[1])
            if not quoted and ("$(" in body.token or "`" in body.token):
                body.runs = _Reader(body.token, self.deep + 1)._filled()

    def _end_line(self, end: str, tabs: bool) -> tuple[int, int] | None:
        """Find the line that ends a heredoc, or None when there's none.

        Gives where that line starts, and where its word ends. Inside a $(...) a ) may follow it: `EOF)`.
        """
        s, line = self.s, self.i
        while line < len(s):
            at = line
            while tabs and s.startswith("\t", at):
                at += 1
            if s.startswith(end, at) and s[at + len(end) : at + len(end) + 1] in ("", "\n", ")"):
                return line, at + len(end)
            nl = s.find("\n", line)
            line = len(s) if nl < 0 else nl + 1
        return None

    def _filled(self) -> list[list[Step]]:
        """List what the command substitutions in a heredoc's text run.

        They're each $(...) and `...`: the text's quotes are only text.
        """
        w, s = Word(), self.s
        while self.i < len(s):
            if s[self.i] == "\\":
                self.i += 2
            elif not self._expansion(w, 0):
                self.i += 1
        return w.runs

    def _expansion(self, w: Word, depth: int) -> bool:
        """Read past something the shell fills in, adding it to the word as it's written.

        It's a $(...), `...`, $((...)) or ${...} at self.i, added to w; False when there's none.
        """
        s, start = self.s, self.i
        if s.startswith("$((", start):
            self.i += 1
            if not self._sums():
                self.i += 1
                w.runs.append(self.steps_inside(depth))
        elif s.startswith("$(", start):
            self.i += 2
            w.runs.append(self.steps_inside(depth))
        elif s.startswith("${", start):
            self._deep(depth)
            self.i += 2
            while not s.startswith("}", self.i):
                if self.i >= len(s):
                    raise Unread
                if s[self.i] == "\\":
                    self.i += 2
                elif not self._expansion(w, depth + 1):
                    self.i += 1
            self.i += 1
        elif s.startswith("`", start):
            end = start + 1
            while end < len(s) and s[end] != "`":
                end += 2 if s[end] == "\\" else 1
            if end >= len(s):
                raise Unread
            inside = _Reader(re.sub(r"\\([\\`$])", r"\1", s[start + 1 : end]), self.deep + depth + 1)
            w.runs.append(inside.steps(0))
            self.i = end + 1
        else:
            return False
        w.token += s[start : self.i]
        return True

    def _word(self, depth: int) -> Word:
        """Read the next word of the line, with its quotes taken off.

        It starts at self.i.
        """
        s, w, start = self.s, Word(), self.i
        while self.i < len(s):
            ch = s[self.i]
            if s.startswith(("<(", ">("), self.i):
                at = self.i
                self.i += 2
                w.runs.append(self.steps_inside(depth))
                w.token += "$" + s[at : self.i]  # a file only the shell can name
            elif ch in " \t\r\n;&|()<>":
                break
            elif ch == "\\":
                w.token += "" if s[self.i + 1 : self.i + 2] == "\n" else s[self.i + 1 : self.i + 2]
                w.quoted = True
                self.i += 2
            elif ch == "'" or s.startswith("$'", self.i):
                self._single(w, ansi=ch == "$")
            elif ch == '"' or s.startswith('$"', self.i):
                self.i += 1 if ch == '"' else 2
                self._double(w, depth)
            elif not self._expansion(w, depth):
                w.token += ch
                self.i += 1
        if self.i == start:
            raise Unread  # an operator where a word has to be
        return w

    def _single(self, w: Word, ansi: bool) -> None:
        s, at = self.s, self.i + (2 if ansi else 1)
        end = at
        while end < len(s) and s[end] != "'":
            end += 2 if ansi and s[end] == "\\" else 1
        if end >= len(s):
            raise Unread
        text = s[at:end]
        if ansi:
            text = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), text, flags=re.S)
        w.token += text
        w.quoted = True
        self.i = end + 1

    def _double(self, w: Word, depth: int) -> None:
        s, w.quoted = self.s, True
        while not s.startswith('"', self.i):
            if self.i >= len(s):
                raise Unread
            if s[self.i] == "\\":
                nxt = s[self.i + 1 : self.i + 2]
                w.token += "" if nxt == "\n" else nxt if nxt in '"\\$`' else "\\" + nxt
                self.i += 2
            elif not self._expansion(w, depth):
                w.token += s[self.i]
                self.i += 1
        self.i += 1
