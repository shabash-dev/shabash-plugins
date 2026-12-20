"""Hold a commit with a key in it before it's made.

This is E11, a P0.

Before an agent's `git commit` in a folder the person ticked, the lines that commit adds are read on this Mac, only to
look for a known key's shape (KEY_SHAPE): an API key's or token's prefix and length, or a private key's block with its
key under it. One found refuses the commit, naming its file and line and the kind of key by its public prefix (`ghp_`,
`sk-`), never any of the key. Nothing read is kept or sent; each read is recorded (reads.py, reason key-check), as the
privacy report shows.

What the commit adds, read as git will commit it (the commit's own words, from the parse commitchecks.commit_of
makes, `bash -c` included): its staged lines (`git diff --cached`); with -a or --all, which stage tracked changes
themselves, `git diff HEAD`; with paths named (`git commit x.ts`, which commits those files as they are), `git diff
HEAD -- <paths>`, and with -i, the staged lines too. While a merge is being finished (`git rev-parse --verify
MERGE_HEAD`), the same diffs are taken against the branch merged in too, and only lines new against both count. The diff is asked for in one shape whatever the person's git
settings say: no outside diff program, no textconv, a/ and b/ prefixes, file names unquoted.

Only known shapes, each with its length: a commit's added lines carry hashes and checksums (a lockfile's) that a match
on any long run of letters would hold every day, where rulesmap.KEYISH, reading instruction files, can afford it. An
`sk-` key has a digit and a capital in it (a kebab-case name like `sk-loading-spinner` has neither), and a private key
block's header counts only with its key on the next added line (a parser's constant has none). A line that says it's
an example (a test's fake token, AWS's documented AKIAIOSFODNN7EXAMPLE) isn't held: P0 has no way past, so a fixture
must be able to say what it is. A line past LINE_CHARS, or output past READ_BYTES, is read up to there: a backstop,
not a scanner. git failing or not answering in time lets the commit go, written down (agentio.trace), as Shabash's
other holds do.
"""

from __future__ import annotations

import os, re

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Iterator

    from rulebook import Said, Yes
    from session_types import Event

READ_BYTES = 2_000_000  # the most of a commit's diff read: a key past it isn't looked for
LINE_CHARS = 2_000  # the most of one added line looked at
GIT_SECONDS = 2.0  # Claude Code gives a hook 5 seconds; the diff is one local git call
KEY_SHAPE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{20,}|sk_live_[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|sbp_[a-f0-9]{30,}|xox[bpas]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
PREFIX = re.compile(r"sk_live_|sk-|gh[pousr]_|github_pat_|sbp_|xox[bpas]-|AKIA")  # the public part a refusal names
BLOCK_BODY = re.compile(r"^[A-Za-z0-9+/=]{40,}$")  # the line under a private key block's header: its key
EXAMPLE = re.compile(r"\b(?:example|fake|dummy)\b(?![.@])", re.I)  # a line that says its key isn't real (not a URL)
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
VALUED = set("mFCct")  # git commit's short flags that take a value: an "a" after one is part of the value (-ma)
VALUED_LONG = {"--message", "--file", "--reuse-message", "--reedit-message", "--template", "--author", "--date"}
VALUED_LONG |= {"--cleanup", "--fixup", "--squash", "--trailer", "--pathspec-from-file"}


def added(e: Event, home: str, cmd: str) -> tuple[list[str], str] | None:
    """Return a commit command's words and the lines it would add, or None when there's nothing to check.

    The words are the `git commit` command's and the lines are as git shows them, read once for every check of a
    commit (this one, and qualitygate's for shortcuts).

    None for no commit, or a folder the person didn't tick, where nothing is read.
    """
    import chat_place, commitchecks

    got = commitchecks.commit_of(cmd, str(e.get("cwd") or ""))
    if got is None or not chat_place.repo_at(got[0], home):
        return None
    folder, words = got
    return words, diff(folder, *what_it_adds(words))


def held(yes: Yes, got: tuple[list[str], str]) -> Said | None:
    """Refuse a commit when a line it adds looks like a key, or return None.

    It takes got, the command's words and the lines it adds (added).
    """
    found = first_key(got[1])
    if not found:
        return None
    path, line, kind = found
    return yes.refuse(
        f"`{path}` line {line} looks like {kind}: keys stay out of code and commits. Move it to the repo's env file or "
        "secrets store, then commit again."
    )


def what_it_adds(words: list[str]) -> tuple[bool, list[str], bool, bool]:
    """Read from a commit command which changes it takes in and whether it replaces the last commit.

    It gives (whether the commit stages tracked changes itself, -a/--all; the paths it names; whether -i adds
    the staged lines to them; whether it replaces the last commit, --amend) from a `git commit` command's words.
    """
    rest = words[words.index("commit") + 1 :] if "commit" in words else []
    stages_all, include, amend, paths, i = False, False, False, [], 0
    while i < len(rest):
        w = rest[i]
        if w == "--":
            paths += rest[i + 1 :]
            break
        if w in ("-a", "--all"):
            stages_all = True
        elif w in ("-i", "--include"):
            include = True
        elif w == "--amend":
            amend = True
        elif w.startswith("--"):
            i += 1 if w in VALUED_LONG else 0  # its value is the next word; --x=y carries its own
        elif w.startswith("-") and len(w) > 1:
            for n, ch in enumerate(w[1:]):
                if ch == "a":
                    stages_all = True
                elif ch == "i":
                    include = True
                elif ch in VALUED:
                    i += 1 if n == len(w) - 2 else 0  # last in the cluster: its value is the next word (-am "msg")
                    break  # else the rest of the cluster is its value (-ma)
        else:
            paths.append(w)
        i += 1
    return stages_all, paths, include, amend


def diff(folder: str, stages_all: bool, paths: list[str], include: bool, amend: bool = False) -> str:
    """Return the lines this commit would add, or nothing when git can't answer.

    They're as git shows them in one fixed shape, up to READ_BYTES; "" when git can't answer (written down).

    An amend's commit replaces the last one, so its lines are those against that commit's parent: the last commit's
    own lines are in it again, so `git commit --amend -C HEAD` can't pass a key the commit it replaces had. A repo's
    first commit, or an amend of it, has no commit before it: its lines are read against git's empty tree, so every
    line it adds counts and a first commit's keys are read too.
    """
    import agentio, programpaths, programruns, subprocess

    shape = ["-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]
    git = [programpaths.require_program("git"), "-c", "core.quotePath=false", "-C", folder]
    try:
        base = _base(git, "HEAD^" if amend else "HEAD")
    except (OSError, subprocess.TimeoutExpired) as err:  # no git, or it hung: the commit goes on, written down
        agentio.trace(f"keygate: {type(err).__name__}")
        return ""
    if base is None:
        return ""
    asks = (
        [["diff", base, *shape, "--", *paths]] + ([["diff", "--cached", base, *shape]] if include else [])
        if paths
        else [["diff", base, *shape] if stages_all else ["diff", "--cached", base, *shape]]
    )
    out = []
    for ask in asks:
        try:
            done = programruns.run_captured([*git, *ask], "key-check", GIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as err:  # no git, or it hung: the commit goes on, written down
            agentio.trace(f"keygate: {type(err).__name__}")
            return ""
        if done.returncode != 0:  # what git said, written down
            agentio.trace(f"keygate: git diff exited {done.returncode}")
            return ""
        out.append(done.stdout)
    text = "".join(out)
    theirs = _merged_side(git, asks, base)
    return (own_lines(text, theirs) if theirs is not None else text)[:READ_BYTES]


def _base(git: list[str], name: str) -> str | None:
    """Return the commit a diff is taken against, or git's empty tree when there's no such commit.

    It's name when that resolves to a commit. The empty tree is for no commit yet, or the first one amended, so
    every line counts as added. None, written down, when git can't name the empty tree.
    """
    import agentio, programruns

    done = programruns.run_captured([*git, "rev-parse", "-q", "--verify", name + "^{commit}"], "key-check", GIT_SECONDS)
    if done.returncode == 0:
        return name
    empty = programruns.run_captured([*git, "hash-object", "-t", "tree", "/dev/null"], "key-check", GIT_SECONDS)
    if empty.returncode != 0:
        agentio.trace(f"keygate: git hash-object exited {empty.returncode}")
        return None
    return empty.stdout.strip()


def _merged_side(git: list[str], asks: list[list[str]], base: str) -> str | None:
    """Return the commit's diffs taken against the branch being merged in, or None with no merge underway.

    Git is finishing a merge while MERGE_HEAD resolves. The added lines are the result's lines that branch
    doesn't have. None too when git can't answer (written down), so the commit is read as before.

    A merge's own lines are those new against both parents, as git's combined diff shows them: without this, every
    line the merged branch brought reads as the commit's own, and a merge of main is held for lines main already has.
    """
    import agentio, programruns, subprocess

    try:
        head = programruns.run_captured([*git, "rev-parse", "-q", "--verify", "MERGE_HEAD"], "key-check", GIT_SECONDS)
        if head.returncode != 0:
            return None  # no merge underway: git says so by exiting non-zero, with nothing printed
        other = head.stdout.strip()
        out = []
        for ask in asks:  # each diff of the commit's lines, against the merged branch in place of this one
            at = ask.index(base)  # the commit the diff is against: the merged branch's in its place
            done = programruns.run_captured([*git, *ask[:at], other, *ask[at + 1 :]], "key-check", GIT_SECONDS)
            if done.returncode != 0:
                agentio.trace(f"keygate: git diff against the merged branch exited {done.returncode}")
                return None
            out.append(done.stdout)
    except (OSError, subprocess.TimeoutExpired) as err:
        agentio.trace(f"keygate: {type(err).__name__} reading the merged branch")
        return None
    return "".join(out)


def _walk(text: str, keepends: bool = False) -> Iterator[tuple[str, str, int]]:
    """Yield each line of a diff with its file and, for an added line, its line number in the result.

    The number is 0 for any other line.

    File headers are read only between `diff --git` and its first hunk.
    """
    import fixcheck

    path, at, header = "", 0, False
    for line in text.splitlines(keepends):
        n = 0
        if line.startswith("diff --git "):
            path, header = "", True
        elif header:
            if line.startswith("+++ "):
                path = fixcheck.new_path(line)
            if hunk := HUNK.match(line):
                header, at = False, int(hunk.group(1))
        elif hunk := HUNK.match(line):
            at = int(hunk.group(1))
        elif line.startswith("+"):
            n, at = at, at + 1
        yield line, path, n


def added_at(text: str) -> set[tuple[str, int]]:
    """Return the file and line number in the result of each line a diff shows added."""
    return {(path, n) for _, path, n in _walk(text) if n}


def own_lines(text: str, theirs: str) -> str:
    """Leave out of a merge commit's diff the added lines the merged branch already has.

    The commit's diff against this branch is text, and theirs is its diff against the merged branch: an added
    line not added in theirs is left out, and a hunk header put back before the next line kept. So every check
    reads the merge's own lines alone, at their own line numbers, in the same shape.
    """
    new = added_at(theirs)
    out, dropped = [], False
    for line, path, n in _walk(text, keepends=True):
        if not n:
            dropped = dropped and not HUNK.match(line)
        elif (path, n) not in new:
            dropped = True
            continue
        elif dropped:  # lines were left out above it in this hunk: say where this one is
            out.append(f"@@ -0,0 +{n} @@\n")
            dropped = False
        out.append(line)
    return "".join(out)


def first_key(text: str) -> tuple[str, int, str] | None:
    """Return where the first added line shaped like a key is and what kind it is, or None.

    It's (the file, its line number, what kind of key).

    File headers are read only in a file's header lines (after `diff --git`, before its first hunk), so an added line
    that starts `++ ` isn't one.
    """
    path, at, header = "", 0, False
    block: tuple[str, int, str] | None = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            path, header, block = "", True, None
            continue
        if header:
            if line.startswith("+++ "):
                name = line[4:].split("\t", 1)[0]
                path = name[2:] if name.startswith("b/") else ""  # /dev/null: a file the commit deletes
            hunk = HUNK.match(line)
            if hunk:
                header, at = False, int(hunk.group(1))
            continue
        hunk = HUNK.match(line)
        if hunk:
            at, block = int(hunk.group(1)), None
            continue
        if not line.startswith("+") or not path:
            continue
        added = line[1 : LINE_CHARS + 1]
        if block is not None:  # a private key block's header was the line before: it counts with its key under it
            if BLOCK_BODY.match(added.strip()):
                return block
            block = None
        m = KEY_SHAPE.search(added)
        if m and not EXAMPLE.search(added) and "EXAMPLE" not in m.group(0).upper():
            key = m.group(0)
            if key.startswith("-----BEGIN"):
                block = (os.path.normpath(path), at, "a private key")
            elif not key.startswith("sk-") or (re.search(r"\d", key) and re.search(r"[A-Z]", key)):
                p = PREFIX.match(key)
                return os.path.normpath(path), at, f"a key (`{p.group(0) if p else key[:3]}…`)"
        at += 1
    return None
