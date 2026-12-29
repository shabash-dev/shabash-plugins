"""Read the person's own switches and private mode, as the hooks read them.

These are the readers of shabash.config.json (settings, chosen, person_on, ticked, picked_agents, claude_dir). Shabash
keeps no testing switches: every feature is on, but for the few a person turns on in Settings or on Workflow (OPT_IN).

Hooks read the file (no network in a hook), so this module imports nothing of Shabash's but reads.py (standard library,
the record of what a ticked folder was opened for): the hooks carry a copy of both (plugin/hooks), and so does the PR
receipt (plugin/scripts), for the data folder and Claude Code's. Edit this file only: mac/build.sh copies it there.

In this file, in order:

  a settings file's save    SaveTurn, one save at a time across copies of Shabash
  policy and private mode   home, policy_files, the kept JSON reader, private, own_key_used
  settings and switches     settings, chosen, person_on, OPT_IN, HIDDEN_SWITCHES
  ticked folders            ticked, allowed_folders, in_folders, within, as_ticked, WORKTREE_HOMES
  agents and their history  picked_agents, hooks_on, refusals_on, history_read, read_agents, claude_dir
  a repo's file             the step reader, Theirs, held, told, repo_json, until, mend

The programs Setup saved are programpaths.py's.
"""

from __future__ import annotations

import base, json, os, own, reads

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import IO, Callable, Generator, Iterable

    Resolve = Callable[[str], str]  # where a path really is: os.path.realpath, or a caller's that asks once per path


POLICY = ["/Library/Application Support/Shabash/policy.json"]  # then ~/.shabash/policy.json, as policy.py reads it

# the compiled app (and its hooks) never takes a SHABASH_* setting from the environment (rule 2); tests and a checkout do
COMPILED = "__compiled__" in globals()


class SaveTurn(own.held):
    """Keep one of the person's settings files to one save at a time, across every copy of Shabash.

    `with SaveTurn(path, wait):` around the read, the change and the write of the file at path. Another version, or a
    checkout run by hand, waits its turn, so no change is written over by one who read the file before it.

    Raises RuntimeProblem, in words for the person, when another copy keeps the file past wait seconds: the block
    never runs, and nothing tries the save again.
    """

    def __init__(self, path: str, wait: float) -> None:
        super().__init__(path + ".lock", wait)

    def __enter__(self) -> None:
        try:
            super().__enter__()
        except TimeoutError:
            raise base.RuntimeProblem(
                "Shabash couldn't save this setting because another copy of Shabash is saving one. Try again."
            ) from None


def find_data_home() -> str:
    return base.data_home(COMPILED)  # reads keeps its record there; this module's own COMPILED, as common's


def policy_files(data: str) -> list[str]:
    """List where a company's policy file can be, in the order they're read.

    The first policy.json that exists wins: the one IT pushes, then the one in the data folder (data).

    The transcript copy reads them here; policy.py (the engine's reader) keeps its own PATHS in the same order.
    """
    return POLICY + [os.path.join(data, "policy.json")]


# file -> (its version: time, size, inode, permissions; what it said: its JSON, or the ValueError it raised)
_KEPT: dict[str, tuple[tuple[int, int, int, int], object]] = {}


def _json_kept(
    path: str,
    stat: Callable[[], os.stat_result],
    opener: Callable[[], IO[str]],
) -> object:
    """Return a file's JSON as it is now, parsed again only when the file changed.

    Changed is its time, size, inode or permissions: a rebuild of All work asks for the switches thousands of times.

    Stat and opener: the file's stat() and open(), through own or the reads.at it's looked at by. OSError when it
    can't be read and ValueError when it isn't JSON, as json.load raises them.
    """
    s = stat()
    version = (s.st_mtime_ns, s.st_size, s.st_ino, s.st_mode)
    hit = _KEPT.get(path)
    if hit and hit[0] == version:
        if isinstance(hit[1], ValueError):
            raise hit[1]
        return hit[1]
    try:
        with opener() as fh:
            got: object = json.load(fh)
    except ValueError as e:
        _KEPT[path] = (version, e)  # the same file again is the same broken file
        raise
    _KEPT[path] = (version, got)
    return got


def _own_json(path: str) -> object:
    """_json_kept for a file in the data folder."""
    return _json_kept(path, lambda: own.read_stat(path), lambda: own.open_text(path))


own_json = _own_json  # for other modules' files in the data folder: the same object back until the file changes


# Private mode: IT turns it on in the policy file only an admin can change (POLICY[0], with "private": true). Shabash's
# server then gets only the sign-in, your plan, the update check and, on your press, the request that deletes your
# account (sentcalls.PRIVATE_ALLOWS refuses the rest), and Shabash's AI and cloud sessions are off. No switch in the app
# turns it on or off, and the data folder's policy.json never turns it on: anyone on the Mac can write that one
# in the data folder: Team's last read of teammates' branches (srv_team_git.team_read), which the helper's teammates reads
TEAM_OVERLAP_FILE = "team-overlap.json"
# in the data folder: where the AI goes on a paid team seat's own Anthropic key (ownkey.ROUTE)
OWN_KEY_FILE = "own-key"


def is_private_mode() -> bool:
    """Whether IT has put Shabash in private mode on this Mac.

    It's on when IT's policy file says "private": true, or doesn't read, which is read as the strictest, as policy.py
    does.

    Shabash's server then gets only what sentcalls.PRIVATE_ALLOWS lets through.
    """
    p = reads.at(POLICY[0], "policy")
    if not p.exists():
        return False
    try:
        d = _json_kept(POLICY[0], p.stat, p.open_text)
    except (OSError, ValueError):
        return True  # a policy that doesn't read: the strictest (docstring)
    return not isinstance(d, dict) or d.get("private") is True


def own_key_used() -> bool:
    """Whether the person's own Anthropic key is in use.

    It is when ownkey's route file (ownkey.ROUTE) is there, whatever it holds, as one that can't be read must still
    keep the recap off Shabash's server.

    Read without the Keychain.
    """
    return own.is_path_or_link_there(os.path.join(find_data_home(), OWN_KEY_FILE))


def app_gone() -> bool:
    """Whether the app that installed the compiled hooks has been deleted or moved to the Trash.

    Then every hook does nothing, so a person who throws Shabash away isn't left with it running.

    ~/.shabash/bin/app-path is written by the app (hookfiles.copy_compiled_engine); with no such file (a checkout, the tests) the app
    counts as present.
    """
    try:
        with own.open_text(os.path.join(find_data_home(), "bin", "app-path")) as fh:
            app = fh.read().strip()
    except OSError:
        return False  # no app-path file (a checkout, the tests): the app counts as present
    return bool(app) and (not own.is_folder(app) or "/.Trash/" in app + "/")  # Shabash's own app


def read_settings(data: str | None = None) -> dict[str, object] | None:
    """Return the person's settings, or None when the file is missing or can't be used.

    They're shabash.config.json in data, else in find_data_home(), as parsed. It can't be used when it doesn't parse
    or isn't an object: each reader says what no settings means for its answer.
    """
    try:
        d = _own_json(
            os.path.join(data or find_data_home(), "shabash.config.json")
        )  # parsed again only when it changed
    except (OSError, ValueError):  # no settings yet, or ones that don't read: the caller's own answer
        return None
    return d if isinstance(d, dict) else None


def settings_broken() -> bool:
    """The settings file is there and can't be used: it can't be opened, doesn't parse, or isn't an object."""
    return read_settings() is None and own.is_path_there(os.path.join(find_data_home(), "shabash.config.json"))


def is_feature_chosen(name: str, cfg: object) -> bool:
    """Say whether the person has a feature on, from their saved choice.

    Saved under its name in shabash.config.json (cfg as settings() read it): for an OPT_IN feature, on once they turned it on (or, in a settings file from before the opt_in mark,
    unless they turned it off); a hidden switch (flags.HIDDEN_SWITCHES), always on; for the rest, on unless they
    turned it off. No settings yet: an opt-in feature isn't chosen, the rest are on."""
    if name in HIDDEN_SWITCHES:
        return True
    if not isinstance(cfg, dict):
        return name not in OPT_IN
    key = OPT_IN.get(name, name)
    if name in OPT_IN and cfg.get("opt_in"):
        return cfg.get(key) is True
    return cfg.get(key) is not False


def person_on(name: str, data: str | None = None) -> bool:
    """Whether the person has this feature on, by their own choice in the settings.

    is_feature_chosen decides. data: the data folder, else find_data_home().
    """
    return is_feature_chosen(name, read_settings(data))


def github_yes(data: str | None = None) -> bool:
    """Whether the person said yes to GitHub in Setup and hasn't taken it back in Settings.

    It's shabash.config.json → consent.github being true, as settingsfile.github_on reads it in the engine. data: the
    data folder, else find_data_home().
    """
    cfg = read_settings(data)
    c = cfg.get("consent") if isinstance(cfg, dict) else None  # no config, or one that doesn't read: no yes
    return isinstance(c, dict) and c.get("github") is True


# The features a person turns on in Settings or on Workflow (off until chosen, as standard apps run), each with the
# settings key its choice is saved under. No rule holds a feature that changes what the agent does off by default:
# these three keep the defaults they had, and turning one on for everyone is a product decision, not a code change. The standards a change's plan picks from reach every
# change, with Plan before coding on or off (thread_calls.pick_standards). A settings file
# written before has no "opt_in" mark (settingsfile.new_settings marks a new one) and reads as it did, on unless turned off,
# so nobody loses one. Keep going isn't here: on until the person turns it off, so a
# new install carries Claude on without anyone typing "ok"
OPT_IN = {
    "design_checks": "design_checks",
    "pr_receipts": "pr_receipts",
    "repo_rules": "repo_rules",
}
# Hidden switches: on for everyone, with no toggle in the app. A saved value is ignored, the switch's rules show as
# Always on Workflow, and the page is told which they are (srv_connections, "hidden"). Take a key out to show its
# toggle again. git_standards, the git reminders: on for everyone (with them off, Shabash stopped tracking helper agents'
# work, so their branches showed as Not pushed under finished tasks)
HIDDEN_SWITCHES = frozenset({"git_standards"})


def is_folder_ticked(path: str | None, why: str, real: Resolve | None = None) -> bool:
    """Whether the person selected this folder, or one it's in, in Setup.

    It's in shabash.config.json → folders.allowed, as access.py keeps it.

    A hook reads nothing inside a repo that isn't: no git, no rules, no settings files. why: what the caller opens it
    for (a reason code in reads.REASONS), recorded with the folder when it's ticked. real is in_folders'.
    """
    if not path:
        return False
    if not in_folders(path, allowed_folders(), real):
        return False
    reads.record_gate(path, why)  # a ticked folder, asked about: counted in times, never as files read
    return True


def allowed_folders() -> list[object]:
    """List the folders the person selected, as the settings file keeps them.

    They're folders.allowed; none with no settings, or ones that don't read.
    """
    cfg = read_settings()
    folders = cfg.get("folders") if isinstance(cfg, dict) else None  # no config yet: nothing ticked
    allowed = folders.get("allowed") if isinstance(folders, dict) else None
    return allowed if isinstance(allowed, list) else []


def in_folders(path: str, allowed: object, real: Resolve | None = None) -> bool:
    """Whether a path is one of the selected folders, or inside one.

    allowed is a ticked list as the settings file keeps it (folders.allowed). The path and the folder it's found in are
    both asked of the disk now, since a link can move at any time. real, from a caller asking about many paths, keeps
    where each folder was: it only says which folders to try first, so it never changes the answer.
    """
    if not isinstance(allowed, list):
        return False
    at, tops = os.path.realpath(path), [os.path.expanduser(a) for a in allowed if isinstance(a, str) and a]
    if real and any(is_within(at, real(top)) and is_within(at, os.path.realpath(top)) for top in tops):
        return True
    return any(is_within(at, os.path.realpath(top)) for top in tops)


def is_within(path: str, top: str) -> bool:
    """Whether a path is a folder or inside it, even when the two are spelled differently.

    Both are real paths.

    Most Macs' disks take SHOP for shop, and an accented letter written as one character or as two (Unicode's NFC and
    NFD) as the same, so a path that differs from top in those alone is in it when the disk says both are one folder:
    only such a path is looked up (two stats), and where a disk tells them apart they are two folders.
    """
    if base.is_under(path, top):
        return True
    if path.isascii() and top.isascii() and not base.is_under(path.lower(), top.lower()):
        return False  # plain letters differ by case alone, so this says it of nearly every path without the lines below
    head = os.sep.join(path.split(os.sep)[: len(top.split(os.sep))])
    try:
        return _one_spelling(head) == _one_spelling(top) and os.path.samefile(head, top)
    except OSError:  # one isn't there
        return False


def _one_spelling(path: str) -> str:
    """path as any spelling of it that within takes for it gives."""
    if path.isascii():
        return path.lower()
    import unicodedata  # lazy: start-up, only for a name with an accent, and the hook runs before every step

    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).lower())


def as_ticked(path: str) -> str:
    """Respell a path so the selected folder it's in reads as the person selected it.

    Only when it differs in spelling alone (is_within): what's compared by name after this is then the same name.

    Any other path as it is.
    """
    for a in allowed_folders():
        top = os.path.expanduser(a).rstrip(os.sep) if isinstance(a, str) else ""
        if top and not (path + os.sep).startswith(top + os.sep) and is_within(path, top):
            return os.sep.join([top, *path.split(os.sep)[len(top.split(os.sep)) :]])
    return path


# Where an app that runs coding agents makes the git worktree for each new chat, by the app's own default: T3 Code's
# <~/.t3>/worktrees/<repo>/<branch> (pingdotgg/t3code apps/server/src/config.ts, worktreesDir). Each new chat there is
# a new folder nobody ticked, so the folder list offers the whole folder once (srv_privacy.known_folders), and the hook
# tells Claude to stay in it rather than go to the repo (list_note). The list offers it from the start once the folder or
# the app's Mac app is there, by name only (AGENTS.md rule 7). One record per app: (its name, its folder,
# its Mac app's name in Applications).
WORKTREE_HOMES = (("T3 Code", os.path.join(os.path.expanduser("~"), ".t3", "worktrees"), "T3 Code (Beta)"),)


def worktree_home(path: str) -> tuple[str, str] | None:
    """Return the app whose worktree folder a path is in or is, with that folder, or None.

    The real path and the folder are compared as names: nothing on disk is looked up, for anyone, with T3 Code or
    without it.
    """
    for app, home, _mac_app in WORKTREE_HOMES:
        if base.is_under(path, home):
            return app, home
    return None


# in the data folder, one per agent: Shabash wrote into that agent's own files (hooks.mark_agent), so what it wrote
# there is still its own to read and take out, ticked or not
AGENT_MARK = "hooks-on-{}"


def wrote_into(agent: str) -> bool:
    """Whether Shabash has written into this agent's own files, by the mark it leaves.

    The mark is AGENT_MARK.
    """
    return own.is_path_there(os.path.join(find_data_home(), AGENT_MARK.format(agent)))


def picked_agents(cfg: object = None) -> list[str]:
    """List the coding agents the person uses, as selected in Setup or Settings.

    They're shabash.config.json → "agents": only theirs is ever read (read_agents) or written into.

    No list (an older config, or one that doesn't read) is Claude Code alone, as before the step asked. cfg: the
    config already read, else it's read here.
    """
    if cfg is None:
        cfg = read_settings()
        cfg = {} if cfg is None else cfg  # no config, or one that doesn't read: as before the step asked
    a = cfg.get("agents") if isinstance(cfg, dict) else None
    return [x for x in a if isinstance(x, str)] if isinstance(a, list) else ["claude"]


def find_other_agent(cfg: object = None) -> dict[str, str] | None:
    """Return the agent the person connected themselves, or None when they gave none.

    It's shabash.config.json → "other_agent": the name they gave it and when they saved it ("at").
    """
    cfg = read_settings() if cfg is None else cfg
    got = cfg.get("other_agent") if isinstance(cfg, dict) else None
    if not isinstance(got, dict) or not isinstance(name := got.get("name"), str) or not name.strip():
        return None
    at = got.get("at")
    return {"name": name.strip(), "at": at if isinstance(at, str) else ""}


def hooks_on(agent: str) -> bool:
    """Whether Shabash's hooks, status line and helper answer this agent on this Mac.

    They do when it's ticked in Setup or Settings, whoever put the hooks there (the person's Add these, IT's managed
    settings, another agent's file).

    Off with no settings file, or one that doesn't read: nothing is allowed until Setup, or until it's fixed (rule 8),
    and only the refusals hold until then (refusals_on). Off too while the hooks step's answer is the no it starts at
    (settingsfile.new_settings), since the tick then is Setup's own and not the person's. A file older than that
    answer has none, and stays on. After Remove the answer is no with a "hooked" list kept, and an agent still ticked
    is still answered where something still runs the hooks: IT's managed settings, as Settings says
    (hooks.read_hooks_status), a chat that was open, or the plugin.
    """
    cfg = read_settings()
    if cfg is None or agent not in picked_agents(cfg):
        return False
    said = cfg.get("consent")
    return not (isinstance(said, dict) and said.get("hooks") is False) or isinstance(cfg.get("hooked"), list)


def refusals_on(agent: str) -> bool:
    """Whether Shabash refuses this agent's steps, which holds even while the settings file is broken.

    The steps are before_tool's. It does wherever its hooks are on, and while the settings file is there and can't be
    used, so a stray comma never lifts a block the person added (repo-choices.json, a file of its own).

    Who they use can't be read then, and it's Claude Code alone (picked_agents).
    """
    return hooks_on(agent) or (settings_broken() and agent in picked_agents())


def history_yes(agent: str) -> bool:
    """Whether the person said yes to this agent's history and hasn't taken it back.

    It's consent.history and read_agents, as Settings → Access shows it (srv_setup.agents_read).
    """
    return agent in history_read(read_settings())


def history_read(cfg: object) -> list[str]:
    """List the agents whose history may be read under these settings.

    None without the yes itself (consent.history), as with no settings, ones that don't read, or ones from before
    Setup asked.

    The one answer Settings → Access shows (srv_setup.agents_read) and every read goes by (history_yes).
    """
    said = cfg.get("consent") if isinstance(cfg, dict) else None
    return read_agents(cfg) if isinstance(said, dict) and said.get("history") is True else []


def read_agents(cfg: object = None) -> list[str]:
    """List the selected agents whose history the person said yes to.

    They're in shabash.config.json → "reading": one ticked while history was off stays ticked, with its hooks, and
    isn't read until its own yes.

    No list, in settings saved before it was kept: every one ticked, which is what that yes covered then.
    """
    cfg = read_settings() if cfg is None else cfg
    said = cfg.get("reading") if isinstance(cfg, dict) else None
    return [a for a in picked_agents(cfg) if not isinstance(said, list) or a in said]


def claude_on() -> bool:
    """Whether Claude Code's history may be read.

    Only then is anything in its projects folder or history.jsonl opened (AGENTS.md rule 1).
    """
    return history_yes("claude")


def chat_why(agent: str) -> str | None:
    """Return the reason a session's file may be read for, or None where it may not be read.

    The file is the one the agent's hooks named, and the reason is one of reads.REASONS: Claude Code's with the yes to
    its hooks (that chat alone: its agents' files, and every other chat's, need its history), any other agent's with
    its history.
    """
    if agent == "claude":
        return "chat-tracking" if hooks_on(agent) else None
    return f"{agent}-history" if history_yes(agent) else None


def claude_dir(data: str | None = None, real: bool = False) -> str:
    """Return Claude Code's folder: the one the person chose in Setup, else the usual one.

    The usual one is ~/.claude; the chosen one (shabash.config.json → "claude_dir") counts while it's there, as the
    hooks and the PR receipt find it. data: the data folder whose config says (find_data_home() now, else the one
    given: common's, as it was at its start); real: the chosen folder with its links followed, as the engine keeps it
    (common.claude_dir).
    """
    cfg = read_settings(data)
    d = cfg.get("claude_dir") if isinstance(cfg, dict) else None  # no config, or no folder chosen: ~/.claude
    chosen = os.path.expanduser(d) if isinstance(d, str) and d else None
    # the folder chosen, looked for by name before Claude Code's history is read from it
    if chosen and reads.at(chosen, "claude-history").isdir():
        return os.path.realpath(chosen) if real else chosen
    return os.path.expanduser("~/.claude")


def claude_json(data: str | None = None) -> str:
    """Return the path of Claude Code's other settings file.

    It's ~/.claude.json next to ~/.claude, or inside a folder you chose.
    """
    d = claude_dir(data, real=True)
    return (
        os.path.expanduser("~/.claude.json")
        if d == os.path.expanduser("~/.claude")
        else os.path.join(d, ".claude.json")
    )


MOST_LINKS = 40  # more links than macOS follows in one path (32): nothing opens past them
DATA_VOLUME = "/System/Volumes/Data"  # where macOS keeps /Users and the rest, which open by this path too


def _plain(path: str) -> str:
    """Return a path in the one form that every spelling of it on this Mac's disk shares.

    It's to compare: the Mac's disk opens one file by any case or accent form of its name, and through DATA_VOLUME.
    """
    import unicodedata  # lazy: start-up

    if path.startswith(DATA_VOLUME + os.sep):
        path = path[len(DATA_VOLUME) :]
    return unicodedata.normalize("NFC", path).casefold()


def _steps(path: str) -> Generator[str, None, str]:
    """Give each folder on the way to what a path opens, then that itself, with every link followed.

    It returns where it ends (after a .., not the last one it went by).

    One at a time, so the caller stops before anything past a step is looked at, which os.path.realpath would do.
    """
    # the folder this process is in, only where path starts from it: it may be gone, and a full path still opens
    full = path if os.path.isabs(path) else os.path.join(os.getcwd(), path)
    at, rest, links = os.sep, full.split(os.sep)[::-1], 0
    while rest:
        name = rest.pop()
        if name in ("", "."):
            continue
        if name == "..":
            at = os.path.dirname(at)
            continue
        at = os.path.join(at, name)
        yield at
        try:
            to = os.readlink(at)
        except OSError:
            continue  # not a link, or not there
        links += 1
        if links > MOST_LINKS:
            break
        at = os.sep if os.path.isabs(to) else os.path.dirname(at)
        rest += to.split(os.sep)[::-1]
    return at


def _end(path: str) -> str:
    """Where path really is: _steps, to its end."""
    steps = _steps(path)
    while True:
        try:
            next(steps)
        except StopIteration as e:
            return str(e.value)


class Theirs:
    """The person's own Claude Code setup, which Shabash may not read while its history is off.

    That's Claude Code's folder, ~/.claude.json and the managed settings, found once for what one walk or listing
    asks.

    Made where the walk starts and let go with it: the history switch, or one of their links, may have changed by the
    next.
    """

    __slots__ = ("places",)

    def __init__(self) -> None:
        own = () if history_yes("claude") else (claude_dir(), claude_json(), base.CLAUDE_MANAGED_SETTINGS)
        self.places = {_plain(_end(p)) for p in own}

    def at(self, path: str) -> str | None:
        """Return where a path first enters the person's own setup, wherever its links lead, or None.

        It's as reached.

        Nothing in it is looked at to tell.
        """
        return next((at for at in _steps(path) if _plain(at) in self.places), None) if self.places else None

    def among(self, folder: str, names: Iterable[str]) -> set[str]:
        """Pick the names in a folder that are part of the person's own setup.

        Folder itself isn't (at), so only each name is new: whether it's one of their places, or a link, which is
        followed.
        """
        if not self.places:
            return set()
        real = _end(folder)
        here = {os.path.basename(p) for p in self.places if os.path.dirname(p) == _plain(real)}
        return {n for n in names if (here and _plain(n) in here) or self._leads(os.path.join(real, n))}

    def _leads(self, path: str) -> bool:
        try:
            os.readlink(path)
        except OSError:
            return False  # not a link: what's in a folder that isn't theirs
        return self.at(path) is not None


def held_at(path: str) -> str | None:
    """Return where a path first enters the person's own Claude Code setup while its history is off.

    It's as reached, or None (Theirs).
    """
    return Theirs().at(path)


def is_path_held(path: str) -> bool:
    """Whether a path opens something of the person's own that Shabash may not read now.

    held_at finds it.

    It reads as not there; where that would loosen a check, as there and not readable.
    """
    return held_at(path) is not None


class Held(base.ValueProblem):
    """A problem raised when something can't go on without a file that can't be read.

    Its words say which file and what to do.
    """


def tell_turn_on_history(to: str, name: str) -> Held:
    """Tell the person to turn on Claude Code history, since what they asked for needs a file of theirs.

    to is what they asked for (a verb and its object), and name is the path in the repo that's really the person's
    own.
    """
    return Held(
        f"To {to}, turn on Claude Code history in Settings → Access: {name} is part of your own Claude Code setup."
    )


HELD, SHUT, DAMAGED = "held", "shut", "damaged"  # why a file that's there can't be read (repo_json)


def repo_json(path: str, why: str) -> tuple[dict[str, object] | None, str]:
    """Read the JSON object in a repo's file, saying why when it's there and can't be read.

    It's the object and "", or None and why: HELD, the person's own with its history off; SHUT, one that doesn't open
    (its permissions, or a folder in its place); or DAMAGED, one that doesn't parse or isn't an object.

    No file is None and "". The one answer for what a team's file would make stricter (gates.repo_rules,
    repo_rules.read_levels), so that one that can't be read is never taken for one that isn't there. Recorded with why
    (reads.at).
    """
    if is_path_held(path):
        return None, HELD
    place = reads.at(path, why)
    if not place.exists():
        place.looked()
        return None, ""
    try:
        with place.open_text() as fh:
            got = json.load(fh)
    except OSError:
        return None, SHUT
    except (ValueError, RecursionError):  # not JSON, or nested deeper than json reads
        return None, DAMAGED
    return (got, "") if isinstance(got, dict) else (None, DAMAGED)


WRONG = {  # what's wrong with one the person or their agent can fix
    SHUT: "it can't be opened, so check its permissions, and that it's a file and not a folder",
    DAMAGED: "it's damaged, often by a stray comma",
}


def say_until_readable(unread: str, name: str) -> str:
    """Tell an agent when a file that can't be read will be readable, and what's wrong with it.

    It's what goes after "can't be read". unread: repo_json's why.
    """
    if unread == HELD:
        return (
            "until the person turns on Claude Code history in Settings → Access: "
            f"{name} is part of their own Claude Code setup"
        )
    return f"until {name} is fixed: {WRONG.get(unread, WRONG[DAMAGED])}"


def tell_how_to_fix(to: str, unread: str, name: str) -> Held:
    """Tell the person what to do about a file that can't be read, and what's wrong with it.

    It's for where to (a verb and its object) needs name, the file (unread: repo_json's why). say_until_readable is
    the same for an agent.
    """
    if unread == HELD:
        return tell_turn_on_history(to, name)
    return Held(f"To {to}, fix {name} first: {WRONG.get(unread, WRONG[DAMAGED])}.")


def own_transcript(t: object) -> str | None:
    """Return a session's transcript path from a hook's event, or None when it's outside Claude Code's own.

    Claude Code keeps them under its projects folder: Shabash reads Claude Code's history and nothing else (AGENTS.md
    rule 1).
    """
    top = os.path.realpath(os.path.join(claude_dir(), "projects")) + os.sep
    return t if isinstance(t, str) and t.endswith(".jsonl") and os.path.realpath(t).startswith(top) else None
