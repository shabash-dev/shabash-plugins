"""Read which git steps Claude Code's own settings and sandbox let the agent take in a repo.

What Claude Code would let Claude run is read from the settings files Claude Code reads (managed, the repo's
.claude/settings.local.json and settings.json, ~/.claude/settings.json): a step its deny rules match, or one dontAsk
mode wouldn't allow, is impossible. Shabash never writes a permission rule for any of this.

Hooks ask on every prompt, so answers are kept per repo in ~/.shabash/git-allowed.json: the permissions until a
settings file changes (_sig), the sandbox's until one does or for levers.PUSH_SANDBOX_KEPT_DAYS at most. taskbranch
keeps a checkout's state in the same file (load_answers, save_answers). Each settings file, folder and git run is
recorded with why (reads.py), as "git-guidance".
"""

from __future__ import annotations

import fnmatch, json, os, re, subprocess, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import base, flags, levers, own, programpaths, programruns, reads
from base import find_value_at, ensure_list
from base import log_failure  # a failure a step carries on past, in errors.log

if TYPE_CHECKING:
    from typing import Mapping, TypedDict

    from kinds import GitLevel

    class SandboxPush(TypedDict):
        """Which git commands that reach GitHub the agent's sandbox stops, and whether there's a way past it.

        It's sandbox_push's answer: which of REMOTE_CMDS the sandbox stops, in their order, and whether a command
        may be run outside it (allowUnsandboxedCommands isn't false).
        """

        stopped: list[str]
        way_out: bool


# a command for each step, checked against the rules the way Claude Code would check Claude's
PROBES = {
    "commit": ["git commit -m wip"],
    "push": ["git push -u origin HEAD"],
    "pr": ["gh pr create --fill"],
    # merging the task's own PR, on a repo no one else commits to (work_only)
    "merge": ["gh pr merge --merge"],
    # bringing the default branch's new commits into a task's branch (keep_current)
    "pull": ["git fetch origin", "git merge origin/main"],
}
MANAGED = "/Library/Application Support/ClaudeCode/managed-settings.json"


def find_data_home() -> str:
    return base.data_home("__compiled__" in globals())


def _config() -> dict[str, object]:
    """Return the person's Shabash settings, or an empty record when there are none yet.

    They're as parsed (flags.read_settings: read again only when the file changed; every row of the list asks).

    Never changed by a caller: it's the kept object.
    """

    d = flags.read_settings(find_data_home())
    return d if isinstance(d, dict) else {}


def _claude_dir(cfg: Mapping[str, object]) -> str:
    """Return Claude Code's folder: the one chosen in Setup, else the usual one in the person's home.

    The chosen one is shabash.config.json's claude_dir, where that's a folder, and the usual one ~/.claude, as
    common.claude_dir finds it.
    """
    d = cfg.get("claude_dir")
    return (
        os.path.realpath(os.path.expanduser(d))
        if isinstance(d, str) and d and reads.is_folder(os.path.expanduser(d), "git-guidance")
        else os.path.expanduser("~/.claude")
    )


def _files(root: str | None) -> list[str]:
    """List the settings files Claude Code reads for a repo, the ones that win last.

    They're most specific last (managed is IT's and wins over all). The list is empty before Setup's Add these
    (consent "hooks"), and while Claude Code isn't ticked (flags.picked_agents): its settings aren't opened
    then, and say nothing of what another agent may do.
    """

    cfg = _config()
    c = cfg.get("consent")
    if not (isinstance(c, dict) and c.get("hooks") is True and "claude" in flags.picked_agents(cfg)):
        return []
    out = [os.path.join(_claude_dir(cfg), "settings.json")]
    if root and flags.is_folder_ticked(root, "git-guidance"):
        out += [os.path.join(root, ".claude", "settings.json"), os.path.join(root, ".claude", "settings.local.json")]
    d = reads.at(MANAGED[:-5] + ".d", "git-guidance")
    try:
        names = d.listdir()
        d.listed()  # listed here; each file it holds is recorded as it's read (_read)
        out += sorted(os.path.join(d.path, f) for f in names if f.endswith(".json"))
    except OSError:
        d.looked()  # no managed-settings.d: nothing more to read
    return out + [MANAGED]


def _read(p: str) -> dict[str, object]:
    # a settings file missing or broken: no rules from it, as in Claude Code
    return reads.at(p, "git-guidance").read_dict() or {}


def _matches(rule: str, cmd: str) -> bool:
    """Whether one of Claude Code's permission rules covers a command.

    The rule is Bash, Bash(*), Bash(git push:*), Bash(git push *) or Bash(git push).

    A rule naming a command exactly counts for that command with any arguments: read the way a person who wrote "deny
    git push" meant it.
    """
    m = re.fullmatch(r"\s*Bash\s*(?:\((.*)\))?\s*", rule, re.S)
    if not m:
        return False
    pat = (m.group(1) or "*").strip()
    if pat.endswith(":*"):
        pat = pat[:-2].rstrip() + " *"
    if pat in ("*", ""):
        return True
    if "*" in pat:
        return fnmatch.fnmatchcase(cmd, pat) or fnmatch.fnmatchcase(cmd, pat.rstrip(" *"))
    return cmd == pat or cmd.startswith(pat + " ")


def _perms_now(root: str | None) -> dict[str, bool]:
    allow: list[str]
    deny: list[str]
    allow, deny, mode = [], [], None
    for p in _files(root):
        perms = _read(p).get("permissions")
        if not isinstance(perms, dict):
            continue
        for key, lst in (("allow", allow), ("deny", deny)):
            lst += [str(x) for x in ensure_list(perms.get(key))]
        said = perms.get("defaultMode")
        if isinstance(said, str):
            mode = said  # the most specific file's

    def may(step: str) -> bool:
        cmds = PROBES[step]
        if any(_matches(r, c) for r in deny for c in cmds):
            return False
        # dontAsk: whatever isn't allowed is refused without asking
        if mode == "dontAsk" and not all(any(_matches(r, c) for r in allow) for c in cmds):
            return False
        return True

    return {k: may(k) for k in PROBES}


def _sig(root: str | None) -> list[list[str | int]]:
    """Return a stamp of the settings files for a repo, which changes whenever one of them does.

    It's each settings file Claude Code reads for this repo, with its time, size and inode: what a repo's answer
    is kept by, so a file changed, added or removed is a new answer at once, and nothing is asked again because
    time passed.

    Lists, so the key reads back from git-allowed.json as it was written.
    """
    return _stamps(_files(root))


def _stamps(paths: list[str]) -> list[list[str | int]]:
    """List each file with its time, size and inode, so a later change to any of them shows.

    A file that isn't there is [p, 0, 0, 0] (_sig).
    """
    out: list[list[str | int]] = []
    for p in paths:
        try:
            s = reads.read_stat(p, "git-guidance")  # its stamp only, to know when to read it again
            out.append([p, s.st_mtime_ns, s.st_size, s.st_ino])
        except OSError:
            out.append([p, 0, 0, 0])  # a file that isn't there, so its appearing changes the key
    return out


def _cache_file() -> str:
    return os.path.join(find_data_home(), "git-allowed.json")


def load_answers() -> dict[str, object]:
    """Return the kept answers about git in each repo, or an empty record when there are none.

    They're git-allowed.json's in the data folder, a copy the caller may change, parsed again only when the file
    changed (flags.own_json: every row of the list asks).
    """

    try:
        d = flags.own_json(_cache_file())
    except (OSError, ValueError):  # no cache yet, or a broken one: asked afresh
        return {}
    return dict(d) if isinstance(d, dict) else {}


def _kept_at(v: object) -> float:
    """Return when a kept answer was asked, or 0 for one that doesn't say.

    It's the answer's "at", for keeping the newest.
    """
    t = find_value_at(v, "at")
    return t if isinstance(t, (int, float)) else 0


def save_answers(d: dict[str, object]) -> None:
    try:
        if len(d) > 200:
            # not a shortcut: the cache's cap, the newest answers kept; one dropped is only asked again
            d = dict(sorted(d.items(), key=lambda kv: -_kept_at(kv[1]))[:100])
        own.replace_through_temp(_cache_file(), json.dumps(d), 0o600, exact_mode=True)
    except OSError:  # the cache is a courtesy: the answer is still returned
        log_failure("gitwho.keep_cache")


def read_git_permissions(root: str | None, cache: bool = True) -> dict[str, bool]:
    """Return which git steps Claude Code's settings would let the agent do in a repo.

    The answer is {commit, push, pr, merge, pull}, each True when allowed or asked, and False when denied or
    impossible.
    """
    root = os.path.realpath(root) if root else ""
    key, sig = "perms:" + root, _sig(root or None)
    if cache:
        c = load_answers().get(key)
        kept = find_value_at(c, "p")
        if (
            isinstance(c, dict)
            and c.get("sig") == sig
            and isinstance(kept, dict)
            and set(kept) == set(PROBES)  # an answer kept before a step was added is asked afresh
        ):
            return {str(k): bool(v) for k, v in kept.items()}  # its own copy: the kept file's is shared by every row
    p = _perms_now(root or None)
    if cache:
        d = load_answers()
        d[key] = {"at": time.time(), "sig": sig, "p": p}
        save_answers(d)
    return p


# the git commands that reach the remote and so read the SSH key, each a probe checked against the sandbox's
# excludedCommands the way a permission rule is (_matches)
REMOTE_CMDS = {"push": "git push -u origin HEAD", "fetch": "git fetch origin", "pull": "git pull"}


def _hides_ssh(path: object) -> bool:
    """Whether an entry in the sandbox's deny list keeps git from the person's SSH key.

    It does for ~/.ssh, a folder above it, or anything in it (a key file, ~/.ssh/**).

    A glob counts from the folder before its first *. A relative entry is placed by nothing a hook can see, so it
    counts for nothing.
    """
    if not isinstance(path, str) or not path.strip():
        return False
    head = os.path.expanduser(path.strip().split("*", 1)[0].rstrip(os.sep) or os.sep)
    if not os.path.isabs(head):
        return False
    ssh = os.path.realpath(os.path.expanduser("~/.ssh"))
    p = os.path.realpath(head)
    return base.is_under(ssh, p) or base.is_under(p, ssh)


def _over_ssh(root: str, push: bool) -> bool:
    """Whether git reaches the repo's main remote over SSH, for a push or for a fetch.

    The remote is origin, by its address (git@host:owner/repo or ssh://): for a push its push URL, which a
    pushurl or pushInsteadOf can make differ, and for a fetch or pull its fetch URL.

    A git too slow to say raises TimeoutExpired: that's no answer, and the caller keeps answers for days
    (sandbox_push).
    """

    try:
        way = ["--push"] if push else []
        argv = [programpaths.require_program("git"), "-C", root, "remote", "get-url", *way, "origin"]
        url = programruns.run_process(argv, "git-guidance", capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, TypeError):  # no git, or no folder: no remote to read
        return False
    return bool(re.match(r"(ssh://|[\w.-]+@[\w.-]+:)", url))


def _git_config(root: str) -> str | None:
    """Return the config file where git keeps a checkout's remotes, or None when there's none to find.

    It's .git/config, or for a worktree (.git a file naming its folder) the main checkout's, through that
    folder's commondir.
    """
    try:
        if reads.is_folder(os.path.join(root, ".git"), "git-guidance"):
            return os.path.join(root, ".git", "config")
        with reads.at(root, "git-guidance").open_text(".git") as fh:
            line = fh.read().strip()
        if not line.startswith("gitdir:"):
            return None
        gitdir = os.path.join(root, line[len("gitdir:") :].strip())
        with reads.at(gitdir, "git-guidance").open_text("commondir") as fh:
            return os.path.normpath(os.path.join(gitdir, fh.read().strip(), "config"))
    except OSError:  # no .git, or a worktree's folder gone
        return None


def _sandbox_push_now(root: str) -> SandboxPush | None:
    sandboxed: bool | None = None
    way_out = True  # Claude Code's default: a command may be run outside the sandbox, through the permission check
    hidden = False
    excluded: list[str] = []
    for p in _files(root):
        sb = _read(p).get("sandbox")
        if not isinstance(sb, dict):
            continue
        if isinstance(sb.get("enabled"), bool):
            sandboxed = sb["enabled"]  # the most specific file's
        if isinstance(sb.get("allowUnsandboxedCommands"), bool):
            way_out = sb["allowUnsandboxedCommands"]  # likewise
        creds = sb.get("credentials")
        for f in ensure_list(creds.get("files") if isinstance(creds, dict) else None):
            if isinstance(f, dict) and f.get("mode") == "deny" and _hides_ssh(f.get("path")):
                hidden = True
        excluded += [str(x).strip() for x in ensure_list(sb.get("excludedCommands")) if str(x).strip()]
    if not (sandboxed and hidden):
        return None
    # a command the person excluded runs outside the sandbox and reads the key; one that reaches the remote over
    # https needs no key. Only the others are stopped.
    ssh = {p: _over_ssh(root, p) for p in (True, False)}
    stopped = [
        n
        for n, cmd in REMOTE_CMDS.items()
        if ssh[n == "push"] and not any(_matches(f"Bash({pat})", cmd) for pat in excluded)
    ]
    if not stopped:
        return None
    return {"stopped": stopped, "way_out": way_out}


def sandbox_push(root: str | None) -> SandboxPush | None:
    """Return which git commands Claude Code's sandbox stops in a repo, or None when it stops none.

    The commands are git push, fetch and pull, and the answer says whether one may be run outside the sandbox.
    One is stopped with the sandbox on, the SSH key hidden from it, the command not excluded from it, and origin
    reached over SSH for it. None too when it isn't known: a folder the person didn't tick, or a git too slow to
    say.

    Read from the settings files read_git_permissions reads (_files), so nothing is read before Setup's Add these;
    kept by those files' and the git config's stamps, and at most levers.PUSH_SANDBOX_KEPT_DAYS (a pushInsteadOf in
    the person's own git config changes nothing here).
    """

    if not root:
        return None
    root = os.path.realpath(root)
    if not flags.is_folder_ticked(root, "git-guidance"):
        return None  # a folder the person didn't tick: nothing in it is read, and no git runs there
    if not _files(root):
        return (
            None  # Claude Code's settings aren't read, so its sandbox isn't known: the repo's git config isn't either
        )
    # the settings files' stamps, and the git config's: a remote changed or added is a new answer at once
    key, sig = "push-sandbox:" + root, _sig(root) + _stamps([_git_config(root) or ""])
    c = load_answers().get(key)
    if (
        isinstance(c, dict)
        and c.get("sig") == sig
        and time.time() - _kept_at(c) < levers.PUSH_SANDBOX_KEPT_DAYS * 86_400
    ):
        v = c.get("v")
        if v is None:
            return None
        if isinstance(v, dict) and isinstance(v.get("way_out"), bool) and isinstance(v.get("stopped"), list):
            return {"stopped": [str(x) for x in v["stopped"]], "way_out": v["way_out"]}
    try:
        got = _sandbox_push_now(root)
    except subprocess.TimeoutExpired:  # git didn't say how origin is reached: asked again next time
        return None
    d = load_answers()
    d[key] = {"at": time.time(), "sig": sig, "v": got}
    save_answers(d)
    return got


def perm_level(p: Mapping[str, bool]) -> GitLevel:
    if not p.get("commit"):
        return "hand"
    if not p.get("push"):
        return "local"
    if not p.get("pr"):
        return "push"
    return "pr"
