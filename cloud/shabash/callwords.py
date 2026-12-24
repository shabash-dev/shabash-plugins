"""Check the words of a call that saves a task, a plan or a decision.

Each function answers with what's wrong, as lines, which callrefusals gathers for the whole call.
"""

from __future__ import annotations

import re
import levers, logshapes

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Callable, Iterable, Mapping
    import records_task


CALLS = ("save_task", "save_plan", "start_ask", "add_decision", "approve_plan")
# a check's, as a refusal says it to the agent that reads it: `you` is the person
WHOSE = {"agent": "the agent's", "you": "the person's", "team": "the team's"}


OLD = (
    "this thread was started before the record: it keeps its own files "
    "(work, save_plan, start_ask and add_decision are for a new thread)"
)
IDS = {"R": "an ask", "Q": "a question", "C": "a check", "D": "a decision", "K": "a risk"}  # what each letter names
PLACES = {"asks": "ask", "questions": "question", "checks": "check", "decisions": "decision", "risks": "risk"}
# every field each call takes: its own ("") and those of each record in one of its lists (a plan's `asks`: of each
# ask's part). The helper's schema only names them; a field that isn't here is refused by its name
_TASK = (
    "session task work asks questions did id follows ignored short owner hands_off later not_before park until repos route scope "
    "problem success non_goals before after"
)
PICTURE = ("before", "after")  # the spec's picture: What changes, on the Work tab
SPEC_PARTS = ("problem", "success", "non_goals", *PICTURE)  # save_task's product spec, kept in a `spec` line
_PLAN = "session work asks checks cause approach decisions turned_down risks no_risks cost reuses standards docs decides outcomes"
TAKES: dict[str, dict[str, tuple[str, ...]]] = {
    "save_task": {
        "": tuple(_TASK.split()),
        "asks": ("id", "text", "type"),
        "questions": ("id", "text", "pick", "button", "ask"),
    },
    "save_plan": {
        "": tuple(_PLAN.split()),
        "asks": ("folders", *logshapes.STEP_CODE, *logshapes.STEP_PLAN),
        "checks": ("id", "ask", "text", "whose", "way", "run"),
        "decisions": ("id", "picked", "why"),
        "turned_down": ("way", "why"),
        "risks": ("id", "text", "check", "then"),
        "outcomes": ("when", "then", "kind"),
    },
    "start_ask": {"": ("session", "ask")},
    "add_decision": {"": ("session", "text", "why", *logshapes.DECISION_NAMES, "result")},
    "approve_plan": {"": ("session",)},
}
# what to send for a field a call no longer takes: a plan's per-ask spec parts moved to the task's own spec
# (the checklist is the product spec, the plan the design doc)
_TO_SPEC = "say it in save_task's problem, success, non_goals, before or after"
IN_PLACE = {
    "todo": "use asks",
    "start": "leave it out",  # what starts the work is the same before and after it
    **dict.fromkeys(("cases", "before", "after", "where", "not_when"), _TO_SPEC),
}


def read_said(v: object) -> str:
    """A text an agent gave, or nothing for a blank or anything that isn't text."""
    return v.strip() if isinstance(v, str) else ""


def read_words(v: object) -> list[str]:
    """Return a list of texts an agent gave, or an empty one when anything in it isn't text with words.

    It's also empty when what the agent gave isn't a list.
    """
    if not isinstance(v, list):
        return []
    said = [x for x in v if isinstance(x, str) and x.strip()]
    return said if len(said) == len(v) else []


def list_given(v: object) -> bool:
    return v is not None and v != "" and v != []


def is_one_line(v: object) -> bool:
    """Whether a text an agent gave is one line.

    One line is as every reader of the three files splits one (str.splitlines). Anything that isn't text counts as
    one.
    """
    return not isinstance(v, str) or v.splitlines() in ([], [v])


def find_line_breaks(said: Mapping[str, object], of: str = "") -> list[str]:
    """List the refusal of each text in a call that holds a line break.

    Each is named as the call's other refusals name it (`R1's after`, `check 3's text`, `cause`).

    Each text is written as one line of the thread's list, spec or plan, so a second line in one would be read there
    as a line of its own: a step ticked, a Proof, a check passed.
    """
    out: list[str] = []
    for k, v in said.items():
        if isinstance(v, dict):  # a plan's asks, each under its ID
            for i, part in v.items():
                out += find_line_breaks(part, f"{i}'s ") if isinstance(part, dict) else []
            continue
        whole = True
        for n, x in enumerate(v if isinstance(v, list) else [v], 1):
            if isinstance(x, dict):  # a record of a list: by its ID, or its place
                name = x["id"] if read_said(x.get("id")) and is_one_line(x["id"]) else f"{PLACES.get(k, k)} {n}"
                out += find_line_breaks(x, f"{name}'s ")
            whole = whole and is_one_line(x)
        out += [] if whole else [f"{of}{k} has a line break"]
    return out


def name_choices(words: tuple[str, ...]) -> str:
    return " or ".join(filter(None, (", ".join(words[:-1]), words[-1])))


def find_extra_fields(call: str, level: str, name: str, item: Mapping[str, object]) -> list[str]:
    """List the refusal of each field a call doesn't take, by its name.

    So nothing passes here and is refused when its line is written.

    Name: whose field it is (`the call`, `R1`, `check 2`).
    """
    more = [k for k in item if k not in TAKES[call][level]]
    return [f"{name} has {k}, which {call} doesn't take" + (f": {IN_PLACE[k]}" if k in IN_PLACE else "") for k in more]


def find_unknown_id(sent: object, have: Iterable[str], letter: str, of: str = "", its: str = "") -> list[str]:
    """Refuse an ID Shabash never gave for that kind of thing, or return nothing for one it did.

    An agent never makes one up.

    Another thing's ID by what it isn't (`C1 isn't an ask`), any other as not in the log. its: whose ID it is (`check
    2's `), said for one that isn't a text, which has no words of its own to be named by.
    """
    if isinstance(sent, str) and sent in have:
        return []
    if any(x != letter and logshapes.parse_number(sent, x) is not None for x in IDS):
        return [f"{of}{sent} isn't {IDS[letter]}"]
    return [f"{of}{read_said(sent) or its + 'ID'} isn't in the log"]


def name_items(
    call: str, args: Mapping[str, object], field: str, letter: str, have: Iterable[str], out: list[str]
) -> list[tuple[str, Mapping[str, object]]]:
    """Return each record in one of a call's lists with the name a refusal gives it.

    That's its ID when it sends one the log has, else its place (`check 2`).

    Refused: a list that isn't one, an ID the log doesn't have or one sent twice, and a field the call doesn't take.
    One that isn't a record reads as an empty one, so it's named for all it lacks.
    """
    v = args.get(field)
    if not isinstance(v, list):
        out += [f"{field} isn't a list"] if list_given(v) else []
        return []
    have, seen, named = set(have), set[str](), []
    for i, x in enumerate(v, 1):
        item: Mapping[str, object] = x if isinstance(x, dict) else {}
        name, sent = f"{PLACES.get(field, field)} {i}", item.get("id")
        if letter and list_given(sent):
            out += find_unknown_id(sent, have, letter, its=f"{name}'s ") or (
                [f"{sent} is given twice"] if sent in seen else []
            )
            if isinstance(sent, str) and sent in have:
                name = sent
                seen.add(sent)
        out += find_extra_fields(call, field, name, item)
        named.append((name, item))
    return named


# code in a line a person reads (standards/docs.md's copy brief): a backtick, a path or a file's name. A path is a
# word with a / that ends in a file's ending (`tools/stage.py`) or has two (`web/app/page`), so `and/or`, `5/5` and
# `shaba.sh/security` are words; a file's name counts only when the thread's repo has that file (Facts' `file`), so
# `Next.js` and `shaba.sh` are words too. A check's `run` is where code goes, and is never read for it
TICKS = re.compile(r"`[^`]*`?")  # a backtick's span, to its closing one or the line's end
EDGES = "()[]{}<>,;:!?\"'"  # what may stand around a file's name in a line: `(lift.swift + plantdeck.py)`


def _path(word: str, folder: Callable[[str], bool]) -> bool:
    """Whether a word of a line is a file or folder path.

    It is when it starts at a folder (`./`, `~/`, `/`), or when its parts between slashes, none empty (a web address
    has `//`), end in a file's ending that starts with a letter (`stage.py`, never `2.5`) or start at a folder the
    repo has (`web/app`), so `read/write/delete` and `12/3/2026` are words.

    Folder: whether the thread's repo has a folder of that name at its top.
    """
    w = word.strip(EDGES).rstrip(".")
    parts = w.split("/")
    if len(parts) < 2:
        return False
    if w.startswith(("./", "~/", "/")):
        return bool(parts[-1])
    end = parts[-1].rpartition(".")
    return all(parts) and ((bool(end[0]) and end[2][:1].isalpha()) or folder(parts[0]))


JOINERS = ("+", "&", "and", "/", "")  # a word that only joins two others, left with nothing after it once code is out


def refuse_code_words(name: str, text: str, how: str, facts: records_task.Facts) -> list[str]:
    """Refuse a line people read when it holds code, and offer the line without it.

    The refusal says the rule, and the line offered ends on no joiner left without its other half (`Plant tools`,
    never `Plant tools +`).

    How: where the code goes instead, said after the rule. facts: the files and folders the thread's repo has.
    """
    words = TICKS.sub("", text).split()
    paths = [w for w in words if _path(w, facts["folder"])]
    named = [w for w in words if "." in w.strip(EDGES + ".") and w not in paths and facts["file"](w.strip(EDGES + "."))]
    marks = [m for m, hit in (("a backtick", "`" in text), ("a path", paths), ("a file name", named)) if hit]
    if not marks:
        return []
    kept = [w for w in words if w not in paths and w not in named]  # each code's word
    left = re.sub(r"\(\s*\)", "", " ".join(kept)).split()
    while left and left[-1].strip(EDGES + "-") in JOINERS:
        left.pop()
    bare = " ".join(left).strip(" ,;:-")
    fix = f', as "{bare}"' if bare else ""
    return [
        f"{name} holds {name_choices(tuple(marks))}: write what a person sees, with no code or file names{fix}{how}"
    ]


def add_missing_words(name: str, item: Mapping[str, object], fields: tuple[str, ...]) -> list[str]:
    return [f"{name} has no {f}" for f in fields if not read_said(item.get(f))]


def is_plain_path(folder: str, name: bool = False) -> bool:
    """Whether a folder an agent named is a plain path a repo can hold.

    Relative, with no `..` part, no leading `-` and none of git's pattern marks. name: one folder's name, with no `/`
    and not `.`.
    """
    parts = folder.split("/")
    off = folder.startswith(("/", "-")) or ".." in parts or any(c in folder for c in "*?[")
    return not off and not (name and (len(parts) > 1 or folder == "." or "\\" in folder))


def refuse_long(name: str, text: object, most: int, shape: str) -> str:
    """The refusal of a text with more words than its place on the Work tab takes, or "" for one that fits.

    shape is what it's drawn as, such as one line. A text not given fits."""
    n = len(read_said(text).split())
    return f"{name} is {n} words, {most} at most: {shape}" if n > most else ""


def refuse_long_box(name: str, text: object) -> str:
    """The refusal of a plan's label with too many words, or "" for one that fits."""
    return refuse_long(name, text, levers.PICTURE_WORDS_MAX, "one box")


def refuse_long_button(name: str, question: Mapping[str, object]) -> list[str]:
    """Return why a question's button can't be drawn: more words than a button holds, or none.

    A question with no button gives nothing."""
    words = len(read_said(question.get("button")).split())
    if not list_given(question.get("button")) or 0 < words <= levers.BUTTON_WORDS_MAX:
        return []
    return [f"{name}'s button is {words} words, 1 to {levers.BUTTON_WORDS_MAX}: the verb it does (Appeal)"]
