"""Hold every rule Shabash gives a coding agent, and decide which of them are on.

Each rule is one record: how strict it is (its level), the moments it applies at, the one control the person
turns it on with, and where its words live today. A hold, a note and a guide page read the same rule, so
they can't disagree about it: a rule kept in three places gets said three ways, said too late (a PR size
first told once the branch is already over), or worded at the wrong level (a size limit worded like a safety
rule).

  P0  safety and the person's own choices: held, no way past for the agent; the only level worded "never"
  P1  how work ships: said at the earliest moment it can be met, held until the agent writes why it goes past
  P2  the craft: said at the moment the work touches it, never held, never sends the agent back at a turn's end

The higher level wins; a team can only make a rule stricter (repo_rules works the same way); the person's
own words in the chat beat a P1 or P2 rule, never a P0. A level says how strict a rule is once it runs; its
control says whether it runs at all. A Status is a fact the notes report (a list's path, how many steps are
done), not a rule.

Whether a rule is on is decided here and nowhere else: a rule the person turned off is never told to their
agent either. Rule.control names what the person turns it on with:

  block:<id>    a block added for the repo (blocks.IDS)
  switch:<key>  a switch in Settings or on Workflow (choices.CHOICES)
  repo:<key>    a yes or no for the repo, on (repochoices.get_choices), such as decisions in its PRs
  pick:merges   a merge is the person's in the repo (blocks.person_merges)
  always        nothing turns it off

  Due(choices).rule(id)   the rule's Yes where its control is on in the repo's choices
                          (repochoices.get_choices), else None; the hooks ask repotop.due(folder),
                          the Due of the repo a folder is in
  get_always_yes(id)      the Yes of a rule nothing turns off; raises for one with a control
  Yes.tell, Yes.refuse    its words to the agent (a Said): only a Yes makes them

So a number or a command kept for a rule can't say it: the words need the Yes, and only the control gives
one. A refusal and a note ask the same control, so a step is never held for what no note could have said.
Each opens with its level (write_rule_tag: the agent reads how strict a rule is before it reads the order).

`source` names where each rule's words live now. Imports only the standard library, kinds, flags and agents
(where each agent's hooks carry a note at an event it lacks) until a rule is asked for; the hooks carry a
copy (mac/build.sh).
"""

from __future__ import annotations

import agents  # where each agent's hooks carry a note at an event it lacks
from kinds import AGENTS  # the agents Shabash works with, in their one home
import flags
import levers
import re

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Mapping

LEVELS: tuple[str, ...] = ("P0", "P1", "P2")  # strictest first: a rule earlier here wins over one later

# What each level is, in the words its tag says (tag) and the guide's first page explains (standards/index.md).
LEVEL_WORDS: dict[str, str] = {"P0": "safety", "P1": "how work ships", "P2": "craft"}

# Each moment, and the hook event (or agent) that can say a rule then.
EVENT: dict[str, str] = {
    "chat_start": "SessionStart",
    "chat_resumed": "SessionStart",  # a chat compacted or resumed: the standing rules go again
    "prompt": "UserPromptSubmit",  # each message the person types, a bug reported or "done" said among them
    "command_typed": "UserPromptSubmit",  # /test, /pr, /merge, /archive (or Codex's $shabash-* skills)
    "list_made": "PostToolUse",  # the task's to-do list was just written
    "plan_written": "PostToolUse",  # the thread's spec or plan was saved
    "step_ticked": "PostToolUse",
    "file_edited": "PostToolUse",  # by kind of file: a migration, a strings file, a screen
    "diff_grows": "PostToolUse",  # the branch nears the team's PR size
    "command": "PreToolUse",  # a commit, push, PR or merge, or a read or edit of a guarded file
    "pushed": "PostToolUse",  # a push or PR sent to GitHub
    "tagged": "PostToolUse",  # right after a release tag the agent made
    "merged": "PostToolUse",  # right after a merge the agent made
    "turn_ends": "Stop",
    "agent_starts": "SubagentStart",
    "agent_stops": "SubagentStop",
    "review": "reviewer",  # the PR reviewer agent (shabash-pr-reviewer.md)
    "plan_read": "reader",  # the plan reader agent (shabash-plan-reader.md): save_plan's answer asks for it (planread)
}


def event_for(agent: str, moment: str) -> str | None:
    """Return the hook event that tells an agent a rule at a given moment, or None when it can't hear it."""
    ev = EVENT[moment]
    return agents.get_profile(agent).hook_fallback.get(ev, ev)


class _Frozen:
    """A record that can't be changed once it's made.

    It's as a frozen dataclass is, without loading dataclasses: the hooks load this module whenever a note or
    hold is said, and dataclasses added about 7 ms (27 ms cold) to each of those steps (ENGINEERING.md's
    exception for hook records).

    Setting a field after it's made raises, as frozen=True did.
    """

    __slots__ = ()

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"{type(self).__name__} is never changed once made")

    def _set(self, **fields: object) -> None:
        for name, value in fields.items():
            object.__setattr__(self, name, value)


ALWAYS = "always"  # the control of a rule nothing turns off


class Rule(_Frozen):
    """One rule."""

    __slots__ = ("id", "level", "moments", "says", "source", "held_by", "control", "agents")
    id: str
    level: str
    moments: tuple[str, ...]
    says: str
    source: str
    held_by: str
    control: tuple[str, ...]
    agents: tuple[str, ...]

    def __init__(
        self,
        id: str,  # stable, never built from its words: "E12" for a standard, "R-…" for the rest
        level: str,  # one of LEVELS
        moments: tuple[str, ...],  # keys of EVENT
        says: str,  # the rule in a few plain words (its full words: source)
        source: str,  # "module:NAME" where its words live today (a hook module, else a top-level one)
        held_by: str = "",  # the module whose held() refuses a step for it, if any
        control: tuple[str, ...] = (ALWAYS,),  # what turns it on (the module's doc); on when any of them is
        agents: tuple[str, ...] = AGENTS,  # the agents it's for
    ) -> None:
        self._set(id=id, level=level, moments=moments, says=says, source=source)
        self._set(held_by=held_by, control=control, agents=agents)


class Status(_Frozen):
    """A fact that a note reports to the agent, rather than a rule it has to follow.

    It has no level and no way past; checklist words in it stay fenced (note_text.fence).
    """

    __slots__ = ("id", "says", "source")
    id: str
    says: str
    source: str

    def __init__(self, id: str, says: str, source: str) -> None:
        self._set(id=id, says=says, source=source)


# One rule a line: id | level | moments | where its words live | the module that holds it | its control | its agents
# (all; hears, the agents whose hooks hear each of its moments, by their profiles (event_for); or those it's for:
# claude,codex) | the rule in a few words. A "-" is none. Data, read once when the module loads.
TABLE = """
R-settings-files | P0 | chat_start command | chatlock:REFUSED | chatlock | always | all | A chat Shabash opened never opens Claude Code's settings files
R-docs-copy | P0 | command | chatlock:COPY_ONLY | chatlock | always | all | A chat Shabash opens to write certain files writes only those files
R-own-files | P0 | command | before_tool:_choices_change | before_tool | always | all | Shabash's config is the person's
R-chat-records | P0 | command | before_tool:_choices_change | before_tool | always | all | The person's chat records stay
R-force-push | P0 | command | historygate:PUSH_REFUSED | historygate | block:no-force-push | all | No force-push: merge
R-rebase-pushed | P0 | command | historygate:REBASE_REFUSED | historygate | block:no-force-push | all | No rebase of pushed work
R-bring-in-choice | P0 | command | historygate:CHOSEN | historygate | block:merge-or-rebase | all | Merge or Rebase, as the person chose
R-merge-checks | P0 | command | mergegate:hold | mergegate | block:checks-before-merge | all | A PR merges once its checks pass
R-merge-admin | P0 | command | mergegate:ADMIN_REFUSED | mergegate | block:checks-before-merge | all | No merge past GitHub's rules with --admin
R-merge-routes | P0 | command | mergeroutes:REFUSED | mergeroutes | block:checks-before-merge block:review-first block:thread-order block:teammate-approves block:main-checks pick:merges | all | Merges and PRs go through gh
R-who-does-git | P0 | chat_start command | whogate:WHO | whogate | block:who-does-git | all | Who does git, as the person chose
R-merge-choices | P0 | command | mergestage:held | mergestage | pick:merges block:thread-order block:teammate-approves block:main-checks | all | Merges only where the person allows
R-push-merges | P0 | command | pushgate:held | pushgate | pick:merges | all | A push doesn't merge for the person
R-commit-checks | P0 | command | commitchecks:held | commitchecks | block:commit-checks | claude,codex,cursor,copilot,goose,opencode | The person's checks pass before a commit
R-main-checks | P0 | command | commitchecks:merge_held | commitchecks | block:main-checks | claude,codex,cursor,copilot,goose,opencode | The person's checks pass before a merge into main
R-cloud-list | P0 | chat_start | cloudhooktexts:HOOK_FILE | - | always | claude | A cloud session's list stays outside the repo
R-repo-never | P0 | list_made | repo_rules:never_told | - | switch:repo_rules | all | A repo's own never answers
E11 | P0 | file_edited command | standards:RULES | keygate | block:no-keys | all | Keys stay out of code and logs
R-pr-size | P1 | list_made plan_written diff_grows command | sizegate:refused | sizegate | block:pr-size | all | A PR is about the team's size; split what can be split
R-push-sandbox | P1 | list_made | work_note:PUSH_SANDBOX | - | switch:git_standards | claude | A push the sandbox stops runs with it off, the key left hidden
R-pr-base-current | P1 | command | gates:inflated_words | sizegate | block:pr-size | all | A PR's count is its own work: bring its base up first
R-one-branch | P1 | list_made agent_starts command | threadgate:held | threadgate | block:own-branch | all | One thread is one branch
R-right-base | P1 | list_made command | threadgate:held | threadgate | block:right-base | all | A PR goes into the branch its thread leaves from
R-agent-commits | P1 | command | threadgate:held | threadgate | block:own-branch | claude,codex | An agent sent for a thread with a branch doesn't commit on the default branch
R-agent-work | P1 | agent_starts agent_stops | agentwork:started | - | switch:git_standards | claude,codex | An agent commits in its folder; its chat merges it
R-agent-pushes | P1 | command | threadgate:held | threadgate | block:who-does-git | claude,codex | An agent's push and PR are its chat's
R-agent-folder | P1 | command | before_tool:_agent_folder | before_tool | always | all | A helper agent that can change files has a worktree of its own
R-thread-files | P1 | file_edited command | before_tool:THREAD_FILES_REFUSED | before_tool | always | all | A recorded thread's list, spec and plan are written by Shabash
R-plan-first | P1 | command | before_tool:_plan_first | before_tool | switch:design_checks | all | A change past 150 changed lines saves its plan before a tracked file changes
R-plan-approved | P1 | command | before_tool:_plan_first | before_tool | block:plan-approval | all | A thread's plan waits for the person's yes before its edits
R-step-first | P1 | command | before_tool:_step_first | before_tool | switch:design_checks | all | Each commit lands under a started step
R-merge-order | P1 | command | mergestage:after | mergestage | block:thread-order | all | A follow-up PR merges after the one it builds on
R-chat-branch-ready | P1 | command | chatmerge_gate:held | chatmerge_gate | block:thread-order | all | A chat's branch merges once its threads are in
R-merge-person | P0 | command | gates:WAITS | mergestage | block:teammate-approves | all | A PR into main waits for a person only when it needs one
R-pr-review | P1 | command review | mergegate:review_ask | mergegate | block:review-first | hears | A PR has its review part
R-name-task | P1 | prompt | work_note:task_note | - | always | all | Work is named as a thread with a list
R-ask-thread | P1 | prompt | work_note:ask_note | - | always | all | Ask which thread a message carries on
R-read-guides | P1 | prompt | prompt_note:repos_part | - | always | all | Read each repo's guides first
R-git-reminders | P1 | list_made | work_level:branch_rules | - | switch:git_standards | all | How work goes in git here, step by step
R-no-git | P1 | prompt | prompt_note:nogit_part | - | switch:git_standards | all | A folder without git: offer git and a private GitHub repo
R-thread-commands | P1 | command_typed | thread_cmd:build_note | - | always | all | The thread commands' steps
R-done-said | P1 | prompt | prompt_note:done_part | - | always | all | When the person says it's done
R-fix-cause | P1 | prompt step_ticked | fixcheck:fix_note | - | switch:design_checks | all | See a bug's cause before fixing
R-repo-ships | P1 | list_made file_edited | repo_rules:ship_tail | - | switch:repo_rules | all | How this repo ships
R-branch-current | P1 | list_made step_ticked turn_ends | taskbranch:keep_current_now | - | switch:git_standards | all | Merge the base in
R-notes-back | P1 | turn_ends | notes_left:at_stop | - | always | all | A note the turn went past is sent back once
R-stop-jobs | P1 | step_ticked turn_ends | cleanup_ask:clean_up | - | always | all | Stop what you started
R-merge-agents | P1 | turn_ends | stop_sends:merge_agents | - | switch:keep_going | claude,codex | Agents' work joins the thread
R-asks-done | P1 | turn_ends | design_checks:asks_at_stop | - | switch:keep_going | all | Each thing asked was done
R-keep-going | P1 | turn_ends | stop_sends:keep_going | - | switch:keep_going | all | Carry on with the list
R-work-copies | P1 | merged | gitwho:AFTER_MERGE | - | switch:git_standards | all | Remove a merged branch's work copies and the branch
R-pr-receipt | P1 | pushed | pr_receipt:main | - | switch:pr_receipts | all | PRs carry Shabash's receipt
R-issue-key | P1 | pushed | issuenote:linked_note | - | always | all | A linked chat's PRs name its issue
R-checks-change | P1 | pushed turn_ends | checks_note:_told | - | always | all | Do the thread's and the repo's checks in this chat
R-checks-release | P1 | tagged | checks_note:_told | - | always | all | Do the release checks at the tag
R-issue-ask | P2 | pushed | issuenote:ask | - | always | all | A chat's agent suggests its issue
R-day-chat | P1 | prompt | day_start:moving_on_note | - | always | claude | Start of day answers its questions
R-early-commit | P1 | pushed | after_tool:early | - | always | all | Commit once the list's steps are done
R-pr-decisions | P1 | pushed | thread_moments:DECIDED | - | repo:decisions | all | A PR lists its thread's decisions
R-record-true | P1 | pushed | thread_moments:after_commit | - | always | all | A thread's record says what was built
R-migration-applied | P1 | file_edited turn_ends | after_tool:migration_moment | - | switch:repo_rules | all | Apply a migration with it
R-new-shortcuts | P1 | command | qualitygate:held | qualitygate | block:no-shortcuts | all | A commit adds no known shortcut
R-waits-end | P2 | command | fixcheck:wait_note | - | switch:design_checks | all | A background wait has a limit
R-wait-own | P2 | command | waitcheck:own_note | - | always | all | A wait watches its own process, never other sessions'
R-share-load | P2 | command | loadcheck:share_note | - | always | all | Heavy jobs take turns on the Mac's shared lock
R-lean-chat | P2 | prompt | prompt_note:lookups_part | - | always | all | Broad searches and screenshot checks in a subagent, short tool output
"""


def _none(cell: str) -> str:
    """A table cell, "" for "-"."""
    return "" if cell == "-" else cell


def _agents_of(who: str, moments: tuple[str, ...]) -> tuple[str, ...]:
    """A rule's agents cell as the agents it's for.

    "all" is every agent, "hears" those whose hooks hear each of its moments (event_for: the PR review's moment is the
    reviewer agent, which only some agents run), anything else the ids it lists.
    """
    if who == "hears":
        return tuple(a for a in AGENTS if all(event_for(a, m) is not None for m in moments))
    return AGENTS if who == "all" else tuple(who.split(","))


def parse_rules(table: str) -> tuple[Rule, ...]:
    """TABLE's lines as records."""
    out = []
    for line in table.strip().splitlines():
        id, level, moments, source, held, control, who, says = (c.strip() for c in line.split(" | "))
        out.append(
            Rule(
                id,
                level,
                tuple(moments.split()),
                says,
                source,
                _none(held),
                tuple(control.split()),
                _agents_of(who, tuple(moments.split())),
            )
        )
    return tuple(out)


RULES = parse_rules(TABLE)

# What an agent is told of each rule that can refuse a step, before it refuses one: the rules a line is for | the git
# level it needs | its words, said once a chat where one of them is on (hold_words.py on the Mac; the cloud hook's HOLDS
# is this, held equal by tests/test_cloud_git_rules.py). A line that needs "push" or "pr" is about GitHub: it's said where
# the agent takes git that far and the repo is on GitHub, since elsewhere the step can't happen; one that needs "local"
# is about making a commit or a branch, and is said where the agent may; "-" is said anywhere.
# A {name} is filled from the repo's choices, and a line whose value is empty there says nothing. A rule nothing turns
# off has none: it guards Shabash's own files and the person's records, and a chat where the person chose nothing is
# told nothing more
HOLDS = """
R-who-does-git | - | {who}
R-merge-choices R-push-merges | - | Leave merging into {theirs} to the person, by a push too.
R-commit-checks | - | Run {checks} after your last edit and before each commit.{runs}
R-main-checks | pr | Run {checks_main} before you merge a PR into the default branch.{runs}
E11 | - | No keys, tokens or passwords in commits.
R-force-push R-rebase-pushed | push | No force-push, or rebase of commits already on GitHub.
R-bring-in-choice | local | Bring the default branch in by {bring_in}.
R-merge-checks R-merge-admin | pr | Merge a PR once its checks pass on GitHub, naming the commit they passed on (`--match-head-commit`), never with `--admin`.
R-merge-routes | pr | Open and merge PRs with `gh pr` only.
R-merge-person | pr | A teammate approves a PR before it merges into the default branch.
R-one-branch | local | Each thread has its own branch, made before its first commit.
R-agent-commits | local | Agents you send commit on branches of their own.
R-agent-pushes | push | Agents you send don't push or open PRs.
R-new-shortcuts | - | No new loose any, cast, dropped error or sleep in commits.
R-right-base | pr | A thread's PR goes into its chat's branch, or the default branch if it stands alone.
R-pr-size R-pr-base-current | push | Keep a PR's changed lines under {size}: plan where bigger work splits.
R-pr-review | pr | Put `## Review` in a PR before it's marked ready or merged.
R-merge-order R-chat-branch-ready | pr | A PR merges once its list is done and the threads before it are in.
R-plan-approved | - | Save each thread's plan with `save_plan` before you change a tracked file and show it to the person; once they say yes, call `approve_plan`.
R-plan-first | - | Call `save_plan` before a thread passes {plan} changed lines.
R-step-first | - | Call `start_ask` before a step's commit.
"""


def read_holds() -> tuple[tuple[tuple[str, ...], str, str], ...]:
    """List each refusal's words, with the rules it's for and how far the agent must take git for it.

    They're HOLDS's lines: ((the rules each is for), the git level it needs or "", its words).
    """
    cut = (line.split(" | ", 2) for line in HOLDS.strip().splitlines())
    return tuple((tuple(ids.split()), "" if needs == "-" else needs, words) for ids, needs, words in cut)


# The rules a cloud session's hook (cloud/cloud_hook.mjs) holds or says: the holds it tells (its HOLDS, this file's
# HOLDS lines for these rules) and its notes and sends (its RULE_LEVELS and the prompt note). The rest need what the
# cloud doesn't have: a thread record, which only the Mac keeps (plan-approval, own-branch, right-base, thread-order, an agent's push;
# none is sent to the cloud), the Mac's own files (a repo's rules, PR receipts: choices' cloud "none"), or a step only
# the Mac's hooks take (Plan before coding's stop, Auto-continue's other sends). tests/test_cloud_git_rules.py holds the hook
# to it
CLOUD = frozenset(
    """
R-who-does-git R-merge-choices R-push-merges R-commit-checks R-main-checks E11 R-force-push R-rebase-pushed
R-bring-in-choice R-merge-checks R-merge-admin R-merge-routes R-merge-person R-new-shortcuts R-pr-size R-pr-base-current
R-pr-review R-name-task R-git-reminders R-keep-going R-cloud-list
""".split()
)
# each cloud a person can set up in Setup, by its agent (agents.py's cloud names it): Claude's, and the person's own
# servers, run the whole hook; Cursor's and Copilot's cloud agents run its holds alone, with no note or send at a
# prompt or a stop (cloud_hook.main's agent); Codex Cloud runs no hooks at all
CLOUD_RUNS: dict[str, tuple[str, ...]] = {
    "claude": ("holds", "notes"),
    "server": ("holds", "notes"),
    "cursor": ("holds",),
    "copilot": ("holds",),
    "codex": (),
}
# the rules an agent's hooks hold only on a Mac, read from a record Shabash keeps there as each step ends (hook_steps
# keeps Cursor's, whose transcript says no step's result): its cloud agent keeps no such record, so they don't hold there
MAC_ONLY: dict[str, tuple[str, ...]] = {"cursor": ("R-commit-checks", "R-main-checks")}


def in_cloud(id: str, place: str) -> bool:
    """Whether a rule applies in a session running in a given cloud.

    It holds, or is said, there (place is CLOUD_RUNS' key) when it's one CLOUD has, of the kind the place's hook
    runs, for its agent (a server runs Claude Code's hook).
    """
    r = next((r for r in list_rules() if r.id == id), None)
    if r is None or id not in CLOUD:
        return False
    agent = "claude" if place == "server" else place
    return (
        ("holds" if r.held_by else "notes") in CLOUD_RUNS[place]
        and agent in r.agents
        and id not in MAC_ONLY.get(agent, ())
    )


# The standards (standards/*.md), by id; their words live in the guide's pages (standards_text.PAGES). review.md's
# rules (E37 to E46) bind the reviewer agent; the rest are said when the plan is written or the work touches them.
_STD = {
    "P1": "E2 E7 E9 E10 E12 E15 E21 E23 E37 E38 E39 E40 E41 E42 E43 E44 E45 E46 E53 E54 E58",
    "P2": "E1 E3 E4 E5 E6 E8 E13 E14 E16 E17 E18 E19 E20 E22 E24 E25 E26 E27 E28 E29 E30 E31 E32 E33 E34 E35 E36 "
    "E47 E48 E49 E50 E51 E52 E55 E56 E57 "
    "E59 E60 E61 E62 E63 E64 E65 E66 E67 E68 E69 E70 E71 E72 E73 E74 E75 "
    "E76 E77 E78 E79 E80 E81",
}
_REVIEW = {f"E{n}" for n in range(37, 47)}


def _standard(id: str, level: str) -> Rule:
    review = id in _REVIEW
    moments = ("review",) if review else ("plan_written", "file_edited")
    return Rule(
        id, level, moments, "", "standards:RULES", "", ("switch:design_checks",), ("claude",) if review else AGENTS
    )


STANDARDS = tuple(_standard(i, lv) for lv, ids in _STD.items() for i in ids.split())

STATUS = (
    Status("S-list", "This work's list, how many steps are done and the next one", "work_note:work_context"),
    Status("S-stage", "Where the row stands: in progress, in review, its PR", "nextmove:say_row_state"),
    Status("S-task", "This session's thread and its id", "work_note:task_note"),
    Status("S-threads", "The repo's open threads, most recently active first", "work_note:ask_note"),
    Status("S-branch", "This thread's branch, when it isn't the one checked out", "chat_branch:task_branch_note"),
)


def list_rules() -> tuple[Rule, ...]:
    """Every rule: the notes' and holds', then the standards'."""
    return RULES + STANDARDS


BY_ID: dict[str, Rule] = {r.id: r for r in list_rules()}


SHABASH = "Shabash: "  # how a note opened before it said its level: the tag takes its place (tag)


def _tag(level: str) -> str:
    return f"Shabash ({level}, {LEVEL_WORDS[level]}): "


def write_rule_tag(rule: Rule) -> str:
    """Return the words a refusal or note opens with: who says it and how strict the rule is.

    For example, "Shabash (P1, how work ships): ".
    """
    return _tag(rule.level)


TAGS = tuple(_tag(level) for level in LEVEL_WORDS)  # every level's tag: what a Stop send opens with (turns.person_turn)


class Said(str):
    """The words of a refusal or note as the agent is told them, carrying the rule they're for.

    They open with their rule's level (write_rule_tag), and the rule is .rule.

    A gate returns one for each refusal, so its type names the rule: a plain string returned in its place fails mypy
    (lint). Words that open with "Shabash: " have the tag in its place, so it's said once.
    """

    rule: Rule

    def __new__(cls, rule: Rule, words: str) -> Said:
        said = super().__new__(
            cls, write_rule_tag(rule) + (words[len(SHABASH) :] if words.startswith(SHABASH) else words)
        )
        said.rule = rule
        return said

    def again(self, words: str) -> Said:
        """These words in place of its own, for the same rule: what's said was already decided."""
        return Said(self.rule, words)


class Yes(_Frozen):
    """A rule that's on for the person, here: the one thing its words are made from.

    Only Due.rule and get_always_yes give one."""

    __slots__ = ("rule",)
    rule: Rule

    def __init__(self, rule: Rule) -> None:
        self._set(rule=rule)

    def tell(self, words: str) -> Said:
        """Words a note tells an agent for this rule."""
        return Said(self.rule, words)

    def refuse(self, words: str) -> Said:
        """Return the words that refuse a step for this rule, opening with how strict it is.

        It's the same Said as a note's, so each level is worded in one place for both.
        """
        return Said(self.rule, words)


class Due:
    """Which rules are on, by the person's choices for each repo a step or a note is about.

    The choices are repochoices.get_choices'. A rule is on when one of their repos has the control on, since one
    command can merge in several.

    With none, only the rules a switch turns on and those nothing turns off. A control is read once here, however many
    rules ask it.
    """

    def __init__(self, *choices: Mapping[str, object]) -> None:
        self._repos = choices
        self._asked: dict[str, bool] = {}

    def rule(self, id: str) -> Yes | None:
        """The rule's Yes, or None where its control is off. An id the rulebook doesn't have raises KeyError."""
        rule = BY_ID[id]
        return Yes(rule) if any(self._on(c) for c in rule.control) else None

    def _on(self, control: str) -> bool:
        if control not in self._asked:
            self._asked[control] = self._read(control)
        return self._asked[control]

    def _read(self, control: str) -> bool:
        kind, _, key = control.partition(":")
        if kind == "block":
            return any(isinstance(b, list) and key in b for b in (c.get("blocks") for c in self._repos))
        if kind == "switch":
            return flags.person_on(key)
        if kind == "repo":
            return any(c.get(key) is True for c in self._repos)
        if control == "pick:merges":
            import blocks  # lazy: start-up

            return any(blocks.person_merges(c) for c in self._repos)
        if control == ALWAYS:
            return True
        raise ValueError(f"no control {control}")


def get_always_yes(id: str) -> Yes:
    """The Yes of a rule nothing turns off; ValueError for one that has a control, which Due asks."""
    rule = BY_ID[id]
    if rule.control != (ALWAYS,):
        raise ValueError(f"{id} is on only with {' or '.join(rule.control)}: ask repotop.due() or Due")
    return Yes(rule)


def reason_given(label: str, text: str) -> bool:
    """Whether text has a line of its own that starts with the label and gives a long enough reason.

    It's a line of its own, `<label>: <why>`, with the why at least levers.REASON_CHARS long, quotes and spaces at its
    ends not counted: the size's `Over the size:` (sizegate.passes), an agent's `Same folder:` (before_tool).
    """
    lines = re.finditer(rf"^{re.escape(label)}: ([^\n]*)", text, re.M)
    return any(len(m.group(1).strip().strip("'\"").strip()) >= levers.REASON_CHARS for m in lines)
