"""Which GitHub repo a checkout's PRs go to, and how its branch is named there, from what the person set, never a guess.

A checkout pushes to one repo (origin) and its PRs can go to another: a fork's PRs go to the repo it was forked from
when the person works that way, and to the fork itself when they don't. Only what the person set says which:

  1. their answer to Shabash (shabash.config.json → repos → <folder> → github: the "Which GitHub repo" card, or the
     card asking where a fork's PRs go)
  2. the repo they chose for gh in this checkout (`gh repo set-default`, kept by gh in the checkout's git config as
     remote.<name>.gh-resolved)
  3. else the repo the checkout pushes to: what Shabash always read.

GitHub saying the push repo is a fork, or a remote of theirs pointing at its parent, says neither: plenty of people
work in their own fork, open PRs into its main and keep `upstream` only to bring the parent's changes in. Either one
only makes Shabash ask (macfix.py), and changes nothing yet. A remote pointing at the parent still matters once they
pick the parent: its branches are the parent's (remote_for).

Pure: the callers read git and the files, and pass the facts in. The engine (gitstate.py) and the receipt
(receipt.py, which runs from the plugin with a byte copy of this file beside it: mac/build.sh) decide the same way.
Standard library only.
"""

from __future__ import annotations

import re
from typing import Sequence

# in the data folder: {a remote's URL, as git's config has it: [the repo asked about, its parent's owner/name or ""]}
FORKS_FILE = "gh-forks.json"
# who has access to each ticked folder's repo on GitHub, as it last said (gitstate.access_people; gitwho.worked_kind)
ACCESS_FILE = "gh-access.json"
RESOLVED = r"^remote\..*\.gh-resolved$"  # git config's key gh keeps `gh repo set-default` in (git config --get-regexp)


def _ssh_hostname(alias: str | None) -> str:
    """The host an ssh alias stands for, from its name alone: `github-work` (a second GitHub account) is github.com.
    Shabash never asks ssh, which would read ~/.ssh/config (Robin, 1 Oct: nothing in your key folders is read)."""
    a = (alias or "").lower()
    return "github.com" if "." not in a and re.match(r"github[-_]", a) else a


def _host_path(url: str) -> tuple[str, str] | None:
    """(host, path) of an address on another machine, as git reads it: https://, ssh://, git://, or scp-style
    (git@host:o/r, where git@host:/o/r is the same as ssh://git@host/o/r). None for a path on this one."""
    if "://" in url:
        hit = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^@/]*@)?([^/:]+)(?::\d+)?/(.+)$", url, re.I)
    else:
        hit = re.match(r"^(?:[^@/]+@)?([^/:]+):(.+)$", url)
    return (hit.group(1).lower(), hit.group(2)) if hit else None


def parse_github(url: str | None) -> str | None:
    """'owner/repo' when a remote URL points at github.com, else None. Takes HTTPS, ssh://, scp-style (git@host:o/r),
    an ssh alias for github.com, and repo names with dots (vercel/next.js)."""
    url = (url or "").strip()
    at = _host_path(url)
    if not at:
        return None
    host, path = at
    if host not in ("github.com", "ssh.github.com", "www.github.com"):
        if url.startswith(("http://", "https://")) or not re.fullmatch(r"[\w.-]+", host):
            return None
        if _ssh_hostname(host) not in ("github.com", "ssh.github.com"):
            return None
    parts = [p for p in path.strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    name = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
    return f"{parts[0]}/{name}" if name else None


def same(a: str | None, b: str | None) -> bool:
    """Two owner/name the same repo: GitHub's names are the same whatever their case."""
    return bool(a and b) and str(a).lower() == str(b).lower()


def same_address(a: str, b: str) -> bool:
    """Two addresses of one repo, whichever way each is reached (https, ssh, a path or file://): the same host and path,
    the login, the port and a .git ending aside. Another host that stands for the first (an ssh alias, a server's own name
    for ssh) isn't the same: only ~/.ssh/config or the server could say so."""
    x, y = parse_github(a), parse_github(b)
    return same(x, y) if x or y else _place(a) == _place(b)


def _place(url: str) -> tuple[str, str]:
    """An address as same_address compares it: (host, path), the host "" for a path on this machine."""
    at = _host_path(url)
    host, path = (at[0], at[1].strip("/")) if at else ("", url.removeprefix("file://").rstrip("/"))
    return host, path.removesuffix(".git").rstrip("/")


def told(repos: object, folder: str) -> str | None:
    """The person's answer for folder's GitHub repo, from shabash.config.json's "repos" (keyed by the folder's real
    path): owner/name, "" for not on GitHub, None when they gave none or it reads as neither."""
    d = repos.get(folder) if isinstance(repos, dict) else None
    v = d.get("github") if isinstance(d, dict) else None
    return v if isinstance(v, str) and (v == "" or re.fullmatch(r"[\w.-]+/[\w.-]+", v)) else None


def push_repo(remotes: Sequence[tuple[str, str]], told: str | None) -> str | None:
    """The repo the checkout pushes to: origin's, else upstream's, else the first remote on GitHub (remotes: (name,
    owner/name) in git's order); with none on GitHub, the one the person typed (told: None when they didn't, "" for
    not on GitHub)."""
    ordered = sorted(remotes, key=lambda r: (r[0] != "origin", r[0] != "upstream"))
    return ordered[0][1] if ordered else (told or None)


def set_default(remotes: Sequence[tuple[str, str]], config: str) -> str | None:
    """The repo the person chose for gh here (`gh repo set-default`), from `git config --local --get-regexp RESOLVED`'s
    output: "base" for that remote's repo, or the repo's owner/name. None when they chose none, or the lines name two
    different repos."""
    slug_of = dict(remotes)  # by the remote's own key in git's config
    said, chosen = set(), None
    for line in config.splitlines():
        m = re.fullmatch(r"remote\.(.+)\.gh-resolved\s+(\S+)", line.strip())
        if not m:
            continue
        name, value = m.groups()
        repo = re.fullmatch(r"(?:github\.com/)?([\w.-]+/[\w.-]+)", value)
        slug = slug_of.get(name) if value == "base" else repo.group(1) if repo else None
        if slug:
            said.add(slug.lower())
            chosen = slug
    return chosen if len(said) == 1 else None


def remote_for(remotes: Sequence[tuple[str, str]], repo: str | None) -> str | None:
    """The remote that points at repo, matched by its owner and name; None when none does. Two that do name the same
    repo, so either one's branches are its: the first in git's order."""
    return next((name for name, slug in remotes if same(slug, repo)), None)


def pr_repo(remotes: Sequence[tuple[str, str]], told: str | None, config: str) -> str | None:
    """The repo the checkout's PRs go to, by the order in the module's docstring. told: the person's answer (None when
    none, "" for not on GitHub); config: set_default's input."""
    if told is not None:
        return told or None
    return set_default(remotes, config) or push_repo(remotes, None)


def pr_head(repo: str | None, push: str | None, branch: str) -> str:
    """A branch as the head of its PR in repo: owner:branch when the branch is pushed to another repo (a fork whose PRs
    go to its parent), else the branch."""
    return f"{push.split('/')[0]}:{branch}" if repo and push and not same(repo, push) else branch


def gh_named(remotes: Sequence[tuple[str, str]], repo: str | None) -> list[str]:
    """`--repo repo` for a gh command about the checkout's PRs that Claude is told to run, whenever gh left to itself
    could pick another repo: a remote here points at another one (gh then prefers `upstream`, or the repo set with `gh
    repo set-default`), or no remote is on GitHub. [] when every remote on GitHub points at repo, so gh's own pick is
    repo and the command reads as it always did, or when repo isn't known (gh works it out, as before)."""
    if not repo or (remotes and all(same(slug, repo) for _, slug in remotes)):
        return []
    return ["--repo", repo]


def gh_pr_words(remotes: Sequence[tuple[str, str]], repo: str | None, branch: str, create: bool = False) -> str:
    """What follows `gh pr <verb>` in a command Claude is told to run about branch's PR, so gh reads the PR in repo:
    "" when gh's own pick is repo (gh_named); else for `gh pr create`, ` --repo <repo> --head <head>`, and for any
    other verb ` <head> --repo <repo>` (gh needs the PR named once --repo is given). head: pr_head, quoted for a shell."""
    named = gh_named(remotes, repo)
    if not named:
        return ""
    head = pr_head(repo, push_repo(remotes, None), branch)
    quoted = head if re.fullmatch(r"[\w./:@+-]+", head) else "'" + head.replace("'", "'\\''") + "'"
    return f" {' '.join(named)} --head {quoted}" if create else f" {quoted} {' '.join(named)}"
