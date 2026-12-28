"""Every line Shabash shows the person in their agent's chat.

They're kept in one place so each says the same kind of thing the same way.
A line says what Shabash did in a few words (shabash_line renders it as `◆ Shabash` in teal). A hold says more, under
it, as a card: what the person can do next, the link or fact they need, and where in the app the setting that made the
hold lives (PLACES, in the Workflow tab's own words, held equal to web/app/workflow.js by tests/test_chat_lines.py).
The agent is told the person saw the card (SHOWN), so it does what the hold asks without saying it again.

What the agent is told stays with each hold's code: these are only the person's words. Words with a {name} are filled
in with str.format by the one place that says them."""

from __future__ import annotations

# what goes under a hold's line, in this order
NEXT, LINK, SETTING = "Next", "Link", "Setting"

# told to the agent after a hold the person saw as a card (before_tool.refuse), so it neither restates nor rewords it
SHOWN = " The person sees this; don't restate it."  # 7 words on each hold (tests/words_world.BUDGET)


class Card(str):
    """A line with what goes under it.

    facts: each a label, NEXT or LINK, and its words. place: the PLACES key of the setting that made the hold, or "" to
    read it from the hold's rule, as shabash_line.add does."""

    facts: tuple[tuple[str, str], ...]
    place: str

    def __new__(cls, text: str, facts: tuple[tuple[str, str], ...] = (), place: str = "") -> Card:
        out = super().__new__(cls, text)
        out.facts, out.place = facts, place
        return out


def after(lead: str, line: str) -> Card:
    """A line led by a few words, keeping its card.

    line is a card or plain words; lead and ": " go before them, as "Held the merge: " goes before the PR's hold."""
    card = line if isinstance(line, Card) else Card(line)
    return Card(f"{lead}: {card}", card.facts, card.place)


# Holds: a step Shabash refused, said as what was held (here, and in the cloud hook, cloud/cloud_hook.mjs, held equal
# by tests/test_cloud_sends.py)
# a step made around gh, which any merge block turns on (mergeroutes)
MESSAGE_GIVEN = "Gave your agent your message"  # give_message.give: the person's words from a session's row
MESSAGE_FROM_ORCHESTRATOR = "Gave your agent a message from your orchestrator"  # and one that session sent
HELD_ROUTE = Card("Held a merge made around gh pr merge", place="step:merge")
HELD_OPENED = Card("Held a PR opened around gh pr create", place="step:merge")  # a PR opened through the API
HELD_MARKED_READY = Card("Held a PR marked ready around gh pr ready", place="step:merge")  # a mark-ready, the same
HELD_HISTORY = "Held a step that would write over GitHub's history"
HELD_CHOICE = "Held a git step that goes against your Merge or Rebase"  # historygate's R-bring-in-choice
HELD_PUSH = "Held the push: you merge PRs into that branch"  # pushgate
HELD_SIZE = "Held the PR: it's over the team's size"
HELD_YOURS = "Held a git step that's yours"  # past the person's Who does git (whogate)
HELD_SHORTCUT = "Held a commit that adds a known shortcut"  # qualitygate
HELD_PLAN = "Held an edit until its plan is saved"  # before_tool._plan_first
HELD_STEP = "Held a commit until one of its steps is started"  # before_tool._step_first
HELD_COMMIT_CHECKS = "Held the commit until this repo's checks pass"
HELD_KEY = "Held a commit with a key in it"
HELD_MERGE, HELD_READY = "Held the merge", "Held marking the PR ready"  # then ": " and what holds it
ADMIN = "--admin goes past GitHub's rules"  # after HELD_MERGE
CHECKS = "the PR's checks haven't passed"  # after HELD_MERGE or HELD_READY (mergegate)
NO_GH = "Shabash can't find gh"
NO_GH_NEXT = "Add gh's path in Shabash's Setup, under Find them"
GITHUB_OFF = "GitHub is off in Settings → Connections"
GITHUB_OFF_NEXT = "Turn GitHub on in Settings → Connections, or merge it yourself"
# mergestage: a merge the person makes, a PR whose branches can't be read, a base it can't place
YOURS = "{head} into {base} is yours to merge"
YOURS_NEXT = "Review the PR and merge it on GitHub"
UNREAD = "Shabash couldn't read the PR's branches"
NO_DEFAULT = "Shabash can't tell this repo's default branch"
NO_DEFAULT_NEXT = "Check the repo's GitHub address in Shabash's Settings"
# threadgate: a task's one branch, its PR's base, and an agent's push and PR
AGENT_PUSH_CHAT = "Held an agent's push: its chat does that"
AGENT_PR_CHAT = "Held an agent's PR: its chat opens it"
AGENT_PUSH = "Held an agent's push: the chat pushes its thread's branch"
AGENT_PR = "Held an agent's PR: the chat opens its thread's PR"
OTHER_BRANCH_NEW = "Held a commit on {branch}, another thread's branch: told Claude to make a new one"
OTHER_BRANCH_USE = "Held a commit on another thread's branch: told Claude to use {mine}"
OTHER_BRANCH = "Held a commit on another thread's branch"
NOT_ITS_BRANCH_USE = "Held a commit on {branch}, not this thread's branch: told Claude to use {mine}"
NOT_ITS_BRANCH = "Held a commit on {branch}, not this thread's branch"
AGENT_ON_DEFAULT = "Held an agent's commit on {default}: told it to make a branch of its own"
NO_DEFAULT_PR = "Held a PR for a thread into the default branch: Shabash can't tell which branch that is"
INTO_DEFAULT = "Held a PR into {base}: told Claude to open this thread's PR into {default}"
INTO_CHAT = "Held a PR into {base}: told Claude to open it into {chat}"
# holds whose rule is their whole story: said by the rule
HELD_BY_RULE = {
    "R-own-files": "Held an edit to Shabash's own settings: they're yours",
    "R-thread-files": "Held a hand edit to a thread's list, spec or plan: Shabash writes those",
    "R-settings-files": "Held an edit to Claude Code's settings in a chat Shabash opened",
    "R-docs-copy": "Held a write outside the docs copy this chat makes",
    "R-agent-folder": "Held an agent sent to work in this session's folder: it gets a worktree",
}

# Let through: what a merge passed
MERGE_ALLOWED = "Merge allowed: "  # then what it passed, joined by " · "

# Tasks: one named, filed, parked or closed, and its branch
STARTED = "Started a thread: {task}"
FILED = "Added to Backlog: {task}"
PARKED = "Moved {task} to Backlog"
CLOSING = "Closing {task} when this turn ends"
BRANCH_YOURS = "Named branch {name}, for you to make"
BRANCH_OFF = "Named branch {name}, off {chat}"
BRANCH_OFF_DEFAULT = "Named branch {name}, off the default branch"
OFFERED = "Showed Claude {n} open thread{s}, to ask if this message carries one on"

# Git: commits and PRs linked to their task
LINKED = "Linked {what} to {task}"
ONE_COMMIT, COMMITS = "commit {sha}", "{n} commits"  # LINKED's what
PR_LINKED = "Linked PR #{number} to {task}"
PR_INTO_CHAT = "Linked PR #{number} to {task}, into this chat's branch"
PR_INTO = "Linked PR #{number} to {task}, into {base}"
BROUGHT_ONE = "Claude brought its agent's work onto its thread's branch"
BROUGHT = "Claude brought {n} agents' work onto their threads' branches"

# Sends: what Shabash asked of the agent, as a message came in or a turn ended
SENT_NEXT = "Sent Claude on to its next step: "  # then the step
SENT_LATER = "Sent Claude on to the work it filed for later: {task}"
SENT_FIX = "Sent Claude back to fix: {what}"
SENT_LEFT = "Sent Claude back to finish or hand off the thread it left ({task})"
SENT_BRING = "Sent Claude back to bring its agents' work onto their threads' branches"
SENT_ASKS = "Sent Claude to check each of your asks in this chat was done"
SENT_MERGE = "Sent Claude to merge PR #{n}"
SENT_MERGE_WAIT = "Sent Claude to merge PR #{n} once its checks pass"
SENT_MERGES = "Sent Claude to merge PRs {nums}"
SENT_MERGE_ONE = "Sent Claude to merge PR {nums}"
NOTES_LEFT = {  # notes_left's kinds
    "behind": "Sent Claude back to merge the default branch in",
    "taken": "Sent Claude back to renumber a migration",
    "unapplied": "Sent Claude back to apply a merged migration",
}
ASKED_STOP_WAIT = "Asked Claude to stop what it left running before it waits on you"
ASKED_STOP = "Asked Claude to stop what it left running"
ASKED_AUDITS = "Asked your agent to run its plan's audits on what changed"
ASKED_CHECKS = "Asked your agent to do this work's checks"
ASKED_CAUSE = "Asked Claude to write down the cause before the fix"
ASKED_GIT = "Asked Claude to offer git and a GitHub repo for this folder"
GAVE_STEPS = "Gave Claude the steps for /{name}"
# macOS's popup about Claude Code, which people take for Shabash's (prompt_note.say_popup)
POPUP = "If macOS says a number like 2.1.337 wants to control Terminal, that's Claude Code. Don't Allow is fine."

# Where each setting that holds a step lives in the app, in the Workflow tab's words (web/app/workflow.js: WF_STEPS'
# names, WF_BLOCKS' and WF_RULES' says, MERGE_ROWS' groups), by its control (rulebook.Rule.control: block:<id>,
# pick:<merge key>, step:<step id>) or, for a switch two rows share, its rule's ID. A rule that's always on has none.
PLACES = {
    "block:plan-approval": "Workflow → Plan → Waits for your yes on each plan",
    "block:commit-checks": "Workflow → Commit → Checks to run first",
    "block:no-keys": "Workflow → Commit → Never commits a key",
    "block:no-shortcuts": "Workflow → Commit → Never adds a known shortcut",
    "block:own-branch": "Workflow → Commit → Commits only on its thread's own branch",
    "block:no-force-push": "Workflow → Push → Never force-pushes",
    "block:merge-or-rebase": "Workflow → Push → Updates its branch only the way you chose",
    "block:who-does-git": "Workflow → Push → Takes only the git steps you allow",
    "block:right-base": "Workflow → PR → Opens each PR into the right branch",
    "block:pr-size": "Workflow → PR → Keeps a PR to about the repo's size",
    "block:review-first": "Workflow → PR → Adds Claude's review before the PR is ready",
    "block:checks-before-merge": "Workflow → Merge → Require GitHub checks to pass",
    "block:thread-order": "Workflow → Merge → Merge threads in order",
    "block:teammate-approves": "Workflow → Merge → Require a teammate's approval",
    "block:main-checks": "Workflow → Merge → Checks to run first",
    "R-plan-first": "Workflow → Plan → Saves a plan before a big change",
    "R-step-first": "Workflow → Commit → Starts a step before each commit",
    "R-keep-going": "Workflow → Build → Continues to the next step on its list",
    "pick:merges": "Workflow → Merge → Who merges",  # where which branch it's about isn't known (pushgate)
    "pick:merge_feature": "Workflow → Merge → Into the feature branch → Who merges",
    "pick:merge_main": "Workflow → Merge → Into main → Who merges",
    "step:merge": "Workflow → Merge",
}
