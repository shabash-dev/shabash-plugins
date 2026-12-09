"""The engineering standards Shabash hands Claude, each with an id (the design_checks switch; Robin, 13 Oct: "making
the agent actually read the stuff and use it while working is crucial"). A rule in a file Claude is only pointed at
went unread: on 12 Oct a thread id was built from a slug of a name the day after "Match by ID, never by a guess" was
written down, and nothing checked it. So:

  a new list                    Claude writes the thread's plan first (doc_ask), the plan's first line
                                naming the rules it read by id (`Standards read:`, DOC_READ); a recorded thread's
                                plan names them in save_plan's `standards` (threadrecord.PLAN_NEEDS)
  lists from before 15 Oct      their last step, `Stopped everything I started`, names the jobs Shabash still sees
                                (end_ticked)

The guide is standards/*.md (a first page every task reads and parts read when a task touches them), carried as
standards_text.py and written into the checklists folder, which Claude can already read (the checklist-folder
permission), whenever a page changes. Imports only the standard library, base, own, flags, reads and standards_text.

A team's own pages replace Shabash's of the same name, and a team's own first page the whole guide (Robin, 26 Oct,
option B: teams review and revise the defaults): the ones in its setup repo's `.shabash/team/guide/` (teamsetup.py;
shabash.config.json → team_setup, a folder the person ticked), else, for a person with no team setup, their own in
`~/.shabash/checklists/_guide/own/` (overlay). The guide written is
Shabash's pages with those in their place, and the rule checks use the rules of the pages written (rules, named), so a
team page with rules of its own is checked by its own words, and one with no rule ids is never asked to name one."""

from __future__ import annotations

import os, re
from base import GUIDE_PAGES, tilde  # where the guide is written in the data folder; a path as Shabash shows one

import own

END_STEP = "Stopped everything I started"  # the last step of lists from before 15 Oct (E10)
ID = re.compile(r"\bE(\d{1,2})\b")

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Iterator

# the standards' pages, generated from standards/*.md (tools/gen_standards.py): the first page, then the parts
from standards_text import BRIEF, PAGES

# a rule as the pages define it: "- **E12 (P1). One change, one purpose.** What it asks.", its level from the rulebook
# (tools/gen_standards.py), or with none on a page a team saved. Its head is read by pattern, its words by rule_lines
# (26 Oct: one pattern for the line tried the spaces after the id again from each of them)
RULE_HEAD = re.compile(r"^[^\S\n]*[-*]\s+\*\*(E\d{1,2})(?: \(P[012]\))?\.(?=\s)", re.M)


def rule_lines(text: str) -> Iterator[tuple[str, str, str]]:
    """(id, the rule, what it asks) for each rule line in a page, in order. The rule is the shortest run after the
    id's spaces (or, when none other closes, from one of those spaces) up to `**` or `.**` on its line; what it asks is
    the rest of the line after the spaces that follow, which may be on a later line."""
    pos, n = 0, len(text)
    while h := RULE_HEAD.search(text, pos):
        a = r = h.end()
        while r < n and text[r].isspace():
            r += 1
        stars = [
            text.find("**", r + 1),
            text.find("**", r),
        ]  # after the rule's first character; for a start in the spaces
        nl = text.find("\n", r)  # the first line break from the rule's start
        nl = n if nl < 0 else nl
        got = None
        for g in range(min(r, n - 1), a, -1):  # the rule's start: after the spaces, then back through them
            nl = g if text[g] == "\n" else nl
            q = stars[g < r]
            k = q - 1 if q > g + 1 and text[q - 1] == "." else q
            if q >= 0 and g < k <= nl:
                got = g, k
                break
        if got is None:
            pos = h.start() + 1
            continue
        g, k = got
        e = k + (text[k] == ".") + 2
        while e < n and text[e].isspace():
            e += 1
        end = text.find("\n", e)
        end = n if end < 0 else end
        yield h.group(1), text[g:k], text[e:end]
        pos = end


# the person's own pages, in the checklists folder Claude may already write (the checklist-folder permission):
# ~/.shabash/checklists/_guide/own/<page>.md
GUIDE = os.path.join(*GUIDE_PAGES[:2], "own")
# beside them, what own_copy wrote into each ({page: Shabash's text}): a page still
# as written is Shabash's, not the person's, so Shabash's later changes to it still reach them (Robin, 11 Nov)
COPIED = ".copied.json"
_COPY_LOCK = __import__("threading").Lock()
TEAM_GUIDE = os.path.join(".shabash", "team", "guide")  # a team's, in its setup repo (teamsetup.TEAM)
PAGE_BYTES = 200_000  # a page is a few KB; anything bigger isn't one


def rules(pages: dict[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """{id: (the rule, what it asks)}, from the pages in order (Shabash's when pages is None): a part that spells out a
    rule from the first page (E10 in stop.md) gives its fuller words. Ids never change meaning or get reused: a list
    names them."""
    out: dict[str, tuple[str, str]] = {}
    for text in (PAGES if pages is None else pages).values():
        for rid, rule, asks in rule_lines(text):
            out[rid] = (rule, asks)
    return dict(sorted(out.items(), key=lambda kv: int(kv[0][1:])))


RULES = rules()  # Shabash's own; the guide Claude is given may have a team's (guide_rules)


def _md(names: list[str]) -> list[str]:
    return sorted(n for n in names if n.endswith(".md") and not n.startswith("."))


def team_pages(setup: str) -> dict[str, str]:
    """The team setup's guide pages, {name: text}: Markdown files in its `.shabash/team/guide/`, never through a link
    and none over PAGE_BYTES. {} when it has none."""
    import flags, reads

    at = reads.at(os.path.join(setup, TEAM_GUIDE), "team")
    if flags.held(at.path):
        return {}  # the person's own, not to be opened now
    if not at.isdir():
        at.looked()
        return {}
    out = {}
    for n in _md(at.listdir()):
        if at.islink(n) or flags.held(os.path.join(at.path, n)) or not at.isfile(n) or at.getsize(n) > PAGE_BYTES:
            continue  # never through a link, and nothing that isn't a small text file
        with at.open_text(n, encoding="utf-8", errors="replace") as fh:
            out[n] = fh.read()
    return out


def _copied(d: str) -> dict[str, str]:
    """What own_copy wrote into each of the person's pages in d, {name: text}; {} when it wrote none."""
    import json

    try:
        with own.open_text(os.path.join(d, COPIED), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):  # none written yet, or a file that doesn't read: no page counts as untouched
        return {}
    return {k: v for k, v in got.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(got, dict) else {}


def _own_pages(d: str) -> dict[str, str]:
    """The person's own guide pages (GUIDE, in the data folder), {name: text}, less those still as own_copy wrote
    them; {} when there's none."""
    if not own.isdir(d):
        return {}
    out, copied = {}, _copied(d)
    for n in _md(own.listdir(d)):
        p = os.path.join(d, n)
        if own.islink(p) or not own.isfile(p) or own.getsize(p) > PAGE_BYTES:
            continue
        with own.open_text(p, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if copied.get(n) != text:
            out[n] = text
    return out


def own_copy(name: str, data: str | None = None) -> str | None:
    """The person's own page for one of Shabash's guide pages (name, as index.md), for them to edit in their editor:
    written from Shabash's page when they have none, or theirs is still as it was written (so it's Shabash's newest),
    and recorded in COPIED. None for a name Shabash's guide doesn't have."""
    if name not in PAGES:
        return None
    with _COPY_LOCK:  # two opens at once (the server's threads) each keep the other's record in COPIED
        return _own_copy(name, os.path.dirname(own_page(name, data)))


def own_page(name: str, data: str | None = None) -> str:
    """Where the person's own page for a guide page (name, as index.md) lives: GUIDE in the data folder."""
    import flags

    return os.path.join(data or flags.home(), GUIDE, name)


def _own_copy(name: str, d: str) -> str:
    """own_copy's work, under its lock."""
    import json

    p = os.path.join(d, name)
    copied = _copied(d)
    if own.isfile(p):
        with own.open_text(p, encoding="utf-8", errors="replace") as fh:
            if copied.get(name) != fh.read():
                return p  # the person's own words: never written over
    os.makedirs(d, exist_ok=True)
    _written(p, PAGES[name])  # none yet, or still as written: Shabash's newest
    copied[name] = PAGES[name]
    _written(os.path.join(d, COPIED), json.dumps(copied, indent=1, sort_keys=True) + "\n")
    return p


def overlay(data: str | None = None) -> dict[str, str]:
    """The pages that replace Shabash's, by file name: the team setup's when the person chose one in a folder they
    ticked, else their own in the data folder (data, else flags.home()); {} for neither, the usual case. A team's
    standard is the team's: with a team setup that has pages, the person's own aren't read."""
    import flags, json

    data = data or flags.home()
    try:
        with own.open_text(os.path.join(data, "shabash.config.json")) as fh:
            setup = json.load(fh).get("team_setup")
    except (OSError, ValueError, AttributeError):  # no settings yet, or ones that don't read: no team setup
        setup = None
    try:
        team = team_pages(setup) if isinstance(setup, str) and setup and flags.ticked(setup, "team") else {}
        return team or _own_pages(os.path.join(data, GUIDE))
    except OSError:  # a page there and unreadable: Shabash's pages, and the next write tries again
        return {}


PART = re.compile(r"(?<![\w-])([a-z][a-z0-9_-]*\.md)\b")  # a part's file name in a first page, as `speed.md` or bare
# pages a step sends Claude to by path, or gives it whole, not through the first page's table (/pr's review; every
# step's tests, base.tests_way; the plan ask, doc_ask)
NAMED_BY_PATH = ("review.md", "tests.md", "git.md", "docs.md")  # git.md: its top (GIT_SHAPE) is never left out
# the top of git.md, above Shabash's style lines or a team's or person's own: route tasks by independence and dependency;
# the merge method isn't in it until a squash-merged thread is seen to land (thread 80cc89d8d4f36db6)
GIT_SHAPE = (
    "# Git\n\nShabash builds your threads from these, whatever the rest of this page says:\n"
    "- Choose each task's PR route by scope: independent work can go to the default branch; coordinated work stays on the chat's feature branch.\n"
    "- How far your agent takes git (merges, a PR left for review, a push, a commit or none) is set on Repos → Workflow: Your agent may, under Push, and who merges, under Merge.\n\n"
)


def pages(data: str | None = None) -> dict[str, str]:
    """The guide's pages as Claude is given them, the first page first: Shabash's, with the team's or the person's in
    their place (overlay). A team's own first page (index.md) makes the guide theirs: its table is what points Claude
    at parts, so of Shabash's parts only those it names by file name are written, and checked by their rule ids, with
    the pages a step names by path (NAMED_BY_PATH). 26 Oct: a page Combine both wrote pointed at speed.md, which wasn't
    written, and /pr's reviewer was sent to a review.md that wasn't there."""
    return _pages(overlay(data))


def _by_path_only(mine: dict[str, str]) -> set[str]:
    """Shabash's pages an own first page gets only because a step names them by path (NAMED_BY_PATH): the guide's
    rule checks leave them out, so a guide with no rule ids of its own is never asked for the review page's."""
    first = mine.get("index.md")
    return set() if first is None else {n for n in NAMED_BY_PATH if n not in mine and n not in first}


def _pages(mine: dict[str, str]) -> dict[str, str]:
    """pages(), from the pages that replace Shabash's (overlay)."""
    if "index.md" in mine:
        named = set(PART.findall(mine["index.md"]))
        kept = [n for n in PAGES if n != "index.md" and n in named] + sorted(_by_path_only(mine))
        out = {**{n: PAGES[n] for n in kept}, **mine}
    else:
        out = {**PAGES, **mine}
    if "git.md" in out:
        out["git.md"] = GIT_SHAPE + out["git.md"]
    if "docs.md" in mine:  # an own checklist and plan format keeps what Shabash's checks read, under its title
        head, _, rest = (
            mine["docs.md"].partition("\n") if mine["docs.md"].startswith("# ") else ("", "", mine["docs.md"])
        )
        out["docs.md"] = (head + "\n\n" if head else "") + DOCS_SHAPE + rest.lstrip("\n")
    return {"index.md": out["index.md"], **{k: v for k, v in out.items() if k != "index.md"}}


def _written(p: str, want: str) -> None:
    """p (in the checklists folder: guide) holds want: rewritten through a temporary file only when it differs."""
    try:
        with own.open_text(p, encoding="utf-8") as fh:
            if fh.read() == want:
                return
    except OSError:  # not written yet: the usual first time
        pass
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(want)
    os.replace(tmp, p)


def guide_dir(root: str) -> str:
    """The folder in the checklists folder (root) that guide() writes the pages Claude reads to."""
    return os.path.join(root, *GUIDE_PAGES[1:])


def guide(root: str) -> str:
    """The first page's path in the checklists folder (root): every page (pages(): Shabash's, or a team's in its place)
    written to _guide/standards/ when it's missing or changed, so the first page's table points at parts that are
    there; a page no longer among them (a team's extra part, taken out) is removed. The single file of before 15 Oct
    (_guide/standards.md) is removed, so Claude never reads its older rules."""
    d = guide_dir(root)
    try:
        os.makedirs(d, exist_ok=True)
        want = pages()
        for name, text in want.items():
            _written(os.path.join(d, name), text)
        for name in _md(own.listdir(d)):
            if name not in want:
                os.remove(os.path.join(d, name))
        old = os.path.join(root, "_guide", "standards.md")
        if own.isfile(old):  # the checklists folder's guide
            os.remove(old)
    except OSError:  # a full disk or a read-only folder: the step still names the path, written next time
        pass
    return os.path.join(d, "index.md")


def shown(p: str) -> str:
    """A path as Claude reads it in a step: the home folder as ~."""
    return tilde(p)


def is_end(t: object) -> bool:
    return str(t or "").startswith(END_STEP)


def guide_rules() -> dict[str, tuple[str, str]]:
    """The rules of the guide Claude is given (pages): a team's own when its pages replaced Shabash's, {} when the
    pages it's given have no rule ids (the review page an own first page gets for /pr is the reviewer's, not counted).
    With no team's or person's pages, the usual case, Shabash's at once."""
    return RULES if not overlay() else rules(rule_pages())


def rule_pages(data: str | None = None) -> dict[str, str]:
    """The pages guide_rules reads its rules from, {name: text}: the guide's (pages), less the pages an own first page
    gets only because a step names them by path (_by_path_only); Shabash's when there's no team's or person's page."""
    mine = overlay(data)
    if not mine:
        return PAGES
    skip = _by_path_only(mine)
    return {n: text for n, text in _pages(mine).items() if n not in skip}


def named(t: object, known: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """The guide's rule ids a step names, in order, once each; ids the guide (known, else Shabash's) doesn't have are
    left out."""
    known = RULES if known is None else known
    out: list[str] = []
    for m in ID.finditer(str(t or "")):
        k = "E" + str(int(m.group(1)))
        if k in known and k not in out:
            out.append(k)
    return out


DOC_READ = "Standards read:"  # the doc's line naming the standards its plan used, by id
# what a plan's Design part says it chose, one line per way not chosen (Robin, 5 Nov; checklist.design_choice reads them)
CHOICE_LINES = (
    "a line `Picked: <the way, and why, in one short sentence>`, naming the research it follows or why it departs "
    "from it, and, for each way you didn't pick, a line "
    "`Turned down: <the way> — <why not>`, each naming the way in the product's words, not by a letter or a code name"
)
# what a plan's Research part holds, written before its Design (Robin, 30 Nov: "always research best practices online
# for the type of problem we're solving", then plan from it): said in the plan guide, standards/docs.md, in these words
RESEARCH_LINES = (
    "first the questions the design can't settle from the code or from what you already know (an unfamiliar library or "
    "API, a standard the work must follow, a problem others have solved, anything that may have changed since you were "
    "trained); for each, search the web, preferring official docs and engineers' own write-ups, and write one line: "
    "what you found, its link and the choice it leads to. When there are none (a small, clear change in code you "
    "know), write one line `None: <why>`. When you can't search the web, say so on the line and work from what you "
    "know"
)
# what a plan's Design part says it costs and builds on (Robin, 20 Nov: quality by default; checklist.COST and
# REUSES read them)
DESIGN_LINES = (
    "a line `Cost: <each loop, lookup or call it adds, and its time at ten times the data>` and a line `Reuses: <the "
    "helpers and parts it builds on, by name, in backticks>`, and for a screen a line `Pattern: <how GitHub, Linear or "
    "macOS show the same thing>`"
)
# what a plan's Review Focus part holds (Robin, 22 Nov, from Superpowers' writing-plans; checklist.has_focus reads it):
# said in the plan guide, standards/docs.md, in these words
FOCUS_LINES = (
    "one line each for the inputs or failures that no test covers yet and that are most likely to break the work for "
    "a person, "
    "most likely first and at most five, each naming the case and what a person would expect, and a `Test:` line for "
    "each, under the to-do step whose code it covers; when there are none, one line saying so and why"
)
# how Claude marks a check it ran, where the check is written, the one form checklist.TEST_LINE reads and the drawer's
# Testing tab shows (Robin, 6 Nov: of 354 merged threads' 963 checks Claude ran, 64 were marked, since only /test and
# a button since removed asked for the mark): every note that has Claude run a thread's checks says it
MARK_RUN = (
    "When you run a `Test:` line's check, rewrite that line where it is: `Test passed: <its words> · by Claude`, or "
    "`Test failed: <its words> · Problem: <what you saw> · by Claude`."
)


def doc_named(text: object, known: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """The rule ids a thread doc's `Standards read:` line names, in order, once each; [] when it has none."""
    for line in str(text or "").splitlines():
        if line.strip().startswith(DOC_READ):
            return named(line, known)
    return []


# Robin, 12 Nov: the checklist and plan format is a guide page a team or person can change (docs.md); these are the
# parts Shabash's checks read, which an own page always gets at its top, as git.md keeps GIT_SHAPE. Robin, 3 Dec: the
# checklist is the spec, so a thread has no spec file, and the plan names each step by its number
DOCS_SHAPE = (
    "Shabash reads these parts of the checklist and plan, whatever the rest of this says:\n"
    "- The checklist is the spec; there is no spec file. `(S<n>)` ends each step but `You:` questions, where n is its "
    "place on the list. Each step's checks are its sub-items: its `Test: …` and `Test (you): …` lines, indented under it.\n"
    f"- The plan: its first line `{DOC_READ} <the ids of the rules you used>`; `## Research`, written before you design anything: "
    f"{RESEARCH_LINES}; `## Design`, built from that research, with {CHOICE_LINES}; "
    f"{DESIGN_LINES}; `## Review Focus` with {FOCUS_LINES}; each "
    "build step as `## P<n>. <how it's built> (<the S ids of the steps it serves>)` with `- [ ]` boxes. "
    f"{MARK_RUN}\n\n"
)


def docs_format(data: str | None = None) -> str:
    """How to write a thread's spec and plan, as Claude is asked: the guide's docs.md as Claude reads it (pages():
    Shabash's, or the team's or the person's with DOCS_SHAPE first), without its title line, so what the Docs page
    shows is what Claude is asked."""
    text = pages(data).get("docs.md") or PAGES["docs.md"]
    if text.startswith("# "):
        text = text.partition("\n")[2]
    return text.strip() + "\n\n"


def brief(*keys: str) -> str:
    """The copy brief (docs.md's Copy brief, standards_text.BRIEF) for a place that writes these kinds of line: its
    shared base (who reads it, voice, what never goes in), then each key's part, in the order given. Robin, 3 Dec: one
    source, each place given the base and only the parts it writes."""
    return " ".join([BRIEF["base"]] + [BRIEF[k] for k in keys])


def doc_ask(plan: str, lst: str, guide_: str, data: str | None = None) -> str:
    """The ask for a thread's implementation plan at plan, for its to-do list at lst, which is its spec (Robin, 3 Dec)
    (paths as shown), reading the first page at guide_. 16 Oct: "Before any code" let a thread of research and
    planning go without one, so research waits too, but for what the design needs. Robin, 20 Oct: "the implementation
    plan should have been created along with the product spec in the beginning. The implementation plan should have
    been using engineering standards": the plan is its own file, its design first (design.md, E31 to E36), each build
    step naming the spec steps it serves. Robin, 26 Oct: a change that branches names the type of its cases and a table
    over it, and the plan comes before any question to the person. Robin, 12 Nov: how to write them is the guide's
    docs.md (docs_format), which a team or person can change. Paragraphs, each ending with a blank line."""
    paths = (
        f"Before you change any code or ask the person to decide anything, write this thread's implementation plan at "
        f"`{plan}`. Its to-do list, `{lst}`, is its spec: write no spec file, and put each step's checks under it. Read "
        f"`{guide_}`, then only the parts "
        "its table points to for this task. Until the plan is written, research only what its Research and "
        "Design parts need.\n\n"
    )
    return paths + docs_format(data)
