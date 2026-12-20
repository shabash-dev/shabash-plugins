"""The one layout for every pull request Shabash asks an agent to open.

/pr asks for it (prompt_note.py finds the repo's own, thread_cmd.py writes the prompt). `## Before you merge`
comes first everywhere, so nobody merges past a migration or a sign-off; the receipt lifts it and leads the PR
with its own block (receipt.claude_says_left).

  FORMAT, TEMPLATES       where a repo keeps its own: the team's format (.shabash/pr.md, words on how to write it), else
                          its PR template (headings to fill), each by its path
  find_pr_guide(root, why)
                          the one the repo has, {"path", "kind"} ("format" or "template"), or None
  write_pr_prompt(found)  what Claude is asked for the description, for /pr
  read_template_text(root, found, why)
                          the template's own words, for Done's draft, which has no Claude to fill it: /pr fills it
                          later

Standard library and reads only: the hooks carry a copy (mac/build.sh).
"""

from __future__ import annotations

import os

import flags, reads

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (the hooks carry a copy); mypy reads it the same
if TYPE_CHECKING:
    from records_carried import PrGuide

FORMAT = os.path.join(".shabash", "pr.md")  # the team's own format, in words, replacing Shabash's
TEMPLATES = (  # GitHub's own places for a PR template, the first found wins (GitHub's order)
    ".github/pull_request_template.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    "docs/pull_request_template.md",
    ".github/PULL_REQUEST_TEMPLATE/default.md",
)
TEXT_MAX = 20_000  # a template is a page; anything bigger isn't one

BEFORE = "## Before you merge"
NOTHING_LEFT = "Nothing. Merging this finishes the work."


# Shabash's own parts, in order, as Claude is asked for them
LAYOUT = (
    f"  1. `{BEFORE}`, first so nobody merges without seeing it: anything a person still has to do after the merge "
    "for this to work in production (apply a migration, set a secret or env var, turn on a flag, a sign-off), each as "
    f"`- [ ] ` with a few words on why. If there's nothing, write `{NOTHING_LEFT}`\n"
    "  2. `## What this does`: this work's checklist, ticked as it is in the checklist file.\n"
    "  3. `## Testing`: its test list, each with its result.\n"
)


def _there(path: str, why: str) -> bool:
    """Whether the repo has a file that Shabash may look for.

    It may not when the file is the person's own with Claude Code history off (flags.is_path_held).
    """
    return not flags.is_path_held(path) and reads.is_path_there(path, why)


def find_pr_guide(root: str | None, why: str) -> PrGuide | None:
    """Find the team's format or template for pull requests in a repo, or None when it has neither.

    It's the one in the repo at root, the format first: {"path": its path in the repo, "kind"}.
    """
    if not root:
        return None
    if _there(os.path.join(root, FORMAT), why):
        return {"path": FORMAT, "kind": "format"}
    for t in TEMPLATES:
        if _there(os.path.join(root, t), why):
            return {"path": t, "kind": "template"}
    return None


# a recorded thread's parts after Before you merge, as Shabash writes them from its record (threadpr.pr_text)
DOES, TESTING, DECISIONS, RISKS = "## What this does", "## Testing", "## Decisions", "## Risks"


def write_pr_prompt(found: PrGuide | None, written: str | None = None, reviewed: bool = False) -> str:
    """Write what the agent is asked for a pull request's description.

    It's the team's format or template when the repo has one, with `## Before you merge` above it; else, for a
    recorded thread, the file Shabash wrote it in from the thread's record (written, threadpr.write_pr), which
    Claude adds only what the record can't know to: the reviewer's `## Review` part, when reviewed, and a step for
    after the merge; else Shabash's layout.
    """
    if written and not found:
        review = "the reviewer's `## Review` part at its end, and " if reviewed else ""
        return (
            f"Its description is `--body-file {written}` (Shabash's, from the record): first add {review}any "
            f"step a person must take after the merge under its `{BEFORE}`; with a PR open already, `gh pr edit` with "
            "it instead."
        )
    if found and found["kind"] == "format":
        return (
            f"Write the PR description the way {found['path']} says (the team's format), with `{BEFORE}` first: the "
            "unticked checklist items and anything a person still has to do for this to work in production."
        )
    if found:
        return (
            f"Fill in {found['path']} for the PR description (the team's template: every heading in it, from the "
            f"work), and put a `{BEFORE}` section above it: the unticked checklist items and anything a person still "
            "has to do for this to work in production (apply a migration, set a secret, turn on a flag), each as "
            f"`- [ ] `, or `{NOTHING_LEFT}`"
        )
    return (
        "Write the PR description short enough to read in a minute, in this order:\n"
        + LAYOUT
        + "  No file-by-file tour, and don't repeat the diff. If the checklist changes after the PR is open, update the "
        "description to match."
    )


def read_template_text(root: str, found: PrGuide | None, why: str) -> str | None:
    """Return the words of a repo's pull request template, or None when it has none to use.

    They're for Done's draft (a template only: a format is words on how to write, for Claude). None too when the
    template is a link or empty.
    """
    if not found or found["kind"] != "template":
        return None
    at = reads.at(os.path.join(root, found["path"]), why)
    if at.islink():
        return None  # never through a link
    with at.open_text(encoding="utf-8", errors="replace") as fh:
        return fh.read(TEXT_MAX).strip() or None
