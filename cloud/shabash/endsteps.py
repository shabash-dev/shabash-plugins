"""Tell a list's ending steps from its own work, and which of them are done.

An ending step is a commit, a PR, a merge or a check that it works.

Pure text: it reads the steps it's given and touches no file, so the hook and the server share one answer.
"""

from __future__ import annotations

import functools, re
import base, kinds
from checklist_text import FOLLOW, ITEM, REVIEW, REVIEW_HEAD, item_line, STEP_ID, after_review, has_under, review_start

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from records_carried import ListFile, ListStep


# how work ends in git, by what a step's first words move: a commit; a PR opened or merged ("Open its PR into session/x
# and merge it", "Merge its PR"); a push of the work or to a remote branch ("Push the branch", "Push to main"); a merge of
# it or into a branch ("Merge it once checks pass", "Merged into main", "Merge main into session/x"). A step that only
# names git ("Open the PR drawer from its row", "Merge rows for the same branch", "Push PR status to the menu bar") is
# the work
_PR = r"(?:(?:a|an|the|its|this|their|the chat's|the thread's|this thread's)\s+)?(?:draft\s+)?(?:pr|pull request)"
_PR_END = r"(?=$|[,;.(:]|\s+(?:into|to|for|from|and|with|once|on|now|per|#\d))"
_REF = r"(?:main|master|origin/\S+|upstream/\S+|session/\S+|the default branch|its branch|the chat's branch)"
GIT_END = re.compile(
    r"^(?:(?:commit|committed)\b|pr (?:open|opened|merged)\b|(?:push|pushed|merge|merged)$"
    rf"|(?:open|opened|raise|raised|create|created|merge|merged)\s+(?:{_PR}{_PR_END}|(?:pr\s*)?#\d)"
    r"|(?:push|pushed)\s+(?:(?:it|branch|its branch|the branch|this branch|the commits?|the changes)\b|and\b|to\s|\(|\S+\s+to\s+(?:origin|remote|github)\b)"
    rf"|(?:merge|merged)\s+(?:(?:it|this|them)\b|(?:in)?to\s|as\s+#\d|with\s+{_REF}|{_REF}(?:\s+\([^)]*\))?\s+into\s))"
)


def is_ending(text: str) -> bool:
    """Whether a step says how work ends in git rather than doing work.

    Such as "Commit and open a PR", "PR merged, CI green" or "Open its PR into session/x and merge it". The one test
    for it: a list is written without one (write_list, plan), and an old list lost one without it counting as dropped
    (keptsteps.kept_steps)."""
    t = base.make_plain_line(STEP_ID.sub("", base.make_plain_line(text))).lower()
    return t in LAST_STEPS or bool(GIT_END.match(t))


# the check step an older list ends with, before its one commit or PR: on the default branch, production itself;
# before a PR, the closest real place; with a person's check not holding the thread, Claude's own. No new list is
# given one (D60); these are kept to read the lists that have one (has_check, ending)
CHECKED = "Checked working in production"
CHECKED_PR = "Checked working for real: a preview, staging or the installed app"
CHECKED_SELF = "Checked it working myself where I can, with a `Test:` line for each check left"


def has_check(c: ListFile | None) -> bool:
    """Whether an old list has Shabash's production check step; never a recorded thread's list.

    It was written under one task, one commit. A recorded thread's record keeps no such step (a moved list's was
    marked Shabash's own, threadview.build_step), so it's read by that flag and never by a step's words."""
    if c and c.get("recorded"):
        return False
    return any(
        base.make_plain_line(i["text"]) in (CHECKED, CHECKED_PR, CHECKED_SELF) for i in (c["items"] if c else [])
    )


GIT_STEP = re.compile(r"\b(commit|committed|push|pushed|pr|pull request|merge|merged|ci)\b", re.I)
# the git steps Shabash ends lists with (gitwho.LAST_STEP, from the person's setup), in its own words
LAST_ENDS = (
    "PR open with CI green",
    "Committed, with the tests passing",
    "Branch pushed, ready for your PR",
    "PR merged, with CI green",  # an older list's, from before the "(or no CI)" wording
    "PR merged, with CI green (or no CI)",
    "Committed on its branch, ready for you to push",
    "Committed on its branch, ready for you to merge",
    "Ready for you to commit",
)
LAST_STEPS = {x.lower() for x in LAST_ENDS}  # as two steps are compared


def git_step(c: ListFile | None, steps: list[ListStep] | None = None) -> int | None:
    """Return the position of the list's git step, wherever it sits, or None when it has none.

    Claude adds steps below it as the work goes on, so a step added under "Committed, with the tests passing" must
    not make the row ready to finish with that step open. The last step in Shabash's words, else the last step when
    it's about git. A typed thread's list has none, whatever its asks say: its asks are the work, and whether it
    landed is its PR's to say, by number. A moved one's is still its old list's, read so: its record keeps no git
    step of its own, the move marked only which steps were Shabash's. steps: the list's steps as a writer has just read
    them, in place of c's."""
    if c and c.get("recorded") and not c.get("moved"):
        return None
    items = steps if steps is not None else c["items"] if c else []
    for k in range(len(items) - 1, -1, -1):
        t = base.make_plain_line(items[k]["text"]).lower()
        if t in LAST_STEPS or t.startswith("merged into "):
            return k
    return len(items) - 1 if items and GIT_STEP.search(items[-1]["text"]) else None


def find_ending_steps(c: ListFile | None) -> set[int]:
    """Return the positions of an old list's steps that Shabash added after the work.

    Its git step, the check before it and the repo's steps before that (repo_rules.made_steps; none when that can't
    be loaded). They aren't the work, so they never hold it from finishing; newer lists don't have them (write_list)."""
    try:
        import repo_rules  # lazy: optional

        made = repo_rules.made_steps()
    except ImportError:  # the receipt's copy (plugin/scripts) carries no repo_rules: the git and check steps alone
        made = set()
    ours = _own_words(frozenset(made))
    return {j for j, i in enumerate((c["items"] if c else [])) if shabash_step(i["text"], ours)}


@functools.lru_cache(maxsize=4)  # one set of steps in a run: worked out once, not for each step of each list
def _own_words(made: frozenset[str]) -> frozenset[str]:
    """Return Shabash's own words for how old work ended, as two steps are compared.

    made: repo_rules.made_steps."""
    return frozenset(base.make_plain_line(x).lower() for x in (*made, *LAST_ENDS, CHECKED, CHECKED_PR, CHECKED_SELF))


def shabash_step(text: str, ours: frozenset[str]) -> bool:
    """Whether a step is in Shabash's own words for how old work ended: git, a check or a repo step.

    ours: _own_words. By its words only: a step of the work that names git ("Fix the commit parser") is the work."""
    t = base.make_plain_line(text).lower()
    return t in ours or t.startswith(
        ("checks pass: ", "merged into ", "pr open with ci green, waiting for sign-off from ")
    )


def work_steps(c: ListFile | None) -> list[ListStep]:
    """Return the list's steps that are the work itself, leaving out Shabash's own; empty with no list.

    Shabash's own are by its flag on a recorded thread's step (threadview.build_step), else an old list's ending
    (ending)."""
    if c and c.get("recorded"):
        return [i for i in c["items"] if not i.get("own")]
    end = find_ending_steps(c)
    return [i for j, i in enumerate((c["items"] if c else [])) if j not in end]


def steps_done(c: ListFile | None) -> bool:
    """Whether the list has steps of the work and all are ticked: finished, whatever its doc says."""
    work = work_steps(c)
    return bool(work) and all(i["done"] for i in work)


def ends_again(text: str, before: list[str], gone: set[str]) -> str:
    """Return a list's text with only Shabash's own step lines changed to what a new list would have.

    Shabash's own are unticked steps at the left edge in exactly its words, with nothing written under them
    (_goes_on). One that's gone, or said twice, comes out; one whose commands changed says the new ones in place; and
    a step of before's that's nowhere on the list goes after In review's last, or in a new In review section. An In
    review heading left with nothing under it comes out."""
    *whole, last = text.split("\n")  # and nowhere else (a form feed, U+2028)
    lines = [*(x + "\n" for x in whole), *([last] if last else [])]
    n = len(lines)
    top = next((k for k in range(n) if REVIEW.match(lines[k])), n)
    end = next((k for k in range(top + 1, n) if FOLLOW.match(lines[k])), n)
    follow = next((k for k in range(n) if FOLLOW.match(lines[k])), n)
    # the steps as parse and review_in read them: the work's, then In review's
    read = ((k, ITEM.match(lines[k])) for k in (*range(min(top, follow)), *range(top + 1, end)))
    steps = {k: base.make_plain_line(m.group(2)).lower() for k, m in read if m}
    ours = {item_line(x): x for x in (*gone, *before)}
    mine = {k: ours[line] for k in steps if (line := lines[k].rstrip("\r\n")) in ours and not has_under(lines, k)}
    checks = next((x for x in before if x.startswith(kinds.CHECKS_PASS)), None)
    have = {words for k, words in steps.items() if k not in mine}
    out = list(lines)
    for k, said in mine.items():
        step = checks if checks and said.startswith(kinds.CHECKS_PASS) else said
        if step in gone or base.make_plain_line(step).lower() in have:
            out[k] = ""
            continue
        have.add(base.make_plain_line(step).lower())
        out[k] = lines[k].replace(item_line(said), item_line(step), 1)
    new = [item_line(x) for x in before if base.make_plain_line(x).lower() not in have]
    if new:
        if top < n:
            at = after_review(lines, top, end)
        else:
            at, new = review_start(lines, follow, new)
        above = lines[at - 1] if at else "\n"
        cut = not above.endswith("\n")  # the file's last line can have no ending: the first one's is used
        eol = "\r\n" if (lines[0] if cut else above).endswith("\r\n") else "\n"
        out.insert(at, (eol if cut else "") + "".join(x + eol for x in new))
    elif any(not out[k] for k in mine if k > top) and lines[top].rstrip("\r\n") == REVIEW_HEAD:
        # its heading goes once nothing is left up to where its steps are read, and no second section would be read in
        # its place: a step below would be the work's without it
        if not "".join(out[top + 1 : end]).strip() and not any(REVIEW.match(x) for x in lines[end:]):
            out[top] = ""
    return "".join(out)
