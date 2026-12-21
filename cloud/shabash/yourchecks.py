"""Say which checks a repo gets, the person's own or its team's, and which ones an agent said are done.

Yours (~/.shabash/checks.json) are as you chose them for it on Workflow; the team's are its standard's.

One rule for the engine (a job's checks, the app's Checks) and for the hooks, which ask the agent to do them in its
own chat (checks_note). And the line an agent says them done with, read alike by the receipt and the hooks.
"""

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


def fill_default_checks(saved: object) -> dict[str, object]:
    """Return the person's saved checks, or the default ones when they saved none of their own.

    saved is checks.json as read.

    No file, one that's empty or isn't an object (cut off or edited by hand), or one holding only what Shabash keeps
    beside them (srv_checks.link_once's "linked"), so the defaults stay this version's until you save a check of your
    own.
    """
    if holds_checks(saved):
        for c in base.ensure_list(saved["checks"]):
            update_check_words(c)
        return saved
    from checks import DEFAULT_CHECKS  # lazy: start-up

    return {
        "checks": [dict(c, builtin=True) for c in DEFAULT_CHECKS],
        "runs": [],
        "skips": {},
        **(saved if isinstance(saved, dict) else {}),
    }


def holds_checks(saved: object) -> TypeGuard[dict[str, object]]:
    """Whether the saved file holds checks of the person's own.

    That's checks.json as read, an object with "checks".

    One without (no file, or only link_once's record) is the defaults, here and wherever the file is named
    (srv_work.post_open_file).
    """
    return isinstance(saved, dict) and "checks" in saved


def update_check_words(c: object) -> None:
    """Put a saved check in this version's words when it's a default nobody edited.

    That's one kept exactly as an earlier version said it (checks.EARLIER): checks.json copies every default once you
    save any check. One you edited stays yours.
    """
    from checks import DEFAULT_CHECKS, EARLIER  # lazy: start-up

    if isinstance(c, dict):
        for d in DEFAULT_CHECKS:
            if c.get("id") == d["id"] and d["id"] in EARLIER and c.get("prompt") == EARLIER[d["id"]]:
                c["prompt"] = d["prompt"]


def list_check_wordings(prompt: object) -> list[str]:
    """List every wording whose run counts for a check with this prompt.

    That's its own, and for one that's a default's, now or before (checks.EARLIER), the other too. None for a prompt
    that isn't text.
    """
    from checks import DEFAULT_CHECKS, EARLIER  # lazy: start-up

    if not isinstance(prompt, str):
        return []
    said = [(d["prompt"], EARLIER[d["id"]]) for d in DEFAULT_CHECKS if d["id"] in EARLIER]
    return next((list(both) for both in said if prompt in both), [prompt])


def your_checks(st: Mapping[str, object]) -> list[dict[str, object]]:
    """List the saved checks that are whole, passing over any entry broken by hand.

    They're those in checks.json as read (checks_state): each entry that's an object with a text id, name and prompt,
    the same objects the file holds, so a change to one is written.

    An entry edited by hand into something else is passed over by every reader, and kept in the file.
    """
    return [
        c
        for c in base.ensure_list(st.get("checks"))
        if isinstance(c, dict) and all(isinstance(c.get(k), str) for k in ("id", "name", "prompt"))
    ]


def renamed_checks(team: Iterable[Mapping[str, object]]) -> dict[str, str]:
    """Return the ID each team check named without one had before, with the one it has now.

    team is the checks of the team standards, as the app stores them (base.std_check_id). A name with a letter outside
    a to z got a key of its own (base.make_name_key), so what was saved under its slug alone ("std:pr-fung") is found
    by this. A slug two of them shared, or that is another check's ID now, says nothing of whose it was: left out.
    """
    checks = list(team)
    was: dict[str, set[str]] = {}
    for c in checks:
        name = base.ensure_text(c.get("name"))
        old, now = "std:" + base.make_thread_key(name), base.std_check_id({"name": name})
        if c.get("id") == now != old:
            was.setdefault(old, set()).add(now)
    ids = {c.get("id") for c in checks}
    return {old: next(iter(now)) for old, now in was.items() if len(now) == 1 and old not in ids}


def with_current_ids(st: dict[str, object], projects: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Return the saved checks with every team check under the ID it has now.

    st is checks.json as read, changed in place: what yours came from, the runs and the skips (renamed_checks).
    projects are the repos with their team standards, as data.json has them.
    """
    stds = [base.ensure_object(p.get("standard")) for p in projects]
    new = renamed_checks(c for s in stds for c in base.ensure_list(s.get("checks")) if isinstance(c, dict))
    if not new:
        return st
    for key, field in (("checks", "from"), ("runs", "check")):
        for x in base.ensure_list(st.get(key)):
            if isinstance(x, dict) and isinstance(was := x.get(field), str):
                x[field] = new.get(was, was)
    for ids in base.ensure_object(st.get("skips")).values():
        if isinstance(ids, list):
            ids[:] = [new.get(i, i) if isinstance(i, str) else i for i in ids]
    return st


def own_standard(p: Mapping[str, object], saved: Mapping[str, object] | None = None) -> repochoices.Standard | None:
    """Return the checks the person chose for a repo on Workflow, or None until they did.

    They're saved under each of the repo's folders.

    Saved: repo-choices.json, read once by a caller asking about every repo.
    """
    return next(
        (c for f in base.ensure_list(p.get("paths")) if (c := repochoices.read_standard(f, saved)) is not None), None
    )


def repo_standard(st: Mapping[str, object], p: Mapping[str, object]) -> dict[str, list[str]]:
    """Return the IDs of the checks a repo of the person's gets on every change and before a release.

    Those are its required and release lists.

    The repo's own (repochoices, set on Workflow, under each of its folders), else your choice for every repo
    (checks.json's standard).
    """
    mine = own_standard(p)
    if mine is not None:
        return {"required": mine["required"], "release": mine["release"]}
    every = base.ensure_object(st.get("standard"))
    return {k: [x for x in base.ensure_list(every.get(k)) if isinstance(x, str)] for k in repochoices.STANDARD}


def list_required_checks(p: Project, st: Mapping[str, object]) -> list[dict[str, str]]:
    """List the checks a repo requires before a merge, its team's or else the person's own.

    [{id, name, prompt}], the id the team check each is (base.team_check_id), so a squad's standard is matched to them
    by it.
    """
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
    return list_chosen_checks(p, st, "required")


def list_chosen_checks(p: Mapping[str, object], st: Mapping[str, object], which: str) -> list[dict[str, str]]:
    """List the person's own checks for a repo, either on every change or before a release.

    They're as repo_standard has them: which is required (on every change) or release (before a release).
    """
    ids = repo_standard(st, p)[which]
    return [
        {"id": base.team_check_id(c), "name": base.ensure_text(c["name"]), "prompt": base.ensure_text(c["prompt"])}
        for c in your_checks(st)
        if c["id"] in ids
    ]


def said_done(text: str, checks: Iterable[Mapping[str, str]]) -> list[str]:
    """List the IDs of the checks an agent said it finished, each once.

    checks are {id, name}, said done on text's "Checks done:" lines.

    The line names them, the only key it carries: a name is matched as a whole phrase whatever its case and
    punctuation ("Test pass ✅"), a longer one before one inside it ("Test pass" before "Test"), and checks of one name
    are all said done by it.
    """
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
