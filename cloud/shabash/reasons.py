"""Why Shabash reads anything on this Mac, and each kind of line its read record keeps.

One record per reason and one per kind, each with every word the app says about it, so the privacy report, the live
"Reading ..." line and the checks on the record all ask the same record (standards/design.md E32).

  REASONS   reason code -> Reason: the words that finish "Reading <path> for ...", what allows Shabash to read for
            it, and what's special about it (looks for one folder said as one check, the repos' standing watch)
  KINDS     line kind -> Kind: what the report says was done, what its count counts, what its fold lists, the live
            line's words, and whether a refresh's step says it as it goes

Standard library only, and nothing of Shabash's: reads.py imports it, and the hooks (plugin/hooks) and the receipt
(plugin/scripts) carry a byte copy (mac/build.sh).
"""

from __future__ import annotations

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (kinds.py's way); mypy reads it the same
if TYPE_CHECKING:
    from kinds import ReadKind


class Reason:
    """One reason Shabash reads anything, and the words the app says about it.

    It's a code each caller passes (reads.record_look(path, "git")), and its words.
    """

    __slots__ = ("words", "allowed", "checked", "standing")

    words: str  # what finishes "Reading <path> for ...": the reason as the report and the live line say it
    allowed: str  # the setting or step that lets Shabash read for it, as the report's "Allowed by" says it
    # a look by name made for one folder, with every path it checked on one line (reads.record_checks), in words; None:
    # the kind's own words (Kind.listed)
    checked: str | None
    standing: bool  # shown as the report's one standing line per repo, never a row each time (the repos' watch)

    def __init__(self, words: str, allowed: str, *, checked: str | None = None, standing: bool = False) -> None:
        self.words, self.allowed, self.checked, self.standing = words, allowed, checked, standing

    def allowed_for(self, ticked: bool) -> str:
        """Say what allowed Shabash to read one path for this reason.

        ticked: whether the path is in a folder the person ticked.

        For a path that isn't, the ticked folders are never named as what allowed it: only the rest of the reason's,
        or nothing.
        """
        if ticked or not self.allowed.endswith(TICKED):
            return self.allowed
        rest = self.allowed[: -len(TICKED)]
        return f"{rest.removesuffix(' and ')} in {ACCESS}" if rest else ""


class Kind:
    """One kind of line the read record keeps, and the words the app says about it.

    The kinds are look, read, folder, run, gate and list: one per function of reads.py's that makes it.

    Every field is given, so a new kind can't leave one out.
    """

    __slots__ = ("did", "one", "many", "each", "doing", "where", "said", "listed")

    did: str  # what a report row says was done; {program} is the program run
    one: str  # what its count counts, for one
    many: str  # and for more than one
    each: str  # what the row's fold calls each name it lists ("Show every file")
    doing: str  # the live line's words for it: {path} where it is, {program} the program run
    where: str  # added to them when the line has a folder of its own beside the program ("Running git in ~/web")
    said: bool  # a refresh's step says it on its live line as it goes (reads.say_reads); a look by name never is
    listed: str | None  # what it says instead when the line lists every path it checked by name (reads.record_checks)

    def __init__(
        self, did: str, counts: tuple[str, str], each: str, doing: str, where: str, said: bool, listed: str | None
    ) -> None:
        self.did, (self.one, self.many), self.each, self.doing = did, counts, each, doing
        self.where, self.said, self.listed = where, said, listed

    def tally(self, n: int) -> str:
        """The count as the report says it: "1 time", "3,000 files"."""
        return f"{n:,} {self.one if n == 1 else self.many}"


ACCESS = "Settings → Access"
CONNECTIONS = "Settings → Connections"  # GitHub, Linear, Jira, GitHub Issues and the cloud
WORK = "Settings → Repos and plans"  # your repos, the thread groups and the plans Not started reads
AGENT_SETTINGS = "Settings → Coding agents"
TICKED = f"the Project folders you selected in {ACCESS}"
HISTORY = "your coding history switches"
HOOKS = f"Shabash's hooks, which you added in Setup or {ACCESS}"
PRESSED = "your press of"

# why Shabash reads anything: a code each caller passes, the one list (E32), checked by reads at every call that
# names one under the suite, and by tools/reads_check.py where a call names one as text
REASONS = {
    "claude-history": Reason("your Claude Code history", f"the Claude Code history switch in {ACCESS}"),
    "codex-history": Reason("your Codex history", f"the Codex history switch in {ACCESS}"),
    "cursor-history": Reason("your Cursor history", f"the Cursor history switch in {ACCESS}"),
    "grok-history": Reason("your Grok Build history", f"the Grok Build history switch in {ACCESS}"),
    "copilot-history": Reason("your Copilot CLI history", f"the Copilot CLI history switch in {ACCESS}"),
    "goose-history": Reason("your Goose history", f"the Goose history switch in {ACCESS}"),
    "opencode-history": Reason("your OpenCode history", f"the OpenCode history switch in {ACCESS}"),
    "projects": Reason(
        "sorting your chats into projects",
        f"{HISTORY} in {ACCESS}",
        checked="Checked it and the folders above it for .git and project files, by name",
    ),
    "names": Reason("your projects' names", f"{HISTORY} and {TICKED}"),
    "git": Reason("your repos' branches and changes", TICKED),
    "github": Reason("your PRs, checks, main branches and forks on GitHub", f"the GitHub switch in {CONNECTIONS}"),
    "gh-sign-in": Reason("signing gh in to GitHub", f"{PRESSED} Sign in to GitHub"),
    "watch": Reason("watching your repos for changes", TICKED, standing=True),
    "playbooks": Reason(
        "your skills, commands and rules", f"the Claude Code history switch (for your own) and {TICKED}"
    ),
    "plans": Reason("your plan files", f"the Plan files you picked in {WORK}"),
    "team": Reason("what your team shared", TICKED),
    "how-it-ships": Reason("each repo's PR, test and deploy rules", TICKED),
    "work-brief": Reason("what Claude is told for a job", f"{PRESSED} a button that sends your agent a job"),
    "start-work": Reason("opening your work in Claude Code", f"{PRESSED} a button that sends your agent a job"),
    "setup": Reason("what's on this Mac, for Setup", "the Setup steps you said yes to"),
    "chat-tracking": Reason("following what your chats do", HOOKS),
    "git-guidance": Reason(
        "how far Claude takes git", "the Your agent may menu and the two Who merges choices on Workflow"
    ),
    "cited-docs": Reason(
        "whether docs you added changed since your agent copied them, and whether each docs folder your team's "
        "repo lists is there",
        "the Add a doc button on Workflow, and your team's repo for the folders it lists",
    ),
    "tidy-copy": Reason(
        "the private copy of your instruction files that Undo puts back and Show copy shows, whether one changed since, "
        "and its changed lines when you click it",
        f"{PRESSED} Clean up",
    ),
    "rules-map": Reason(
        "where your rules for Claude belong", "the Agent instruction files card on Threads, or Settings"
    ),
    "pr-receipt": Reason("the checks listed in your PR", "the List checks in PR descriptions setting in Workflow → PR"),
    "design-checks": Reason(
        "the checks on Claude's fixes and plans, each helper a plan says it reuses, looked for by name in the repo, and "
        "the names of the repo's files, so the lines your agent writes for you name none",
        HOOKS,
    ),
    "check-run": Reason(
        "the commit a folder is on and whether it has uncommitted changes, and each changed file's size and time, when "
        "your agent runs one of its checks or commits",
        HOOKS,
    ),
    "plan-hold": Reason(
        "whether a file your agent is about to change is tracked by git, while its thread's plan isn't saved", HOOKS
    ),
    "key-check": Reason("the lines a commit adds, only to hold one with a key or a known shortcut in it", HOOKS),
    "keychain": Reason(
        "the sign-in, keys and tokens you saved in Shabash, kept in the Keychain",
        "your sign-in, or a key or token you pasted",
    ),
    "cloud": Reason(
        "opening your cloud sessions' to-do lists, encrypted for this Mac", "the Cloud sessions step in Setup"
    ),
    "codex-cloud": Reason(
        "your Codex Cloud task titles, status, environment, direct URLs, change counts, review markers and attempt "
        "counts, through your own codex",
        "the Codex cloud tasks row in Settings → Connections",
    ),
    "editor": Reason("opening your work in your editor", f"{PRESSED} Chat"),
    "policy": Reason("your company's settings for Shabash", "your company's settings for Shabash, which always apply"),
    "issues": Reason(
        "the GitHub issues assigned to you, and the others in their milestones or under their parent issues",
        f"the GitHub Issues switch in {CONNECTIONS}",
    ),
    "running": Reason("which of your coding agents are running", f"{HISTORY} in {ACCESS}"),
    "hooks": Reason("Shabash's hooks and commands in your coding agents", HOOKS),
    "windows": Reason(
        "opening, bringing forward and closing your work's windows", f"{PRESSED} Chat, Done or a thread's window"
    ),
    "where-you-work": Reason("where you run Claude Code", f"the Open Claude Code in setting in {AGENT_SETTINGS}"),
    "schedules": Reason("what runs on a schedule in your projects", TICKED),
    "review": Reason(
        "pushing your finished work and opening and merging its PR", f"{PRESSED} Done or Merge, or typing /pr"
    ),
    "playbook-run": Reason("a playbook run you started", f"{PRESSED} Run on a skill"),
    "mac-screens": Reason(
        "macOS's own screens you asked for: the folder picker and System Settings", "the button you pressed"
    ),
    "permission-mode": Reason(
        "whether you run Claude Code with its permission prompts skipped", f"the Claude Code history switch in {ACCESS}"
    ),
    "before_tool": Reason("a step Claude is about to take", HOOKS),
    "open-thread": Reason("opening your thread in the Shabash app", "your typing /thread"),
    "bring-main": Reason(
        "finding the branches your agent brings your default branch into",
        "pressing Update from your default branch on Sessions, in each folder you selected in Setup",
    ),
    "team-fetch": Reason(
        "fetching your teammates' branches, for Team",
        "pressing Refresh, in each folder you selected in Setup",
    ),
    "team-card": Reason(
        "a teammate's commits and changed files, and its issue's project, for the card you opened on Team",
        "your press of a card on Team, in each folder you selected in Setup",
    ),
    "checkout-ai": Reason(
        "running Shabash's AI steps from a copy of its code", "your running Shabash from a copy of its code"
    ),
    "own-steps": Reason("running Shabash's own steps gently in the background", "Shabash itself, for its own work"),
}
NO_WHY = "No reason was recorded"  # a line from before every read named one
# the reason shown as the report's one standing line, never a row each time (Reason.standing): there is one
STANDING = next(k for k, r in REASONS.items() if r.standing)

# what a line's "kind" can be: one per function of reads.py's that makes it
TIMES = ("time", "times")
KINDS: dict[ReadKind, Kind] = {
    "look": Kind(
        "Looked for by name, without opening it",
        TIMES,
        "path",
        "Checking {path} by name",
        "",
        False,
        "Checked these by name, without opening them",
    ),
    "read": Kind("Read", TIMES, "file", "Reading {path}", "", True, None),
    "folder": Kind("Read these files in it", ("file", "files"), "file", "Reading {path}", "", True, None),
    "run": Kind("Ran {program}", ("run", "runs"), "file", "Running {program}", " in {path}", True, None),
    "gate": Kind(
        "Checked whether it's a folder you selected",
        TIMES,
        "file",
        "Checking {path} is a folder you selected",
        "",
        False,
        None,
    ),
    "list": Kind("Looked through it", TIMES, "file", "Looking through {path}", "", False, None),
}


def describe_read(kind: ReadKind, why: str | None, program: str | None, listed: bool) -> str:
    """Say what a row of the privacy report tells the person was done.

    It's a program run, looks by name for one folder (in its reason's words when it has its own), a folder
    with its files read, a listing, a file read or looked for.
    """
    k = KINDS[kind]
    if listed and k.listed:
        r = REASONS.get(why or "")
        return (r.checked if r else None) or k.listed
    return k.did.format(program=program)


def describe_doing(kind: ReadKind, has_path: bool, program: str | None) -> str:
    """Write the live line's words for a look, a read or a run.

    The program is filled in and {path} left for the page to show as code: a run says the folder it ran in
    only when it ran in one.
    """
    k = KINDS[kind]
    return (k.doing + (k.where if has_path else "")).replace("{program}", program or "")
