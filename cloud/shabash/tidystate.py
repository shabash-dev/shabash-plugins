"""Keep whose edit each change to a tidied file was, so Undo never writes over the person's own.

The copies of the files are tidycopies.py's, made before the Tidy up chat opens. This is what that chat's hooks keep
beside them: the state of each copied file as each of the chat's steps starts and ends.

  record_before_step(tidy, step, paths)        a step of the chat that can change files is about to run: a file that
                                               isn't as it was last seen was changed by someone else
  record_after_step(tidy, step, paths, wrote)  the step ended. A file it names was changed by the chat alone when the
                                               step's own result shows the edit began from what was last seen and ended
                                               in what's there now; a file gone after a shell step was too, and its
                                               other changes can't be told
  record_turn_end(tidy)                        the turn ended, the person's next message came or the chat closed:
                                               nothing of the chat's is running
  judge_undo(state, f, now)                    what Undo may do with a file now (READY, ASK, NO), or None for nothing to
                                               undo

A file is compared by a hash of its bytes. `yours` and `unsure` stay on a file until it is again what was copied. Each
copy is a folder only the person can read, ~/.shabash/tidy-copies/<id>, with manifest.json (written once, by
tidycopies.make_copies), the copies, and state.json, changed under a lock, where tidycopies.undo_tidy also keeps which
files an Undo took text out of. Files are opened only while the person's Look is on, in a folder still ticked or for
an agent still ticked (is_allowed). Standard library, base, flags, levers, own and reads only: the hooks carry a copy
(mac/build.sh).
"""

from __future__ import annotations

import hashlib, json, os, stat

import base, flags, levers, own, reads

TYPE_CHECKING = False  # typing is for the type checker only: a hook imports this
if TYPE_CHECKING:
    from typing import Callable, Dict, List, Mapping, Optional, Set, Tuple, TypedDict

    Wrote = Tuple[Optional[str], str]  # a file's text before an edit (None: no file) and after, as its result says

    class Kept(TypedDict):
        """A file as it was before the chat opened."""

        path: str  # real, with no link in it
        of: str  # the ticked repo's folder it's in, or the ID of the agent whose home file or note it is
        repo: str  # the repo picked it was copied for; "" for a file that applies in every repo, or in a folder of them
        note: bool  # a note in Claude's memory for that repo
        copy: Optional[str]  # the copy's name in the tidy's folder; None: the file wasn't there
        hash: Optional[str]  # None: it wasn't there
        mode: int

    class Folder(TypedDict):
        """A folder whose new .md files are the chat's to make: a repo's .claude/rules, Claude's memory for it."""

        path: str
        of: str
        repo: str
        note: bool

    class Picked(TypedDict):
        title: str
        root: str

    class Manifest(TypedDict):
        at: str
        repos: List[Picked]
        files: List[Kept]
        folders: List[Folder]

    class Marks(TypedDict, total=False):
        """What the chat's events said of a file; no seen: still as it was copied."""

        seen: Optional[str]
        chat: bool
        yours: bool
        unsure: bool

    class Undone(TypedDict):
        """An Undo that took text out of a file."""

        of: str  # as Kept's, and repo
        repo: str
        newest: str  # the newest tidy's ID at that Undo: the tidies up to it copied their files before it

    class State(TypedDict):
        heard: bool  # an event of the chat's came: its hooks are on
        # the steps begun and not seen ending, each with the files it names; None for a shell step, which names none
        pending: Dict[str, Optional[List[str]]]
        files: Dict[str, Marks]
        undone: Dict[str, Undone]  # by the file's path


WHY = "tidy-copy"
READY, ASK, NO = "ready", "ask", "no"
# the hash of what can't be read now: a link or a folder in the file's place; or it, or a folder it's in, is locked
NOT_A_FILE, LOCKED = "not a file", "locked"
UNSEEN = (NOT_A_FILE, LOCKED)


def find_copies_folder() -> str:
    return os.path.join(flags.find_data_home(), "tidy-copies")


def find_tidy_folder(tidy: str) -> Optional[str]:
    """Return the folder a tidy is kept in by its ID, or None for an ID Shabash never makes.

    So none can name a path outside the copies.
    """
    return os.path.join(find_copies_folder(), tidy) if tidy and all(c in "0123456789-" for c in tidy) else None


def is_allowed(of: str) -> bool:
    """Whether the files of a ticked folder, or of an agent, may be opened now."""
    consent = (flags.read_settings() or {}).get("consent")  # no settings: nothing agreed to
    if not (isinstance(consent, dict) and consent.get("rules") is True):
        return False
    return flags.is_folder_ticked(of, WHY) if os.path.isabs(of) else of in flags.picked_agents()


def hash_bytes(data: bytes) -> str:

    return hashlib.sha256(data).hexdigest()


def read_file_now(path: str) -> Tuple[Optional[str], bytes]:
    """Read a file once and return its hash and its bytes.

    The hash is None, with no bytes, when the file isn't there, which a file in a folder that can't be opened never is
    (LOCKED).

    Never opened through a link, its own or a folder's.
    """
    if os.path.realpath(path) != path:
        return NOT_A_FILE, b""
    try:
        if not stat.S_ISREG(reads.read_link_stat(path, WHY).st_mode):
            return NOT_A_FILE, b""
        with reads.open_bytes(path, WHY) as fh:
            data = fh.read()
    except (FileNotFoundError, NotADirectoryError):  # it isn't there
        return None, b""
    except OSError:  # locked, or macOS refuses it
        return LOCKED, b""
    return hash_bytes(data), data


def read_copy(tidy: str, f: Kept) -> Optional[bytes]:
    """Return what a file held when it was copied, or None when the copy is gone or changed.

    Changed means it isn't as it was kept. No bytes for a file that wasn't there.
    """
    d = find_tidy_folder(tidy)
    if d is None or f["copy"] is None:
        return b""
    try:
        with own.open_bytes(os.path.join(d, f["copy"])) as fh:
            data = fh.read()
    except OSError:
        return None  # removed in Finder, or it can't be read
    return data if hash_bytes(data) == f["hash"] else None


def read_manifest(tidy: str) -> Optional[Manifest]:
    """Return the record of what a tidy copied, or None when there's no usable one.

    None is for a copy that isn't there or isn't as tidycopies.make_copies writes one.
    """
    d = find_tidy_folder(tidy)
    got = base.json_file_object(lambda: own.open_text(os.path.join(d, "manifest.json"))) if d else None
    if got is None:
        return None
    kept: List[Kept] = []
    for f in base.filter_dicts(got.get("files")):
        path, of, repo, mode = f.get("path"), f.get("of"), f.get("repo"), f.get("mode")
        copy, was = f.get("copy"), f.get("hash")
        if not (isinstance(path, str) and isinstance(of, str) and isinstance(repo, str) and isinstance(mode, int)):
            return None
        one: Kept = {
            "path": path,
            "of": of,
            "repo": repo,
            "note": f.get("note") is True,
            "copy": None,
            "hash": None,
            "mode": mode,
        }
        if isinstance(copy, str) and copy == os.path.basename(copy) and isinstance(was, str):
            one["copy"], one["hash"] = copy, was
        elif copy is not None or was is not None:
            return None
        kept.append(one)
    folders: List[Folder] = [
        {
            "path": base.ensure_text(x.get("path")),
            "of": base.ensure_text(x.get("of")),
            "repo": base.ensure_text(x.get("repo")),
            "note": x.get("note") is True,
        }
        for x in base.filter_dicts(got.get("folders"))
    ]
    return {
        "at": base.ensure_text(got.get("at")),
        "repos": [
            {"title": base.ensure_text(x.get("title")), "root": base.ensure_text(x.get("root"))}
            for x in base.filter_dicts(got.get("repos"))
        ],
        "files": kept,
        "folders": [x for x in folders if x["path"] and x["of"]],
    }


def build_missing_entry(path: str, d: Folder) -> Kept:
    """A file that wasn't there when the copies were made, of the folder it would be in."""
    return {
        "path": path,
        "of": d["of"],
        "repo": d["repo"],
        "note": d["note"],
        "copy": None,
        "hash": None,
        "mode": 0o644,
    }


def list_openable_files(m: Manifest) -> List[Kept]:
    """List the files a tidy is about that may be opened now.

    They're each one copied, and each .md file made since in its folders.
    """
    may = {of: is_allowed(of) for of in {x["of"] for x in m["files"]} | {x["of"] for x in m["folders"]}}
    out = [f for f in m["files"] if may[f["of"]]]
    had = {f["path"] for f in m["files"]}
    for d in m["folders"]:
        if not may[d["of"]] or os.path.realpath(d["path"]) != d["path"] or not reads.is_folder(d["path"], WHY):
            continue
        try:
            names = sorted(reads.at(d["path"], WHY).listdir())
        except OSError:
            continue  # gone or locked since: its own new files can't be told, and the others still can
        for n in names:
            p = os.path.join(d["path"], n)
            if n.endswith(".md") and p not in had:
                out.append(build_missing_entry(p, d))
    return out


def read_state(tidy: str) -> State:
    """What the chat's events have said so far; nothing before its first."""
    d = find_tidy_folder(tidy)
    got = (base.json_file_object(lambda: own.open_text(os.path.join(d, "state.json"))) if d else None) or {}
    said = got.get("files")
    marks: Dict[str, Marks] = {}
    for path, v in (said if isinstance(said, dict) else {}).items():
        if not isinstance(v, dict):
            continue
        m: Marks = {"chat": v.get("chat") is True, "yours": v.get("yours") is True, "unsure": v.get("unsure") is True}
        if "seen" in v:
            m["seen"] = v["seen"] if isinstance(v["seen"], str) else None
        marks[str(path)] = m
    steps = got.get("pending")
    pending = {
        str(k): None if v is None else base.filter_texts(v)
        for k, v in (steps if isinstance(steps, dict) else {}).items()
    }
    back = got.get("undone")
    undone: Dict[str, Undone] = {}
    for path, v in (back if isinstance(back, dict) else {}).items():
        if isinstance(v, dict):
            of, repo, newest = (base.ensure_text(v.get(k)) for k in ("of", "repo", "newest"))
            undone[str(path)] = {"of": of, "repo": repo, "newest": newest}
    return {"heard": got.get("heard") is True, "pending": pending, "files": marks, "undone": undone}


def change_state(tidy: str, do: Callable[[State], None], wait: float = levers.THREAD_LOG_WAIT_SECONDS) -> None:
    """Change a tidy's saved state under its lock.

    It reads the state, lets do change it and writes it back.

    Raises OSError (a lock held past wait is TimeoutError), and then nothing was kept.
    """
    d = find_tidy_folder(tidy)
    if d is None:
        raise FileNotFoundError(f"not a tidy of Shabash's: {tidy}")

    with own.held(os.path.join(d, "lock"), wait):
        s = read_state(tidy)
        do(s)
        own.replace_through_temp(os.path.join(d, "state.json"), json.dumps(s), 0o600, exact_mode=True)


def _settle(m: Manifest, s: State, whose: Callable[[Kept, Optional[str], Optional[str]], Set[str]]) -> None:
    """Mark whose change it was on each file that differs from when it was last seen.

    It adds whose(f, last, now) to the file's marks, and sees it as it is now.

    A file that is again what was copied has nothing on it. A locked one stays as it was last seen: nobody is known to
    have changed it, and only a step that could have is marked.
    """
    s["heard"] = True
    for f in list_openable_files(m):
        now, marks = read_file_now(f["path"])[0], s["files"].get(f["path"], {})
        if now == f["hash"]:
            s["files"].pop(f["path"], None)
            continue
        last = marks.get("seen", f["hash"])
        if now == last:
            continue
        who = whose(f, last, now)
        if now == LOCKED:
            who, now = who - {"yours"}, last
            if not who:
                continue
        s["files"][f["path"]] = {
            "seen": now,
            "chat": marks.get("chat") is True or "chat" in who,
            "yours": marks.get("yours") is True or "yours" in who,
            "unsure": marks.get("unsure") is True or "unsure" in who,
        }


def _event(tidy: str, do: Callable[[Manifest, State], None]) -> None:
    m = read_manifest(tidy)
    if m is not None:  # none: the person removed ~/.shabash/tidy-copies, and there's nothing to undo
        change_state(tidy, lambda s: do(m, s))


def _could(s: State, path: str) -> bool:
    """Whether a step still running could have changed this file: one that names it, or a shell step."""
    return any(paths is None or path in paths for paths in s["pending"].values())


def _others(s: State, path: str) -> Set[str]:
    """Return whose a change is when no finished step made it.

    It's the person's, or not known while a step that could have made it is running.
    """
    return {"unsure"} if _could(s, path) else {"yours"}


def _real(paths: Optional[List[str]]) -> Optional[List[str]]:
    return paths and [os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)) for p in paths]


# how a file's text can stand in its bytes: an edit's result gives its lines ending in \n, with no mark at the start
_FORMS = (("utf-8", "\n"), ("utf-8", "\r\n"), ("utf-8-sig", "\n"), ("utf-8-sig", "\r\n"))


def _forms_of(text: Optional[str], hash_: Optional[str]) -> Set[Tuple[str, str]]:
    """The _FORMS in which text is the bytes of that hash. No file and no text are the same in each."""
    if hash_ is None:
        return set() if text else set(_FORMS)
    return {
        (c, end) for c, end in _FORMS if text is not None and hash_bytes(text.replace("\n", end).encode(c)) == hash_
    }


def _mixed(tidy: str, f: Kept, last: Optional[str], text: Optional[str]) -> bool:
    """Whether a text is what a file still as it was copied holds, whatever its line endings.

    Its lines may end in both ways, so that no one form has its bytes; the copy does.
    """
    data = read_copy(tidy, f) if last is not None and last == f["hash"] else None
    if data is None:
        return False
    try:
        return data.decode("utf-8-sig").replace("\r\n", "\n") == text
    except UnicodeDecodeError:
        return False  # not text, so no edit's text is it


def _edited(began: Set[Tuple[str, str]], now: Optional[str], became: str, others: Set[str]) -> Set[str]:
    """Return whose the change is to a file that an edit names.

    It's the chat's alone when the edit began from what was last seen (began: the forms it did in) and ended in what's
    there now.

    From anything else, others changed it first; ended otherwise, the rest can't be told.
    """
    if not began:
        return {"chat"} | others
    return {"chat"} if now is not None and began & _forms_of(became, now) else {"unsure", "chat"}


def record_before_step(tidy: str, step: str, paths: Optional[List[str]]) -> None:
    """paths: the files the step names; None: a shell step, which names none."""

    def do(m: Manifest, s: State) -> None:
        _settle(m, s, lambda f, _last, _now: _others(s, f["path"]))
        s["pending"][step] = _real(paths)

    _event(tidy, do)


def record_after_step(tidy: str, step: str, paths: Optional[List[str]], wrote: Optional[Wrote]) -> None:
    """Record whose each change was once a step of the tidying session has ended.

    paths is as record_before_step's. wrote is what the step's result says of the one file it edited; None when it
    doesn't say.
    """
    real = _real(paths)

    def do(m: Manifest, s: State) -> None:
        ran = step in s["pending"]
        s["pending"].pop(step, None)

        def whose(f: Kept, last: Optional[str], now: Optional[str]) -> Set[str]:
            if real is None:
                return {"chat"} if now is None and ran else {"unsure"}
            if f["path"] not in real:
                return _others(s, f["path"])
            if wrote is None:
                return {"unsure"}  # no word of the text before it
            was, became = wrote
            began = set(_FORMS) if _mixed(tidy, f, last, was) else _forms_of(was, last)
            return _edited(began, now, became, _others(s, f["path"]))

        _settle(m, s, whose)

    _event(tidy, do)


def record_turn_end(tidy: str) -> None:
    def do(m: Manifest, s: State) -> None:
        _settle(m, s, lambda f, _last, _now: _others(s, f["path"]))
        s["pending"] = {}

    _event(tidy, do)


def judge_undo(s: State, f: Kept, now: Optional[str]) -> Optional[str]:
    """Return what Undo may do with a file, or None when there's nothing of the session's to undo.

    The file is f, which is now as now says:
    - READY;
    - ASK, when whose a change was can't be told (no event of the chat came, or it was made while a step that could have
      made it was running);
    - NO, when the person changed it too and it's still there, or it can't be opened now (UNSEEN);
    - None, when it's as it was copied, or only the person changed it.
    """
    if now == f["hash"]:
        return None
    marks: Mapping[str, object] = s["files"].get(f["path"], {})
    last: Set[str] = set()
    if now != marks.get("seen", f["hash"]):
        last = _others(s, f["path"]) if s["heard"] else {"unsure"}
    unsure = marks.get("unsure") is True or "unsure" in last
    if not (marks.get("chat") or unsure):
        return None
    if now in UNSEEN:
        return NO
    if now is not None and (marks.get("yours") or "yours" in last):  # gone: putting it back writes over nothing
        return NO
    return ASK if unsure else READY
