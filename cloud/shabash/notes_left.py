"""Send an agent that went past one of Shabash's notes back to fix it at the end of its turn.

A problem goes to the agent to fix, never a record for the person to read. Claude Code, Codex and Cursor alike,
through each one's own Stop answer (agentio.carry_on). A merged migration nobody applied leaves the server behind the
default branch, so it is one of the notes. A recorded thread's list and Proof line are Shabash's, from its record, so
neither is a note of the agent's to go past:

  the note                                           sent back when the turn ends with
  merge the default branch in when behind it         the branch behind origin/<default> as this Mac last fetched it,
    (taskbranch.keep_current_now)                        where the agent does git and may pull (work_level.keep_up's terms)
  a migration's number                               the branch adding a migration whose number origin/<default> has
    is its own                                       for another file (applied.find_taken_number)
  apply a migration once it's merged                 a migration a commit of this chat added, now on origin/<default>,
                                                     with no record of the repo's own apply command running it as it is
                                                     there (applied.find_migration_state), in a repo whose rules name that command

Never a loop, and never a count of tries: each send is kept with the state it was sent for (where the default branch stands, a migration's state), and the same
state is never sent for again. A fix changes the state and clears the note; a fix the agent can't make (a merge that
conflicts) leaves the state as it was, so nothing is sent again until the default branch moves on. Only after a turn
of the agent's own work (_agents_turn: not one that answered the person, ends on a NEEDS YOU line, or left a job
running), never in a parked thread or a finished list put away. stop_sends._send_on asks this after the thread's doc
and after keep going, so it never holds the agent back from its next step, and only with Auto-continue on.
"""

from __future__ import annotations

import os, re

import agentio
import chat_lines  # every line the person sees in the chat

TYPE_CHECKING = False
if TYPE_CHECKING:
    import subprocess
    from session_types import Event
    from rulebook import Due, Said, Yes  # which rules are on, a note's words and their rule
    from records_setup import TeamRules
    from session_types import ChatPlace
    from typing import Callable, Iterator

RULE = {
    "behind": "R-branch-current",
    "taken": "R-migration-applied",
    "unapplied": "R-migration-applied",
}


def at_stop(e: Event, home: str, sid: str, asked: bool) -> tuple[Said, str] | None:
    """Send the agent back for the first note it went past whose state hasn't been sent for yet.

    Answers (what the agent is told, the ◆ Shabash line that says which), else None."""
    import repotop, row_link

    due = repotop.due()
    if not sid:
        return None
    cur = row_link.current(sid, e.get("cwd"), home)
    if not row_link.open_list(cur, sid, home) or asked or not _agents_turn(e, home, sid):
        return None
    sent = _sent(home, sid)
    # the chat's place, where() read once by current: each note's own reads take it rather than ask git again
    for rule, yes, state, why in _left(e.get("cwd"), home, sid, cur["where"] if cur else None, due):
        if sent.get(rule) == state:
            continue  # it was sent for this very state already: the agent fixed nothing it could, so nothing more is said
        sent[rule] = state
        _keep(home, sid, sent)
        return yes.tell(why), agentio.for_caller(chat_lines.NOTES_LEFT[rule])
    return None


def _agents_turn(e: Event, home: str, sid: str) -> bool:
    """Tell whether the turn that ended was the agent working, as keep going reads it.

    As stop_sends.keep_going reads it, since a send after the person's questions, or while a background job did the
    step, changes nothing: not a turn that only answered the person (no tool since their message), and nothing it
    started still running. One that ends on a NEEDS YOU line is the
    person's too (at_stop's asked), and a run with no one typing never gets here (stop_sends._send_capped)."""
    import cleanup_ask, turns

    turn = turns.turn_of(e, home, sid)
    if turn.get("tools") == 0:
        return False
    return not cleanup_ask.bgjobs_running(turns.own_transcript(e), home, sid)


def _left(cwd: str | None, home: str, sid: str, w: ChatPlace | None, due: Due) -> Iterator[tuple[str, Yes, str, str]]:
    """List each note this branch is past now whose rule is on.

    Each is (the rule, its Yes, the state it's sent for, what the agent is told): a rule the person has off is never worked out, so its git isn't run. w: the chat's place,
    chat_place.where(cwd, home)."""
    finds: tuple[tuple[str, Callable[[], tuple[str, str] | None]], ...] = (
        ("behind", lambda: _behind(cwd, w)),
        ("taken", lambda: _taken(cwd, w)),
        ("unapplied", lambda: _unapplied(cwd, home, sid, w)),
    )
    for rule, find in finds:
        yes = due.rule(RULE[rule])
        got = find() if yes else None
        if yes and got:
            yield rule, yes, got[0], got[1]


def _behind(cwd: str | None, w: ChatPlace | None) -> tuple[str, str] | None:
    """Give the note to merge the base in when the branch is behind the branch it keeps up with.

    Answers (the branch's commit and its base's, the note to merge it in) when it's behind, where the agent does git and may pull (work_level.keep_up's terms), else None: its chat's branch for a row's
    branch that goes into one (chatbranches.pr_base, as keep_up names it), else origin/<default>. git on this Mac only:
    what it last fetched, never the network. w: the chat's place, chat_place.where(cwd, home)."""
    import chatbranches, default_branch, work_level, programpaths, programruns

    note = work_level.keep_up(w)
    w = w if note else None
    base = (chatbranches.pr_base(w.project["key"], w.branch) or default_branch.default_of(w.project)) if w else None
    if not note or not w or not base:
        return None
    # the chat's own folder, never the repo's (w.folder): in a work copy of its own, the repo's folder has another HEAD
    # and its count behind would be another branch's
    git = [programpaths.require_program("git"), "-C", cwd or w.folder]
    r = programruns.run_captured([*git, "rev-parse", "HEAD", f"origin/{base}"], "chat-tracking", timeout=2)
    shas = r.stdout.split()
    if r.returncode or len(shas) != 2:
        return None  # no origin/<base> here (never fetched): nothing to say it's behind
    n = programruns.run_captured([*git, "rev-list", "--count", f"HEAD..{shas[1]}"], "chat-tracking", timeout=2).stdout
    # the state is where its base stands: sent once per position of it, so a merge that conflicts isn't asked again
    # for each commit the agent makes meanwhile, only once the base moves on
    return (shas[1], note) if n.strip().isdigit() and int(n) > 0 else None


def behind_note(cwd: str | None, home: str) -> str | None:
    """Give the note to keep current at a commit or a tick, only while the branch is behind its base.

    keep_current's note at one of its own moments (a commit made, a step ticked), only while the branch is behind the
    branch it keeps up with as this Mac last fetched it (_behind): never to a branch already up to date."""
    import chat_place

    b = _behind(cwd, chat_place.where(cwd, home))
    return b[1] if b else None


def _taken(cwd: str | None, w: ChatPlace | None) -> tuple[str, str] | None:
    """Give the note to renumber the first migration this branch adds whose number the base already has.

    Answers (the clash, the note to renumber) for the first migration this branch adds, committed or not, whose number
    origin/<default> already has for another file, else None. The number it suggests is past every one in that folder
    there and in the work copy, untracked files too. git on this Mac only, as _behind reads it. The state is
    the file and the one with its number, so it's sent once; a renumbered file is another clash, or none."""
    import applied, default_branch, gates

    default = default_branch.default_of(w.project) if w else None
    if not w or not default:
        return None
    base = f"origin/{default}"
    # the top of the chat's own checkout: a work copy's tree, never the repo's folder's, and its paths read from the
    # top, as diff gives them, since from a subfolder ls-tree reads its pathspec relative to it
    import gitplace

    here = gitplace.find_checkout(cwd, "chat-tracking") if cwd else None
    top = here.top if here else w.folder

    def git(*a: str) -> list[str]:
        r = _git(top, *a)
        # no origin/<default> here (never fetched), or git said no: nothing to compare against, so no note
        return [x for x in r.stdout.split("\0") if x] if r.returncode == 0 else []

    added = git("diff", "--name-only", "--diff-filter=A", "-z", "--merge-base", base, "--")
    for p in gates.paths_of(added, gates.repo_rules(top), applied.KIND):
        n = applied.find_migration_number(p)
        if not n:
            continue
        on_base = git("ls-tree", "-r", "-z", "--name-only", base, "--", n[0])
        hit = applied.find_taken_number(p, on_base)
        if hit:
            free = applied.next_free(p, on_base + git("ls-files", "-z", "-co", "--exclude-standard", "--", n[0]))
            return f"{p}|{hit}", (
                f"Shabash: this branch adds `{p}`, but `{default}` already has `{hit}`. Renumber yours to {free} (and"
                " every place that names it), then commit. Don't mention this note unless asked."
            )
    return None


def _unapplied(cwd: str | None, home: str, sid: str, w: ChatPlace | None) -> tuple[str, str] | None:
    """Give the note to apply the first migration this chat added that's merged and not yet applied.

    Answers (the file and its blob there, the note to apply it) for the first migration a commit of this chat added
    (its stamp in commit-marks.jsonl, a rebase's copy by its new ID) that is now on origin/<default>, with no record of an
    apply that ran it as it is there (_ran), else None. Only in a repo whose .shabash/rules.json
    names its apply command (migration_apply): elsewhere Shabash can't say how its migrations ship. git on this Mac
    only, as _behind reads it: a merge counts once this Mac fetched it. The state is the file and its blob, so each is
    sent once, and again only for a changed file."""
    import applied, chat_marks, default_branch, gates, gitplace

    default = default_branch.default_of(w.project) if w else None
    here = gitplace.find_checkout(cwd, "chat-tracking") if cwd else None
    if not w or not default or not here:
        return None
    top, rules = here.top, gates.repo_rules(here.top)
    how = _apply_commands(rules)
    shas = [str(m["sha"]) for m in chat_marks.current_stamps(home) if m.get("sid") == sid and m.get("sha")]
    if not how or not shas:
        return None
    base = f"origin/{default}"

    def git(*a: str) -> tuple[int, str]:
        r = _git(top, *a)
        return r.returncode, r.stdout

    mine = [r for r in applied.load_apply_records(home) if r.get("repo") == os.path.realpath(here.common_dir)]
    added = _merged_added(top, base, shas)
    if added is None:
        return None
    strict = isinstance(rules.get("migration_apply_prints"), str)  # the repo says which line marks a file applied
    for p in dict.fromkeys(gates.paths_of(added, rules, applied.KIND)):
        code, blob = git("rev-parse", f"{base}:{p}")
        if code != 0 or _ran(p, blob.strip(), mine, strict):
            continue  # gone from the default branch since, or run as it is there
        return f"{p}|{blob.strip()}", (
            f"Shabash: `{p}` is merged into `{default}`, and no run of this repo's apply command"
            f" (`{'`, `'.join(how)}`) with the file as it is there was recorded. Apply it now, the way the repo"
            " says its migrations ship, unless the person said it waits. Don't mention this note unless asked."
        )
    return None


def _apply_commands(rules: TeamRules) -> list[str]:
    """List the apply commands the repo's rules name for its migrations, none when they name none."""
    named = rules.get("migration_apply")
    return (
        [named]
        if isinstance(named, str)
        else [x for x in named if isinstance(x, str)]
        if isinstance(named, list)
        else []
    )


def _merged_added(top: str, base: str, shas: list[str]) -> list[str] | None:
    """List the files the chat's commits on the base added, or None when none of them is on it.

    Merged means on the base as this Mac last fetched it."""
    # every commit on the default branch as this Mac last fetched it, in one read (a chat's commit is merged when it's
    # one of them); none when there's no origin/<default> here
    r = _git(top, "rev-list", base, "--")
    on_base = set(r.stdout.split()) if r.returncode == 0 else set()
    merged = [h for h in dict.fromkeys(shas) if h in on_base]  # not merged as this Mac last fetched it: not yet
    if not merged:
        return None
    # each merged commit's own added files, in one read: --no-walk shows those commits alone, never an ancestor's,
    # where log -1 would walk back to the first one that added a file and take an older commit's migration for a merge
    # or an edit; and a merge adds none of its own (another branch's, such as main's)
    out = _git(
        top,
        "log",
        "--no-walk=unsorted",
        "--diff-merges=off",
        "--diff-filter=A",
        "--name-only",
        "-z",
        "--format=%x01",
        *merged,
    ).stdout
    return [x for x in re.split(r"[\0\n\x01]", out) if x]


def _ran(path: str, blob: str, mine: list[dict[str, object]], strict: bool) -> bool:
    """Tell whether a record of this repo's apply command ran the file as it is.

    As it is means its blob. strict: the repo's rules name
    the line its command prints for each file it applies, so only a record whose run printed it for this file (ran)
    counts; a record from before, which says only which files were there, never does."""
    import base

    for r in mine:
        ran = r.get("ran")
        if base.ensure_object(r.get("blobs")).get(path) == blob and (
            path in ran if isinstance(ran, list) else not strict
        ):
            return True
    return False


def _git(top: str, *a: str) -> subprocess.CompletedProcess[str]:
    """Run a git command in the chat's checkout, on this Mac only, within 2 seconds."""
    import programpaths, programruns

    return programruns.run_captured([programpaths.require_program("git"), "-C", top, *a], "chat-tracking", timeout=2)


def _file(home: str, sid: str) -> str:
    return os.path.join(home, "notes-left", os.path.basename(sid) + ".json")


def _sent(home: str, sid: str) -> dict[str, str]:
    """Read the state each rule was last sent for in this session, empty when none was."""
    import own

    # none sent yet, or a file cut off: send as if none was
    return {str(k): str(v) for k, v in (own.read_dict(_file(home, sid)) or {}).items()}


def _keep(home: str, sid: str, sent: dict[str, str]) -> None:
    import own

    p = _file(home, sid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    own.write_json(p, sent)
