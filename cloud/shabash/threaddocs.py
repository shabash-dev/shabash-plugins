"""Read a thread's spec and plan beside its list.

Their parts, the design choices and the risks to check.

A thread's doc is two files next to its list (.spec.md, .plan.md); each part has an id (S3, P2) that list steps
and plan parts cite. Read through a cache keyed by each file's identity, as the server runs for days.
"""

from __future__ import annotations

import os, re
import base, belowfiles, endsteps, flags, levers, listchecks, listindex, standards
from checklist_text import ITEM, Line, STEP_ID, FENCE

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from records_carried import Choice, DesignChoice, DocPart, DocRead, ListFile, PlanRead, Risk, TestLine, TurnedDown


SPEC, PLAN = ".spec.md", ".plan.md"
DOC_FILES = (SPEC, PLAN)  # a thread's doc, beside its list: its product spec, then its implementation plan
PR: str = ".pr.md"  # beside the list: a recorded thread's PR description, which Shabash writes (threadpr.write_pr)
# beside the list: the agent's own notes for its task, free text it writes and reads itself. Never made, read or shown
# by Shabash (docs/THREAD-RECORD.md step 5): only looked for by name, to tell a chat that joins the thread where it is
NOTES = ".notes.md"
MOVED_WITH = (*DOC_FILES, PR, NOTES)  # the files beside a list that go where it goes (_move_doc)


def build_sibling_path(p: str, suffix: str) -> str:
    """Return the path of a file kept beside the list at p: its name without .md, then suffix.

    The suffix is such as `.spec.md` or `.plan.md`."""
    return (p[:-3] if p.endswith(".md") else p) + suffix


def notes_path(p: str) -> str:
    """Return where the agent keeps its own notes for the list at p."""
    return build_sibling_path(p, NOTES)


def doc_paths(p: str) -> list[str]:
    """Return the paths of the list at p's spec and plan, in that order.

    Found from the list's path, which the index finds by the thread's id; never read as lists."""
    return [build_sibling_path(p, x) for x in DOC_FILES]


def doc_path(p: str) -> str:
    """Return where a list's product spec lives: in a file next to the list.

    The file is `<list>.spec.md`. It once held each step's plan too, before the plan moved to its own file."""
    return doc_paths(p)[0]


def plan_path(p: str) -> str:
    """Return where a list's implementation plan lives: in a file next to its spec.

    The file is `<list>.plan.md`. The plan is made along with the product spec at the start of the work, never left
    for later."""
    return doc_paths(p)[1]


# a doc's part: "## S3. The drawer shows each step's progress" in the spec, "## P2. One reader for the doc (S1, S3)" in
# the plan, and its boxes under it (### too: the oldest docs used it)
DOC_PART = Line(r"^#{2,3}\s+(S\d{1,2})\.\s*(.*)$")
# a plan part may carry a letter, P3b, for a part added beside P3 as the work went
PLAN_PART = Line(r"^#{2,3}\s+(P\d{1,2}[a-z]?)\.\s*(.*)$")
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


def doc_parts(text: str, part: Line) -> tuple[list[str], list[DocPart], list[str] | None, list[DocPart]]:
    """Split a spec's or plan's text into its parts, Design part and notes, counting each part's boxes.

    part is DOC_PART or PLAN_PART. Returns its lines before the first part; each part as {"id", "title", "lines",
    "done", "total"} with its boxes counted; the lines of its `## Design` part, or None without one; and its notes:
    each other `#` or `##` heading with the lines under it, in the part's shape with "id" "", like a plan's `##
    Revised` note, kept so the drawer shows them. A note with no lines is left out. A heading as high as a part's
    that isn't one, like `## Testing`, ends the part above it; lines in a fence are an example, never a part or a
    box."""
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
    """Return the text and stat of the list at p's spec, then of its plan, each None when it isn't there.

    Each is read up to levers.DOC_READ_MAX; its parts after that aren't shown. A file that can't be read counts as
    not there."""

    out: list[tuple[str, os.stat_result] | None] = []
    for f in doc_paths(p):
        try:
            out.append(belowfiles.read_below(listindex.ROOT, f, limit=levers.DOC_READ_MAX, errors="replace"))
        except OSError:  # not written: an older list with no doc, a spec with no plan, or one not written yet
            out.append(None)
    return out


def doc_texts(p: str) -> tuple[str | None, str | None]:
    """Return the text of the list at p's spec and of its plan, each None when it isn't there."""
    spec, plan = _doc_reads(p)
    return (spec[0] if spec else None), (plan[0] if plan else None)


# what doc_open and with_doc_tests work out from a list's doc, by the list's path and its spec's and plan's identities
# as read (file_identity; None: not written), so it's worked out again only when one of them changed: a build asks for each row's
# doc several times, and each parse reads the standards guide
_DOCS: dict[tuple[str, tuple[int, ...] | None, tuple[int, ...] | None], tuple[list[str] | None, list[TestLine]]] = {}
_DOCS_MAX = 20_000  # lists kept, as _READ: the server runs for days


def _doc_worked(p: str) -> tuple[list[str] | None, list[TestLine]] | None:
    """Return the open boxes and the checks of the list at p's spec and plan; None with neither file.

    The open boxes are as doc_open answers them once the doc is written, None while it isn't; the checks are the
    doc's `Test:` lines. Kept by the files' identities, and worked out again only when one changes. Never changed by
    a caller: each reader copies what it hands on."""
    spec, plan = _doc_reads(p)
    if spec is None and plan is None:
        return None
    key = (p, spec and belowfiles.file_identity(spec[1]), plan and belowfiles.file_identity(plan[1]))
    hit = _DOCS.get(key)
    if hit is None:
        texts = (spec[0] if spec else None, plan[0] if plan else None)
        hit = (_open_boxes(*texts), doc_tests("\n".join(t for t in texts if t is not None)))
        if len(_DOCS) >= _DOCS_MAX:
            _DOCS.clear()  # bounded: what's asked next is worked out again
        _DOCS[key] = hit
    return hit


def read_doc(p: str) -> DocRead | None:
    """Return the product spec of the list at p for the drawer, with each part's boxes counted; else None.

    None with no spec. {"read": the rule ids its `Standards read:` line names, which an old spec has, "parts":
    [{"id", "title", "lines", "done", "total"}]}."""

    text = doc_texts(p)[0]
    if text is None:
        return None
    return {"read": standards.doc_named(text, standards.guide_rules()), "parts": doc_parts(text, DOC_PART)[1]}


def read_plan(p: str) -> PlanRead | None:
    """Return the implementation plan of the list at p, in the one shape every reader of it uses.

    {"read": the rule ids its `Standards read:` line names, "opening": its lines above its first heading, "design": the
    lines of its `## Design` part, None when it has none, "picked" and "turned_down" and the rest of the Design part
    (design_choice), "rules": {id: [name, text]} for each id in "read" (rules_said), "parts": [{"id": "P1", "title",
    "serves": ["S1", "S2"], "lines", "done", "total"}], "notes": its other parts, by heading, shown in the drawer and
    never counted as the plan's work, "risks": its Review Focus lines, "path": the file it was read from}. A part's
    `serves` is the spec ids its heading ends with, matched by id, never by words.

    An old spec held its own plan, with no plan file beside it (holds_plan): it reads as its plan, each S part a plan
    part serving itself, its opening the lines above its first part with their headings left out, as the drawer never
    showed them, and no design part: it was written before plans had one. A newer spec with no plan file yet has no
    plan: None. None also with neither file."""

    spec, plan = doc_texts(p)
    if plan is not None:
        before, parts, design, notes = doc_parts(plan, PLAN_PART)
        set_served_ids(parts)
        top = next((k for k, x in enumerate(before) if x.startswith("#")), len(before))
        known = standards.guide_rules()
        read = standards.doc_named(plan, known)
        return {
            "read": read,
            "opening": [x for x in before[:top] if not x.startswith(standards.DOC_READ)],
            "design": design,
            **design_choice(design),
            "rules": rules_said(read, known),
            "parts": parts,
            "notes": notes,
            "risks": read_risks(notes),
            "path": plan_path(p),
        }
    if spec is None or not holds_plan(spec):
        return None
    before, own, _, _ = doc_parts(spec, DOC_PART)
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


def set_served_ids(parts: list[DocPart]) -> None:
    """Set each plan part's spec ids from the end of its title, cut from the title; returns nothing.

    The parts are changed in place. A part whose title names no ids serves none: []."""
    for x in parts:
        m = SERVES.search(x["title"], max(0, len(x["title"]) - SERVES_TAIL))  # at its end: only the tail looked at
        m = m if m and SERVES_IDS.fullmatch(m.group(1).strip()) else None
        x["title"] = x["title"][: m.start()].rstrip() if m else x["title"]
        x["serves"] = _served(m.group(1)) if m else []


def _served(ids: str) -> list[str]:
    """Return the spec ids a plan part's title names, in order: each single id and each range's ids.

    A range runs from its first id to its last: "S3–S5" is S3, S4, S5. A range that runs backwards names none, as a
    list nothing reads does."""
    out: list[str] = []
    for a, b in SERVES_RANGE.findall(ids):
        first, last = int(a), int(b or a)
        out += [f"S{n}" for n in range(first, last + 1)]
    return out


PICKED = re.compile(r"^[-*]?\s*Picked:\s*(\S.*)$")  # the plan's Design part: the way chosen, and why
TURNED_DOWN = re.compile(r"^[-*]?\s*Turned down:\s*(\S.*)$")  # and the ways weighed and not chosen
COST = re.compile(r"^[-*]?\s*Cost:\s*(\S.*)$")  # what each loop, lookup or call it adds costs
REUSES = re.compile(r"^[-*]?\s*Reuses:\s*(\S.*)$")  # the helpers and parts it builds on, by name


WHY_NOT = " — "  # a Turned down line's way, then why not (standards.CHOICE_LINES)


def has_focus(plan: PlanRead) -> bool:
    """Whether the plan has a Review Focus part with a line under it.

    The part names the failures most likely to bite a person that no test covers yet, each given a test. It's one of
    the plan's notes, read by its heading as `## Design` is; a heading with nothing under it is left out of the
    notes, so it isn't one."""
    return any(REVIEW_FOCUS.match(n["title"]) for n in plan["notes"])


def design_choice(design: list[str] | None) -> DesignChoice:
    """Return the Design part's picked way, the ways turned down with why, its other lines and choices.

    {"picked": the words of its `Picked:` lines, "turned_down": [{"way", "why"}] for each `Turned down:` line, split
    at its first ` — `, each option on its own line with its reason; an old line with no dash is all its way, its why
    "". Each is [] when it has none. "design_rest": its other lines, for the drawer's fold, so the page never reads
    the format itself; "choices": the same lines as the Work tab's Decisions shows them, each in the way's own words
    (read_choices). With no Design part, all are empty."""
    lines = [x.strip() for x in design or []]
    downs = [m.group(1).strip().partition(WHY_NOT) for x in lines if (m := TURNED_DOWN.match(x))]
    picked = [m.group(1).strip() for x in lines if (m := PICKED.match(x))]
    turned: list[TurnedDown] = [{"way": way.strip(), "why": why.strip()} for way, _, why in downs]
    return {
        "picked": picked,
        "turned_down": turned,
        "design_rest": [x for x in lines if not (PICKED.match(x) or TURNED_DOWN.match(x))],
        "choices": read_choices(picked, turned, read_ways(lines)),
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


def read_ways(lines: list[str]) -> dict[str, str]:
    """Return the ways a Design part weighed, by their label in small letters; empty for unlabelled ways.

    Read from its `Ways weighed:` line, split at ";", else, in a plan with no such line, its first lines lettered A,
    B and on, one a line, stopping at a blank, Picked or Turned down line. Read only where the labels run in order
    from the first, a, b, c or 1, 2, 3, and there are two or more: {} for ways with no labels, which a Picked line
    can only name in words. A way's trailing full stop is left off."""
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
    """Return the label a Picked or Turned down line names its way by, and its words after; else None.

    The label is in small letters. None for a line that says its way in words."""
    m = _NAMED.match(said)
    if not m:
        m = _NAMED_WEIGHED.match(said)
        m = m if m and m.group(1).lower() in weighed else None
    return (next(g for g in m.groups() if g).lower(), _AFTER_LABEL.sub("", said[m.end() :])) if m else None


def read_choices(picked: list[str], turned: list[TurnedDown], weighed: dict[str, str]) -> list[Choice]:
    """Return a Design part's Picked and Turned down lines as the Decisions rows, the picked first.

    Each row is {"picked", "way", "why"}. A line that names its way only by a label said nothing with the numbered
    ways not on screen, and many plans name their way so. A line that names its way in words is as written. One that
    names it by a label (_named) says the way's own words from `Ways weighed:` (read_ways), with the line's own words as
    its why; with no words for the label there, its own words after the label, unless they only give a reason
    ("because …") or name another way by its label; and with neither, it isn't a row: the plan's file has it. A
    Picked line in its own words is split at its form's first ", because " (WHY_PICKED) into the choice and its why,
    so every row reads the same; with none, it stays whole. A why that names another way by its label isn't said. A
    Turned down line whose why goes on to another way (_NEXT_WAY) is one row for each, and one with no words is no
    row."""
    out: list[Choice] = []

    def own(words: str) -> str:
        """Return a line's words, or "" when they name another way by its label."""
        return "" if _NAMES_ANOTHER.search(words) else words

    def said(words: str) -> Choice:
        """Return a Picked line written in words as a row, split into the way and its why at ", because "."""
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


# the plan's own mark for the test that covers a risk, on the risk's line: "Test:", "Test passed:", "Test failed:"
RISK_TEST = re.compile(r"\bTest(?: passed| failed)?:[ \t]*")
# a risk's test that only points into the plan ("in P1", "P2's test"), and one named by a code name (a test module, a
# file, a flag, code in backticks): notes for the agent, which stay in the plan's file
RISK_IN_PART = re.compile(r"^(?:in\s+)?P\d{1,2}\b", re.I)
RISK_CODE = re.compile(r"`|\w_\w|\w\.(?:py|mjs|js|ts|md|json|sh)\b|(?:^|\s)--\w")
# what a person expects, ending on a pointer to the plan part that tests it: "…stay signed in. Test in P1."
RISK_TESTED_IN = re.compile(r"\bTest in P\d{1,2}\b[^.]*\.?$")


# a risk as Shabash writes one from a thread's record (threadfiles): `- Risk: <its words>`, and on the line under it,
# when a check covers it, `Check: <the check's words>`. Its words are the whole of the line after the label, never
# split, so they can hold a colon or `Test:`; a plan written by hand has neither line
RISK_OWN = re.compile(r"^Risk:\s+(\S.*)$")
RISK_CHECK = re.compile(r"^Check:\s+(\S.*)$")


def read_risks(notes: list[DocPart]) -> list[Risk]:
    """Return a plan's Review Focus lines as risks, each with what's expected and what checks it.

    Each is {"text": the input or failure it names, "expects": what a person expects then, "covered": the check that
    covers it}. A line that names its test is split at the plan's own `Test:` mark (RISK_TEST), the test without who
    ran it (split_by), and that test is "covered" only when it's said in words a person could try: not a pointer to a plan
    part (RISK_IN_PART) or a code name (RISK_CODE), which most such lines are. Any other line is split at its first
    `: ` (standards.FOCUS_LINES: each names the case, then what a person would expect), its pointer to the part that
    tests it left off (RISK_TESTED_IN); a line with neither is all its text. An empty line, the line that says there
    are none, and a line that is only a `Test:` are no risk. A line Shabash wrote from a record (RISK_OWN) is all its
    text, without its label, and its "covered" is the `Check:` line right under it (RISK_CHECK), "" with none."""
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
            if not said or listchecks.RISK_NONE.match(said) or (mark and not mark.start()):
                continue
            text, expects, covered = said, "", ""
            if mark:
                text, covered = said[: mark.start()], listchecks.split_by(said[mark.end() :])[0].strip()
                if RISK_IN_PART.match(covered) or RISK_CODE.search(covered):
                    covered = ""
            else:
                text, _, expects = said.partition(": ")
                expects = RISK_TESTED_IN.sub("", expects.strip()).strip()
            out.append({"text": text.strip().rstrip(":").rstrip(), "expects": expects, "covered": covered})
    return out


def rules_said(read: list[str], known: dict[str, tuple[str, str]]) -> dict[str, list[str]]:
    """Return each rule a doc's standards line names, with its name and whole text, by its id.

    {id: [its name, its whole text]}, from the guide Claude is given (known, standards.guide_rules), so the drawer
    opens a rule's text in place. Raises KeyError for an id that isn't in known."""
    return {k: list(known[k]) for k in read}


def holds_plan(spec: str) -> bool:
    """Whether a spec holds its own plan: it has boxes outside a fenced example.

    Every old spec had its plan's boxes in it, a few of them outside an S part; a newer spec has none, its boxes
    being the plan file's. The one test of which shape a spec is: doc_written, read_plan and so the drawer and the
    hooks."""
    fenced = False
    for line in spec.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and ITEM.match(line):
            return True
    return False


def doc_written(p: str) -> bool:
    """Whether the thread's doc for the list at p is written: a plan, or an old spec that holds its own."""
    return _written(*doc_texts(p))


def _written(spec: str | None, plan: str | None) -> bool:
    """Whether a doc with these texts is written: it has a plan, or an old spec that holds its own plan.

    None for a text means its file isn't written. A plan needs no spec beside it: the to-do list is the spec
    (standards.DOCS_SHAPE)."""
    return plan is not None or (spec is not None and holds_plan(spec))


def _self_served(own: list[DocPart]) -> list[DocPart]:
    """Return a spec's parts as the plan's parts, each serving itself, for a spec that holds its own plan.

    The parts are copied, never changed."""
    return [{**x, "serves": [x["id"]]} for x in own]


def doc_files(p: str) -> list[tuple[str, str]]:
    """Return the path and text of the list's spec and plan, those written; empty with design checks off.

    Design checks are the person's switch in Settings."""

    if not flags.person_on("design_checks"):
        return []
    return [(f, t) for f, t in zip(doc_paths(p), doc_texts(p)) if t is not None]


def step_said(text: str) -> str:
    """Return a list step's words as the page shows them, without the spec id at their end.

    The id is how the step is matched, never shown. Only the line's tail is looked at, after its trailing spaces: a
    pattern starting with a run of spaces retries at each one. Text with no id comes back as it is."""
    t = text.rstrip()
    m = STEP_ID.search(t, max(0, len(t) - 6))
    return t[: m.start()].rstrip() if m else text


def with_doc_tests(p: str, tests: list[TestLine]) -> list[TestLine]:
    """Return the list's checks, then its thread doc's, with the doc's hidden while design checks are off.

    The testing plan is part of the implementation plan: the doc's checks are its spec's and its plan's, under each
    part and in a `## Testing` part, read as the list's are. A check on both, by its words, is the list's. With
    design checks off the doc's are hidden, as doc_files hides them; the list's are copied either way."""

    return and_doc_tests(p, tests) if flags.person_on("design_checks") else tests + []


def and_doc_tests(p: str, tests: list[TestLine]) -> list[TestLine]:
    """Return the list's checks, then its doc's not already on it, whatever the design checks switch says.

    A doc file's own path gets its tests back unchanged."""
    if p.endswith(DOC_FILES):  # the doc itself is never a list with a doc
        return tests
    worked = _doc_worked(p)
    have = {base.make_plain_line(t["text"]) for t in tests}
    return tests + [t.copy() for t in (worked[1] if worked else []) if base.make_plain_line(t["text"]) not in have]


def doc_tests(text: str) -> list[TestLine]:
    """Return the doc's checks, each tagged with the id of the spec step or plan part it's written under.

    So the drawer shows a step's checks with it, by id: one list of steps. One under no part, like the `## Testing`
    part's, has none. A heading as high as a part's ends the part above it, as doc_parts reads."""
    out: list[TestLine] = []
    part, chunk = "", list[str]()
    for line in [*text.splitlines(), "# end"]:
        m = DOC_PART.match(line) or PLAN_PART.match(line)
        if m or re.match(r"^#{1,2}\s", line):
            out += [{**t, "part": part} if part else t for t in listchecks.tests_in("\n".join(chunk))]
            part, chunk = (m.group(1) if m else ""), []
        chunk.append(line)
    return out


def doc_open(c: ListFile | None) -> list[str]:
    """Return the open plan boxes of an old doc that Claude has to do; a plan has no build parts now.

    Each ends with its part's id, in order. A person's question (`You:`) or check (`Test (you):`) waits for them,
    after the PR. [] with no list or doc, or with design checks off, which hide the doc. A spec with no plan yet
    gives one item, to write the plan, while the work is open, and [] once its steps are done. Otherwise a list's doc
    could have boxes open under Follow-up while its list was all ticked and be called finished."""

    if not (c and c.get("path") and flags.person_on("design_checks")):
        return []  # with design checks off the doc is hidden, and holds nothing back (doc_files)
    # a recorded thread's from its record (threadview.plan_boxes): None while it has no plan, which is then what's open
    worked = (c.get("plan_boxes"), []) if c.get("recorded") else _doc_worked(c["path"])
    if worked is None:
        return []  # no doc written
    if worked[0] is None:  # a spec with no plan yet: the plan is the next thing to do while the work is
        if endsteps.steps_done(c):  # open; once it's finished a plan is paperwork, and nothing is held for it
            return []
        if c.get("recorded"):  # its plan is saved through the helper, and Shabash writes its file from the record
            return ["Save its plan with save_plan"]

        return [f"Write its implementation plan at `{standards.shorten_shown_path(plan_path(c['path']))}`"]
    return list(worked[0])


def _open_boxes(spec: str | None, plan: str | None) -> list[str] | None:
    """Return the doc's open boxes from its spec and plan texts, each ending in its part id, else None.

    None when the doc isn't written. Each text is None when that file isn't written. As doc_open answers them, read
    as read_plan and read_doc read the files."""
    boxes = open_parts(spec, plan)
    return None if boxes is None else [f"{text} ({part})" for part, text in boxes]


def open_parts(spec: str | None, plan: str | None) -> list[tuple[str, str]] | None:
    """Return an old doc's open plan boxes, by part id; None if unwritten.

    None when the doc isn't written. Each is (its part's id, its words). A person's `You:` step and `Test (you)` or
    `Test (team)` lines are left out. A spec step no plan part builds is no longer open work: the plan is the design
    doc, with no build parts, so a task is never held to write one. The plan parts built here are changed in place."""
    import threadlog  # lazy: start-up, a hook that reads no doc's parts never loads the log reader

    if not _written(spec, plan):
        return None
    steps = doc_parts(spec or "", DOC_PART)[1]
    if plan is not None:
        parts = doc_parts(plan, PLAN_PART)[1]
        set_served_ids(parts)
    else:
        parts = _self_served(steps)
    return [
        (part["id"], ln["text"])
        for part in parts
        for ln in part["lines"]
        if ln.get("done") is False
        and not threadlog.is_persons_step(ln["text"])
        and not re.match(r"\s*test\s*\((you|team)", ln["text"], re.I)
    ]
