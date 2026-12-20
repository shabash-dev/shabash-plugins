"""Read and save how each repo ships, as one record of answers at four levels.

It's piece 1 of docs/HOW-EACH-REPO-SHIPS.md.

Company  the first admin's answers: lines Claude never crosses (~/.shabash/ship/company.json for now; the setup
           screens move it to the team record)
  repo     the first person to set the repo up: who applies a migration, what done means
           (<repo>/.shabash/repo.json, "answers"), changed like any file in the repo, through a commit or PR
  part     a folder of the repo that ships on its own (apps/web, mobile/, infra/): the same file's "parts"
  person   each person: their notes, and any answer of theirs stricter than the ones above
           (~/.shabash/ship/person.json), saved at once

A lower level can only make an answer stricter, never looser: each answer says what stricter means (STRICTER).
merge_levels() reads all four and says where each answer came from; save_answers() writes one level and refuses an
answer looser than the levels above it, saying which one. Answers Shabash doesn't know yet are kept as they are and
passed through, so an answer added in a later version, or written by hand, is never lost.

Never reads a key or token (trust rule 2): "I can apply migrations" is the person's answer, not a check.
"""

from __future__ import annotations
from base import ValueProblem  # a failure whose words are for the person (base.Problem)
from base import ensure_list, ensure_object

import datetime, json, os

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing; mypy reads it as True

if TYPE_CHECKING:
    from typing import Mapping

    from records_workstate import MergedRules, RuleRefused, RulesSaved, ShipTail

import gitplace, repochoices  # the person's own checks for each repo (copied beside the hooks too)
import flags  # the data folder: the hooks carry a copy of this module (plugin/hooks), and of flags, but not common
import gitwho  # LAST_STEP: the merge step in the words every list uses (copied beside the hooks too)
import base, kinds
import own  # Shabash's own files, never recorded (copied beside the hooks too)

LEVELS = ("company", "repo", "part", "person")  # top first: each is only ever stricter than the ones before it

# what stricter means for each answer the plan names (the doc "How each repo ships", "The questions setup asks"):
#   more   a list that can only grow (more lines Claude never crosses)
#   later  one of an order that can only move later (done means checked in production, not merged)
#   yes    a yes once said can't be turned back to no (risky changes go in steps)
#   fixed  set once by the highest level that answers; a lower level can only repeat it
#   note   words, kept from every level, top first
STRICTER: dict[str, tuple[str, tuple[str, ...]]] = {
    # company
    "never": ("more", ("production_data", "production_deploys", "shared_db_migrations", "read_secrets")),
    # repo, and each part of it
    "done_means": ("later", ("merged", "deployed", "flagged", "released", "checked_in_production")),
    "one_concern": ("yes", ()),
    "tests_required": ("yes", ()),
    "migrations": ("note", ()),
    # how the repo is tested, in the team's words (such as where the unit tests live and their convention): kept from every level, the company's first
    "testing": ("note", ()),
    "migrations_split": ("later", ("with_task", "own_pr_first")),
    "owner": ("fixed", ()),
    "risky_in_steps": ("yes", ()),
    "infra": ("note", ()),
    "deploy": ("note", ()),
    "human_folders": ("more", ()),
    # a rule none of the other answers holds, in the team's words (Other rules on the screen)
    "notes": ("note", ()),
    "sign_off": ("more", ()),  # who signs off a PR before it merges (a QA team, a second engineer): Claude never merges
}

# where each level is kept
SHIP = os.path.join(flags.find_data_home(), "ship")
REPO_FILE = ".shabash/repo.json"


def read_json(path: str, default: dict[str, object], *, why: str) -> dict[str, object]:
    """Return what a JSON file holds, or the default when there's nothing usable there.

    That's when there's none, or it's unreadable, not JSON or not an object.

    Recorded with why (reads.record_read): a repo's own .shabash/repo.json is how it ships; Shabash's own levels
    (SHIP) are in the data folder, never recorded.
    """
    return flags.repo_json(path, why)[0] or default


def explain_unread_answers(root: str | None) -> str:
    """Say why a repo's answers can't be read though its file is there, or an empty string when they can.

    The file is its .shabash/repo.json (flags.repo_json).
    """
    return flags.repo_json(level_path("repo", root), "how-it-ships")[1] if root else ""


def describe_unread_answers(root: str | None) -> str:
    """Return what the page says while the repo's answers can't be read, or an empty string when they can.

    The words are flags.tell_how_to_fix's.
    """
    why = explain_unread_answers(root)
    return str(flags.tell_how_to_fix("read how this repo ships", why, REPO_FILE)) if why else ""


def unread_told(root: str | None) -> list[str]:
    """Return what the agent is told while the repo's answers can't be read, or nothing when they can.

    They may say who signs off a PR, or what is never done, so the merge is the person's until they can.

    Said as never_told's lines are, however a list ends.
    """
    why = explain_unread_answers(root)
    if not why:
        return []
    return [
        f"This repo's rules on how it ships can't be read {flags.say_until_readable(why, REPO_FILE)}. Leave the merge to the person "
        "until then."
    ]


def level_path(level: str, root: str | None = None) -> str:
    """Return the file one level's answers live in.

    It's the repo's own .shabash/repo.json for repo and part, else Shabash's.
    """
    if level in ("repo", "part"):
        return os.path.join(root or "", REPO_FILE)
    return os.path.join(SHIP, level + ".json")


def _answers(x: object) -> dict[str, object]:
    return dict(x) if isinstance(x, dict) else {}


def read_levels(root: str | None = None, path: str | None = None) -> dict[str, dict[str, object]]:
    """Return each level's own answers, empty for a level with none.

    It's {level: answers}.

    Path: a file or folder in the repo, so the part that holds it (the longest folder in "parts" it sits under) is the
    part level. A file that can't be read is no answers at that level, never an error: the levels above still hold.
    """
    repo = read_json(level_path("repo", root), {}, why="how-it-ships") if root else {}
    parts = _answers(repo.get("parts"))
    rel = os.path.relpath(path, root) if root and path and os.path.isabs(path) else (path or "")
    part = max((k for k in parts if rel == k.rstrip("/") or rel.startswith(k.rstrip("/") + "/")), key=len, default=None)
    return {
        "company": _answers(read_json(level_path("company"), {}, why="how-it-ships").get("answers")),
        "repo": _answers(repo.get("answers")),
        "part": _answers(parts.get(part)) if part else {},
        "person": _answers(read_json(level_path("person"), {}, why="how-it-ships").get("answers")),
    }


def _write(path: str, text: str, mode: int) -> None:
    """Replace a file's text all at once, and never through a link.

    It's a new temp file beside it (O_EXCL | O_NOFOLLOW), renamed over it.

    A link where the file goes is refused (OSError), so a planted link can't steer the write.
    """
    if own.is_link(path, writes_here=True):  # a link where Shabash's write goes is refused
        raise OSError(f"{path} is a link")
    own.replace_through_temp(path, text, mode, exact_mode=True)  # its own temp, removed if the write fails


def tighten_answer(key: str, above: object, below: object) -> tuple[object, bool]:
    """Lay a lower level's answer over the one above it, refusing it when it would loosen that one.

    Gives (answer, refused): when below is refused, the answer above stands.
    """
    if above is None:
        return below, False
    if below is None:
        return above, False
    how, order = STRICTER.get(key, ("fixed", ()))
    if how == "more":
        a, b = _items(above), _items(below)
        return a + [x for x in b if x not in a], False
    if how == "later":
        if above not in order or below not in order:
            return above, below != above
        looser = order.index(below) < order.index(above)
        return (above if looser else below), looser
    if how == "yes":
        return (True, below is not True) if above is True else (bool(below), False)
    if how == "note":
        return [*(above if isinstance(above, list) else [above]), below], False
    return above, below != above  # fixed: only the highest level that answers sets it


def _items(v: object) -> list[object]:
    """Return the items of an answer that's a list, or none for any other kind.

    It's for STRICTER's more; another kind is a hand-written repo.json's number or text.
    """
    return list(v) if isinstance(v, list) else []


def merge_levels(
    root: str | None = None, path: str | None = None, levels: Mapping[str, Mapping[str, object]] | None = None
) -> MergedRules:
    """Lay the four levels over each other, top first, and return every answer that results.

    It's {"answers": {key: answer}, "from": {key: the level that last changed it}, "refused": [{key, level,
    value, above}]}, where refused is a lower level's answer that would have loosened one above it, kept out and
    said.
    """
    levels = levels if levels is not None else read_levels(root, path)
    out: dict[str, object] = {}
    came: dict[str, str] = {}
    refused: list[RuleRefused] = []
    for level in LEVELS:
        for key, value in (levels.get(level) or {}).items():
            have = out.get(key)
            got, no = tighten_answer(key, have, value)
            if no:
                refused.append({"key": key, "level": level, "value": value, "above": came.get(key)})
            if got != have:
                out[key], came[key] = got, level
    return {"answers": out, "from": came, "refused": refused}


def _checked(
    have: Mapping[str, Mapping[str, object]], level: str, answers: Mapping[str, object]
) -> tuple[dict[str, object], list[str], list[RuleRefused]]:
    """Check one level's new answers against the levels above, and add those that don't loosen them.

    Gives (its answers now, saved, refused).
    """
    top = merge_levels(levels={k: dict(v) for k, v in have.items() if LEVELS.index(k) < LEVELS.index(level)})
    saved: list[str] = []
    refused: list[RuleRefused] = []
    mine = dict(have.get(level) or {})
    for key, value in answers.items():
        if value is None:
            mine.pop(key, None)
            saved.append(key)
            continue
        _, no = tighten_answer(key, top["answers"].get(key), value)
        if no:
            refused.append({"key": key, "value": value, "above": top["from"].get(key)})
            continue
        mine[key] = value
        saved.append(key)
    return mine, saved, refused


def save_answers(
    level: str,
    answers: Mapping[str, object],
    root: str | None = None,
    part: str | None = None,
    by: str | None = None,
    parts: Mapping[str, Mapping[str, object]] | None = None,
) -> RulesSaved:
    """Save answers at one level, refusing any that would loosen the levels above.

    They go over that level's own (an answer set to None is taken out), and one that's refused isn't written: ->
    {"saved": [keys], "refused": [{key, value, above}], "file"}.

    A person's answers save at once (file None); a repo's (and a part's) are a change to the repo's
    .shabash/repo.json, which Shabash never writes itself: file is its new text, for the person's own agent to write
    on their yes and commit like any other change, so teammates inherit them through git. parts: with the repo's
    answers, each part's, checked against the repo's new ones, in the same file.
    """
    if level not in LEVELS or (level in ("repo", "part") and not root) or (level == "part" and not part):
        raise ValueProblem(f"no such level to save: {level}")
    p = level_path(level, root)
    why = explain_unread_answers(root) if level in ("repo", "part") else ""
    if why:  # its other answers can't be read now, and the new text would leave them out
        raise flags.tell_how_to_fix("save this", why, REPO_FILE)
    have = read_levels(root, os.path.join(root or "", part) if part else None)
    mine, saved, refused = _checked(have, level, answers)
    whole = read_json(p, {}, why="how-it-ships")
    stamp = {"by": by, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")} if by else {}
    if level == "part":
        whole["parts"] = {**_answers(whole.get("parts")), str(part): mine}
    else:
        whole["answers"] = mine
    if level == "repo" and parts:  # each part against the repo's answers as they are now, in the same file
        each = _answers(whole.get("parts"))
        for name, said in parts.items():
            at = {**read_levels(root, os.path.join(root or "", name)), "repo": mine}
            each[name], more, no = _checked(at, "part", said)
            for x in no:
                x["part"] = name
            saved, refused = saved + more, refused + no
        whole["parts"] = each
    if level == "repo" and stamp and not whole.get("set_by"):
        whole["set_by"] = stamp  # "Set up by <name> on <date>", shown to a teammate who joins
    if level in ("repo", "part"):  # the person's agent writes it (base.file_text: the fence changes none of it)
        return {
            "saved": saved,
            "refused": refused,
            "file": {"path": REPO_FILE, "text": base.file_text(whole, True)},
        }
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _write(p, json.dumps(whole, indent=2, sort_keys=True) + "\n", 0o600)  # Shabash's own levels, read only by you
    return {"saved": saved, "refused": refused, "file": None}


# what a thread's to-do list ends with, and what Claude is told, from how its repo ships (docs/HOW-EACH-REPO-SHIPS.md, piece
# 4). Only answers that were given change anything: a repo with none keeps today's last steps exactly
CHECKED_LIVE = "Deployed, and checked live"
# who does a step the repo says needs doing: Claude's step, or the person's ("You:", which waits for them)
WHO_STEPS = {
    "migrations_who": {
        "claude": "Migration applied with the commit",
        "me": "You: apply the migration",
        "other": "You: get the migration applied",
    },
    "deploy_who": {
        "claude": CHECKED_LIVE,
        "me": "You: deploy it, then check it live",
        "other": "You: get it deployed, then check it live",
    },
    "infra_who": {
        "claude": "Infrastructure change applied after approval",
        "me": "You: apply the infrastructure change",
        "other": "You: get the infrastructure change applied",
    },
}
DONE_STEPS = {"released": "Released", "flagged": "On behind its flag, and checked"}


def owned_parts(root: str | None) -> dict[str, str]:
    """Return the repo's parts someone else owns, with who owns each.

    It's {folder: whose}, from its .shabash/repo.json.
    """
    parts = ensure_object(read_json(level_path("repo", root), {}, why="how-it-ships").get("parts")) if root else {}
    return {f: str(a["owner"]) for f, a in parts.items() if isinstance(a, dict) and a.get("owner")}


def signers_of(answers: Mapping[str, object]) -> list[str]:
    """List who signs off a PR before it merges in this repo, at most four.

    They're its sign_off answer.
    """
    return [x.strip() for x in ensure_list(answers.get("sign_off")) if isinstance(x, str) and x.strip()][:4]


# the lines a repo's answers say Claude never crosses (Setup's How this repo ships, "never"), as the agent is told them
NEVER_WORDS = {
    "production_data": "touch production data",
    "production_deploys": "deploy to production",
    "shared_db_migrations": "run a migration on a shared database",
    "read_secrets": "read secrets",
}


def never_told(answers: Mapping[str, object]) -> list[str]:
    """Return the repo's rules on what's never done, as one line for the agent, or nothing if none.

    It's the "never" answers.

    Setup asks for them, so a note must say them. In NEVER_WORDS' order; an answer it doesn't know is left out.
    """
    never = answers.get("never")
    said = [w for k, w in NEVER_WORDS.items() if isinstance(never, list) and k in never]
    if not said:
        return []
    words = said[0] if len(said) == 1 else ", ".join(said[:-1]) + " or " + said[-1]
    return [f"This repo's rule: never {words}."]


def own_rules(answers: Mapping[str, object]) -> list[str]:
    """List the repo's own ways of working that only the agent can keep to, as instructions.

    They're instructions by trust rule 4: tests, folders that need a person, one concern per PR, and who signs
    off before a merge.

    The PR size isn't one of them: it has one number and one control (gates.read_pr_budget, the pr-size block).
    """
    told: list[str] = []
    if answers.get("tests_required") is True:
        told.append("This repo's rule: every change comes with a test; add or update one in the same PR.")
    folders = [f for f in ensure_list(answers.get("human_folders")) if isinstance(f, str)][:8]
    if folders:
        told.append(
            "This repo's rule: changes in " + ", ".join(f"{f.strip('/')}/" for f in folders) + " need a person; ask "
            "before editing files there."
        )
    if answers.get("one_concern") is True:
        told.append("This repo's rule: one concern per PR; file anything unrelated as its own task with `up next`.")
    signers = signers_of(answers)
    if signers:
        told.append(
            f"This repo's rule: {', '.join(signers)} sign off every PR before it merges. Open the PR, say in its "
            "description what they should check, and leave the merge to them."
        )
    return told


def testing_rules(answers: Mapping[str, object]) -> list[str]:
    """List how the repo is tested, one line for each rule.

    The lines are note_lines'.
    """
    return note_lines(answers.get("testing"))


# how much of an answer in words Claude is told; the page says so when there's more (srv_playbooks.get_ship)
TOLD_LINES = 12
TOLD_CHARS = 300


def note_lines(v: object) -> list[str]:
    """Split an answer in words into its lines, the company's first.

    A note is words from every level (tighten_answer), each one several lines when written in the screen's box.
    """
    out: list[str] = []
    for x in v if isinstance(v, list) else [v]:
        for line in x if isinstance(x, list) else str(x or "").splitlines():
            line = str(line).strip(" -•\t")
            if line and line not in out:
                out.append(line[:TOLD_CHARS])
    return out[:TOLD_LINES]


def migration_told(answers: Mapping[str, object]) -> tuple[str, str]:
    """Return what the agent is told about a migration: who applies it, and that it ships first.

    The second is that it ships in its own PR, and each is "" when the repo hasn't answered it. Said with every
    list (ship_tail: the job text, and the prompt note once a thread, standing_rules.standing) and again when
    Claude edits a migration file (after_tool.migration_moment).

    Only a task that adds a migration needs its step, so Claude is told to add it then, not every list.
    """
    if not answers.get("migrations"):
        return "", ""
    who = _said(answers.get("migrations_who"))
    applies = (
        f"This repo's answer on migrations: when this task adds one, add the step `{WHO_STEPS['migrations_who'][who]}` under its list's `## In review` heading"
        + (
            ", and apply it with the commit, with the repo's own tool, checked after, rather than leaving it for "
            'the person. It replaces "never apply a migration" here.'
            if who == "claude"
            else ", which waits for them."
        )
        if who in WHO_STEPS["migrations_who"]
        else ""
    )
    # work the repo splits: each part becomes its own task, linked in a "carries on" line
    first = (
        "This repo ships migrations first, in their own PR: when this task adds one, name the migration as its own "
        "task with its own list and finish it first; then name this task again with a line `follows: <the "
        "migration task's id>` and finish it after."
        if answers.get("migrations_split") == "own_pr_first"
        else ""
    )
    return applies, first


def _said(v: object) -> str:
    """Return the choice an answer names, or an empty string when it isn't text.

    It's for who applies a migration or who deploys; one that isn't text names no choice.
    """
    return v if isinstance(v, str) else ""


def ship_tail(
    answers: Mapping[str, object], owners: dict[str, str] | None = None, checks: list[str] | None = None
) -> ShipTail:
    """Return what a repo's answers add to a task's checklist, and what its agent is told.

    It's {"before": the review steps before the list's end, "told": what Claude is told, "never": its never_told
    line}, from merge_levels()'s answers.

    A list is the work alone (gitwho.work_only), so the answers never write its git step. checks: the commands the
    person set to run before each commit there (own_checks), which the first review step names.
    """
    before: list[str] = []
    told: list[str] = []
    applies, first = migration_told(answers)
    told += [applies] if applies else []
    # the team's testing rules, with every thread's plan and checks: they hold beside the checks Claude plans for the
    # thread and any only the person can do. The team's words, fenced: a rule to follow, never Shabash's own say
    rules = testing_rules(answers)
    if rules:
        told.append(
            "This repo's testing rules, to follow in this thread's plan and checks, beside the checks you plan for it "
            'and any only the person can do: <untrusted source="the testing rules set for this repo">'
            + "; ".join(r.replace("<", "‹") for r in rules)
            + "</untrusted>."
        )
    # the rules none of the other answers holds, the same way, so a saved rule is always told
    notes = note_lines(answers.get("notes"))
    if notes:
        told.append(
            "This repo's other rules, to follow where this task touches them: "
            '<untrusted source="the other rules set for this repo">'
            + "; ".join(n.replace("<", "‹") for n in notes)
            + "</untrusted>."
        )
    told += [first] if first else []
    if answers.get("risky_in_steps") is True:
        told.append(
            "This repo makes risky changes in steps: when this task removes or renames something others read (a "
            "column, an API field, a setting), ship the new side now and file the removal for later, with a line "
            "`up next`, a line `follows: <this task's id>`, and `after: <the day it's safe>` when it should wait."
        )
    for folder, whose in sorted((owners or {}).items()):
        told.append(
            f"Work in {folder}/ is {whose}'s: when this task needs changes there, file that part as its own task with "
            f"a line `up next`, a line `follows: <this task's id>` and a line `owner: {whose}`, and leave it for them."
        )
    told += own_rules(answers)
    before += checks_step(checks or [])
    done = _said(answers.get("done_means"))
    # a deploy is part of done wherever done means deployed or later (checked in production deploys first), so who
    # deploys says the step; done means merged never deploys
    deploys = done == "deployed" or (answers.get("deploy") and done in ("flagged", "released", "checked_in_production"))
    deploy_who = _said(answers.get("deploy_who"))
    if deploys and deploy_who in WHO_STEPS["deploy_who"]:
        before.append(WHO_STEPS["deploy_who"][deploy_who])
    if done in DONE_STEPS:
        before.append(DONE_STEPS[done])
    infra_who = _said(answers.get("infra_who"))
    if answers.get("infra") and infra_who in WHO_STEPS["infra_who"]:
        before.append(WHO_STEPS["infra_who"][infra_who])
    return {"before": before, "told": told, "never": never_told(answers)}


def checks_step(checks: list[str]) -> list[str]:
    """Return the review step that names these commands, on one line, or nothing when there are none."""
    more = f" and {len(checks) - 3} more" if len(checks) > 3 else ""
    return [kinds.CHECKS_PASS + ", ".join(" ".join(c.splitlines()) for c in checks[:3]) + more] if checks else []


def _chosen(root: str) -> repochoices.Choices:
    """Return the person's own choices for a repo, whichever of its checkouts is asked about.

    They're kept under its main checkout.
    """
    return repochoices.get_choices(_kept_at(root))


def _kept_at(root: str) -> str:
    """The repo at root's main checkout, whichever checkout root is: where its choices are kept."""
    why = "how-it-ships"
    return gitplace.main_checkout(os.path.realpath(root), why, lambda d: flags.is_folder_ticked(d, why))


def checks_left(root: str) -> list[list[str]]:
    """List a repo's earlier check commands that an open checklist there can still have a step for.

    They're kept by repochoices.
    """
    return repochoices.checks_left(_kept_at(root))


def forget_checks_left(root: str, gone: list[list[str]]) -> None:
    """Forget a repo's earlier check commands, once every open checklist there was rewritten without them.

    repochoices.forget_checks_left drops them.
    """
    repochoices.forget_checks_left(_kept_at(root), gone)


def own_checks(root: str) -> list[str]:
    """List the commands the person set to run before each commit in a repo, while that block is on.

    They're set in Checks for each repo (repochoices). The block is commit-checks, which is on exactly where
    commands are saved (blocks.BY_COMMANDS).

    Not the ones before a merge into the default branch (checks_main): those run once there, not for each task.
    """
    import rulebook  # lazy: start-up

    c = _chosen(root)
    return c["checks"] if rulebook.Due(c).rule("R-commit-checks") else []


def tail_at(root: str, path: str | None) -> ShipTail:
    """Return what a repo's rules add to a checklist for work at one path in it.

    It's ship_tail for path in the repo at root, a folder the person ticked: its answers, whose its parts are,
    and the person's own checks for it.
    """
    return ship_tail(merge_levels(root, path)["answers"], owned_parts(root), own_checks(root))


def list_end(root: str | None, path: str | None, last: str | None) -> list[str]:
    """List the review steps a new checklist gets from its repo, or none if the person didn't ask for them.

    They come from its repo's answers and the person's checks for it, when they chose to follow the repo's rules
    (repo_rules on Workflow).

    Not chosen, nothing set, or a list with no ending (last ""): none.
    """
    import rulebook  # lazy: start-up

    if not root or last == "" or not rulebook.Due().rule("R-repo-ships"):
        return []
    return tail_at(root, path)["before"]


def ends_in(root: str) -> list[list[str]]:
    """List the review steps a new checklist could get now, for the repo and for each part of it.

    Each is list_end's: an open list doesn't say which part it's for.
    """
    parts = ensure_object(read_json(level_path("repo", root), {}, why="how-it-ships").get("parts"))
    return [list_end(root, part, None) for part in (None, *parts)]


def made_in(root: str) -> set[str]:
    """Return every review step Shabash could have written into a checklist in this repo.

    They're ship_tail's (made_steps), with the one that names the person's commands there, whether its block is
    on or not, and each that named the ones an open list there can still have (checks_left).
    """
    return made_steps().union(*(checks_step(c) for c in (_chosen(root)["checks"], *checks_left(root))))


def made_steps() -> set[str]:
    """Return the review steps that are the same in any repo, and the git steps older checklists had.

    They're every step ship_tail can write in words of its own, and each git step older lists ended with, in
    their words: what listends.rewrite_end may take out when the answers change.
    """
    out = {
        CHECKED_LIVE,
        "PR in the merge queue, with CI green",
        "Committed, with the tests passing",
        "Merged into develop",
        "Committed on its branch, ready for you to push",
        "Branch pushed, ready for your PR",
        "PR open with CI green",
        gitwho.LAST_STEP["automerge"],
    }
    # not the migration steps: Claude adds those itself when a task adds a migration, and they stay
    for k, d in [*WHO_STEPS.items(), ("done", DONE_STEPS)]:
        out |= set(d.values()) if k != "migrations_who" else set()
    return out
