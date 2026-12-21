"""Keep each checklist's record of steps, and say which were taken off it unticked.

The record is beside the checklists folder, one steps.json per company. Only the move of an old task into its log reads
it (oldthreads.py): kept_steps is its one way in.
"""

from __future__ import annotations

import json, os, re
import base, belowfiles, endsteps, levers, listindex, liststeps

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Callable, Iterable
    from records_carried import ListStep, StepEntry

    # a line under Follow-up or In review as kept_steps follows it: its words, whether it's ticked, and whether it's
    # under Follow-up (True) or In review (False)
    _There = tuple[str, bool, bool]


def steps_root() -> str:
    """Return the folder that keeps every step each company's checklists ever had.

    kept_steps keeps them there: beside the checklists folder, never in it, since Claude may edit that
    folder, so a list made shorter there can't take its old steps, or the person's say on them, with it.
    """
    return os.path.join(os.path.dirname(listindex.ROOT), "steps")


_LEDGERS: dict[str, tuple[tuple[int, int, int], dict[str, object]]] = {}  # steps.json path -> (its stat, parsed)
_LEDGERS_MAX = 64  # companies, as _INDEXES


def _ledger_at(p: str) -> tuple[str, str, str] | None:
    """Return where a company's open checklist has its record of steps, or None for anything else.

    It's (the company's folder name, its record of steps, the list's name in it) for the list at p.
    Anything else is the task mailbox, a job, or a list put away.
    """
    names = belowfiles.names_below(listindex.ROOT, p)
    if not names or len(names) < 2 or names[0].startswith(("_", ".")) or names[1] == "done":
        return None
    return names[0], os.path.join(steps_root(), names[0], "steps.json"), "/".join(names[1:])


def _ledger(lp: str, copy: bool = True) -> dict[str, object]:
    """Read a company's record of every step its checklists had, empty when there's none.

    It's {list: {"steps": [[text, ticked when last seen]], "gone": [taken off unticked], "agreed": [gone,
    and the person said drop it], "parked": [[a Follow-up or In review line steps moved to, ticked when
    last seen]], "seen": [the Follow-up and In review lines at the last read], "told": [the steps an older
    build told the agent to take off, so they hold nothing]}}, a fresh dict the caller may change; {}, too, when
    it doesn't parse.

    Parsed again only when the file changed. copy=False hands back the kept dict itself, for a reader that never
    changes it: copying the whole record for each list read would be a large part of building Work, once per list.
    """
    try:
        text, st = belowfiles.read_below(steps_root(), lp)
    except OSError:
        return {}  # no record yet
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _LEDGERS.get(lp)
    if hit and hit[0] == key:
        return json.loads(json.dumps(hit[1])) if copy else hit[1]
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = {}  # a broken record: the steps are recorded again from the lists as they are now
    d: dict[str, object] = parsed if isinstance(parsed, dict) else {}
    if len(_LEDGERS) >= _LEDGERS_MAX:
        _LEDGERS.clear()
    _LEDGERS[lp] = (key, d)
    return json.loads(json.dumps(d)) if copy else d


def build_step_entry(d: dict[str, object], name: str) -> StepEntry:
    """One list's record in a company's record of steps, in its one shape."""
    got = d.get(name)
    e: dict[str, object] = got if isinstance(got, dict) else {}

    def said(k: str) -> list[object]:  # one of its lists, as the file has it
        return base.ensure_list(e.get(k))

    steps = [x for x in said("steps") if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)]
    parked = [x for x in said("parked") if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)]
    return {
        "steps": [(str(t), bool(x)) for t, x in steps],
        "gone": [str(x) for x in said("gone")],
        "agreed": [str(x) for x in said("agreed")],
        # the Follow-up and In review lines steps moved to, and whether each was seen ticked (kept_steps)
        "parked": [(str(t), bool(x)) for t, x in parked],
        # the Follow-up and In review lines at the last read, plain: which are new (kept_steps)
        "seen": [str(x) for x in said("seen")],
        # the steps Shabash told Claude to take off the list (an older build's told_off): taken off, they hold nothing
        "told": [str(x) for x in said("told")],
    }


def save_step_entry(p: str, change: Callable[[StepEntry], None]) -> None:
    """Change one checklist's record of steps and save it.

    change(entry) edits it in place under the record's lock, read fresh inside it, so the person's say on
    a step is never lost to a write made at the same moment. A record that can't be written (a link, a
    full disk) raises its OSError to the caller, who knows why it can do without (kept_steps).
    """
    at = _ledger_at(p)
    if not at:
        return
    co, lp, name = at
    with listindex.make_company_lock(co, steps_root()):
        d = _ledger(lp)
        e = build_step_entry(d, name)
        change(e)
        if e == build_step_entry(d, name):
            return
        d[name] = e
        # lists put away or gone: their record goes with them, so the file holds only open lists
        for k in [k for k in d if k != name and not listindex.is_file(os.path.join(listindex.ROOT, co, k))]:
            del d[k]
        belowfiles.replace_below(steps_root(), lp, json.dumps(d, indent=1, sort_keys=True), mode=0o600)


def _stems(t: object) -> set[str]:
    """Return a step's words cut to their stems, so a reworded step is still known.

    "Added" and "add" are one, "users" and "user" too, and glue words are left out.
    """
    return {re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 4 else w for w in liststeps.step_words(t)}


def score_alike(old: str, new: str) -> float:
    """Score how surely one step is another reworded, from 0 to 1.

    The score is the share of the shorter one's stems the other has (1.0 for the same words), 0 below the
    bar (levers.STEP_ALIKE_PERCENT_MIN).
    """

    a, b = _stems(old), _stems(new)
    if not a or not b:
        return 0.0
    x = len(a & b) / min(len(a), len(b))
    return x if x * 100 >= levers.STEP_ALIKE_PERCENT_MIN else 0.0


def _pairs(old: list[str], now: list[str]) -> dict[int, int]:
    """Match each old step to the step it is now, each one at most once.

    It's {old step: the step it is now}, by position: the same words first, then the surest rewordings.

    Two old steps never become one, so a step gone is never counted twice.
    """
    out: dict[int, int] = {}
    used: set[int] = set()
    plain = [base.make_plain_line(x).lower() for x in now]
    for j, t in enumerate(old):
        k = next((k for k, x in enumerate(plain) if k not in used and x == base.make_plain_line(t).lower()), None)
        if k is not None:
            out[j] = k
            used.add(k)
    scored = sorted(
        (
            (score_alike(t, x), j, k)
            for j, t in enumerate(old)
            if j not in out
            for k, x in enumerate(now)
            if k not in used
        ),
        key=lambda z: -z[0],
    )
    for score, j, k in scored:
        if score and j not in out and k not in used:
            out[j] = k
            used.add(k)
    return out


def _place(there: list[_There], texts: list[str], ks: list[int]) -> dict[int, int]:
    """Return which line of there each text is now, one to one.

    Each answer is one of ks.

    The same words first, then the surest rewording among Follow-up's lines (_pairs). An In review line matches by
    the same words only, since In review also holds steps there from the start and a loose match there would hide a
    real drop ("Write the migration" against "Migration applied with the commit").
    """
    out: dict[int, int] = {}
    for j, t in enumerate(texts):
        k = next(
            (
                k
                for k in ks
                if k not in out.values()
                and base.make_plain_line(there[k][0]).lower() == base.make_plain_line(t).lower()
            ),
            None,
        )
        if k is not None:
            out[j] = k
    rest = [j for j in range(len(texts)) if j not in out]
    loose = [k for k in ks if k not in out.values() and there[k][2]]
    for a, b in _pairs([texts[j] for j in rest], [there[k][0] for k in loose]).items():
        out[rest[a]] = loose[b]
    return out


def _parked_now(
    e: StepEntry, there: list[_There], old: list[str], pairs: dict[int, int]
) -> tuple[set[int], list[tuple[str, bool]], list[str]]:
    """Return the old steps moved to the list's ending, the parked lines now, and those gone from there.

    A step moved under Follow-up or In review is still the list's: the line it went to is kept on record (parked) and
    followed from read to read as the list's own steps are. Reworded there it's still there, seen ticked there it's
    done, and gone from there unticked it counts as taken off. Only a step with a line of its own there counts as
    moved: of two moved to one line, one counts. A parked line gone unticked whose place a new unticked Follow-up line
    took in the same write was rewritten, one for one, in order; new means not under Follow-up or In review at the
    last read.
    """
    held = _place(there, [t for t, _ in e["parked"]], list(range(len(there))))
    free = [k for k in range(len(there)) if k not in set(held.values())]
    gave = [j for j in range(len(old)) if j not in pairs]
    to = _place(there, [old[j] for j in gave], free)
    moved = {gave[a] for a in to}
    parked: list[tuple[str, bool]] = [
        (there[held[j]][0], was or there[held[j]][1]) for j, (_, was) in enumerate(e["parked"]) if j in held
    ]
    parked += [(there[k][0], there[k][1]) for a, k in to.items() if not e["steps"][gave[a]][1]]
    was_there = set(e["seen"])
    took_up = set(held.values()) | set(to.values())
    new = [
        k
        for k in free
        if k not in took_up
        and there[k][2]
        and not there[k][1]
        and base.make_plain_line(there[k][0]).lower() not in was_there
    ]
    left = [t for j, (t, was) in enumerate(e["parked"]) if j not in held and not was]
    parked += [(there[k][0], False) for k in new[: len(left)]]
    return moved, parked, left[len(new) :]


def _gone_now(
    e: StepEntry,
    items: list[ListStep],
    pairs: dict[int, int],
    moved: set[int],
    left: list[str],
) -> list[str]:
    """Return every step taken off the list unticked, the ones taken off before included.

    A step taken off before and back on the list now (put back, by Claude or the person) isn't gone: back as a new
    line of this write, or in its own words whatever else the write did. An unticked step whose place a new unticked
    step took in the same write was rewritten, not taken off, one for one, in order: the list is as long as before, so
    it can't have been shortened into finished ("Add the export button" -> "Put a Download CSV link in the toolbar").
    Nothing counts as taken off in a write that also ticked something (a step ticked, or a new ticked step).
    """
    now = [i["text"] for i in items]
    fresh = [k for k in range(len(items)) if k not in set(pairs.values())]
    ticked = any(items[k]["done"] and not e["steps"][j][1] for j, k in pairs.items()) or any(
        items[k]["done"] for k in fresh
    )
    taken = [*e["gone"], *(t for t in left if t not in e["gone"])]
    back = _pairs(taken, [now[k] for k in fresh])
    here = {base.make_plain_line(x).lower() for x in now}
    gone = [t for j, t in enumerate(taken) if j not in back and base.make_plain_line(t).lower() not in here]
    took = len([k for i, k in enumerate(fresh) if i not in set(back.values()) and not items[k]["done"]])
    lost = [j for j, (_, was) in enumerate(e["steps"]) if j not in pairs and j not in moved and not was]
    rewritten = set(lost[:took])
    for j, (text, was) in enumerate(e["steps"]):
        if j not in pairs and j not in moved and j not in rewritten and not was and not ticked and text not in gone:
            gone.append(text)
    return gone


def _holding(gone: list[str], agreed: list[str], told: list[str], follow: list[str]) -> list[str]:
    """Return the steps taken off that still hold the list open.

    Not one the person agreed to drop, matched by its words whatever marks they carry (`Test:` and Test: are one
    step). Not one under Follow-up now in its own words, which is kept as one moved there in the same write is and
    counts again once taken off Follow-up too; its exact words only, so a short or loose Follow-up line written later
    never hides a step taken off earlier ("Docs" would hide "Update the docs for the export"). Not a git step
    (endsteps.is_ending), which was never the work and could only be ticked by the merge it held. Not one Shabash told
    the agent to take off (an older build's told_off), which would otherwise be a step only the person can drop.
    """
    later = {base.make_plain_line(x).lower() for x in follow}
    said = {base.make_plain_line(a).replace("`", "").lower() for a in [*agreed, *told]}
    under = [t for t in gone if base.make_plain_line(t).lower() in later]
    return [
        t
        for t in gone
        if base.make_plain_line(t).replace("`", "").lower() not in said and t not in under and not endsteps.is_ending(t)
    ]


def kept_steps(
    p: str,
    items: list[ListStep],
    seeded: bool = False,
    follow: Iterable[str] = (),
    same: Iterable[str] = (),
    done: Iterable[str] = (),
) -> list[str]:
    """Return the steps gone from the list unticked that the person hasn't agreed to drop.

    A list can't be shortened into finished. Shabash keeps every step a list ever had beside the checklists folder
    (steps_root), and records new ones and ticks as it reads them.

    A false "dropped" holds finished work open, so a step counts as dropped only when it clearly vanished unticked and
    nothing took its place: never when it's still there reworded (_pairs, one to one), moved under Follow-up (follow)
    or In review (same), was ticked when last seen, or went in a change that also ticked something (reworded as done,
    split into done parts, or ticked and taken off in one write, which can't be told apart). Shabash's own draft
    (seeded) isn't recorded until Claude has checked it against the code.
    """
    at = _ledger_at(p)
    if not at or seeded:
        return []
    e = build_step_entry(
        _ledger(at[1], copy=False), at[2]
    )  # build_step_entry makes its own lists: the kept record is never changed
    old = [t for t, _ in e["steps"]]
    now = [i["text"] for i in items]
    pairs = _pairs(old, now)
    follow = list(follow)
    ended = {base.make_plain_line(x).lower() for x in done}
    there: list[_There] = [(t, base.make_plain_line(t).lower() in ended, True) for t in follow] + [
        (t, base.make_plain_line(t).lower() in ended, False) for t in same
    ]
    moved, parked, left = _parked_now(e, there, old, pairs)
    seen = [base.make_plain_line(t).lower() for t, _, _ in there]
    gone = _gone_now(e, items, pairs, moved, left)
    steps = [(i["text"], i["done"]) for i in items]
    # a step agreed dropped and on the list again is the list's again: taken off once more, it counts
    agreed = [
        t
        for t in e["agreed"]
        if not any(base.make_plain_line(t).lower() == base.make_plain_line(x).lower() for x in now)
    ]
    if (steps, gone, agreed, parked, seen) != (e["steps"], e["gone"], e["agreed"], e["parked"], e["seen"]):

        def write(x: StepEntry) -> None:
            x["steps"], x["gone"], x["agreed"], x["parked"], x["seen"] = steps, gone, agreed, parked, seen

        try:
            save_step_entry(p, write)
        except OSError:
            # this read's answer is worked out above, in memory, and right without the record: the move reads each
            # list once, so a record that lags by this read changes nothing it writes; errors.log says so
            base.log_failure("oldthreads.kept_steps")
    return _holding(gone, agreed, e["told"], follow)
