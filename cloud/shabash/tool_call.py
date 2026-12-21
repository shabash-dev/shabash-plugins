"""Read what a tool call did, from the event a hook is given.

That's what it printed, the shell command it ran without its heredocs' text, the folder a git command ran in,
the file an edit changes, the branch a command made and the flags of `gh pr create`.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, threadid, gitcmd  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from typing import Optional
    from session_types import Event, ChatPlace

    Opened = tuple[list[str], Optional[str]]  # opened_prs


EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def edited_path(e: Event) -> str | None:
    """The file an edit tool is about to change, or just changed: absolute."""
    if e.get("tool_name") not in EDIT_TOOLS:
        return None
    inp = e.get("tool_input") or {}
    p = inp.get("file_path") or inp.get("notebook_path") if isinstance(inp, dict) else None
    if not isinstance(p, str) or not p:
        return None
    return os.path.realpath(p if os.path.isabs(p) else os.path.join(e.get("cwd") or "", p))


def makes_git(e: Event) -> bool:
    """Whether the tool call made a commit or a branch.

    It did with a git commit, a command that makes a branch, or EnterWorktree.
    """
    cmd = command(e)
    return bool(runs_commit(cmd, e.get("cwd") or "") or new_branch_dir(cmd, e.get("cwd") or "")) or (
        e.get("tool_name") == "EnterWorktree"
    )


def runs_commit(cmd: str, cwd: str) -> bool:
    """Whether a shell command runs git commit, read word by word.

    Text that only names one (a grep's pattern, an echo, a loop that echoes it) doesn't; one in a loop's body, by git's
    path or in a `$(…)` does (commitchecks.runs_commit). The pattern is only a quick first look: commitchecks reads the
    words, and loads only when the text has git commit in it.
    """
    if not COMMIT_CMD.search(shell(cmd)):
        return False
    import commitchecks  # imports this module: loaded here, and only for a step that names a commit

    return commitchecks.runs_commit(cmd, cwd)


# a commit, stamped as it's made with the task the session has marked: which row it belongs to, from the agent's own
# word at that moment, not from how the session is split up afterwards, which can lump two tasks' commits on one
# row. One line each in ~/.shabash/commit-marks.jsonl.
COMMIT_CMD = gitcmd.COMMIT_CMD  # a command that runs git commit (one pattern with the engine)
PR_CMD = re.compile(r"\bgh\b[^|;&\n]*\bpr\s+create\b")
PR_WORD, CREATE_WORD = re.compile(r"\bpr\b"), re.compile(r"\bcreate\b")  # opened_prs's first look
PR_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+")
COMMIT_REPLY = re.compile(r"^\[([^\]\s]+)(?: \(root-commit\))? ([0-9a-f]{7,40})\] (.+)$", re.M)


def reply(e: Event) -> str:
    """Return what a tool printed, whatever shape the agent sends it in.

    The shapes are {"stdout": …}, {"output": …}, content blocks, an MCP call's result, {"content": [blocks]} and
    a string.
    """
    out = e.get("tool_response")
    if isinstance(out, dict):
        return "\n".join(x for x in (_said(out.get(k)) for k in ("stdout", "output", "content", "result")) if x)
    return _said(out)


def _said(out: object) -> str:
    """A part of a tool's reply as text: content blocks by their text, anything else as it reads."""
    if isinstance(out, list):
        return "\n".join(str(x.get("text") if isinstance(x, dict) else x) for x in out)
    return str(out or "")


def command(e: Event) -> str:
    """The shell command a tool ran, as one string, whatever shape the agent sends it in."""
    inp = agentio.tool_input(e)
    cmd = inp.get("command") or inp.get("cmd") or ""
    return " ".join(cmd) if isinstance(cmd, list) else str(cmd)


# the folder a command's commit ran in: `git -C <dir> commit`, else the last `cd <dir>` before it, so a commit
# made in a work copy with `cd <copy> && git commit -q` is looked for in that copy, not the chat's folder
CD = re.compile(r"(?:^|[;&|(]\s*)cd[ \t]+(\"[^\"]+\"|'[^']+'|[^\s;&|)]+)", re.M)
# a heredoc's body is text the command passes along (a commit message, a script), never commands it runs
WORD = re.compile(r"\w+")


def shell(cmd: str) -> str:
    """Return a command without its heredocs' text, so only what it runs is left.

    It's for telling a commit from text that mentions one, such as a commit message saying "git -C … commit".

    Each `<<` through the first later line that is its word alone (spaces and tabs around it) becomes `<<`. A word
    with no quote around it may close on a shorter start of itself (`<<EOFX` closes on a line `EOF`), as the earlier
    bash-like reading did; a heredoc with no closing line stays. One pass: the lines are indexed by their text first,
    never tried again from each `<<`, which takes minutes on a long command.
    """
    import bisect

    starts = [0] + [i + 1 for i, ch in enumerate(cmd) if ch == "\n"]
    lines: dict[str, list[int]] = {}  # a line's text, stripped of spaces and tabs: which lines have it
    for k, a in enumerate(starts):
        b = cmd.find("\n", a)
        lines.setdefault(cmd[a : b if b >= 0 else len(cmd)].strip(" \t"), []).append(k)
    sizes = sorted({len(x) for x in lines if x}, reverse=True)
    out, pos, q = [], 0, cmd.find("<<")
    while q >= 0:
        i = q + 2 + cmd.startswith("-", q + 2)
        while i < len(cmd) and cmd[i] in " \t":
            i += 1
        quote = cmd[i] if i < len(cmd) and cmd[i] in "'\"" else ""
        w = WORD.match(cmd, i + len(quote))
        nl = cmd.find("\n", w.end()) if w else -1
        end = None
        if w and nl >= 0:
            for n in [len(w.group())] if quote else [n for n in sizes if n <= len(w.group())]:
                if quote and not cmd.startswith(quote, w.end()):
                    break
                found = lines.get(w.group()[:n], [])
                j = bisect.bisect_left(found, bisect.bisect_right(starts, nl))
                if j < len(found):
                    b = cmd.find("\n", starts[found[j]])
                    end = b if b >= 0 else len(cmd)
                    break
        if end is None:
            q = cmd.find("<<", q + 1)
            continue
        out.append(cmd[pos:q] + "<<")
        pos = end
        q = cmd.find("<<", end)
    out.append(cmd[pos:])
    return "".join(out)


# a description written inline as `"$(cat <<'EOF'` … `EOF` `)"`: the heredoc's text, in double quotes, is what the shell
# gives the flag. Its closing line is the first that is its word alone (spaces and tabs around it), as shell() reads
INLINE_CAT = re.compile(
    r"\"\$\(\s*cat[ \t]+<<(-?)[ \t]*(['\"]?)([A-Za-z0-9_-]+)\2[ \t]*(?=\n)((?:\n(?![ \t]*\3[ \t]*(?:\n|$))[^\n]*)*)\n[ \t]*\3[ \t]*\n\s*\)\""
)


def inlined(cmd: str) -> str:
    """Write each heredoc a command passes as quoted text as the text itself.

    Each `"$(cat <<W … W)"` becomes the double-quoted text it gives (trailing newlines off, a `<<-` body's
    leading tabs off), so the text a flag is given is read as that flag's own word: shell() alone takes the body
    of `gh pr create --body "$(cat <<'EOF' …` out, and lines in it would go unseen.
    """

    def text(m: re.Match[str]) -> str:
        body = m.group(4)[1:]  # its lines, each after a newline
        body = re.sub(r"(?m)^\t+", "", body) if m.group(1) else body
        return '"' + body.rstrip("\n").replace("\\", "\\\\").replace('"', '\\"') + '"'

    return INLINE_CAT.sub(text, cmd)


def commit_dir(cmd: str, cwd: str) -> str:
    """Return the folder a command's git commit ran in.

    It's cwd when the command doesn't say, or says it with a variable.
    """
    cmd = shell(cmd)
    m = COMMIT_CMD.search(cmd)
    return (ran_in(cmd, m, cwd) or cwd) if m else cwd


def says_commit_folder(cmd: str, cwd: str) -> bool:
    """Whether a command's words say where its git commit ran.

    They don't when only the shell knew, as after `cd "$W"`.
    """
    cmd = shell(cmd)
    m = COMMIT_CMD.search(cmd)
    return not m or ran_in(cmd, m, cwd) is not None


def commit_folder(e: Event) -> str:
    """Return the folder a tool call's git commit ran in.

    It's commit_dir's answer, from the chat's folder when the command doesn't say.
    """
    return commit_dir(command(e), e.get("cwd") or "")


def ran_in(cmd: str, m: re.Match[str], cwd: str) -> str | None:
    """Return the folder a git command ran in, or None when a variable names it.

    m is the git command matched in cmd. The folder is where its own options put it (gitcmd.git_args: -C,
    --work-tree, --git-dir), from where the cds before it took the shell, each from where the one before left it
    (`cd .. && cd ..` is two up), else cwd. A variable can't be read from the text.
    """
    d = cwd
    for x in CD.finditer(cmd[: m.start()]):
        d = os.path.join(d, os.path.expanduser(x.group(1).strip("\"'")))
    got = gitcmd.git_args(shlex_split(m.group(0)), d)
    d = got[1] if got else d
    return None if "$" in d or "`" in d else os.path.normpath(os.path.join(cwd, d))


def opened_prs(e: Event) -> list[Opened]:
    """List each PR a command opens, as its words and the folder it runs in.

    Its words are `gh pr create`'s from `create` on, as the shell gives them; the folder is None when only the shell
    knew it. The command is read word by word (ghsteps.creates), so text that only names one (a grep's pattern, an
    echo, a commit message) opens none. The words are only a quick first look: ghsteps loads only for a command with
    `pr` and then `create` in it. For what's recorded once it ran; the holds before it read the pattern (PR_CMD).
    """
    cmd = command(e)
    pr = PR_WORD.search(cmd)
    if not pr or not CREATE_WORD.search(cmd, pr.end()):
        return []
    import ghsteps

    return ghsteps.creates(cmd, e.get("cwd") or "")


def pr_folder(e: Event) -> str:
    """Return the folder the first PR a step opens is opened in, its commit's when it opens none.

    commit_folder gives the commit's.     It's the chat's folder when only the shell knew it.
    """
    opened = opened_prs(e)
    return (opened[0][1] or e.get("cwd") or "") if opened else commit_folder(e)


# gh pr create's own flags that take a value, so a value such as `--body -d` is never read as a flag
CREATE_VALUED = {"-B", "--base", "-b", "--body", "-F", "--body-file", "-H", "--head", "-t", "--title", "-a",
                 "--assignee", "-l", "--label", "-m", "--milestone", "-p", "--project", "-r", "--reviewer", "-R",
                 "--repo", "-T", "--template", "--recover"}  # fmt: skip
# the ones that say what a PR is, as create_flag takes them
HEAD, BASE, REPO, TITLE = ("--head", "-H"), ("--base", "-B"), ("--repo", "-R"), ("--title", "-t")


def create_flag(words: list[str], flags: tuple[str, ...]) -> str | None:
    """Return the value the words that open a PR give a flag, or None when they give none.

    The words are `gh pr create`'s, and the flag is HEAD, BASE or another here.     The last one given is what gh takes.
    """
    given = [value for name, value in gh_flags(words, CREATE_VALUED) if name in flags]
    return (given[-1] or None) if given else None


def gh_flags(words: list[str], valued: set[str]) -> list[tuple[str, str | None]]:
    """List the flags in a gh command's words, each with the value it's given, None for one given alone.

    gh reads flags with github.com/spf13/pflag: a value is after an `=`, the rest of a short flag's word (-Bmain) or
    the next word, and short flags may be joined in one word (-fd). A word that's the value of a flag in valued is
    never a flag itself, and nothing after `--` is.
    """
    found: list[tuple[str, str | None]] = []
    rest = iter(words)
    for word in rest:
        if word == "--":
            break
        if word.startswith("--"):
            name, eq, given = word.partition("=")
            value: str | None = given if eq else None
            if not eq and name in valued:
                value = next(rest, None)
            found.append((name, value))
            continue
        letters = word[1:] if word.startswith("-") else ""
        while letters:
            name, letters = "-" + letters[0], letters[1:]
            if name in valued or letters.startswith("="):
                value = letters.removeprefix("=")
                if not letters:
                    value = next(rest, None)
                found.append((name, value))
                break
            found.append((name, None))
    return found


# a `gh pr create` flag naming a branch, --head (-H) or --base (-B), and its value, as the holds read it from the text
PR_FLAG = re.compile(r"(--head|-H|--base|-B)(?:=|[ \t]+)(\"[^\"]+\"|'[^']+'|[^\s;&|]+)")


def pr_ids(raw: str, n: int) -> list[str | None]:
    """List the task ID each PR a command opens carries in its description, None where it has none.

    raw is the command as Claude wrote it, with its n `gh pr create`s, heredocs included (shell() takes them
    out), and each ID (threadid.pr_line) is read from its own part: from its `gh pr create` to the next.

    When the raw text doesn't show the same n creates (a description that quotes the command), only a lone create is
    read, from the whole command; else none is (each PR is then its branch's).
    """
    parts = list(PR_CMD.finditer(raw))
    if len(parts) == n:
        ends = [x.start() for x in parts[1:]] + [len(raw)]
        return [threadid.in_pr(raw[m.start() : end]) for m, end in zip(parts, ends)]
    return [threadid.in_pr(raw)] if n == 1 else [None] * n


def pr_flag(cmd: str, m: re.Match[str], long: str) -> str | None:
    """Return the value a command that opens a PR gives one of its flags, or None when it gives none.

    The command is the `gh pr create` m in cmd, read alone. long: "--head" or "--base", whose one-letter
    form counts too.
    """
    one = m.group(0) + cmd[m.end() :].split("\n", 1)[0].split("&&", 1)[0].split(";", 1)[0]
    short = "-" + long[2].upper()
    return next((x.group(2).strip("\"'") for x in PR_FLAG.finditer(one) if x.group(1) in (long, short)), None)


def expanded(value: str | None) -> bool:
    """Whether a value is one the shell fills in when it runs.

    Such as `$b`, `${b}`, `$(...)` or a backtick: its words in the command aren't what gh was given, so `--head
    $b` in a loop is never stamped as the branch `$b`.
    """
    return bool(value) and ("$" in str(value) or "`" in str(value))


def pr_branch(cmd: str, m: re.Match[str], w: ChatPlace | None) -> str | None:
    """Return the branch a command opens a PR from.

    The command is the `gh pr create` m in cmd: its --head, else the branch checked out where it ran.
    """
    return pr_flag(cmd, m, "--head") or (w.branch if w else None)


def pr_base(cmd: str, m: re.Match[str]) -> str | None:
    """Return the branch a command opens a PR into, or None when it doesn't say.

    The command is the `gh pr create` m in cmd, and the branch its --base. With none, it's gh's own default, the
    repo's default branch.
    """
    return pr_flag(cmd, m, "--base")


# a command that makes a branch: a work copy with its own (`git worktree add -b x <dir>`), or a new branch where it runs
NEW_BRANCH = re.compile(
    r"\bgit(?:[ \t]+-C[ \t]+(?:\"[^\"]+\"|'[^']+'|[^\s;&|]+))?[ \t]+(worktree[ \t]+add|switch[ \t]+(?:-c|-C|--create)|checkout[ \t]+-[bB])\b([^;&|\n]*)"
)
WORKTREE_OPTS_WITH_VALUE = ("-b", "-B", "--reason")


def new_branch_dir(cmd: str, cwd: str) -> tuple[str, str] | None:
    """Return the folder and name of the branch a command just made, or None when it made none.

    The folder is a new work copy's own, or where `git switch -c` ran (its -C, else the last cd before it, as for
    a commit). None too when the branch has no name in the command, or the folder is in a variable.
    """
    cmd = shell(cmd)
    m = NEW_BRANCH.search(cmd)
    base = ran_in(cmd, m, cwd) if m else None
    if not m or not base:
        return None
    words = shlex_split(m.group(2))
    if not m.group(1).startswith("worktree"):  # switch -c <name>, checkout -b <name>
        return (base, words[0]) if words and not words[0].startswith("-") else None
    name, path, skip = None, None, None
    for w in words:
        if skip:
            name = w if skip in ("-b", "-B") else name
            skip = None
        elif w in WORKTREE_OPTS_WITH_VALUE:
            skip = w
        elif not w.startswith("-") and path is None:
            path = os.path.expanduser(w)
    if not name or not path or "$" in path or "`" in path:
        return None
    return os.path.normpath(os.path.join(base, path)), name


def shlex_split(text: str) -> list[str]:
    """Split a command's arguments into words, with their quotes taken off.

    [] when they don't parse (an open quote).
    """
    import shwords

    try:
        return shwords.split_words(text)
    except ValueError:
        return []


def edit_views(e: Event) -> list[Event]:
    """Return the step as the checks that read an edit see it, one edit for each file.

    It's the step itself for an edit tool of Claude Code's or Cursor's, and for a step that wrote no file; for a
    Codex apply_patch (which names several files) or a list Shabash's helper saved, an Edit of each file it
    wrote.
    """
    if e.get("tool_name") in EDIT_TOOLS:
        return [e]
    return [{**e, "tool_name": "Edit", "tool_input": {"file_path": p}} for p in agentio.written(e)] or [e]
