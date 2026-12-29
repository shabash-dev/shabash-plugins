"""Keep each company's index of lists: every name a thread goes by, mapped to its one list file.

A thread goes by several names over its life (the session it started in, its branch, its ticket, the thread it was
sorted into), so index.json in the company's folder maps each to the same file. This module is the one writer of
company folders: it holds the paths, the index and its lock, the branch links in it, and the chats file read.
Two files record a chat's threads: CHAT_BRANCHES_FILE here (a chat's own branch and the threads carried on
it, chatbranches.py) and threadstore.json (which chat holds each thread now, threadstore.py).
Standalone, so the hook can use it as is.
"""

from __future__ import annotations

import contextlib, errno, fcntl, json, os, re, stat
import base, belowfiles, kinds, levers, own, programpaths, programruns
from checklist_text import make_slug, put_edits, with_newlines

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, Container, ContextManager, Mapping
    from typing_extensions import TypeGuard, Unpack
    from records_row import ChatBranch
    from records_carried import ListFile
    from records_files import ListNames


DATA = base.data_home("__compiled__" in globals())
ROOT = os.path.join(DATA, "checklists")


def find_company_folder(company: str) -> str:
    """Return the company's folder of lists under the checklists folder, its name made safe as a slug.

    Builds the path only: nothing is read, made or checked."""
    return os.path.join(ROOT, make_slug(company, 60))


def make_list_path(company: str, key: str | None) -> str:
    """Return where the list for this key lives in the company's folder: the key as a slug, ending in .md.

    Builds the path only: nothing is read or made."""
    return os.path.join(find_company_folder(company), make_slug(key) + ".md")


def is_file(p: str, top: str | None = None) -> bool:
    """Whether p is a plain file below the folder top, which is the checklists folder when top is None.

    Reached as open_below does: never through a link at p or at a folder on the way. A link is no list, and its
    target is never looked at. False when anything can't be looked at."""
    st = belowfiles.stat_below(top or ROOT, p)
    return st is not None and stat.S_ISREG(st.st_mode)


def in_folder(company: str, rel: object) -> str | None:
    """Return the list file an index entry names, when it stays inside the company's folder; else None.

    None for an entry that leaves the folder, by "../" or an absolute path, or that isn't a .md list. Nothing is read
    here: links are refused when the file is opened."""
    top = os.path.normpath(find_company_folder(company))
    p = os.path.normpath(os.path.join(top, str(rel)))
    return p if p.endswith(".md") and p.startswith(top + os.sep) else None


def is_put_away(p: str) -> bool:
    """Whether a list is in its company's done/ folder, by its path below the checklists folder.

    Never by a "done" anywhere else in the path: a repo or a home folder can have that name too."""
    names = belowfiles.names_below(ROOT, p)
    return names is not None and len(names) > 2 and names[1] == "done"


def write_file(p: str, text: str, new: bool = False, as_read: bool = False) -> None:
    """Save a list's text at p as a plain file with one name inside the checklists folder, all at once.

    Replaces the file whole (belowfiles.replace_below), or makes it when new, which raises FileExistsError when it's
    there, as open's "x" does; its folders are made as os.makedirs would. A reader in another process (a hook, the
    agent's helper) sees the old text or the new, never an empty or part-written list, as it did while the file was
    truncated and written in place. A read, change and write of a list holds its company's lock (lock_list). Anything
    at p that isn't a plain file with one name (a link, a hard link, a pipe) is refused and left as it is, as the
    write in place refused it; one swapped in after that look is replaced by the rename, never written through. The
    file it replaces keeps its permissions whatever the writer's umask, as the write in place kept them, and one the
    writer can't write (made read-only) is refused, as the write in place refused it. as_read: the text was read to be
    written back (edit_file), so its bytes that aren't text are written as they were. Raises PermissionError for a
    path that doesn't end in .md or a file it can't write, and OSError otherwise, such as when p is outside the
    folder."""
    if not p.endswith(".md"):
        raise PermissionError(f"not a checklist: {p}")
    there = belowfiles.stat_below(ROOT, p)
    if there is not None and not (stat.S_ISREG(there.st_mode) and there.st_nlink == 1):
        raise OSError(f"not a plain file with one name: {p}")
    if there is not None and not os.access(p, os.W_OK):  # a list made read-only stays as it is, as open(p, "w") left it
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), p)
    encoding, errors = ("utf-8", "surrogateescape") if as_read else (None, None)
    belowfiles.replace_below(ROOT, p, text, like=there, new=new, encoding=encoding, errors=errors)


def read_as_written(p: str) -> str:
    """Return the text of a list or doc with every byte and line ending kept.

    It's for a caller that writes the text back with write_file's as_read. Raises OSError as belowfiles.read_below
    does."""
    return belowfiles.read_below(ROOT, p, errors="surrogateescape", encoding="utf-8", newline="")[0]


def edit_file(p: str, was: str | None, *changes: Callable[[str], list[tuple[int, int, str]]]) -> bool:
    """Change parts of a list or doc, every other byte as it was, and return whether it was written.

    For a change to a few lines of one that's there (a cloud session's steps go in by cloudinbox._steps). The file is
    read once here, and what a change needs to know of the list, such as which step is which, it works out from the
    text it's given: a list read before this may since have been written by an agent, which takes no lock. Each change
    is given the file's text, after the changes before it, with every line ending one newline and a byte that isn't
    text kept (checklist_text.as_shown gives the words a reader shows), and returns its edits for
    checklist_text.put_edits. With no edits from any, nothing is written. was: the text to change when the file has
    gone since it was read, which makes it again; with None, a file that has gone is no list, and nothing is
    written. Call it inside the list's lock. Raises OSError as write_file does, and as belowfiles.read_below does for
    a file that's there and can't be read, so a change that wasn't made is never taken for one with nothing to do."""
    try:
        raw = read_as_written(p)
    except FileNotFoundError:
        if was is None:
            return False
        raw = was
    changed = False
    for change in changes:
        edits = change(with_newlines(raw))
        raw, changed = put_edits(raw, edits), changed or bool(edits)
    if changed:
        write_file(p, raw, as_read=True)
    return changed


def lock_list(p: str) -> ContextManager[object]:
    """Return the lock to hold while a list at p is read, changed and written back, not yet taken.

    It's p's company's lock (locked), the one replace_changed and the index's writers hold, so two presses at once
    (the app's server answers each on its own thread) and a hook or the agent's save never write over each other's
    change: each reads the list inside the lock, as the writer before it left it. A p outside the checklists folder
    has no company and is no list (listread.read_file reads None there, and write_file refuses it), so it holds
    nothing."""
    names = belowfiles.names_below(ROOT, p)
    return locked(names[0]) if names else contextlib.nullcontext()


# index.json path -> (its identity, file_identity; what it parsed to; each list file's thread names): find_list() reads it for
# every row and step
_INDEXES: dict[str, tuple[tuple[int, ...], dict[str, str], dict[str, set[str]]]] = {}
INDEXES_MAX = 64  # companies; the server runs for days


def read_index(company: str) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Return a company's index and the thread names each list file is filed under; both empty with none.

    The index is {name: file relative to the company's folder}, kept and never to be changed by a caller; both are
    empty when there's no index or it doesn't parse, and an index that isn't an object reads as empty. Read as
    read_below reads, again only when it changed, and worked out again only when it's a different file or changed:
    writers replace it with a new file, so a new inode."""
    p = os.path.join(find_company_folder(company), "index.json")
    try:
        text, st = belowfiles.read_below(ROOT, p)
        key = belowfiles.file_identity(st)  # of the text read, so the key and the contents always match
        hit = _INDEXES.get(p)
        if hit and hit[0] == key:
            return hit[1], hit[2]
        d = json.loads(text)
    except (OSError, ValueError):  # no index yet, or a broken one: find falls back to file names
        return {}, {}
    d = d if isinstance(d, dict) else {}
    threads: dict[str, set[str]] = {}
    for n, r in d.items():
        if kinds.is_thread_key(n) and isinstance(r, str):
            threads.setdefault(r, set()).add(n)
    if len(_INDEXES) >= INDEXES_MAX:
        _INDEXES.clear()
    _INDEXES[p] = (key, d, threads)
    return d, threads


def index_of(company: str) -> dict[str, str]:
    """Return a copy of a company's index for the caller to change; empty when there's none or it's bad.

    The index maps each name to its file, relative to the company's folder."""
    return dict(read_index(company)[0])


def _company_fd(company: str) -> int:
    """Open the company's folder, making it if need be, and return its fd for the caller to close.

    Opened as own.folder_fd does, never through a link out of the checklists folder. Raises OSError."""
    return own.folder_fd(ROOT, [make_slug(company, 60)], make=True)


def save_index(company: str, idx: dict[str, str]) -> None:
    """Write a company's index whole, readable by its owner only, replacing the old file at once.

    The caller holds the company's lock. A folder standing at the index's name is moved aside and the write tried
    again. Raises OSError otherwise."""
    p, text = os.path.join(find_company_folder(company), "index.json"), json.dumps(idx, indent=1, sort_keys=True)
    try:
        belowfiles.replace_below(ROOT, p, text, mode=0o600)  # 0600, as mkstemp's was
    except IsADirectoryError:  # a folder planted where the index goes: set aside, and the index written in its place
        d = _company_fd(company)
        try:
            belowfiles.set_aside(d, "index.json")
        finally:
            os.close(d)
        belowfiles.replace_below(ROOT, p, text, mode=0o600)


class locked:
    """Hold one company's index lock, so one writer at a time reads, changes and saves the index.

    The writers are the app's threads and the hooks' processes. With top, it holds the lock of the company's file in
    that folder instead: the move's record of steps, keptsteps.steps_root. The index is never written without the
    lock, as git never writes a ref or its index without its lockfile: a lock held past
    levers.INDEX_LOCK_WAIT_SECONDS raises TimeoutError, and one that can't be had raises OSError, both before
    anything is read, so the caller's change is refused whole and said, as a full disk's is. A change is never made
    over another writer's, which a write without the lock could undo, the index being replaced whole."""

    fd: int  # the lock's open file, held from __enter__ to __exit__

    def __init__(self, company: str, top: str | None = None) -> None:
        """Note which company's lock this is and the folder it's in; nothing is opened until the block starts."""
        self.company, self.top = company, top

    def __enter__(self) -> locked:
        """Take the company's lock, waiting for it, and return this lock for the block.

        The company's folder and its lock file are made when missing. Raises TimeoutError when another writer holds
        the lock too long, and OSError when it can't be had; either is said in errors.log first."""
        try:
            self.fd = self._held()
        except OSError:  # said here, as a hook that calls this may go on without saying (TimeoutError is an OSError)
            base.log_failure("listindex.locked")
            raise
        belowfiles.end_look()  # what's read under the lock is read to be changed, so as it is now
        return self

    def _held(self) -> int:
        """Open the company's lock file, making the folder and the file when missing, and return it held.

        A lock file that can't be opened is put right first. Raises TimeoutError when another writer still holds the
        lock after levers.INDEX_LOCK_WAIT_SECONDS, and OSError when there's no lock to have."""
        d = own.folder_fd(self.top, [make_slug(self.company, 60)], make=True) if self.top else _company_fd(self.company)
        try:
            try:
                # never truncated: a lock has no contents. Opened as it is, made only when it isn't there
                # (own.open_made): an open that may make it can fail while another writer makes it
                fd = own.open_made(d, ".index.lock", os.O_RDWR | os.O_CREAT)
            except OSError:
                fd = self._mended(d)  # Claude (or a sandboxed Codex) may put anything at .index.lock
        finally:
            os.close(d)
        if not self._take(fd):
            os.close(fd)
            raise TimeoutError(f"the checklist index's lock stayed held: {self.company}")
        return fd

    @staticmethod
    def _mended(d: int) -> int:
        """Put right whatever stands at the lock file's name in the folder d, then open or make the lock.

        A link or a pipe is removed, never followed or opened, a folder moved aside, and a plain file that can't be
        opened because its mode was taken away is given its mode back, the same file, so a writer that holds it still
        does. One writer mends at a time, by a lock on the folder itself, waited for as long as the index's own: the
        name is looked at, changed and opened with no other mender in between, so a lock one writer just made is
        never removed or moved by the next. Without it, two writers held the lock at once in many rounds with a link
        or a folder planted there. A writer that waited finds the lock the one before it made, and opens it. Raises
        TimeoutError when the folder's lock can't be had in time, and OSError when there's no lock to have."""

        if not base.lock_within(d, levers.INDEX_LOCK_WAIT_SECONDS):
            raise TimeoutError("the folder is held: the lock's name can't be mended now")
        try:
            try:
                return own.open_made(d, ".index.lock", os.O_RDWR | os.O_CREAT)  # mended by the writer before this one
            except OSError:
                mode = own.read_stat(".index.lock", dir_fd=d, follow_symlinks=False).st_mode
                if stat.S_ISREG(mode):
                    os.chmod(".index.lock", 0o600, dir_fd=d, follow_symlinks=False)
                elif stat.S_ISDIR(mode):
                    belowfiles.set_aside(d, ".index.lock")
                else:
                    os.unlink(".index.lock", dir_fd=d)
            return own.open_made(d, ".index.lock", os.O_RDWR | os.O_CREAT)
        finally:
            fcntl.flock(d, fcntl.LOCK_UN)

    @staticmethod
    def _take(fd: int) -> bool:
        """Whether the lock on fd was taken within the lock wait; False when it's still held then.

        The wait is levers.INDEX_LOCK_WAIT_SECONDS. On an error fd is closed and the error raised."""

        try:
            return base.lock_within(fd, levers.INDEX_LOCK_WAIT_SECONDS)
        except BaseException:
            os.close(fd)
            raise

    def __exit__(self, *a: object) -> None:
        """Release the company's lock and close its file."""
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def replace_changed(p: str, made: Callable[[], Mapping[str, str | None]]) -> list[str]:
    """Write a list's files as one set under the company's lock, and return the paths replaced.

    Used by threadfiles.write_files. Each path made gives, all in the folder of p's company, is replaced whole with its
    text, never through a link, when it doesn't hold that text already; one whose text is None is left as it is, and
    one whose text is "" is removed when it's there (a file the record no longer makes: a new thread's spec). made
    is called once the lock is held, so what it reads is never older than what the writer before it wrote: of two
    writers at once, the last to write has read what the first did. A write that fails, such as on a full disk, ends
    the set there: it's said in errors.log by the file's path, that file and those after it stay as they were, and
    the paths replaced before it are still returned. Raises PermissionError, with nothing written, for a p outside
    the checklists folder, and whatever made or the lock raises."""
    wrote: list[str] = []
    names = belowfiles.names_below(ROOT, p)
    if not names:
        raise PermissionError("not in the checklists folder")
    with locked(names[0]):
        for p, text in made().items():
            try:
                if text == "" and own.is_path_or_link_there(p, writes_here=True):
                    belowfiles.unlink_below(ROOT, p)
                    wrote.append(p)
                elif text and not _holds(p, text):
                    belowfiles.replace_below(ROOT, p, text)
                    wrote.append(p)
            except OSError:
                base.log_failure(f"listindex.replace_changed {p}")
                break
    return wrote


def make_company_lock(company: str, top: str | None = None) -> locked:
    """Return the company's lock, not yet taken, for a writer of several of its files at once.

    For the move of an old thread into its log, oldthreads.move_thread, which isn't replace_changed. With top, the lock
    of the company's file in that folder, for keptsteps.save_step_entry."""
    return locked(company, top)


def _holds(p: str, text: str) -> bool:
    """Whether the file at p holds exactly text; False for other text, no file or one that can't be read."""
    try:
        return belowfiles.read_below(ROOT, p)[0] == text
    except OSError:  # replace_below puts the text there, in place of whatever stands at p
        return False


def lists_of(company: str) -> list[str]:
    """Return the paths of every list the company's index names, each once, sorted, inside its folder."""
    found = {in_folder(company, rel) for rel in index_of(company).values()}
    return sorted(p for p in found if p)


def find_listed_path(p: object) -> str | None:
    """Return the real path of the to-do list at p when its company's index names it; else None.

    A thread's doc next to its list, the standards guide or any other .md in the folder is never read as a list. A
    hook that sees a file written asks this, never whether it ends in .md under the folder: otherwise a thread's doc
    was warned about its step count as if it were a list. None for anything that isn't a .md path below a company's
    folder."""
    if not isinstance(p, str) or not p.endswith(".md"):
        return None
    real, root = os.path.realpath(p), os.path.realpath(ROOT) + os.sep
    if not real.startswith(root) or os.sep not in real[len(root) :]:
        return None
    company = real[len(root) :].split(os.sep, 1)[0]
    return real if real in {os.path.realpath(x) for x in lists_of(company)} else None


def index_names(**ids: Unpack[ListNames]) -> list[str]:
    """Return every name a thread goes by, for the index, most specific first; empty values left out.

    Its ticket, branch, thread and sessions, the latest session first, then its key, each as `<kind>:<value>`."""
    ticket, branch, thread, key = ids.get("ticket"), ids.get("branch"), ids.get("thread"), ids.get("key")
    out = [
        kinds.name_key("ticket", ticket) if ticket else None,
        kinds.name_key("branch", branch) if branch else None,
        kinds.thread_key(thread) if thread else None,
    ]
    out += [kinds.session_key(s) for s in reversed(list(ids.get("sessions") or []))]
    if key:
        out.append(kinds.name_key("key", key))
    return [x for x in out if x]


def register_list(company: str, file: str, **ids: Unpack[ListNames]) -> None:
    """Point all of this work's names at its list file in the company's index, saving it on change.

    file is relative to the company's folder; the index is written under the company's lock. A chat's own branch is
    never one of a thread's names (is_chat_branch): otherwise a prompt on the chat's branch filed the chat's thread
    under it, and the chat's branch then couldn't open its PR into main. A list put away in done/ takes no new name
    and nothing is written: its names are the ones it had when it merged (archive moves them), so a merged thread
    never takes on a new chat, branch or key, as a prompt in a folder still on a merged thread's branch would. Raises
    TimeoutError or OSError when the lock or the write fails."""
    rel = os.path.relpath(file, find_company_folder(company))
    if rel.startswith("done" + os.sep):
        return
    if is_chat_branch(company, ids.get("branch")):
        ids = {**ids, "branch": None}
    with locked(company):
        idx = index_of(company)
        changed = False
        for n in index_names(**ids):
            if idx.get(n) != rel:
                idx[n] = rel
                changed = True
        if changed:
            save_index(company, idx)


def unregister_branch(company: str, branch: str, file: str) -> bool:
    """Remove only this branch's link to this list from the index; return whether it was there.

    file is relative to the company's folder. The link was made because a chat was on the branch, and is taken out
    once the branch's commits show it's another thread's work. The index is written under the company's lock only
    when the link was there. Raises TimeoutError or OSError when the lock or the write fails."""
    with locked(company):
        idx = index_of(company)
        rel = os.path.relpath(file, find_company_folder(company))
        link = kinds.name_key("branch", branch)
        if idx.get(link) != rel:
            return False
        del idx[link]
        save_index(company, idx)
    return True


def _one_thread(threads: dict[str, set[str]], f: str | None, among: Container[object] | None) -> str | None:
    """Return the one thread whose own list is f; None when there's none or it can't be told.

    threads: each file's `thread:` names (read_index). When several share the file, as a list adopted or two IDs
    whose names were cut to one file name, the one of them in among, the project's threads, when exactly one is;
    never the first of several by how their IDs sort. One lookup, rather than a pass over the whole index for each,
    which made each build slow."""
    tids = (
        sorted(t for k in threads.get(f, ()) if (t := kinds.thread_of_key(k)) is not None)
        if f and isinstance(f, str)
        else []
    )
    if len(tids) > 1 and among is not None:
        tids = [t for t in tids if t in among]
    return tids[0] if len(tids) == 1 else None


def keep_branch(company: str, root: str | None, tid: str, path_: str, short: str) -> tuple[str, bool]:
    """Return a thread's branch and whether it's new, making and indexing a free one when it has none.

    The branch the index links to the thread's list (path_) already, when there's one; else a new name kept for it
    now and linked in the index, free here among the branches fetched from origin and the names other threads hold
    (free_branch, which runs git). The prompt hook's start of a thread (chat_branch.thread_branch) and a job started
    in the cloud (srv_cloud) both keep it here. A thread linked to several branches, in data from before every thread
    got its own branch, gets none: ("", False), never a guess among them and never one more."""
    held = branches_of_thread(company, tid)
    if held:
        return (held[0], False) if len(held) == 1 else ("", False)
    name = free_branch(root, company, short)
    register_list(company, path_, branch=name)
    return name, True


def branches_of_thread(company: str, tid: str | None) -> list[str]:
    """Return the branches the index links to a thread, by its ID, in name order; empty for no thread.

    An old ID is resolved to the new one (threadid.resolve_any_id). One at most for a thread started since every thread
    got a new branch of its own, possibly more in data from before."""
    import threadid  # lazy: start-up

    resolve = threadid.load_resolver()
    return sorted(b for b, t in threads_of_branches(company).items() if tid and resolve(t) == tid)


def free_branch(root: str | None, company: str, short: str, prefix: str = "") -> str:
    """Return a branch name made from a task's short name, numbered past every name already taken.

    "Old threads keep IDs" gives old-threads-keep-ids, then -2, -3 … past names taken: one another thread or chat
    holds, and, with root, a branch here or fetched from origin, which runs git for-each-ref and raises when git
    can't start, fails or times out. A name is taken in any letter case, as a Mac's disk keeps branches, and by the
    branches under it: git can't make `fix` beside `fix/login`. A name pushed to GitHub since the last fetch isn't
    seen: that push is refused by git.
    prefix: what the name will be given after it ("session/" for a chat's branch), checked with it. An empty short
    name gives "work"."""

    # git refuses ".." anywhere in a name and ".lock" at its end
    slug = re.sub(r"\.\.+|\.(?=lock$)", "-", make_slug(short.lower(), levers.BRANCH_NAME_MAX).strip("-."))
    base = slug.strip("-") or "work"
    taken = set(threads_of_branches(company)) | chat_branches(company)
    if root:
        refs = ["for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"]
        argv = [programpaths.require_program("git"), "-C", root, *refs]
        r = programruns.run_process(argv, "git", capture_output=True, text=True, timeout=3)
        r.check_returncode()  # an unread list of branches is never none: the name given could be another task's
        for ref in r.stdout.split():
            taken.add(ref.split("/", 3)[3] if ref.startswith("refs/remotes/") else ref[len("refs/heads/") :])
    taken = {name.lower() for name in taken}
    taken |= {
        branch[: m.start()] for branch in taken for m in re.finditer("/", branch)
    }  # git's folder of the ones under it
    n = 1
    while prefix + (base if n == 1 else f"{base}-{n}") in taken:
        n += 1
    return base if n == 1 else f"{base}-{n}"


# ---------- a chat's own branch for coordinated feature work; independent tasks route to the default branch ----------
CHAT_BRANCHES_FILE = (
    "sessions.json"  # in each company's folder: {chat id: {"branch": its branch, "threads": [ids, as started]}}
)


def names_chat_branch(v: object) -> TypeGuard[ChatBranch]:
    """Whether an entry of the chats file names a chat's own branch.

    Shabash writes the file: start_chat_branch."""
    return isinstance(v, dict) and isinstance(v.get("branch"), str)


def read_chat_branches(company: str) -> dict[str, ChatBranch]:
    """Return the company's chats that have a branch of their own; empty with none or a bad file.

    A fresh dict the caller may change, read from sessions.json (CHAT_BRANCHES_FILE); empty when there's none, it can't be read
    or it doesn't parse."""
    try:
        text, _ = belowfiles.read_below(ROOT, os.path.join(find_company_folder(company), CHAT_BRANCHES_FILE))
        d = json.loads(text)
    except (OSError, ValueError):  # no chat has a branch yet, or a broken file: none has one
        return {}
    return {k: v for k, v in d.items() if names_chat_branch(v)} if isinstance(d, dict) else {}


def chat_branches(company: str) -> set[str]:
    """Return the company's chats' own branches, never a thread's."""
    return {r["branch"] for r in read_chat_branches(company).values()}


def is_chat_branch(company: str, branch: str | None) -> bool:
    """Whether a branch is one of the company's chats' own branches, never a thread's."""
    return bool(branch) and branch in chat_branches(company)


def sessions_of(company: str, c: ListFile | None) -> list[str]:
    """Return the session IDs of the chats filed under this list, in index order; empty with no list.

    Every chat on the thread, from the index's `session:<id>` keys, for the PR review's read of what the person asked
    (asks.py)."""
    if not c or not c.get("path"):
        return []
    rel_p = os.path.relpath(c["path"], find_company_folder(company))
    return [
        sid for k, v in index_of(company).items() if (sid := kinds.key_value(k, "session")) is not None and v == rel_p
    ]


def thread_of_branch(company: str, branch: str | None, among: Container[object] | None = None) -> str | None:
    """Return the thread whose own list the index names for this branch, or None.

    The hook links them when the chat makes the branch or commits on it: the one sure link from a branch with no
    commits yet to its thread. None for no branch, a chat's own branch, no link, or a list that isn't exactly one
    thread's. among: the project's thread IDs, for a list several threads share (_one_thread)."""
    if is_chat_branch(company, branch):  # never a thread's, whatever an older index says (register_list)
        return None
    idx, threads = read_index(company)
    return _one_thread(threads, idx.get(kinds.name_key("branch", branch)) if branch else None, among)


def threads_of_branches(company: str, among: Container[object] | None = None) -> dict[str, str]:
    """Return the thread for every branch the index links to a thread's own list, in one index read.

    For building every row of a repo at once. A chat's own branch, and a branch whose list isn't exactly one
    thread's, are left out."""
    idx, threads = read_index(company)
    own = chat_branches(company)  # a chat's own branch is never a thread's (register_list)
    out = {}
    for k, v in idx.items():
        branch = kinds.key_value(k, "branch")
        tid = _one_thread(threads, v, among) if branch is not None and branch not in own else None
        if branch is not None and tid:
            out[branch] = tid
    return out


def threads_of_file(p: str) -> set[str]:
    """Return the threads whose own list is the file p, by the index in its company's folder.

    How a list Claude just ticked is traced to the thread whose commits it covers. Empty for a file outside the
    checklists folder or not in a company's folder. Looked up in the index's own record of each file's thread names,
    never by a pass over the whole index: the list asks this for every row, and a pass for each made builds slow."""
    names = belowfiles.names_below(ROOT, p)
    if not names or len(names) < 2:
        return set()
    return {
        t
        for k in read_index(names[0])[1].get(os.path.join(*names[1:]), ())
        if (t := kinds.thread_of_key(k)) is not None
    }


def find_list_path(company: str, c: ListFile | None) -> str | None:
    """Return the list's path relative to its company's folder, or None with no list."""
    return os.path.relpath(c["path"], find_company_folder(company)) if c else None
