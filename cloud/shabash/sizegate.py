"""Ask once about a PR far past the team's size, as the agent opens it.

That's at `gh pr create`, so such a PR never opens unasked.

A note in the prompt hook alone can be gone past on every message. Here Claude's first `gh pr create` past the team's
size (gates.read_pr_budget: rules.json's pr_lines, else levers.PR_LINES) is refused, with how to split it.

The PR is counted as GitHub will show it: the commits of the branch it opens from (its --head, else the branch checked
out), against the branch it goes into (its --base, else the repo's default branch), lockfiles and snapshots left out
(gates.diff_lines). A thread's PR is counted against its chat's branch, never the default branch, which a chat's
branch is often far ahead of. One PR isn't held: a chat's own branch into the default branch, which carries every
thread already reviewed (listindex.is_chat_branch).

Nothing is held where the folder isn't one Shabash knows, the person hasn't added the pr-size block for the repo
(blocks.py), or the size can't be counted (no such branch here): a count not seen holds nothing, as the note's own
count does. Nor is a create whose folder is in a variable (`cd "$W"`), which can't be read from the text, or one from
a fork's branch (--head owner:branch), which isn't on this Mac. before_tool.held runs this for a command that says `pr
create`.

The size is a soft rule, never exact and never a stop at merging: Claude's own reason lets a PR of any size through, a
line `Over the size: <why>` in its description (passes), and a merge or marking a PR ready is never held for its size.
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
    """Say why a command that opens a PR is refused for the PR's size, or None when it may go on.

    The command is `gh pr create`.
    """
    import chat_place, default_branch, gates, listindex, repotop, threadgate, tool_call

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
        due = repotop.due(w.folder)
        size, current = due.rule("R-pr-size"), due.rule("R-pr-base-current")
        if not size:
            continue
        head = tool_call.pr_branch(run, m, w)
        default = default_branch.one_default_here(d, w.project)
        base = tool_call.pr_base(run, m) or default
        if not head or ":" in head or not base:
            continue  # a fork's branch (owner:branch) isn't on this Mac to count
        if base == default and listindex.is_chat_branch(w.project["key"], head):
            continue
        n = gates.lines_into(d, base, head)
        rules = gates.repo_rules(w.folder)
        limit = gates.read_pr_budget(rules)
        if n is None or n <= limit:
            continue
        # a reason counts only in this create's own description, never in an echo before or after it
        words = _create_words(cmd, k)
        text, unread = _body_file(words, d, w.folder, repotop.toplevel(d))
        if not passes(_body_given(words) + "\n" + text):
            # the count holds the default branch's own commits that the base lacks: brought up first, never split
            extra = gates.count_inflating_commits(d, base, head, default) if default and base != default else None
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
    """Return the words of one of a command's PR creates, as the shell gives them.

    It's the k-th `gh pr create` in cmd, a `"$(cat <<'EOF' …)"` given as its text (tool_call.inlined); []
    for words that don't parse (an open quote), so the size holds.

    Read only for a create past the size: inlined reads to the end of the command from each heredoc that doesn't
    close.
    """
    import cmdwords, shwords, threadgate, tool_call

    sh = tool_call.shell(tool_call.inlined(cmd))
    run = threadgate.unquoted(sh)  # its heredocs' text is in quotes, blanked here as shell() takes it out of held's
    m = next((x for i, x in enumerate(tool_call.PR_CMD.finditer(run)) if i == k), None)
    if not m:
        return []
    end = COMMAND_END.search(run, m.end())
    try:
        return shwords.split_words(cmdwords.uncommented(sh[m.start() : end.start() if end else len(sh)]))
    except ValueError:
        return []


def _flag_value(words: list[str], flags: tuple[str, ...]) -> str | None:
    """Return the value a command's words give a flag, the last one when given twice, or None.

    The flag is any of flags (`--x v`, `--x=v`, `-x v` or `-xv`); the last one is what gh takes.
    """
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
    """Return the description a PR's create command gives inline, empty when it gives none.

    It's given with --body, -b or --body=.
    """
    return _flag_value(words, BODY_FLAGS) or ""


def _body_file(words: list[str], d: str, *tops: str) -> tuple[str, str]:
    """Read the description file a PR's create command names, or give its name back unread.

    The answer is (its text, the name not read). The file is --body-file's or -F's, from the folder the
    create runs in, only inside the repo (tops: its folder, and the work copy the create runs in) or the one
    Shabash wrote for a recorded thread's PR (threadpr.pr_file, its own). A name is given back for one
    outside the repo (trust rule 1: only the person's ticked folder), stdin (`-`) or one in a variable.

    ("", "") when it names none or one that can't be read (gh says so itself); its words then can't be seen, and the
    size holds. Bytes that aren't text are left out, never an error that lets it through.
    """
    import own, reads, threadpr

    given = _flag_value(words, BODY_FILE_FLAGS)
    if not given:
        return "", ""
    if given == STDIN or "$" in given:
        return "", given
    path = os.path.realpath(os.path.join(d, os.path.expanduser(given)))
    mine = threadpr.pr_file(path)  # Shabash's own file, not the person's: no read of theirs to record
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
    """Tell the agent which description file Shabash didn't read, and how to give the description instead.

    It follows a refusal for the size, so Claude gives its reason where the hold sees it.
    """
    where = "the one on stdin (`--body-file -`)" if given == STDIN else f"`{given}`"
    return (
        f"Shabash reads a PR's description from --body, or a --body-file inside this repo, so it didn't read {where}: "
        "give the description with --body \"$(cat <<'EOF' … EOF)\" instead."
    )


def passes(text: str) -> bool:
    """Whether a PR's description gives a long enough reason for being over the size.

    It's Claude's `Over the size: <why>` line in text, at least levers.SIZE_REASON_CHARS long, quotes and
    spaces at its ends not counted, which lets a PR of any size through.
    """
    import levers

    return any(len(r.group(1).strip().strip("'\"").strip()) >= levers.SIZE_REASON_CHARS for r in REASON.finditer(text))


def refused(head: str, base: str, n: int, limit: str, unread: str) -> str:
    """Tell the agent that the PR it opens is past the size, and how to split it or say why it can't be.

    limit and unread are gates.budget_said's.
    """
    import note_text

    return (
        f"`{head}` is {n:,} changed lines against `{base}`, over {limit} for one PR.{unread} Split what can be "
        f"split into PRs under the size, each into `{base}`: keep the first part's steps on this task's list, "
        f"{note_text.FILE_REST}. Move the first part to a branch of its own from `{base}`, check it works and open its "
        f"PR. If it can't be split, add a line `{REASON_LINE}` to the PR's description, on a line of its own, and run "
        "it again."
    )
