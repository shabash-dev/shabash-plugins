"""The engineering standards Shabash hands Claude, each with an id.

Their switch is design_checks.

A rule in a file Claude is only pointed at goes unread, and nothing checks it was followed. So:

  a recorded thread             Claude saves its plan first, naming the rules it read by id in save_plan's
                                `standards` (planrefusals.PLAN_NEEDS); a cloud session's plan names them on its
                                first line (`Standards read:`, DOC_READ; DOCS_SHAPE)
  lists in the older format     their last step, `Stopped everything I started`, names the jobs Shabash still sees
                                (end_ticked)

The guide is standards/*.md (a first page every task reads and parts read when a task touches them), carried as
standards_text.py and written into the checklists folder, which Claude can already read (the checklist-folder
permission), whenever a page changes. Imports only the standard library, base, own, flags, reads and standards_text.

A team's own pages replace Shabash's of the same name, and a team's own first page the whole guide, so a
team can review and revise the defaults: the ones in its setup repo's `.shabash/team/guide/` (teamsetup.py;
shabash.config.json → team_setup, a folder the person ticked), else, for a person with no team setup, their own in
`~/.shabash/checklists/_guide/own/` (read_overlay). The guide written is
Shabash's pages with those in their place, and the rule checks use the rules of the pages written (parse_rules,
find_rule_ids), so a team page with rules of its own is checked by its own words, and one with no rule ids is never
asked to name one.
"""

from __future__ import annotations

import json, os, re, threading

# where the guide is written in the data folder; a path as Shabash shows one
from base import GUIDE_PAGES, find_value_at, shorten_home_path
from base import log_failure, remove_if_there  # log_failure: a failure a step carries on past, in errors.log

import flags, own, reads

END_STEP = "Stopped everything I started"  # the last step of lists in the older format (E10)
ID = re.compile(r"\bE(\d{1,2})\b")

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Iterator

# the standards' pages, generated from standards/*.md (tools/gen_standards.py): the first page, then the parts
from standards_text import BRIEF, PAGES

# a rule as the pages define it: "- **E12 (P1). One change, one purpose.** What it asks.", its level from the rulebook
# (tools/gen_standards.py), or with none on a page a team saved. Its head is read by pattern, its words by rule_lines:
# one pattern for the whole line backtracks over the spaces after the id from each of them
RULE_HEAD = re.compile(r"^[^\S\n]*[-*]\s+\*\*(E\d{1,2})(?: \(P[012]\))?\.(?=\s)", re.M)


def rule_lines(text: str) -> Iterator[tuple[str, str, str]]:
    """List each rule on a guide page, in order, as its id, the rule and what it asks.

    The rule is the shortest run after the id's spaces (or, when none other closes, from one of those spaces) up to
    `**` or `.**` on its line; what it asks is the rest of the line after the spaces that follow, which may be on a
    later line.
    """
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
# as written is Shabash's, not the person's, so Shabash's later changes to it still reach them
COPIED = ".copied.json"
_COPY_LOCK = threading.Lock()
TEAM_GUIDE = os.path.join(".shabash", "team", "guide")  # a team's, in its setup repo (teamsetup.TEAM)
PAGE_BYTES = 200_000  # a page is a few KB; anything bigger isn't one


def parse_rules(pages: dict[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """Return every rule on the guide's pages by its id.

    It's {id: (the rule, what it asks)}, from the pages in order (Shabash's when pages is None):

    A part that spells out a rule from the first page (E10 in stop.md) gives its fuller words. Ids never change
    meaning or get reused: a list names them.
    """
    out: dict[str, tuple[str, str]] = {}
    for text in (PAGES if pages is None else pages).values():
        for rid, rule, asks in rule_lines(text):
            out[rid] = (rule, asks)
    return dict(sorted(out.items(), key=lambda kv: int(kv[0][1:])))


RULES = parse_rules()  # Shabash's own; the guide Claude is given may have a team's (guide_rules)


def _md(names: list[str]) -> list[str]:
    return sorted(n for n in names if n.endswith(".md") and not n.startswith("."))


def team_pages(setup: str) -> dict[str, str]:
    """Return the guide pages in a team's setup repo, or nothing when it has none.

    They're {name: text}: Markdown files in its `.shabash/team/guide/`, never through a link and none over PAGE_BYTES.
    """

    at = reads.at(os.path.join(setup, TEAM_GUIDE), "team")
    if flags.is_path_held(at.path):
        return {}  # the person's own, not to be opened now
    if not at.isdir():
        at.looked()
        return {}
    out = {}
    for n in _md(at.listdir()):
        if (
            at.islink(n)
            or flags.is_path_held(os.path.join(at.path, n))
            or not at.isfile(n)
            or at.getsize(n) > PAGE_BYTES
        ):
            continue  # never through a link, and nothing that isn't a small text file
        with at.open_text(n, encoding="utf-8", errors="replace") as fh:
            out[n] = fh.read()
    return out


def _copied(d: str) -> dict[str, str]:
    """Return the text Shabash wrote into each of the person's own guide pages.

    own_copy wrote it, into the pages in d: {name: text}, {} when it wrote none.
    """

    try:
        with own.open_text(os.path.join(d, COPIED), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):  # none written yet, or a file that doesn't read: no page counts as untouched
        return {}
    return {k: v for k, v in got.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(got, dict) else {}


def _own_pages(d: str) -> dict[str, str]:
    """Return the guide pages the person has made their own.

    They're {name: text} from GUIDE, in the data folder, less those still as own_copy wrote them; {} when there's
    none.
    """
    if not own.is_folder(d):
        return {}
    out, copied = {}, _copied(d)
    for n in _md(own.list_folder(d)):
        p = os.path.join(d, n)
        if own.is_link(p) or not own.is_file(p) or own.read_file_size(p) > PAGE_BYTES:
            continue
        with own.open_text(p, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if copied.get(n) != text:
            out[n] = text
    return out


def own_copy(name: str, data: str | None = None) -> str | None:
    """Return the path of the person's own copy of a guide page, or None when there's no such page.

    It's for their editor (name, as index.md). The page is written from Shabash's when they have
    none, or theirs is still as it was written (so it's Shabash's newest), and recorded in COPIED.
    """
    if name not in PAGES:
        return None
    with _COPY_LOCK:  # two opens at once (the server's threads) each keep the other's record in COPIED
        return _own_copy(name, os.path.dirname(own_page(name, data)))


def own_page(name: str, data: str | None = None) -> str:
    """Return where the person's own version of a guide page lives.

    It's GUIDE in the data folder, for a page named as index.md.
    """

    return os.path.join(data or flags.find_data_home(), GUIDE, name)


def _own_copy(name: str, d: str) -> str:
    """Write the person's own copy of a guide page, unless they've changed it, and return its path.

    It's own_copy's work, under its lock.
    """

    p = os.path.join(d, name)
    copied = _copied(d)
    if own.is_file(p):
        with own.open_text(p, encoding="utf-8", errors="replace") as fh:
            if copied.get(name) != fh.read():
                return p  # the person's own words: never written over
    os.makedirs(d, exist_ok=True)
    _written(p, PAGES[name])  # none yet, or still as written: Shabash's newest
    copied[name] = PAGES[name]
    _written(os.path.join(d, COPIED), json.dumps(copied, indent=1, sort_keys=True) + "\n")
    return p


def read_overlay(data: str | None = None) -> dict[str, str]:
    """Return the pages that replace Shabash's in the guide, or nothing in the usual case.

    They're by file name: the team setup's when the person chose one in a folder they ticked, else their own in the
    data folder (data, else flags.find_data_home()); {} for neither.

    A team's standard is the team's: with a team setup that has pages, the person's own aren't read.
    """

    data = data or flags.find_data_home()
    try:
        with own.open_text(os.path.join(data, "shabash.config.json")) as fh:
            setup = find_value_at(json.load(fh), "team_setup")
    except (OSError, ValueError):  # no settings yet, or ones that don't read: no team setup
        setup = None
    try:
        team = team_pages(setup) if isinstance(setup, str) and setup and flags.is_folder_ticked(setup, "team") else {}
        return team or _own_pages(os.path.join(data, GUIDE))
    except OSError:  # a page there and unreadable: Shabash's pages, and the next write tries again
        return {}


PART = re.compile(r"(?<![\w-])([a-z][a-z0-9_-]*\.md)\b")  # a part's file name in a first page, as `speed.md` or bare
# pages a step sends Claude to by path, or gives it whole, not through the first page's table (/pr's review; every
# step's tests, base.tests_way; the copy brief and plan format the Docs page shows first, docs.md)
NAMED_BY_PATH = ("review.md", "tests.md", "git.md", "docs.md")  # git.md: its top (GIT_SHAPE) is never left out
# the top of git.md, above Shabash's style lines or a team's or person's own: route tasks by independence and dependency;
# the merge method isn't in it until a squash-merged thread is seen to land
GIT_SHAPE = (
    "# Git\n\nShabash builds your threads from these, whatever the rest of this page says:\n"
    "- Choose each thread's PR route by scope: independent work can go to the default branch; coordinated work stays on the chat's feature branch.\n"
    "- How far your agent takes git (merges, a PR left for review, a push, a commit or none) is set on Workflow: Your agent may, under Push, and Who merges, under Merge.\n\n"
)


def read_guide_pages(data: str | None = None) -> dict[str, str]:
    """Return the guide's pages as Claude is given them, the first page first.

    They're Shabash's, with the team's or the person's in their place (read_overlay).

    A team's own first page (index.md) makes the guide theirs: its table is what points Claude at parts, so of
    Shabash's parts only those it names by file name are written, and checked by their rule ids, with the pages a step
    names by path (NAMED_BY_PATH), so no page written points at a part that isn't there.
    """
    return _pages(read_overlay(data))


def _by_path_only(mine: dict[str, str]) -> set[str]:
    """Return the pages a replaced guide still gets only because a step names them by path.

    They're Shabash's pages in NAMED_BY_PATH that an own first page doesn't name:

    The guide's rule checks leave them out, so a guide with no rule ids of its own is never asked for the review
    page's.
    """
    first = mine.get("index.md")
    return set() if first is None else {n for n in NAMED_BY_PATH if n not in mine and n not in first}


def _pages(mine: dict[str, str]) -> dict[str, str]:
    """Put the pages that replace Shabash's into the guide, the first page first.

    It's read_guide_pages(), from those pages (read_overlay).
    """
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
    """Make a guide page hold this text, rewriting it only when it differs.

    p is in the checklists folder (write_guide, own_copy), and is rewritten through a temporary file.
    """
    try:
        with own.open_text(p, encoding="utf-8") as fh:
            if fh.read() == want:
                return
    except FileNotFoundError:  # not written yet: the usual first time
        pass
    except OSError:
        log_failure("standards.written_read")  # anything else is a failure, said; the same fallback follows
    own.replace_through_temp(p, want, 0o666)  # a temp file of this write's own: two hooks at once never share one


def guide_dir(root: str) -> str:
    """Return the folder that holds the guide pages Claude reads.

    It's in the checklists folder (root), and write_guide() writes the pages to it.
    """
    return os.path.join(root, *GUIDE_PAGES[1:])


def write_guide(root: str) -> str:
    """Write the guide's pages where Claude reads them, and return the first page's path.

    Every page (read_guide_pages(): Shabash's, or a team's in its place) is written to _guide/standards/ in the
    checklists folder (root) when it's missing or changed, so the first page's table points at parts that are there;

    A page no longer among them (a team's extra part, taken out) is removed. The older single file
    (_guide/standards.md) is removed, so Claude never reads its older rules.
    """
    d = guide_dir(root)
    try:
        os.makedirs(d, exist_ok=True)
        want = read_guide_pages()
        for name, text in want.items():
            _written(os.path.join(d, name), text)
        for name in _md(own.list_folder(d)):
            if name not in want:
                remove_if_there(os.path.join(d, name))  # each session's hooks write the guide: one may be first
        old = os.path.join(root, "_guide", "standards.md")
        if own.is_file(old):  # the checklists folder's guide
            remove_if_there(old)
    except OSError:  # a full disk or a read-only folder: the step still names the path, written next time
        log_failure("standards.write")
    return os.path.join(d, "index.md")


def shorten_shown_path(p: str) -> str:
    """A path as Claude reads it in a step: the home folder as ~."""
    return shorten_home_path(p)


def is_end(t: object) -> bool:
    return str(t or "").startswith(END_STEP)


def guide_rules() -> dict[str, tuple[str, str]]:
    """Return the rules of the guide Claude is given, by id.

    The guide is read_guide_pages():

    A team's own when its pages replaced Shabash's, {} when the pages it's given have no rule ids (the review page an
    own first page gets for /pr is the reviewer's, not counted). With no team's or person's pages, the usual case,
    Shabash's at once.
    """
    mine = read_overlay()  # read once: the pages checked are the ones this read found
    return RULES if not mine else parse_rules(_checked_pages(mine))


def rule_pages(data: str | None = None) -> dict[str, str]:
    """Return the guide pages whose rules are checked.

    They're {name: text}, the ones guide_rules reads its rules from:

    The guide's (read_guide_pages), less the pages an own first page gets only because a step names them by path
    (_by_path_only); Shabash's when there's no team's or person's page.
    """
    mine = read_overlay(data)
    return _checked_pages(mine) if mine else PAGES


def _checked_pages(mine: dict[str, str]) -> dict[str, str]:
    """Return the pages whose rules are checked, from the person's own pages.

    mine: the pages that replace Shabash's (read_overlay's, not empty). They're the guide's (_pages), less those an
    own first page gets only because a step names them by path.
    """
    skip = _by_path_only(mine)
    return {n: text for n, text in _pages(mine).items() if n not in skip}


# the guide's page whose rules are each a codebase audit's checklist (E59 to E75 in Shabash's)
AUDITS_PAGE = "audits.md"


def list_audit_rules() -> dict[str, tuple[str, str]]:
    """Return the rules of the guide's audits page by id, or nothing when it has no such page.

    The guide is the one Claude is given (rule_pages: a team's in its place).
    """
    page = rule_pages().get(AUDITS_PAGE)
    return parse_rules({AUDITS_PAGE: page}) if page else {}


def find_rule_ids(t: object, known: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """List the guide's rule ids a step names, in order, once each.

    Ids the guide (known, else Shabash's) doesn't have are left out.
    """
    known = RULES if known is None else known
    out: list[str] = []
    for m in ID.finditer(str(t or "")):
        k = "E" + str(int(m.group(1)))
        if k in known and k not in out:
            out.append(k)
    return out


def build_rule_index(known: dict[str, tuple[str, str]]) -> str:
    """Write a guide's rules one to a line, for the agent to pick a plan's standards from.

    Each line is `E9: <its title>`, every rule of the guide (parse_rules: in their numbers' order).

    One level, every entry, is what the routing eval picked (tools/route_eval/RESULTS.md, on branch
    worktree-route-eval): at 3,250 entries the agent's pick from such an index had the right entry in its top 5 for
    0.75 of Set A's problems, where word matching had 0.12, at about 45 tokens an entry. Past about 600 entries
    (about 27,000 tokens a plan) move to two levels, a list of groups and then the entries of the groups picked (C7
    there): it found as many (0.75) at 29,200 tokens against this one's 145,000.
    """
    return "\n".join(f"{k}: {rule}" for k, (rule, _) in known.items())


def format_rules(ids: list[str], known: dict[str, tuple[str, str]]) -> str:
    """Write out each rule a plan picked, whole, as its page says it.

    Each is `E9. <title>. <text>`, in the plan's order, once each (find_rule_ids).
    """
    return "\n".join(f"{k}. {known[k][0]}. {known[k][1]}".rstrip() for k in find_rule_ids(" ".join(ids), known))


DOC_READ = "Standards read:"  # the doc's line naming the standards its plan used, by id
# what a plan's Design part says it chose, one line per way not chosen (threaddocs.design_choice reads them)
CHOICE_LINES = (
    "a line `Picked: <the way, and why, in one short sentence>`, naming the research it follows or why it departs "
    "from it, and, for each way you didn't pick, a line "
    "`Turned down: <the way> — <why not>`, each naming the way in the product's words, not by a letter or a code name"
)
# what a plan's Research part holds, written before its Design: best practice for the kind of problem, researched
# online, then the plan made from it; said in the plan guide, standards/docs.md, in these words
RESEARCH_LINES = (
    "first the questions the design can't settle from the code or from what you already know (an unfamiliar library or "
    "API, a standard the work must follow, a problem others have solved, anything that may have changed since you were "
    "trained); for each, search the web, preferring official docs and engineers' own write-ups, and write one line: "
    "what you found, its link and the choice it leads to. When there are none (a small, clear change in code you "
    "know), write one line `None: <why>`. When you can't search the web, say so on the line and work from what you "
    "know"
)
# what a plan's Design part says it costs and builds on: said in the plan guide, standards/docs.md
DESIGN_LINES = (
    "a line `Cost: <each loop, lookup or call it adds, and its time at ten times the data>` and a line `Reuses: <the "
    "helpers and parts it builds on, by name, in backticks>`, and for a screen a line `Pattern: <how a "
    "product these people already use shows the same thing>`"
)
# what a plan's Review Focus part holds: said in the plan guide, standards/docs.md, in these words
FOCUS_LINES = (
    "one line each for the inputs or failures that no test covers yet and that are most likely to break the work for "
    "a person, "
    "most likely first and at most five, each naming the case and what a person would expect, and a `Test:` line for "
    "each, under the to-do step whose code it covers; when there are none, one line saying so and why"
)
# how an agent marks a check it ran, where the check is written, the one form checklist_text.TEST_LINE reads and the drawer's
# Testing tab shows: a check is marked only when the note asking for it says how, so every note that has Claude run a
# thread's checks says it
MARK_RUN = (
    "When you run a `Test:` line's check, rewrite that line where it is: `Test passed: <its words> · by <your name, "
    "such as Claude or Codex>`, or `Test failed: <its words> · Problem: <what you saw> · by <your name, such as "
    "Claude or Codex>`."
)


def doc_named(text: object, known: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """List the rule ids a plan says it read, in order, once each.

    They're on the thread doc's `Standards read:` line; [] when it has none.
    """
    for line in str(text or "").splitlines():
        if line.strip().startswith(DOC_READ):
            return find_rule_ids(line, known)
    return []


# the checklist and plan format is a guide page a team or person can change (docs.md); these are the
# parts Shabash's checks read, which an own page always gets at its top, as git.md keeps GIT_SHAPE. The
# checklist is the spec, so a thread has no spec file, and the plan names each step by its number. A cloud session is
# asked for its plan in these words (cloud/cloud_hook.mjs); a chat on the Mac plans through save_plan's fields
DOCS_SHAPE = (
    "Shabash reads these parts of the checklist and plan, whatever the rest of this says:\n"
    "- The checklist is the product spec; there is no spec file. Under its `# ` name, before the steps: `Problem: …`, "
    "`Success: …` and a `Non-goal: …` line for each thing it leaves out. `(S<n>)` ends each step but `You:` questions, "
    "where n is its place on the list. Each step's checks are its sub-items: its `Test: …` and `Test (you): …` lines, "
    "indented under it.\n"
    f"- The plan: its first line `{DOC_READ} <the ids of the rules you used>`; `## Research`, written before you design anything: "
    f"{RESEARCH_LINES}; `## Design`, built from that research, with {CHOICE_LINES}; "
    f"{DESIGN_LINES}; `## Review Focus` with {FOCUS_LINES}; no build steps. "
    f"{MARK_RUN}\n\n"
)


def build_brief(*keys: str) -> str:
    """Put together the copy brief for a place that writes certain kinds of line.

    The brief is docs.md's Copy brief (standards_text.BRIEF): its shared base (who reads it, voice, what never goes
    in), then each key's part, in the order given:

    One source, each place given the base and only the parts it writes.
    """
    return " ".join([BRIEF["base"]] + [BRIEF[k] for k in keys])
