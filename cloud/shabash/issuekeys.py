"""Every pattern Shabash reads a tracker's issue key with.

Keys are read from a branch, a PR's title or description, or a plan item's title. ENG-123 and PAY-7 are Linear's,
Jira's or a tracker file's; owner/repo#12 is a GitHub issue's.

Each pattern keeps the widths its reader has always used, and they differ: a team ticket's prefix is 2 to 10 letters
and digits (TEAM_TICKET), an open issue's 1 to 10 (ANY_ISSUE_KEY), a Linear id in a branch 2 to 7 (LINEAR_ID_IN_BRANCH),
a Jira key's 1 to 20 with underscores (JIRA_KEY). Making two of them one changes which branches, titles and PRs link to
an issue, so that is a product decision, never a tidy-up.

Standard library only, so the hooks carry a copy (plugin/hooks/issuekeys.py, made by mac/build.sh) for openissues.
"""

from __future__ import annotations

import re

# a ticket for one of the team's prefixes, any case, in a branch or a PR's title: ENG-123 in robin/eng-123-fix
# (tickets.ticket_of gates it on the team's prefixes)
TEAM_TICKET = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]{1,9})-(\d{1,6})(?![0-9])")
# a ticket written in capitals in a PR's title, '[ENG-12] …': a prefix seen this way in enough titles is the team's
# (tickets.prefixes_from)
TEAM_TICKET_UPPER = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{1,9})-(\d{1,6})(?![0-9])")
# a ticket number that looks like a year (pilot-offers-2026): not a ticket unless its prefix is certain
YEAR = re.compile(r"(19|20)\d\d")

# a GitHub owner may hold an underscore: a company's own accounts (Enterprise Managed Users) end in _<company>
_TRACKER_KEY = r"[A-Za-z][A-Za-z0-9]{0,9}-[0-9]{1,7}"  # SHA-31
_GITHUB_KEY = r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}/[A-Za-z0-9._-]{1,100}#[0-9]{1,7}"  # owner/repo#12
# either kind, a GitHub issue's first: acme-2/app#12 starts as a tracker's key does (acme-2)
_EITHER_KEY = f"(?:{_GITHUB_KEY}|{_TRACKER_KEY})"
# an open issue's key, a tracker's or a GitHub issue's, matched whole against the keys Shabash read (openissues)
ANY_ISSUE_KEY = re.compile(_EITHER_KEY)
# the lines Shabash's note has the agent write in a PR's description, "Fixes SHA-31 · Part of SHA-33": ANY_ISSUE_KEY,
# then more after ", "
FIXES_OR_PART_OF = re.compile(rf"\b(?:Fixes|Part of) ({_EITHER_KEY}(?:, {_EITHER_KEY})*)")

# a Linear issue id inside a lowercased branch name (hello/sha-3-import-your-data), for linear.match_issues
LINEAR_ID_IN_BRANCH = re.compile(r"([a-z][a-z0-9]{1,6}-\d{1,6})")
# a Jira issue key as Jira makes them (PAY-100): only one of these is put in a search or asked for by key
JIRA_KEY = re.compile(r"[A-Z][A-Z0-9_]{0,19}-\d{1,9}")
# a GitHub issue's key, owner/repo#12, with its owner, repo and number as groups
GITHUB_ISSUE_KEY = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]{0,38})/([A-Za-z0-9._-]{1,100})#([0-9]{1,7})")
# a GitHub issue's key in a plan item's title (backlog): owner/repo#57
GITHUB_ISSUE_IN_TITLE = re.compile(r"\b([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d+)\b")
# the issue number a branch starts with, as GitHub's own "Create a branch" names it: 123-fix-login, robin/123-fix-login,
# issue-123-fix
GITHUB_NUMBER_IN_BRANCH = re.compile(r"(?:^|/)(?:issue-|gh-)?(\d{1,6})-[a-z]", re.I)


def number_in_branch(branch: str | None) -> int | None:
    """Return the GitHub issue number a branch is named for, or None.

    123 from '123-fix-login', 'robin/123-fix-login' or 'issue-123-fix'."""
    m = GITHUB_NUMBER_IN_BRANCH.search(branch or "")
    return int(m.group(1)) if m else None
