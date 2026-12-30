"""Kinds: every closed set of words the engine and the page share, in one place.

A row's state, the job a button sends, how far Claude takes git, the switches: each is a short list of plain strings
that the engine writes into JSON and the page compares against. Each set lives here once, as a constant (a tuple
where its order means something, a frozenset where it doesn't), with a `Literal` type of the same words for the type
checker. JSON stays plain strings: nothing here is an Enum, so nothing about what's sent changes.

The modules that used to spell a set read it from here (gitwho.LEVELS, srv_setup.SETUP_STEPS, srv_terminal.LAUNCHERS,
...). tools/gen_types.py writes the same sets into web/types.d.ts as string unions for the page's JSDoc, and
tools/layout.py (run by tools/lint.sh) checks the Literal types match the constants and the .d.ts is current, and
tests/test_contract.py that every answer the server gives keeps to them.

Standard library only, nothing of Shabash's imported but flags.py (itself standard library only), and no `typing` at
runtime: the hooks carry a copy of this file (plugin/hooks/kinds.py, mac/build.sh) and import it on every prompt.
"""

from __future__ import annotations


TYPE_CHECKING = (
    False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import); mypy reads it the same
)

# how the list step that names the person's commands starts (repo_rules.checks_step, listends.rewrite_end)
CHECKS_PASS = "Checks pass: "

# ---------- All work: a row ----------

# Where a row stands, in the order Work lists them (work.LIST_ORDER): Claude or a person needs you; Claude is working;
# a PR waits on CI or review; work in progress; your team's to pick up; untouched for a while; finished.
ROW_STATES = ("needs", "working", "review", "progress", "team", "quiet", "done")
# What a repo's orchestrator is doing: working or waiting on the sessions it completes, asking the person something, or
# stopped, its turn over or its window closed (page_chats.orchestrator_doing)
ORCHESTRATOR_DOING = ("working", "asking", "stopped")
# Where a row is in the one flow all work goes through, as the page's tabs list them: Not started,
# In progress, In review, Done. The engine says it (settle.mark_stage); the page draws it
STAGES = ("todo", "build", "pr", "done")
# a PR's step in In review (rowreview.mark_reviews): Run tests, Merge, or a Merge that waits on its CI or on the thread it
# carries on
REVIEW_STEPS = ("test", "merge", "merge-wait", "merge-after")
UNDER_WAY = STAGES[:2]  # Not started and In progress: the stages whose next move is the work itself (nextmove)
# The track a row's stops are drawn on (settle.mark_stage): code ends in a PR and its merge, commit in a commit on the
# default branch
TRACKS = ("code", "commit")
# What kind of ask a row is, when it says (rows.py): Claude asked you something; Claude finished its turn; a review
# asked of you; your team was asked to review; nobody has picked up your team's review; your PR has no reviewer; your
# review session is open; work only on this Mac; a chat window still open at your turn.
ROW_KINDS = frozenset(
    {"agent", "your-turn", "review", "team-review", "claim", "ask-review", "review-open", "local", "open-session"}
)
# The kinds that are a review of someone else's PR: not your own work, so never in your counts or your plans
# (grouping.NOT_YOURS, srv_live_count.OTHERS, row_checklists.takes_list, and the page through gen_agents.py).
REVIEW_KINDS = frozenset({"review", "team-review", "review-open", "claim"})
# Why a row is where it is, as a code beside its words: the row's "why" is the sentence the person reads, its "reason"
# is what code branches on, so a change of wording never changes what a button does. One code per sentence rows.py,
# settle.py or finish.py writes, whatever it fills in (an author, a count, Claude's own words); words added after it
# (" · your review session is open") keep the code. In the order those modules write them.
ROW_REASONS: frozenset[RowReason] = frozenset(
    {
        # an open or merged PR (open_pr_rows._open_pr_state, merged_rows.merged_prs)
        "team-unclaimed",
        "team-asked",
        "review-requested",
        "draft",
        "draft-ci-failing",
        "ci-failing",
        "merge-conflicts",
        "changes-requested",
        "ci-running",
        "check-waiting",
        "sign-off-waiting",
        "approved-sign-off",
        "approved",
        "approved-behind",
        "approved-blocked",
        "ready-to-merge",
        "commented",
        "no-reviewer",
        "waiting-review",
        "merged",
        # sessions, checkouts, branches and threads (rows.py)
        "agent-asks",
        "working",
        "claude-finished",
        "closed-mid-work",
        "left-mid-work",
        "local-changes",
        "leftover-files",
        "in-progress",
        "not-merged-default",
        "not-pushed",
        "not-merged",
        "pr-closed",
        "no-pr",
        "untouched",
        "not-finished",
        "left-unfinished",
        "reviewing",
        "turn-finished",
        # once its to-do list is known (settle.py)
        "merged-todos-left",
        "pushed-todos-left",
        "unpushed-todos-left",
        "committed-not-pushed",
        "committed-pushed",
        "all-done",
        "all-done-pushed",
        "all-done-unpushed",
        "all-done-uncommitted",
        "all-done-merged",
        "all-done-finished",
        "all-done-proof",  # nothing to commit (only ignored files, or no commit made), ticked with its Proof line: done
        "chat-ended",  # a chat from before Shabash's hooks that changed files on main, ended (rows.earlier_chats)
        "thread-has-pr",  # its list is done on a branch, and its thread's PR is on another one (grouping.one_pr_per_thread)
        "background-running",  # its chat's turn is over, background work it started still runs
        "checks-to-try",  # its to-dos done, its checks not all passed yet (settle.checks_to_try)
        "waits-for-date",  # its next step waits for a day that hasn't come (settle.waits_for_date)
        "you-step",  # nothing left on its list Claude can do: only steps of the person's ("You: …")
        # a git step Claude was turned away from (finish.refused_on): yours by Setup, or blocked by something else
        "git-step-yours",
        "git-step-blocked",
    }
)
# The state each reason puts its row in (records_row.set_row_state), for every reason that always means one state
REASON_STATE: dict[RowReason, RowState] = {
    "team-unclaimed": "needs",
    "team-asked": "team",
    "review-requested": "needs",
    "draft": "progress",
    "draft-ci-failing": "progress",
    "ci-failing": "needs",
    "merge-conflicts": "needs",
    "changes-requested": "needs",
    "ci-running": "review",
    "check-waiting": "review",
    "sign-off-waiting": "review",
    "approved-sign-off": "needs",
    "approved": "needs",
    "approved-behind": "needs",
    "approved-blocked": "review",
    "ready-to-merge": "needs",
    "commented": "review",
    "no-reviewer": "needs",
    "waiting-review": "review",
    "merged": "done",
    "agent-asks": "needs",
    "working": "working",
    "claude-finished": "needs",
    "in-progress": "progress",
    "not-merged-default": "progress",
    "not-pushed": "needs",
    "not-merged": "progress",
    "no-pr": "needs",
    "untouched": "quiet",
    "not-finished": "progress",
    "left-unfinished": "progress",
    "reviewing": "working",
    "turn-finished": "progress",
    "pushed-todos-left": "done",
    "committed-not-pushed": "progress",
    "committed-pushed": "done",
    "all-done-pushed": "done",
    "all-done-merged": "done",
    "all-done-finished": "done",
    "all-done-proof": "done",
    "chat-ended": "done",
    "thread-has-pr": "progress",
    "checks-to-try": "needs",
    "waits-for-date": "quiet",
    "you-step": "needs",
    "git-step-yours": "needs",
    "git-step-blocked": "needs",
}
# The reasons with no state of their own: the row keeps the state an earlier step gave it (a ticked list's words, a
# merged row's steps left), or its state is worked out from its facts (how long ago its files changed, whether its
# chat closed just now, whether its PR is open). Every reason is in exactly one of these and REASON_STATE.
REASONS_KEEP_STATE: frozenset[RowReason] = frozenset(
    {
        "closed-mid-work",
        "left-mid-work",
        "local-changes",
        "leftover-files",
        "pr-closed",
        "background-running",
        "merged-todos-left",
        "unpushed-todos-left",
        "all-done",
        "all-done-unpushed",
        "all-done-uncommitted",
    }
)
# The reasons that say a PR is approved, whatever else stops it (sign-offs, an out-of-date branch, GitHub's rules): the
# menu bar's count (srv_live_count.is_row_urgent) and the page's (gen_agents.py writes them) read the same four.
APPROVED_REASONS = frozenset({"approved-sign-off", "approved", "approved-behind", "approved-blocked"})

# what Shabash's install keeps in the data folder: what it added beyond its hooks (hooks_state.ADDED), and each helper that
# stayed out (hooks_helper.HELPER_NOTES); agentio.helper_ready reads both for Claude Code
HOOKS_ADDED, HELPER_NOTES = "hooks-added.json", "helper-notes.json"
# whether an agent's helper went in at its last install, and if not why (hooks.helper_install, records_carried.HelperNote): in;
# its program not found (claude, grok: "no_claude", the name it was first given and is kept under in saved notes); its
# mcp add refused; its file couldn't be read (Codex's, Cursor's); a server named shabash of the person's own (Claude
# Code, Grok Build); in, with saves this build allows that no install has recorded yet; an allow
# list Update couldn't write: it isn't a list; its file isn't JSON; a hook entry no press has shown; an agent of
# Shabash's (hooks_own_agents.OWN_AGENTS) the person chose that no press has written yet; a helper no press has shown,
# for an agent that had Shabash's hooks before it had one
HELPER_STATES = (
    "in",
    "no_claude",
    "refused",
    "unreadable",
    "theirs",
    "unapproved",
    "no_allow",
    "not_json",
    "fail_hook",
    "agent_left",
    "helper_left",
)
# the hook entries this build has that an install from before was never shown, by agent, each (its event, its script),
# and OpenCode's helper, as (its key in opencode.json, its server's name): one goes in only when Add these or Update,
# which show it, is pressed, never at a launch (rule 7; hooks_claude.entry_waits), and so does one this build
# gives other tools than it was shown with (hooks_claude.shown_as).
# Until then Settings says what Update adds (HELPER_STATES' "fail_hook", and "helper_left" for OpenCode's)
ENTRIES_PRESSED: dict[str, tuple[tuple[str, str], ...]] = {
    "claude": (("PostToolUseFailure", "session_event.py"), ("PermissionRequest", "session_event.py")),
    "cursor": (("postToolUseFailure", "session_event.py"),),
    "codex": (
        ("SessionStart", "session_event.py"),
        ("SubagentStart", "session_event.py"),
        ("SubagentStop", "session_event.py"),
    ),
    "copilot": (("SessionEnd", "session_end.py"), ("Notification", "session_event.py")),
    "goose": (("PostToolUseFailure", "session_event.py"),),
    "opencode": (("mcp", "shabash"),),
}
# the helper's calls that save, approved in each agent so none stops to ask; its four questions are approved nowhere
SAVES = ("save_task", "save_checklist", "save_plan", "start_ask", "add_decision", "name_issue")
# ---------- A row's key and a list's name in the checklists' index ----------

# A key is "<kind>:<value>". A row of All work is keyed by its branch name, or by a kind: a thread's own row
# "thread:<id>", a chat's row on the default branch "session:<id>", a work copy left behind "leftover:<path>", a PR
# whose branch name another PR's row already has "pr:<number>". The
# checklists' index (listindex.index_names) names a list by the same "thread:" and "session:" keys, and by "branch:<name>",
# "ticket:<key>" and "key:<row key>". The page builds the same keys from KEY_STARTS, which tools/gen_agents.py writes
# into web/app/agents.js, so the two can't drift.
KEY_KINDS: tuple[KeyKind, ...] = ("thread", "session", "leftover", "branch", "ticket", "key", "pr")


def name_key(kind: KeyKind, value: str) -> str:
    """Return the key that names a value as one kind.

    name_key("thread", tid) is "thread:<tid>"."""
    return kind + ":" + value


def thread_key(tid: str) -> str:
    """A thread's own row key, and its list's name in the index: "thread:<id>"."""
    return name_key("thread", tid)


def session_key(sid: str) -> str:
    """A chat's row key on the default branch, and its list's name in the index: "session:<id>"."""
    return name_key("session", sid)


# a Backlog item's Close in decisions is the key it's filed under after this: "not-started:thread:<id>" for work a chat
# filed, "not-started:ticket:<key>" for a ticket (web/app/notstarted.js closeKey builds it from the same start)
NOT_STARTED_START = "not-started:"


def not_started_key(key: str) -> str:
    """Return a Backlog item's Close key, after the company: "not-started:<key>"."""
    return NOT_STARTED_START + key


def key_value(key: object, kind: KeyKind) -> str | None:
    """What key names after "<kind>:", or None when key isn't a string of that kind."""
    start = kind + ":"
    return key[len(start) :] if isinstance(key, str) and key.startswith(start) else None


def thread_of_key(key: object) -> str | None:
    """The thread a "thread:<id>" key names, or None for any other key."""
    return key_value(key, "thread")


def is_thread_key(key: object) -> bool:
    """Whether key is a thread's own: "thread:<id>"."""
    return key_value(key, "thread") is not None


def is_session_key(key: object) -> bool:
    """Whether key is a chat's own: "session:<id>"."""
    return key_value(key, "session") is not None


def pr_key(number: int) -> str:
    """The key of a PR's row when another PR's row has its branch name: "pr:<number>"."""
    return name_key("pr", str(number))


def is_pr_key(key: object) -> bool:
    """Whether key is a PR's own: "pr:<number>", a row that shares its branch name with another PR's."""
    return key_value(key, "pr") is not None


def is_thread_or_chat_key(key: object) -> bool:
    """Return whether a key names a thread or a chat rather than a branch.

    Such a row is on the default branch and is one thread's or one chat's, never a branch's."""
    return is_thread_key(key) or is_session_key(key)


# ---------- Git: who does it, and how far Claude takes the work ----------

# How far the person lets their agent take git in a repo, once they add its who-does-git block (Workflow, kept
# per repo: repochoices.set_git_who), least first: commit; commit and push; commit, push and open PRs
# (blocks.LEVEL has each one's level). "all" is an older saved value, which the page no longer offers: as far as
# "pr", and a merge into the default branch is the agent's until the person picks who merges (blocks.agent_merges)
GIT_WHO_CHOICES = ("commit", "push", "pr", "all")
# who merges, picked per repo in Setup and Workflow for a PR into the feature branch (a chat's) and for one into
# the default branch (repochoices.set_merges): the person's agent, or the person
MERGE_WHO_CHOICES = ("agent", "you")
# how the default branch is brought into a branch (Workflow → Push): a merge commit, or a rebase while the
# branch is only on this Mac (on GitHub it merges, so nothing is force-pushed)
BRING_IN_CHOICES = ("merge", "rebase")
# where each thread's PR goes (Workflow → PR; for people who don't want their agent making feature branches):
# into its chat's feature branch, which reaches the default branch in one PR of its own, or straight into the default branch
THREAD_PR_CHOICES = ("feature", "main")
# why a repo is the person's own or a team's (repokind.repo_kind, docs/SETTINGS.md §4.4), first that applies first: their
# press in Settings, their Shabash team's list, a fork, who GitHub gave access ("access" when someone else has it,
# "only_you" when no one does), and only where GitHub hasn't said, others committing to the default branch; else
# their own
REPO_WHY = ("you", "list", "fork", "access", "only_you", "others", "alone")
# Where a task's PR goes by its scope (taskbox.parse_mailbox, checklist, shabash_mcp's save_task): an independent task
# into the default branch, coordinated work into the chat's feature branch, or no PR for work only in files git ignores
TASK_ROUTES = ("main", "feature", "none")
# How far Claude takes the work in git, least first (gitwho.py).
GIT_LEVELS = ("hand", "local", "push", "pr")
# How far a job's text takes it (srv_job_asked.git_level, loop.py): one of those, or "off": Git reminders off, and
# who-does-git not added in the repo.
JOB_GITS = GIT_LEVELS + ("off",)
# How far work goes before Claude stops, least first (finish.git_who).
GIT_ENDINGS = ("hand", "local", "push", "pr", "automerge")
# How a row's work ends (finish.finish_mode), each with its last to-do (gitwho.LAST_STEP, in this order).
FINISH_MODES = ("pr", "commit", "merge", "yours", "automerge", "push", "local", "hand")
# How a program Shabash started ended (programs.run_outcome): it ran (its exit code is the caller's to read), it
# couldn't start (not there, or macOS refused), or it ran past its time limit and was stopped
RUN_ENDS = ("ran", "not_started", "timed_out")

# ---------- GitHub: what makes a repo's answer due (ghdue.py) ----------

# GitHub is read only when something happens, never because time passed: the window to the front or
# the page visible again; a project opened; Refresh; Claude pushing or opening a PR in that repo; Claude's turn ending
# there; and the checks a push started, until they finish. ghdue.DUES says what each reads.
# A teammate's PR's latest moment on Team's Activity (team_board.team_feed): merged, else its checks failing,
# else opened as a draft (still in progress), else opened; and work on the team's repo with no PR:
# a branch pushed with commits not in the default branch, and a commit on the default branch that came from no PR
FEED_KINDS = ("opened", "draft", "failing", "merged", "branch", "pushed")
# a unit All work is read from (sources.py): what it is, where its read stands, and the kind of step that fixes it
SOURCE_KINDS = ("history", "git", "github", "setup")
SOURCE_STATUSES = ("reading", "done", "failed")
SOURCE_FIXES = ("notice", "setup", "settings", "pane", "refresh")
# why the board left a session out (left_out.py), each where the build decided it: ended before Done's window; changed
# nothing in a selected repo; changed nothing Shabash can see because Claude Code deleted its transcript; in a project
# with no selected folder; in a selected folder no longer on this Mac; in one macOS won't let Shabash open; in a repo
# whose git gave no answer; on a branch merged or deleted with no row; heard by the hooks with no task named; its window
# still open; nothing typed names it
LEFT_OUT_REASONS = (
    "older",
    "no_changes",
    "deleted",
    "outside",
    "gone",
    "blocked",
    "unread",
    "branch_gone",
    "no_task",
    "open",
    "untitled",
)
GITHUB_DUES = ("looked", "opened", "refreshed", "pushed", "turned", "ci_running")
# the ones the page posts (/api/github/due); Refresh's is its own read (srv_work.check_github)
PAGE_GITHUB_DUES = frozenset({"looked", "opened"})

# ---------- Jobs a row's button gives Claude (loop.py, /api/work/go) ----------

JOB_KINDS = (
    "start",
    "continue",
    "fix-ci",
    "address",
    "sync",
    "test",
    "make-pr",
    "commit",
    "review",
    "restore",
    "init",
    "repo-file",
    "merge",
    "pull",
    "steps",
    "question",
    "pr-shots",
)
# The jobs on an open PR's branch: fixing its CI, its review or its conflicts (they push the fix and watch CI), and
# testing it from In review (it runs the checks and lists each failure as a step: no merge of main, no push)
PR_FIX_JOBS = ("fix-ci", "address", "sync")
PR_JOBS = PR_FIX_JOBS + ("test",)
# The jobs a thread's state sends to its chat, from the drawer's own button: they go to the chat Open session would
# open, a resumed one too (srv_job.choose_press_chat; D83)
CHAT_JOBS = PR_JOBS + ("make-pr", "commit", "question", "pr-shots")
# The jobs that ask for one thing only (Generate steps, a question's button, Add to PR's screenshots): their own words
# say every step, with none of the repo's checks, house rules or PR words (loop.SHORT_PARTS)
ONE_THING_JOBS = ("steps", "question", "pr-shots")
# The jobs that carry the work's own list, its brief and the last step it ends on (srv_job_checklist.give_job_checklist,
# job_checklist.record_part)
WORK_LIST_JOBS = ("continue", "make-pr", "commit")

# ---------- Where work lives (places.py) ----------

# What a folder Claude starts in is: a repo, a folder holding several repos, a planning repo whose chats work in other
# repos, or another folder.
START_KINDS = ("repo", "repos", "planning", "folder")

# ---------- History: threads and the parts of a session ----------

# Where a thread stands (build._thread_status): open, or quiet once untouched for a while. Whether it's finished is
# its list's and its PR's to say. An older data.json can hold another word (stalled, dropped, done): that
# thread has no row and isn't offered to a chat until a refresh rewrites it, and its state reads as open.
THREAD_STATUSES = frozenset({"open", "quiet"})

# ---------- What the person decided (decisions.json, /api/decide) ----------

# {kind of thing: the states the person may give it}. An older decisions.json can hold a state no screen
# gives any more (a company's high, medium, low or shown; a thread's focus, done or parked): it reads as no decision.
DECISION_STATES = {
    "projects": frozenset({"archived"}),  # a company: hidden (archived); shown again takes the decision back
    "threads": frozenset({"archived", "open"}),  # a thread: closed, or opened again
    "sessions": frozenset({"done", "dismissed"}),
    "work": frozenset(
        {"dropped", "done", "kept", "started"}
    ),  # a thread: let go, done, kept on purpose, or (a Not started item) started
}


def is_page_github_due(x: object) -> TypeGuard[PageGithubDue]:
    """Whether a value is one of the reasons the page asks for GitHub to be read.

    The reasons are PAGE_GITHUB_DUES.
    """
    return isinstance(x, str) and x in PAGE_GITHUB_DUES  # a list can't be looked up: no reason


def is_git_who_choice(x: object) -> TypeGuard[GitWhoChoice]:
    """Whether a value is one of the choices in a repo's who-does-git block.

    x is a saved choice or the page's; the choices are GIT_WHO_CHOICES.
    """
    return isinstance(x, str) and x in GIT_WHO_CHOICES


def is_merge_who_choice(x: object) -> TypeGuard[MergeWhoChoice]:
    """Whether a value is one of the choices of who merges a PR.

    x is a saved choice or the page's; the choices are MERGE_WHO_CHOICES.
    """
    return isinstance(x, str) and x in MERGE_WHO_CHOICES


def is_run_mode(x: object) -> TypeGuard[RunMode]:
    """Whether a value is one of the ways a run runs: in a terminal or in the background.

    The ways are RUN_MODES.

    Looked up before its type is checked, as runs_config.read_runs_config always has: a value that can't be looked up
    (a list in runs.json) raises TypeError there, as before.
    """
    return x in RUN_MODES and isinstance(x, str)


def is_run_cadence(x: object) -> TypeGuard[RunCadence]:
    """Whether a value is one of the cadences a run can have: daily, weekly or manual.

    The cadences are RUN_CADENCES, looked up first as is_run_mode is.
    """
    return x in RUN_CADENCES and isinstance(x, str)


def is_uses_git(x: object) -> TypeGuard[UsesGit]:
    """Whether a value is one of the answers to the question of whether the person uses git.

    The answers are USES_GIT, as saved in uses_git.
    """
    return isinstance(x, str) and x in USES_GIT


def is_ai_provider(x: object) -> TypeGuard[AiProvider]:
    """Whether x names one of the places Shabash's AI runs.

    They are AI_PROVIDERS, as a settings file or a company's policy names them."""
    return isinstance(x, str) and x in AI_PROVIDERS


def is_task_route(x: object) -> TypeGuard[TaskRoute]:
    """Whether a value is one of the places a task's PR can go, no PR included.

    The routes are TASK_ROUTES, and x is one as an agent wrote it.
    """
    return isinstance(x, str) and x in TASK_ROUTES


def is_decision_kind(x: object) -> TypeGuard[DecisionKind]:
    """Whether a value names a kind of thing the person can decide about.

    The kinds are DECISION_STATES' keys: what the page sends is checked once, here.
    """
    return isinstance(x, str) and x in DECISION_STATES


def is_decision_state(kind: DecisionKind, x: object) -> TypeGuard[DecisionState]:
    """Whether a value is one of the states the person may give a thing of this kind.

    The states are DECISION_STATES[kind].
    """
    return isinstance(x, str) and x in DECISION_STATES[kind]


# ---------- Runs (runs.py) ----------

RUN_MODES = frozenset({"interactive", "background"})  # in a terminal you see, or in the background
RUN_CADENCES = frozenset({"daily", "weekly", "manual"})
# A run's draft, as you move it along with its buttons: waiting for you, approved, let go, sent, posted.
DRAFT_CHOICES = frozenset({"waiting", "approved", "dropped", "sent", "posted"})
# And as its file can say: stale is a run's own word for a draft it retired because it waited too long unsent.
DRAFT_STATUSES = DRAFT_CHOICES | {"stale"}

# ---------- A repo's package manager (repo_profile, loadcheck) ----------

# the JavaScript package managers that run a package's test script as `<manager> test` (repo_profile._node) and whose
# test or build script is a heavy job (loadcheck.heavy_words)
NODE_PACKAGE_MANAGERS = ("npm", "pnpm", "yarn", "bun")

# ---------- Codex (codex.py, and the Stop hook) ----------

# A Codex session's source (its session file's first line) for a run with no one at the keyboard; and with its own
# subagents and internal runs, every source no person typed in: never shown as a chat, never sent on at a Stop.
CODEX_SCRIPTED = frozenset({"exec", "mcp"})
CODEX_UNTYPED = CODEX_SCRIPTED | {"subagent", "internal"}

# ---------- The coding agents ----------

# The coding agents Shabash works with, in Setup's order (Claude Code first). What each one is, where its files are and
# what it can't do is agents.py's: this is only the words, for the type checker and the page's types.
AGENTS = ("claude", "codex", "cursor", "grok", "copilot", "goose", "opencode", "other")
# where Shabash follows an agent's chats (agents.Profile.runs_in): its terminal program, its Mac app, an editor's panel,
# its cloud
RUNS_IN = ("terminal", "app", "editor", "cloud")

# ---------- Shabash's AI ----------

# where Shabash's AI runs (ai.choose_provider): Shabash's server, the person's own pasted key, nothing, the person's own
# Claude login, and a company's own Anthropic account, Bedrock, Vertex or a model on the Mac (a source checkout's only)
AI_PROVIDERS = ("shabash", "key", "none", "cli", "api", "bedrock", "vertex", "ollama")

# ---------- a session's head: where its branch stands against the default branch ----------

# sessionhead.decide_head_state: its PR to the default branch is open; GitHub's answer doesn't say yet which PR carried
# each thread; its branch on no copy git has (deleted) while its work isn't all in the default branch; threads merged
# into its branch that no merged PR to the default branch carried; every one carried; or none of it has gone that way
# yet
SESSION_HEADS = ("pr-open", "unread", "gone", "not-in-main", "in-main", "no-pr")

# ---------- Close all sessions for the night ----------

# What Close all does with one open agent window (nightclose.classify_window; nightclose.MESSAGES has the message of
# each kind it sends one): a window Shabash can't tie to a chat; a chat in no terminal window; one macOS hasn't let it
# close; a chat asking you; one with background jobs; one mid-turn; one on no thread with a list; one whose list says
# done while its work copy has changes; one ready to close
# close_done's results for a window it closed (srv_terminal): Done's count
WINDOW_CLOSED = frozenset({"closed", "closed-asking", "stopped"})
NIGHT_LINES = (
    "unknown-window",
    "not-terminal",
    "needs-ok",
    "asking",
    "background",
    "working",
    "untracked",
    "disagrees",
    "ready",
)
# Where a chat's turn is, as Close all reads it (nightclose._turn): ended, mid-turn, or waiting on the person
NIGHT_TURNS = ("ended", "working", "asking")
# Where a chat Close all is closing stands (nightclose.continue_closing): its message to send, sent and waiting on the
# reply, or its window to close
NIGHT_STAGES = ("send", "sent", "close")

# A repo's row on the rules map (rulesmap.decide_map_state): nothing to do, only the team's missing
# instructions, or something to sort.
RULES_REPO_STATES = ("sorted", "no_claude_md", "to_sort")

# ---------- Git: a PR's migrations, work copies, a repo's own folder ----------

# a PR's migration (applied.py): applied, changed since it was applied, or not seen applied. Each one's words are the
# Git tab's (web/app/drawer.js MIGRATION_SAYS)
MIGRATION_STATES: tuple[MigrationState, ...] = ("applied", "changed", "unseen")
# Why a work copy is, or isn't, spent (workcopies.state_of): one per copy, and state_of covers them all
# (tests/test_workcopies.py walks the list, so a state added without an answer fails)
COPY_STATES = ("own-folder", "in-use", "dirty", "unmerged", "spent-merged", "spent-closed")
# Whether a chat may work in a repo's own folder, or needs a copy of its own (taskbranch.folder_state; tests/test_gitwho.py
# fails on a case added without an answer)
FOLDER_STATES = ("free-default", "free-no-thread", "free-mine", "free-finished", "taken", "unknown")

# a pull request's state as GitHub gives it (its PullRequestState: gh's --json state, GraphQL's state)
GH_PR_STATES = ("OPEN", "CLOSED", "MERGED")


def gh_pr_state(pr: object) -> GhPrState | None:
    """Return a PR's state from GitHub's JSON, or None when it has none that Shabash knows.

    pr is a gh or GraphQL PR object, and the states are GH_PR_STATES. It's read once here, so each
    comparison with it is checked against the set.
    """
    s = pr.get("state") if isinstance(pr, dict) else None
    return s if is_gh_pr_state(s) else None


def is_gh_pr_state(x: object) -> TypeGuard[GhPrState]:
    """Whether a value is one of GitHub's PR states: open, closed or merged.

    The states are GH_PR_STATES.
    """
    return isinstance(x, str) and x in GH_PR_STATES


# ---------- The hook events Shabash answers ----------

# Each by Claude Code's own name (code.claude.com/docs/en/hooks), the name every agent's event has once agentio.normalize
# has read it, so a hook compares against these and grep for one finds every place that answers it. Final: the type
# checker reads each as its one word (typing's Final is imported with the Literal types, below).
PROMPT: Final = "UserPromptSubmit"
PRE_TOOL: Final = "PreToolUse"
POST_TOOL: Final = "PostToolUse"
TOOL_FAILED: Final = "PostToolUseFailure"
STOP: Final = "Stop"
SUBAGENT_STOP: Final = "SubagentStop"
SESSION_START: Final = "SessionStart"
NOTIFICATION: Final = "Notification"
PRE_COMPACT: Final = "PreCompact"
PERMISSION_REQUEST: Final = "PermissionRequest"

# the notices (a Notification's notification_type) that wait on the person: a permission, an MCP server's form or link, a
# background session's or teammate's question, a usage limit's wait that ended and goes on only when they act, and the
# reason older builds' own guard gave ("gate"). Every other one tells them something and asks nothing (a finished turn
# left idle, a sign-in done, a form answered, a background session finished), as is any Claude Code adds later
ASKING_NOTICES = (
    "permission_prompt",
    "elicitation_dialog",
    "elicitation_url_dialog",
    "agent_needs_input",
    "quota_auto_resume_stale",
    "quota_auto_resume_disabled",
    "gate",
)


# the notice that the person answered the asker's last open question: Shabash's OpenCode plugin sends it, since OpenCode
# says when one is answered (plugin/opencode/shabash.js)
ANSWERED_NOTICE: Final = "answered"


def is_asking_notice(notice: object, said: object) -> bool:
    """Whether a Notification asks the person something, by its type, or its words with no type.

    The one notice with no type that asks nothing is Claude Code's that a finished turn has sat idle a minute.
    """
    if notice:
        return notice in ASKING_NOTICES
    return "waiting for your input" not in (said.lower() if isinstance(said, str) else "")


# ---------- A session's events (~/.shabash/events.jsonl) ----------

# each line's event: the hook events session_event keeps (a prompt, a turn's end, a notice), Resumed (working again after
# asking you), Task (Claude named its task), SessionStart, and Pushed (a push or PR, after_tool.sent_to_github); the
# cloud inbox files UserPromptSubmit, Stop and Notification the same way (its PostToolUse, a cloud step's commits, logs
# no line). tools/soak.py's made-up world also writes PostToolUse lines, which read as None: no comparison names it
LOGGED_EVENTS = ("UserPromptSubmit", "Stop", "Notification", "Resumed", "Task", "SessionStart", "Pushed")
# the events session_event files a chat by (a tool's run among them: a commit stamped), and so the ones the cloud hook
# sends for the Mac's hook to file (cloudinbox.EVENTS; a cloud step's PostToolUse only for its commits)
FILED_EVENTS = ("UserPromptSubmit", "Stop", "Notification", "PostToolUse")


def logged_event(e: object) -> LoggedEvent | None:
    """Return the event a line of the event log records, or None when it has none Shabash knows.

    e is a line of events.jsonl, and the events are LOGGED_EVENTS. It's read once here, so each comparison
    with it is checked against the set.
    """
    s = e.get("event") if isinstance(e, dict) else None
    return s if is_logged_event(s) else None


def is_logged_event(x: object) -> TypeGuard[LoggedEvent]:
    """Whether a value is one of the events the event log holds.

    The log is events.jsonl, and its events are LOGGED_EVENTS.
    """
    return isinstance(x, str) and x in LOGGED_EVENTS


# ---------- Words Shabash keeps for itself while it works ----------

# the team's guide for a PR's description in a repo (prbody.find_pr_guide): its own format file, or a GitHub PR template
PR_GUIDE_KINDS = ("format", "template")
# what waited to control Terminal until the person said Continue (srv_mac_permissions.allow_terminal_control): open a window,
# bring one to the front, run a playbook's command, or close: Done's own, which Continue sends again from the page, held
# so an older wait isn't run in its place
TERMINAL_WAITS = ("open", "focus", "run", "close")
# a change on the team's retro (mergedreads.read_merged_changes): a merged PR, or commits straight to the default branch
TEAM_CHANGE_KINDS = ("pr", "straight")

# ---------- A list's `Test:` lines (listchecks.tests_in) ----------

# who can try a check: Claude, you, your team, or one that takes a while of use before its day
TEST_KINDS = ("claude", "you", "team", "time")
# a check once it's tried
TEST_RESULTS = ("passed", "failed")


# what went wrong, after a failed Test line's ask (listchecks.tests_in splits the line there): no check's words hold it
PROBLEM = " · Problem: "


def is_test_result(x: object) -> TypeGuard[TestResult]:
    """Whether a value is a tried check's result: passed or failed.

    The results are TEST_RESULTS.
    """
    return isinstance(x, str) and x in TEST_RESULTS


# ---------- Setup, the launcher, the switches ----------

# Setup's screens, in order: each is answered with its own button, and Setup opens on the first one that isn't
# (shabash.config.json → "setup_answered"). When it ends, everything the person ticked works: What do
# you use? (history) ticks every agent, local and cloud, and its one Allow reads their history, adds their hooks and
# finds the programs; Programs (tools) shows only when one isn't found; Choose your repos (folders) also allows GitHub;
# Who merges? (merging) asks who merges PRs in the repos chosen there;
# Sign in carries gh's own sign-in when gh is signed out. After it, one guided screen for each ticked tool that needs a
# step, its Done greyed until Shabash sees the tool working: Codex's hooks trusted (trust), the
# person's own agent named and connected (other), Claude cloud sessions (cloud), Codex Cloud, Cursor's and Copilot's cloud agents (codexcloud, cursorcloud, copilotcloud: a PR of the
# person's agent adds Codex's line or Shabash's hooks file to a repo) and a server of the person's own (server), each after Sign in,
# since the cloud key is made with the account. The git question is Welcome's own buttons, so it adds no screen.
SETUP_STEPS = (
    "welcome",
    "history",
    "folders",
    "merging",
    "tools",
    "signin",
    "trust",
    "other",
    "cloud",
    "codexcloud",
    "cursorcloud",
    "copilotcloud",
    "server",
)
# each yes Shabash keeps (settingsfile.CONSENT): the history Allow, GitHub with Choose your repos, the hooks Allow adds,
# crash reports, and the rules map's Look
CONSENTS = ("history", "github", "hooks", "reports", "rules")
# the settings each cloud tick on Which agents do you use? is kept under (srv_setup.CLOUD_TICKS)
CLOUD_TICKS = ("cloud_sessions", "own_server", "codex_cloud_ticked", "cursor_cloud_ticked", "copilot_cloud_ticked")
# Setup's git question, asked by Welcome's buttons: kept as shabash.config.json "uses_git". No and Not
# sure say git's steps in plain words (choices.plain_git)
USES_GIT = ("yes", "no", "unsure")
# the cloud agents that run Shabash's hook from a hooks file in the repo (cloudhooktexts.repo_files, cloud_hook.CLOUD_AGENTS)
CLOUD_AGENTS = ("cursor", "copilot")
# the asks Setup leaves for later, where each is used, to keep Setup short: answered under the same
# keys in setup_answered, so one answered in Setup before is never asked again; the first not answered is shown once
# Setup is done (laterasks.js), tickets on Not started, the others on Threads
LATER_ASKS = ("tickets", "rules", "reports")
# Where work opens (Settings, shabash.config.json → "launcher"): a terminal, an editor (VS Code, Cursor, JetBrains), the clipboard, the Claude app,
# or one of the terminals that open in a folder by name (sessionroute.OTHER_TERMINALS, the last four).
LAUNCHERS = (
    "tmux",
    "iTerm",
    "Terminal",
    "vscode",
    "cursor",
    "jetbrains",
    "clipboard",
    "desktop",
    "Ghostty",
    "kitty",
    "WezTerm",
    "Warp",
)
# the launchers that type Claude Code's own command, so its flags reach it (the tidy chat's --disallowedTools); the Claude
# app, an editor's panel and the clipboard can't take one
TERMINAL_LAUNCHERS = ("tmux", "iTerm", "Terminal", "Ghostty", "kitty", "WezTerm", "Warp")
# what the page gets as its switches (team.read_team_switches), which the engine works out: team_company_off, the
# company's policy turned teams off
PAGE_SWITCHES = ("team_company_off",)

# ---------- a step on a thread's to-do list ----------

# what kind of thing a step is, from the person's side, in the classic words for updates (a bug fix, a performance
# issue), which are easier to skim, in the order that settles a
# step two fit; written on a line of its own under the step (checklist_text.parse_checklist); the drawer, the peek and /thread show it
STEP_KINDS: tuple[StepKind, ...] = (
    "Security",
    "Bug",
    "Performance",
    "UX issue",
    "Copy",
    "Feature",
    "Refactor",
    "Research",
)
# what happened to it, written beside its kind once it's ticked: Fixed and Done come with a Now line, the others a Why
STEP_RESULTS: tuple[StepResult, ...] = ("Fixed", "Done", "Answered", "Not a bug", "Not doing")

# ---------- a thread's record (threadlog's typed lines, threadrecord.fold_events; docs/THREAD-RECORD.md step 3)
# ----------

# how big the work is, said once with the asks: it sizes what a plan needs and what makes an ask done
THREAD_WORKS: tuple[ThreadWork, ...] = ("question", "fix", "change")
# the work a plan is for: a question's asks are answered by decisions
PLAN_WORKS: tuple[ThreadWork, ...] = ("fix", "change")
# whose a check is to run: only the agent's hold an ask's tick
CHECK_WHOSE: tuple[CheckWhose, ...] = ("agent", "you", "team")
# how an agent's check is run, said with its `run`: a test by its ID (tests/test_x.py::test_y), a CI job by its name, or
# a command. A check saved before these were asked has neither, and reads as a command whose run is its words
CHECK_WAYS: tuple[CheckWay, ...] = ("test", "ci", "command")
# where one outcome of a plan's How it works ends: what the person wants, held for them, or nothing happens
OUTCOME_KINDS: tuple[OutcomeKind, ...] = ("good", "held", "none")
# an ask, read from its thread's log each time: started or committed is progress, done has its agent checks passed
# since its last commit, rerun was done but for a result older than a commit, closed by a decision
ASK_STATES: tuple[AskState, ...] = ("todo", "progress", "done", "rerun", "closed")
# a check by its last result: rerun is a result older than its ask's last commit, or a pass with uncommitted changes
CHECK_STATES: tuple[CheckState, ...] = ("todo", "passed", "failed", "rerun", "closed")
# a check on a PR's receipt (receipt.build_receipt): ran after the branch's last change; ran, then the code changed; no run found;
# or no run found and not every agent's history read
RECEIPT_STATES: tuple[ReceiptState, ...] = ("ran", "changed", "missing", "unknown")
# how a receipt knows a check ran: the agent's history ran its prompt, the agent said so ("Checks done:"), or a mark on
# the PR (checkruns.runs_marked) says it was run or marked
RECEIPT_HOWS: tuple[ReceiptHow, ...] = ("history", "said", "run", "mark")
# what a line of the reads log did (reasons.KINDS has each one's words; one per function of reads.py's that makes it):
# looked for by name, read a file, read a folder's files, ran a program, checked a folder is ticked, listed a folder
READ_KINDS: tuple[ReadKind, ...] = ("look", "read", "folder", "run", "gate", "list")
# what a decision says of the ask or check it names: the first four end it ("Done": its work was live before the task),
# and "Not finished" opens an ask again
DECISION_RESULTS: tuple[DecisionResult, ...] = ("Answered", "Done", "Not a bug", "Not doing", "Not finished")
# what a plan's reader made of it (planread.said): every open ask restated and nothing named, something named it
# couldn't restate or a word it didn't know, or an answer not in its file's format (never counted as either)
READ_RESULTS: tuple[ReadResult, ...] = ("clear", "unclear", "none")
# why a reader named a place: it couldn't restate that ask, or met a word there it would have to guess
READ_WHYS: tuple[ReadWhy, ...] = ("restate", "word")
# the parts of a typed thread's list and plan a reader can name besides an ask: the list's spec lines (Problem, Success,
# Non-goal), a change's Design and Review Focus, a fix's Cause; and, in reads from before the checklist became the spec, a fix's Fix and the
# spec file's Testing
PLAN_PARTS: tuple[PlanPart, ...] = ("spec", "design", "focus", "cause", "fix", "testing")

# Each set by its name in web/types.d.ts (tools/gen_types.py), and in the Literal types below.
SETS = {
    "RowState": ROW_STATES,
    "OrchestratorDoing": ORCHESTRATOR_DOING,
    "Stage": STAGES,
    "ReviewStep": REVIEW_STEPS,
    "Track": TRACKS,
    "RowKind": ROW_KINDS,
    "ReviewKind": REVIEW_KINDS,
    "RowReason": ROW_REASONS,
    "ApprovedReason": APPROVED_REASONS,
    "GitWhoChoice": GIT_WHO_CHOICES,
    "MergeWhoChoice": MERGE_WHO_CHOICES,
    "BringInChoice": BRING_IN_CHOICES,
    "ThreadPrChoice": THREAD_PR_CHOICES,
    "RepoWhy": REPO_WHY,
    "GitLevel": GIT_LEVELS,
    "JobGit": JOB_GITS,
    "GitEnding": GIT_ENDINGS,
    "FinishMode": FINISH_MODES,
    "JobKind": JOB_KINDS,
    "ThreadStatus": THREAD_STATUSES,
    "DecisionKind": tuple(DECISION_STATES),
    "CompanyDecision": DECISION_STATES["projects"],
    "ThreadDecision": DECISION_STATES["threads"],
    "SessionDecision": DECISION_STATES["sessions"],
    "WorkDecision": DECISION_STATES["work"],
    "RunMode": RUN_MODES,
    "RunCadence": RUN_CADENCES,
    "DraftStatus": DRAFT_STATUSES,
    "SetupStep": SETUP_STEPS + LATER_ASKS,
    "Consent": CONSENTS,
    "CloudTick": CLOUD_TICKS,
    "UsesGit": USES_GIT,
    "CloudAgent": CLOUD_AGENTS,
    "LaterAsk": LATER_ASKS,
    "Launcher": LAUNCHERS,
    "PageSwitch": PAGE_SWITCHES,
    "StartKind": START_KINDS,
    "RunEnd": RUN_ENDS,
    "GithubDue": GITHUB_DUES,
    "FeedKind": FEED_KINDS,
    "SourceKind": SOURCE_KINDS,
    "SourceStatus": SOURCE_STATUSES,
    "SourceFixKind": SOURCE_FIXES,
    "LeftOutReason": LEFT_OUT_REASONS,
    "PageGithubDue": PAGE_GITHUB_DUES,
    "Agent": AGENTS,
    "RunsIn": RUNS_IN,
    "AiProvider": AI_PROVIDERS,
    "NightLine": NIGHT_LINES,
    "NightTurn": NIGHT_TURNS,
    "NightStage": NIGHT_STAGES,
    "SessionHead": SESSION_HEADS,
    "MigrationState": MIGRATION_STATES,
    "CopyState": COPY_STATES,
    "FolderState": FOLDER_STATES,
    "TestKind": TEST_KINDS,
    "TestResult": TEST_RESULTS,
    "GhPrState": GH_PR_STATES,
    "LoggedEvent": LOGGED_EVENTS,
    "PrGuideKind": PR_GUIDE_KINDS,
    "TerminalWaitKind": TERMINAL_WAITS,
    "TeamChangeKind": TEAM_CHANGE_KINDS,
    "TaskRoute": TASK_ROUTES,
    "StepKind": STEP_KINDS,
    "HelperState": HELPER_STATES,
    "StepResult": STEP_RESULTS,
    "DecisionResult": DECISION_RESULTS,
    "ThreadWork": THREAD_WORKS,
    "CheckWhose": CHECK_WHOSE,
    "CheckWay": CHECK_WAYS,
    "OutcomeKind": OUTCOME_KINDS,
    "AskState": ASK_STATES,
    "CheckState": CHECK_STATES,
    "ReceiptState": RECEIPT_STATES,
    "ReceiptHow": RECEIPT_HOWS,
    "ReadKind": READ_KINDS,
    "ReadResult": READ_RESULTS,
    "ReadWhy": READ_WHYS,
    "PlanPart": PLAN_PARTS,
    "KeyKind": KEY_KINDS,
}

if TYPE_CHECKING:
    # the same words as the constants above, for the type checker (tools/layout.py checks they match)
    from typing import Final, Literal, Union

    from typing_extensions import TypeGuard  # typing's own from 3.10

    StartKind = Literal["repo", "repos", "planning", "folder"]
    HelperState = Literal[
        "in",
        "no_claude",
        "refused",
        "unreadable",
        "theirs",
        "unapproved",
        "no_allow",
        "not_json",
        "fail_hook",
        "agent_left",
        "helper_left",
    ]
    RunEnd = Literal["ran", "not_started", "timed_out"]
    GithubDue = Literal["looked", "opened", "refreshed", "pushed", "turned", "ci_running"]
    FeedKind = Literal["opened", "draft", "failing", "merged", "branch", "pushed"]
    SourceKind = Literal["history", "git", "github", "setup"]
    LeftOutReason = Literal[
        "older",
        "no_changes",
        "deleted",
        "outside",
        "gone",
        "blocked",
        "unread",
        "branch_gone",
        "no_task",
        "open",
        "untitled",
    ]
    SourceStatus = Literal["reading", "done", "failed"]
    SourceFixKind = Literal["notice", "setup", "settings", "pane", "refresh"]
    PageGithubDue = Literal["looked", "opened"]
    Agent = Literal["claude", "codex", "cursor", "grok", "copilot", "goose", "opencode", "other"]
    RunsIn = Literal["terminal", "app", "editor", "cloud"]
    AiProvider = Literal["shabash", "key", "none", "cli", "api", "bedrock", "vertex", "ollama"]
    NightLine = Literal[
        "unknown-window",
        "not-terminal",
        "needs-ok",
        "asking",
        "background",
        "working",
        "untracked",
        "disagrees",
        "ready",
    ]
    NightTurn = Literal["ended", "working", "asking"]
    NightStage = Literal["send", "sent", "close"]
    SessionHead = Literal["pr-open", "unread", "gone", "not-in-main", "in-main", "no-pr"]
    MigrationState = Literal["applied", "changed", "unseen"]
    CopyState = Literal["own-folder", "in-use", "dirty", "unmerged", "spent-merged", "spent-closed"]
    FolderState = Literal["free-default", "free-no-thread", "free-mine", "free-finished", "taken", "unknown"]
    TestKind = Literal["claude", "you", "team", "time"]
    TestResult = Literal["passed", "failed"]
    GhPrState = Literal["OPEN", "CLOSED", "MERGED"]
    LoggedEvent = Literal["UserPromptSubmit", "Stop", "Notification", "Resumed", "Task", "SessionStart", "Pushed"]
    PrGuideKind = Literal["format", "template"]
    TerminalWaitKind = Literal["open", "focus", "run", "close"]
    TeamChangeKind = Literal["pr", "straight"]
    StepKind = Literal["Security", "Bug", "Performance", "UX issue", "Copy", "Feature", "Refactor", "Research"]
    StepResult = Literal["Fixed", "Done", "Answered", "Not a bug", "Not doing"]
    DecisionResult = Literal["Answered", "Done", "Not a bug", "Not doing", "Not finished"]
    ThreadWork = Literal["question", "fix", "change"]
    CheckWhose = Literal["agent", "you", "team"]
    CheckWay = Literal["test", "ci", "command"]
    OutcomeKind = Literal["good", "held", "none"]
    AskState = Literal["todo", "progress", "done", "rerun", "closed"]
    CheckState = Literal["todo", "passed", "failed", "rerun", "closed"]
    ReceiptState = Literal["ran", "changed", "missing", "unknown"]
    ReceiptHow = Literal["history", "said", "run", "mark"]
    ReadKind = Literal["look", "read", "folder", "run", "gate", "list"]
    ReadResult = Literal["clear", "unclear", "none"]
    ReadWhy = Literal["restate", "word"]
    PlanPart = Literal["spec", "design", "focus", "cause", "fix", "testing"]
    KeyKind = Literal["thread", "session", "leftover", "branch", "ticket", "key", "pr"]
    RowState = Literal["needs", "working", "review", "progress", "team", "quiet", "done"]
    OrchestratorDoing = Literal["working", "asking", "stopped"]
    Stage = Literal["todo", "build", "pr", "done"]
    ReviewStep = Literal["test", "merge", "merge-wait", "merge-after"]
    Track = Literal["code", "commit"]
    RowKind = Literal[
        "agent", "your-turn", "review", "team-review", "claim", "ask-review", "review-open", "local", "open-session"
    ]
    ReviewKind = Literal["review", "team-review", "review-open", "claim"]
    RowReason = Literal[
        "team-unclaimed",
        "team-asked",
        "review-requested",
        "draft",
        "draft-ci-failing",
        "ci-failing",
        "merge-conflicts",
        "changes-requested",
        "ci-running",
        "check-waiting",
        "sign-off-waiting",
        "approved-sign-off",
        "approved",
        "approved-behind",
        "approved-blocked",
        "ready-to-merge",
        "commented",
        "no-reviewer",
        "waiting-review",
        "merged",
        "agent-asks",
        "working",
        "claude-finished",
        "closed-mid-work",
        "left-mid-work",
        "local-changes",
        "leftover-files",
        "in-progress",
        "not-merged-default",
        "not-pushed",
        "not-merged",
        "pr-closed",
        "no-pr",
        "untouched",
        "not-finished",
        "left-unfinished",
        "reviewing",
        "turn-finished",
        "merged-todos-left",
        "pushed-todos-left",
        "unpushed-todos-left",
        "committed-not-pushed",
        "committed-pushed",
        "all-done",
        "all-done-pushed",
        "all-done-unpushed",
        "all-done-uncommitted",
        "all-done-merged",
        "all-done-finished",
        "all-done-proof",
        "chat-ended",
        "thread-has-pr",
        "background-running",
        "checks-to-try",
        "waits-for-date",
        "you-step",
        "git-step-yours",
        "git-step-blocked",
    ]
    ApprovedReason = Literal["approved-sign-off", "approved", "approved-behind", "approved-blocked"]
    GitWhoChoice = Literal["commit", "push", "pr", "all"]
    MergeWhoChoice = Literal["agent", "you"]
    BringInChoice = Literal["merge", "rebase"]
    ThreadPrChoice = Literal["feature", "main"]
    RepoWhy = Literal["you", "list", "fork", "access", "only_you", "others", "alone"]
    TaskRoute = Literal["main", "feature", "none"]
    GitLevel = Literal["hand", "local", "push", "pr"]
    JobGit = Literal["hand", "local", "push", "pr", "off"]
    GitEnding = Literal["hand", "local", "push", "pr", "automerge"]
    FinishMode = Literal["pr", "commit", "merge", "yours", "automerge", "push", "local", "hand"]
    JobKind = Literal[
        "start",
        "continue",
        "fix-ci",
        "address",
        "sync",
        "test",
        "make-pr",
        "commit",
        "review",
        "restore",
        "init",
        "repo-file",
        "merge",
        "pull",
        "steps",
        "question",
        "pr-shots",
    ]
    ThreadStatus = Literal["open", "quiet"]
    DecisionKind = Literal["projects", "threads", "sessions", "work"]
    CompanyDecision = Literal["archived"]
    ThreadDecision = Literal["archived", "open"]
    SessionDecision = Literal["done", "dismissed"]
    WorkDecision = Literal["dropped", "done", "kept", "started"]
    DecisionState = Union[CompanyDecision, ThreadDecision, SessionDecision, WorkDecision]
    RunMode = Literal["interactive", "background"]
    RunCadence = Literal["daily", "weekly", "manual"]
    DraftStatus = Literal["waiting", "approved", "dropped", "sent", "posted", "stale"]
    SetupStep = Literal[
        "welcome",
        "history",
        "folders",
        "merging",
        "tools",
        "signin",
        "trust",
        "other",
        "cloud",
        "codexcloud",
        "cursorcloud",
        "copilotcloud",
        "server",
        "tickets",
        "rules",
        "reports",
    ]
    Consent = Literal["history", "github", "hooks", "reports", "rules"]
    CloudTick = Literal[
        "cloud_sessions", "own_server", "codex_cloud_ticked", "cursor_cloud_ticked", "copilot_cloud_ticked"
    ]
    LaterAsk = Literal["tickets", "rules", "reports"]
    UsesGit = Literal["yes", "no", "unsure"]
    CloudAgent = Literal["cursor", "copilot"]
    Launcher = Literal[
        "tmux",
        "iTerm",
        "Terminal",
        "vscode",
        "cursor",
        "jetbrains",
        "clipboard",
        "desktop",
        "Ghostty",
        "kitty",
        "WezTerm",
        "Warp",
    ]
    PageSwitch = Literal["team_company_off"]
