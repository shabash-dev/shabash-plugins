"""The person's own choices for each repo, kept on this Mac and never in the repo (Robin, 3 Nov: anyone who can push to
the repo could write a committed file).

  get(root)                 {"checks": [command, ...]} for the repo at root
  near(path)                the same for a folder in no git checkout: its own, or the nearest folder above it with any
  set_choice(root, key, v)  saves one, from Settings or the rules map
  set_checks(root, req, rel) the checks the repo gets on every change and before a release, from Repos → Workflow
  set_blocks(root, ids)     the blocks the person added for the repo (blocks.py), from Repos → Workflow
  set_git_who(root, value)  how far their agent takes git there, the who-does-git block's value, from the same tab
  kind_set(saved, paths)    the kind pressed for a project's folders; set_kind(paths, kind) saves it, None takes it out
  file()                    where they're kept; Claude changing it is refused (before_tool.py)

  checks       the commands Claude runs after its last edit before a commit there (commitchecks.py)
  checks_main  the commands Claude runs after its last edit before it merges a PR into the default branch there
               (a merge of origin's default branch in since needs only checks run after it: commitchecks.merge_held)
               (commitchecks.merge_held; Robin, 19 Nov: the suite once, before main, not at every commit)
  blocks       the ids of the blocks the person added for the repo (blocks.IDS): every hook refusal of a commit, push,
               PR or merge holds only where its block is here (Robin, 3 Dec: none until added)
  git_who      the who-does-git block's value (kinds.GIT_WHO_CHOICES), unset until picked (blocks.GIT_WHO_DEFAULT)
  kind         "own" or "team", Treat as mine or as a team's, under each folder of its project (gitwho.repo_kind)
  required     the ids of the checks this repo gets on every change, read by standard(); not there until chosen here,
               so your choice for every repo (checks.json's standard) holds (Robin, 24 Nov: the Workflow tab is the
               repo picked, nothing wider)
  release      the same, before a release

Kept in ~/.shabash/repo-choices.json by the repo's real path: its main checkout's, which every checkout of it reads
(gitplace.main_checkout, repotop.choices). Standard library, blocks, flags and own only: the hooks carry a
copy (mac/build.sh).
"""

from __future__ import annotations
from base import ValueProblem  # a failure whose words are for the person (base.Problem)

import os

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Callable, Dict, List, Mapping, Optional, TypedDict

    from records import RepoChoicesRepo

    Choices = RepoChoicesRepo  # a repo's choices, as get() gives them; repotop names it too

    class Standard(TypedDict):
        """The checks a repo gets, by check id, as standard() gives them."""

        required: List[str]  # on every change
        release: List[str]  # before a release


import blocks, flags, kinds, own

KEYS = ("checks", "checks_main")
STANDARD = ("required", "release")  # the checks the repo gets, by check id (set_checks)
KINDS = ("own", "team")  # what Treat as mine and Treat as a team's save


def file() -> str:
    return os.path.join(flags.home(), "repo-choices.json")


def saved_all() -> Dict[str, object]:
    """The whole file, read once by a caller that asks about many repos (kind_set)."""
    return own.read_dict(file()) or {}  # none yet, or cut off: no choices made


def get(root: object) -> Choices:
    return _of(saved_all(), root)


def get_each(roots: List[str]) -> List[Choices]:
    """get() for each root, the file read once."""
    saved = saved_all()
    return [_of(saved, r) for r in roots]


def _of(saved: Mapping[str, object], root: object) -> Choices:
    c = saved.get(os.path.realpath(root)) if isinstance(root, str) and root else None
    got = c if isinstance(c, dict) else {}
    return {
        "checks": _commands(got.get("checks")),
        "checks_main": _commands(got.get("checks_main")),
        "blocks": [b for b in _ids(got.get("blocks")) if b in blocks.IDS],  # one a newer build named: not held here
        # a value a newer build saved, or a hand edit: the default (blocks.who_of reads it only with the block added)
        "git_who": who if kinds.is_git_who_choice(who := got.get("git_who")) else blocks.GIT_WHO_DEFAULT,
    }


def standard(root: object, saved: Optional[Mapping[str, object]] = None) -> Optional[Standard]:
    """The checks the repo at root gets, as set_checks saved them; None until chosen for it, so your choice for every
    repo holds. A list that isn't one (a hand edit) is no checks. saved: the file, read once by a caller asking about
    many repos (saved_all)."""
    c = (
        (saved_all() if saved is None else saved).get(os.path.realpath(root))
        if isinstance(root, str) and root
        else None
    )
    if not isinstance(c, dict) or not any(k in c for k in STANDARD):
        return None
    return {"required": _ids(c.get("required")), "release": _ids(c.get("release"))}


def _ids(given: object) -> List[str]:
    """Check ids as set_checks writes them: a list of text, blank ones left out."""
    return [x for x in given if isinstance(x, str) and x] if isinstance(given, list) else []


def _commands(given: object) -> List[str]:
    """A choice's commands, as set_choice writes them: a list of text, blank ones left out."""
    return [x for x in given if isinstance(x, str) and x.strip()] if isinstance(given, list) else []


def near(path: str) -> Choices:
    """get() for a folder in no git checkout (a project that isn't a repo): what's saved for it, or for the nearest
    folder above it, up to the home folder, so Claude working in a folder inside the project has them too. Reads only
    Shabash's own file."""
    saved, home = saved_all(), os.path.realpath(os.path.expanduser("~"))
    cur = os.path.realpath(path or ".")
    while cur not in saved and cur != home and os.path.dirname(cur) != cur:
        cur = os.path.dirname(cur)
    return get(cur if cur in saved else "")


def _put(root: str, values: Mapping[str, object]) -> str:
    """Saves values among the repo at root's choices, keeping the rest; its real path, where they're kept."""
    d = saved_all()
    real = os.path.realpath(root)
    was = d.get(real)
    d[real] = {**(was if isinstance(was, dict) else {}), **values}
    _write(d)
    return real


SAVED: "list[Callable[[], None]]" = []  # what runs after each save: in the app, the cloud's copy is sent (cloudinbox)


def _write(d: "Dict[str, object]") -> None:
    """Every repo's choices, as the one file they're kept in, then each of SAVED."""
    own.write_json(file(), d)
    for saved in SAVED:
        saved()


def set_choice(root: str, key: str, value: object) -> Choices:
    if key not in KEYS:
        raise ValueProblem(f"not a repo choice: {key}")
    if not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
        raise ValueProblem(f"{key} is a list of commands")
    return get(_put(root, {key: [x.strip() for x in value if x.strip()]}))


def set_checks(root: str, required: List[str], release: List[str]) -> Optional[Standard]:
    """The checks the repo at root gets on every change (required) and before a release, by check id."""
    for v in (required, release):
        if not (isinstance(v, list) and all(isinstance(x, str) and x for x in v)):
            raise ValueProblem("checks are a list of check ids")
    return standard(_put(root, {"required": list(dict.fromkeys(required)), "release": list(dict.fromkeys(release))}))


def set_blocks(root: str, ids: object) -> Choices:
    """The blocks the person added for the repo at root, the whole list (an empty one turns them all off), each one of
    blocks.IDS; kept in the Workflow tab's order."""
    if not (isinstance(ids, list) and all(isinstance(x, str) for x in ids)):
        raise ValueProblem("blocks are a list of block ids")
    unknown = [x for x in ids if x not in blocks.IDS]
    if unknown:
        raise ValueProblem(f"not a block: {', '.join(unknown)}")
    return get(_put(root, {"blocks": [b for b in blocks.IDS if b in ids]}))  # ids: a list of block ids, checked above


def set_git_who(root: str, value: object) -> Choices:
    """How far the person lets their agent take git in the repo at root, the who-does-git block's value: one of
    blocks.LEVEL's keys (kinds.GIT_WHO_CHOICES)."""
    if not (isinstance(value, str) and value in blocks.LEVEL):
        raise ValueProblem(f"not a git choice: {value}")
    return get(_put(root, {"git_who": value}))


def kind_set(saved: Mapping[str, object], paths: object) -> str | None:
    """The kind the person pressed for a project's folders (paths, as data.json lists them) in saved (saved_all):
    "team" where any of them says so, the stricter, else "own" where any does, else None: Shabash works it out."""
    got = set()
    for p in paths if isinstance(paths, list) else []:
        c = saved.get(os.path.realpath(p)) if isinstance(p, str) and p else None
        got.add(c.get("kind") if isinstance(c, dict) else None)
    return "team" if "team" in got else "own" if "own" in got else None


def set_kind(paths: List[str], kind: str | None) -> None:
    """Treat as mine ("own") or as a team's ("team") saved under each of a project's folders, or taken out (None),
    so the repo follows what Shabash works out again."""
    if kind is not None and kind not in KINDS:
        raise ValueProblem(f"not a kind of repo: {kind}")
    d = saved_all()
    for p in paths:
        real = os.path.realpath(p)
        was = d.get(real)
        c: Dict[str, object] = dict(was) if isinstance(was, dict) else {}
        if kind is None:
            c.pop("kind", None)
        else:
            c["kind"] = kind
        if c:
            d[real] = c
        else:  # nothing left for the folder: no entry, so near() still finds a folder above it
            d.pop(real, None)
    _write(d)
