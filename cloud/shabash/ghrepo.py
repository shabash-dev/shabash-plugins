"""Say which GitHub repo a checkout's PRs go to and how its branch is named there.

It goes by what the person set, never a guess.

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

The callers read git and the files, and pass the facts in; only names_now reads a file itself. The engine (gitstate.py) and the receipt
(receipt.py, which runs from the plugin with a byte copy of this file beside it: mac/build.sh) decide the same way.
Standard library, and own for names_now's file.
"""

from __future__ import annotations

import os, re

import own  # Shabash's own files

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Callable, Mapping, Optional, Sequence

    # git(*args) in a checkout: its output; "" when git says no (no such remote or setting); None when it doesn't answer
    Git = Callable[..., Optional[str]]

# in the data folder: {a ticked folder: [its remote's address, the repo asked about, {"parent": its parent or "", "id": its
# id on GitHub, "names": the names asked about and answered for that id}]} (ghrepo_read.fork_parent)
FORKS_FILE = "gh-forks.json"
# who has access to each ticked folder's repo on GitHub, as it last said (ghrepo_read.access_people; repokind.worked_kind)
ACCESS_FILE = "gh-access.json"
RESOLVED = r"^remote\..*\.gh-resolved$"  # git config's key gh keeps `gh repo set-default` in (git config --get-regexp)


def _ssh_hostname(alias: str | None) -> str:
    """Return the host an ssh alias stands for, judged from the alias alone.

    `github-work` (a second GitHub account) is github.com.

    Shabash never asks ssh, which would read ~/.ssh/config (trust rule 2: nothing in your key folders is read).
    """
    a = (alias or "").lower()
    return "github.com" if "." not in a and re.match(r"github[-_]", a) else a


def cut_logins(text: str) -> str:
    """Return text with the user, password or token cut from each address in it.

    https://me:<token>@github.com/o/r becomes https://github.com/o/r. What's cut runs to the last "@" before the path,
    as curl reads it, so a password with an "@" in it goes whole."""
    return re.sub(r"://[^/\s]*@", "://", text)


def _host_path(url: str) -> tuple[str, str] | None:
    """Split a remote's address into its host and path, the way git reads it.

    It takes https://, ssh://, git:// and scp-style addresses (git@host:o/r, where git@host:/o/r is the same as
    ssh://git@host/o/r). None for a path on this machine.
    """
    if "://" in url:
        hit = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^@/]*@)?([^/:]+)(?::\d+)?/(.+)$", url, re.I)
    else:
        hit = re.match(r"^(?:[^@/]+@)?([^/:]+):(.+)$", url)
    return (hit.group(1).lower(), hit.group(2)) if hit else None


def parse_github(url: str | None) -> str | None:
    """Return the owner and repo a remote's address names on GitHub, or None when it isn't there.

    The answer reads owner/repo.

    Takes HTTPS, ssh://, scp-style (git@host:o/r), an ssh alias for github.com, and repo names with dots
    (vercel/next.js).
    """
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


def is_same_repo(a: str | None, b: str | None) -> bool:
    """Two owner/name the same repo: GitHub's names are the same whatever their case."""
    return bool(a and b) and str(a).lower() == str(b).lower()


def names_of(*names: str) -> list[str]:
    """names, each once, whatever its case, in their order."""
    out: list[str] = []
    for n in names:
        if n and not any(is_same_repo(n, o) for o in out):
            out.append(n)
    return out


def known_as(forks: object, folder: str, repo: str | None) -> list[str]:
    """List every name GitHub has given a folder's repo, the current one first.

    FORKS_FILE keeps them for folder: the names asked about and answered for one id on GitHub (ghrepo_read._renamed).
    Only [repo] when what's kept is about another repo (a fork's PRs going to its parent) or nothing is kept, and []
    when repo isn't known.
    """
    entry = forks.get(folder) if isinstance(forks, dict) else None
    said = entry[2] if isinstance(entry, list) and len(entry) == 3 and isinstance(entry[2], dict) else {}
    names = [n for n in said.get("names") or [] if isinstance(n, str)]
    return names_of(*names) if any(is_same_repo(n, repo) for n in names) else [repo] if repo else []


# {a repo's old name, in lowercase: its name now} by the identity of the FORKS_FILE it was read from (names_now)
_NAMES: list[tuple[tuple[str, int, int], dict[str, str]]] = []


def names_now(home: str) -> dict[str, str]:
    """Return each renamed repo's old names, in lowercase, with the name it has now.

    From what FORKS_FILE in the data folder home already keeps, read again only when the file changes."""
    path = os.path.join(home, FORKS_FILE)
    try:
        st = own.read_stat(path)
    except OSError:  # GitHub not asked about any repo yet
        return {}
    at = (path, st.st_mtime_ns, st.st_size)
    if not _NAMES or _NAMES[0][0] != at:
        _NAMES[:] = [(at, _old_names(own.read_dict(path) or {}))]
    return _NAMES[0][1]


def _old_names(forks: Mapping[str, object]) -> dict[str, str]:
    """Return each old name that leads to one renamed repo, with its name now.

    forks is what FORKS_FILE holds. A repo is one id on GitHub, whichever folders have it. An old name counts only while it leads to one repo: not
    one that a repo here has now, nor one that two repos had. A folder that heard the name before a rename says
    nothing against one that heard the new name after it."""
    known = [e[2] for e in forks.values() if isinstance(e, list) and len(e) == 3 and isinstance(e[2], dict)]
    lists: dict[str, list[list[str]]] = {}  # a repo's id: each folder's names for it, the one it had then first
    for said in known:
        names = [n for n in said.get("names") or [] if isinstance(n, str)]
        if isinstance(said.get("id"), str) and said["id"] and names:
            lists.setdefault(said["id"], []).append(names)
    now, had = {}, {}  # type: dict[str, str], dict[str, set[str]]
    for repo, each in lists.items():
        older = {n.lower() for _then, *before in each for n in before}
        first = {names[0].lower(): names[0] for names in each}
        newest = [n for low, n in first.items() if low not in older] if len(first) > 1 else list(first.values())
        if len(newest) != 1:
            continue  # its folders disagree on its name now
        now[repo] = newest[0]
        for n in older | set(first):
            had.setdefault(n, set()).add(repo)
    taken = {n.lower() for n in now.values()}
    return {n: now[next(iter(repos))] for n, repos in had.items() if len(repos) == 1 and n not in taken}


def name_now(repo: str, names: Mapping[str, str]) -> str:
    """Return the name a repo has now, or the one given when nothing says it was renamed.

    names: the renamed repos' (names_now)."""
    return names.get(repo.lower(), repo)


def is_one_repo(a: str | None, b: str | None, names: Mapping[str, str]) -> bool:
    """Whether two names are one repo, in any case and across a rename.

    Each is owner/name; names: the renamed repos' (names_now)."""
    return bool(a and b) and is_same_repo(name_now(str(a), names), name_now(str(b), names))


def reached_by(names: list[str], taken: list[str]) -> list[str]:
    """List the names a merge can still reach a repo by.

    That's names (known_as, its name now first) less each old one another repo has now (taken), since GitHub sends an
    old name to its repo only until another repo takes it (GitHub's docs, Renaming a repository).
    """
    return names[:1] + [n for n in names[1:] if not any(is_same_repo(n, t) for t in taken)]


def same_address(a: str, b: str) -> bool:
    """Whether two addresses lead to one repo, however each is reached.

    Https, ssh, a path or file:// are the same when the host and path are; the login, the port and a .git ending don't
    count.

    Another host that stands for the first (an ssh alias, a server's own name for ssh) isn't the same: only
    ~/.ssh/config or the server could say so.
    """
    x, y = parse_github(a), parse_github(b)
    return is_same_repo(x, y) if x or y else _place(a) == _place(b)


def _place(url: str) -> tuple[str, str]:
    """Reduce an address to the host and path that two addresses are compared by.

    The host is "" for a path on this machine.
    """
    at = _host_path(url)
    host, path = (at[0], at[1].strip("/")) if at else ("", url.removeprefix("file://").rstrip("/"))
    return host, path.removesuffix(".git").rstrip("/")


def read_told_repo(repos: object, folder: str) -> str | None:
    """Return the GitHub repo the person set for a folder, if they set one.

    It's read from shabash.config.json's "repos" (keyed by the folder's real path): owner/name, "" for not on GitHub,
    None when they gave none or it reads as neither.
    """
    d = repos.get(folder) if isinstance(repos, dict) else None
    v = d.get("github") if isinstance(d, dict) else None
    return v if isinstance(v, str) and (v == "" or re.fullmatch(r"[\w.-]+/[\w.-]+", v)) else None


def push_repo(remotes: Sequence[tuple[str, str]], told: str | None) -> str | None:
    """Return the repo a checkout pushes to.

    It's origin's, else upstream's, else the first remote on GitHub (remotes: (name, owner/name) in git's order). With
    none on GitHub, it's the one the person typed (told: None when they didn't, "" for not on GitHub).
    """
    ordered = sorted(remotes, key=lambda r: (r[0] != "origin", r[0] != "upstream"))
    return ordered[0][1] if ordered else (told or None)


def set_default(remotes: Sequence[tuple[str, str]], config: str) -> str | None:
    """Return the repo the person chose for gh in this checkout, if they chose one.

    They choose it with `gh repo set-default`. config is the output of `git config --local --get-regexp RESOLVED`:
    "base" for that remote's repo, or the repo's owner/name. None when they chose none, or the lines name two
    different repos.
    """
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
    """Return the name of the remote that points at a repo, or None when none does.

    It's matched by the repo's owner and name.

    Two that do name the same repo, so either one's branches are its: the first in git's order.
    """
    return next((name for name, slug in remotes if is_same_repo(slug, repo)), None)


def pr_repo(remotes: Sequence[tuple[str, str]], told: str | None, config: str) -> str | None:
    """Return the repo a checkout's PRs go to: the person's answer, else what git says.

    The order is in the module's docstring. told: the person's answer (None when none, "" for not on GitHub); config:
    set_default's input.
    """
    if told is not None:
        return told or None
    return set_default(remotes, config) or push_repo(remotes, None)


def remotes_asked(git: Git) -> list[tuple[str, str]] | None:
    """Ask git for each of a checkout's remotes that is on GitHub.

    Each is (remote name, owner/name), in git's order (`git remote`, then `git remote get-url` for each). None when
    git doesn't answer one of them.
    """
    names = git("remote")
    urls = [git("remote", "get-url", n) for n in (names or "").split()]
    if names is None or None in urls:
        return None
    return [(n, slug) for n, url in zip(names.split(), urls) if (slug := parse_github(url))]


def resolved_asked(git: Git) -> str | None:
    """Ask git which repo the person chose for gh in this checkout.

    It's set_default's input: the checkout's own `gh repo set-default`, as its git config has it.
    """
    return git("config", "--local", "--get-regexp", RESOLVED)


def pr_repo_asked(git: Git, told: str | None) -> str | None:
    """Return the repo a checkout's PRs go to, asking git only when the person hasn't said.

    It's pr_repo with git asked for the facts. None when git doesn't answer, as for a checkout not on GitHub.
    """
    if told is not None:
        return told or None
    remotes, config = remotes_asked(git), resolved_asked(git)
    return None if remotes is None or config is None else pr_repo(remotes, None, config)


def pr_head(repo: str | None, push: str | None, branch: str) -> str:
    """Name a branch the way its PR does, with its owner when it's pushed to another repo.

    That's owner:branch for a fork whose PRs go to its parent, else the branch.
    """
    return f"{push.split('/')[0]}:{branch}" if repo and push and not is_same_repo(repo, push) else branch


def gh_named(remotes: Sequence[tuple[str, str]], repo: str | None) -> list[str]:
    """Return the flag that names the repo to gh, or nothing when gh would pick it anyway.

    It's `--repo repo` for a gh command about the checkout's PRs that Claude is told to run, whenever gh left to
    itself could pick another repo: a remote here points at another one (gh then prefers `upstream`, or the repo set
    with `gh repo set-default`), or no remote is on GitHub. [] when every remote on GitHub points at repo, so gh's own
    pick is repo, or when repo isn't known (gh works it out).
    """
    if not repo or (remotes and all(is_same_repo(slug, repo) for _, slug in remotes)):
        return []
    return ["--repo", repo]


def gh_pr_words(remotes: Sequence[tuple[str, str]], repo: str | None, branch: str, create: bool = False) -> str:
    """Write what follows the verb in a gh command about a branch's PR, so gh reads the right repo.

    It's for a command Claude is told to run: "" when gh's own pick is repo (gh_named). Else, with a space
    before it, `--repo <repo> --head <head>` for `gh pr create`, and `<head> --repo <repo>` for any other verb (gh
    needs the PR named once --repo is given). head: pr_head, quoted for a shell.
    """
    named = gh_named(remotes, repo)
    if not named:
        return ""
    head = pr_head(repo, push_repo(remotes, None), branch)
    quoted = head if re.fullmatch(r"[\w./:@+-]+", head) else "'" + head.replace("'", "'\\''") + "'"
    return f" {' '.join(named)} --head {quoted}" if create else f" {quoted} {' '.join(named)}"
