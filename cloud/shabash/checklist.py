"""The checklist for a thread: what it needs, ticked off as it gets done. All its conversations condense into
this one file, so picking the work back up starts from what's next.

One Markdown file per thread, in ~/.shabash/checklists/<company>/<work>.md:

    # Sending limits
    The task: refuse sends over the daily limit, from the right address.

    - [x] A sending limit that refuses the send
    - [ ] PR open with CI green

    ## Follow-up
    - Per-account limits

Items above "## Follow-up" are this PR's; below are notes for the person to decide on, never tasks of their own. A thread goes by several names over its
life (the session it started in, its branch, its ticket, the thread it was sorted into), so an index maps every one of
them to the same file (index.json in the company's folder). Everyone who reads or writes a checklist finds it through
find(): the app, the jobs Shabash starts, and the prompt hook, which runs this file from ~/.shabash/hooks.

When the work merges, the file moves to done/ with the PR it shipped in; its follow-ups stay in it.
Standalone (no engine imports but own.py, for its own files), so the hook can use it as is.
"""

from __future__ import annotations

import datetime, fcntl, json, os, re, stat
import base, kinds, own

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import IO, Callable, Container, Iterable, Mapping

    import threadlog, threadrecord
    from kinds import StepKind, StepResult, TestKind
    from typing import Final
    from typing_extensions import TypeGuard  # typing's own from 3.10
    from typing_extensions import Unpack  # typing's own from 3.11
    from records import ChatAsks, Checklist, ChecklistIds, ListNames
    from records import (
        ChatBranch,
        Choice,
        DesignChoice,
        DocPart,
        DocRead,
        ListFile,
        ListStep,
        PlanRead,
        Risk,
        TestLine,
        TurnedDown,
    )

DATA = os.path.expanduser(((None if "__compiled__" in globals() else os.environ.get("SHABASH_HOME")) or "~/.shabash"))
ROOT = os.path.join(DATA, "checklists")


class _Line:
    """A one-line pattern matched against a line with its trailing spaces off (25 Oct): written as `(.+)$`, it reads
    the rest of the line in one pass, where `(.+?)\\s*$` retried at every run of spaces and grew with the square of
    the line's length (7.6 s on a step with 40,000 spaces). Its groups are what the lazy form gave."""

    def __init__(self, pattern: str, blank: str = "") -> None:
        self.pattern, self.blank = re.compile(pattern), re.compile(blank) if blank else None

    def match(self, line: str) -> re.Match[str] | None:
        # blank: the line read whole when it's only spaces after its start, which the lazy form gave its last space
        return self.pattern.match(line.rstrip()) or (self.blank.match(line) if self.blank else None)


ITEM = _Line(r"^\s*[-*]\s+\[( |x|X|>)\]\s+(.+)$", r"^\s*[-*]\s+\[( |x|X|>)\]\s+(\s)$")  # "- [ ]  ": a step, " "
FOLLOW = re.compile(r"(?im)^##\s*follow[- ]?ups?\b.*$")
# A list is the work alone (D60, Robin, 13 Oct: "i want the tasks to be pure to the work, so that they can actually
# finish"): what's tried goes in `Test:` lines, under each step since 3 Dec and under Testing on a list from before
# (and in a typed thread's spec), and what has to happen in review (a migration applied, a deploy, a sign-off) under
# In review. Neither counts toward the list being finished
TESTING = "## Testing"
REVIEW = re.compile(r"(?im)^##\s*in review\b.*$")
REVIEW_HEAD = "## In review"
# the repos a task's work goes in, by name, under its title (docs/WHERE-WORK-LIVES.md): only for work from a folder of repos
REPOS = re.compile(r"(?im)^Repos:[ \t]*(.*)$")
# the thread this one follows up on (open or merged), by its id: links run in a line through time, never parent and child (Robin,
# 9 Oct: "it's linear, not a hierarchy"), kept in the list so the link outlives the chat's marks
CARRIES_ON = re.compile(r"(?im)^Carries on:[ \t]*([A-Za-z0-9/._:-]+)[ \t]*$")
FOLLOWS_ID = re.compile(r"[A-Za-z0-9/._:-]+")  # the thread a recorded one carries on, as that line names one
# the PR a list shipped in, as archive writes it when the PR merged: its thread is merged, Done by itself (settle)
MERGED_LINE = "Merged in #{number} on {day}."
MERGED_IN = re.compile(r"(?m)^Merged in #(\d+) on \d{4}-\d\d-\d\d\.[ \t]*$")
# whose work it is when it's someone else's: a part handed to another engineer (docs/HOW-EACH-REPO-SHIPS.md)
# what shows a finished task's goal is met, in Claude's words: the commit, the test that passed, the page (Robin, 9 Oct;
# docs/HOW-EACH-REPO-SHIPS.md piece 6). Shown on the row; done never waits for it
PROOF = re.compile(r"(?im)^Proof:[ \t]*(\S[^\n]*)$")  # the rest of the line: words(), cut to levers.PROOF_SHOWN_MAX
# a header line's name is levers.HEADER_CHARS at most, here and in COMPANY and SHORT (threadrecord.missing refuses
# a longer one by that number; tests/test_threadrecord_missing.py holds the two together)
OWNER = re.compile(r"(?im)^Owner:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
# the work only changes files git ignores (Robin, 13 Nov): no branch, no PR, Done once ticked with its Proof line
IGNORED = re.compile(r"(?im)^Files:[ \t]*ignored by git[ \t]*$")
IGNORED_LINE = "Files: ignored by git"
# where a thread stands and what's next, written by the chat that moved on to other work with steps still open, so whoever
# picks it up knows (Robin, 16 Oct: a chat that moves to a new thread finishes or hands off the last one)
HANDOFF = re.compile(
    r"(?im)^Hand-off:[ \t]*(\S[^\n]*)$"
)  # the rest of the line: words(), cut to levers.HANDOFF_SHOWN_MAX
# which of the person's own companies the work is in, as Claude picked it (companies.py; D55, Robin, 12 Oct): only where
# the person has named companies
COMPANY = re.compile(r"(?im)^Company:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
# the thread's name in a few words, as Claude wrote it (a `short:` line in the mailbox; Robin, 16 Oct): rows, the Map's
# pills and the status line show it, the drawer the full name. Without one they show the full name
SHORT = re.compile(r"(?im)^Short:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
ROUTE = re.compile(r"(?im)^Route:[ \t]*(main|feature|none)[ \t]*$")
SCOPE = re.compile(r"(?im)^Scope:[ \t]*(\S[^\n]{0,239}?)[ \t]*$")
# a thread's check, written on its list and tried in review (13 Oct, none holds the work): "Test: …" Claude
# can do later on this Mac, "Test (you): …" only the person can (their accounts, their eye), "Test (team): …" a
# teammate does, "Test (over time, until 8 Nov): …" takes a while of use (D45, Robin, 11 Oct). Tried, it says how it
# went: "Test passed: …", "Test (you) failed: …" (mark_test). A bullet before it reads the same: "- Test (you): …"
# (20 Oct: a doc's `## Testing` part lists its checks as bullets, and they weren't read). Its words are the rest of the
# line, however long (25 Oct: a check over 300 characters, the usual way being one marked failed with its problem,
# wasn't read at all, and left the drawer, the PR and what holds the merge); taken greedily to the line's end, so
# reading one costs the same however long it is and wherever its spaces are, and cut only where it's shown or sent
TEST_LINE = re.compile(
    r"(?im)^(?:[-*][ \t]+)?Test(?:[ \t]*\(([^)\n]{1,60})\))?(?:[ \t]+(passed|failed))?:[ \t]*(\S[^\n]*)$"
)
TEST_RESULTS = kinds.TEST_RESULTS
# a plan box whose words are a tried check: "- [x] Test passed: … · by Claude" (77 such lines in 112 lists on Robin's
# Mac, 27 Nov), the box an agent ticked as it ran the check and wrote how it went. The box before it is the plan's;
# the check is read as any other tried one. A box with no result word ("- [x] Test: …") says a plan line was done, not
# how its check went, so it stays unread, as before
TEST_BOX = re.compile(r"(?i)^[-*][ \t]+\[[ xX]\][ \t]+(?=Test(?:[ \t]*\([^)\n]{1,60}\))?[ \t]+(?:passed|failed):)")


def words(m: re.Match[str] | None, group: int = 1) -> str:
    """A matched line's words, its trailing spaces and tabs off: the patterns above take the rest of the line."""
    return (m.group(group) or "").rstrip(" \t") if m else ""


def cut(text: str, n: int) -> str:
    """text as a row shows it: at most n characters, the last an ellipsis when it was longer ("" when n is under 1)."""
    return text if len(text) <= n else text[: n - 1].rstrip() + "…" if n >= 1 else ""


SEEDED = "<!-- seeded by Shabash: a draft until Claude checks it against the code -->"


def item_line(text: str, done: object = False) -> str:
    """One step as a list's line, the form ITEM reads back: "- [x] text" when done, "- [ ] text" when not."""
    return f"- [{'x' if done else ' '}] {text}"


def slug(x: object, n: int = 80) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(x)).strip("-")[:n] or "work"


def folder(company: str) -> str:
    return os.path.join(ROOT, slug(company, 60))


def path(company: str, key: str | None) -> str:
    return os.path.join(folder(company), slug(key) + ".md")


# Claude may edit the checklists folder (hooks.py's permission), and index.json lives in it, so nothing there is
# trusted to point at a file: not a name in the index ("../", an absolute path), a link (a list linked to ~/.zshenv,
# a folder linked to ~), or a hard link. Every file in it is opened by walking down from the folder one name at a time,
# each opened without following a link (O_NOFOLLOW, with the folder above as dir_fd), so there's no gap between a check
# and the open for a link to be swapped into; and a list is read or written only when it's a plain file with one name.
def names_below(top: str, p: str) -> list[str] | None:
    """p's names below the folder top, or None when p isn't below it (after any "..")."""
    a = os.path.abspath(p)
    # top as given, and only when p isn't below that, top with its links resolved (realpath walks every folder of it:
    # 7,420 calls a build of the list, nearly all answered by the first)
    for t in (os.path.abspath(top), None):
        t = t if t is not None else os.path.realpath(top)
        if a.startswith(t + os.sep):
            return a[len(t) + 1 :].split(os.sep)
    return None


def _at(top: str, p: str, make: bool = False, mode: int = 0o777) -> tuple[int, str]:
    """(an fd for p's folder, reached as own.folder_fd does, and p's own name in it); PermissionError when p isn't below
    the folder top. The caller closes the fd."""
    names = names_below(top, p)
    if not names:
        raise PermissionError(f"not inside {top}: {p}")
    return own.folder_fd(top, names[:-1], make, mode), names[-1]


def _fdopen(
    fd: int, mode: str = "r", *, encoding: str | None = None, errors: str | None = None, newline: str | None = None
) -> IO[str]:
    """os.fdopen, closing fd when it can't be opened, so no fd is left behind."""
    try:
        return os.fdopen(fd, mode, encoding=encoding, errors=errors, newline=newline)
    except BaseException:
        os.close(fd)
        raise


def open_below(top: str, p: str, flags: int, mode: int = 0o666, make: bool = False) -> int:
    """os.open(p, flags, mode) for a plain file below the folder top, never through a link at p or at any folder on
    the way (own.folder_fd), never hanging on a pipe. Raises OSError (PermissionError when p isn't below top)."""
    d, name = _at(top, p, make)
    try:
        return own.open_file(d, name, flags, mode)
    finally:
        os.close(d)


# each file read_below has read, by what it was asked: the file's identity then (_identity), its text and stat. A file
# is read again only when it changed (28 Oct: each build of the list read 1,636 files 5,885 times, 2.1 s of 8)
_READ: dict[tuple[str, str, int, str | None, str | None], tuple[tuple[int, ...], str, os.stat_result]] = {}
_READ_MAX = 20_000  # files kept: well above a person's lists (1,636 here); the server runs for days


def _identity(st: os.stat_result) -> tuple[int, ...]:
    """What makes a file the same file with the same text: which file it is (device and inode), when its text and its
    own record last changed, and its size."""
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)


def read_below(
    top: str, p: str, limit: int = -1, errors: str | None = None, encoding: str | None = None
) -> tuple[str, os.stat_result]:
    """(text, stat) of a plain file with one name below the folder top, opened as open_below does; raises OSError
    otherwise. A file read before comes back as it was read while one lstat of p finds that very file unchanged (_READ):
    a link put there, or a file rewritten or replaced, is another identity, and is read again as open_below does. A
    path with nothing there raises FileNotFoundError at once."""
    key = (top, p, limit, errors, encoding)
    if not names_below(top, p):
        raise PermissionError(f"not inside {top}: {p}")  # as _at says it, before anything at p is looked at
    try:
        now: os.stat_result | None = own.lstat(p)
    except FileNotFoundError:
        _READ.pop(key, None)
        raise  # nothing there: the safe way would find nothing too, after walking every folder to it
    except OSError:  # not a shortcut: unreachable by this look, so read the safe way, which says why
        now = None
    kept = _READ.get(key)
    if kept is not None and now is not None and stat.S_ISREG(now.st_mode) and _identity(now) == kept[0]:
        return kept[1], kept[2]
    with _fdopen(open_below(top, p, os.O_RDONLY), errors=errors, encoding=encoding) as fh:
        st = own.one_file(fh.fileno())
        text = fh.read(limit)
    if len(_READ) >= _READ_MAX:
        _READ.clear()  # bounded: what's read next is read the safe way again
    _READ[key] = (_identity(st), text, st)
    return text, st


def unlink_below(top: str, p: str) -> None:
    """Removes the name p below the folder top (a link itself, never what it points at), reached as open_below does."""
    d, name = _at(top, p)
    try:
        os.unlink(name, dir_fd=d)
    finally:
        os.close(d)


def take_below(top: str, p: str, limit: int = -1, errors: str | None = None) -> str:
    """The text of the file p below the folder top, taken by one reader alone and removed: renamed within its folder
    to a name of this reader's own first, so of readers at once exactly one gets it (the mailbox, which a hook and
    Shabash's helper both take). A link, or anything not a plain file with one name, is taken and removed unread: "".
    Raises FileNotFoundError when nothing is there, or another reader took it first."""
    d, name = _at(top, p)
    try:
        mine = f".{name}.{os.urandom(6).hex()}.taking"  # a dot file, which nothing reads as a mailbox
        os.rename(name, mine, src_dir_fd=d, dst_dir_fd=d)
        try:
            with _fdopen(own.open_file(d, mine, os.O_RDONLY), errors=errors) as fh:
                own.one_file(fh.fileno())
                return fh.read(limit)
        except OSError:
            return ""  # a link, or not a plain file: taken all the same
        finally:
            os.unlink(mine, dir_fd=d)
    finally:
        os.close(d)


def write_below(
    top: str, p: str, text: str, new: bool = False, private: bool = False, folder_mode: int = 0o777
) -> None:
    """Writes text to p below the folder top as open(p, "w") would (or "x" when new; private: 0600, as
    common.write_private), making its folders (with folder_mode) as os.makedirs would, reached as open_below does: only
    as a plain file with one name, truncated only once that's known, so a hard link is left as it was. Raises OSError."""
    d, name = _at(top, p, make=True, mode=folder_mode)
    try:
        # made only if it isn't there, else opened as it is (own.open_made): two writers of one new file both write
        fd = own.open_made(d, name, os.O_WRONLY | os.O_CREAT | (os.O_EXCL if new else 0), 0o600 if private else 0o666)
    finally:
        os.close(d)
    with _fdopen(fd, "w") as fh:
        own.one_file(fd)
        if private:
            os.fchmod(fd, 0o600)
        os.ftruncate(fd, 0)
        fh.write(text)


def write_private_below(top: str, p: str, text: str, folder_mode: int = 0o700) -> None:
    """write_below for a file only you can read (0600), in a folder made with folder_mode."""
    write_below(top, p, text, private=True, folder_mode=folder_mode)


def replace_below(
    top: str,
    p: str,
    text: str,
    mode: int = 0o666,
    encoding: str | None = None,
    like: os.stat_result | None = None,
    still: Callable[[], bool] = lambda: True,
) -> bool:
    """Replaces p below the folder top with text all at once: a new temp file beside it (O_EXCL, never through a link),
    renamed over p within its folder, so a link or hard link at p is replaced, never written through. Its folders are
    made as os.makedirs would. like: the file it replaces, whose permissions it keeps, whatever the umask. still: asked
    once the temp file is written, right before the rename; on a no nothing is replaced. Raises OSError, and the old
    file stays. -> whether p was replaced"""
    d, name = _at(top, p, make=True)
    try:
        tmp = f".{name}.{os.urandom(6).hex()}.tmp"  # its own temp (a dot file, which work_sig skips): writers never share one
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=d)
        try:
            with _fdopen(fd, "w", encoding=encoding) as fh:
                if like:
                    os.fchmod(fd, stat.S_IMODE(like.st_mode))
                fh.write(text)
            if not still():
                os.unlink(tmp, dir_fd=d)
                return False
            os.replace(tmp, name, src_dir_fd=d, dst_dir_fd=d)
            return True
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=d)
            except OSError:
                pass  # gone already: nothing is left behind either way
            raise
    finally:
        os.close(d)


def _set_aside(d: int, name: str) -> None:
    """Moves whatever is at name in the folder d out of the way, inside that folder (a dot name, which work_sig skips),
    so a file of Shabash's own can take its place: a folder can't be removed like a link can."""
    os.rename(name, f".{name.lstrip('.')}.bad-{os.urandom(4).hex()}", src_dir_fd=d, dst_dir_fd=d)


def exists_below(top: str, p: str) -> bool:
    """Whether anything is at p below the folder top, reached as open_below does: never through a linked folder on the
    way, and a link at p counts as there without its target being looked at."""
    try:
        d, name = _at(top, p)
    except OSError:
        return False  # not below top, or a folder on the way is missing or a link
    try:
        own.stat(name, dir_fd=d, follow_symlinks=False)  # the checklists folder's (by fd)
        return True
    except OSError:
        return False  # not there
    finally:
        os.close(d)


def is_file(p: str, top: str | None = None) -> bool:
    """Whether p is a plain file below the folder top (the checklists folder when None), reached as open_below does:
    never through a link at p or at a folder on the way (a link is no list, and its target is never looked at)."""
    try:
        d, name = _at(top or ROOT, p)
    except OSError:
        return False  # not below top, or a folder on the way is missing or a link
    try:
        return stat.S_ISREG(own.stat(name, dir_fd=d, follow_symlinks=False).st_mode)  # by the folder's fd
    except OSError:
        return False  # not there
    finally:
        os.close(d)


def in_folder(company: str, rel: object) -> str | None:
    """The list file an index entry names, when it stays inside the company's folder; None for one that leaves it
    ("../", an absolute path) or isn't a list. Links are refused when it's opened."""
    top = os.path.normpath(folder(company))
    p = os.path.normpath(os.path.join(top, str(rel)))
    return p if p.endswith(".md") and p.startswith(top + os.sep) else None


def _write(p: str, text: str, new: bool = False) -> None:
    """Saves a list's text at p, as open(p, "w") would (or "x" when new, and making its folders as os.makedirs would),
    but only as a plain file with one name inside the checklists folder: raises OSError otherwise."""
    if not p.endswith(".md"):
        raise PermissionError(f"not a checklist: {p}")
    write_below(ROOT, p, text, new)


# index.json path -> (its identity, _identity; what it parsed to; each list file's thread names): find() reads it for
# every row and step
_INDEXES: dict[str, tuple[tuple[int, ...], dict[str, str], dict[str, set[str]]]] = {}
_INDEXES_MAX = 64  # companies; the server runs for days


def _index_read(company: str) -> tuple[dict[str, str], dict[str, set[str]]]:
    """A company's index as kept ({name: file relative to its folder}, never to be changed), and for each list file the
    `thread:` names it's filed under; ({}, {}) when there's none or it doesn't parse. Read as read_below reads (again
    only when it changed), and worked out again only when it's a different file or changed (writers replace it with a
    new file, so a new inode)."""
    p = os.path.join(folder(company), "index.json")
    try:
        text, st = read_below(ROOT, p)
        key = _identity(st)  # of the text read, so the key and the contents always match
        hit = _INDEXES.get(p)
        if hit and hit[0] == key:
            return hit[1], hit[2]
        d = json.loads(text)
    except (OSError, ValueError):  # no index yet, or a broken one: find falls back to file names
        return {}, {}
    d = d if isinstance(d, dict) else {}
    threads: dict[str, set[str]] = {}
    for n, r in d.items():
        if isinstance(n, str) and n.startswith("thread:") and isinstance(r, str):
            threads.setdefault(r, set()).add(n)
    if len(_INDEXES) >= _INDEXES_MAX:
        _INDEXES.clear()
    _INDEXES[p] = (key, d, threads)
    return d, threads


def _index(company: str) -> dict[str, str]:
    """A company's index ({name: file relative to its folder}), a fresh dict the caller may change; {} when there's none
    or it doesn't parse (_index_read)."""
    return dict(_index_read(company)[0])


def _company_fd(company: str) -> int:
    """The company's folder, made if need be, opened as own.folder_fd does (never a link out of the checklists folder)."""
    return own.folder_fd(ROOT, [slug(company, 60)], make=True)


def _save_index(company: str, idx: dict[str, str]) -> None:
    p, text = os.path.join(folder(company), "index.json"), json.dumps(idx, indent=1, sort_keys=True)
    try:
        replace_below(ROOT, p, text, mode=0o600)  # 0600, as mkstemp's was
    except IsADirectoryError:  # a folder planted where the index goes: set aside, and the index written in its place
        d = _company_fd(company)
        try:
            _set_aside(d, "index.json")
        finally:
            os.close(d)
        replace_below(ROOT, p, text, mode=0o600)


class _locked:
    """One writer of a company's index at a time (the app's threads, the hooks' processes): read, change, save. With
    top, one writer of the company's file in that folder instead (oldthreads.steps_root: the move's record of steps)."""

    def __init__(self, company: str, top: str | None = None) -> None:
        self.company, self.top = company, top

    # Claude (or a sandboxed Codex) may put anything at .index.lock, or hold it: neither may stop the index being
    # written, which would cut lists off from their work or take the to-do note off every prompt. The index itself is
    # always replaced whole (replace_below), so a write made without the lock can at worst lose a name another writer
    # added at the same moment, which the next build or hook registers again.
    def __enter__(self) -> _locked:
        self.fd: int | None = None
        d = own.folder_fd(self.top, [slug(self.company, 60)], make=True) if self.top else _company_fd(self.company)
        try:
            try:
                # never truncated: a lock has no contents. Opened as it is, made only when it isn't there
                # (own.open_made): an open that may make it failed while another writer made it (26 Nov)
                self.fd = own.open_made(d, ".index.lock", os.O_RDWR | os.O_CREAT)
            except OSError:
                try:
                    self.fd = self._mended(d)
                except OSError:
                    # no lock to have: this write goes without it, as above, and errors.log says so, since every
                    # write to this company goes without until what stands at the lock's name is gone
                    base.log_failure("checklist._locked")
        finally:
            os.close(d)
        if self.fd is not None and not self._take(self.fd):
            os.close(self.fd)
            self.fd = None  # held past the wait: written without the lock, as above
        return self

    @staticmethod
    def _mended(d: int) -> int:
        """The company's lock, in the folder d, when it couldn't be opened: what stands at its name is put right, then
        the lock opened or made. A link or a pipe is removed (never followed or opened), a folder moved aside, and a
        plain file that can't be opened (its mode taken away) is given its mode back, the same file, so a writer that
        holds it still does. One writer mends at a time, by a lock on the folder itself, waited for only as long as
        the index's own (an agent holding the folder can't stop a write): the name is looked at, changed and opened
        with no other mender in between, so a lock one writer just made is never removed or moved by the next (26 Nov:
        without it, two held "the" lock in 72 of 300 rounds with a link planted and 299 of 300 with a folder). A
        writer that waited finds the lock the one before it made, and opens it. Raises OSError when there's no lock to
        have."""
        import levers

        if not base.lock_within(d, levers.INDEX_LOCK_WAIT_SECONDS):
            raise TimeoutError("the folder is held: the lock's name can't be mended now")
        try:
            try:
                return own.open_made(d, ".index.lock", os.O_RDWR | os.O_CREAT)  # mended by the writer before this one
            except OSError:
                mode = own.stat(".index.lock", dir_fd=d, follow_symlinks=False).st_mode
                if stat.S_ISREG(mode):
                    os.chmod(".index.lock", 0o600, dir_fd=d, follow_symlinks=False)
                elif stat.S_ISDIR(mode):
                    _set_aside(d, ".index.lock")
                else:
                    os.unlink(".index.lock", dir_fd=d)
            return own.open_made(d, ".index.lock", os.O_RDWR | os.O_CREAT)
        finally:
            fcntl.flock(d, fcntl.LOCK_UN)

    @staticmethod
    def _take(fd: int) -> bool:
        """The lock, waited for up to levers.INDEX_LOCK_WAIT_SECONDS; False when it's still held then."""
        import levers

        try:
            return base.lock_within(fd, levers.INDEX_LOCK_WAIT_SECONDS)
        except BaseException:
            os.close(fd)
            raise

    def __exit__(self, *a: object) -> None:
        if self.fd is None:
            return
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def replace_changed(p: str, made: Callable[[], Mapping[str, str | None]]) -> list[str]:
    """The list at p's files written as one set (threadfiles.write): each path made gives, all in the folder of p's
    company, replaced with its text (replace_below: whole, never through a link) when it doesn't hold that text
    already, and one whose text is None left as it is, while the company is this writer's (_locked). made is called
    once the company is this writer's, so what it reads is never older than what the writer before it wrote: of two
    writers at once, the last to write has read what the first did. Returns the paths replaced. A write that fails (a
    full disk) ends the set there: it's said in errors.log by the file's path, that file and those after it stay
    whole, as they were, and the paths replaced before it are still returned. Raises PermissionError, with nothing
    written, for a p outside the checklists folder, and whatever made raises."""
    wrote: list[str] = []
    names = names_below(ROOT, p)
    if not names:
        raise PermissionError("not in the checklists folder")
    with _locked(names[0]):
        for p, text in made().items():
            try:
                if text is not None and not _holds(p, text):
                    replace_below(ROOT, p, text)
                    wrote.append(p)
            except OSError:
                base.log_failure(f"checklist.replace_changed {p}")
                break
    return wrote


def held(company: str, top: str | None = None) -> _locked:
    """One writer of a company's lists at a time (_locked), for a writer of several of its files at once that isn't
    replace_changed: the move of an old thread into its log (oldthreads.move). With top, one writer of the company's
    file in that folder (oldthreads._save_entry)."""
    return _locked(company, top)


def read_text(p: str) -> ListFile | None:
    """The list at p as its file's text says, as an older build reads it, whether or not its thread is recorded: for
    the move of an old thread, which reads a list an agent edited after it was moved (oldthreads.recheck). None for
    no list there."""
    try:
        text, st = read_below(ROOT, p)
    except OSError:
        return None
    return _from_text(p, text, st)


def _holds(p: str, text: str) -> bool:
    """Whether the plain file at p holds text; False for another text, no file, or what can't be read as one."""
    try:
        return read_below(ROOT, p)[0] == text
    except OSError:  # replace_below puts the text there, in place of whatever stands at p
        return False


def lists_of(company: str) -> list[str]:
    """Every to-do list this company's index names, each once: their paths, inside the checklists folder only."""
    found = {in_folder(company, rel) for rel in _index(company).values()}
    return sorted(p for p in found if p)


SPEC, PLAN = ".spec.md", ".plan.md"
DOC_FILES = (SPEC, PLAN)  # a thread's doc, beside its list: its product spec, then its implementation plan
PR: str = ".pr.md"  # beside the list: a recorded thread's PR description, which Shabash writes (threadfiles.write_pr)
# beside the list: the agent's own notes for its task, free text it writes and reads itself. Never made, read or shown
# by Shabash (docs/THREAD-RECORD.md step 5): only looked for by name, to tell a chat that joins the thread where it is
NOTES = ".notes.md"
MOVED_WITH = (*DOC_FILES, PR, NOTES)  # the files beside a list that go where it goes (_move_doc)


def beside(p: str, suffix: str) -> str:
    """A file kept beside the list at p: its name without `.md`, then suffix (`.spec.md`, `.plan.md`)."""
    return (p[:-3] if p.endswith(".md") else p) + suffix


def notes_path(p: str) -> str:
    """Where the agent keeps its own notes for the list at p (NOTES)."""
    return beside(p, NOTES)


def doc_paths(p: str) -> list[str]:
    """The paths of the list at p's doc files (DOC_FILES), in order: found from the list's path, which the index finds
    by the thread's id; never read as lists."""
    return [beside(p, x) for x in DOC_FILES]


def doc_path(p: str) -> str:
    """Where a list's product spec lives: next to it, `<list>.spec.md` (Robin, 15 Oct; until 20 Oct it held each step's
    plan too)."""
    return doc_paths(p)[0]


def plan_path(p: str) -> str:
    """Where a list's implementation plan lives: next to its spec, `<list>.plan.md` (Robin, 20 Oct: "the
    implementation plan should have been created along with the product spec in the beginning")."""
    return doc_paths(p)[1]


# a doc's part: "## S3. The drawer shows each step's progress" in the spec, "## P2. One reader for the doc (S1, S3)" in
# the plan, and its boxes under it (### too: the first docs, 15 Oct)
DOC_PART = _Line(r"^#{2,3}\s+(S\d{1,2})\.\s*(.*)$")
# a plan part may carry a letter, P3b, for a part added beside P3 as the work went (four plans since 25 Oct)
PLAN_PART = _Line(r"^#{2,3}\s+(P\d{1,2}[a-z]?)\.\s*(.*)$")
# a plan part's spec ids: "(S1, S2)", or a range of them, "(S1–S5)" or "(S1, S3-S4)"
_DASH = "[–-]"  # a range's dash: an en dash or a hyphen
_SERVES_ID = rf"S\d{{1,2}}(?:{_DASH}S\d{{1,2}})?"
# found as the bracket that ends a title, then what's in it checked whole, so no two repeats share a run of spaces
SERVES = re.compile(r"\(([^()]*)\)\s*$")
SERVES_IDS = re.compile(rf"{_SERVES_ID}(?:\s*,\s*{_SERVES_ID})*")
SERVES_RANGE = re.compile(rf"S(\d{{1,2}})(?:{_DASH}S(\d{{1,2}}))?")
SERVES_TAIL = 200  # the ids end a part's title: searched for in its last this many characters only
DESIGN = re.compile(r"^#{1,2}\s+Design\b", re.I)  # the plan's design part: "## Design", "## Design (E4, E31)"
REVIEW_FOCUS = re.compile(r"^Review\s+Focus\b", re.I)  # a plan note's title: "Review Focus", "Review focus (E35)"
FENCE = re.compile(r"^\s*(```|~~~)")


def _doc_parts(text: str, part: _Line) -> tuple[list[str], list[DocPart], list[str] | None, list[DocPart]]:
    """A doc's text read by its parts (part: DOC_PART or PLAN_PART): (its lines before the first part, each part
    {"id", "title", "lines", "done", "total"} with its boxes counted, the lines of its `## Design` part or None without
    one, and its notes: each other `#` or `##` heading with the lines under it, in the part's shape with "id"
    "", like a plan's `## Revised 7 Nov`, kept so the drawer shows them; one with no lines is left out). A heading as
    high as a part's that isn't one, like `## Testing`, ends the part above it; lines in a fence are an example, never
    a part or a box."""
    before: list[str] = []
    parts: list[DocPart] = []
    design: list[str] | None = None
    into: list[str] | None = None  # the Design part's lines while it's the one being read
    fenced = started = False  # started: a part has begun, so the lines above the first one are all read
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = part.match(line)
        started = started or bool(m)
        if not started and line.strip():
            before.append(line.strip())
        if m:
            parts.append({"id": m.group(1), "title": m.group(2), "lines": [], "done": 0, "total": 0})
            into = None
        elif re.match(r"^#{1,2}\s", line):
            designed = design is None and bool(DESIGN.match(line))
            title = "" if designed else line.lstrip("#").strip()
            parts.append({"id": "", "title": title, "lines": [], "done": 0, "total": 0})
            into = None
            if designed:
                into = design = []
        elif into is not None and line.strip():
            into.append(line.strip())
        elif parts and line.strip():
            box = ITEM.match(line)
            parts[-1]["lines"].append(
                {"text": box.group(2), "done": box.group(1) in "xX"} if box else {"text": line.strip()}
            )
            if box:
                parts[-1]["total"] += 1
                parts[-1]["done"] += box.group(1) in "xX"
    notes = [x for x in parts if not x["id"] and x["title"] and x["lines"]]
    return before, [x for x in parts if x["id"]], design, notes


def _doc_reads(p: str) -> list[tuple[str, os.stat_result] | None]:
    """(text, stat) of the list at p's spec, then its plan (read_below), each None when it isn't there; each read up to
    levers.DOC_READ_MAX (its parts after that aren't shown)."""
    import levers

    out: list[tuple[str, os.stat_result] | None] = []
    for f in doc_paths(p):
        try:
            out.append(read_below(ROOT, f, limit=levers.DOC_READ_MAX, errors="replace"))
        except OSError:  # not written: a list from before 15 Oct, a spec from before 20 Oct, or one not written yet
            out.append(None)
    return out


def doc_texts(p: str) -> tuple[str | None, str | None]:
    """(the spec's text, the plan's text) of the list at p, each None when it isn't there (_doc_reads)."""
    spec, plan = _doc_reads(p)
    return (spec[0] if spec else None), (plan[0] if plan else None)


# what doc_open and with_doc_tests work out from a list's doc, by the list's path and its spec's and plan's identities
# as read (_identity; None: not written), so it's worked out again only when one of them changed (13 Nov: each build of
# the list parsed every doc up to four times a row, with the standards guide read for each, 1.8 s of 3.6)
_DOCS: dict[tuple[str, tuple[int, ...] | None, tuple[int, ...] | None], tuple[list[str] | None, list[TestLine]]] = {}
_DOCS_MAX = 20_000  # lists kept, as _READ: the server runs for days


def _doc_worked(p: str) -> tuple[list[str] | None, list[TestLine]] | None:
    """For the list at p's doc: (its boxes open, as doc_open answers them once the doc is written, None while it isn't:
    _open_boxes; its `Test:` lines, _doc_tests), kept by its files' identities (_DOCS); None with neither file. Never
    changed by a caller: each reader copies what it hands on."""
    spec, plan = _doc_reads(p)
    if spec is None and plan is None:
        return None
    key = (p, spec and _identity(spec[1]), plan and _identity(plan[1]))
    hit = _DOCS.get(key)
    if hit is None:
        texts = (spec[0] if spec else None, plan[0] if plan else None)
        hit = (_open_boxes(*texts), _doc_tests("\n".join(t for t in texts if t is not None)))
        if len(_DOCS) >= _DOCS_MAX:
            _DOCS.clear()  # bounded: what's asked next is worked out again
        _DOCS[key] = hit
    return hit


def read_doc(p: str) -> DocRead | None:
    """The product spec of the list at p, for the drawer: {"read": the rule ids its `Standards read:` line names (a
    doc from before 20 Oct has one), "parts": [{"id", "title", "lines", "done", "total"}]}, each part's boxes counted;
    None with no spec."""
    import standards

    text = doc_texts(p)[0]
    if text is None:
        return None
    return {"read": standards.doc_named(text, standards.guide_rules()), "parts": _doc_parts(text, DOC_PART)[1]}


def read_plan(p: str) -> PlanRead | None:
    """The implementation plan of the list at p, the one shape every reader of its boxes, its `Test:` lines and its
    standards reads: {"read": the rule ids its `Standards read:` line names, "opening": its lines above its first
    heading, "design": the lines of its `## Design` part (None when it has none), "picked" and "turned_down"
    (design_choice), "rules": {id: [name, text]} for each id in "read" (rules_said), "parts": [{"id": "P1", "title",
    "serves": ["S1", "S2"], "lines", "done", "total"}], "notes": its other parts, by heading (_doc_parts), shown in the
    drawer and never counted as the plan's work, "path": the file it was read from}; None with neither file. A part's
    `serves` is the spec ids its heading ends with, matched by id, never by words.

    A spec from before 20 Oct held its own plan, with no plan file beside it (holds_plan): it reads as its plan, each S
    part a plan part serving itself, its opening the lines above its first part with their headings left out (until
    20 Oct the drawer never showed them), and no design part: it was written before plans had one. A spec written
    since, with no plan file yet, has no plan: None."""
    import standards

    spec, plan = doc_texts(p)
    if plan is not None:
        parts = _doc_parts(plan, PLAN_PART)
        _serving(parts[1])
        top = next((k for k, x in enumerate(parts[0]) if x.startswith("#")), len(parts[0]))
        known = standards.guide_rules()
        read = standards.doc_named(plan, known)
        return {
            "read": read,
            "opening": [x for x in parts[0][:top] if not x.startswith(standards.DOC_READ)],
            "design": parts[2],
            **design_choice(parts[2]),
            "rules": rules_said(read, known),
            "parts": parts[1],
            "notes": parts[3],
            "risks": risks(parts[3]),
            "path": plan_path(p),
        }
    if spec is None or not holds_plan(spec):
        return None
    before, own, _, _ = _doc_parts(spec, DOC_PART)
    known = standards.guide_rules()
    read = standards.doc_named(spec, known)
    return {
        "read": read,
        "opening": [x for x in before if not x.startswith((standards.DOC_READ, "#"))],
        "design": None,
        "picked": [],
        "turned_down": [],
        "design_rest": [],
        "choices": [],
        "rules": rules_said(read, known),
        "parts": _self_served(own),
        "notes": [],
        "risks": [],
        "path": doc_path(p),
    }


def _serving(parts: list[DocPart]) -> None:
    """Each plan part (_doc_parts) with its `serves`: the spec ids its title ends with, cut from its title."""
    for x in parts:
        m = SERVES.search(x["title"], max(0, len(x["title"]) - SERVES_TAIL))  # at its end: only the tail looked at
        m = m if m and SERVES_IDS.fullmatch(m.group(1).strip()) else None
        x["title"] = x["title"][: m.start()].rstrip() if m else x["title"]
        x["serves"] = _served(m.group(1)) if m else []


def _served(ids: str) -> list[str]:
    """The spec ids a plan part's "(…)" names, in order: each single id, and each range's ids from its first to its
    last ("S3–S5": S3, S4, S5). A range that runs backwards names none, as a list nothing reads does."""
    out: list[str] = []
    for a, b in SERVES_RANGE.findall(ids):
        first, last = int(a), int(b or a)
        out += [f"S{n}" for n in range(first, last + 1)]
    return out


PICKED = re.compile(r"^[-*]?\s*Picked:\s*(\S.*)$")  # the plan's Design part: the way chosen, and why
TURNED_DOWN = re.compile(r"^[-*]?\s*Turned down:\s*(\S.*)$")  # and the ways weighed and not chosen
COST = re.compile(r"^[-*]?\s*Cost:\s*(\S.*)$")  # what each loop, lookup or call it adds costs (Robin, 20 Nov)
REUSES = re.compile(r"^[-*]?\s*Reuses:\s*(\S.*)$")  # the helpers and parts it builds on, by name


WHY_NOT = " — "  # a Turned down line's way, then why not (standards.doc_ask)


def has_focus(plan: PlanRead) -> bool:
    """Whether the plan has a `## Review Focus` part with a line under it (Robin, 22 Nov, from Superpowers' writing-plans:
    the failures most likely to bite a person that no test covers yet, each given a test). It's one of the plan's notes,
    read by its heading as `## Design` is; a heading with nothing under it is left out of the notes, so it isn't one."""
    return any(REVIEW_FOCUS.match(n["title"]) for n in plan["notes"])


def design_choice(design: list[str] | None) -> DesignChoice:
    """{"picked": the words of the Design part's `Picked:` lines, "turned_down": [{"way", "why"}] for each `Turned
    down:` line, split at its first ` — ` (Robin, 5 Nov: each option on its own line with its reason; a line from
    before, with no dash, is all its way, its why ""), each [] when it has none; "design_rest": its other lines, for
    the drawer's fold, so the page never reads the format itself; "choices": the same lines as the Work tab's
    Decisions shows them, each in the way's own words (choices)."""
    lines = [x.strip() for x in design or []]
    downs = [m.group(1).strip().partition(WHY_NOT) for x in lines if (m := TURNED_DOWN.match(x))]
    picked = [m.group(1).strip() for x in lines if (m := PICKED.match(x))]
    turned: list[TurnedDown] = [{"way": way.strip(), "why": why.strip()} for way, _, why in downs]
    return {
        "picked": picked,
        "turned_down": turned,
        "design_rest": [x for x in lines if not (PICKED.match(x) or TURNED_DOWN.match(x))],
        "choices": choices(picked, turned, ways(lines)),
    }


# the ways a Design part weighed, each under its label: on its `Ways weighed:` line ("Weighed:", "Ways weighed for
# Save:"), split at `;`, or one a line under it. A label is a letter or a number: `(a)`, `A.`, `A)`, `A,`, `A:`,
# `1.`, or a capital alone before its words
WAYS = re.compile(r"^[-*]?\s*(?:Ways weighed|Weighed)\b[^:]{0,40}:(.*)$")
_WAY = re.compile(r"^(?:[-*]\s+)?(?:\(([A-Za-z]|\d{1,2})\)|([A-Za-z]|\d{1,2})[.):,]|([A-Z])(?=\s))\s*(\S.*)$")
# a Picked or Turned down line that names its way by that label: `(a)`, `1`, `A`, `way 1`; a capital or a number
# alone is a label only before a mark or the line's end ("A, because"), never before a word ("A list of rows")
_NAMED = re.compile(
    r"^(?:[Ww]ay\s+|[Oo]ption\s+)?(?:\(([A-Za-z]|\d{1,2})\)|([A-Z]|\d{1,2})(?=\s*(?:[,.:;—–]|$)|\s+[-(]))"
)
# the same before a word ("B alone", "2 for now"), a label only where the ways weighed have it; never A or I, a word
_NAMED_WEIGHED = re.compile(r"^([B-HJ-Z]|\d{1,2})(?=\s)")
# another way named by its label inside a line's words: "(a) and (b) together", "(a) would agree with the readers"
_NAMES_ANOTHER = re.compile(r"(?:^|\s)\((?:[A-Za-z]|\d{1,2})\)")
_AFTER_LABEL = re.compile(r"^[\s,.:;—–-]+")
_BECAUSE = re.compile(r"^because\b[\s,:]*", re.I)
# a Picked line's form (the guide's docs page): `Picked: <choice>, because <why>`, split at its first ", because "
WHY_PICKED = ", because "
# a Turned down line's why that goes on to the next way: "…; (c) — a second reason"
_NEXT_WAY = re.compile(r";\s+(\((?:[A-Za-z]|\d{1,2})\)|[A-Z]|\d{1,2})\s+[—–]\s+")


def ways(lines: list[str]) -> dict[str, str]:
    """{label, in small letters: the way's words} for the ways a Design part weighed: those of its `Ways weighed:`
    line (WAYS), else, in a plan with no such line, its first lines lettered A, B and on, one a line. Read only where
    the labels run in order from the first (a, b, c or 1, 2, 3) and there are two or more: {} for ways with no
    labels, which a Picked line can only name in words."""
    found = next(((k, m.group(1).strip()) for k, x in enumerate(lines) if (m := WAYS.match(x))), None)
    if found is None:
        first = next(
            (k for k, x in enumerate(lines) if (m := _WAY.match(x)) and (m.group(1) or m.group(2)) in ("A", "a")), 0
        )
        same, under = "", lines[first:]
    else:
        same, under = found[1], lines[found[0] + 1 :]
    stop = next((k for k, x in enumerate(under) if not x or PICKED.match(x) or TURNED_DOWN.match(x)), len(under))
    out: dict[str, str] = {}
    last = ""
    for seg in [x.strip() for x in same.split(";")] if same else under[:stop]:
        m = _WAY.match(seg)
        label = (m.group(1) or m.group(2) or m.group(3)).lower() if m else ""
        if m and label in (chr(ord("a") + len(out)), str(len(out) + 1)):
            last = label
            out[label] = m.group(4).strip()
        elif last and seg:
            out[last] += ("; " if same else " ") + seg  # a way that holds a `;`, or runs on to a second line
    return {k: v.rstrip(".") for k, v in out.items()} if len(out) > 1 else {}


def _named(said: str, weighed: dict[str, str]) -> tuple[str, str] | None:
    """(the label a Picked or Turned down line names its way by, in small letters; the line's words after it), or
    None for a line that says its way in words."""
    m = _NAMED.match(said)
    if not m:
        m = _NAMED_WEIGHED.match(said)
        m = m if m and m.group(1).lower() in weighed else None
    return (next(g for g in m.groups() if g).lower(), _AFTER_LABEL.sub("", said[m.end() :])) if m else None


def choices(picked: list[str], turned: list[TurnedDown], weighed: dict[str, str]) -> list[Choice]:
    """A Design part's Picked and Turned down lines for the Work tab's Decisions, each {"picked", "way", "why"}, the
    picked first (Robin, 27 Nov: "1, because …" and "2 · Turned down" said nothing with the numbered ways not on
    screen; 429 of 1,106 Picked lines and 505 of 1,390 Turned down lines on Robin's Mac name their way by a label).
    A line that names its way in words is as written. One that names it by a label (_named) says the way's own words
    from `Ways weighed:` (ways), with the line's own words as its why; with no words for the label there, its own
    words after the label, unless they only give a reason ("because …") or name another way by its label; and with
    neither, it isn't a row: the plan's file has it. A Picked line in its own words is split at its form's first
    ", because " (WHY_PICKED) into the choice and its why, so every row reads the same; with none, it stays whole. A why that names another way by its label isn't said. A Turned
    down line whose why goes on to another way (_NEXT_WAY) is one row for each."""
    out: list[Choice] = []

    def own(words: str) -> str:
        return "" if _NAMES_ANOTHER.search(words) else words

    def said(words: str) -> Choice:
        way, _, why = words.partition(WHY_PICKED)
        return {"picked": True, "way": way.strip(), "why": why.strip()}

    for x in picked:
        named = _named(x, weighed)
        if not named:
            out.append(said(x))
        elif named[0] in weighed:
            out.append({"picked": True, "way": weighed[named[0]], "why": own(_BECAUSE.sub("", named[1]))})
        elif own(named[1]) and not _BECAUSE.match(named[1]):
            out.append(said(named[1]))
    for t in turned:
        first, *more = _NEXT_WAY.split(t["why"])
        for way, why in [(t["way"], first), *zip(more[::2], more[1::2])]:
            named = _named(way, weighed)
            words = way if not named else weighed.get(named[0]) or own(named[1])
            if words:
                out.append({"picked": False, "way": words, "why": own(why.strip())})
    return out


RISK_NONE = re.compile(r"^none\b", re.I)  # a Review Focus part with none says so in one line (standards.FOCUS_LINES)
# the plan's own mark for the test that covers a risk, on the risk's line: "Test:", "Test passed:", "Test failed:"
RISK_TEST = re.compile(r"\bTest(?: passed| failed)?:[ \t]*")
# a risk's test that only points into the plan ("in P1", "P2's test"), and one named by a code name (a test module, a
# file, a flag, code in backticks): notes for the agent, which stay in the plan's file (Robin, 27 Nov)
RISK_IN_PART = re.compile(r"^(?:in\s+)?P\d{1,2}\b", re.I)
RISK_CODE = re.compile(r"`|\w_\w|\w\.(?:py|mjs|js|ts|md|json|sh)\b|(?:^|\s)--\w")
# what a person expects, ending on a pointer to the plan part that tests it: "…stay signed in. Test in P1."
RISK_TESTED_IN = re.compile(r"\bTest in P\d{1,2}\b[^.]*\.?$")


# a risk as Shabash writes one from a thread's record (threadfiles): `- Risk: <its words>`, and on the line under it,
# when a check covers it, `Check: <the check's words>`. Its words are the whole of the line after the label, never
# split, so they can hold a colon or `Test:`; no plan written by hand has either line (0 of 191 on Robin's Mac)
RISK_OWN = re.compile(r"^Risk:\s+(\S.*)$")
RISK_CHECK = re.compile(r"^Check:\s+(\S.*)$")


def risks(notes: list[DocPart]) -> list[Risk]:
    """A plan's Review Focus part (has_focus), line by line, for the Work tab's Risks (Robin, 26 Nov): each
    {"text": the input or failure it names, "expects": what a person expects then, "covered": the check that covers
    it}. A line that names its test is split at the plan's own `Test:` mark (RISK_TEST), the test without who ran it
    (_by), and it's the risk's "covered" only when it's said in words a person could try: not a pointer to a plan
    part (RISK_IN_PART) or a code name (RISK_CODE), which 91 of the 165 on Robin's Mac are (27 Nov). Any other line
    is split at its first `: ` (standards.FOCUS_LINES: each names the case, then what a person would expect), its
    pointer to the part that tests it left off (RISK_TESTED_IN); a line with neither is all its text. The line that
    says there are none, and a line that is only a `Test:`, are no risk. A line Shabash wrote from a record
    (RISK_OWN) is all its text, without its label, and its "covered" is the `Check:` line right under it
    (RISK_CHECK), "" with none."""
    out: list[Risk] = []
    for n in notes:
        if not REVIEW_FOCUS.match(n["title"]):
            continue
        own_above = False  # the line above is one of Shabash's own risks: a `Check:` line here is its test
        for x in n["lines"]:
            said = re.sub(r"^[-*]\s+", "", x["text"]).strip()
            written, covers = RISK_OWN.match(said), RISK_CHECK.match(said) if own_above else None
            own_above = bool(written)
            if written:
                out.append({"text": written.group(1).strip(), "expects": "", "covered": ""})
                continue
            if covers:
                out[-1]["covered"] = covers.group(1).strip()
                continue
            mark = RISK_TEST.search(said)
            if not said or RISK_NONE.match(said) or (mark and not mark.start()):
                continue
            text, expects, covered = said, "", ""
            if mark:
                text, covered = said[: mark.start()], _by(said[mark.end() :])[0].strip()
                if RISK_IN_PART.match(covered) or RISK_CODE.search(covered):
                    covered = ""
            else:
                text, _, expects = said.partition(": ")
                expects = RISK_TESTED_IN.sub("", expects.strip()).strip()
            out.append({"text": text.strip().rstrip(":").rstrip(), "expects": expects, "covered": covered})
    return out


def rules_said(read: list[str], known: dict[str, tuple[str, str]]) -> dict[str, list[str]]:
    """Each rule a doc's `Standards read:` line names (read, its ids in known): {id: [its name, its whole text]}, from
    the guide Claude is given (known, standards.guide_rules), so the drawer opens a rule's text in place (Robin, 4 Nov)."""
    return {k: list(known[k]) for k in read}


def holds_plan(spec: str) -> bool:
    """A spec holds its own plan: it has boxes (outside a fenced example). Every spec before 20 Oct had its plan's
    boxes in it (69 of 69 on Robin's Mac, 2 of them outside an S part); a spec since has none, its boxes being the
    plan file's. The one test of which shape a spec is: doc_written, read_plan and so the drawer and the hooks."""
    fenced = False
    for line in spec.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and ITEM.match(line):
            return True
    return False


def doc_written(p: str) -> bool:
    """The thread's doc is written (_written)."""
    return _written(*doc_texts(p))


def _written(spec: str | None, plan: str | None) -> bool:
    """A doc with these texts (None: not written) is written: its plan, or a spec from before 20 Oct, which holds its
    own plan (holds_plan). A plan needs no spec beside it: since 3 Dec the to-do list is the spec (standards.doc_ask)."""
    return plan is not None or (spec is not None and holds_plan(spec))


def _self_served(own: list[DocPart]) -> list[DocPart]:
    """A spec that holds its own plan: its steps as the plan's parts, each serving itself."""
    return [{**x, "serves": [x["id"]]} for x in own]


def doc_ask(p: str) -> str:
    """The ask for the plan of the list at p (standards.doc_ask), with its path, the list's and the guide's as Claude
    is shown them."""
    import standards

    return standards.doc_ask(
        standards.shown(plan_path(p)),
        standards.shown(p),
        standards.shown(standards.guide(ROOT)),
    )


def doc_files(p: str) -> list[tuple[str, str]]:
    """(path, text) of the list's spec and plan, those written, with design checks on in the person's
    Settings; [] with them off."""
    import flags

    if not flags.person_on("design_checks"):
        return []
    return [(f, t) for f, t in zip(doc_paths(p), doc_texts(p)) if t is not None]


STEP_ID = re.compile(r"\((S\d{1,2})\)$")  # a list step's spec id at its end, `(S3)` (read_doc)


def step_said(text: str) -> str:
    """A list step's words as the page shows them: its spec id, how it's matched, left off (Robin, 2 Nov). Only the
    line's tail is looked at, after its trailing spaces: a pattern starting with a run of spaces retries at each one."""
    t = text.rstrip()
    m = STEP_ID.search(t, max(0, len(t) - 6))
    return t[: m.start()].rstrip() if m else text


def with_doc_tests(p: str, tests: list[TestLine]) -> list[TestLine]:
    """The list's `Test:` lines, then its thread doc's (Robin, 16 Oct: "the testing plan needs to be part of the
    implementation plan"): its spec's and its plan's, under each part and in a `## Testing` part, read as the list's
    are. A check on both, by its words, is the list's. With design checks off the doc's are hidden, as doc_files."""
    import flags

    return and_doc_tests(p, tests) if flags.person_on("design_checks") else tests + []


def and_doc_tests(p: str, tests: list[TestLine]) -> list[TestLine]:
    """with_doc_tests whatever the design checks switch says: the list's `Test:` lines, then its doc's not on it."""
    if p.endswith(DOC_FILES):  # the doc itself is never a list with a doc
        return tests
    worked = _doc_worked(p)
    have = {_plain(t["text"]) for t in tests}
    return tests + [t.copy() for t in (worked[1] if worked else []) if _plain(t["text"]) not in have]


def _doc_tests(text: str) -> list[TestLine]:
    """The doc's `Test:` lines (tests_in), each written under a spec step or a plan part with "part": that part's id
    (S1, P2), so the drawer shows a step's checks with it by id (Robin, 2 Nov: one list of steps); one under no part,
    like the `## Testing` part's, has none. A heading as high as a part's ends the part above it, as _doc_parts reads."""
    out: list[TestLine] = []
    part, chunk = "", list[str]()
    for line in [*text.splitlines(), "# end"]:
        m = DOC_PART.match(line) or PLAN_PART.match(line)
        if m or re.match(r"^#{1,2}\s", line):
            out += [{**t, "part": part} if part else t for t in tests_in("\n".join(chunk))]
            part, chunk = (m.group(1) if m else ""), []
        chunk.append(line)
    return out


def listed(p: object) -> str | None:
    """The real path of the to-do list at p when its company's index names it, else None: a thread's doc next to its
    list, the standards guide or any other .md in the folder is never read as a list. A hook that sees a file written
    asks this, never whether it ends in .md under the folder (15 Oct: a thread's doc was warned it "has 10 steps")."""
    if not isinstance(p, str) or not p.endswith(".md"):
        return None
    real, root = os.path.realpath(p), os.path.realpath(ROOT) + os.sep
    if not real.startswith(root) or os.sep not in real[len(root) :]:
        return None
    company = real[len(root) :].split(os.sep, 1)[0]
    return real if real in {os.path.realpath(x) for x in lists_of(company)} else None


def names(
    branch: str | None = None,
    sessions: Iterable[str] = (),
    ticket: str | None = None,
    thread: str | None = None,
    key: str | None = None,
) -> list[str]:
    """Every name a thread goes by, most specific first."""
    out = [
        f"ticket:{ticket}" if ticket else None,
        f"branch:{branch}" if branch else None,
        f"thread:{thread}" if thread else None,
    ]
    out += [f"session:{s}" for s in reversed(list(sessions or []))]
    if key:
        out.append(f"key:{key}")
    return [x for x in out if x]


def register(company: str, file: str, **ids: Unpack[ListNames]) -> None:
    """Point all of this work's names at its file (relative to the company's folder). A chat's own branch is never
    one of a thread's names (is_chat_branch): 28 Oct, a prompt on the chat's branch filed the chat's thread under it,
    and the chat's branch then couldn't open its PR into main. A list put away in done/ takes no new name: its names
    are the ones it had when it merged (archive moves them), so a merged thread never takes on a new chat, branch or
    key (29 Oct: a prompt in a folder still on a merged thread's branch filed 48 new chats under its list)."""
    rel = os.path.relpath(file, folder(company))
    if rel.startswith("done" + os.sep):
        return
    if is_chat_branch(company, ids.get("branch")):
        ids = {**ids, "branch": None}
    with _locked(company):
        idx = _index(company)
        changed = False
        for n in names(**ids):
            if idx.get(n) != rel:
                idx[n] = rel
                changed = True
        if changed:
            _save_index(company, idx)


def thread_finished(thread: str) -> bool:
    """Whether a thread's work is done: every step of its list ticked and its doc finished. gitwho.folder_state asks
    this to tell whether a folder's branch still belongs to someone, and takes it as a callable because reading lists
    here would be a cycle (checklist reads the repo's rules, which read gitwho)."""
    return ready(by_id(thread))


def unfinished(company: str, thread: str) -> bool:
    """Whether a thread has a list, not put away, and its work isn't finished (ready: every work step and doc box
    ticked, no step dropped without the person's say), the rule the page and gitwho use. Its list by the company's index, else by its
    ID (by_id); each read as it is now, its text kept by read_below until the file changes. False with no list."""
    rel = _index_read(company)[0].get(f"thread:{thread}")
    p = in_folder(company, rel) if rel else None
    c = (read_file(p) if p else None) or by_id(thread)  # an entry whose file is gone: found by its ID, as elsewhere
    return c is not None and not c.get("archived") and not ready(c)


def by_id(thread: str) -> ListFile | None:
    """A thread's list found by its id alone ("<company slug>/<random hex>", threadid), in any company's folder: the
    folder the id names first, then the rest. None when no index holds it."""
    first = thread.split("/", 1)[0]
    try:
        rest = sorted(d for d in own.listdir(ROOT) if d != first and not d.startswith(("_", ".")))
    except OSError:  # no lists yet
        rest = []
    for company in [first, *rest]:
        rel = _index(company).get(f"thread:{thread}")
        p = in_folder(company, rel) if rel else None
        c = read_file(p) if p and is_file(p) else None
        if c:
            return c
    return None


def find(
    company: str,
    branch: str | None = None,
    sessions: Iterable[str] = (),
    ticket: str | None = None,
    thread: str | None = None,
    key: str | None = None,
    chat: bool = False,
) -> ListFile | None:
    """This work's checklist, found by any of its names, its thread's ID first, or None. chat: the list of the chat
    asking (sessions), on its task's thread when it has one: a list another thread holds, or one put away in done/, is
    the chat's only by its thread or the chat's own session (named before it was put away: register), never by the
    branch the chat is on, a ticket or a key. 29 Oct: a chat in a folder still on a merged thread's branch read that
    thread's list as its own, was told its new task was all ticked and its work merged, and was filed under it."""
    idx, filed = _index_read(company)
    # a list another task owns isn't this one's because a session did both: once a workstream's sessions are split
    # into tasks, each task starts its own list rather than every task in the workstream showing the old one
    own = f"thread:{thread}"
    # the thread's own ID first, the most exact name work has: a ticket or a branch can cover more than one thread, and
    # a branch's link can point at another thread's list (29 Oct: the landing branch, linked to the notes thread, gave
    # the #311 row, whose PR names the landing thread, the notes thread's list)
    order = names(branch, sessions, ticket, thread, key)
    order = [own, *[n for n in order if n != own]] if thread else order
    for n in order:
        rel = idx.get(n)
        mine = n.startswith(("thread:", "session:"))  # the thread's own name, or the chat's
        if rel and thread and (n.startswith("session:") or (chat and not mine)) and filed.get(rel, set()) - {own}:
            continue
        # a ticket's merged list isn't a new branch's: the ticket carrying on in new work starts a new list
        if (
            rel
            and branch
            and not n.startswith("branch:")
            and rel.startswith("done" + os.sep)
            and idx.get(f"branch:{branch}") != rel
        ):
            continue
        p = in_folder(company, rel) if rel else None
        c = read_file(p) if p and is_file(p) else None
        if not c and rel and p and not is_file(p):
            c = _moved_to_done(company, rel)
        if c and chat and c["archived"] and not mine:
            continue
        if c:
            return c  # one that can't be read as a list: the next name
    # files from before the index: named after the work's key, its branch, its thread or a session
    for k in [key, branch, thread and f"thread:{thread}"] + [f"session:{s}" for s in reversed(list(sessions or []))]:
        c = read_file(path(company, k)) if k and is_file(path(company, k)) else None
        if c:
            return c
    return None


def _moved_to_done(company: str, was: str) -> ListFile | None:
    """A list the index names that's gone from where it was, put in done/ under the same file name by something other
    than archive (16 Oct: a chat moved a finished thread's list there with mv): that list, its index entries pointed at
    it. Without this the work read as having no list, and the draft Shabash wrote for it took the thread's name, so
    the thread showed another thread's list (25 Oct). The file name is the thread's own (path), never a guess."""
    if was.startswith("done" + os.sep):
        return None
    now = os.path.join("done", os.path.basename(was))
    p = in_folder(company, now)
    c = read_file(p) if p and is_file(p) else None
    if not c:
        return None
    try:
        with _locked(company):
            idx = _index(company)
            moved = {k: now for k, v in idx.items() if v == was}
            if moved:
                idx.update(moved)
                _save_index(company, idx)
    except OSError:
        pass  # the index can't be written: found here again the same way next time
    return c


def unregister_branch(company: str, branch: str, file: str) -> bool:
    """Take this branch's link to this list (relative to the company's folder) out of the index, and only that one: a
    link made because a chat was on the branch, once the branch's commits show it's another thread's work. True when it
    was there."""
    with _locked(company):
        idx = _index(company)
        rel = os.path.relpath(file, folder(company))
        if idx.get(f"branch:{branch}") != rel:
            return False
        del idx[f"branch:{branch}"]
        _save_index(company, idx)
    return True


def _one_thread(threads: dict[str, set[str]], f: str | None, among: Container[object] | None) -> str | None:
    """The thread whose own list is f: the one thread key the index has for it (threads: each file's `thread:` names,
    _index_read), or, when several share it (a list adopted, two IDs whose names were cut to one file name), the one of
    them in among (the project's threads) when exactly one is. None when none, or it can't be told: never the first of
    several by how their IDs sort. One lookup (13 Nov: a pass over the whole index for each, 3.5 million name checks,
    1.1 s a build)."""
    tids = sorted(k[len("thread:") :] for k in threads.get(f, ())) if f and isinstance(f, str) else []
    if len(tids) > 1 and among is not None:
        tids = [t for t in tids if t in among]
    return tids[0] if len(tids) == 1 else None


def keep_branch(company: str, root: str | None, tid: str, path_: str, short: str) -> tuple[str, bool]:
    """The branch a thread works on, by its ID: the one the index links to its list (path_) already, when there's one,
    else a new name kept for it now (linked in the index), free here, among the branches fetched from origin and the
    names other threads hold (free_branch). -> (the name, whether it was kept just now). The prompt hook's start of a
    thread (chat_branch.thread_branch) and a job started in the cloud (srv_job) both keep it here. A thread linked
    to several branches (data from before Robin's 29 Oct rule) gets none: ("", False), never a guess among them and
    never one more."""
    held = branches_of_thread(company, tid)
    if held:
        return (held[0], False) if len(held) == 1 else ("", False)
    name = free_branch(root, company, short)
    register(company, path_, branch=name)
    return name, True


def branches_of_thread(company: str, tid: str | None) -> list[str]:
    """The branches the index links to a thread, by its ID (an old ID resolved to the new one, threadid.resolve), in
    name order: one at most for a thread started since Robin's 29 Oct rule (every thread gets a new branch of its own),
    possibly more in data from before. Empty for no thread."""
    import threadid

    return sorted(b for b, t in threads_of_branches(company).items() if tid and threadid.resolve(t) == tid)


def free_branch(root: str | None, company: str, short: str, prefix: str = "") -> str:
    """A branch name from a task's short name ("Old threads keep IDs" -> old-threads-keep-ids), with -2, -3 … past the
    names already taken: a branch here or fetched from origin, or one another thread or chat holds. A name pushed to
    GitHub since the last fetch isn't seen: that push is refused by git. prefix: what the name
    will be given after it ("session/" for a chat's branch), checked with it."""
    import flags, levers, reads

    base = slug(short.lower(), levers.BRANCH_NAME_MAX).strip("-.") or "work"
    taken = set(threads_of_branches(company)) | chat_branches(company)
    if root:
        refs = ["for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"]
        argv = [flags.program("git"), "-C", root, *refs]
        r = reads.run_process(argv, "git", capture_output=True, text=True, timeout=3)
        for ref in r.stdout.split():
            taken.add(ref.split("/", 3)[3] if ref.startswith("refs/remotes/") else ref[len("refs/heads/") :])
    n = 1
    while prefix + (base if n == 1 else f"{base}-{n}") in taken:
        n += 1
    return base if n == 1 else f"{base}-{n}"


# ---------- a chat's own branch for coordinated feature work; independent tasks route to the default branch ----------
SESSIONS = "sessions.json"  # in each company's folder: {chat id: {"branch": its branch, "threads": [ids, as started]}}
# a chat's record once its own branch merged into the default branch: the merged PR's number (note_merged). Its
# threads then have no chat branch, so their PRs go into the default branch (Robin, 10 Nov: a thread carried on after
# its chat's branch merged was held to that branch)
MERGED: Final = "merged"


def _is_chat_branch(v: object) -> TypeGuard[ChatBranch]:
    """An entry of sessions.json that names a chat's own branch (Shabash writes the file: start_chat_branch)."""
    return isinstance(v, dict) and isinstance(v.get("branch"), str)


def chats(company: str) -> dict[str, ChatBranch]:
    """The company's chats that have a branch of their own (SESSIONS), a fresh dict; {} when there's none or the file
    doesn't parse."""
    try:
        text, _ = read_below(ROOT, os.path.join(folder(company), SESSIONS))
        d = json.loads(text)
    except (OSError, ValueError):  # no chat has a branch yet, or a broken file: none has one
        return {}
    return {k: v for k, v in d.items() if _is_chat_branch(v)} if isinstance(d, dict) else {}


def chat_of_thread(company: str, tid: str | None) -> tuple[str, ChatBranch] | None:
    """(the chat, its record) whose branch a thread's PR goes into, by the thread's ID; None for a thread no chat
    started on a branch of its own (one from before chats had branches, or the person does git), or whose branch has
    merged (MERGED)."""
    return next(((sid, r) for sid, r in chats(company).items() if _holds_thread(r, tid)), None)


def _holds_thread(r: ChatBranch, tid: str | None) -> bool:
    """Whether this chat's branch is where the thread's PR goes: the chat started the thread, and its branch hasn't
    merged (MERGED). chat_of_thread asks it of every chat; chat_branch's index asks it of a chat whose threads aren't a
    list, and holds the same two parts itself for one whose are (a list's text IDs, merged chats left out)."""
    return bool(tid) and tid in (r.get("threads") or []) and MERGED not in r


# each company's sessions.json as chat_branch reads it: the file's identity then (_identity), {thread id: (its chat's
# place in the file, the chat's branch)} for the first chat in the file's order holding it (_holds_thread), and, in
# order, the chats whose threads aren't a list, which _holds_thread is asked of one by one
_CHAT_BRANCHES: dict[str, tuple[tuple[int, ...], dict[str, tuple[int, str]], list[tuple[int, ChatBranch]]]] = {}


def chat_branch(company: str, tid: str | None) -> str | None:
    """The branch of the chat a thread belongs to (chat_of_thread), or None. The file is parsed again only when it
    changed (read_below's identity), then each thread is one dict read: O(1) a row rather than parsing the file and
    passing over every chat (20 Nov: 1,735 rows, the file parsed 1,578 times, 0.36 s of each build of All work)."""
    if not tid:
        return None
    p = os.path.join(folder(company), SESSIONS)
    try:
        text, st = read_below(ROOT, p)
    except OSError:  # no chat has a branch yet: none has one, as chats says
        return None
    key = _identity(st)
    hit = _CHAT_BRANCHES.get(p)
    if hit is None or hit[0] != key:
        try:
            d = json.loads(text)
        except ValueError:  # a broken file: no chat has one, as chats says
            d = {}
        by_thread: dict[str, tuple[int, str]] = {}
        odd: list[tuple[int, ChatBranch]] = []
        for i, r in enumerate(d.values() if isinstance(d, dict) else ()):
            if not _is_chat_branch(r) or MERGED in r:
                continue  # never a thread's chat (_holds_thread)
            ts = r.get("threads") or []
            if isinstance(ts, list):
                for t in ts:
                    if isinstance(t, str):  # only text can be a thread's ID (tid)
                        by_thread.setdefault(t, (i, r["branch"]))
            else:
                odd.append((i, r))  # threads written some other way: asked as chat_of_thread asks it
        if len(_CHAT_BRANCHES) >= _INDEXES_MAX:
            _CHAT_BRANCHES.clear()
        hit = _CHAT_BRANCHES[p] = (key, by_thread, odd)
    first = hit[1].get(tid)
    for i, chat in hit[2]:  # none in a file Shabash wrote: each chat's threads are a list
        if (first is None or i < first[0]) and _holds_thread(chat, tid):
            return chat["branch"]
    return first[1] if first else None


def pr_base(company: str, branch: str | None) -> str | None:
    """The chat's branch a row's branch goes into, by the thread the index links to it (thread_of_branch, then
    chat_branch), or None when its PR goes into the default branch: the chat's own branch, a branch no thread holds, a
    thread no chat started on a branch, or a chat whose branch merged. What a row's branch keeps up with (13 Nov: #901,
    kept up with main while its chat's branch was behind it, counted main's changes as its own)."""
    return chat_branch(company, thread_of_branch(company, branch))


def _save_chats(company: str, d: dict[str, ChatBranch]) -> None:
    """The company's chats with a branch of their own, written whole (under _locked, by the caller)."""
    replace_below(ROOT, os.path.join(folder(company), SESSIONS), json.dumps(d, indent=1, sort_keys=True), mode=0o600)


def chat_home(company: str, sid: str, threads: list[str]) -> str | None:
    """The chat whose record this chat's work is filed under: its own, when it has one, else the one that started the
    first of the threads it has worked on (threads: its own, in the order it took them up; Robin, 26 Oct: a Continue
    chat joins its thread's session). None when neither has a branch. Its work goes into that chat's branch unless the
    branch has merged (MERGED): then into the default branch, as keep_chat_branch and chat_of_thread say."""
    d = chats(company)
    if sid in d:
        return sid
    return next((c for t in threads for c, r in d.items() if t in (r.get("threads") or [])), None)


def note_chat(company: str, sid: str, asked: dict[str, str]) -> None:
    """Facts kept with a chat's record (asked: for each chat in it, the person's message, the ask file's state and the
    chat's threads the ask check was last asked about)."""
    with _locked(company):
        d = chats(company)
        if sid in d:
            d[sid]["asked"] = asked
            _save_chats(company, d)


def chat_asks_path(company: str, sid: str) -> str:
    """A chat's ask check (design_checks.asks_at_stop): one line per thing the person asked, and what did it."""
    return os.path.join(
        folder(company), f"chat-{re.sub(r'[^A-Za-z0-9-]', '', sid)[:80]}.asks.md"
    )  # its ID, as marks/ names it


def chat_said_path(company: str, sid: str) -> str:
    """What the person typed in a chat, kept beside its ask file when the ask check is sent (design_checks._keep_typed)."""
    return chat_asks_path(company, sid)[: -len(".asks.md")] + ".said.md"


def chat_asks(company: str, sid: str) -> ChatAsks | None:
    """{at: when it was written (epoch seconds), asks: [(the ask, what did it)]} from a chat's ask file, or None when
    there's none."""
    try:
        text, st = read_below(ROOT, chat_asks_path(company, sid))
    except OSError:  # never checked
        return None
    asks = [x for x in map(_ask_line, text.splitlines()) if x]
    return {"at": st.st_mtime, "asks": asks}


def asks_said(company: str, sid: str) -> list[dict[str, str]]:
    """Each thing the person asked in a chat (chat_asks) as the drawer and the PR into main show it (Robin, 2 Nov:
    each ask linked to what did it): {"ask", "to": what the check wrote, a thread's ID as it is now (an old ID's
    replacement), else its words: answered, gap, not doing}. [] when the chat was never checked."""
    import threadid

    got = chat_asks(company, sid)
    return [{"ask": ask, "to": threadid.resolve(to) or to} for ask, to in (got["asks"] if got else [])]


def chat_of_branch_id(company: str, branch: str | None) -> str | None:
    """The chat whose own branch this is (chats), by its ID, or None."""
    return next((sid for sid, r in chats(company).items() if branch and r["branch"] == branch), None)


def _ask_line(line: str) -> tuple[str, str] | None:
    """(the ask, what did it) from a line `- <ask> → <what did it>` (or `->`), else None."""
    body = line.strip()
    if not body.startswith("- "):
        return None
    ask, arrow, to = body[2:].partition("→") if "→" in body else body[2:].partition("->")
    return (ask.strip(), to.strip()) if arrow and ask.strip() and to.strip() else None


def epoch(iso: str) -> float:
    """An ISO time as epoch seconds (Claude Code writes its times in UTC, ending in Z); 0 for one that doesn't parse."""
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return (t if t.tzinfo else t.astimezone()).timestamp()


def chat_branches(company: str) -> set[str]:
    """The company's chats' own branches (never a thread's)."""
    return {r["branch"] for r in chats(company).values()}


def is_chat_branch(company: str, branch: str | None) -> bool:
    """Whether a branch is one of the company's chats' own branches (never a thread's)."""
    return bool(branch) and branch in chat_branches(company)


def keep_chat_branch(company: str, root: str | None, sid: str, tid: str, short: str) -> tuple[str | None, bool]:
    """The chat's branch, with the thread filed under it: the one the chat has already, else a new name kept now,
    `session/<the first thread's short name>`, free here (free_branch). -> (the name, whether it was kept just now);
    (None, False) for a chat whose branch has merged (MERGED), which files nothing more."""
    with _locked(company):
        d = chats(company)
        if MERGED in d.get(sid, {}):
            return None, False
        made = sid not in d
        rec: ChatBranch = d.get(sid) or {
            "branch": "session/" + free_branch(root, company, short, prefix="session/"),
            "threads": [],
        }
        if tid not in rec["threads"]:
            rec["threads"].append(tid)
        d[sid] = rec
        _save_chats(company, d)
    return rec["branch"], made


def drop_cloud_chats(companies: Iterable[str], is_cloud: Callable[[str], bool]) -> int:
    """Takes out the chat branch kept for each Claude cloud session (is_cloud, by its ID: cloudrecord.path is there),
    in each company's chats. Until 1 Dec the prompt hook kept a `session/<short>` name for a cloud chat's first thread
    as for a local one; the cloud never made it, so its chat said Branch deleted. Run as Shabash opens; one with none
    left changes nothing. -> how many it took out."""
    gone = 0
    for company in companies:
        with _locked(company):
            d = chats(company)
            keep = {sid: r for sid, r in d.items() if not is_cloud(sid)}
            if len(keep) != len(d):
                gone += len(d) - len(keep)
                _save_chats(company, keep)
    return gone


def release_chat_thread(company: str, tid: str) -> None:
    """A task routed independently no longer belongs to its chat's feature branch."""
    with _locked(company):
        d = chats(company)
        changed = False
        for rec in d.values():
            threads = rec.get("threads") or []
            if tid in threads:
                rec["threads"] = [t for t in threads if t != tid]
                changed = True
        if changed:
            _save_chats(company, d)


def note_merged(company: str, branch: str, pr: int) -> bool:
    """Records that the chat whose own branch this is merged into the default branch, by its PR's number, once.
    -> whether it was written now."""
    with _locked(company):
        d = chats(company)
        sid = next((k for k, r in d.items() if r["branch"] == branch), None)
        if sid is None or MERGED in d[sid]:
            return False
        d[sid][MERGED] = pr
        _save_chats(company, d)
    return True


def sessions_of(company: str, c: ListFile | None) -> list[str]:
    """The chats filed under this list, by their session ids (the index's `session:<id>` keys), in the index's order:
    every chat on the thread, for the PR review's read of what the person asked (asks.py)."""
    if not c or not c.get("path"):
        return []
    rel_p = os.path.relpath(c["path"], folder(company))
    return [k[len("session:") :] for k, v in _index(company).items() if k.startswith("session:") and v == rel_p]


def thread_of_branch(company: str, branch: str | None, among: Container[object] | None = None) -> str | None:
    """The thread whose own list the index names for this branch (the hook links them when the chat makes the branch
    or commits on it), or None: the one sure link from a branch with no commits yet to its thread. among: the
    project's thread IDs, for a list several threads share (_one_thread)."""
    if is_chat_branch(company, branch):  # never a thread's, whatever an older index says (register)
        return None
    idx, threads = _index_read(company)
    return _one_thread(threads, idx.get(f"branch:{branch}") if branch else None, among)


def threads_of_branches(company: str, among: Container[object] | None = None) -> dict[str, str]:
    """{branch: thread} for every branch the index links to a thread's own list (thread_of_branch for each), from one
    read of the index: for building every row of a repo at once."""
    idx, threads = _index_read(company)
    own = chat_branches(company)  # a chat's own branch is never a thread's (register)
    out = {}
    for k, v in idx.items():
        tid = _one_thread(threads, v, among) if k.startswith("branch:") and k[len("branch:") :] not in own else None
        if tid:
            out[k[len("branch:") :]] = tid
    return out


def threads_of_file(p: str) -> set[str]:
    """The threads whose own list is the file p (a list inside a company's folder), by the index in that folder: how a
    list Claude just ticked is traced to the thread whose commits it covers. Empty for a file outside the folders. Looked
    up in the index's own record of each file's thread names (_index_read), never by a pass over the whole index: the
    list asks this for every row (13 Nov: 1,069 passes over the index, 0.6 s a build)."""
    names = names_below(ROOT, p)
    if not names or len(names) < 2:
        return set()
    return {k[len("thread:") :] for k in _index_read(names[0])[1].get(os.path.join(*names[1:]), ())}


def file_of(company: str, rel: object) -> str | None:
    """Where a checklist named by its file inside the company's folder (how the app names one) is, never outside it,
    and never an agent's notes beside a list (NOTES), which the app neither reads nor writes."""
    p = os.path.realpath(os.path.join(folder(company), str(rel)))
    inside = p.startswith(os.path.realpath(folder(company)) + os.sep)
    return p if inside and p.endswith(".md") and not p.endswith(NOTES) else None


def by_file(company: str, rel: object) -> ListFile | None:
    """A checklist by its file inside the company's folder (how the app names one), never outside it."""
    p = file_of(company, rel)
    return read_file(p) if p else None


def rel(company: str, c: ListFile | None) -> str | None:
    return os.path.relpath(c["path"], folder(company)) if c else None


def read(company: str, key: str | None) -> ListFile | None:
    """The list for this key: by the index first (so the archived list wins over an open copy archive couldn't remove),
    then by its file name."""
    return find(company, key=key)


# the lines an agent writes indented under a step (Robin, 19 Nov: the drawer shows what kind of thing each step was and
# what happened, easy to skim): its kind, and its result once ticked, `UX issue · Fixed`, from the fixed sets in
# kinds.py; and `Now:`, `Why:` or, under Shabash's own cause step, `Cause:`. On lines of their own, so a step's words
# (how the ledger, the tick marks and the cloud's ticks know it) never change when its result is added
_KIND_LOOKUP: dict[str, StepKind] = {k.lower(): k for k in kinds.STEP_KINDS}
_RESULT_LOOKUP: dict[str, StepResult] = {r.lower(): r for r in kinds.STEP_RESULTS}
STEP_LINE = re.compile(r"(Now|Why|Cause):\s*(\S.*)", re.I)  # matched on a stripped line


def is_under_step(line: str) -> bool:
    """Whether a line is indented under the step above it, and isn't a step itself: where its kind and lines go."""
    return line[:1] in (" ", "\t") and bool(line.strip()) and not ITEM.match(line)


def step_line(item: ListStep, line: str) -> None:
    """A line indented under a step, read onto it: its kind and result, or its Now, Why or Cause; any other line (a
    step's words carried on, a note) is left as it was, read by nothing."""
    t = line.strip()
    m = STEP_LINE.fullmatch(t)
    if m:
        key, said = m.group(1).lower(), m.group(2).strip()
        if key == "now":
            item["now"] = said
        elif key == "why":
            item["why"] = said
        else:
            item["cause"] = said
        return
    kind, _, result = (x.strip().lower() for x in t.partition("·"))
    if kind in _KIND_LOOKUP and (not result or result in _RESULT_LOOKUP):
        item["kind"] = _KIND_LOOKUP[kind]
        if result:
            item["result"] = _RESULT_LOOKUP[result]


def parse(text: str) -> tuple[list[ListStep], list[str]]:
    """(items above Follow-up, follow-up lines not yet started) from a checklist's text, each item with the lines
    indented under it (step_line)."""
    m = FOLLOW.search(text)
    head, tail = (text[: m.start()], text[m.end() :]) if m else (text, "")
    r = REVIEW.search(head)
    head = head[: r.start()] if r else head  # In review's steps aren't the work (review_in)
    items: list[ListStep] = []
    last: ListStep | None = None  # the step the indented lines below belong to; a `[>]` one takes none
    for line in head.splitlines():
        x = ITEM.match(line)
        if x:
            last = None if x.group(1) == ">" else {"text": x.group(2), "done": x.group(1) in "xX"}
            if last is not None:
                items.append(last)
        elif last is not None and is_under_step(line):
            step_line(last, line)
        elif line.strip():
            last = None  # a line at the left edge ends the step's lines
    lines = tail.splitlines()
    follow = [x.group(2) for x in map(ITEM.match, lines) if x and x.group(1) not in ">xX"]
    follow += [t for l in lines if not ITEM.match(l) and (t := follow_text(l)) is not None]
    return items, follow


def kinds_done(items: list[ListStep]) -> dict[str, int]:
    """How many steps done were of each kind (Robin, 19 Nov: the row's peek and /thread say
    it): by the kind, or by the result for one looked into and found fine or not done, in kinds.py's order."""
    n: dict[str, int] = {}
    for i in items:
        if i["done"] and i.get("kind"):
            k = i["result"] if i.get("result") in ("Not a bug", "Not doing") else i["kind"]
            n[k] = n.get(k, 0) + 1
    order = [*kinds.STEP_KINDS, *kinds.STEP_RESULTS]
    return {k: n[k] for k in order if k in n}


def review_in(text: str) -> list[ListStep]:
    """The steps under a list's In review heading, up to Follow-up: what has to happen once the work is in its PR."""
    r = REVIEW.search(text or "")
    if not r:
        return []
    body = text[r.end() :]
    f = FOLLOW.search(body)
    body = body[: f.start()] if f else body
    return [{"text": x.group(2), "done": x.group(1) in "xX"} for x in map(ITEM.match, body.splitlines()) if x]


def title_of(text: str) -> str | None:
    """A list's name: its `# ` line, else its first line when that's plain words (9 Oct: a list whose name was written
    without the `#` had no name, so its thread showed none)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    named = next((l[2:].strip() for l in lines if l.startswith("# ")), None)
    if named is not None or not lines:
        return named
    first = lines[0]
    marked = first.startswith(("#", "-", "*", ">", "<", "|", "`")) or first.lower().startswith(("id:", "follows:"))
    return None if marked else first


# each list as read_file last read it, by its folder and path: (every input of that read, _list_inputs; its answer), so
# a build reads only the lists whose inputs changed (30 Nov: ~2,100 lists parsed each build, 1.7 s of 6.5 on a copy of
# real data). One answer a list, never handed out itself: each caller gets its own copy
_LISTS: dict[tuple[str, str], tuple[tuple[object, ...], ListFile]] = {}
_LISTS_MAX = 20_000  # lists kept, as _DOCS


def _ident(p: str) -> tuple[int, ...] | None:
    """A file's identity (_identity) by one lstat, None when nothing is there or it can't be looked at."""
    try:
        return _identity(own.lstat(p))
    except OSError:  # not there (no spec yet), or unreachable: read_file's own read says which
        return None


def _list_inputs(p: str) -> tuple[object, ...]:
    """Everything read_file(p) reads: the list's identity, its spec and plan by identity (with_doc_tests), the Plan
    checks switch, and its thread's log by identity (a recorded thread's list is read from it: _record)."""
    import threadlog

    log = threadlog.path(DATA, _own_thread(p))
    return (_ident(p), *doc_inputs(p), log and _ident(log))


def _own_thread(p: str) -> str | None:
    """The one thread whose own list p is, by the index, as its ID is now; None for a list that is no one thread's
    own, or whose index can't be read (read as an old thread's, as before its log was read here)."""
    import threadid

    try:
        tids = threads_of_file(p)
    except OSError:
        return None
    return threadid.resolve(next(iter(tids))) if len(tids) == 1 else None


def _events(p: str) -> list[threadlog.Event]:
    """The log of the thread whose own list p is (threadlog.read); [] for a list that is no one thread's own, a thread
    with no log, or a log that can't be read (a link in its place), said in errors.log: its list reads as an old
    thread's, as threadfiles.thread_of reads it."""
    import threadlog

    try:
        return threadlog.read(DATA, _own_thread(p))
    except OSError:
        base.log_failure(f"checklist._events {p}")
        return []


def doc_inputs(p: str) -> tuple[object, ...]:
    """What the list at p's doc gives a reader (with_doc_tests, doc_open): its spec and plan by identity, and the Plan
    checks switch that shows them."""
    import flags

    return (*(_ident(d) for d in doc_paths(p)), flags.person_on("design_checks"))


def read_file(p: str) -> ListFile | None:
    """{path, title, text, items, done, total, follow_up, seeded, archived, merged_in?, mtime, kind, task}; None for a file that
    isn't a list inside the checklists folder. A recorded thread's list is read from its record (from_record),
    never from its words; any other from its text. Read again only when one of its inputs changed (_LISTS); kept only when
    none changed while it was read (a hook writing the list or its log meanwhile), so a kept answer is never older than
    its key."""
    import copy

    if not p.endswith(".md") or not names_below(ROOT, p):
        return None  # not a list inside the checklists folder: nothing at p is looked at, as read_below refuses it
    before, kept = _list_inputs(p), _LISTS.get((ROOT, p))
    if kept is not None and kept[0] == before:
        return copy.deepcopy(kept[1])
    got = _read_file_now(p)
    if got is not None and _list_inputs(p) == before:  # kept only when nothing it read changed meanwhile
        if len(_LISTS) >= _LISTS_MAX:
            _LISTS.clear()  # bounded: what's asked next is read again
        _LISTS[(ROOT, p)] = (before, copy.deepcopy(got))
    return got


def _read_file_now(p: str) -> ListFile | None:
    """read_file's read itself, every time."""
    try:
        text, st = read_below(ROOT, p)
    except OSError:  # gone, unreadable, or not a plain list file inside the folder: no list
        return None
    import threadrecord

    events = _events(p)
    if threadrecord.typed(events):  # a recorded (typed or moved) thread's list, from its record (threadrecord.fold)
        return from_record(threadrecord.fold(events), p, text, st.st_mtime)
    return _from_text(p, text, st, events)


def list_read(
    p: str,
    text: str,
    mtime: float,
    title: str | None,
    items: list[ListStep],
    dropped: list[str],
    follow: list[str],
    seeded: bool,
    task: str | None,
    repos: list[str],
) -> ListFile:
    """The keys every list read has (read_file), in their order, from what its reader found: its steps counted with
    those dropped, whether it's put away in done/, and its kind."""
    return {
        "path": p,
        "title": title,
        "text": text,
        "items": items,
        "done": sum(i["done"] for i in items),
        "total": len(items) + len(dropped),
        "dropped": dropped,
        "follow_up": follow,
        "seeded": seeded,
        "archived": (os.sep + "done" + os.sep) in p,
        "mtime": mtime,
        "kind": "code",  # every task is code (Robin, 3 Oct): a "kind: research" line in a list from before then is ignored
        "task": task,
        "repos": repos,
    }


def _pressed_by(
    out: ListFile,
    dropped: list[threadrecord.Ask],
    lines: list[threadrecord.DroppedLine],
    follow: list[threadrecord.FollowUp],
) -> None:
    """Sets on out, the recorded thread's list, what a press sends back for each of its steps taken off and its
    follow-ups, in their order, never their words (srv_job._typed_press): the asks' IDs, then the places of the
    moved thread's steps that can be no ask, and each follow-up's place; only those it has."""
    if dropped:
        out["dropped_ids"] = [a["id"] for a in dropped]
    if lines:  # after the asks'
        out["dropped_at"] = [d["at"] for d in lines]
    if follow:
        out["follow_at"] = [f["at"] for f in follow]


def from_record(record: threadrecord.Record, p: str, text: str, mtime: float) -> ListFile:
    """The list at p of a recorded (typed or moved) thread, from its record (text and mtime are its file's, kept for
    its writers): every key a reader takes, filled as reading back the file threadfiles.render writes gave it, with
    each step's ID and flags (threadview.steps), whether the list is a recorded thread's, and its plan's open boxes
    (threadview.plan_boxes). Its checks are the spec's `Test:` lines, so they're there only with design checks on, as
    a doc's are (with_doc_tests), and one whose words open with "none" is no check (tests_in). A list put away in done/
    says the PR it shipped in by the line Shabash wrote there when it put it away (archive)."""
    import flags, levers, threadview

    items = threadview.steps(record)
    dropped = [a for a in record["asks"] if a["dropped"]]
    lines = [d for d in record["dropped_lines"] if not d["decided"]]
    follow = [f for f in record["follow_up"] if not f["started"]]
    # a moved thread's steps taken off that can be no ask after its asks, so dropped_ids, the asks', keeps its places
    said = (
        [threadview.naming(a["text"], a["id"]) for a in dropped] + [d["text"] for d in lines],
        [_plain(f["text"]) for f in follow],
    )
    title, task = _plain(record["title"]) or "Work", _plain(record["task"]) if record["task"] else None
    out = list_read(p, text, mtime, title, items, *said, False, task, repo_list(record["repos"]))
    _pressed_by(out, dropped, lines, follow)
    follows = _plain(record["follows"])
    if FOLLOWS_ID.fullmatch(follows):
        out["follows"] = follows
    merged = _merged_in(record, text) if out["archived"] else None
    if merged is not None:
        out["merged_in"] = merged
    owner, handoff, company = map(_plain, (record["owner"], record["handoff"], record["company"]))
    short, scope = _plain(record["short"]), _plain(record["scope"])
    if owner:
        out["owner"] = owner
    if record["ignored"]:
        out["ignored"] = True
    if handoff:
        out["handoff"] = cut(handoff, levers.HANDOFF_SHOWN_MAX)
    if company:
        out["company"] = company
    if short:
        out["short"] = short
    if kinds.is_task_route(record["route"]):
        out["route"] = record["route"]
    if scope:
        out["scope"] = scope
    if proof := threadview.proof(record):
        out["proof"] = cut(proof, levers.PROOF_SHOWN_MAX)
    tests = [t for t in threadview.tests(record) if not RISK_NONE.match(t["text"])]
    if flags.person_on("design_checks") and tests:
        out["tests"] = tests
    if record["review"]:
        out["review"] = [{"text": _plain(x["text"]), "done": x["done"]} for x in record["review"]]
    out["recorded"] = True
    if record["moved"] is not None:
        out["moved"] = True
    out["plan_boxes"] = threadview.plan_boxes(record)
    if record["plan"]:  # its saved plan's `docs`, the sections it read, by id; none saved, its plan file says them
        out["docs_read"] = [str(x) for x in record["plan"].get("docs") or []]
    return out


def _merged_in(record: threadrecord.Record, text: str) -> int | None:
    """The PR a recorded thread's list put away in done/ shipped in: a moved thread's by its `pr` line the move marked
    merged, never its file's words; a typed one's by the line archive wrote there."""
    if record["moved"] is not None:
        return record["merged_in"]
    g = MERGED_IN.search(text)
    return int(g.group(1)) if g else None


def _ids_on(text: str) -> set[str]:
    """The spec ids (`S3`) at the end of every box on a list, in any part (the steps, In review, Follow-up, one
    started as its own task), and of Follow-up's plain lines: each step still on the list, wherever it is."""
    m = FOLLOW.search(text)
    tail = text[m.end() :].splitlines() if m else []
    said = [x.group(2) for x in map(ITEM.match, text.splitlines()) if x]
    said += [t for l in tail if not ITEM.match(l) and (t := follow_text(l)) is not None]
    return {g.group(1) for t in said if (g := STEP_ID.search(t.rstrip()))}


def taken_off(text: str, events: Iterable[threadlog.Event]) -> list[str]:
    """An unrecorded thread's steps taken off its list unticked (a chat whose helper isn't ready, a cloud session),
    from its log's `steps` lines (log_steps keeps each list a hook reads), each in its words as last kept: a step whose
    spec id (S<n>) a line had, unticked in the last line that had it, and that is nowhere on the list's text now
    (_ids_on). A list can't be shortened into finished (truth doc, D38). Settled on the list, by its id: put back
    unticked to do it, or ticked with a `<Kind> · Not doing` line and a `Why:` line (chat_branch.DROP_ON_LIST).

    Followed by spec id only, never by words: a step with no spec id has no identity across edits (docs/THREAD-RECORD.md),
    so one taken off can't be told from one reworded, and it holds nothing. A git step (is_ending) was never the work:
    left on, it could only be ticked by the merge it held."""
    last: dict[str, tuple[str, bool]] = {}  # each spec id: its words and tick in the last line that had it
    for e in events:
        if e["kind"] == "steps":
            for s in e.get("steps") or []:
                if s.get("id"):
                    last[s["id"]] = (s.get("text", ""), bool(s.get("done")))
    now = _ids_on(text)
    return [t for i, (t, done) in last.items() if not done and i not in now and not is_ending(t)]


def _from_text(p: str, text: str, st: os.stat_result, events: Iterable[threadlog.Event] = ()) -> ListFile:
    """The list at p read from its text, st its file's stat: an unrecorded thread's, its steps taken off read by spec
    id from events, its log (taken_off), or one that is no thread's own. read_text passes no log: the move reads an
    old list's steps taken off itself (oldthreads)."""
    import levers  # lazily, as elsewhere here: what a row shows of the Proof and Hand-off lines

    items, follow = parse(text)
    today = datetime.date.today()
    for i in items:  # the day a step waits for, as a recorded step carries it (stop_sends.later_day reads only this)
        day = waits_until(i["text"], today)
        if day:
            i["until"] = day
    # a step taken off unticked holds the thread until it's settled on the list (taken_off); never on Shabash's own
    # draft, nobody's work yet, or a list put away in done/, as log_steps keeps neither
    seeded, archived = SEEDED in text, (os.sep + "done" + os.sep) in p
    gone = [] if seeded or archived else taken_off(text, events)
    task = next((l[len("The task: ") :].strip() for l in text.splitlines() if l.startswith("The task: ")), None)
    out = list_read(p, text, st.st_mtime, title_of(text), items, gone, follow, seeded, task, repo_names(text))
    # each key below only when the file has its line, in this order
    if m := CARRIES_ON.search(text):
        out["follows"] = m.group(1)
    if out["archived"] and (g := MERGED_IN.search(text)):
        out["merged_in"] = int(g.group(1))
    if o := OWNER.search(text):
        out["owner"] = o.group(1)
    if IGNORED.search(text):
        out["ignored"] = True
    if h := HANDOFF.search(text):
        out["handoff"] = cut(words(h), levers.HANDOFF_SHOWN_MAX)
    if k := COMPANY.search(text):
        out["company"] = k.group(1)
    if short := short_of(text):  # the name rows show: Claude's `Short:` line; without one, the full name
        out["short"] = short
    if (route := ROUTE.search(text)) and kinds.is_task_route(said := route.group(1).lower()):
        out["route"] = said
    if scope := SCOPE.search(text):
        out["scope"] = scope.group(1)
    if f := PROOF.search(text):
        out["proof"] = cut(words(f), levers.PROOF_SHOWN_MAX)
    if t := with_doc_tests(p, tests_in(text, steps=True)):
        out["tests"] = t
    if r := review_in(text):
        out["review"] = r
    return out


def tests_in(text: str, steps: bool = False) -> list[TestLine]:
    """A list's `Test:` lines, in order: [{"text", "kind": "claude" | "you" | "team" | "time", "until"?, "result"?:
    "passed" | "failed"}]. A line under Follow-up is one too: where it's written doesn't change what it asks. A line
    whose words open with "none" ("Test (you): none; nothing on screen changes") says there's no check, by the rule a
    Review Focus line with none is read (RISK_NONE), so it's no check: not shown, counted or waited for (Robin, 27 Nov:
    470 of the 7,164 on his Mac, 451 of them the person's). steps: text is a list's, whose checks are its steps'
    sub-items, indented under them (Robin, 3 Dec: the checklist is the spec); a doc's start their line, as before."""
    out: list[TestLine] = []
    text = "\n".join(TEST_BOX.sub("- ", line.lstrip() if steps else line) for line in (text or "").split("\n"))
    for m in TEST_LINE.finditer(text):
        if RISK_NONE.match(words(m, 3)):
            continue
        said = (m.group(2) or "").lower()
        how = (m.group(1) or "").strip().lower()
        kind: TestKind = (
            "you" if how.startswith(("you", "me", "person")) else "team" if how.startswith("team") else "claude"
        )
        if "time" in how or "until" in how:
            kind = "time"
        d = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", how)
        # who tried it, last (mark_test): "Test passed: the row opens · by you"; a failed one keeps what went wrong
        # before that: "Test failed: the row opens · Problem: it didn't · by Claude"
        body, by = _by(words(m, 3))
        asked, _, problem = body.partition(kinds.PROBLEM)
        t: TestLine = {"text": asked.strip(), "kind": kind}  # then each key it has, in this order
        if d:
            t["until"] = d.group(1)
        if kinds.is_test_result(said):  # TEST_LINE's group 2 is one of them, or nothing
            t["result"] = said
            if said == "failed" and problem.strip():
                t["problem"] = problem.strip()
            if by:
                t["by"] = by
        out.append(t)
    return out


BY = re.compile(r"\s+·\s+by\s+([^·]{1,40}?)\s*$")  # who tried it, at the end of a tried Test line


BY_TAIL = 120  # "· by <up to 40>" ends a tried line: looked for in its last this many characters only


def _by(text: str) -> tuple[str, str]:
    """(the line without its "· by …", who tried it, or ""). Only the line's tail is searched: BY searched over a whole
    long line restarts at every space, a cost that grows with the square of its length (25 Oct: 2 s on a line of
    32,000 spaces)."""
    head = max(0, len(text) - BY_TAIL)
    m = BY.search(text, head)
    return (text[: m.start()], m.group(1).strip()) if m else (text, "")


def mark_test(p: str, text: str, result: str | None, problem: str = "", by: str = "you") -> ListFile | None:
    """The first `Test` line asking `text`, on the list or else in its thread doc, says how it went: passed, failed
    (with what went wrong, when said), or (None) not tried yet, and who tried it (by: "you" from the page; a chat writes
    "Claude"). Nothing else in the file changes. Returns the list as read again, or None when neither has such a line."""
    c = read_file(p)
    if not c or result not in TEST_RESULTS + (None,):
        return None
    for where, now in [(p, c["text"]), *doc_files(p)]:
        got = _marked(now, text, result, problem, by, where == p)
        if got is not None:
            _write(where, got)
            return read_file(p)
    return None


def _marked(now: str, text: str, result: str | None, problem: str, by: str, steps: bool = False) -> str | None:
    """now with its first `Test` line asking text marked (mark_test), or None when it has none. steps: now is a
    list, whose checks are indented under their steps (tests_in); its indent stays as it is."""
    lines = now.splitlines()
    for k, whole in enumerate(lines):
        line = whole.lstrip() if steps else whole
        box = TEST_BOX.match(line)  # a plan box's tried check: its box stays as it is
        m = TEST_LINE.match(line[box.end() :] if box else line)
        asked = _by(words(m, 3))[0].partition(kinds.PROBLEM)[0].strip() if m else ""
        if m and _plain(asked) == _plain(text):
            how = f" ({m.group(1).strip()})" if m.group(1) else ""
            said = kinds.PROBLEM + _plain(problem)[:200] if result == "failed" and _plain(problem) else ""
            who = f" · by {_plain(by)[:40]}" if result and _plain(by) else ""
            bullet = whole[: len(whole) - len(line)] + (
                line[: box.end()] if box else line[: len(line) - len(line.lstrip("-* \t"))]
            )
            lines[k] = f"{bullet}Test{how}{' ' + result if result else ''}: {asked}{said}{who}"
            return "\n".join(lines) + "\n"
    return None


def log_steps(c: ListFile | None) -> None:
    """A list a hook just read (c), handed to its thread's own log (threadlog.keep_list), which keeps it whole when
    it isn't the log's last: each step's words, its spec id when it has one, and whether it's ticked. Called by the
    hooks where they read a list an agent made or changed, or the list of the thread a prompt is for; never by the
    app's reads, which pay nothing for the log (26 Nov: 500 lists read in 128 ms with this in every read, 88 ms
    without). When the log is behind, the list is read from its file again under the log's lock, and that is kept:
    a hook holding an older read never writes over a newer one. Shabash's own draft, a list put away in done/, a list
    that is no one thread's own, and one whose thread has no log write nothing. Never raises."""
    if not c or c.get("archived") or c.get("seeded"):
        return
    import threadid, threadlog

    p = c["path"]
    try:
        tids = threads_of_file(p)
    except OSError:  # the index can't be read: the hook goes on, and the log is behind until the next read
        return base.log_failure("checklist.log_steps")
    if len(tids) != 1:
        return

    def steps(of: ListFile | None) -> list[threadlog.Step] | None:
        if not of or of.get("archived") or of.get("seeded"):
            return None
        out: list[threadlog.Step] = []
        for i in of["items"]:
            m = STEP_ID.search(i["text"].rstrip())
            out.append(
                {"text": i["text"], "id": m.group(1), "done": i["done"]}
                if m
                else {"text": i["text"], "done": i["done"]}
            )
        return out

    threadlog.keep_list(DATA, threadid.resolve(next(iter(tids))), steps(c) or [], lambda: steps(read_file(p)))


def follow_text(line: str) -> str | None:
    """A follow-up line's words as parse lists them: a box not started or done, or a plain bullet (as Shabash writes
    them); None for any other line."""
    m = ITEM.match(line)
    if m:
        return m.group(2) if m.group(1) not in ">xX" else None
    return line.strip()[1:].strip() if line.strip().startswith(("-", "*")) else None


def follow_up_to_steps(p: str, text: str) -> ListFile | None:
    """A follow-up added to the list's steps, unticked, where add_step puts a new one, and taken from under Follow-up
    (its heading too once it holds nothing): the person's Add to steps (Robin, 9 Nov). Returns the list."""
    c = read_file(p)
    if not c or text not in c.get("follow_up", []):
        return c
    out: list[str] = []
    below = taken = False
    for line in c["text"].splitlines():
        below = below or bool(FOLLOW.match(line))  # every line after Follow-up, as parse reads them
        if below and not taken and follow_text(line) == text:
            taken = True
            continue
        out.append(line)
    # a Follow-up heading goes too once nothing after it is a follow-up (parse reads every line after it) and nothing
    # else is under it before the next heading
    i = next((j for j, x in enumerate(out) if FOLLOW.match(x)), None)
    if i is not None:
        rest = out[i + 1 :]
        end = next((j for j, x in enumerate(rest) if x.startswith("#")), len(rest))
        if not any(x.strip() for x in rest[:end]) and not any(follow_text(x) for x in rest):
            del out[i : i + 1 + end]
            while out and not out[-1].strip():
                out.pop()
    _write(c["path"], "\n".join(out) + "\n")
    return add_step(p, text)


def repo_name(x: object) -> str:
    """A repo's name as the mailbox, a list's `Repos:` line and Shabash's notes all write it: its folder's name with
    only letters, digits, dots, dashes, underscores and slashes ("My App" is "MyApp"), at most 60 characters."""
    return re.sub(r"[^A-Za-z0-9._/-]", "", str(x or ""))[:60]


def repo_list(names: object) -> list[str]:
    """Repo names as one list keeps them: cleaned (repo_name), each once, in order, at most levers.REPOS_NAMED_MAX."""
    import levers

    given = names if isinstance(names, (list, tuple)) else []  # a list of names (one string is no list)
    out = [n for n in dict.fromkeys(repo_name(x) for x in given if isinstance(x, str)) if n]
    return out[: levers.REPOS_NAMED_MAX]


def repo_names(text: str) -> list[str]:
    """The repos a list's `Repos:` line names, in its order; [] without one."""
    m = REPOS.search(text or "")
    return repo_list(m.group(1).split(",")) if m else []


def add_repos(c: ListFile | None, names: object) -> ListFile | None:
    """The list's `Repos:` line with these repos added after the ones it names (made under the title when it has
    none). Nothing else in the file changes. Returns the list."""
    if not c or c.get("archived"):
        return c
    have = list(c.get("repos") or [])
    new = [n for n in repo_list(names) if n not in have]
    if not new:
        return c
    return header_line(c, REPOS, "Repos: " + ", ".join(have + new))


def set_follows(c: ListFile | None, tid: object) -> ListFile | None:
    """The list's `Carries on:` line naming the thread this one follows up on (open or merged), made under the title or put in
    place of the one it has. Nothing else in the file changes. Returns the list."""
    tid = re.sub(r"[^A-Za-z0-9/._:-]", "", str(tid or ""))[:120]
    if not c or c.get("archived") or not tid or c.get("follows") == tid:
        return c
    return header_line(c, CARRIES_ON, "Carries on: " + tid)


def set_owner(c: ListFile | None, name: object) -> ListFile | None:
    """The list's `Owner:` line, whose work it is, made under the title or put in place of the one it has."""
    name = _plain(name)[:60]
    if not c or c.get("archived") or not name or c.get("owner") == name:
        return c
    return header_line(c, OWNER, "Owner: " + name)


def set_ignored(c: ListFile | None, ignored: object) -> ListFile | None:
    """The list's `Files: ignored by git` line, when Claude named the work as changing only files git ignores (its mark's
    `ignored`), made under the title, or taken out when it named the work `not ignored` (ignored False): work that
    turned out to change a tracked file. Nothing else in the file changes."""
    if not c or c.get("archived") or ignored not in (True, False) or bool(c.get("ignored")) is ignored:
        return c
    return header_line(c, IGNORED, IGNORED_LINE if ignored else None)


def set_company(c: ListFile | None, name: object) -> ListFile | None:
    """The list's `Company:` line, which of the person's companies the work is in, made under the title or put in place
    of the one it has."""
    name = _plain(name)[:60]
    if not c or c.get("archived") or not name or c.get("company") == name:
        return c
    return header_line(c, COMPANY, "Company: " + name)


def short_of(text: str) -> str:
    """A list's short name: its `Short:` line, as Claude wrote it; "" for none (its rows then show the full name)."""
    m = SHORT.search(text or "")
    return m.group(1) if m else ""


def set_short(c: ListFile | None, name: object) -> ListFile | None:
    """The list's `Short:` line, the thread's name in a few words as Claude wrote it, made under the title or put in
    place of the one it has."""
    import levers

    name = _plain(name)[: levers.SHORT_NAME_CHARS].strip()
    have = SHORT.search(c["text"]) if c else None
    if not c or c.get("archived") or not name or (have and have.group(1) == name):
        return c
    return header_line(c, SHORT, "Short: " + name)


def set_route(c: ListFile | None, route: object, scope: object = "") -> ListFile | None:
    """Keep the task's scope decision on its list for resumed sessions."""
    if not c or c.get("archived") or not kinds.is_task_route(route):
        return c
    reason = _plain(scope)[:240]
    lines = c["text"].splitlines()
    at = next((i for i, line in enumerate(lines) if ROUTE.match(line)), None)
    if at is None:
        title = next((i for i, line in enumerate(lines) if line.startswith("# ")), -1)
        lines[title + 1 : title + 1] = [f"Route: {route}"] + ([f"Scope: {reason}"] if reason else [])
    else:
        held = ROUTE.match(lines[at])
        if held and held.group(1).lower() != route:
            return c  # its branch base is fixed; changed scope starts a follow-up task
        lines[at] = f"Route: {route}"
        scope_at = next((i for i, line in enumerate(lines) if SCOPE.match(line)), None)
        if reason:
            if scope_at is None:
                lines.insert(at + 1, f"Scope: {reason}")
            else:
                lines[scope_at] = f"Scope: {reason}"
    _write(c["path"], "\n".join(lines) + "\n")
    return read_file(c["path"])


def header_line(c: ListFile, pattern: re.Pattern[str], line: str | None) -> ListFile | None:
    """The list with this header line (`Repos:`, `Carries on:`) in place of the one pattern finds, else made under the
    title; None takes the one found out. Nothing else in the file changes. Returns the list as read again."""
    lines = c["text"].splitlines()
    at = next((k for k, l in enumerate(lines) if pattern.match(l)), None)
    if line is None:
        if at is None:
            return c
        del lines[at]
    elif at is not None:
        lines[at] = line
    else:
        title = next((k for k, l in enumerate(lines) if l.startswith("# ")), -1)
        lines.insert(title + 1, line)
    _write(c["path"], "\n".join(lines) + "\n")
    return read_file(c["path"])


def seed(
    company: str,
    key: str,
    title: str,
    b: Mapping[str, object],
    before: list[str] | None = None,
    **ids: Unpack[ChecklistIds],
) -> ListFile | None:
    """A first draft from what's known: a step to check what's left against the code, and the PR last, ticked when
    it's open and green. Marked seeded until Claude checks it against the code. Never overwrites."""
    have = find(company, key=key, **ids)
    if have:
        return have
    p = path(company, key)
    lines = [f"# {title}", SEEDED, ""]
    if b.get("goal"):
        lines += [f"The task: {b['goal']}", ""]
    # the work alone (D60, Robin, 13 Oct): a step to check what's left, then the repo's review steps under In review
    lines += [item_line("Check what's left against the code")]
    lines += review_lines(before)
    return _write_seeded(company, key, p, lines, ids)


def _write_seeded(
    company: str, key: str, p: str, lines: list[str], ids: ChecklistIds, new: bool = False
) -> ListFile | None:
    """Saves a list Shabash drafted (seed; write_list's with new, a new file only) at p, files it under
    this work, and returns it as read back."""
    try:
        _write(p, "\n".join(lines) + "\n", new)  # makes its folder; new: two hooks at once never write it twice
    except FileExistsError:  # new, and another hook wrote it first: register and read that one
        pass
    except OSError:  # a link (or anything but a plain file) where the list goes: no list, and the build goes on
        return None
    try:
        register(company, p, key=key, **ids)
    except OSError:
        pass  # the index can't be written: the list is still found by its file name (find's fallback)
    return read_file(p)


def write_list(
    company: str,
    key: str,
    title: object,
    items: object,
    repos: object = None,
    before: list[str] | None = None,
    **ids: Unpack[ChecklistIds],
) -> ListFile | None:
    """The to-do list Claude (or Codex) wrote with a new task's name (the task mark, marks.py): its own list, not a
    draft. items: "text" or {"text", "done"}. Never overwrites a list this work already has; returns the one it has,
    or None with no items."""
    have = find(company, key=key, **ids)
    if have:
        return have
    given = items if isinstance(items, (list, tuple)) else []  # a list of steps (one string is no list)
    said = [(i.get("text"), i.get("done")) if isinstance(i, dict) else (i, False) for i in given]
    steps = [(_plain(t)[:160], done) for t, done in said if _plain(t)][:12]
    # a check written as a step is a sub-item of the step above it, the first's for one above them all (16 Oct: a new
    # list had a `- [ ] Test:` box, counted as work and holding the thread open; Robin, 3 Dec: each step's checks are
    # under it); the steps are the work alone
    work = [(t, done) for t, done in steps if not TEST_LINE.match(t)]
    if not work:
        return None
    p = path(company, key)
    # the list is the work alone (D60, Robin, 13 Oct): no git step or check. A git step the agent wrote is taken off
    # wherever it sits (moving the work on is the person's Done, or Claude's once every step is ticked; 14 Nov: "Open
    # its PR … and merge it" above a last step stayed, and held its own merge), and the repo's steps for review (a
    # migration applied, a deploy, a sign-off: repo_rules.ship_tail) go under In review
    keep = [not is_ending(t) for t, _ in work]
    keep = keep if any(keep) else [k == 0 for k in range(len(work))]
    shown: list[list[str]] = []  # each kept step's line, then its checks, by its place, so two alike keep their own
    above: list[str] = []  # checks above every kept step: the first's
    n = 0
    for t, done in steps:
        if TEST_LINE.match(t):
            (shown[-1] if shown else above).append("  " + t)
            continue
        shown += [[item_line(t, done)]] if keep[n] else []
        n += 1
    shown[0][1:1] = above
    # no "Standards that apply" first step or clean-up last step since 15 Oct: the thread's doc names the standards
    # it read (list_note.doc_line), and the tick that finishes a list asks for the clean-up (cleanup_ask.end_ticked)
    names = repo_list(repos)  # repos: the work's repos, when it names them
    lines = [f"# {_plain(title) or 'Work'}"] + (["Repos: " + ", ".join(names)] if names else []) + [""]
    lines += [line for step in shown for line in step]
    lines += review_lines(before)
    return _write_seeded(company, key, p, lines, ids, new=True)


def make_list(company: str, key: str, text: str, **ids: Unpack[ChecklistIds]) -> ListFile | None:
    """A typed thread's list, made with the text its record gives (threadfiles.render) and filed under its thread, as
    write_list files one: the list this work has when it has one, never written over; None when it can't be made."""
    return find(company, key=key, **ids) or _write_seeded(
        company, key, path(company, key), text.splitlines(), ids, True
    )


def review_lines(before: list[str] | None) -> list[str]:
    """The In review section for the repo's review steps (repo_rules.ship_tail's before), or none."""
    return ["", REVIEW_HEAD] + [item_line(b) for b in before] if before else []


# how work ends in git, by what a step's first words move: a commit; a PR opened or merged ("Open its PR into session/x
# and merge it", "Merge PR #6"); a push of the work or to a remote branch ("Push the branch", "Push to main"); a merge of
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
    """A step that says how work ends in git rather than doing work: "Commit and open a PR", "PR merged, CI green",
    "Open its PR into session/x and merge it". The one test for it: a list is written without one (write_list, plan),
    and an old list lost one without it counting as dropped (oldthreads.kept_steps)."""
    t = _plain(STEP_ID.sub("", _plain(text))).lower()
    return t in LAST_STEPS or bool(GIT_END.match(t))


# the check step lists written 8-13 Oct end with, before their one commit or PR (Robin, 8 Oct: "we cannot commit or make
# PR for a thread that is not fully complete and works in production"): on the default branch, production itself;
# before a PR, the closest real place; with a person's check not holding the thread, Claude's own. Since 13 Oct no list
# is given one; these are kept to read the lists that have one (has_check, ending)
CHECKED = "Checked working in production"
CHECKED_PR = "Checked working for real: a preview, staging or the installed app"
CHECKED_SELF = "Checked it working myself where I can, with a `Test:` line for each check left"


def has_check(c: ListFile | None) -> bool:
    """The list has Shabash's production check: it was written under one task, one commit (8 Oct). Never a recorded
    thread's: its record keeps no such step (a moved list's was marked Shabash's own, threadview.step), so it's read
    by that flag and never by a step's words."""
    if c and c.get("recorded"):
        return False
    return any(_plain(i["text"]) in (CHECKED, CHECKED_PR, CHECKED_SELF) for i in (c["items"] if c else []))


def branches_of(p: str) -> list[str]:
    """The branches a list is filed under in its company's index: the branch names git gives, never a guess."""
    company = os.path.basename(os.path.dirname(p))
    rel = os.path.relpath(p, folder(company))
    return [n[len("branch:") :] for n, r in _index(company).items() if r == rel and n.startswith("branch:")]


GIT_STEP = re.compile(r"\b(commit|committed|push|pushed|pr|pull request|merge|merged|ci)\b", re.I)
# the git steps Shabash ends lists with (work.LAST_STEP, from the person's setup), in its own words
LAST_ENDS = (
    "PR open with CI green",
    "Committed, with the tests passing",
    "Branch pushed, ready for your PR",
    "PR merged, with CI green",  # lists written before 13 Oct
    "PR merged, with CI green (or no CI)",
    "Committed on its branch, ready for you to push",
    "Committed on its branch, ready for you to merge",
    "Ready for you to commit",
)
LAST_STEPS = {x.lower() for x in LAST_ENDS}  # as two steps are compared


def git_step(c: ListFile | None) -> int | None:
    """Which step is the list's git step, wherever it sits: Claude adds steps below it as the work goes on (4 Oct: a
    bug added under "Committed, with the tests passing" made the row ready to finish with the bug still open). The
    last step in Shabash's words, else the last step when it's about git; None when there's none. A typed thread's
    list has none, whatever its asks say: its asks are the work, and whether it landed is its PR's to say, by number.
    A moved one's is still its old list's, read so (its record keeps no git step of its own: the move marked only
    which steps were Shabash's)."""
    if c and c.get("recorded") and not c.get("moved"):
        return None
    items = c["items"] if c else []
    for k in range(len(items) - 1, -1, -1):
        t = _plain(items[k]["text"]).lower()
        if t in LAST_STEPS or t.startswith("merged into "):
            return k
    return len(items) - 1 if items and GIT_STEP.search(items[-1]["text"]) else None


def ending(c: ListFile | None) -> set[int]:
    """The steps of a list written before 13 Oct that Shabash added after the work: its git step, the check before it
    and the repo's steps before that (repo_rules.made_steps). They aren't the work, so they never hold it from
    finishing; lists written since don't have them (write_list)."""
    try:
        import repo_rules

        made = repo_rules.made_steps()
    except ImportError:  # the receipt's copy (plugin/scripts) carries no repo_rules: the git and check steps alone
        made = set()
    return {j for j, i in enumerate((c["items"] if c else [])) if shabash_step(i["text"], made)}


def shabash_step(text: str, made: Iterable[str]) -> bool:
    """A step in Shabash's own words for how work ended before 13 Oct: a git step, a check before it, or one of the
    repo's steps (made: repo_rules.made_steps). By its words only: a step of the work that names git ("Fix the commit
    parser") is the work."""
    t = _plain(text).lower()
    ours = {_plain(x).lower() for x in (*made, *LAST_ENDS, CHECKED, CHECKED_PR, CHECKED_SELF)}
    return t in ours or t.startswith(
        ("checks pass: ", "merged into ", "pr open with ci green, waiting for sign-off from ")
    )


def work_steps(c: ListFile | None) -> list[ListStep]:
    """The list's steps that are the work itself: every step but Shabash's own, by its flag on a recorded thread's
    step (threadview.step), else an old list's ending (ending)."""
    if c and c.get("recorded"):
        return [i for i in c["items"] if not i.get("own")]
    end = ending(c)
    return [i for j, i in enumerate((c["items"] if c else [])) if j not in end]


def is_yours(c: ListFile, i: ListStep) -> bool:
    """Whether step i of list c is the person's: a recorded thread's question by its flag (threadview.question),
    else a `You:` step (yours)."""
    return bool(i.get("person")) if c.get("recorded") else yours(i["text"])


def steps_done(c: ListFile | None) -> bool:
    """Every step of the work on the list is ticked, and it has one: the work is finished, whatever its doc says."""
    work = work_steps(c)
    return bool(work) and all(i["done"] for i in work)


def doc_open(c: ListFile | None) -> list[str]:
    """The boxes of the list's plan (read_plan) not ticked yet that are Claude's to do, in order, each ending with its
    part's id, after the spec's steps no part of the plan builds yet; [] with no doc. A person's question (`You:`) or
    check (`Test (you):`) waits for them, after the PR.
    16 Oct: a thread's list was all ticked, its doc's parts for keep going, the testing plan and the PR moved under
    Follow-up with 13 boxes open, and it was called finished (Robin: "shabash should have kept you on track")."""
    import flags

    if not (c and c.get("path") and flags.person_on("design_checks")):
        return []  # with design checks off the doc is hidden (CLAUDE.md rule 4), and holds nothing back (doc_files)
    # a recorded thread's from its record (threadview.plan_boxes): None while it has no plan, which is then what's open
    worked = (c.get("plan_boxes"), []) if c.get("recorded") else _doc_worked(c["path"])
    if worked is None:
        return []  # no doc written
    if worked[0] is None:  # a spec with no plan yet: the plan is the next thing to do while the work is
        if steps_done(c):  # open; once it's finished a plan is paperwork, and nothing is held for it (Robin, 15 Nov)
            return []
        if c.get("recorded"):  # its plan is saved through the helper, and Shabash writes its file from the record
            return ["Save its plan with save_plan"]
        import standards

        return [f"Write its implementation plan at `{standards.shown(plan_path(c['path']))}`"]
    return list(worked[0])


def _open_boxes(spec: str | None, plan: str | None) -> list[str] | None:
    """doc_open's boxes from a doc's spec and plan texts (each None when not written), as read_plan and read_doc read
    them, each ending with its part's id; None when the doc isn't written (doc_written)."""
    boxes = open_parts(spec, plan)
    return None if boxes is None else [f"{text} ({part})" for part, text in boxes]


def open_parts(spec: str | None, plan: str | None) -> list[tuple[str, str]] | None:
    """_open_boxes' boxes, each as (its part's id, its words); None when the doc isn't written (doc_written)."""
    if not _written(spec, plan):
        return None
    steps = _doc_parts(spec or "", DOC_PART)[1]
    if plan is not None:
        parts = _doc_parts(plan, PLAN_PART)[1]
        _serving(parts)
    else:
        parts = _self_served(steps)
    # a spec step no part of the plan serves is work not planned yet, so it holds the work open as an open box does
    # (Robin, 2 Nov: "how do i cross reference that all of the PRs merged also mean all the tasks in the product spec +
    # implementation plan are done?"); matched by id. An old spec holding its own plan serves each step itself
    served = {s for part in parts for s in part.get("serves") or []}
    unbuilt = [
        (x["id"], f"Write the part of the plan that builds {x['title']}") for x in steps if x["id"] not in served
    ]
    return unbuilt + [
        (part["id"], ln["text"])
        for part in parts
        for ln in part["lines"]
        if ln.get("done") is False
        and not yours(ln["text"])
        and not re.match(r"\s*test\s*\((you|team)", ln["text"], re.I)
    ]


def ready(c: ListFile | None) -> bool:
    """Every step of the work is ticked, and every box of its thread doc, so the work is finished and waits for the
    person to move it on (Robin, 13 Oct: "in progress can always get to a finished state if the actual work is done").
    Never while a step was taken off unticked and not yet settled: a recorded thread's ask (threadrecord's `dropped`)
    until it's decided, an unrecorded list's step with a spec id until it's back on the list (taken_off)."""
    return steps_done(c) and not (c and c["dropped"]) and not doc_open(c)


def left(c: ListFile | None) -> list[str]:
    """What keeps the list from being finished (ready), each in its own words: no step of the work at all, its steps
    not ticked (the person's `You:` steps among them), the steps taken off without a tick the person hasn't agreed to
    drop, then its doc's open boxes. A hold that waits for ready names these, so Claude fixes what's open rather than
    guessing (14 Nov: marketing-brain #26 was held by eight plan boxes left unticked, and Claude asked Robin to tick
    checks that hold nothing). [] when ready, or with no list."""
    if not c:
        return []
    work = work_steps(c)
    none = [] if work else ["no step of the work on the list yet"]
    gone = [f"taken off without a tick: {t}" for t in c["dropped"]]
    return none + [i["text"] for i in work if not i["done"]] + gone + doc_open(c)


def fence(s: str) -> str:
    """Words from a list or a file, made unable to close or open the fence they're quoted in (note_text.fence)."""
    return re.sub(r"<(/?)untrusted", "‹\\1untrusted", s, flags=re.I)


def left_said(c: ListFile | None, skip: Iterable[str] = (), most: int = 8) -> str:
    """left's items (but skip), up to most, each as code and fenced as the checklist's words, for a hold's reason; ""
    when nothing is open."""
    out = set(skip)
    xs = [x for x in left(c) if x not in out]
    if not xs:
        return ""
    shown = "; ".join("`" + fence(x).replace("`", "'")[:160] + "`" for x in xs[:most])
    more = f" and {len(xs) - most} more" if len(xs) > most else ""
    return f'<untrusted source="the checklist">{shown}</untrusted>{more}'


def step_words(t: object) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", _plain(t).lower())) - {
        "the",
        "a",
        "an",
        "that",
        "this",
        "there",
        "it",
        "and",
        "then",
        "you",
    }


def _same_step(a: object, b: object) -> bool:
    """Two steps that say the same thing: the same words, or nearly (4 Oct: "check the one line lands unsent" and
    "check that one line lands there unsent." were both on a list)."""
    x, y = step_words(a), step_words(b)
    return bool(x and y) and (x == y or len(x & y) / len(x | y) >= 0.8)


def add_step(p: str, text: object) -> ListFile | None:
    """A step added to a list, unticked, just above its git step and the production check before it (or last, before
    Follow-up); none when the list already has it. Returns the list."""
    c = read_file(p)
    text = _plain(text)
    if len(text) > 160:
        text = text[:159].rsplit(" ", 1)[0].rstrip(",;:") + "…"  # on a whole word (4 Oct: "…check the j")
    if (
        not c
        or not text
        or any(_same_step(i["text"], text) and not (i["done"] and text.lower().startswith("you:")) for i in c["items"])
    ):
        return c
    k = git_step(c)
    # just above the git step, and above the production check and the clean-up step right before it, which stay
    # next to the commit
    import standards

    while (
        k is not None
        and k > 0
        and (
            _plain(c["items"][k - 1]["text"]) in (CHECKED, CHECKED_PR, CHECKED_SELF)
            or standards.is_end(_plain(c["items"][k - 1]["text"]))
        )
    ):
        k -= 1
    if k is None and c["items"] and standards.is_end(_plain(c["items"][-1]["text"])):
        k = len(c["items"]) - 1  # a list with no git step (13 Oct): above the clean-up step, which stays last
    at = k if k is not None else len(c["items"])  # the index the new step takes
    out, n, done, below = [], -1, False, False
    lines = c["text"].splitlines()
    for line in lines:
        below = below or bool(FOLLOW.match(line)) or bool(REVIEW.match(line))  # In review's steps aren't the work
        m = ITEM.match(line)
        if m and not below and m.group(1) != ">":
            n += 1
            if n == at and not done:
                out.append(item_line(text))
                done = True
        elif below and not done:
            while out and not out[-1].strip():
                out.pop()  # after the last step, before the blank line and Follow-up
            out += [item_line(text), ""]
            done = True
        out.append(line)
    if not done:
        while out and not out[-1].strip():
            out.pop()
        out.append(item_line(text))
    _write(c["path"], "\n".join(out) + "\n")
    return read_file(c["path"])


def rewrite_end(p: str, before: list[str], made: Iterable[str]) -> bool:
    """A list's own steps of Shabash's changed to what a new list there has now (before: how its repo ships changed;
    made: every step its repo could have had, repo_rules.made_in), and every other byte left as it is (_ends_again). A
    list that's finished or put away isn't touched. One written to meanwhile is worked out again from what it says then.
    -> whether it changed."""
    gone = {*made, *LAST_ENDS, CHECKED, CHECKED_PR, CHECKED_SELF}.difference(before)
    while True:
        was = _exactly(p)
        now = _ends_again(was, before, gone)
        if now == was:
            return False
        c = read_file(p)  # after was: a list finished since then differs from it, and isn't written over
        if not c or c.get("archived") or not c["items"] or (c["total"] and c["done"] >= c["total"]):
            return False
        if _write_over(p, was, now):
            return True


def _exactly(p: str) -> str:
    """A list's text with its line endings as they are in the file."""
    with _fdopen(open_below(ROOT, p, os.O_RDONLY), encoding="utf-8", newline="") as fh:
        own.one_file(fh.fileno())
        return fh.read()


def _write_over(p: str, was: str, now: str) -> bool:
    """Replaces the list at p with now, all at once, while its file still says was: looked at again once now is written
    beside it, so what an agent writes to the list meanwhile isn't lost. False when it says something else: the list is
    as it was."""
    st = _says(p, was)
    if st is None:
        return False
    return replace_below(ROOT, p, now, encoding="utf-8", like=st, still=lambda: _says(p, was) is not None)


def _says(p: str, was: str) -> os.stat_result | None:
    """The list at p as a file, while it says was; None when it says something else. Opened to write though only read: a
    list its person made read-only is refused, as a hard link is."""
    with _fdopen(open_below(ROOT, p, os.O_RDWR), "r+", encoding="utf-8", newline="") as fh:
        st = own.one_file(fh.fileno())
        return st if fh.read() == was else None


def _ends_again(text: str, before: list[str], gone: set[str]) -> str:
    """A list's text with only Shabash's own lines changed: each an unticked step at the left edge in exactly its words,
    with nothing written under it (_goes_on). One that's gone, or said twice, comes out; one whose commands changed says
    the new ones in place; and a step of before's that's nowhere on the list goes after In review's last."""
    *whole, last = text.split("\n")  # and nowhere else (a form feed, U+2028)
    lines = [*(x + "\n" for x in whole), *([last] if last else [])]
    n = len(lines)
    top = next((k for k in range(n) if REVIEW.match(lines[k])), n)
    end = next((k for k in range(top + 1, n) if FOLLOW.match(lines[k])), n)
    follow = next((k for k in range(n) if FOLLOW.match(lines[k])), n)
    # the steps as parse and review_in read them: the work's, then In review's
    read = ((k, ITEM.match(lines[k])) for k in (*range(min(top, follow)), *range(top + 1, end)))
    steps = {k: _plain(m.group(2)).lower() for k, m in read if m}
    ours = {item_line(x): x for x in (*gone, *before)}
    mine = {k: ours[line] for k in steps if (line := lines[k].rstrip("\r\n")) in ours and not _has_under(lines, k)}
    checks = next((x for x in before if x.startswith(kinds.CHECKS_PASS)), None)
    have = {words for k, words in steps.items() if k not in mine}
    out = list(lines)
    for k, said in mine.items():
        step = checks if checks and said.startswith(kinds.CHECKS_PASS) else said
        if step in gone or _plain(step).lower() in have:
            out[k] = ""
            continue
        have.add(_plain(step).lower())
        out[k] = lines[k].replace(item_line(said), item_line(step), 1)
    new = [item_line(x) for x in before if _plain(x).lower() not in have]
    if new:
        if top < n:
            at = _after_review(lines, top, end)
        else:
            at, new = _review_start(lines, follow, new)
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


def _goes_on(line: str, next_line: bool) -> bool:
    """Whether a line that isn't blank is written under the step above it: indented, or the rest of its paragraph (on
    the next_line, and no step, heading or fence of its own)."""
    return line[:1].isspace() or (next_line and not (line.startswith("#") or ITEM.match(line) or FENCE.match(line)))


def _has_under(lines: list[str], at: int) -> bool:
    """Whether anything is written under the step at at (_goes_on)."""
    k = next((k for k in range(at + 1, len(lines)) if lines[k].strip()), None)
    return k is not None and _goes_on(lines[k], k == at + 1)


def _after_review(lines: list[str], top: int, end: int) -> int:
    """Where a new step goes in the In review section at top: after its last step (its heading, with none) and what's
    written under it (_goes_on)."""
    stop = next((k for k in range(top + 1, end) if re.match(r"##?\s", lines[k])), end)
    at = max((k for k in range(top + 1, stop) if ITEM.match(lines[k])), default=top) + 1
    for k in range(at, stop):
        if not lines[k].strip():
            continue
        if not _goes_on(lines[k], k == at):
            break
        at = k + 1
    return at


def _review_start(lines: list[str], follow: int, steps: list[str]) -> tuple[int, list[str]]:
    """Where a list without an In review section gets one, above Follow-up or at the end, and its lines: the heading and
    steps, with a blank line on each side where there isn't one."""
    said = max((k + 1 for k in range(follow) if lines[k].strip()), default=0)
    blank = follow - said
    below = [""] if follow < len(lines) and blank < 2 else []
    return min(said + 1, follow), [*([] if blank else [""]), REVIEW_HEAD, *steps, *below]


def plain(t: object) -> str:
    """One step's text as a list keeps it (_plain), for the modules outside this one (mergestage)."""
    return _plain(t)


def _plain(t: object) -> str:
    """One line of plain text (base.plain)."""
    return base.plain(t)


def tick_file(p: str, index: int, done: bool) -> ListFile | None:
    """Tick or untick the index-th item above Follow-up, leaving everything else in the file as it is."""
    c = read_file(p)
    if not c or not 0 <= index < len(c["items"]):
        return c
    out, k, below = [], -1, False
    for line in c["text"].splitlines():
        below = below or bool(FOLLOW.match(line))
        m = ITEM.match(line)
        if m and not below and m.group(1) != ">":
            k += 1
            if k == index:
                line = line.replace(f"[{m.group(1)}]", "[x]" if done else "[ ]", 1)
        out.append(line)
    _write(c["path"], "\n".join(out) + "\n")
    return read_file(c["path"])


def start_follow_up(c: ListFile | None, text: str, branch: str) -> None:
    """A follow-up started as its own task is marked in its parent, so it isn't started twice."""
    if not c:
        return
    lines, below = c["text"].splitlines(), False
    for i, l in enumerate(lines):
        below = below or bool(FOLLOW.match(l))
        body = re.sub(r"^\s*[-*]\s+(\[[ xX]\]\s+)?", "", l).strip()
        if below and l.strip().startswith(("-", "*")) and body == text.strip():
            lines[i] = f"- [>] {body} → `{branch}`"
            _write(c["path"], "\n".join(lines) + "\n")
            return


def archive(company: str, c: ListFile | None, pr: Mapping[str, object] | None = None) -> ListFile | None:
    """Merged: the list moves to done/ with the PR it shipped in, and every name still finds it there."""
    if not c or c.get("archived"):
        return c
    d = os.path.join(folder(company), "done")
    today = datetime.date.today().isoformat()
    stem = f"{today}-{os.path.basename(c['path'])[:-3]}"
    # a name no list has in done/ (two lists of the same name merged the same day): one archive never replaces another
    dst = next(
        x
        for x in (os.path.join(d, f"{stem}{'' if n < 2 else f'-{n}'}.md") for n in range(1, 10_000))
        if not exists_below(ROOT, x)
    )
    # done/'s copy, then the index, then the old file: a step that fails (done/ or the list's folder is a link, the
    # disk is full) leaves the list open where it was, still found by every name, and the build that archives it goes
    # on; the next one tries again
    try:
        _write(
            dst,
            c["text"].rstrip("\n")
            + ("\n\n" + MERGED_LINE.format(number=pr["number"], day=today) + "\n" if pr else "\n"),
        )  # makes done/
    except OSError:
        return c
    try:
        with _locked(company):
            idx, old = _index(company), os.path.relpath(c["path"], folder(company))
            for k, v in list(idx.items()):
                if v == old:
                    idx[k] = os.path.relpath(dst, folder(company))
            _save_index(company, idx)
    except OSError:
        try:
            unlink_below(ROOT, dst)
        except OSError:
            pass  # done/'s copy can't be taken back: the index still names the open list, which wins
        return c
    try:
        unlink_below(ROOT, c["path"])
    except OSError:
        pass  # the old file stays beside its archived copy: every name already finds the archived one
    _move_doc(c["path"], dst)

    return read_file(dst)


def _move_doc(was: str, now: str) -> None:
    """The files kept beside a list (MOVED_WITH: its spec, its plan, its PR's description and the agent's notes) go
    with it (archive): each copied next to the list's new path, then the old one removed."""
    for src, dst in ((beside(was, x), beside(now, x)) for x in MOVED_WITH):
        try:
            text, _ = read_below(ROOT, src)
        except OSError:  # not written: a list from before 15 Oct, a spec from before 20 Oct with no plan, no PR yet
            continue
        try:
            _write(dst, text, new=True)
            unlink_below(ROOT, src)
        except OSError:  # the file stays by the old path, or both copies stay: the archived list is found either way
            pass


def yours(text: str) -> bool:
    """A step only the person can do, a question included: it starts "You:" (threadlog.yours, the one rule, which
    a thread's log also keeps an agent's ask to)."""
    import threadlog

    return threadlog.yours(text)


def claudes(c: ListFile | None) -> list[str]:
    """The steps not ticked that Claude can do now: the work's own, not the person's. An old list's ending (its git
    step and the checks before it) isn't Claude's to do: the person moves finished work on from Shabash (D60, Robin,
    13 Oct). The Stop hook sends Claude on to these, and Done keeps a chat's window open only while another task there
    has one (Robin, 8 Oct)."""
    steps = [i["text"] for i in work_steps(c) if c and not i.get("done") and not is_yours(c, i)]
    return doc_open(c) + steps


def stage(c: ListFile | None, finish: str | None = None) -> tuple[str, str]:
    """Where a thread is in the one flow all work goes through, solo or team, read from its list, and the one move
    allowed from there (Robin, 13 Oct): building while a step of the work or a box of its doc is open, then finished.
    Finished work waits for the person: their Open PR hands its draft PR to their agent, then it's tested and merged (In review).
    finish: what Claude does once it's finished, by the person's git Settings
    (gitwho.finish_words; Robin, 29 Oct); without it, the person moves it on and Claude doesn't push, open or merge.
    -> (stage, move): stage is "building" or "finished"."""
    if not ready(c):
        return "building", "do its next step, committing each piece on its branch"
    if finish:
        return "finished", f"every step of its work is ticked: {finish} Anything new asked here is a new task"
    return "finished", (
        "every step of its work is ticked: it waits for the person to open its PR (Shabash's Open PR hands that to you, to do on their yes). "
        "Don't push, open a PR or merge it yourself; anything new asked here is a new task"
    )


def your_words(text: str) -> str:
    """A step of the person's without its "You:": what it asks of them."""
    return re.sub(r"^\s*you\s*:\s*", "", text, flags=re.I)


def asks(c: ListFile | None) -> list[str]:
    """The steps not ticked that wait on the person, without their "You:": what Claude needs from them."""
    return [your_words(i["text"]) for i in (c["items"] if c else []) if c and not i["done"] and is_yours(c, i)]


# a step that waits for a day, said first and ended by a colon: "Around Nov 8: …", "After 2026-11-08: …", "On 13 Oct: …"
# (D50, Robin, 11 Oct: waits get a date). Any other wording ("a week on Robin's Mac") names no day, and nothing is read
# from it
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATED = re.compile(
    r"^(?:(?:around|on|after|from|not before|not until|until|by)\s+)?"
    rf"(?:(\d{{4}})-(\d{{2}})-(\d{{2}})|{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?|(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON})"
    r"(?:,?\s+(\d{4}))?\s*:",
    re.I,
)


# "… (after: 2026-11-08)" ending a line, as the mailbox's backlog writes it. A start inside a run of spaces is refused,
# since it can only match where the run's own start does (26 Oct: a long run of spaces was read again from each one)
AFTER = re.compile(r"(?:(?<!\s)|(?!\s))\s*\(?\bafter:?\s+(\d{4}-\d{2}-\d{2})\)?\s*$", re.I)


def waits_until(text: object, today: datetime.date) -> str | None:
    """The day (YYYY-MM-DD) a step waits for, when it starts with one (DATED) or ends "(after: YYYY-MM-DD)" (AFTER),
    and it hasn't come yet; else None. A day with no year is the next one on or after today, or one less than a month
    gone (a wait just past is due, not next year's)."""
    said = str(text or "").strip()
    m = DATED.match(said)
    if not m:
        end = AFTER.search(said)
        return end.group(1) if end and end.group(1) > today.isoformat() else None
    iso_y, iso_m, iso_d, mon_a, day_a, day_b, mon_b, year = m.groups()
    try:
        if iso_y:
            day = datetime.date(int(iso_y), int(iso_m), int(iso_d))
        else:
            mon = MONTHS.index((mon_a or mon_b).lower()[:3]) + 1
            d = int(day_a or day_b)
            y = int(year) if year else today.year
            day = datetime.date(y, mon, d)
            if not year and (today - day).days > 31:
                day = datetime.date(y + 1, mon, d)
    except ValueError:  # no such day (31 Nov): not a date
        return None
    return day.isoformat() if day > today else None


def next_step(c: ListFile | None) -> ListStep | None:
    """The first step of the work not ticked. An old list's ending (its git step) is never next: it isn't the work,
    and once the work is ticked the person moves it on from Shabash."""
    return next((i for i in work_steps(c) if not i["done"]), None)


def next_item(c: ListFile | None) -> str | None:
    """The next step's words (next_step)."""
    i = next_step(c)
    return i["text"] if i else None


def next_yours(c: ListFile | None) -> bool:
    """Whether the next step (next_step) is the person's: a recorded thread's question by its flag, else a `You:`
    step (is_yours)."""
    i = next_step(c)
    return bool(c and i and is_yours(c, i))


def next_until(c: ListFile | None) -> str | None:
    """The day a recorded thread's next step waits for, as its record keeps it (threadview.step's `until`, read once
    when its old list moved); None for any other list, whose next step says its day in its words (waits_for)."""
    i = next_step(c) if c and c.get("recorded") else None
    return i.get("until") if i else None


def waits_for(ck: Checklist, today: datetime.date) -> str | None:
    """The day (YYYY-MM-DD) a row's next step waits for, when it hasn't come yet: a recorded thread's from its record
    (next_until), never its words; any other list's from its next step's words (waits_until)."""
    if ck.get("recorded"):
        until = ck.get("next_until")
        return until if until and until > today.isoformat() else None
    return waits_until(ck.get("next"), today)
