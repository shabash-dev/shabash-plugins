"""The person's own switches, private mode, and what the hooks read of Shabash's settings: the readers of
shabash.config.json (settings, chosen, person_on, ticked, picked_agents, claude_dir) and the programs Setup
saved. Shabash keeps no testing switches while nobody uses it (Robin, 14 Nov: "Nobody is using the product. You can
keep all the feature flags on."): every feature is on, and a feature that changes what Claude does is off until the
person turns it on in Settings (OPT_IN).

Hooks read the file (no network in a hook), so this module imports nothing of Shabash's but reads.py (standard library,
the record of what a ticked folder was opened for): the hooks carry a copy of both (plugin/hooks), and so does the PR
receipt (plugin/scripts), for the data folder and Claude Code's.
"""

from __future__ import annotations

import base, json, os, own, reads

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    import subprocess
    from typing import IO, Callable, TypedDict

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from kinds import PrivateBy

    class _Saved(TypedDict, total=False):
        sig: tuple[str, int, int, int]  # the settings file's path, mtime, size and inode when it was read
        tools: dict[str, str]  # {program: the path Setup saved}, each a name in TOOLS


POLICY = ["/Library/Application Support/Shabash/policy.json"]  # then ~/.shabash/policy.json, as policy.py reads it

# the compiled app (and its hooks) never takes a SHABASH_* setting from the environment (rule 2); tests and a checkout do
COMPILED = "__compiled__" in globals()


def home() -> str:
    return base.data_home(COMPILED)  # reads keeps its record there; this module's own COMPILED, as common's


def policy_files(data: str) -> list[str]:
    """A company's policy.json files, in the order they're read (the first that exists wins): the one IT pushes, then
    the one in the data folder (data). The transcript copy reads them here; policy.py
    (the engine's reader) keeps its own PATHS in the same order."""
    return POLICY + [os.path.join(data, "policy.json")]


# file -> (its version: time, size, inode; what it said: its JSON, or the ValueError it raised)
_KEPT: dict[str, tuple[tuple[int, int, int], object]] = {}


def _json_kept(
    path: str,
    stat: Callable[[], os.stat_result],
    opener: Callable[[], IO[str]],
    parse: Callable[[IO[str]], object] = json.load,
) -> object:
    """The JSON in this file as it is now, parsed again only when its time, size or inode changed (26 Oct: a rebuild of
    All work asks for the switches about 3,000 times, and reading the switch and policy files each time took 1.1 s of
    it). stat and opener: the file's stat() and open(), through own or the reads.at it's looked at by. OSError when it
    can't be read and ValueError when it isn't JSON, as json.load raises them. parse: what the file says, json.load
    unless the file isn't JSON."""
    s = stat()
    version = (s.st_mtime_ns, s.st_size, s.st_ino)
    hit = _KEPT.get(path)
    if hit and hit[0] == version:
        if isinstance(hit[1], ValueError):
            raise hit[1]
        return hit[1]
    try:
        with opener() as fh:
            got: object = parse(fh)
    except ValueError as e:
        _KEPT[path] = (version, e)  # the same file again is the same broken file
        raise
    _KEPT[path] = (version, got)
    return got


def _own_json(path: str) -> object:
    """_json_kept for a file in the data folder."""
    return _json_kept(path, lambda: own.stat(path), lambda: own.open_text(path))


own_json = _own_json  # for other modules' files in the data folder: the same object back until the file changes


# Private mode (Robin, 14 Nov; 26 Nov: "yes" to always on with your own key): while your own Anthropic key is where
# Shabash's AI goes (own_key_on), Shabash's server gets only the sign-in, your plan, the update check, Claude's
# instructions, your cloud sessions' sealed lists and, on your press, the request that deletes your account
# (account.PRIVATE_ALLOWS refuses the rest). No switch turns it on
# or off: it follows the key. IT turns it on with or without a key in the policy file only an admin can change
# (POLICY[0], with "private": true), and IT's also turns cloud sessions off. The data folder's policy.json never
# turns it on: anyone on the Mac can write that one
OWN_KEY_FILE = "own-key"  # in the data folder: where your Anthropic key's AI goes (ownkey.ROUTE)
# in the data folder: Team's last read of teammates' branches (srv_work.team_read), which the helper's teammates reads
TEAM_OVERLAP_FILE = "team-overlap.json"


def private_by() -> PrivateBy | None:
    """Who private mode is on by: "company" (IT's policy file says "private": true, or doesn't read, which is read as
    the strictest, as policy.py does), "you" (Keep my work on this Mac: own_key_on), or None."""
    p = reads.at(POLICY[0], "policy")
    if p.exists():
        try:
            d = _json_kept(POLICY[0], p.stat, p.open_text)
        except (OSError, ValueError):
            return "company"  # a policy that doesn't read: the strictest (docstring)
        if not isinstance(d, dict) or d.get("private") is True:
            return "company"
    return "you" if own_key_on() else None


def own_key_on() -> bool:
    """Keep my work on this Mac is on: ownkey's route file (ownkey.ROUTE) is there, saying "key" while your key is in
    use and anything else once it's removed and Shabash's AI isn't switched on (ownkey.route), or the settings file's
    older flag says so. A route file that's there and can't be read counts as on.
    Read without the Keychain."""
    path = os.path.join(home(), OWN_KEY_FILE)
    try:
        own.stat(path)
        return True
    except FileNotFoundError:
        cfg = settings()
        ai = cfg.get("ai") if cfg else None
        return isinstance(ai, dict) and ai.get("own_key") is True
    except OSError:
        return True  # there, and unreadable: on (docstring)


def own_key_used() -> bool:
    """Your own Anthropic key is in use: ownkey's route file (ownkey.ROUTE) says "key". Read without the Keychain."""
    path = os.path.join(home(), OWN_KEY_FILE)
    try:
        return _json_kept(path, lambda: own.stat(path), lambda: own.open_text(path), lambda fh: fh.read().strip()) == (
            "key"
        )
    except OSError:
        return False  # no file: no key in use (ownkey.route)


def private() -> bool:
    """Private mode is on (private_by): IT's policy file asks for it, or your own Anthropic key is where Shabash's AI
    goes. Shabash's server then gets only what account.PRIVATE_ALLOWS lets through."""
    return private_by() is not None


def app_gone() -> bool:
    """Whether the app that installed the compiled hooks has been deleted or moved to the Trash: then every hook does
    nothing, so a person who throws Shabash away isn't left with it running. ~/.shabash/bin/app-path is written by the
    app (hooks._copy_bin); with no such file (a checkout, the tests) the app counts as present."""
    try:
        with own.open_text(os.path.join(home(), "bin", "app-path")) as fh:
            app = fh.read().strip()
    except OSError:
        return False  # no app-path file (a checkout, the tests): the app counts as present
    return bool(app) and (not own.isdir(app) or "/.Trash/" in app + "/")  # Shabash's own app


def settings(data: str | None = None) -> dict[str, object] | None:
    """The person's settings (shabash.config.json in data, else home()) as parsed, or None when the file is missing,
    doesn't parse or isn't an object: each reader says what no settings means for its answer."""
    try:
        d = _own_json(os.path.join(data or home(), "shabash.config.json"))  # parsed again only when it changed
    except (OSError, ValueError):  # no settings yet, or ones that don't read: the caller's own answer
        return None
    return d if isinstance(d, dict) else None


def chosen(name: str, cfg: object) -> bool:
    """The person's own choice for a feature in Settings, saved under its name in shabash.config.json (cfg as settings()
    read it): for an OPT_IN feature, on once they turned it on (or, in a settings file from before the opt_in mark,
    unless they turned it off); for an OFF_UNTIL_ON one, only once they turned it on; for the rest, on unless they
    turned it off. No settings yet: an opt-in or OFF_UNTIL_ON feature isn't chosen, the rest are on."""
    if name in OFF_UNTIL_ON:
        return isinstance(cfg, dict) and cfg.get(name) is True
    if not isinstance(cfg, dict):
        return name not in OPT_IN
    key = OPT_IN.get(name, name)
    if name in OPT_IN and cfg.get("opt_in"):
        return cfg.get(key) is True
    return cfg.get(key) is not False


def person_on(name: str, data: str | None = None) -> bool:
    """The person's own choice in Settings for this feature (chosen). data: the data folder, else home()."""
    return chosen(name, settings(data))


def github_yes(data: str | None = None) -> bool:
    """Whether the person said yes to GitHub in Setup and hasn't taken it back in Settings (shabash.config.json →
    consent.github is true), as common.github_on reads it in the engine. data: the data folder, else home()."""
    cfg = settings(data)
    c = cfg.get("consent") if isinstance(cfg, dict) else None  # no config, or one that doesn't read: no yes
    return isinstance(c, dict) and c.get("github") is True


# The features that change what Claude does, so a person turns each on in Settings (D88, Robin, 26 Oct, the design review's
# R4: off until chosen, as standard apps run), each with the settings key its choice is saved under. A settings file
# written before has no "opt_in" mark (common.new_settings marks a new one) and reads as it did, on unless turned off,
# so nobody loses one the day this ships. Keep going isn't here (Robin, 19 Nov): on until the person turns it off, so a
# new install carries Claude on without anyone typing "ok"
OPT_IN = {
    "design_checks": "design_checks",
    "pr_receipts": "pr_receipts",
    "merge_waits": "merge_waits",
    "repo_rules": "repo_rules",
}
# The switches off in every settings file, old or new, until the person turns them on: the git rules' reminders
# (git_standards), turned on on Workflow like each block (Robin, 3 Dec), so nothing saved before carries over and
# someone who had Watch only stays off
OFF_UNTIL_ON = frozenset({"git_standards"})


def ticked(path: str | None, why: str) -> bool:
    """Whether the person ticked this folder, or one it's in, in Setup (shabash.config.json → folders.allowed, as
    access.py keeps it). A hook reads nothing inside a repo that isn't: no git, no rules, no settings files. why: what
    the caller opens it for (a reason code in reads.REASONS), recorded with the folder when it's ticked."""
    if not path:
        return False
    cfg = settings()
    folders = (cfg.get("folders") or {}) if isinstance(cfg, dict) else {}  # no config yet: nothing ticked
    allowed = (folders.get("allowed") or []) if isinstance(folders, dict) else []
    if not isinstance(allowed, list):
        return False
    real = os.path.realpath(path)
    for a in allowed:
        if not isinstance(a, str) or not a:
            continue
        r = os.path.realpath(os.path.expanduser(a))
        if real == r or real.startswith(r.rstrip(os.sep) + os.sep):
            reads.gate(path, why)  # a ticked folder, asked about: counted in times, never as files read
            return True
    return False


# Where an app that runs coding agents makes the git worktree for each new chat, by the app's own default: T3 Code's
# <~/.t3>/worktrees/<repo>/<branch> (pingdotgg/t3code apps/server/src/config.ts, worktreesDir). Each new chat there is
# a new folder nobody ticked, so the folder list offers the whole folder once (srv_privacy.known_folders), and the hook
# tells Claude to stay in it rather than go to the repo (list_note). The list offers it from the start once the folder or
# the app's Mac app is there, by name only (CLAUDE.md rule 8; Robin, 22 Nov). One record per app: (its name, its folder,
# its Mac app's name in Applications).
WORKTREE_HOMES = (("T3 Code", os.path.join(os.path.expanduser("~"), ".t3", "worktrees"), "T3 Code (Beta)"),)


def worktree_home(path: str) -> tuple[str, str] | None:
    """The app and its worktree folder this real path is in or is, compared as names: nothing on disk is looked up,
    for anyone, with T3 Code or without it. None for any other path."""
    for app, home, _mac_app in WORKTREE_HOMES:
        if path == home or path.startswith(home.rstrip(os.sep) + os.sep):
            return app, home
    return None


# in the data folder, one per agent: Shabash wrote into that agent's own files (hooks.mark_agent), so what it wrote
# there is still its own to read and take out, ticked or not
AGENT_MARK = "hooks-on-{}"


def wrote_into(agent: str) -> bool:
    """Shabash's mark says it wrote into this agent's own files (AGENT_MARK)."""
    return own.exists(os.path.join(home(), AGENT_MARK.format(agent)))


def picked_agents(cfg: object = None) -> list[str]:
    """The coding agents ticked on Setup's history step (shabash.config.json → "agents"): only their history is read.
    No list (an older config, or one that doesn't read) is Claude Code alone, as before the step asked. cfg: the
    config already read, else it's read here."""
    if cfg is None:
        cfg = settings()
        cfg = {} if cfg is None else cfg  # no config, or one that doesn't read: as before the step asked
    a = cfg.get("agents") if isinstance(cfg, dict) else None
    return [x for x in a if isinstance(x, str)] if isinstance(a, list) else ["claude"]


def claude_on() -> bool:
    """Claude Code is ticked on Setup's history step: only then is anything in its projects folder or history.jsonl
    opened (CLAUDE.md rule 1)."""
    return "claude" in picked_agents()


def claude_dir(data: str | None = None, real: bool = False) -> str:
    """Claude Code's folder: ~/.claude, or the one chosen in Shabash's Setup (shabash.config.json → "claude_dir")
    while it's there, as the hooks and the PR receipt find it. data: the data folder whose config says (home() now,
    else the one given: common's, as it was at its start); real: the chosen folder with its links followed, as the
    engine keeps it (common.claude_dir)."""
    cfg = settings(data)
    d = cfg.get("claude_dir") if isinstance(cfg, dict) else None  # no config, or no folder chosen: ~/.claude
    chosen = os.path.expanduser(d) if isinstance(d, str) and d else None
    # the folder chosen, there by name: part of reading Claude Code's history from it, no line of its own
    if chosen and reads.at(chosen, "claude-history").isdir():
        return os.path.realpath(chosen) if real else chosen
    return os.path.expanduser("~/.claude")


def own_transcript(t: object) -> str | None:
    """A chat's transcript path from a hook's event, only where Claude Code keeps it (under its projects folder), else
    None: Shabash reads Claude Code's history and nothing else (CLAUDE.md rule 1)."""
    top = os.path.realpath(os.path.join(claude_dir(), "projects")) + os.sep
    return t if isinstance(t, str) and t.endswith(".jsonl") and os.path.realpath(t).startswith(top) else None


# ---- the programs Shabash runs, at the path Setup saved (CLAUDE.md rule 8) -------------------------------------------
# Here, not in the engine's srv_programs alone, because the hooks and the PR receipt run git and gh too and carry a copy
# of this module: Setup's paths reach them through the settings file they already read, and nothing else.

TOOLS = (
    "claude",
    "gh",
    "git",
    "codex",
    "cursor-agent",
    "grok",
    "copilot",
    "goose",
    "opencode",
)  # the programs Shabash runs, each at the path Setup saved (codex, cursor-agent, grok, copilot, goose, opencode: only for that agent's work)
HOMEBREW_DIRS = ["/opt/homebrew/bin", "/usr/local/bin"]  # Homebrew's, on Apple chips and on Intel
SYSTEM_DIRS = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]  # Apple's own programs, git from its command line tools


def tool_ok(name: str, path: object) -> TypeGuard[str]:
    """A saved path is the tool itself: an absolute path to a program with the tool's name."""
    return (
        isinstance(path, str)
        and os.path.isabs(path)
        and os.path.basename(path) == name
        and reads.isfile(path, "setup")
        and os.access(path, os.X_OK)
    )


# the step when gh isn't saved (rule 9): said by the receipt, the pilot check, the pilot report and a claim, each after
# what it couldn't do (outside the app with "In Shabash:" first). No full stop: the pilot check goes on ", then push..."
GH_UNSAVED_STEP = (
    "Open Settings → Advanced → Programs and press Find them, or run `which gh` in Terminal and paste what it "
    "prints there. If it prints nothing, install gh first: brew install gh, then gh auth login"
)

# claude not found where Shabash looks (rule 9): said by Bring main's fix and Resume in Terminal. No full stop
CLAUDE_UNSAVED = "Shabash doesn't know where `claude` is: Settings → Find them"

APPLE_GIT = "/usr/bin/git"  # Apple's: a stand-in that opens the command line tools' installer until they're there

# where Apple's developer tools put git: the command line tools, the Xcode xcode-select points at, Xcode itself
APPLE_TOOLS_GIT = (
    "/Library/Developer/CommandLineTools/usr/bin/git",
    "@xcode_select_link/usr/bin/git",
    "/Applications/Xcode.app/Contents/Developer/usr/bin/git",
)


def apple_tools() -> bool:
    """Apple's command line tools (or Xcode) are installed, so /usr/bin/git is a real git: their git is there. The one
    check for it (the engine's notices use it too). Looked at by path only: running /usr/bin/git without them, or
    xcode-select, would open Apple's installer."""
    link = os.path.realpath("/var/db/xcode_select_link")
    return any(reads.isfile(p.replace("@xcode_select_link", link), "setup") for p in APPLE_TOOLS_GIT)


def runs_here(name: str, path: object) -> TypeGuard[str]:
    """A path Shabash may start this tool at: the tool itself (tool_ok), and never Apple's /usr/bin/git before its
    tools are installed, saved or not (Find them on a Mac without them would have saved that stand-in)."""
    return tool_ok(name, path) and (path != APPLE_GIT or apple_tools())


def pick_program(name: str, saved: dict[str, str]) -> str | None:
    """The one path Shabash runs this tool at: the one Setup saved (saved: name -> path, checked here
    with runs_here), else Apple's own (/usr/bin/git, only once its command line tools are installed), else None. Never a
    name looked up on PATH."""
    p = saved.get(name)
    if p and runs_here(name, p):
        return p
    return next((q for q in (os.path.join(d, name) for d in SYSTEM_DIRS) if runs_here(name, q)), None)


_SAVED: _Saved = {}  # the settings file's signature and the tools it names: one entry, read again when it changes


def saved_paths() -> dict[str, str]:
    """The paths the settings file names for Shabash's programs (shabash.config.json → "tools"), as it says now, none
    checked yet: read again only when the file changes."""
    p = os.path.join(home(), "shabash.config.json")
    try:
        st = own.stat(p)
    except OSError:
        return {}  # no settings file yet: nothing saved
    sig = (p, st.st_mtime_ns, st.st_size, st.st_ino)
    if _SAVED.get("sig") != sig:
        t = (own.read_dict(p) or {}).get("tools")  # a settings file that doesn't read saved nothing
        _SAVED["sig"] = sig
        _SAVED["tools"] = {
            n: v for n, v in (t.items() if isinstance(t, dict) else []) if n in TOOLS and isinstance(v, str)
        }
    return _SAVED["tools"]


def saved_programs() -> dict[str, str]:
    """The paths Setup saved for claude, gh, git and codex (shabash.config.json → "tools"), as the settings file says
    now: only a program by that name that's still there counts."""
    return {n: v for n, v in saved_paths().items() if tool_ok(n, v)}


def find_program(name: str) -> str | None:
    """The path Shabash runs this tool at, as the settings file says now (pick_program), or None when there's none.
    Only this tool's saved path is looked at: every program Shabash runs asks here first, and a run of git that also
    checked gh, claude, codex and cursor-agent made five looks a run (27 Nov: gh looked for 293,568 times in a
    morning it ran 890 times)."""
    p = saved_paths().get(name)
    return pick_program(name, {name: p} if p else {})  # pick_program checks it's still that program (runs_here)


def program(name: str) -> str:
    """The path to run git or gh (or claude, codex) at, first in a command list: the one Setup saved, else Apple's own.
    Raises FileNotFoundError when there's neither, as starting a program that isn't there does, so a caller reads a
    missing program as "couldn't start" the same way it always has."""
    p = find_program(name)
    if p is None:
        import errno

        raise FileNotFoundError(
            errno.ENOENT, f"{name} isn't saved in Setup (Find them) and isn't in {SYSTEM_DIRS[0]}", name
        )
    return p


def ask_git(
    root: str, *args: str, why: str | None, timeout: float, stdin: str | None = None, git: str | None = None
) -> subprocess.CompletedProcess[str] | None:
    """`git -C root args`, its output captured as text, recorded first (reads.run_process): the finished process, its
    exit code the caller's to read, or None when git couldn't start or ran past timeout. git: the program to run, else
    the one Setup saved (program, whose "not saved" error reads as couldn't start); stdin: text handed to git."""
    import subprocess

    try:
        argv = [git if git is not None else program("git"), "-C", root, *args]
        return reads.run_process(argv, why, capture_output=True, text=True, timeout=timeout, input=stdin)
    except (OSError, subprocess.TimeoutExpired):
        return None
