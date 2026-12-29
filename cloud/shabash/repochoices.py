"""Keep the person's own choices for each repo on this Mac, never in the repo.

Anyone who can push to the repo could write a committed file.

  get_choices(root)         the choices for the repo at root, {"checks": [command, ...]} and the rest
  find_nearest_choices(path)  the same for a folder in no git checkout: its own, or the nearest one above it with any
  change_command(root, key, was, now)  one command changed, added or removed, from Settings
  checks_left(root)         the earlier checks an open list can still name; forget_checks_left(root, gone) after
  switch_check(paths, ...)  one check the repo gets on every change or before a release, on or off, from Workflow
  set_block(root, id, on)   one block the person adds for the repo or removes (blocks.py), from Workflow
  set_git_who(root, value)  how far their agent takes git there, the who-does-git block's value, from the same tab
  set_merges(root, picks)   who merges PRs there, from the same tab
  set_decisions(root, on)   whether each PR from the repo lists its task's decisions, from the same tab
  merges_shown(roots)       who merges, as Setup's Who merges? shows it for all of these repos
  set_merges_each(roots, picks)  that screen's Continue
  own_merges(saved, root)   who merges there, the person's own pick or Setup's answer, before the team's blocks
  ticks_change(allowed, repos)  the ticked folders are about to change: a repo that leaves keeps Setup's answer as it is
  team_each(roots)          what each repo's team shares in its .shabash/blocks.json, beside the person's own, for that tab
  set_teams(found)          each repo's team's blocks, saved as they're read from its default branch (teamblocks.py)
  use_team(root)            Use these: the team's blocks hold for the person too, and follow the team's file from then on
  see_team(root, ids)       which of the team's blocks the person has seen, so a later one shows as new until then
  turn_off(root)            Turn blocks off: the person's own and the team's, for them only
  kind_set(saved, paths)    the kind pressed for a project's folders; set_kind(paths, kind) saves it, None takes it out
  describe_unread_choices()  what Workflow says while that file can't be read
  find_choices_file()       where they're kept; Claude changing it is refused (before_tool.py)

  checks       the commands Claude runs after its last edit before a commit there (commitchecks.py)
  checks_left  [[command, ...], ...]: earlier commands for checks, whose Checks pass step an open list can still have
               (repo_rules.made_in): kept by the save that replaces them, in the same write, and forgotten once every
               open list of the repo has been rewritten since (listends). Emptying checks turns its block off,
               so after a catch-up that fails partway the step's words are known only from here
  checks_main  the commands Claude runs after its last edit before it merges a PR into the default branch there
               (a merge of origin's default branch in since needs only checks run after it: commitchecks.merge_held)
               (commitchecks.merge_held: the suite runs once, before main, not at every commit)
  blocks       the ids of the blocks the person added for the repo (blocks.IDS): every hook refusal of a commit, push,
               PR or merge holds only where its block is here (none until added), or in the team's once
               the person uses them: get_choices() gives both, the one place every hook, note and cloud copy reads
               them. The two of blocks.BY_COMMANDS aren't kept: get_choices() gives each where its commands are
               saved, and only there whatever an older build kept here or a team's file names
  team         {"blocks", "git_who", "broken"}: the team's, as last read; broken: its file there now can't be read, so
               what it said before that stays
  team_on      the person pressed Use these; nothing of the team's holds before
  team_seen    the team's blocks the person has seen since
  git_who      the who-does-git block's value (kinds.GIT_WHO_CHOICES), unset until picked (blocks.GIT_WHO_DEFAULT)
  merge_feature  who merges a PR into the feature branch, "agent" or "you" (kinds.MERGE_WHO_CHOICES)
  merge_main     the same for a merge into the default branch; each unset until picked (blocks.MERGE_DEFAULT)
  decisions    true: each PR's description lists its task's decisions, where the repo's own rules.json doesn't say
               (gates.decisions_written). Off until turned on, for this repo alone
  kind         "own" or "team", This repo is: Mine or A team's, under each folder of its project (repokind.repo_kind)
  required     the ids of the checks this repo gets on every change, read by read_standard(); not there until chosen
               here, so your choice for every repo (checks.json's standard) holds: the Workflow tab sets the repo
               picked, nothing wider
  release      the same, before a release

Beside the repos, under SETUP and nowhere else, is the person's last answer to Setup's Who merges?: {merge_feature,
merge_main}; repos, the ones it was given for; and left, {a repo since unticked: the answer as it was then}. Without a
pick of its own, every ticked repo follows the answer, one added after Setup too, and an unticked one keeps the answer
it left with until it's ticked again (ticks_change); get_choices() gives it as the repo's. A repo holds only what was
picked for it on Workflow (and what older builds' Setup saved there).

Kept in ~/.shabash/repo-choices.json by the repo's real path: its main checkout's, which every checkout of it reads
(gitplace.main_checkout, repotop.choices). What one repo's record says is choicerecord.py's; this module keeps the file
and each save's turn. Standard library, base, blocks, choicerecord, flags, kinds, levers, own and reads only: the hooks
carry a copy (mac/build.sh).
"""

from __future__ import annotations
from base import (
    ValueProblem,
    ensure_object,
    shorten_home_path,
)  # ValueProblem: a failure whose words are for the person (base.Problem)

import contextlib, os, threading

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple, TypedDict

    from flags import Resolve
    from kinds import MergeWhoChoice
    from records_settings import RepoChoicesRepo, RepoTeamBlocks
    from records_chats import SetupMerging

    Choices = RepoChoicesRepo  # a repo's choices, as get() gives them; repotop names it too

    class Standard(TypedDict):
        """The checks a repo gets on every change and before a release, by check id.

        read_standard() gives them.
        """

        required: List[str]  # on every change
        release: List[str]  # before a release


import blocks, choicerecord, flags, kinds, levers, own, reads

KEYS = ("checks", "checks_main")
MERGES = ("merge_feature", "merge_main")  # who merges each kind of PR (set_merges)
# what Setup's Who merges? starts at: who merges where nothing is picked: one default everywhere
MERGES_START = blocks.MERGE_DEFAULT
# who merges in a folder that's no repo the person ticked: their agent, both, so nothing is held there (rulebook.due:
# a chat there isn't Shabash's) and blocks.MERGE_DEFAULT is only for the repos Shabash was given; the cloud's copy is
# cloud_hook.mjs's NO_REPO
NO_REPO_MERGES: Dict[str, MergeWhoChoice] = {"merge_feature": "agent", "merge_main": "agent"}
SETUP = "setup"  # the file's key for Setup's answer on who merges: never a repo's, which is a whole path
STANDARD = ("required", "release")  # the checks the repo gets, by check id (switch_check)
KINDS = ("own", "team")  # what This repo is saves: Mine, or A team's


def find_choices_file() -> str:
    return os.path.join(flags.find_data_home(), "repo-choices.json")


def saved_all() -> Dict[str, object]:
    """Read every repo's choices at once, or nothing when none are saved or the file can't be read.

    It's the whole file, read once by a caller that asks about many repos (kind_set).
    """
    return own.read_dict(find_choices_file()) or {}  # none yet, or cut off: no choices made


def describe_unread_choices() -> str:
    """Say what's wrong while the choices file is there but can't be read, or "" when it's fine.

    No choice in it holds on this Mac until it can be.
    """
    if not own.is_path_or_link_there(find_choices_file()) or own.read_dict(find_choices_file()) is not None:
        return ""
    return f"{_cant_read()}, so none of your blocks, checks or merge choices hold on this Mac. {_TO_FIX}"


def _cant_read() -> str:
    return f"{shorten_home_path(find_choices_file())} can't be read"


_TO_FIX = "Fix it, or delete it to start again."


def get_choices(root: object) -> Choices:
    """Return the person's choices for a repo, or the defaults for no repo.

    root is the repo's. No repo is "", a folder the person didn't tick: the file is left unread, as nothing in it is
    about such a folder (_entry, _setup_for), and who merges is NO_REPO_MERGES.
    """
    if not (isinstance(root, str) and root):
        c = _of({}, "")
        c["merge_feature"], c["merge_main"] = NO_REPO_MERGES["merge_feature"], NO_REPO_MERGES["merge_main"]
        return c
    return _of(saved_all(), root)


def get_each(roots: List[str], real: "Optional[Resolve]" = None) -> List[Choices]:
    """Return the person's choices for each of several repos, reading the file once.

    Each is as get_choices() gives it. real: a caller's os.path.realpath that keeps where each path was until its own
    answer is done. It finds what's saved for a repo; whether a folder is ticked is asked of the disk each time
    (flags.in_folders).
    """
    saved = saved_all()
    return [_of(saved, r, real) for r in roots]


def added_anywhere(block: str) -> bool:
    """Whether a block is added for any repo.

    By the person or by a team whose blocks they use, the file read once. Who merges there is left unasked: it asks
    the disk whether each repo is in a ticked folder, and no block depends on it."""
    saved = saved_all()
    return any(block in _blocks_on(_entry(saved, root)) for root in saved)


def checks_kept() -> List[List[str]]:
    """List the commands each repo runs before a commit, with the earlier ones a checklist can still name.

    The earlier ones are those an open list can still name (checks_left). It's for each repo that has any saved,
    ticked or not.
    """
    return [
        c
        for x in saved_all().values()
        for c in (
            choicerecord.read_commands(ensure_object(x).get("checks")),
            *choicerecord.read_checks_left(ensure_object(x)),
        )
    ]


def checks_left(root: str) -> List[List[str]]:
    """List the earlier check commands that an open checklist of a repo can still have as a step.

    They're the repo at root's checks_left.
    """
    return choicerecord.read_checks_left(_entry(saved_all(), root))


def forget_checks_left(root: str, gone: List[List[str]]) -> None:
    """Forget earlier check commands once no open checklist of a repo names them.

    Every open list of the repo at root was rewritten after these were left (listends).

    One left since, by another save, stays. Written only when one goes.
    """
    if any(c in gone for c in checks_left(root)):
        _change(root, lambda was: {"checks_left": [c for c in choicerecord.read_checks_left(was) if c not in gone]})


def _blocks_on(got: Mapping[str, object]) -> List[str]:
    """List the blocks that hold in a repo, in the order Workflow shows them.

    got is what's saved for it (_entry). They're the person's own, their team's where they use those, and the ones
    that typed commands turn on (blocks.BY_COMMANDS).
    """
    on = set(choicerecord.read_blocks(got)[0])
    if got.get("team_on") is True:
        on.update(choicerecord.read_blocks(ensure_object(got.get("team")))[0])
    on.update(b for b, k in blocks.BY_COMMANDS.items() if choicerecord.read_commands(got.get(k)))
    return [b for b in blocks.IDS if b in on]


def _of(saved: Mapping[str, object], root: object, real: "Optional[Resolve]" = None) -> Choices:
    got = _entry(saved, root, real)
    mine, who = choicerecord.read_blocks(got)
    feature, main = own_merges(saved, root, real)
    if got.get("team_on") is True:
        team, theirs = choicerecord.read_blocks(ensure_object(got.get("team")))
        if "who-does-git" in team:  # both hold it: the stricter; only the team does: the team's
            who = blocks.both_allow(who, theirs) if "who-does-git" in mine else theirs
            if not blocks.agent_merges({"blocks": team, "git_who": theirs}, into_main=True):
                main = "you"  # the team's leaves main to the person, and a pick of their own never loosens the team's
    commands = {k: choicerecord.read_commands(got.get(k)) for k in KEYS}
    return {
        "checks": commands["checks"],
        "checks_main": commands["checks_main"],
        "blocks": _blocks_on(got),
        "git_who": who,
        "merge_feature": feature,
        "merge_main": main,
        "decisions": got.get("decisions") is True,
    }


def _entry(saved: Mapping[str, object], root: object, real: "Optional[Resolve]" = None) -> Mapping[str, object]:
    """Return what's saved for one repo, or an empty record when nothing is."""
    return ensure_object(saved.get((real or os.path.realpath)(root))) if isinstance(root, str) and root else {}


def own_merges(
    saved: Mapping[str, object], root: object, real: "Optional[Resolve]" = None
) -> "tuple[Optional[MergeWhoChoice], Optional[MergeWhoChoice]]":
    """Return who merges in a repo: the person's pick there, else their answer in Setup.

    It's who merges into the feature branch and who into main at root, in saved (the whole file). Setup's answer there
    is _setup_for's. real is get_each's.

    Where the repo's own who-does-git is added with a value other than "all", which left main to the person before who
    merges was its own choice, Setup's Your agent doesn't loosen it; its You holds whatever who-does-git says.
    """
    got = _entry(saved, root, real)
    feature, main = choicerecord.read_merges(got)
    if (feature and main) or not setup_answered(saved):
        return feature, main
    setup_feature, setup_main = choicerecord.read_merges(_setup_for(saved, root, real))
    mine, who = choicerecord.read_blocks(got)
    if setup_main == "agent" and blocks.who_of({"blocks": mine, "git_who": who}) not in (None, "all"):
        setup_main = None
    return feature or setup_feature, main or setup_main


def _setup_for(saved: Mapping[str, object], root: object, real: "Optional[Resolve]" = None) -> Mapping[str, object]:
    """Return Setup's answer on who merges as it holds for one repo.

    It's as it was when the repo was unticked, else as it is now.

    {} for a folder the question isn't about, neither a repo it was answered for nor a ticked one.
    """
    if not isinstance(root, str) or not root:
        return {}
    at, left = os.path.realpath(root), _left(saved)  # where it is now: its answer holds for a ticked folder only
    if at in left and not flags.is_folder_ticked(root, "git", real):
        return ensure_object(left[at])
    return ensure_object(saved.get(SETUP)) if at in _asked(saved) or _ticked_repo(root, real) else {}


def _left(saved: Mapping[str, object]) -> Mapping[str, object]:
    """Return Setup's answer on who merges as each unticked repo last had it.

    It's in saved (the whole file), by the repos' real paths.
    """
    return ensure_object(ensure_object(saved.get(SETUP)).get("left"))


def ticks_change(allowed: object, repos: "Callable[[], List[str]]") -> None:
    """Keep Setup's answer on who merges for each repo that's about to be unticked.

    The ticked folders are about to be saved as allowed (folders.allowed), the old ones still in the settings file.
    Each repo that leaves keeps the answer as it is now, as Setup's and not as a pick of its own, and one that's
    ticked again follows Setup.

    repos: the repos in the old folders, asked for only once Setup was answered. Where this file can't be read
    nothing in it holds, and it's left as it is.
    """
    with _hold_choices():
        d = saved_all()
        if not setup_answered(d):
            return
        was = d[SETUP]
        _keep_left(d, [r for r in repos() if _setup_for(d, r)], lambda r: flags.in_folders(r, allowed))
        if d[SETUP] != was:
            _write(d)


def _keep_left(d: "Dict[str, object]", followed: List[str], ticked: "Callable[[str], bool]") -> None:
    """Update the record of unticked repos and the Setup answer each one keeps.

    d's record (_left) is brought up to ticked. The repos in followed, which had Setup's answer until now, take it as
    it is, and so does one the answer was given for that has no record (a settings file lost or changed by hand).
    """
    left, now = dict(_left(d)), {os.path.realpath(r) for r in followed}
    feature, main = choicerecord.read_merges(ensure_object(d.get(SETUP)))
    for r in {*left, *_asked(d), *now}:
        if ticked(r):
            left.pop(r, None)
        elif r in now or r not in left:
            left[r] = {"merge_feature": feature, "merge_main": main}
    d[SETUP] = {**ensure_object(d.get(SETUP)), "left": left}


def _asked(saved: Mapping[str, object]) -> List[str]:
    """List the repos that Setup's question about who merges was answered for.

    They're in saved (the whole file), by their real paths.
    """
    return choicerecord.read_ids(ensure_object(saved.get(SETUP)).get("repos"))


def _ticked_repo(root: object, real: "Optional[Resolve]") -> bool:
    """Whether a folder is the top of a git checkout the person ticked.

    A checkout in a ticked folder counts. Its .git is looked for by name.
    """
    if not isinstance(root, str) or not flags.is_folder_ticked(root, "git", real):
        return False
    return reads.is_path_there(os.path.join(root, ".git"), "git")


def setup_answered(saved: Mapping[str, object]) -> bool:
    """Whether the person has answered Setup's question about who merges.

    The answer is looked for in saved (the whole file). A repo with nothing saved follows it.
    """
    return any(choicerecord.read_merges(ensure_object(saved.get(SETUP))))


def team_each(roots: List[str], real: "Optional[Resolve]" = None) -> "List[Optional[RepoTeamBlocks]]":
    """Return what each repo's team shares, beside the person's own, or None where it shares no blocks.

    There's one for each of roots (RepoTeamBlocks). real is get_each's.
    """
    saved = saved_all()
    return [choicerecord.describe_team(_entry(saved, r, real)) for r in roots]


def read_standard(root: object, saved: Optional[Mapping[str, object]] = None) -> Optional[Standard]:
    """Return the checks chosen for a repo, or None until any are, so your choice for every repo holds.

    They're for the repo at root, as switch_check saved them.

    A list that isn't one (a hand edit) is no checks. saved: the file, read once by a caller asking about many repos
    (saved_all).
    """
    c = (
        (saved_all() if saved is None else saved).get(os.path.realpath(root))
        if isinstance(root, str) and root
        else None
    )
    if not isinstance(c, dict) or not any(k in c for k in STANDARD):
        return None
    return {"required": choicerecord.read_ids(c.get("required")), "release": choicerecord.read_ids(c.get("release"))}


def find_nearest_choices(path: str) -> Choices:
    """Return the choices for a folder in no git checkout, its own or the nearest folder's above it.

    It's get_choices() for a project that isn't a repo, or for a folder no longer ticked. It looks up to the home
    folder, so Claude working in a folder inside the project has them too.
    """
    saved, home = saved_all(), os.path.realpath(os.path.expanduser("~"))
    known = {*saved, *_asked(saved), *_left(saved)}
    cur = os.path.realpath(path or ".")
    while cur not in known and cur != home and os.path.dirname(cur) != cur:
        cur = os.path.dirname(cur)
    return _of(saved, cur if cur in known else "")


def _put(root: str, values: Mapping[str, object]) -> str:
    """Saves values among the repo at root's choices, keeping the rest; its real path, where they're kept."""
    return _change(root, lambda _was: values)


def _to_save() -> Dict[str, object]:
    """Read every repo's choices for a save to change, refusing when the file is there but can't be read.

    A save writes the whole file back. One that can't be read is a ValueProblem: written over, it would take every
    other repo's choices with it.
    """
    there = own.is_path_or_link_there(find_choices_file())
    d = own.read_dict(find_choices_file())
    if d is None and there:
        raise ValueProblem(f"{_cant_read()}, so nothing was saved. {_TO_FIX}")
    return d or {}


def _change(root: str, values: "Callable[[Mapping[str, object]], Mapping[str, object]]") -> str:
    """_put, of what values makes of the repo's choices as they are now, read in the same turn as the save."""
    with _hold_choices():
        d = _to_save()
        real = os.path.realpath(root)
        was = ensure_object(d.get(real))
        d[real] = {**was, **values(was)}
        _write(d)
    return real


_SAVING = threading.Lock()  # a press and a refresh take turns (_hold_choices)


@contextlib.contextmanager
def _hold_choices() -> "Iterator[None]":
    """Keep every other save out while one reads the file, changes it and writes it.

    _SAVING keeps out this copy's other saves, and the lock file beside the choices keeps out another copy of
    Shabash. Raises RuntimeProblem as flags.SaveTurn does, with nothing saved.
    """
    os.makedirs(flags.find_data_home(), exist_ok=True)
    with _SAVING, flags.SaveTurn(find_choices_file(), levers.SETTINGS_LOCK_WAIT_SECONDS):
        yield


SAVED: "list[Callable[[], None]]" = []  # what runs after each save: in the app, the cloud's copy is sent (cloudinbox)


def _write(d: "Dict[str, object]") -> None:
    """Every repo's choices, as the one file they're kept in, then each of SAVED."""
    own.write_json(find_choices_file(), d)
    _tell_saved()


def _tell_saved() -> None:
    """Run each of SAVED, once a save is written."""
    for saved in SAVED:
        saved()


def change_command(root: str, key: str, was: str, now: str) -> Choices:
    """Change one of a repo's check commands, keeping its others as saved right then.

    was is the command as the page showed it, or "" for one added. now is what it becomes, or "" for one removed. One
    that isn't there any more is added at the end, so the words typed are never lost. A command is kept once.
    """
    if key not in KEYS:
        raise ValueProblem(f"not a repo choice: {key}")

    def values(saved: Mapping[str, object]) -> Mapping[str, object]:
        have, new = choicerecord.read_commands(saved.get(key)), now.strip()
        changed = [new if x == was else x for x in have] if was in have else [*have, new]
        commands = [x for x in dict.fromkeys(changed) if x]
        return {key: commands, **choicerecord.keep_replaced(saved, key, commands)}

    return get_choices(_change(root, values))


def switch_check(paths: List[str], which: str, copies: List[str], on: bool, every: Mapping[str, List[str]]) -> None:
    """Turn one check on or off for a project's repo, keeping its other checks as saved right then.

    which is its list: required, on every change, or release, before one (STANDARD). copies: the check's ID, then the
    ID of each other of the person's that is the same team check, so off takes out whichever is there. every: the
    checks the repo gets while it has no lists of its own, which the lists it gets here start from. Saved under each
    of the project's folders in one write, so a refused save changes none.
    """
    with _hold_choices():
        d = _to_save()
        was = next((s for p in paths if (s := read_standard(p, d)) is not None), None) or every
        picked = {"required": list(dict.fromkeys(was["required"])), "release": list(dict.fromkeys(was["release"]))}
        if not on:
            picked[which] = [x for x in picked[which] if x not in copies]
        elif not any(x in copies for x in picked[which]):
            picked[which].append(copies[0])
        for p in paths:
            _keep(d, p, {**_entry(d, p), **picked})
        _write(d)


def set_block(root: str, block: object, on: object) -> Choices:
    """Add one block for a repo, or remove it, keeping the others this build knows as saved right then.

    It's for the repo at root. block is one of blocks.IDS, and on is whether it's added from now on: a page that's out
    of date changes the one block pressed and no other this build knows. A saved id it doesn't know is dropped. One of
    blocks.BY_COMMANDS isn't kept: the commands saved for it say whether it's on (_of).
    """
    if not isinstance(block, str) or block not in blocks.IDS:
        raise ValueProblem(f"not a block: {block}")
    if not isinstance(on, bool):
        raise ValueProblem("a block is on or off")

    def values(was: Mapping[str, object]) -> Mapping[str, object]:
        others = [b for b in choicerecord.read_ids(was.get("blocks")) if b != block]
        return {"blocks": choicerecord.order_blocks([*others, block] if on else others)}

    return get_choices(_change(root, values))


def set_setup(
    root: str, ids: List[str], picks: Mapping[str, object], command: str, check: str, every: Mapping[str, List[str]]
) -> Choices:
    """Save everything the Workflow guide's last button turns on in a repo, in one write.

    It's for the repo at root: ids, the blocks added to those already there; picks, git_who and who merges (MERGES);
    command, one more that runs before each commit, and check, the ID of the person's own rule, neither changed when
    empty. every: the checks the repo gets while it has no lists of its own, which the lists check starts keep.
    """
    who = picks.get("git_who")
    if not (isinstance(who, str) and who in blocks.LEVEL):
        raise ValueProblem(f"not a git choice: {who}")
    _merges_checked({k: v for k, v in picks.items() if k != "git_who"})
    unknown = [x for x in ids if x not in blocks.IDS]
    if unknown:
        raise ValueProblem(f"not a block: {', '.join(unknown)}")

    def values(was: Mapping[str, object]) -> Mapping[str, object]:
        now: Dict[str, object] = {
            **picks,
            "blocks": choicerecord.order_blocks([*ids, *choicerecord.read_ids(was.get("blocks"))]),
        }
        have = choicerecord.read_commands(was.get("checks"))
        if command and command not in have:
            run = [*have, command]
            now.update(checks=run, **choicerecord.keep_replaced(was, "checks", run))
        if check:
            start = was if any(k in was for k in STANDARD) else every
            now.update({k: choicerecord.read_ids(start.get(k)) for k in STANDARD})
            now["required"] = list(dict.fromkeys([*choicerecord.read_ids(start.get("required")), check]))
        return now

    return get_choices(_change(root, values))


def set_git_who(root: str, value: object) -> Choices:
    """Save how far the person lets their agent take git in a repo.

    It's for the repo at root: the who-does-git block's value, one of blocks.LEVEL's keys (kinds.GIT_WHO_CHOICES).
    """
    if not (isinstance(value, str) and value in blocks.LEVEL):
        raise ValueProblem(f"not a git choice: {value}")
    return get_choices(_put(root, {"git_who": value}))


def set_decisions(root: str, on: object) -> Choices:
    """Save whether each PR from a repo lists its task's decisions, for the repo at root."""
    if not isinstance(on, bool):
        raise ValueProblem("decisions in PRs are on or off")
    return get_choices(_put(root, {"decisions": on}))


def set_merges(root: str, picks: Mapping[str, object]) -> Choices:
    """Save who merges PRs in a repo, as the person picked it.

    It's for the repo at root.

    picks has one or both of MERGES, each one of kinds.MERGE_WHO_CHOICES.
    """
    _merges_checked(picks)
    if not picks:
        raise ValueProblem("not who merges: nothing picked")
    return get_choices(_put(root, picks))


def _merges_checked(picks: Mapping[str, object]) -> None:
    wrong = [f"{k} {v}" for k, v in picks.items() if k not in MERGES or not kinds.is_merge_who_choice(v)]
    if wrong:
        raise ValueProblem(f"not who merges: {', '.join(wrong)}")


def merges_shown(roots: List[str]) -> SetupMerging:
    """Return who merges as one answer for several repos, or None for a kind where they differ.

    It's for each of MERGES: who does in each repo, as the holds have it (blocks.agent_merges). Where two differ, the
    screen says Varies by repo. With no repos it's MERGES_START.
    """
    each = get_each(roots)
    return {
        "merge_feature": _one_answer([_merger(c, into_main=False) for c in each], MERGES_START["merge_feature"]),
        "merge_main": _one_answer([_merger(c, into_main=True) for c in each], MERGES_START["merge_main"]),
    }


def _merger(c: Choices, into_main: bool) -> MergeWhoChoice:
    """Who merges one kind of PR in a repo with these choices."""
    return "agent" if blocks.agent_merges(c, into_main) else "you"


def _one_answer(each: "List[MergeWhoChoice]", start: MergeWhoChoice) -> "Optional[MergeWhoChoice]":
    """The answer every repo gives, start where there's none, None where two differ."""
    said = set(each) or {start}
    return said.pop() if len(said) == 1 else None


def set_merges_each(roots: List[str], picks: Mapping[str, object]) -> None:
    """Save Setup's answer on who merges, which every ticked repo without a pick of its own follows.

    It's Continue on Who merges?. The answer is kept under SETUP alone, and a repo added later follows it too.

    A choice the person picked there (picks: none, one or both of MERGES) is every one of these repos', so a pick of
    their own that says otherwise comes out; one that says the same stays, since it can allow what Setup's answer
    alone doesn't (own_merges). One they left alone changes nothing: their last answer here stays, and the first time
    it's what the screen showed (merges_shown), or where it varies, starts at. One write for them all; no repo, no
    question, nothing saved.
    """
    _merges_checked(picks)
    if not roots:
        return
    with _hold_choices():
        d, shown = _to_save(), merges_shown(roots)
        last_feature, last_main = choicerecord.read_merges(ensure_object(d.get(SETUP)))
        asked = {os.path.realpath(r) for r in roots}
        if last_feature or last_main:  # an unticked repo keeps the answer that's about to change
            _keep_left(d, [], lambda r: r in asked or flags.is_folder_ticked(r, "git"))
        d[SETUP] = {
            "merge_feature": picks.get("merge_feature")
            or last_feature
            or shown["merge_feature"]
            or MERGES_START["merge_feature"],
            "merge_main": picks.get("merge_main") or last_main or shown["merge_main"] or MERGES_START["merge_main"],
            "repos": sorted({*_asked(d), *asked}),
            "left": _left(d),
        }
        for root in roots:
            _keep(d, root, {k: v for k, v in _entry(d, root).items() if picks.get(k, v) == v})
        _write(d)


def _keep(d: "Dict[str, object]", root: str, values: Mapping[str, object]) -> None:
    """Set everything that's kept for one folder, taking its entry out when nothing is left.

    values is all that's kept for the folder at root in d, the whole file. With no entry, find_nearest_choices() still
    finds a folder above it.
    """
    if values:
        d[os.path.realpath(root)] = values
    else:
        d.pop(os.path.realpath(root), None)


def set_teams(found: "Iterable[Tuple[str, Optional[Mapping[str, object]]]]") -> None:
    """Save each repo's team's blocks as they're read, only where they changed.

    A repo's hold from its own save, not from the end of the pass.

    found gives each repo with what was read from its .shabash/blocks.json: None where it has no such file, and
    {"broken": True} where it can't be read: what it said before stays then. It reads each as it's asked for, with no
    save held up meanwhile. The cloud's copy is sent only when a save is made, once for them all, a read that fails
    included.

    Each repo is compared with the choices as they are in that moment, in a save's own turn: the file is opened again
    only when it isn't the one last read (own.file_state), so one the person saved between two repos is seen.
    """
    d: "Dict[str, object]" = {}
    read: "Optional[Tuple[int, int, int]]" = None  # the version of the file d is, None with none there
    saved = False
    try:
        for root, one in found:
            with _hold_choices():
                now = own.file_state(find_choices_file())
                if now is None or now != read:
                    d, read = _to_save(), now
                real = os.path.realpath(root)
                kept = choicerecord.add_team(ensure_object(d.get(real)), one)
                if kept is not None:
                    own.write_json(find_choices_file(), {**d, real: kept})
                    saved = True
    finally:
        if saved:
            _tell_saved()


def use_team(root: str) -> Choices:
    """Make the team's blocks hold for the person too in this repo, now and as the team changes them.

    It's Use these.

    Only those this build shows are seen: one it doesn't know is new in the build that does.
    """
    return get_choices(
        _change(
            root,
            lambda got: {"team_on": True, "team_seen": choicerecord.read_blocks(ensure_object(got.get("team")))[0]},
        )
    )


def see_team(root: str, ids: object) -> None:
    """The team's blocks the person has now seen, added to those before."""
    if not (isinstance(ids, list) and all(isinstance(x, str) and x in blocks.IDS for x in ids)):
        raise ValueProblem("blocks are a list of block ids")
    _change(root, lambda got: {"team_seen": list(dict.fromkeys([*choicerecord.read_ids(got.get("team_seen")), *ids]))})


def turn_off(root: str) -> Choices:
    """Turn every block off for the person in this repo, their own and the team's.

    It's Turn blocks off, and it lasts until they add one or press Use these again.
    """
    return get_choices(_put(root, {"blocks": [], "team_on": False}))


def kind_set(saved: Mapping[str, object], paths: object, real: Resolve = os.path.realpath) -> str | None:
    """Return whether the person said a project's repo is theirs or a team's, or None when they didn't.

    It's the kind pressed for the project's folders (paths, as data.json lists them) in saved (saved_all): "team"
    where any of them says so, the stricter, else "own" where any does, else None: Shabash works it out.
    real is get_each's.
    """
    got = set()
    for p in paths if isinstance(paths, list) else []:
        c = saved.get(real(p)) if isinstance(p, str) and p else None
        got.add(c.get("kind") if isinstance(c, dict) else None)
    return "team" if "team" in got else "own" if "own" in got else None


def set_kind(paths: List[str], kind: str | None) -> None:
    """Save whether a project's repo is the person's own or a team's, or forget what they said.

    It's This repo is: Mine ("own") or A team's ("team"), saved under each of the project's folders, or taken out
    (None), so the repo follows what Shabash works out again.
    """
    if kind is not None and kind not in KINDS:
        raise ValueProblem(f"not a kind of repo: {kind}")
    with _hold_choices():
        d = _to_save()
        for p in paths:
            rest = {k: v for k, v in _entry(d, p).items() if k != "kind"}
            _keep(d, p, rest if kind is None else {**rest, "kind": kind})
        _write(d)
