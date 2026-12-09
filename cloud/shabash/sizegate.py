"""A PR's size is asked about once, at `gh pr create` (Robin, 5 Nov: "a pr that's 15k lines should never happen").
On 4 Nov the security removal went out as one PR of 15,000 lines: the prompt hook's note to split it showed on every
message, and Claude went past it. Here Claude's first `gh pr create` past the team's size (gates.budget: rules.json's
pr_lines, else levers.PR_LINES) is refused, with how to split it.

The PR is counted as GitHub will show it: the commits of the branch it opens from (its --head, else the branch checked
out), against the branch it goes into (its --base, else the repo's default branch), lockfiles and snapshots left out
(gates.diff_lines). A thread's PR is counted against its chat's branch, never the default branch, which a chat's
branch is often far ahead of. One PR isn't held: a chat's own branch into the default branch, which carries every
thread already reviewed (checklist.is_chat_branch).

Nothing is held where the folder isn't one Shabash knows, the person hasn't added the pr-size block for the repo (blocks.py), or the size can't be counted (no
such branch here): a count not seen holds nothing, as the note's own count does. Nor is a create whose folder is in a
variable (`cd "$W"`), which can't be read from the text, or one from a
fork's branch (--head owner:branch), which isn't on this Mac. before_tool.held runs this for a command that says
`pr create`.

The size is a soft rule (Robin, 14 Nov: "a soft rule. it doesn't have to be exact"; 24 Nov: "the 400 line limit
should be soft / medium limit not hard stop from merging"): Claude's own reason lets a PR of any size through, a line
`Over the size: <why>` in its description (passes), and a merge or marking a PR ready is never held for its size.
At create the reason can be in --body (quoted, or a heredoc's text in `"$(cat <<'EOF' … EOF)"`) or in a --body-file,
read from the folder the create runs in and only inside the repo (trust rule 1); never in another command's text, a
heredoc of its own, stdin or the title. A refusal names a --body-file it didn't read, and says to use --body.
"""

from __future__ import annotations

import os, re

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event
    from rulebook import Said

# Claude's own reason, enough for a PR of any size (passes)
REASON = re.compile(r"^Over the size: ([^\n]*)", re.M)
REASON_LINE = "Over the size: <why this work can't be split>"


def held(e: Event, home: str) -> Said | None:
    """Why this `gh pr create` is refused for its size, or None."""
    import chat_place, checklist, gates, repotop, rulebook, threadgate, tool_call

    cwd = e.get("cwd")
    cmd = tool_call.command(e)
    run = threadgate.unquoted(tool_call.shell(cmd))
    if not cwd:
        return None
    for k, m in enumerate(tool_call.PR_CMD.finditer(run)):
        d = tool_call.ran_in(run, m, cwd)
        w = chat_place.repo_at(d, home) if d else None
        if not d or not w:
            continue  # a folder in a variable, or one Shabash doesn't know
        due = rulebook.due(w[1])
        size, current = due.rule("R-pr-size"), due.rule("R-pr-base-current")
        if not size:
            continue
        head = tool_call.pr_branch(run, m, w)
        default = chat_place.default_of(w[0])
        base = tool_call.pr_base(run, m) or default
        if not head or ":" in head or not base:
            continue  # a fork's branch (owner:branch) isn't on this Mac to count
        if base == default and checklist.is_chat_branch(w[0]["key"], head):
            continue
        n = gates.lines_into(d, base, head)
        rules = gates.repo_rules(w[1])
        limit = gates.budget(rules)
        if n is None or n <= limit:
            continue
        # a reason counts only in this create's own description, never in an echo before or after it
        words = _create_words(cmd, k)
        text, unread = _body_file(words, d, w[1], repotop.toplevel(d))
        if not passes(_body_given(words) + "\n" + text):
            # the count holds the default branch's own commits that the base lacks: brought up first, never split
            extra = gates.inflated(d, base, head, default) if default and base != default else None
            if current and extra and default:
                return current.refuse(
                    f"`{head}`'s PR is held for now: "
                    + gates.inflated_words(base, default, extra, n)
                    + " Then try again."
                )
            return size.refuse(
                refused(head, base, n, *gates.budget_said(rules)) + (" " + unread_words(unread) if unread else "")
            )
    return None


# where a simple command ends: a new line, ;, &, && or a pipe (read in the command with its quotes blanked)
COMMAND_END = re.compile(r"[\n;&|]")


def _create_words(cmd: str, k: int) -> list[str]:
    """The k-th `gh pr create` in cmd as the shell gives its words, a `"$(cat <<'EOF' …)"` as its text
    (tool_call.inlined); [] for words that don't parse (an open quote), so the size holds. Read only for a create past
    the size: inlined reads to the end of the command from each heredoc that doesn't close."""
    import cmdwords, shwords, threadgate, tool_call

    sh = tool_call.shell(tool_call.inlined(cmd))
    run = threadgate.unquoted(sh)  # its heredocs' text is in quotes, blanked here as shell() takes it out of held's
    m = next((x for i, x in enumerate(tool_call.PR_CMD.finditer(run)) if i == k), None)
    if not m:
        return []
    end = COMMAND_END.search(run, m.end())
    try:
        return shwords.words(cmdwords.uncommented(sh[m.start() : end.start() if end else len(sh)]))
    except ValueError:
        return []


def _flag_value(words: list[str], flags: tuple[str, ...]) -> str | None:
    """The value a create's words give one of flags (`--x v`, `--x=v`, `-x v` or `-xv`), the last one as gh takes it."""
    got = None
    for i, w in enumerate(words):
        if w in flags and i + 1 < len(words):
            got = words[i + 1]
        else:
            joined = ((w, f + "=" if f.startswith("--") else f) for f in flags)
            got = next((x[len(f) :] for x, f in joined if x.startswith(f)), got)
    return got


BODY_FLAGS = ("--body", "-b")
BODY_FILE_FLAGS = ("--body-file", "-F")
STDIN = "-"  # gh's name for a description read from stdin (`--body-file -`)


def _body_given(words: list[str]) -> str:
    """The description a create's words give inline (--body, -b, --body=); "" for none."""
    return _flag_value(words, BODY_FLAGS) or ""


def _body_file(words: list[str], d: str, *tops: str) -> tuple[str, str]:
    """The text of the description file a create's words name (--body-file, -F), from the folder it runs in, only
    inside the repo (tops: its folder, and the work copy the create runs in) or the one Shabash wrote for a recorded
    thread's PR (threadfiles.pr_file, its own), and the name it gave when it names one Shabash doesn't read: one outside the repo (trust rule 1: only the person's
    ticked folder), stdin (`-`) or one in a variable. ("", "") when it names none or one that can't be read (gh says
    so itself); its words then can't be seen, and the size holds. Bytes that aren't text are left out, never an error
    that lets it through."""
    import own, reads, threadfiles

    given = _flag_value(words, BODY_FILE_FLAGS)
    if not given:
        return "", ""
    if given == STDIN or "$" in given:
        return "", given
    path = os.path.realpath(os.path.join(d, os.path.expanduser(given)))
    mine = threadfiles.pr_file(path)  # Shabash's own file, not the person's: no read of theirs to record
    if not mine and not any(path.startswith(os.path.realpath(t) + os.sep) for t in tops if t):
        return "", given  # only a file in the repo the PR is made in (trust rule 1: its ticked folder)
    try:
        if mine:
            with own.open_text(path, errors="ignore") as fh:
                return str(fh.read(1 << 16)), ""
        with reads.at(os.path.dirname(path), "chat-tracking").open_text(os.path.basename(path), errors="ignore") as fh:
            return str(fh.read(1 << 16)), ""
    except OSError:
        return "", ""


def unread_words(given: str) -> str:
    """What Claude is told, after a refusal for the size, about the description file it named that Shabash doesn't
    read, so it gives its reason where the hold sees it."""
    where = "the one on stdin (`--body-file -`)" if given == STDIN else f"`{given}`"
    return (
        f"Shabash reads a PR's description from --body, or a --body-file inside this repo, so it didn't read {where}: "
        "give the description with --body \"$(cat <<'EOF' … EOF)\" instead."
    )


def passes(text: str) -> bool:
    """Whether text (a create's own words and its description) carries Claude's `Over the size: <why>` line, at least
    levers.SIZE_REASON_CHARS long, quotes and spaces not counted, which lets a PR of any size through."""
    import levers

    return any(len(r.group(1).strip().strip("'\"").strip()) >= levers.SIZE_REASON_CHARS for r in REASON.finditer(text))


def refused(head: str, base: str, n: int, limit: str, unread: str) -> str:
    """What Claude is told when a PR it opens is past the size (limit and unread: gates.budget_said)."""
    import note_text

    return (
        f"`{head}` is {n:,} changed lines against `{base}`, over {limit} for one PR.{unread} Split what can be "
        f"split into PRs under the size, each into `{base}`: keep the first part's steps on this task's list, "
        f"{note_text.FILE_REST}. Move the first part to a branch of its own from `{base}`, check it works and open its "
        f"PR. If it can't be split, add a line `{REASON_LINE}` to the PR's description, on a line of its own, and run "
        "it again."
    )
