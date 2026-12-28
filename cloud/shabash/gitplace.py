"""Say which repo and branch a folder is on, and whether a branch exists, from git's own files.

No git process is run, so the answer doesn't wait on a busy Mac (a hook has 5 s in all, and a git asked
under load took longer than its 2).

Git keeps these answers in a few small files: the `.git` folder above the folder (or, in a worktree, a `.git` file
that points to the worktree's own git folder, whose `commondir` points to the repo's), that git folder's HEAD, which
names the branch (`ref: refs/heads/<name>`) or a commit (detached), and the refs, one file each or a line in
packed-refs. The functions here read those as git does, and say None for everything they don't settle the way git
would, so the caller asks git:

  - no `.git` above the folder, a bare repo, a folder inside a git folder, a folder that isn't there (any more)
  - settings that move the work tree or change how git reads the repo: core.worktree, core.bare, an include, a
    repository format git may not know (an extension other than the ones listed in _KNOWN), reftable refs
  - a `.git` owned by someone else (git refuses those unless told they're safe)
  - a branch with no commit yet; a branch whose short name is also a tag's, a remote's or a file in the git folder
    (git then says `heads/<name>`); a ref file that isn't a commit (empty, or itself a `ref:`)
  - a file that doesn't read

Environment variables (GIT_DIR and the like) are never read (AGENTS.md rule 2): a chat started with them set is
answered as git answers without them. A ref is taken as existing when its file names a commit, without opening the
object it names (git --verify also checks the object is there: a repo missing objects differs).

Standard library and reads.py only: the engine and the hooks (plugin/hooks, a byte copy: mac/build.sh) decide the same
way. Every look and read is recorded as git's (reads.py), under the caller's why.
"""

from __future__ import annotations

import functools, os, re, types
from typing import Callable, Mapping, NamedTuple
import reads

_HEAD_REF = "ref: refs/heads/"
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
# the extensions git reads the same files with (repositoryformatversion 1); any other, or reftable: git is asked
_KNOWN = {"objectformat", "worktreeconfig", "noop", "preciousobjects", "partialclone", "relativeworktrees"}


class GitCheckout(NamedTuple):
    """A checkout as git's own files give it, every path real.

    Still a tuple, so `top, _, _, branch = found` unpacks it."""

    top: str  # the work tree's top
    git_dir: str  # this checkout's git folder
    common_dir: str  # the repo's shared git folder (git_dir itself outside a worktree)
    branch: str | None  # None: detached


def split_names(out: str) -> list[str]:
    """Return the file names in a git answer asked for with -z.

    With -z git ends each name with a NUL and gives it as it is. Without it, a name with an accent, a quote or a tab
    comes back quoted and escaped ("caf\\303\\251.sql"), which matches no pattern and no other list of names.
    """
    return [n for n in out.split("\0") if n]


def split_numstat(out: str) -> list[tuple[str, str, str]]:
    """Return each file's lines added, lines removed and name from git's line counts.

    out is what `git diff --numstat -z` prints. The counts are git's text ("-" for a binary file). A renamed file gives its new name: git writes its counts, an
    empty name, then the old and the new.
    """
    files: list[tuple[str, str, str]] = []
    parts = iter(out.split("\0"))
    for part in parts:
        add, tab, rest = part.partition("\t")
        if not tab:
            continue  # what follows the last NUL
        removed, _, name = rest.partition("\t")
        if not name:
            next(parts, "")
            name = next(parts, "")
        files.append((add, removed, name))
    return files


def find_checkout(folder: str | None, why: str | None) -> GitCheckout | None:
    """Return the checkout a folder is in, or None when git's files don't settle it.

    It's as `git rev-parse --show-toplevel --git-common-dir --abbrev-ref HEAD` would say it. On None (the
    module's docstring lists when), ask git.
    """
    dirs = _repo(folder, why)
    if not dirs:
        return None
    top, gitdir, common = dirs
    head = _head(gitdir, common, why)
    return GitCheckout(top, gitdir, common, head[0]) if head else None


def find_repo_dir(folder: str | None, why: str | None) -> str | None:
    """Return the shared git folder of the repo a folder is in, or None when git's files don't settle it.

    The same for every checkout of a repo, whatever each has checked out: no branch is read, as find_checkout does.
    """
    dirs = _repo(folder, why)
    return dirs[2] if dirs else None


def has_ref(folder: str | None, ref: str, why: str | None) -> bool | None:
    """Whether a branch names a commit in a folder's repo, or None when git's files don't settle it.

    ref is refs/heads/<b> or refs/remotes/origin/<b>. It's as `git rev-parse --verify --quiet <ref>` would say;
    on None, ask git.
    """
    dirs = _repo(folder, why)
    return _ref(dirs[2], ref, why) if dirs else None


def find_head_commit(folder: str | None, why: str | None) -> str | None:
    """Return the commit checked out in a folder's checkout, or None when git's files don't settle it.

    It's its branch's, or a detached HEAD's, as `git rev-parse HEAD` would say it; on None, ask git.
    """
    dirs = _repo(folder, why)
    if not dirs:
        return None
    _, gitdir, common = dirs
    head = (_text(gitdir, "HEAD", why) or "").strip()
    if _SHA.fullmatch(head):
        return head  # detached
    return _sha(common, head[len("ref: ") :], why) if head.startswith(_HEAD_REF) else None


_REF_BAD_CHARS = frozenset(" ~^:?*[\\\x7f")


def head_branch(gitdir: str, why: str | None) -> tuple[str | None] | None:
    """Return the branch a checkout is on, from its HEAD file alone.

    The answer is (the branch HEAD names, or None when it's detached at a commit), or None when that file
    doesn't say it plainly (gone, a link, another shape): one small read, without find_checkout's checks of the
    repo's refs and settings, for a caller that only needs the ref file HEAD points at
    (gitstatus._shared_files).
    """
    if reads.at(gitdir, why).islink("HEAD"):
        return None
    head = (_text(gitdir, "HEAD", why) or "").strip()
    if head.startswith(_HEAD_REF):
        branch = head[len(_HEAD_REF) :]
        return (branch,) if ref_name_ok(branch) else None
    return (None,) if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head) else None


def ref_name_ok(name: str) -> bool:
    """Whether git would take a name as a branch's.

    By `git check-ref-format --branch`'s rules: no `..`, no `/` at either end or twice, no part that starts with
    `.` or ends `.lock`, no space, control character or any of `~ ^ : ? * [ \\`, no `@{`, not `@`, not ending
    `.`, not starting `-`, not HEAD. Stricter than git only for `@` (git takes it as the branch checked out). A
    name from a command's text is checked before it's put in a path.
    """
    return not (
        not name
        or name in ("@", "HEAD")
        or name.startswith("-")
        or ".." in name
        or "@{" in name
        or "//" in name
        or name.startswith("/")
        or name.endswith(("/", "."))
        or any(c in _REF_BAD_CHARS or ord(c) < 0x20 for c in name)
        or any(part.startswith(".") or part.endswith(".lock") for part in name.split("/"))
    )


def branch_commit(folder: str | None, branch: str, why: str | None) -> str | None:
    """Return the commit a local branch is at, or None when git's files don't settle it.

    The branch is in the repo folder is in (refs/heads/<branch>, loose or packed), and the answer is as `git
    rev-parse <branch>` would say it. None too when git wouldn't take the name (ref_name_ok: it's never put in a
    path then).
    """
    if not ref_name_ok(branch):
        return None
    dirs = _repo(folder, why)
    return _sha(dirs[2], "refs/heads/" + branch, why) if dirs else None


def _sha(common: str, ref: str, why: str | None) -> str | None:
    """Return the commit a ref names, or None when it names none git's files settle.

    It's read from the ref's own file, or its line in packed-refs.
    """
    place = reads.at(common, why)
    if place.lexists(ref) and not place.isdir(ref):
        if place.islink(ref):
            return None
        text = (_text(common, ref, why) or "").strip()
        return text if _SHA.fullmatch(text) else None
    got = packed_refs(_text(common, "packed-refs", why) or "").lines.get(ref)
    return got[0].partition(" ")[0] if got else None  # the first line naming it


class PackedRefs(NamedTuple):
    """packed-refs read as git reads it, split at each newline as git splits it.

    Its lines are as gitrepository-layout(5) gives them."""

    lines: Mapping[str, tuple[str, ...]]  # each ref's lines: each line naming it, and the peeled line after each
    other: tuple[str, ...]  # every line naming no ref: the header, and any line git wouldn't read as one


@functools.lru_cache(maxsize=4)
def packed_refs(text: str) -> PackedRefs:
    """Read packed-refs' lines once per content.

    A hook asks it about each branch, and it can be hundreds of KB, so the last few contents are kept. A ref's line is
    a commit spelled whole, a space and its name; a peeled line (^ and a commit) goes with the ref line before it. Every
    caller shares it, so the map is read-only.
    """
    lines: dict[str, list[str]] = {}
    other: list[str] = []
    name = None  # type: str | None
    for line in text.removesuffix("\n").split("\n") if text else ():
        sha, space, ref = line.partition(" ")
        if space and _SHA.fullmatch(sha):
            name = ref
            lines.setdefault(name, []).append(line)
        elif name is not None and line[:1] == "^" and _SHA.fullmatch(line[1:]):
            lines[name].append(line)
        else:
            name = None
            other.append(line)
    return PackedRefs(types.MappingProxyType({k: tuple(v) for k, v in lines.items()}), tuple(other))


def _repo(folder: str | None, why: str | None) -> tuple[str, str, str] | None:
    """Return where a folder's repo and its git folders are, or None when git's files don't settle it.

    They're (the work tree's top, this checkout's git folder, the repo's shared one).
    """
    if not folder:
        return None
    here = path_on_disk(os.path.realpath(folder), why)
    if not here or ".git" in here.split(os.sep):
        return None  # not there (a worktree removed with its chat still open), or inside a git folder
    top = _top(here, why)
    dirs = find_git_dirs(top, why) if top else None
    if not (top and dirs):
        return None
    gitdir, common = (os.path.realpath(d) for d in dirs)
    if not (_shaped(top, gitdir, common, why) and _plain(top, gitdir, common, why)):
        return None  # not the plain shape git's files are read in here, or a repo git reads otherwise
    return top, gitdir, common


def _shaped(top: str, gitdir: str, common: str, why: str | None) -> bool:
    """Whether a checkout has the plain layout these files are read in.

    That's a `.git` folder, or a `.git` file of exactly `gitdir: <path>` (git refuses any other); a HEAD file
    that isn't a link; and a shared git folder with its objects and refs (git keeps looking up past a `.git`
    without them).
    """
    dot = reads.at(top, why)
    if dot.isfile(".git") and not re.fullmatch(r"gitdir: [^\n]+\n?", _text(top, ".git", why) or ""):
        return False
    g, c = reads.at(gitdir, why), reads.at(common, why)
    return g.isfile("HEAD") and not g.islink("HEAD") and c.isdir("objects") and c.isdir("refs")


def path_on_disk(path: str, why: str | None) -> str | None:
    """Return a folder's path as the disk spells it, or None when that can't be told.

    Links are followed, and on a Mac's case-insensitive disk `code/App` typed as `code/app` is `code/App`, as git's
    getcwd says it. None: it isn't a folder (any more), or Shabash may not open it.
    """
    place = reads.at(path, why)
    if not place.isdir():
        return None
    import fcntl  # lazy: start-up

    get = getattr(fcntl, "F_GETPATH", None)  # macOS: the path of an open file, from the file system
    if get is None:
        return os.path.realpath(path)  # elsewhere the disk is case-sensitive, and realpath is the path
    try:
        fd = place.os_open(os.O_RDONLY)
    except OSError:
        return None
    try:
        return os.fsdecode(fcntl.fcntl(fd, get, bytes(1024)).rstrip(b"\0"))
    except OSError:
        return None
    finally:
        os.close(fd)


def _top(here: str, why: str | None) -> str | None:
    """Return the nearest folder at or above this one that holds a .git, or None.

    It's looked for as git looks (_walk).
    """
    found = _walk(here, why)
    return found or None


def is_outside_git(folder: str | None, why: str | None) -> bool:
    """Whether git would say a folder is in no repo at all.

    It's there, and no .git or git folder is at or above it on its disk (git stops looking at a disk's edge). A folder
    with no git (research, writing) needs no git asked.
    """
    here = path_on_disk(os.path.realpath(folder), why) if folder else None
    return here is not None and ".git" not in here.split(os.sep) and _walk(here, why) == ""


def _walk(here: str, why: str | None) -> str | None:
    """Look up from a folder, as git does, for the nearest folder that holds a .git.

    "" when there's none up to the top of the disk the folder is on; None for a git folder on the way (a bare repo,
    which git answers as one) or a folder that can't be looked at.
    """
    tried: list[str] = []
    top, out = here, None
    try:
        disk = reads.at(here, why).stat().st_dev
        while True:
            place = reads.at(top, why)
            names = [os.path.relpath(os.path.join(top, f), here) for f in (".git", "HEAD", "objects", "refs")]
            tried += names
            if place.lexists(".git"):
                out = top
                break
            if place.isfile("HEAD") and place.isdir("objects") and place.isdir("refs"):
                break  # a git folder: git answers there as one
            up = os.path.dirname(top)
            if up == top or reads.at(up, why).stat().st_dev != disk:
                out = ""
                break
            top = up
    except OSError:
        out = None
    reads.at(here, why).looked(tried)
    return out


def _plain(top: str, gitdir: str, common: str, why: str | None) -> bool:
    """Whether a repo is the person's own, with settings that let git's files be read plainly.

    Its settings must leave git reading it as these files are read: git's answer is then the files' answer.
    """
    try:
        if any(reads.at(d, why).stat().st_uid != os.getuid() for d in (top, gitdir, common)):
            return False  # someone else's: git refuses it unless told it's safe (safe.directory)
    except OSError:
        return False
    for d, f in ((common, "config"), (gitdir, "config.worktree")):
        text = _text(d, f, why)
        if text is None:
            if f == "config":
                return False
            continue
        if not _reads_plainly(text):
            return False
    return True


@functools.lru_cache(maxsize=8)
def _reads_plainly(text: str) -> bool:
    """Whether a config file's settings read as git would and leave its files plain.

    Worked out once per content.
    """
    settings = _settings(text)
    return settings is not None and _reads_as_files(settings)


def remote_url(folder: str | None, remote: str, why: str | None) -> str | None:
    """Return a remote's URL as the repo's config file says it, or None when git's files don't settle it.

    The repo is the one folder is in, and the URL is `[remote "<remote>"]`'s `url`, the value git's `remote
    set-url` writes: what git was told, before any `insteadOf` rewrites it. None for no repo they settle
    (_repo), a URL quoted, commented or given more than once, or one set in a worktree's own config.
    """
    dirs = _repo(folder, why)
    if not dirs:
        return None
    _, gitdir, common = dirs
    section = f'remote "{remote}"'
    worktree = _settings(_text(gitdir, "config.worktree", why) or "", lower=False) or ()
    if any(s == section for s, _, _ in worktree):
        return None  # this checkout's own settings name the remote: git reads both files, so git is asked
    settings = _settings(_text(common, "config", why) or "", lower=False) or ()
    urls = [v for s, k, v in settings if s == section and k == "url"]
    if len(urls) != 1 or not urls[0] or any(c in urls[0] for c in '"#;'):
        return None
    return urls[0]


@functools.lru_cache(maxsize=8)
def _settings(text: str, lower: bool = True) -> tuple[tuple[str, str, str], ...] | None:
    """List the settings in a git config file, or None when a line can't be read as git would.

    Each is (section, key, value), sections and keys lowercased (`[remote "origin"]` is `remote "origin"`),
    values too unless lower is False. Read once per content (a long config takes milliseconds, asked on each
    lookup), so it's a tuple: every caller shares it.
    """
    out: list[tuple[str, str, str]] = []
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("["):
            if not line.endswith("]"):
                return None
            section = line[1:-1].strip()
            name, _, sub = section.partition(" ")
            section = name.lower() + (" " + sub if sub else "")
            continue
        if line.endswith("\\"):
            return None  # a value continued on the next line
        key, eq, value = line.partition("=")
        value = value.strip() if eq else ""
        out.append((section, key.strip().lower(), value.lower() if lower else value))
    return tuple(out)


def _reads_as_files(settings: tuple[tuple[str, str, str], ...]) -> bool:
    """Whether nothing in these settings moves the work tree or changes how git reads the repo's files."""
    for section, key, value in settings:
        if section.startswith(("include", "includeif")):
            return False  # settings from another file
        if section == "core" and key in ("worktree", "bare", "repositoryformatversion"):
            # only these exact spellings are read here: any other (bare = 2, a comment after it) is git's to read
            if key == "worktree" or value not in {"bare": ("false",), "repositoryformatversion": ("0", "1")}[key]:
                return False
        if section == "extensions" and key not in _KNOWN:
            return False  # reftable (refstorage) or one git may not know
    return True


def _head(gitdir: str, common: str, why: str | None) -> tuple[str | None] | None:
    """Return the branch checked out, or None when HEAD doesn't settle it as git would.

    It's in a tuple of one: (the branch,), or (None,) when detached.
    """
    head = (_text(gitdir, "HEAD", why) or "").strip()
    if head.startswith(_HEAD_REF):
        branch = head[len(_HEAD_REF) :]
        if not branch or _ref(common, "refs/heads/" + branch, why) is not True:
            return None  # a branch with no commit yet, or a ref git reads differently
        return (branch,) if not _ambiguous(gitdir, common, branch, why) else None
    if _SHA.fullmatch(head):
        return (None,)  # a commit: detached
    return None


def _ambiguous(gitdir: str, common: str, branch: str, why: str | None) -> bool:
    """Whether something else in the repo shares a branch's name, so git would spell it out longer.

    Git then says `heads/<name>`: another ref or a file in the git folder has its name.
    """
    for d in (gitdir, common):
        if reads.at(d, why).lexists(branch):
            return True  # a file of git's by that name (a branch called ORIG_HEAD, say)
    for ref in (f"refs/{branch}", f"refs/tags/{branch}", f"refs/remotes/{branch}", f"refs/remotes/{branch}/HEAD"):
        if _ref(common, ref, why) is not False:
            return True
    return False


def _ref(common: str, ref: str, why: str | None) -> bool | None:
    """Whether a ref names a commit, or None when its file isn't one.

    True for its own file, or its line in packed-refs; False when it has neither; None for a file that's empty,
    or itself a `ref:`.
    """
    place = reads.at(common, why)
    if place.lexists(ref) and not place.isdir(ref):  # a folder by that name (refs/remotes/origin) isn't the ref
        if place.islink(ref):
            return None
        text = _text(common, ref, why)
        return True if text is not None and _SHA.fullmatch(text.strip()) else None
    return ref in packed_refs(_text(common, "packed-refs", why) or "").lines


def find_git_dirs(path: str | None, why: str | None) -> tuple[str, str] | None:
    """Return a checkout's git folder and its repo's shared one, or None when there's no checkout here.

    They're (this checkout's git dir, the repo's common git dir), and None is for a path that isn't the top of a
    checkout.

    Recorded as git's (reads.py): a look at .git, and the read of its pointer file in a worktree. The paths as git's
    files spell them (normalised, links not followed): gitstate's fingerprint and watch are keyed by them.
    """
    own = _own_gitdir(path, why)
    if own is None:
        return None
    gd, pointer = own
    return (gd, common_dir(gd, why)) if pointer else (gd, gd)


def _own_gitdir(path: str | None, why: str | None) -> tuple[str, bool] | None:
    """Return a checkout's own git folder and whether it's a worktree's, or None when it isn't a checkout.

    A worktree's .git is a pointer file (a second checkout). None when path isn't the top of a checkout. Reads
    only path's own .git.
    """
    git = reads.at(os.path.join(path or "", ".git"), why)
    g = git.path
    if git.isdir():
        git.looked()
        return g, False
    if not git.isfile():
        git.looked()  # no .git here: not the top of a checkout, nothing read
        return None
    try:
        with git.open_text() as fh:
            line = fh.read(4096).strip()
    except OSError:
        return None  # gone since it was looked at: not the top of a checkout
    if not line.startswith("gitdir:"):
        return None
    return os.path.normpath(os.path.join(path or "", line[7:].strip())), True


def common_dir(gd: str, why: str | None) -> str:
    """The repo's common git dir for a second checkout's own git dir: its commondir file says where."""
    try:
        with reads.open_text(os.path.join(gd, "commondir"), why) as fh:
            return os.path.normpath(os.path.join(gd, fh.read().strip()))
    except OSError:
        return gd  # no commondir: the checkout's own git dir is the common one


def main_checkout(top: str, why: str | None, allowed: Callable[[str], bool]) -> str:
    """Return the repo's main checkout for a checkout of it, or the same folder when there's none to name.

    Links are resolved: a second checkout of it (a git worktree, which Claude makes when two chats work in one
    repo) answers with the folder its shared git folder is in; any other, itself. Where the person's own choices
    for a repo are kept (repochoices.py), so every checkout of it has them. allowed: whether the person ticked a
    folder. The main checkout's git folder is read only when it is; else top. top itself must be one they
    ticked: its .git is read.
    """
    own = _own_gitdir(top, why)
    if own is None or not own[1]:
        return top
    gd = own[0]  # git spells it <main checkout>/.git/worktrees/<name>
    shared = os.path.dirname(os.path.dirname(gd))
    if os.path.basename(os.path.dirname(gd)) != "worktrees" or os.path.basename(shared) != ".git":
        return top  # its git folder isn't in a checkout's .git: no main checkout to name
    main = os.path.dirname(shared)
    if not allowed(main) or common_dir(gd, why) != shared:
        return top
    return os.path.realpath(main)


def head_of(remote: str, git: Callable[..., str | None]) -> str | None:
    """Return the repo's default branch as git's copy of a remote's HEAD names it, or None.

    That copy is refs/remotes/<remote>/HEAD, which clone and fetch take from the remote. It's None too when the branch
    it names is gone: after a rename on GitHub, a pruning fetch removes the old branch and leaves HEAD naming it. Every
    reader asks here, so a stale name never stands for the default. git runs git in the repo, the caller's way, and
    gives None or "" for no answer.
    """
    ref = f"refs/remotes/{remote}/HEAD"
    name = (git("symbolic-ref", "-q", ref) or "").strip().removeprefix(f"refs/remotes/{remote}/")
    return name if name and git("rev-parse", "-q", "--verify", ref) else None


def remote_head(common: str, remote: str, why: str | None) -> str | None:
    """Return the repo's default branch as its remote names it, or None when git's files don't say.

    It's head_of's answer read from git's own files: the branch refs/remotes/<remote>/HEAD names, in the checkout's
    common git folder (find's third part).

    None when the file isn't there, doesn't read as a symbolic ref, or names a branch that's gone (it has neither a
    file of its own nor a packed-refs line).
    """
    ref = (_text(common, f"refs/remotes/{remote}/HEAD", why) or "").strip()
    pre = f"ref: refs/remotes/{remote}/"
    if not ref.startswith(pre) or ref == pre:
        return None
    target = ref.removeprefix("ref: ")
    packed = (_text(common, "packed-refs", why) or "").splitlines()
    there = _text(common, target, why) is not None or any(x.split(" ")[-1] == target for x in packed)
    return ref.removeprefix(pre) if there else None


def _text(d: str, f: str, why: str | None) -> str | None:
    """One of git's files, whole, as text, or None when it isn't there or doesn't read.

    Whole, as git reads it: a repo with many branches has a config and packed-refs of hundreds of KB, and a setting
    or ref past a cut would be judged absent.
    """
    try:
        with reads.at(d, why).open_text(f) as fh:
            text: str = fh.read()
    except (OSError, UnicodeDecodeError):
        return None
    return text
