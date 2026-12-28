"""Every pattern Shabash reads a tracker's issue key with.

Keys are read from a branch, a PR's title or description, or a plan item's title. ENG-123 and PAY-7 are Linear's,
Jira's or a tracker file's; owner/repo#12 is a GitHub issue's.

A key's prefix (PLATFORM in PLATFORM-123) is read up to 255 characters, the longest Jira lets an admin allow ("Maximum
project key size", 2 to 255, 10 unless changed: confluence.atlassian.com/adminjiraserver, "Configuring Jira application
options"). Linear's docs give no longest one, and these patterns read every tracker's keys, so all share Jira's.

A pattern this wide also fits ordinary words (feature-123, SHA-256), so what it finds is only ever looked up among the
keys or prefixes the trackers gave, or is what the person typed as a key. Three places read a key nobody has vouched
for, and there a prefix past GUESSED_PREFIX_AT_MOST is one only when a tracker or Settings has it: a prefix guessed from
PR titles (TEAM_TICKET_UPPER, never longer), a PR description's "Fixes KEY" on a Team card (team_board.name_issues), and
the key a row's name leaves out of its branch (titles.branch_title).

A key starts after anything but a letter, so LATFORM-7 is never read out of PLATFORM-7, while an underscore or a number
before a key doesn't hide it: fix_eng-12 links ENG-12 and my_platform-7-x links PLATFORM-7. A word that starts with a
letter is read whole, digits and all, so x12345678eng-12 is that long word's key, never ENG-12.

The patterns still differ in the shortest prefix, the digits and the underscore each takes. Making two of them one
changes which branches, titles and PRs link to an issue, so that is a product decision, never a tidy-up.

Standard library only, so the hooks carry a copy (plugin/hooks/issuekeys.py, made by mac/build.sh) for openissues.
"""

from __future__ import annotations

import re

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Collection

# the longest prefix read as a key when no tracker or person has said it is one: Jira's own longest unless changed
GUESSED_PREFIX_AT_MOST = 10

# a ticket for one of the team's prefixes, any case, in a branch or a PR's title: ENG-123 in sam/eng-123-fix
# (tickets.ticket_of gates it on the team's prefixes)
TEAM_TICKET = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]{1,254})-(\d{1,6})(?![0-9])")
# a ticket written in capitals in a PR's title, '[ENG-12] …': a prefix seen this way in enough titles is the team's
# (tickets.prefixes_from), up to GUESSED_PREFIX_AT_MOST characters, as two titles are all that says so
TEAM_TICKET_UPPER = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{1,9})-(\d{1,6})(?![0-9])")
# a prefix, and a ticket, as the person types them in Settings and on a thread, in capitals
_TYPED = r"[A-Z][A-Z0-9]{1,254}"
TYPED_PREFIX = re.compile(_TYPED)
TYPED_TICKET = re.compile(rf"{_TYPED}-\d{{1,6}}")
# a ticket number that looks like a year (pilot-offers-2026): not a ticket unless its prefix is certain
YEAR = re.compile(r"(19|20)\d\d")

# the key a branch's own part starts with, and what joins it to the words after (titles.branch_title): eng-231- in
# eng-231-feature-flags. Its number has any count of digits, since a name leaves it out whatever it is
KEY_BEFORE_WORDS = re.compile(r"([A-Za-z][A-Za-z0-9]{1,254}-\d+)[-_]?")

# SHA-31, starting after anything but a letter (the docstring says what that links)
_TRACKER_KEY = r"(?<![A-Za-z])[A-Za-z][A-Za-z0-9]{0,254}-[0-9]{1,7}"
# a GitHub owner may hold an underscore: a company's own accounts (Enterprise Managed Users) end in _<company>
_GITHUB_KEY = r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}/[A-Za-z0-9._-]{1,100}#[0-9]{1,7}"  # owner/repo#12
# either kind, a GitHub issue's first: acme-2/app#12 starts as a tracker's key does (acme-2)
_EITHER_KEY = f"(?:{_GITHUB_KEY}|{_TRACKER_KEY})"
# an open issue's key, a tracker's or a GitHub issue's, matched whole against the keys Shabash read (openissues)
ANY_ISSUE_KEY = re.compile(_EITHER_KEY)
# the lines Shabash's note has the agent write in a PR's description, "Fixes SHA-31 · Part of SHA-33": ANY_ISSUE_KEY,
# then more after ", "
FIXES_OR_PART_OF = re.compile(rf"\b(?:Fixes|Part of) ({_EITHER_KEY}(?:, {_EITHER_KEY})*)")

# an issue's key inside a lowercased branch name (hello/sha-3-import-your-data), starting after anything but a letter,
# for linear.match_issues, which looks it up among every tracker's issues
LINEAR_ID_IN_BRANCH = re.compile(r"(?<![a-z])([a-z][a-z0-9]{1,254}-\d{1,6})")
# a Jira issue key as Jira makes them (PAY-100): only one of these is put in a search or asked for by key
JIRA_KEY = re.compile(r"[A-Z][A-Z0-9_]{0,254}-\d{1,9}")
# a GitHub issue's key, owner/repo#12, with its owner, repo and number as groups
GITHUB_ISSUE_KEY = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]{0,38})/([A-Za-z0-9._-]{1,100})#([0-9]{1,7})")
# a GitHub issue's key in a plan item's title (backlog): owner/repo#57
GITHUB_ISSUE_IN_TITLE = re.compile(r"\b([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d+)\b")
# the issue number a branch starts with, as GitHub's own "Create a branch" names it: 123-fix-login, sam/123-fix-login,
# issue-123-fix
GITHUB_NUMBER_IN_BRANCH = re.compile(r"(?:^|/)(?:issue-|gh-)?(\d{1,6})-[a-z]", re.I)


def prefix_of(key: str) -> str:
    """Return a tracker key's prefix in capitals, ENG for eng-12, or "" for a GitHub issue's key."""
    return "" if "#" in key else key.split("-")[0].upper()


def is_believed(key: str, known: Collection[str]) -> bool:
    """Say whether what reads as a key is one: a long prefix only when it's a known one, in capitals.

    COMPATIBILITY-3 is an ordinary word until a tracker or Settings has COMPATIBILITY. ENG-12 is short enough, and a
    GitHub issue's key can't be an ordinary word."""
    prefix = prefix_of(key)
    return len(prefix) <= GUESSED_PREFIX_AT_MOST or prefix in known


def number_in_branch(branch: str | None) -> int | None:
    """Return the GitHub issue number a branch is named for, or None.

    123 from '123-fix-login', 'sam/123-fix-login' or 'issue-123-fix'."""
    m = GITHUB_NUMBER_IN_BRANCH.search(branch or "")
    return int(m.group(1)) if m else None
