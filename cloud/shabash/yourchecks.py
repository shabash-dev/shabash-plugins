"""The checks a repo gets: yours (~/.shabash/checks.json) as you chose them for it on Workflow, or its team
standard's. One rule for the engine (a job's checks, the app's Checks) and for the hooks, which ask the agent to do
them in its own chat (checks_note). And the line an agent says them done with, read alike by the receipt and the hooks."""

from __future__ import annotations

import re

import base, repochoices

TYPE_CHECKING = False  # never true when it runs
if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from typing_extensions import TypeGuard
    from records_thread import Project

# the line an agent writes when its checks passed: "Checks done: Test pass, Cleanup pass"
DONE = re.compile(r"^[^\w\n]*checks done:\s*(\S.*)$", re.I | re.M)


def state(saved: object) -> dict[str, object]:
    """checks.json as read (saved), with the default checks when it holds none of your own: no file, one that's empty
    or isn't an object (cut off or edited by hand), or one holding only what Shabash keeps beside them
    (srv_checks.link_once's "linked"), so the defaults stay this version's until you save a check of your own."""
    if holds_checks(saved):
        for c in base.ensure_list(saved["checks"]):
            current(c)
        return saved
    from checks import DEFAULT_CHECKS

    return {
        "checks": [dict(c, builtin=True) for c in DEFAULT_CHECKS],
        "runs": [],
        "skips": {},
        **(saved if isinstance(saved, dict) else {}),
    }


def holds_checks(saved: object) -> TypeGuard[dict[str, object]]:
    """Whether checks.json as read holds checks of your own: an object with "checks". One without (no file, or only
    link_once's record) is the defaults, here and wherever the file is named (srv_work.post_open_file)."""
    return isinstance(saved, dict) and "checks" in saved


def current(c: object) -> None:
    """One of your saved checks, put in this version's words when it's a default kept exactly as an earlier version said
    it (checks.EARLIER): checks.json copies every default once you save any check. One you edited stays yours."""
    from checks import DEFAULT_CHECKS, EARLIER

    if isinstance(c, dict):
        for d in DEFAULT_CHECKS:
            if c.get("id") == d["id"] and d["id"] in EARLIER and c.get("prompt") == EARLIER[d["id"]]:
                c["prompt"] = d["prompt"]


def wordings(prompt: object) -> list[str]:
    """Every text whose run counts for a check with this prompt: its own, and for one that's a default's, now or before
    (checks.EARLIER), the other too. None for a prompt that isn't text."""
    from checks import DEFAULT_CHECKS, EARLIER

    if not isinstance(prompt, str):
        return []
    said = [(d["prompt"], EARLIER[d["id"]]) for d in DEFAULT_CHECKS if d["id"] in EARLIER]
    return next((list(both) for both in said if prompt in both), [prompt])


def your_checks(st: Mapping[str, object]) -> list[dict[str, object]]:
    """The checks in checks.json as read (checks_state): each entry that's a check, an object with a text id, name
    and prompt, the same objects the file holds, so a change to one is written. An entry edited by hand into
    something else is passed over by every reader, and kept in the file."""
    return [
        c
        for c in base.ensure_list(st.get("checks"))
        if isinstance(c, dict) and all(isinstance(c.get(k), str) for k in ("id", "name", "prompt"))
    ]


def own_standard(p: Mapping[str, object], saved: Mapping[str, object] | None = None) -> repochoices.Standard | None:
    """The checks you chose for repo p on Workflow, saved under each of its folders; None until you did.
    saved: repo-choices.json, read once by a caller asking about every repo."""
    return next(
        (c for f in base.ensure_list(p.get("paths")) if (c := repochoices.standard(f, saved)) is not None), None
    )


def repo_standard(st: Mapping[str, object], p: Mapping[str, object]) -> dict[str, list[str]]:
    """The checks your repo p gets, by check id: on every change (required) and before a release. The repo's own
    (repochoices, set on Workflow, under each of its folders), else your choice for every repo (checks.json's
    standard)."""
    mine = own_standard(p)
    if mine is not None:
        return {"required": mine["required"], "release": mine["release"]}
    every = base.ensure_object(st.get("standard"))
    return {k: [x for x in base.ensure_list(every.get(k)) if isinstance(x, str)] for k in repochoices.STANDARD}


def required(p: Project, st: Mapping[str, object]) -> list[dict[str, str]]:
    """The checks this repo requires before a merge: the repo's team standard, else your own. [{id, name, prompt}],
    the id the team check each is (base.team_check_id), so a squad's standard is matched to them by it."""
    std = p.get("standard")
    team = [c for c in (std["checks"] if std else []) if c.get("required") is not False]
    if team:
        return [
            {
                "id": base.ensure_text(c["id"]),
                "name": base.ensure_text(c["name"]),
                "prompt": base.ensure_text(c.get("prompt", "")),
            }
            for c in team
        ]
    return chosen(p, st, "required")


def chosen(p: Mapping[str, object], st: Mapping[str, object], which: str) -> list[dict[str, str]]:
    """Yours for repo p, as repo_standard has them: on every change (required) or before a release (release)."""
    ids = repo_standard(st, p)[which]
    return [
        {"id": base.team_check_id(c), "name": base.ensure_text(c["name"]), "prompt": base.ensure_text(c["prompt"])}
        for c in your_checks(st)
        if c["id"] in ids
    ]


def said_done(text: str, checks: Iterable[Mapping[str, str]]) -> list[str]:
    """The IDs of the checks ({id, name}) said done on text's "Checks done:" lines, each once. The line names them, the
    only key it carries: a name is matched as a whole phrase whatever its case and punctuation ("Test pass ✅"), a
    longer one before one inside it ("Test pass" before "Test"), and checks of one name are all said done by it."""
    phrases: dict[str, list[str]] = {}
    for c in checks:
        if _words(c["name"]):
            phrases.setdefault(" " + _words(c["name"]) + " ", []).append(c["id"])
    out: list[str] = []
    for m in DONE.finditer(text):
        said = " " + _words(m.group(1)) + " "
        for k in sorted(phrases, key=len, reverse=True):
            if k in said:
                out += phrases[k]
                said = said.replace(k, " | ")
    return list(dict.fromkeys(out))


def _words(t: str) -> str:
    return re.sub(r"[^\w]+", " ", t.lower()).strip()
