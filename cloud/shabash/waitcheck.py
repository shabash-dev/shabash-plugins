"""Tell an agent, before it runs, that its shell wait depends on what other sessions run.

The rule is R-wait-own. On a Mac where several agents work, a loop such as
`until ! pgrep -f "tools/test.py -j 1"; do sleep N; done` waits until no process by that name is left, and other
sessions keep starting one, so it can run for hours. The note names the fix: wait on the agent's own process ID, or on the background task's
own completion notice. It's guidance, never a refusal (trust rule 3): the command runs either way.

What counts, read from the command's structure (cmdwords' split, with each `bash -c`, `eval`, `$(...)` and a heredoc
fed to a shell or written to a .sh file read too): a closed `while` or `until` loop that sleeps (a `sleep` in its
condition or body), whose exit test finds processes by name. The exit test is the loop's condition, and its body too
when the body can leave the loop (`break`, `exit`, `return`), as in `while true; do pgrep -f x || break; sleep N;
done` or `n=$(pgrep -f x | wc -l); [ "$n" -le 2 ] && exit`. A command finds processes by name when it is

  pgrep, pidof                       any, unless pgrep names a parent ID (-P): those are the agent's own children
  pkill -0, killall -0               a signal 0 sent by name: a test of whether any process by that name runs
  ps                                 any that names no process ID (-p, -q, --pid): `ps aux | grep`, `ps -C name`
  lsof, fuser                        who holds a file, folder or port, unless lsof names a process ID (-p)

or runs one of those inside its words (`kill -0 $(pgrep -f x)`, `ps -p $(pgrep -f x | head -1)`).

Left alone: a wait on a process ID the agent has (`kill -0 $pid`, `ps -p $pid`, `wait $pid`, `lsof -p $pid`); a
`for` loop, which ends after its count; a loop with no sleep (a retry loop that ends by doing its work); a wait on a
file or a URL; a probe outside any loop (a plain `pgrep`) or in a body that can't leave the loop (printing what runs
while waiting on a PID); a loop the line doesn't close; a loop in a script file the command only runs (`bash x.sh`)
or in another language (Python's `while`); and a Monitor watch, which this hook isn't run for (hooks.json's
PreToolUse matcher). Standard library and the hooks' own cmdwords only."""

from __future__ import annotations

import os, re

import cmdwords  # a command line's simple commands, as before_tool reads them

TYPE_CHECKING = False  # typing is for the type checker only: this loads on every shell step
if TYPE_CHECKING:
    from rulebook import Said, Yes
    from session_types import Event

LOOPS = ("while", "until")  # the loops that wait until their test says so
COUNTED = ("for", "select")  # loops that end after their list: their `done` is theirs, their body the outer loop's
# a shell's own words before the command they lead (cmdwords.BEFORE, and the words that close one)
LEADS = {"do", "then", "else", "elif", "if", "!", "{", "(", "fi", "}", ")", "esac"}
EXITS = ("break", "exit", "return")  # a body with one of these can end the loop: its commands are part of the test
PROBES = ("pgrep", "pidof", "lsof", "fuser", "ps")  # commands that find processes, by name unless a PID is named
SIGNAL_ZERO = ("pkill", "killall")  # by name, a test only with signal 0 (-0)
PID_FLAGS = {"pgrep": ("-P", "--parent"), "ps": ("-p", "-q", "--pid"), "lsof": ("-p",)}


class Command:
    """One simple command, with the command lines it runs inside its words.

    Its words have wrappers taken off; an assignment alone is kept whole, for the `$(...)` it runs. Its inner lines are
    each `$(...)` and `...`, and a `bash -c` or `eval` line."""

    def __init__(self, words: list[str], inner: list[str]) -> None:
        self.words, self.inner = words, inner


RUN = "__shabash_run{}__"  # where a `$(...)` or `...` stood, once taken out of the line whole (commands)
RUN_AT = re.compile(r"__shabash_run(\d+)__")


def commands(cmd: str) -> list[Command]:
    """Split a command line into its simple commands, leaving heredoc bodies out.

    Each `$(...)` and `...` is taken out whole before the line is split, so its own `|` and `;` don't split the
    command it's in."""
    text = cmdwords.without_heredocs(cmd)
    found = cmdwords.runs(text) if "$(" in text or "`" in text else []
    for k in reversed(range(len(found))):
        text = text[: found[k][0]] + RUN.format(k) + text[found[k][1] :]

    def back(line: str) -> str:  # a line with its runs written in again, as the shell it's handed reads it
        return RUN_AT.sub(lambda m: "$(" + found[int(m[1])][2] + ")", line)

    out = []
    for words in cmdwords.split(text):
        w = cmdwords.strip(words) or words  # n=$(pgrep -f x): nothing left once stripped but its run
        handed = cmdwords.handed(w)
        inner = [back(found[int(k)][2]) for word in w for k in RUN_AT.findall(word)]
        out.append(Command(w, inner + ([back(handed)] if handed else [])))
    return out


class _Loop:
    """One loop being read, with its kind, its condition's commands and its body's.

    in_body says whether its `do` was read."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.cond: list[Command] = []
        self.body: list[Command] = []
        self.in_body = False


def loops(cmds: list[Command]) -> list[tuple[list[Command], list[Command]]]:
    """Find each closed waiting loop among a line's commands, as its condition's commands and its body's.

    A waiting loop is a `while` or `until` one. The shell's own words before each command are taken off. A nested
    loop's commands are its outer loop's body too."""
    found: list[_Loop] = []
    open_: list[_Loop] = []
    for c in cmds:
        w = c.words
        while w:
            head = w[0]
            if head in LOOPS or head in COUNTED:
                open_.append(_Loop(head))
                w = [] if head in COUNTED else cmdwords.strip(w[1:])  # a for loop's list runs nothing
            elif head == "do" and open_ and not open_[-1].in_body:
                open_[-1].in_body = True
                w = cmdwords.strip(w[1:])
            elif head.startswith("done"):  # done, done), done}
                if open_:
                    found.append(open_.pop())
                w = []
            elif head in LEADS:
                w = cmdwords.strip(w[1:])
            elif head[:1] in "({" and len(head) > 1:  # (until ..., {while ...: the group's first command
                w = [head[1:]] + w[1:]
            else:
                break
        w = w or (c.words[-1:] if c.inner else [])  # do n=$(pgrep -f x): only an assignment, kept for its run
        for loop in open_ if w else ():
            (loop.body if loop.in_body else loop.cond).append(Command(w, c.inner))
    return [(f.cond, f.body) for f in found if f.kind in LOOPS]


def finds_others(c: Command) -> bool:
    """Say whether a command finds processes by name or by what they hold, rather than by a process ID.

    The module's table says which commands do. One that runs such a command inside its words does too, as
    `kill -0 $(pgrep x)` does."""
    if any(finds_others(i) for line in c.inner for i in commands(line)):
        return True
    w = cmdwords.plain(c.words)
    name = os.path.basename(w[0]) if w else ""
    if name in SIGNAL_ZERO:
        return "-0" in w[1:]
    flags = PID_FLAGS.get(name, ())  # -p and -p1234 alike
    return name in PROBES and not any(a.startswith(f) if len(f) == 2 else a == f for f in flags for a in w[1:])


def waits_on_others(cmd: str) -> bool:
    """Say whether a command line runs a sleeping loop whose exit test finds processes by name.

    The loop may be in the line itself, in a line it hands a shell (`bash -c`, `nohup sh -c ... &`) or runs in a
    `$(...)`, or in a heredoc it feeds a shell or writes to a script (shell_heredocs)."""
    cmds = commands(cmd)
    for cond, body in loops(cmds):
        names = [os.path.basename(c.words[0]) for c in cond + body]
        test = cond + body if any(n in EXITS for n in names) else cond
        if "sleep" in names and any(finds_others(c) for c in test):
            return True
    return any(waits_on_others(line) for line in [i for c in cmds for i in c.inner] + shell_heredocs(cmd))


SCRIPT = re.compile(r">\s*\S+\.(?:sh|bash|zsh)\b")  # output written to a shell script: `cat > wait.sh <<E`


def shell_heredocs(cmd: str) -> list[str]:
    """Return the body of each heredoc that a shell reads or that is written to a shell script.

    These are `bash <<E` and `cat > x.sh <<E`: shell the agent runs, where cmdwords leaves every heredoc's body out
    (without_heredocs). Any other heredoc's body is text, such as a commit message or a Python file, and isn't read."""
    lines, out, i = cmd.split("\n"), [], 0
    while i < len(lines):
        line, i = lines[i], i + 1
        for m in cmdwords.HEREDOC.finditer(line):
            start = i
            while i < len(lines) and lines[i].strip() != m.group(3):
                i += 1
            before = cmdwords.split(line[: m.start()])
            fed = bool(before) and os.path.basename((cmdwords.strip(before[-1]) or [""])[0]) in cmdwords.SHELLS
            if fed or SCRIPT.search(line):
                out.append("\n".join(lines[start:i]))
            i += 1
    return out


def own_note(yes: Yes) -> Said:
    """What the agent is told about a wait on what other sessions run."""
    return yes.tell(
        "Shabash: this loop ends only when no process by that name runs, and other sessions on this Mac start the "
        "same ones, so it can run for hours. Wait on your own process instead (`while kill -0 $pid`, the pid from "
        "`$!`), or on the background task's completion notice. Don't mention this note unless asked."
    )


def note(e: Event) -> Said | None:
    """Return the note for a shell step about to run that waits on what other sessions run, else None.

    The step may run in the foreground or the background. The note is own_note, rule R-wait-own. On for everyone, unlike the opt-in design checks: a wait left running holds the
    Mac for everyone in it, and the note costs nothing until a loop has this shape. Said each time, so a loop written
    again is told again; nothing is kept."""
    inp = e.get("tool_input")
    cmd = inp.get("command") if isinstance(inp, dict) and e.get("tool_name") == "Bash" else None
    if not (isinstance(cmd, str) and ("while" in cmd or "until" in cmd) and waits_on_others(cmd)):
        return None
    import rulebook

    return own_note(rulebook.get_always_yes("R-wait-own"))
