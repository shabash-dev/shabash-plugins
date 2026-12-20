"""The lines a change adds that take a known shortcut.

Shabash judges only what a
change adds, never the code already there, so a repo is held only to not getting worse: a typed file stays typed and
an untyped one is never asked for types, since each shape below only appears in code that already has the thing it
weakens (an ignore comment for the type checker only means something where one runs).

Read from a unified diff (git's, a/ and b/ prefixes, file names unquoted), each added line by its file's language,
from the file's name alone. A line the same change also removes, word for word, was moved, not added, and isn't
counted. Written for the design eval to count shortcuts in a run's diff (tools/design_eval/run.py, which reads it) and
for the hold before a commit, which doesn't yet. Standard library only: it runs in a hook."""

from __future__ import annotations

import os, re
from typing import Iterator, NamedTuple

import fixcheck  # its diff reading, test files and dropped errors: the fix check asks about the same lines

LINE_CHARS = 2_000  # the most of one added line looked at

PY = (".py", ".pyi")
TS = (".ts", ".tsx", ".mts", ".cts")
JS = (".js", ".jsx", ".mjs", ".cjs") + TS

# a checker told to look away, in any language (tools/shortcuts.py reads this one over Shabash's own code too)
SILENCED = re.compile(
    # not a shortcut: the pattern that finds one
    r"#\s*(?:noqa|type:\s*ignore|pyright:\s*ignore)\b|eslint-disable|@ts-(?:ignore|expect-error|nocheck)"
)
ANY_PY = re.compile(r"(?:[:\[,|(=]|->)\s*Any\b|\bAny\s*[\],|)]")  # Any where a type goes, not the word in a sentence
ANY_TS = re.compile(r":\s*any\b|\bas\s+any\b|<any>|\bany\[\]")
CAST_PY = re.compile(
    r"\btyping\.cast\(|(?<![.\w])(?<!def )cast\("
)  # typing's cast, not a method or function of that name
CAST_TS = re.compile(r"\bas\s+unknown\s+as\b")
ASSERT_PY = re.compile(r"^\s*assert\b")
# a pause or a poll, never a limit: a sleep, setInterval, a Promise that only waits out a setTimeout
PAUSE_PY = re.compile(r"(?<!def )\b(?:time\.|asyncio\.)?sleep\(")  # a call, not a function of that name
# not a shortcut: the pattern that finds one
PAUSE_JS = re.compile(r"\bsetInterval\(|new\s+Promise\(\s*(?:\(\s*\w+\s*\)|\w+)\s*=>\s*setTimeout\(")


class Added(NamedTuple):
    path: str
    line: int
    text: str
    prev: str  # the added line just before it in the same hunk, "" when there's none


class Found(NamedTuple):
    path: str
    line: int
    kind: str  # a key of KINDS


# each kind: what a person reads when one is found, and the fix
KINDS: dict[str, str] = {
    "any": "a loose `Any` or `any` type: read the value into its real shape where it comes in",
    "cast": "a cast that tells the type checker to trust it: check the value's shape instead",
    "silenced": "a checker told to look away: fix what it reports",
    "assert": "an `assert` outside tests, which Python drops under -O: raise a named error",
    "swallowed": "an error caught and dropped: catch only the failure you expect and say what happens instead",
    "sleep": "a sleep or poll: wait on the event that ends it",
}


def names_only(code: str) -> bool:
    """Whether a line of code is only names and commas, as in a long import's list.

    Such as `    Any,`: no type is used on it.
    """
    words = code.strip().rstrip(")").replace(",", " ").split()
    return bool(words) and all(w.isidentifier() for w in words)


def kind_of(a: Added) -> str | None:
    """Return the shortcut one added line takes, or None when it takes none.

    It's judged in its file, by the file's language.

    A test file may assert and sleep; a comment line counts only for a silenced checker, which lives in comments.
    """
    ext = os.path.splitext(a.path)[1].lower()
    if ext not in PY and ext not in JS:
        return None
    if SILENCED.search(a.text):
        return "silenced"
    if fixcheck.COMMENT.match(a.text):
        return None
    test = bool(fixcheck.TEST_FILE.search(a.path))
    if any(k == "dropped" for k, _ in fixcheck.hides(a.text, a.prev)):
        return "swallowed"
    # the code with each string, number and constant made a blank (fixcheck's literals): a word in a message isn't a type
    code = fixcheck.LITERAL.sub("_", a.text)
    if ext in PY:
        code = code.split("#", 1)[0]
        if code.strip().startswith(("import ", "from ")):
            return None
        if ANY_PY.search(code) and not names_only(code):
            return "any"
        if CAST_PY.search(code):
            return "cast"
        if not test and ASSERT_PY.match(code):
            return "assert"
        if not test and PAUSE_PY.search(code):
            return "sleep"
        return None
    code = re.sub(r"//.*$", "", code)
    if ext in TS and ANY_TS.search(code):
        return "any"
    if ext in TS and CAST_TS.search(code):
        return "cast"
    if not test and PAUSE_JS.search(code):
        return "sleep"
    return None


def changed(diff: str) -> tuple[list[Added], set[tuple[str, str]]]:
    """Read a diff into its added lines and its removed ones.

    Each added line has its file, new line number and the added line before it, and each removed line's stripped
    text has the removed line before it in its hunk.

    File headers are read only between `diff --git` and its first hunk, so an added line that starts `++ ` isn't one.
    """
    added: list[Added] = []
    removed: set[tuple[str, str]] = set()
    path, at, header, prev, gone = "", 0, False, "", ""
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path, header = "", True
            continue
        if header:
            if line.startswith("+++ "):
                path = fixcheck.new_path(line)
            hunk = fixcheck.HUNK.match(line)
            if hunk:
                header, at, prev, gone = False, int(hunk.group(1)), "", ""
            continue
        hunk = fixcheck.HUNK.match(line)
        if hunk:
            at, prev, gone = int(hunk.group(1)), "", ""
        elif line.startswith("+") and path:
            text = line[1 : LINE_CHARS + 1]
            added.append(Added(os.path.normpath(path), at, text, prev))
            at, prev = at + 1, text
        elif line.startswith("-"):
            text = line[1 : LINE_CHARS + 1].strip()
            removed.add((gone, text))
            gone = text
        elif line.startswith(" "):
            at, prev, gone = at + 1, "", ""
    return added, removed


def found(diff: str) -> Iterator[Found]:
    """Yield each added line of a diff that takes a shortcut, in order.

    A line moved within the change isn't one.

    A dropped error found on Python's `pass` is named at its `except`, one line up, and was moved only if that
    `except` and `pass` were removed together: a `pass` alone is in too many places to say.
    """
    added, removed = changed(diff)
    texts = {t for _, t in removed}
    for a in added:
        k = kind_of(a)
        if not k:
            continue
        two_lines = k == "swallowed" and bool(fixcheck.PASS_PY.match(a.text))
        moved = (a.prev.strip(), a.text.strip()) in removed if two_lines else a.text.strip() in texts
        if not moved:
            yield Found(a.path, a.line - (1 if two_lines else 0), k)
