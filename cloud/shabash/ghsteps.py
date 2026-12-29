"""The PR merges and mark-readies a command line runs with gh, and the folder each runs in.

They're its `gh pr merge` and `gh pr ready` steps, found however the line is written: behind another program (env,
timeout, xargs), inside `bash -c`, `eval`, $(...), an if, a loop or a function, or in text the line gives a shell: a
merge is checked however it's written. shellread reads the line; this follows it.

Two rules stand in for a list of cases. A program is taken to run the command in its words, unless it's one that only
reads or prints them (READS). And text written in the line (a heredoc, an echo) is followed where it goes, through
pipes, files, $(...) and variables (_Flows), and is taken as commands only where a shell runs it.
"""

from __future__ import annotations

import functools, os, re
import cmdwords, shellread

TYPE_CHECKING = False  # typing is for the type checker only: this loads on a step before it runs
if TYPE_CHECKING:
    from typing import Optional, Sequence, Union

    Folder = Optional[str]
    # where a command runs: its folder, the repo GH_REPO names ("" for none), and the folders pushd left, for popd
    Place = tuple[Folder, str, tuple[Folder, ...]]
    Places = tuple[Place, ...]  # one, unless a `cd` or an export before it may not have run
    Found = tuple[tuple[str, ...], tuple[Folder, ...], tuple[str, ...]]  # steps
    Key = Union[int, str]  # somewhere text goes (_Flows)
    Pipes = tuple[Key, Key]  # a command's input and its output

NOWHERE = "$"  # stands for a folder only the shell knows: after `cd $DIR`
ANY_REPO = "$GH_REPO"  # stands for a repo only the shell knows
UNSURE: Place = (NOWHERE, "", ())
XARGS = "$xargs"  # stands for the arguments xargs adds
DEPTH = 5  # a command line inside another's words: bash -c "bash -c ..."
MOST = 20_000  # the steps followed in one line, those in text read twice counted twice: a hook has 5 seconds
FOLDERS = 20  # the places one step is followed in; past them it may be in any, so UNSURE stands for the rest
SHELLS = (*cmdwords.SHELLS, "dash", "ksh", "fish")
SHELL_VALUED = ("-o", "+o", "-O", "+O", "--rcfile", "--init-file")  # a shell's options that take the next word
RUNS_WORDS = ("ssh", "watch", "trap", "su", "parallel", "-S", "--split-string")  # a command line is one word after it
RUNS_INPUT = ("ssh", "parallel")
FILLS_IN = ("xargs", "parallel", "find")  # add words to the command they run
FOLDER_OPTIONS = {"env": ("-C", "--chdir"), "sudo": ("-D", "--chdir")}
ENDS = {"git", "gh", *SHELLS}  # their input goes no further: it's a message, or commands
SAYS = ("echo", "printf", "print")
READS = {*SAYS, *cmdwords.READERS, "git", "egrep", "fgrep", "ls", "test", "[", "[[", "which", "type", "man", ":", "say"}
COPIES = ("cp", "mv", "ln", "install")
KEEPS = ("read", "mapfile", "readarray")  # put their input in a variable
CDS = ("cd", "chdir", "pushd", "popd")
TOP = re.compile(r"\$\(\s*git rev-parse --show-toplevel\s*(?:2>\s*/dev/null\s*)?\)")  # the repo it's already in
PR = re.compile(r"\bpr\b")
VERB = re.compile(r"\b(merge|ready)\b")
VARIABLE = re.compile(r"\$\{?(\w+)\}?")
THE_SHELL = re.compile(r"\$\{?SHELL\b")
MOVES = re.compile(r"\b(cd|chdir|pushd|popd|GH_REPO)\b")
LONGEST = 1024  # a path's, on macOS
FILLED = re.compile(r"\$(?:\{(\w+)\}|(\w+))")  # $R or ${R}; ${R:-x} and the like are left as only the shell knows
VALUE = re.compile(r"[\w./:@${}+-]+")  # a value spelled writes in: one word, with nothing in it run ($(...), `...`)
BEFORE = frozenset("/:=\n\t \"'")  # what a repo's name follows in a word naming it: its start, a link's /, --repo=
AFTER = frozenset("/\n\t \"'?#")  # and what it's followed by, a .git between or not: its end, a link's rest
SETS = ("export", "local", "declare", "typeset", "readonly")


def steps(command: str, cwd: str | None = None) -> list[tuple[list[str], tuple[Folder, ...], tuple[str, ...]]]:
    """List each PR merge or mark-ready a command runs with gh, once, with its folders and repos.

    Each is (its words from the verb on, ["merge", "55"]; the folders it may run in; each repo a GH_REPO set anywhere
    but right before its gh may name for it, () for none). What GH_REPO names is the first word after the verb,
    --repo=..., ANY_REPO for one of several. What only the shell knows is kept as it's written, with its $.
    """
    return [(list(words), places, repos) for words, places, repos in _steps(command, cwd)]


def creates(command: str, cwd: str) -> list[tuple[list[str], str | None]]:
    """List each PR a command opens with gh, as its words after "pr" and the folder it runs in.

    It's for a command that has run, so a `cd` after && is taken to have run too, as its commit's folder is read
    (tool_call.ran_in). The folder is None when only the shell knows it, or when it may be one of several. One written
    twice is listed twice, so they pair with the links gh printed. A repo GH_REPO names is the first word after the
    verb, as in steps.
    """
    return [
        (list(words), places[0] if len(places) == 1 and places[0] and "$" not in places[0] else None)
        for words, places, _ in _creates(command, cwd)
    ]


def api_calls(command: str) -> list[tuple[list[str], tuple[str, ...]]]:
    """List each call a command line makes to GitHub's API with gh, with the repos it may be about.

    Each `gh api` call is (its words, ["gh", "api", ...]; each repo GH_REPO may name for it, "" for none, which is one
    of them unless it's set right before the gh).
    """
    return [(list(words), repos) for words, repos in _followed(command, None).apis]


def spellings(text: str, command: str, names: Sequence[str], form: str = "{}") -> tuple[str, ...]:
    """List the ways a repo named in a command may read once the command's own variables are filled in.

    It gives text, words from command that name a repo, then form with each of names (the ticked repos' names) in it
    that text may read as with a value command itself writes into a variable ($R, ${R}) in that variable's place: in
    `R=o/r; gh pr merge 1 -R $R`, -R's $R also reads o/r, as do a for loop's values and an echo piped to `read`
    (_Flows). So a repo a line names through a variable may be the one it merges in, as with a GH_REPO set before it.
    A value only the shell knows ($(...), what `read` gets from outside) isn't written in: text, as it's written,
    stands for it. Each name is looked for in text read as a pattern, each variable in it any one of its values
    (_reads), never in each way text reads, so the cost grows with the values and not with their product, and no line
    has too many ways to tell. Only text is read, never the whole line again, so a long line costs one reading.
    """
    if not any(_variables(command).get(n) for n in _names(text)):
        return (text,)
    found = [n for n in dict.fromkeys(names) if n and _reads(text, command, n.lower())]
    return (text, *(form.format(n) for n in found))


def _reads(text: str, command: str, name: str) -> bool:
    """Whether a text may name a repo once each variable in it is read as any value the command gives it.

    The repo is name (lower case), read as a word of its own (BEFORE, AFTER), in any letter case, with a .git after it
    or not. text is read through once, as the states of a reading of name (_step), and each variable's values once for
    each set of states it's met in.
    """
    done: dict[tuple[str, frozenset[int]], frozenset[int]] = {}

    def through(text: str, states: frozenset[int], inside: frozenset[str]) -> frozenset[int]:
        at = 0
        for m in [*FILLED.finditer(text), None]:
            for c in (text[at : m.start()] if m else text[at:]).lower():
                states = _step(states, c, name)
            if m is None or HIT in states:
                return states
            at, var = m.end(), m[1] or m[2]
            values = _variables(command).get(var, ())
            if not values or var in inside:  # one only the shell knows, or one written in terms of itself: as written
                for c in m[0].lower():
                    states = _step(states, c, name)
                continue
            key = (var, states)
            if key not in done:
                done[key] = frozenset().union(*(through(v, states, inside | {var}) for v in values))
            states = done[key]
        return states

    return bool(through(text, frozenset({START}), frozenset()) & {HIT, len(name), len(name) + len(".git")})


START, OUTSIDE, HIT = -1, -2, -3  # _step's states, besides how many of name's letters were read, then of a .git's


def _step(states: frozenset[int], c: str, name: str) -> frozenset[int]:
    """Return how far a repo's name may have been read in a text, after its next letter.

    The letter is c, and the answer is the states of reading name: START or OUTSIDE where name may or may not begin
    next (after BEFORE or not), k after its first k letters, len(name) + 1 to + 4 along a .git after them, and HIT
    once it was read as a word of its own (AFTER).
    """
    n, out = len(name), set()
    for s in states:
        if s == HIT:
            return frozenset({HIT})
        if s < 0:
            out.add(START if c in BEFORE else OUTSIDE)
            if s == START and c == name[0]:
                out.add(1)
        elif s < n:
            if c == name[s]:
                out.add(s + 1)
        elif s in (n, n + 4):
            if c in AFTER:
                return frozenset({HIT})
            if s == n and c == ".":
                out.add(n + 1)
        elif c == ".git"[s - n]:
            out.add(s + 1)
    return frozenset(out)


def _names(text: str) -> list[str]:
    return [m[1] or m[2] for m in FILLED.finditer(text)]


@functools.lru_cache(maxsize=2)  # mergegate.outside and mergeroutes ask about the same command
def _variables(command: str) -> dict[str, tuple[str, ...]]:
    """Map each variable a command writes to the values it may hold.

    Each value is a VALUE (spellings).

    Read once, whatever's looked for.
    """
    flows = _followed(command, None).flows
    written = {k for k in [*flows.sources, *flows.texts] if isinstance(k, str) and k[:1] == "$"}
    return {k[1:]: tuple(_values(flows, k)) for k in written}


def _values(flows: _Flows, key: Key) -> list[str]:
    """The texts written in a line that may go into key, each a VALUE."""
    seen: set[Key] = set()
    todo: list[Key] = [key]
    found: list[str] = []
    while todo:
        at = todo.pop()
        if at not in seen:
            seen.add(at)
            found += [flows.texts[at][0].strip()] if at in flows.texts else []
            todo += flows.sources.get(at, [])
    return [v for v in dict.fromkeys(found) if VALUE.fullmatch(v)]


@functools.lru_cache(maxsize=8)  # each hold asks about the same command
def _steps(command: str, cwd: str | None) -> tuple[Found, ...]:
    return tuple(_followed(command, cwd).found) if _names_one(command) else ()


@functools.lru_cache(maxsize=2)  # each note and stamp after a step asks about the same command
def _creates(command: str, cwd: str) -> tuple[Found, ...]:
    return tuple(_followed(command, cwd, done=True).opened)


def _followed(command: str, cwd: str | None, done: bool = False) -> _Follow:
    f = _Follow(done)
    f.line(command, _At(((cwd, "", ()),)), 0, f.flows.pipes())
    f.written_lines()
    return f


def _names_one(text: str) -> str:
    """Return the verb of a PR merge or mark-ready a text may name, or nothing for none.

    It's that of a `pr merge` or `pr ready`, "" for none.
    """
    pr = PR.search(text)
    verb = VERB.search(text, pr.end()) if pr else None
    return verb[1] if verb else ""


def moved(here: str | None, folder: str) -> str | None:
    """Return the folder a change of folder goes to from here.

    It's a `cd` to folder: NOWHERE for one only the shell knows, and for one written from there.
    """
    if TOP.fullmatch(folder):
        return here
    folder = cmdwords.home_written(folder)
    if folder == "-" or re.search(r"[$*?\[`]", folder) or here == NOWHERE and not os.path.isabs(folder):
        return NOWHERE
    to = os.path.normpath(os.path.join(here or "", folder))
    return to if len(to) <= LONGEST else NOWHERE


class _At:
    """Where a command runs, and what its line has set for it.

    It holds the places it may be in, whether xargs fills its words in, and whether GH_REPO is set right before it.
    """

    __slots__ = ("places", "filled", "named")

    def __init__(self, places: Places, filled: bool = False) -> None:
        self.places, self.filled, self.named = places, filled, False

    def move(self, folder: str, push: bool = False) -> None:
        to = NOWHERE if self.filled else folder
        self._each([(moved(f, to), repo, (*left[1 - FOLDERS :], f) if push else left) for f, repo, left in self.places])

    def back(self) -> None:
        """popd."""
        self._each([(left[-1] if left else NOWHERE, repo, left[:-1]) for _, repo, left in self.places])

    def set_repo(self, words: list[str], again: bool = False) -> None:
        """Follow each setting of gh's repo variable in some words.

        It's each GH_REPO=... in words; again: it changes one only where it's exported already.
        """
        written = False  # a GH_REPO= in these words, which a GH_REPO+= after it adds to (_added)
        for w in words:
            if w.startswith(("GH_REPO=", "GH_REPO+=")):
                adds = w[7] == "+"
                self.name_repo(w.partition("=")[2] if written or not adds else ANY_REPO, again, add=adds and written)
                written, self.named = written or not adds, True

    def name_repo(self, repo: str, again: bool = False, add: bool = False) -> None:
        """Set the repo gh is told to use, in each place the command may be in.

        again: it changes one only where it's set already.
        add: GH_REPO+=repo, added to what it was (_added).
        """

        def now(was: str) -> str:
            return was if again and not was else _added(was, repo) if add else repo

        self._each([(f, now(was), left) for f, was, left in self.places])

    def _each(self, places: list[Place]) -> None:
        self.places = tuple(dict.fromkeys(places))


class _Folders:
    """The places the next command may run in, kept through a line's ifs, subshells and &&s.

    done: the line has run, so each `cd` after && did.
    """

    def __init__(self, places: Places, done: bool = False) -> None:
        self.done = done
        self.now = self.began = places  # began: where the commands joined by && and || started
        self.before = places  # where the last step started, which a pipe's next part does too
        self.skipped: Places = ()  # where the line still is if a `cd` after && didn't run
        self.opened: list[tuple[shellread.Step, Places, Places, Places, Places]] = []

    def joined(self, join: str) -> None:
        """Set the places the next step may start in, by how it's joined to the last one.

        It's called before a step joined to the last by join: what && kept sure no longer is after ; or a new line.
        Each part of a pipe runs in a shell of its own.
        """
        if join == "|":
            self.now = self.before
        if join in ("&&", "||", "|"):
            return
        self.now = self.began if join == "&" else _either(self.now, self.skipped)  # & ran them in a shell of their own
        self.began, self.skipped = self.now, ()

    def ran(self, step: shellread.Step, after: Places, leaves: bool) -> None:
        """Record where the line may be after a command ran.

        after is where the command left the line; leaves: it ends the line, so what's next ran only without it. A
        pipe's last part is in the line's own shell in zsh, and not in bash.
        """
        self.before = self.now
        if step.join in ("||", "|"):
            self.skipped = () if leaves and step.join == "||" else self.skipped
            self.now = _either(self.now, after)
            return
        if step.join == "&&" and after != self.now and not self.done:
            self.skipped = _either(self.skipped, self.now)
        self.now = after

    def open(self, step: shellread.Step) -> None:
        self.opened.append((step, self.now, self.began, self.skipped, ()))
        self.began, self.skipped = self.now, ()

    def other_part(self) -> None:
        if self.opened:
            step, start, began, skipped, seen = self.opened.pop()
            self.opened.append((step, start, began, skipped, _either(seen, _either(self.now, self.skipped))))
            self.now = self.began = start
            self.skipped = ()

    def end(self) -> None:
        if not self.opened:
            return
        step, start, began, skipped, seen = self.opened.pop()
        after = _either(self.now, self.skipped)
        self.began, self.skipped, self.now, self.before = began, skipped, start, start
        if step.kind != "sub":
            self.ran(step, after if step.kind == "group" else _either(start, _either(seen, after)), False)


class _Flows:
    """Where the text written in a line goes, and which of it a shell runs.

    Each input, output, file ("/" and its name) and variable ("$" and its name) has a key, and so do a function's
    input and output ("<" and ">" and its name): flow() says what's in one goes on to another, run() that a shell runs
    it.
    """

    def __init__(self) -> None:
        self.keys = 0
        self.sources: dict[Key, list[Key]] = {}  # what goes into each
        self.texts: dict[Key, tuple[str, int]] = {}  # each text, and how deep it's written
        self.ran: dict[Key, Places] = {}  # what a shell runs, and where
        self.ready: list[Key] = []  # the texts a shell runs, not followed yet

    def key(self) -> int:
        self.keys += 1
        return self.keys

    def pipes(self) -> Pipes:
        return self.key(), self.key()

    def flow(self, source: Key, to: Key) -> None:
        self.sources.setdefault(to, []).append(source)
        if to in self.ran:
            self.run(source, self.ran[to])

    def run(self, key: Key, places: Places) -> None:
        todo = [(key, places)]
        while todo:
            key, places = todo.pop()
            before = self.ran.get(key, ())
            now = _either(before, places)
            if now == before:
                continue
            self.ran[key] = now
            if key in self.texts and not before:
                self.ready.append(key)
            todo += [(source, now) for source in self.sources.get(key, ())]

    def say(self, text: str, to: Key, depth: int) -> None:
        if text:
            key = self.key()
            self.texts[key] = text, depth
            self.flow(key, to)


def _file(name: str) -> str:
    return "/" + VARIABLE.sub(r"$\1", os.path.basename(name))  # ${S} is $S


def _variable(assigned: str) -> str:
    return "$" + assigned.partition("=")[0].rstrip("+")


class _Follow:
    def __init__(self, done: bool = False) -> None:
        self.done = done  # the line has run (_Folders)
        self.found: dict[Found, None] = {}
        self.opened: list[Found] = []  # each `gh pr create`, one written twice kept twice (creates)
        self.apis: dict[tuple[tuple[str, ...], tuple[str, ...]], None] = {}  # api_calls
        self.flows = _Flows()
        self.functions: set[str] = set()
        self.calls: dict[str, list[tuple[list[str], Pipes, int]]] = {}  # each command that may be a function's, by name
        self.left = MOST

    def written_lines(self) -> None:
        """Follow the text written in the line that a shell in it runs.

        A `cd` in one text may be for the next, a script written in two parts, so the folder the others run in isn't
        sure.
        """
        moved_in = False
        while self.flows.ready:
            keys, self.flows.ready = self.flows.ready, []
            parts = [(key, *self.flows.texts[key]) for key in keys]
            moved_in = moved_in or any(MOVES.search(text) and not _names_one(text) for _, text, _ in parts)
            for key, text, depth in parts:
                places = self.flows.ran[key]
                self.line(text, _At((*places, UNSURE) if moved_in else places), depth + 1, self.flows.pipes())

    def line(self, text: str, at: _At, depth: int, pipes: Pipes) -> None:
        """Follow a command line from at, moved to where it ends."""
        if depth > DEPTH or self.left <= 0:
            self.too_much(text)
            return
        try:
            read = shellread.read_steps(text)
        except shellread.Unread:
            read = _pieces(text)
        at.places = self.follow(read, at, depth, pipes)

    def too_much(self, text: str) -> None:
        """A part that's too long or too deep to follow: what it names is a step nobody can say the PR of."""
        verb = _names_one(text)
        if verb:
            self.found[(verb, XARGS), (NOWHERE,), ()] = None

    def follow(self, line: list[shellread.Step], at: _At, depth: int, pipes: Pipes) -> Places:
        """Follow a line's steps from where it starts, and return the places it may end in.

        It starts from at; pipes: the input they all have, the output they all write.
        """
        folders, flow = _Folders(at.places, self.done), self.flows.flow
        around: list[Pipes] = []  # those of each if, loop and subshell it's inside
        last: Key | None = None  # the output of the step before, which goes to the next one or to pipes
        for step in line:
            self.left -= 1
            piped = last if step.join == "|" else None
            if last is not None and piped is None:
                flow(last, pipes[1])
            last = None
            if step.kind == "else":
                folders.other_part()
            elif step.kind == "end":
                folders.end()
                own, pipes = pipes, around.pop() if around else pipes
                self.given(step, _At(folders.now, at.filled), depth, own)  # the text given to the whole of it
                last = None if step.files else own[1]
            else:
                folders.joined(step.join)
                own = self.function(step.words[0].token) if step.kind != "run" and step.words else self.flows.pipes()
                flow(pipes[0] if piped is None else piped, own[0])
                if step.kind != "run":
                    folders.open(step)
                    around.append(pipes)
                    pipes = own
                    continue
                here = _At(folders.now, at.filled)
                name = self.command(step, here, depth, own)
                folders.ran(step, here.places, name in ("exit", "return"))
                last = None if step.files else own[1]
        if last is not None:
            flow(last, pipes[1])
        folders.joined(";")
        return folders.now

    def function(self, name: str) -> Pipes:
        """Return the input and output of a function's body, which each call to it shares.

        The calls written above it are joined to it here (called).
        """
        self.functions.add(name)
        for args, pipes, depth in self.calls.pop(name, ()):  # called in a function written above it
            self.called(name, args, pipes, depth)
        return "<" + name, ">" + name

    def called(self, name: str, args: list[str], pipes: Pipes, depth: int) -> None:
        if name not in self.functions:
            self.calls.setdefault(name, []).append((args, pipes, depth))
            return
        self.flows.flow(pipes[0], "<" + name)
        self.flows.flow(">" + name, pipes[1])
        for n, a in enumerate(args, 1):
            self.assigned(f"${n}", a, depth)

    def given(self, step: shellread.Step, here: _At, depth: int, pipes: Pipes) -> None:
        """Follow a step's redirections: the text and files it's given, and the files it writes."""
        for d in step.docs:
            self.flows.say(d.token, pipes[0], depth)
            self.inside(d, here, depth, pipes, pipes[0])
        for f in step.reads:
            self.flows.flow(_file(f), pipes[0])
        for f in step.files:
            self.flows.flow(pipes[1], _file(f))

    def inside(self, w: shellread.Word, here: _At, depth: int, pipes: Pipes, to: Key) -> None:
        """Follow each command written inside a word, and send its output on.

        That's each $(...) in the word, whose output goes to to.
        """
        for run in w.runs:
            own = self.flows.key()
            self.flows.flow(pipes[0], own)
            if ">(" in w.token or not w.token:  # tee >(bash), > >(bash)
                self.flows.flow(pipes[1], own)
            self.follow(run, here, depth, (own, to))

    def command(self, step: shellread.Step, here: _At, depth: int, pipes: Pipes) -> str:
        """Follow one command, and return its program's name.

        here is moved if the command's a `cd`, or its repo set if it sets GH_REPO.
        """
        words = [w.token for w in step.words]
        sets = next((n for n, w in enumerate(words) if not shellread.ASSIGN.match(w)), len(words))
        kept = len(words) if words[sets : sets + 1] in [[w] for w in SETS] else sets
        filled_in = self.flows.key()  # what each $(...) in its words gives
        for n, w in enumerate(step.words):
            variable = n < kept and shellread.ASSIGN.match(w.token)
            self.inside(w, here, depth, pipes, _variable(w.token) if variable else filled_in)
        self.given(step, here, depth, pipes)
        for text in words[:kept]:
            self.assigned(_variable(text), text.partition("=")[2], depth)
        at = _At(here.places, here.filled)
        at.set_repo(words[:sets])
        program = cmdwords.strip(words[sets:])
        name = os.path.basename(program[0]) if program else ""
        if not words[sets:]:
            here.set_repo(words, again=True)
            self.flows.flow(*pipes)  # $(< file)
        elif name in CDS:
            _cd(name, program[1:], here)
        elif name in ("export", "unset"):
            here.set_repo(program[1:])
            if "GH_REPO" in program:
                here.name_repo(ANY_REPO if name == "export" else "")
        else:
            self.passes(name, program[1:], (*pipes, filled_in), depth)
            if name not in READS:
                self.runs(words[sets:], len(words) - sets - len(program), at, depth, (*pipes, filled_in))
            if name == "eval":  # in this shell: its `cd` is this line's
                here.places = at.places
            self.called(name, program[1:], pipes, depth)
        return name

    def assigned(self, variable: str, value: str, depth: int) -> None:
        """Follow a variable's value, as text a shell may run and as a file's name.

        What's in /tmp/m.sh is in "$S".

        Two $(mktemp)s are two files, so a name only the shell knows is nobody else's.
        """
        self.flows.say(value, variable, depth)
        written = "/" in re.split(r"[)`]", value)[-1] or "$(" not in value and "`" not in value  # $(pwd)/m.sh is
        if value and written:
            self.flows.flow(_file(value), "/" + variable)
            self.flows.flow("/" + variable, _file(value))

    def passes(self, name: str, args: list[str], pipes: tuple[Key, Key, Key], depth: int) -> None:
        """Follow the text a program is given to where it puts it. pipes: as in runs."""
        flow, (given, out, filled_in) = self.flows.flow, pipes
        if name in SAYS:
            self.flows.say(" ".join(args).replace("\\n", "\n"), out, depth)
            flow(filled_in, out)
        elif name not in ENDS:
            flow(given, out)
        if name in COPIES and args:
            moves: list[tuple[Key, Key]] = [(_file(a), _file(args[-1])) for a in args[:-1]]
        elif name in cmdwords.READERS:
            moves = [(_file(a), out) for a in args]
        elif name in KEEPS:
            moves = [(given, "$" + a) for a in args]
        else:
            moves = [(given, _file(a)) for a in args if name == "tee"]
        for source, to in moves:
            flow(source, to)

    def runs(self, words: list[str], first: int, at: _At, depth: int, pipes: tuple[Key, Key, Key]) -> None:
        """Follow the command in a program's words.

        first: where the program behind any wrapper is. pipes: its input, its output, and what each $(...) in its
        words gives.
        """
        options: tuple[str, ...] = ()
        lines = False
        for i, w in enumerate(words):
            name = os.path.basename(w)
            option = next((o for o in options if w == o or w.startswith(o + "=" if o[1] == "-" else o)), None)
            if option:
                at.move(words[i + 1] if w == option and i + 1 < len(words) else w[len(option) :].lstrip("="))
            at.set_repo([w])
            if name in FILLS_IN:
                at.filled = True
            options = FOLDER_OPTIONS.get(name, options)
            if name == "gh" and words[i + 1 : i + 2] == ["api"]:
                repos = dict.fromkeys(repo for _, repo, _ in at.places)
                self.apis[tuple(words[i:]), tuple(repos if at.named else {**repos, "": None})] = None
            # $GH and `cat gh` may take GH_REPO out, and so may a program before gh (env -u)
            at.named = at.named and (name == "gh" or bool(shellread.ASSIGN.match(w)))
            if name == "gh" or w.startswith(("$", "`")):  # $GH, $(which gh)
                if self.pr_step(words, i + 1, at) or name == "gh":
                    return
            if name in SHELLS or THE_SHELL.match(w) or w == "eval" or i == first and w in (".", "source"):
                self.shell(w, words[i + 1 :], at, depth, pipes)
                return
            if i == first:
                self.named(w, i + 1 == len(words), at)
            if name in RUNS_INPUT:
                self.flows.run(pipes[0], at.places)
            if lines:
                self.word_line(w, at, depth, pipes)
            elif w.startswith(("-S", "--split-string=")):
                self.word_line(re.sub(r"^(-S|--split-string=)", "", w), at, depth, pipes)
            lines = lines or name in RUNS_WORDS

    def named(self, program: str, alone: bool, at: _At) -> None:
        """Follow a program that's a script the line may have written, or a command in a variable.

        The script is named by its path (./m.sh), the variable as $cmd.
        """
        alone = alone and bool(VARIABLE.fullmatch(program))  # else what it runs is put together with other words
        for name in VARIABLE.findall(program) if program.startswith("$") else ():
            self.flows.run("$" + name, at.places if alone else (UNSURE,))
        if "/" in program or program.startswith("$"):
            self.flows.run(_file(program), at.places)

    def word_line(self, w: str, at: _At, depth: int, pipes: tuple[Key, Key, Key]) -> None:
        """Follow a word that may be a whole command line: ssh's, env -S's."""
        if w.startswith("$("):
            self.flows.run(pipes[2], at.places)
        elif re.search(r"\s", w):
            self.line(w, at, depth + 1, pipes[:2])

    def pr_step(self, words: list[str], first: int, at: _At) -> bool:
        """Keep the PR step in gh's words, and say whether there's one.

        It's the `gh pr` step, read from first on.
        """
        step = _pr_step(words, first)
        if step:
            repos = tuple(dict.fromkeys(repo for _, repo, _ in at.places))
            repo = repos[0] if len(repos) == 1 else ANY_REPO
            named = ["--repo=" + repo] if repo else []  # first: a -R the step gives comes after, and wins
            folders = tuple(dict.fromkeys(f for f, _, _ in at.places))
            said = (step[0], *named, *step[1:], *([XARGS] if at.filled else []))
            kept: Found = (said, folders, () if at.named or not repo else repos)
            self.found[kept] = None
            if step[0] == "create":
                self.opened.append(kept)
        return bool(step)

    def shell(self, program: str, args: list[str], at: _At, depth: int, pipes: tuple[Key, Key, Key]) -> None:
        """Follow what a shell runs: the line it's given, a script, or its input.

        `eval` and `source` are followed the same way.
        """
        run, sources = self.flows.run, program in (".", "source")
        run(pipes[2], at.places)
        inner = None if sources else cmdwords.handed(["eval" if program == "eval" else "bash", *args])
        if inner is not None:
            self.line(inner, at, depth + 1, pipes[:2])
            if at.filled:  # xargs sh -c
                run(pipes[0], at.places)
            return
        while args and args[0][:1] in ("-", "+") and args[0] != "-s":
            args = args[2 if args[0] in SHELL_VALUED else 1 :]
        its_input = not args or args[0] == "-s" or args[0].startswith("/dev/")
        run(pipes[0] if its_input else _file(args[0]), at.places)


def _cd(name: str, args: list[str], here: _At) -> None:
    to = [w for w in args if w == "-" or not re.fullmatch(r"-[PLeq@]*|--", w)]
    if name == "popd" and not to:
        here.back()
    elif not to and name != "pushd":
        here.move("~")
    else:
        here.move(to[0] if len(to) == 1 and name != "popd" else NOWHERE, push=name == "pushd")


def _added(was: str, more: str) -> str:
    """Return the repo gh is told to use after more text is added to it.

    It's GH_REPO after `GH_REPO+=more`, with what it was set to in the same words (set_repo): anywhere else, what it
    was is only the shell's to know, as an export earlier may not be the one it adds to.
    """
    return was + more


def _either(a: Places, b: Places) -> Places:
    both = tuple(dict.fromkeys(a + b))
    return both if len(both) <= FOLDERS else tuple(dict.fromkeys((*both[: FOLDERS - 1], UNSURE)))


def _pr_step(rest: list[str], at: int) -> list[str]:
    """Return a PR command's words from its verb on, or nothing for any other command.

    They're read from `gh`'s words, from at on (["merge", "55"]), with the -R/--repo written before the verb put after
    it; [] for a command that isn't `gh pr`.
    """
    options: list[str] = []
    pr = False
    while at < len(rest) and (rest[at].startswith("-") or not pr):
        if rest[at].startswith("-"):
            n = 2 if rest[at] in ("-R", "--repo") else 1
            options += rest[at : at + n]
            at += n
        elif rest[at] == "pr":
            pr, at = True, at + 1
        else:
            return []
    return [rest[at], *options, *rest[at + 1 :]] if at < len(rest) else []


def _pieces(text: str) -> list[shellread.Step]:
    """Split a line that can't be read whole into commands, wherever one could start.

    It's for a line shellread can't read (a quote that doesn't close): the part that can be read is still checked.
    """
    import mergegate

    out = []
    for words in mergegate.segment_words(text):
        step = shellread.Step("run")
        for text_ in cmdwords.led([w.strip("()`") for w in words if w.strip("()`")]):
            w = shellread.Word()
            w.token = text_
            step.words.append(w)
        out.append(step)
    return out
