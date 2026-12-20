"""Find shortcuts in added code, and check what a task's plan says it read and reuses.

The shortcuts are patterns over an added line where a principle applies: a match made by a guess (a commit's
message, names or titles compared, a similarity score, a time window, an id built from a name) and one value
kept of many (the first, the top few, the biggest). Over the whole repo it's tools/shortcuts.py that reads
them (ENGINEERING.md §1); a recorded thread's plan names its design and its checks itself
(threadrecord.PLAN_NEEDS), so no tick of its list asks about them.

And the ids of the sections a thread's plan may say it read (section_ids, for thread_calls), and which helpers a
plan's `reuses` names that its repo hasn't got (not_in_repo, a `git grep` by name).

What each guards against: commits matched to GitHub's by their message cover for copies pushed under new hashes
instead of pushing the one commit; a chat filed under the first folder it ran in and cut to its top branches drops
the branch its PR was made on.

Hook-only: imports nothing outside the standard library but the modules the hooks carry (fixcheck, docsread, reads).
"""

from __future__ import annotations

import re

import docsread, fixcheck, programruns  # reads: the git it runs, and why (a copy of the engine's)


# ---------- a match made by a guess where an ID exists ----------

TEXT = r"(subject|title|message|msg|summary|label|name|body|description)s?"
# each kind of guess and its pattern over an added line, matched without regard to case
GUESS_PATTERNS = {
    # a commit's message or subject read from git, to match on
    # not a shortcut: the pattern that finds one
    "message": r"--(format|pretty)=\S*%[sBb](?![a-z])|--grep\b|%\((subject|contents|body)\)",
    # not a shortcut: the pattern that finds a similarity match
    "similar": r"\b(difflib|SequenceMatcher|get_close_matches|fuzzywuzzy|rapidfuzz|levenshtein|jaro\w*|fuzz\.\w+)\b",
    # two names, titles or messages compared, or one used to look another up
    "text": rf"\b{TEXT}\b[\]'\")]*(\.\w+\(\))*\s*(==|===|!=|!==|\bin\b|\bnot in\b)\s*[^=\n]{{0,40}}\b{TEXT}\b|"
    rf"\bby_{TEXT}\b|\{{\s*\w+(\[[\"']{TEXT}[\"']\]|\.{TEXT})\s*:",
    # two times said to be the same thing because they're close
    "window": r"\babs\([^)]*\b\w*(time|ts|date|stamp|mtime|ctime|created|updated|at)\w*\b[^)]*\)\s*<=?",
    # an id or key built from a name, such as a thread id made from a slug of the task's name to find its row
    "slug": r"\b(?:\w*_)?(?:t?id|key)s?\b[^\n=]*(?<![!<>=])=(?!=)[^\n]*\bslug\w*\(|f[\"'][^\"'\n]*\{[^}\n]*\bslug\w*\(",
}
# one value kept of many, which later steps then treat as the fact (a chat filed under the first folder it ran in, cut
# to its top branches, given the one thread it spent longest on, drops a PR's branch). Case matters
KEPT_PATTERNS = {
    # a stored field that keeps its first value while later records say otherwise. A literal on the right (`x = x
    # || {}`, `port ??= 3000`) sets up a default; one that takes its value from another record is the shortcut
    "first": r"(\b\w+(?:\[[^\]]+\]|\.\w+)+)\s*(?:=\s*\1\s+(?:or|\|\||\?\?)\s+|\?\?=\s*)"
    r"(?!\s*(?:[\[{\d'\"`]|(?:true|false|None|null|undefined)\b))",
    "top": r"\bmost_common\(\s*\d",
    "biggest": r"\b(?:max|min)\((?:[^()]|\([^()]*\))*\bkey\s*=|"
    r"\bsorted\((?:[^()]|\([^()]*\))*\bkey\s*=(?:[^()]|\([^()]*\))*\)\s*\[\s*(?:0|-1|:\s*\d+)\s*\]",
}
GUESSES = [(k, re.compile(p, re.I)) for k, p in GUESS_PATTERNS.items()] + [
    (k, re.compile(p)) for k, p in KEPT_PATTERNS.items()
]


def statement(lines: list[str], i: int) -> str:
    """Join a line with the ones after it until its brackets close.

    It starts at line i and takes 6 lines at most, so a sort the formatter broke over lines (`sorted(` ...
    `)[:3]`) is read as one. Also read by tools/shortcuts.py.
    """
    text, depth = "", 0
    for j in range(i, min(i + 6, len(lines))):
        text += (" " if text else "") + lines[j].strip()
        depth += sum(lines[j].count(c) for c in "([{") - sum(lines[j].count(c) for c in ")]}")
        if depth <= 0:
            break
    return text


def guesses(diff: str) -> list[tuple[str, int, str]]:
    """List the added code lines that match things by a guess or keep one value of many.

    Each is (path, line, kind), from a unified diff, first per file and kind; a test or a comment isn't read.
    kind is a key of GUESS_PATTERNS or KEPT_PATTERNS.

    A sort the formatter broke over lines is read with the added lines after it.
    """
    out: list[tuple[str, int, str]] = []
    seen: set[tuple[str, str]] = set()
    path, line = "", 0
    rows = diff.splitlines()
    for i, raw in enumerate(rows):
        if raw.startswith("+++ "):
            path = fixcheck.new_path(raw)
            continue
        if raw.startswith(("--- ", "diff ", "index ")):
            continue
        h = fixcheck.HUNK.match(raw)
        if h:
            line = int(h.group(1))
            continue
        if raw.startswith("-"):
            continue
        if not raw.startswith("+"):
            line += 1  # a context line
            continue
        text = raw[1:]
        code = path and fixcheck.CODE_FILE.search(path) and not fixcheck.TEST_FILE.search(path)
        if code and not fixcheck.COMMENT.match(text):
            whole = text
            if "sorted(" in text:
                run = [text]
                for nxt in rows[i + 1 : i + 6]:
                    if not nxt.startswith("+") or nxt.startswith("+++ "):
                        break
                    run.append(nxt[1:])
                whole = statement(run, 0)
            for kind, pat in GUESSES:
                if (path, kind) not in seen and pat.search(whole):
                    seen.add((path, kind))
                    out.append((path, line, kind))
        line += 1
    return out


# ---------- a thread's plan and its repo's own docs (docsread.py) ----------


def section_ids(real: str) -> set[str]:
    """Return the ids of every document section a task's plan may say it read.

    They're the sections of the ready docs a thread's plan is shown (docsread.for_list), by its list's real path.
    """
    return {x["id"] for d in docsread.for_list(real, "plan") for x in d["contents"]}


# ---------- a typed plan's `reuses`, looked for in its repo ----------

BACKTICKED = re.compile(r"`([A-Za-z_][\w.]{2,80})`")  # a name in backticks: `base.ensure_text`, `badge`


def reused(names: list[str]) -> list[str]:
    """List the helper names a plan says it reuses, once each, in order.

    They're the ones its `reuses` gives in backticks, as the plan guide asks (standards.DESIGN_LINES) and the old
    plan's `Reuses:` line was read: each by the name its file defines (`base.ensure_text` is `ensure_text`).

    Words outside backticks (`none`, a sentence) name no helper, so they're never looked for.
    """
    out: dict[str, None] = {}
    for n in names:
        for x in BACKTICKED.findall(n):
            out[x.rsplit(".", 1)[-1]] = None
    return list(out)


# where a name is made, in Python and JavaScript: a function, a class, or a name given a value
DEFINES = ("def {}(", "class {}", "function {}", "const {} ", "let {} ", "{} = ")
DEFINED = re.compile(r"(?:def|class|function|const|let)\s+(\w+)|(?<!\w)(\w+) = ")


def not_in_repo(names: list[str], cwd: str) -> list[str]:
    """List the names that no tracked file of the repo defines.

    The repo is cwd's, and DEFINES says what defines a name: a function, class or value of that name, so a common
    word used anywhere doesn't count. It's over the whole repo whatever folder the chat is in (a `git grep` of a
    ticked repo, on this Mac, nothing kept or sent): one git call for all of them.

    [] outside a folder the person ticked, or when git can't say (written down).
    """
    import agentio, flags, programpaths, subprocess

    if not names or not flags.is_folder_ticked(cwd, "design-checks"):
        return []
    pats = [x for n in names for d in DEFINES for x in ("-e", d.format(n))]
    ask = [programpaths.require_program("git"), "-C", cwd, "grep", "-I", "-h", "-o", "-F", *pats, "--", ":/"]
    try:
        r = programruns.run_captured(ask, "design-checks", timeout=3)
    except (OSError, subprocess.TimeoutExpired) as err:  # no git, or it hung: no names said, written down
        agentio.trace(f"judgment: git grep {type(err).__name__}")
        return []
    if r.returncode not in (0, 1):  # 1: none matched, every name is unknown
        agentio.trace(f"judgment: git grep exited {r.returncode}")
        return []
    made = {a or b for a, b in DEFINED.findall(r.stdout)}
    return [n for n in names if n not in made]


# each repo's tracked files' names and its top folders that hold one, by its top, with its HEAD
_NAMES: dict[str, tuple[str, frozenset[str], frozenset[str]]] = {}


def tracks(top: str, name: str, folder: bool = False) -> bool:
    """Whether the repo tracks a file of this name anywhere, or a folder of this name at its top.

    name is a file's last part (`theme.json`) and top the repo's folder, so a line an agent writes is told to
    hold no file names only for files the repo has, never for a word with a dot (`Next.js`, `shaba.sh`).

    One `git ls-files` a repo, kept until its HEAD moves (git of a ticked repo, on this Mac, nothing sent). False
    outside a folder the person ticked, or when git can't say (written down). folder: whether a folder of that name at
    the repo's top holds a tracked file, so a line's `web/app` is a path and `read/write` isn't.
    """
    import agentio, flags, gitplace, programpaths, subprocess

    if not top or not flags.is_folder_ticked(top, "design-checks"):
        return False
    head = gitplace.find_head_commit(top, "design-checks") or ""
    if _NAMES.get(top, ("", frozenset(), frozenset()))[0] != head or not head:
        ask = [programpaths.require_program("git"), "-C", top, "ls-files", "-z"]
        try:
            r = programruns.run_captured(ask, "design-checks", timeout=3)
        except (OSError, subprocess.TimeoutExpired) as err:  # no git, or it hung: no name counts, written down
            agentio.trace(f"judgment: git ls-files {type(err).__name__}")
            return False
        if r.returncode:
            agentio.trace(f"judgment: git ls-files exited {r.returncode}")
            return False
        paths = [p for p in r.stdout.split("\0") if p]
        _NAMES[top] = (
            head,
            frozenset(p.rpartition("/")[2] for p in paths),
            frozenset(p.split("/")[0] for p in paths if "/" in p),
        )
    return name in _NAMES[top][2 if folder else 1]
