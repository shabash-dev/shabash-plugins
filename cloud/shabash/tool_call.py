"""A tool call as the hooks read it: what it printed, the shell command it ran without its heredocs' text, the
folder a git command ran in, the file an edit changes, the branch a command made and the flags of `gh pr create`.
Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, threadid, gitcmd  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from session_types import Event, Place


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
    """The tool call made a commit or a branch: a git commit, a command that makes a branch, or EnterWorktree."""
    cmd = command(e)
    return bool(COMMIT_CMD.search(shell(cmd)) or new_branch_dir(cmd, e.get("cwd") or "")) or (
        e.get("tool_name") == "EnterWorktree"
    )


# a commit, stamped as it's made with the task the session has marked: which row it belongs to, from the agent's own
# word at that moment, not from how the session is split up afterwards (30 Sep: a carousel commit showed on the
# one-liner's row because the sorter lumped the two). One line each in ~/.shabash/commit-marks.jsonl.
COMMIT_CMD = gitcmd.COMMIT_CMD  # a command that runs git commit (one pattern with the engine)
PR_CMD = re.compile(r"\bgh\b[^|;&\n]*\bpr\s+create\b")
PR_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+")
COMMIT_REPLY = re.compile(r"^\[([^\]\s]+)(?: \(root-commit\))? ([0-9a-f]{7,40})\] (.+)$", re.M)


def reply(e: Event) -> str:
    """What a tool printed, whatever shape the agent sends it in ({"stdout": …}, {"output": …}, content blocks, an MCP
    call's result, {"content": [blocks]}, a string)."""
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


# the folder a command's commit ran in: `git -C <dir> commit`, else the last `cd <dir>` before it (8 Oct: a commit
# made in a work copy with `cd <copy> && git commit -q` was looked for in the chat's folder, and went unstamped)
CD = re.compile(r"(?:^|[;&|(]\s*)cd[ \t]+(\"[^\"]+\"|'[^']+'|[^\s;&|)]+)", re.M)
# a heredoc's body is text the command passes along (a commit message, a script), never commands it runs
WORD = re.compile(r"\w+")


def shell(cmd: str) -> str:
    """A command without its heredocs' bodies: what it runs, for telling a commit from text that mentions one (8 Oct:
    a commit message saying "git -C … commit" was read as where the commit ran). Each `<<` through the first later
    line that is its word alone (spaces and tabs around it) becomes `<<`. A word with no quote around it may close on
    a shorter start of itself (`<<EOFX` closes on a line `EOF`), as bash's reading did here before; a heredoc with no
    closing line stays. One pass: the lines are indexed by their text first (26 Oct: the pattern this replaced tried
    every line again from each `<<`, minutes on a long word after one)."""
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
    """The command with each `"$(cat <<W … W)"` written as the double-quoted text it gives (trailing newlines off, a
    `<<-` body's leading tabs off), so the text a flag is given is read as that flag's own word (1 Dec: shell() took
    the body of `gh pr create --body "$(cat <<'EOF' …` out, and its `Over the size:` line went unseen)."""

    def text(m: re.Match[str]) -> str:
        body = m.group(4)[1:]  # its lines, each after a newline
        body = re.sub(r"(?m)^\t+", "", body) if m.group(1) else body
        return '"' + body.rstrip("\n").replace("\\", "\\\\").replace('"', '\\"') + '"'

    return INLINE_CAT.sub(text, cmd)


def commit_dir(cmd: str, cwd: str) -> str:
    """The folder the command's `git commit` ran in, or cwd when it doesn't say, or says it with a variable."""
    cmd = shell(cmd)
    m = COMMIT_CMD.search(cmd)
    return (ran_in(cmd, m, cwd) or cwd) if m else cwd


def commit_folder(e: Event) -> str:
    """The folder a tool's `git commit` ran in (commit_dir), from the chat's folder when the command doesn't say."""
    return commit_dir(command(e), e.get("cwd") or "")


def ran_in(cmd: str, m: re.Match[str], cwd: str) -> str | None:
    """The folder the git command m matched in cmd ran in: where its own options put it (gitcmd.git_args: -C,
    --work-tree, --git-dir), from the last cd before it, else cwd. None when that's in a variable, which can't be read
    from the text."""
    cds = [x.group(1) for x in CD.finditer(cmd[: m.start()])]
    d = os.path.expanduser((cds[-1] if cds else cwd).strip("\"'"))
    got = gitcmd.git_args(shlex_split(m.group(0)), d)
    d = got[1] if got else d
    return None if "$" in d or "`" in d else os.path.normpath(os.path.join(cwd, d))


# a `gh pr create` flag naming a branch, --head (-H) or --base (-B), and its value
PR_FLAG = re.compile(r"(--head|-H|--base|-B)[ \t=]+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)")


def pr_ids(raw: str, n: int) -> list[str | None]:
    """The thread ID each of a command's n `gh pr create`s carries in its description (threadid.pr_line), read from
    the command as Claude wrote it, heredocs included (shell() takes them out), each from its own part: from its
    `gh pr create` to the next. When the raw text doesn't show the same n creates (a description that quotes the
    command), only a lone create is read, from the whole command; else none is (each PR is then its branch's)."""
    parts = list(PR_CMD.finditer(raw))
    if len(parts) == n:
        ends = [x.start() for x in parts[1:]] + [len(raw)]
        return [threadid.in_pr(raw[m.start() : end]) for m, end in zip(parts, ends)]
    return [threadid.in_pr(raw)] if n == 1 else [None] * n


def pr_flag(cmd: str, m: re.Match[str], long: str) -> str | None:
    """The value the `gh pr create` m in cmd gives a branch flag (long: "--head" or "--base", or its one-letter
    form), read from that command alone; None when it gives none."""
    one = m.group(0) + cmd[m.end() :].split("\n", 1)[0].split("&&", 1)[0].split(";", 1)[0]
    short = "-" + long[2].upper()
    return next((x.group(2).strip("\"'") for x in PR_FLAG.finditer(one) if x.group(1) in (long, short)), None)


def expanded(value: str | None) -> bool:
    """A value the shell fills in when it runs (`$b`, `${b}`, `$(...)` or a backtick): its words in the command aren't
    what gh was given (7 Nov: `--head $b` in a loop was stamped as the branch `$b`)."""
    return bool(value) and ("$" in str(value) or "`" in str(value))


def pr_branch(cmd: str, m: re.Match[str], w: Place | None) -> str | None:
    """The branch the `gh pr create` m in cmd opens a PR from: its --head, else the branch checked out where it ran."""
    return pr_flag(cmd, m, "--head") or (w[2] if w else None)


def pr_base(cmd: str, m: re.Match[str]) -> str | None:
    """The branch the `gh pr create` m in cmd opens a PR into: its --base, else None (gh's own default, the repo's
    default branch)."""
    return pr_flag(cmd, m, "--base")


# a command that makes a branch: a work copy with its own (`git worktree add -b x <dir>`), or a new branch where it runs
NEW_BRANCH = re.compile(
    r"\bgit(?:[ \t]+-C[ \t]+(?:\"[^\"]+\"|'[^']+'|[^\s;&|]+))?[ \t]+(worktree[ \t]+add|switch[ \t]+(?:-c|-C|--create)|checkout[ \t]+-[bB])\b([^;&|\n]*)"
)
WORKTREE_OPTS_WITH_VALUE = ("-b", "-B", "--reason")


def new_branch_dir(cmd: str, cwd: str) -> tuple[str, str] | None:
    """(folder, branch) a command just made a branch in: a new work copy's own folder, or where `git switch -c` ran
    (its -C, else the last cd before it, as for a commit), and the name it gave the branch. None when the command
    makes no named branch, or the folder is in a variable."""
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
    """Words of a command's arguments, quotes taken off; [] when they don't parse (an open quote)."""
    import shwords

    try:
        return shwords.words(text)
    except ValueError:
        return []


def edit_views(e: Event) -> list[Event]:
    """The step as the checks that read an edit see it: itself for an edit tool of Claude Code's or Cursor's; for a
    Codex apply_patch (which names several files) or a list Shabash's helper saved, an Edit of each file it wrote."""
    if e.get("tool_name") in EDIT_TOOLS:
        return [e]
    return [{**e, "tool_name": "Edit", "tool_input": {"file_path": p}} for p in agentio.written(e)] or [e]
