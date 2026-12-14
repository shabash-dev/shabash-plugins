"""The thread commands: /test, /pr, /merge and /archive typed in a chat (docs/THREAD-COMMANDS.md): a
thread's whole life runs from slash commands, each doing every step a careful person would. The command's own file
says almost nothing; this hook hands Claude, with the prompt, the chat's thread, the facts about it worked out here,
what isn't ready yet for this command, and the command's steps. The facts are code, not a note asking Claude to go and
look (E13): a step Claude would skip can't be skipped when the answer is already in front of it.

  which()       the command a prompt runs, only when the command's file is Shabash's (its MARK), so a person's own
                /test is never taken for ours
  text()        a command's files as each agent reads them (agents.Profile.command_files): a Markdown file, or
                Codex's skill folder
  facts()       the thread (by the chat's own marks), its list, and git in the chat's folder
  missing()     what isn't ready for this command, from the facts
  note()        what Claude is told

Hook-only: the standard library and the modules beside it. Git runs in the chat's folder only when it's one the
person ticked (CLAUDE.md rule 1), each call with a time limit."""

from __future__ import annotations

import agents, gitwho, json, os, re, reads
from kinds import AGENTS
from base import tests_way  # how Claude is told to run tests: the guide's testing page
from standards import MARK_RUN

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Dict, List, Optional, Tuple, TypedDict

    from kinds import TestKind, TestResult
    from records_carried import ListFile, PrGuide

    Check = Tuple[str, Optional[TestResult], TestKind]  # a `Test:` line: what it asks, its result if tried, whose

    class Facts(TypedDict, total=False):
        """What a thread command is told: the thread (prompt_note.command_part), its list (list_facts) and its
        folder in git (git_facts); a fact not read is left out."""

        task: str
        id: str
        nowhere: bool  # a folder with no place Shabash knows: its list and git can't be read
        chat: str  # the chat's own branch, which the thread's PR goes into
        merge_yours: bool  # merging its PR is the person's (blocks.agent_merges, for the branch it goes into)
        review: bool  # the person added the review-first block for its repo (R-pr-review's yes, as the hold reads it)
        pr_doc: Optional[PrGuide]  # the repo's PR template (prbody.find)
        jobs: List[str]  # background jobs still running (archive)
        helper: bool  # the chat saves with Shabash's helper (prompt_note.recorded_chat)
        other_way: str  # how it names its thread if it has no tools after all (work_note.other_way)
        recorded: bool  # its thread is typed: its files are written from its record (threadfiles.recorded)
        ran: str  # how a check's run is marked for a recorded thread (check_runs.MARK)
        written: Optional[str]  # the PR description Shabash wrote from its record (threadpr.write_pr)
        copies: Optional[List[Tuple[str, Optional[str]]]]  # the repo's work copies and their branches (linked_copies)
        # list_facts
        list: Optional[str]
        done: int
        total: int
        you: List[str]
        kinds: Dict[str, int]
        tests: List[Check]
        # git_facts
        root: str
        remotes: List[Tuple[str, str]]  # (remote, its GitHub repo)
        github: Optional[str]  # the repo Shabash reads its PRs in
        branch: str
        default: str
        behind: int
        ahead: int
        unpushed: Optional[int]  # None: no upstream yet
        uncommitted: int
        # the prompt hook's
        on_github: bool  # the repo has GitHub to push to and open PRs in (gitwho.on_github)


NAMES = ("test", "pr", "merge", "archive")  # the commands, in the order of a thread's life
MARK = "<!-- shabash:thread-command:{} -->"  # in each command's file: what makes a command Shabash's
GIT_SECONDS = 3  # each git call's limit: a slash command waits on these once, not on every prompt
ROW_MARK = "<!-- shabash:open-row -->"  # /thread's (and /thread's) mark: the hook opens the app, nothing else
# where each agent reads its own commands, from its profile (agents.Profile.commands_dir): Cursor's
# typed /<name> (cursor.com/changelog/1-6), Codex's skills typed $shabash-<name> (learn.chatgpt.com/docs/build-skills);
# Claude Code's, with none there, is in its own folder
DIRS = {a: d for a in AGENTS if (d := agents.get_profile(a).commands_dir)}
# what's said first when no answer came: Shabash is silent in a folder the person didn't tick (whose_chat.ours)
NOT_TICKED = "either this folder isn't ticked in Shabash (Settings → Access → Project folders) or "
# Cursor's prompt hook can't add to what the agent reads (cursor.com/docs/agent/hooks): its copy says to take a first
# step, and the hook's answer to that step carries the note (prompt_note.command_note)
CURSOR_FIRST = (
    "Start by running `git status` in this folder. Shabash's hook answers that step with this chat's thread, its facts "
    "and the steps for /{}: follow them. If no answer comes, " + NOT_TICKED + "the hook isn't running: say so in one "
    "line, and that Setup in the Shabash app turns the hook on."
)
# what a skill says when Shabash's hook didn't answer: Codex skips new hooks until they're trusted
# (learn.chatgpt.com/docs/hooks: "Non-managed hooks must be reviewed and trusted before they run"), so it names
# where they're trusted before Setup
SKILL_NO_HOOK = (
    NOT_TICKED
    + "Shabash's hook isn't running: say so in one line, and how to turn it on. Codex runs Shabash's hooks only once "
    f"they're trusted. {agents.get_profile('codex').trust_said()} If Shabash's hooks aren't listed there, Setup in the Shabash app adds them."
)
# a skill's text, for every agent that reads the skills folder: Codex's prompt hook hands the note over with the message;
# Cursor's, which reads the folder too, with the answer to a first step
SKILL_FIRST = (
    "Shabash's hook gives you this chat's thread, its facts and the steps for this command with this message. If they "
    "aren't there, run `git status` in this folder first: the hook answers that step with them. If neither brings "
    "them, " + SKILL_NO_HOOK
)
# the thread skill's: its hook answers the prompt itself, so reading this means the hook didn't
SKILL_THREAD = (
    "Shabash's hook opens this chat's threads in the Shabash app when this skill is typed, and says where each one "
    "stands. If you are reading this, " + SKILL_NO_HOOK
)
# beside a skill's SKILL.md: Codex runs it only when it's typed, never on its own (learn.chatgpt.com/docs/build-skills)
SKILL_POLICY = "# Shabash's skill: Codex runs it only when you type it\npolicy:\n  allow_implicit_invocation: false\n"


def mark(name: str) -> str:
    # not a shortcut: /thread are one command under two names, with its own mark (row_link.open_row)
    return ROW_MARK if name in ("thread", "shabash") else MARK.format(name)


def names(agent: str, name: str) -> tuple[str, ...]:
    """The names Shabash's /name goes in under in this agent, in the order tried (agents.Profile.command_names): the
    first one free is used. /thread only ever under the first."""
    got = tuple(x.format(name) for x in agents.get_profile(agent).command_names)
    return got[:1] if name == "thread" else got


def commands_dir(agent: str) -> str:
    """The folder this agent reads its commands from: Codex's and Cursor's own, else Claude Code's (flags.claude_dir)."""
    if agent in DIRS:
        return os.path.expanduser(DIRS[agent])
    import flags

    return os.path.join(flags.claude_dir(), "commands")


def text(src: str, name: str, agent: str, word: str) -> tuple[str, ...]:
    """A command's files as this agent reads them, in its profile's command_files order, from Claude Code's file (src)
    of Shabash's /name going in as `word` (names()). A file with front matter is written in the agent's form (TEXT);
    one without is the same for every agent that reads Markdown."""
    head, _, body = src[4:].partition("\n---\n") if src.startswith("---\n") else ("", "", src)
    return TEXT[agent](src, head, body, name, word)


def _description(head: str) -> str:
    return "".join(x + "\n" for x in head.splitlines() if x.startswith("description:"))


def _as_is(src: str, _head: str, _body: str, _name: str, _word: str) -> tuple[str, ...]:
    return (src,)  # Claude Code's own: the file as it is


def _skill(_src: str, head: str, _body: str, name: str, word: str) -> tuple[str, ...]:
    # front matter as YAML reads it: the description quoted (it has colons in it), and the skill run only when it's
    # typed, which Cursor reads here (cursor.com/docs/context/skills) and Codex in SKILL_POLICY's file
    said = _description(head).partition(":")[2].strip()
    # its own words (SKILL_THREAD), not the command file's: Codex types it as $shabash-thread and trusts hooks first.
    # not a shortcut: /thread's answer stops the prompt; the four need the note handed over, as in _first_step
    first = mark(name) + "\n" + (SKILL_FIRST if name in NAMES else SKILL_THREAD) + "\n"
    skill = f"---\nname: {word}\ndescription: {json.dumps(said)}\ndisable-model-invocation: true\n---\n{first}"
    return (skill, SKILL_POLICY)


def _skill_only(src: str, head: str, body: str, name: str, word: str) -> tuple[str, ...]:
    # Copilot's: the same SKILL.md, whose disable-model-invocation keeps it to being typed; it reads no openai.yaml
    return _skill(src, head, body, name, word)[:1]


def _first_step(_src: str, _head: str, body: str, name: str, _word: str) -> tuple[str, ...]:
    # not a shortcut: /thread's answer stops the prompt, which Cursor's hook can do; the four need the note handed over
    return (mark(name) + "\n" + CURSOR_FIRST.format(name) + "\n" if name in NAMES else body,)


# each agent's form of a command's files, keyed by every one of AGENTS: Claude Code's as it is; Codex's a skill (its
# SKILL.md, then the file that keeps it to being typed); Cursor's has no front matter (its docs show plain Markdown),
# and the four thread commands say to take a first step; Grok Build's are Claude Code's ({}.md with its front matter)
TEXT = {
    "claude": _as_is,
    "codex": _skill,
    "cursor": _first_step,
    "grok": _as_is,
    "copilot": _skill_only,
    "goose": _skill_only,
    "opencode": _skill_only,
}


def paths(agent: str, word: str, d: str | None = None) -> list[str]:
    """The files of the command `word` in this agent's commands folder (d, else commands_dir), the marked one first."""
    root = d or commands_dir(agent)
    return [os.path.join(root, f.format(word)) for f in agents.get_profile(agent).command_files]


def entry(agent: str, word: str, d: str | None = None) -> str:
    """What holds the name `word` in this agent's commands folder: the command's file, or its skill's folder."""
    return os.path.join(d or commands_dir(agent), agents.get_profile(agent).command_files[0].format(word).split("/")[0])


def ours(agent: str, word: str, name: str, d: str | None = None) -> bool | None:
    """Whether `word` in this agent's commands folder (d, else commands_dir) is Shabash's /name: True; False for
    someone else's (a file without the mark, or a folder of that name without the command's marked file); None when
    the name is free. A skill's folder that is a link is the person's (their dotfiles), whatever is in it: Shabash never
    makes one. Raises OSError for a file that's there and can't be read, or in a folder that can't be opened: the
    caller leaves it alone."""
    top, main = entry(agent, word, d), paths(agent, word, d)[0]
    held, cmd = reads.at(top, "hooks"), reads.at(main, "hooks")
    if top != main and held.islink():
        return False  # a skill's folder that's a link: the person's own, never written into or emptied
    if not held.there(top):
        held.looked()
        return None
    if not (cmd.there() and cmd.isfile()):
        return False  # a folder of the person's own of that name
    with cmd.open_text(encoding="utf-8") as fh:  # whether it carries Shabash's mark
        return mark(name) in fh.read()


def typed_as(prompt: object, agent: str, among: tuple[str, ...], d: str | None = None) -> str | None:
    """Which of Shabash's commands (among) the prompt types, as this agent types them (`/pr`, `$shabash-pr`), or None.
    It counts only when that name in the agent's commands folder (d, else commands_dir), or in a folder of another
    agent's that it also reads (agents.Profile.reads_commands_of), is Shabash's. That other folder is read only when
    the person ticked that agent in Setup or Shabash wrote into it (CLAUDE.md rule 1)."""
    import flags

    p = str(prompt or "").strip()
    prof = agents.get_profile(agent)
    first = p.split(None, 1)[0] if p.startswith(prof.typed) else ""
    if not first:
        return None  # not a command typed in this agent: no folder is read
    word = first[len(prof.typed) :].split(":")[-1]  # a plugin's `/threads:pr` is `pr`
    also = tuple(a for a in prof.reads_commands_of if a in flags.picked_agents() or flags.wrote_into(a))
    for a in (agent,) + also:
        for n in among:
            if word in names(a, n):
                try:
                    if ours(a, word, n, d if a == agent else None):
                        return n
                except OSError:  # a file that can't be read: not one Shabash can vouch for
                    continue
    return None


def which(prompt: object, agent: str, d: str | None = None) -> str | None:
    """The thread command a prompt runs, or None. The prompt is the command's file's text (it carries the mark) or the
    command as typed (typed_as), which counts only when that name is Shabash's."""
    p = str(prompt or "")
    for n in NAMES:
        if mark(n) in p:
            return n
    return typed_as(p, agent, NAMES, d)


def _git(git: str, cwd: str, *args: str) -> str | None:
    """git's output in cwd, or None when it fails or runs past its limit. Recorded as git, its subcommand and cwd
    (reads.record_run)."""
    import flags

    r = flags.ask_git(cwd, *args, why="git", timeout=GIT_SECONDS, git=git)
    return r.stdout.strip() if r is not None and r.returncode == 0 else None


def git_facts(git: str, cwd: str, default: str | None, github: str | None = None) -> Facts:
    """The chat's folder in git: its branch, commits ahead of and behind the default branch on GitHub, commits not
    pushed, uncommitted files, and its remotes on GitHub with the repo Shabash reads its PRs in (github: the engine's
    answer, ghrepo_read.github_repo), so the steps' gh commands name that repo (gh_words). A fact git couldn't give is left
    out, never guessed."""
    out: Facts = {}
    root = _git(git, cwd, "rev-parse", "--show-toplevel")
    if root:
        out["root"] = root  # the repo, where its PR template is (prbody.find)
    remotes = _git(git, cwd, "remote", "-v")  # "<name>\t<url> (fetch)", a line each for fetch and push
    if remotes is not None:
        import ghrepo  # here, not at the top: the prompt hook loads this file for every prompt

        fetch = [x.split() for x in remotes.splitlines() if x.endswith("(fetch)")]
        slugs = [(x[0], ghrepo.parse_github(x[1])) for x in fetch if len(x) == 3]
        out["remotes"], out["github"] = [(n, slug) for n, slug in slugs if slug], github
    branch = _git(git, cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if branch:
        out["branch"] = branch
    if default:
        out["default"] = default
        ab = _git(git, cwd, "rev-list", "--left-right", "--count", f"origin/{default}...HEAD")
        if ab and re.fullmatch(r"\d+\s+\d+", ab):
            behind, ahead = (int(x) for x in ab.split())
            out["behind"], out["ahead"] = behind, ahead
    up = _git(git, cwd, "rev-list", "--count", "@{upstream}..HEAD")
    out["unpushed"] = int(up) if up and up.isdigit() else None  # None: the branch has no upstream yet
    st = _git(git, cwd, "status", "--porcelain")
    if st is not None:
        out["uncommitted"] = len([x for x in st.splitlines() if x.strip()])
    return out


def list_facts(c: ListFile | None) -> Facts:
    """The thread's list: steps done of total, the person's open steps, and its checks as listread.read_file parsed
    them from its `Test:` lines under Testing: (what it asks, "passed" | "failed" | None for not tried, whose it is)."""
    import checklist_text, listprogress  # lazily, as the facts are read

    items = c["items"] if c else []
    # the person's steps: a recorded thread's questions by their flag, else `You:` steps (listprogress.is_yours)
    theirs = [bool(c and listprogress.is_yours(c, i)) for i in items]
    steps = [i for i, t in zip(items, theirs) if not t]
    out: Facts = {
        "list": c["path"] if c else None,
        "done": sum(1 for i in steps if i["done"]),
        "total": len(steps),
        "you": [i["text"] for i, t in zip(items, theirs) if t and not i["done"]],
        "kinds": checklist_text.kinds_done(items),  # what kinds of work the steps done were
        "tests": [(t["text"], t.get("result"), t["kind"]) for t in (c.get("tests") or [] if c else [])],
    }
    return out


def missing(name: str, f: Facts, agent: str = "claude") -> list[str]:
    """What isn't ready for this command, in plain words; [] when nothing. Any command may still run: Claude asks.
    A command it names is named as this agent types it (/test, $shabash-test): the agent says these to the person."""
    out: list[str] = []
    on_default = f.get("branch") and f.get("branch") == f.get("default")
    if name in ("pr", "merge"):
        if f.get("total") and f["done"] < f["total"]:
            out.append(f"{f['total'] - f['done']} of its {f['total']} steps aren't ticked")
        if f.get("you"):
            out.append(f"{len(f['you'])} step(s) wait on the person")
        if not f.get("tests"):
            out.append(f"it has no tests yet ({typed('test', agent) or as_typed('test', agent)} writes them)")
        else:
            open_ = [k for _, r, k in f["tests"] if r != "passed"]
            yours = sum(1 for k in open_ if k != "claude")
            if open_:
                out.append(
                    f"{len(open_)} of its {len(f['tests'])} tests haven't passed"
                    + (f" ({yours} of them the person's)" if yours else "")
                )
        if on_default:
            out.append(f"this chat is on {f['default']}, not on a branch of its own")
    if name == "test" and f.get("ahead") == 0 and not f.get("uncommitted"):
        out.append("it has no changes of its own yet")
    if name == "archive":
        if f.get("unpushed"):
            out.append(f"{f['unpushed']} commit(s) aren't on GitHub and would be lost")
        if f.get("uncommitted"):
            out.append(f"{f['uncommitted']} file(s) have uncommitted changes that would be lost")
        if f.get("jobs"):
            out.append(f"{len(f['jobs'])} background job(s) from this chat are still running")
    return out


def said_as(prompt: object, agent: str, name: str) -> str:
    """Shabash's /name as this prompt typed it (`$shabash-pr` in Codex, `/thread-pr`), else as it's typed in this agent
    (typed()), else under its own name (as_typed): what the note calls the command, so the agent names it to the
    person as they know it."""
    first = str(prompt or "").strip().split(None, 1)[:1]
    if first and typed_as(first[0], agent, (name,)):
        return first[0]
    return typed(name, agent) or as_typed(name, agent)


def as_typed(name: str, agent: str) -> str:
    """Shabash's /name as this agent types it under its own name (`/test`, `$shabash-test`), installed or not."""
    return agents.get_profile(agent).typed + names(agent, name)[0]


def typed(name: str, agent: str) -> str | None:
    """How the person types Shabash's /name in this agent: `/pr`, `/thread-pr` beside a /pr of the person's own, or
    Codex's `$shabash-pr` (names()); None when none of Shabash's is there (the command isn't installed)."""
    for word in names(agent, name):
        try:
            if ours(agent, word, name):
                return agents.get_profile(agent).typed + word
        except OSError:  # there and unreadable: not one Shabash can say is its own
            continue
    return None


LAYOUT = "{layout}"  # where /pr's step takes the PR description's layout (prbody.write_pr_prompt)
TESTS = "{tests}"  # where a step says how to run the tests: the guide's testing page (base.tests_way)
# where a step says how a check's run is marked: MARK_RUN, or the facts' `ran`, which for a recorded thread are the
# marker Shabash records its result by (check_runs.MARK), since its `Test:` lines are Shabash's to write
RAN = "{ran}"


def bring_in_words(short: bool = False) -> str:
    """How /pr brings the default branch in before its push, by the person's Merge or Rebase (choices.value): a
    rebase while the branch has never been pushed, a merge once it has; never a force-push."""
    import choices

    if choices.value("bring_in") == "rebase":
        return (
            "bring the default branch into this branch: rebase onto it while this branch hasn't been pushed, merge it "
            "in once it has, so nothing is force-pushed"
        )
    if short:  # a recorded thread's /pr (the facts' `written`): the same step in fewer words
        return "merge the default branch in (never rebase, so nothing is force-pushed)"
    return "merge the default branch into this branch (merge rather than rebase, so nothing is force-pushed)"


# the branch still checked out in a folder that isn't a work copy (the repo's own folder): git won't delete a branch
# checked out anywhere, and that folder is never removed. Left there, the folder falls behind the default
# branch and new chats in it would read as that thread's
OWN_FOLDER = (
    " If the branch is still checked out in a folder that isn't a work copy (the repo's own folder: `git worktree "
    "list` shows each), switch that folder to the default branch when `git status` there shows nothing uncommitted, "
    "then delete the branch; with changes there, leave that folder and its branch as they are and tell the person "
    "the folder, the branch and the files."
)
AFTER = "{after_merge}"  # where /merge's step says to remove the merged branch's work copies and delete it


def after_merge(copies: list[tuple[str, str | None]] | None, branch: str | None) -> str:
    """gitwho.AFTER_MERGE, for /merge's step, unless git showed no work copy of the repo (copies, the facts' own:
    chat_place.linked_copies) on the chat folder's branch, the one the merge takes in: never to clean up what isn't
    there, and then only its last part, deleting the merged branch (gitwho.DELETE_MERGED). Said whole when the branch
    isn't known or git couldn't say, as before this was read."""
    due = copies is None or not branch or any(b == branch for _, b in copies)
    return (gitwho.AFTER_MERGE if due else gitwho.DELETE_MERGED) + " "


# /archive's steps on GitHub, left out in a repo with no GitHub (gitwho.on_github), whose thread has no PR or branch
# there: its PR closed, and its branches deleted there as well as here
ARCHIVE_PR = "Close the thread's open PR with a comment that it was archived (`gh pr close{pr} --comment`). "
ARCHIVE_ON_GITHUB = " on GitHub (`git push origin --delete <branch>`) and"
# /merge's steps up to its merge, whoever merges
TO_MERGE = (
    "With no PR yet, or one that's still a draft, do everything /pr does first.{review} Then `git fetch`, merge the default branch in again, fix "
    "conflicts and run the tests {tests}: it may have moved. Wait for the PR's checks (`gh pr checks{pr} --watch`)"
)
# /merge where that merge is the person's (the facts' merge_yours): mergestage holds one of Claude's
MERGE_YOURS = (
    TO_MERGE + ". Merging this PR is the person's, so don't merge it: once its checks pass, "
    "tell them it's ready, with its link and the command to run (`gh pr merge{pr}`), and stop there."
)
# each command's steps, as docs/THREAD-COMMANDS.md gives them; the words Claude acts on. {create} and {pr} follow `gh pr
# create` and the other `gh pr` verbs: "" where gh's own pick of a repo is the one Shabash reads, else the words that name
# it (ghrepo.gh_pr_words), filled in by gh_words()
STEPS = {
    "test": (
        "Read the thread's checks: its `Test:` lines in its spec and plan (`<list>.spec.md` and `<list>.plan.md`, next "
        "to its list) when it has them, else under its steps or `## Testing` on its list. With none, write them first from its goal "
        "and its diff, one per line: `Test: …` for what you can check (commands, tests, the page in a browser) in the "
        "plan, `Test (you): …` for what only the person can in the spec's `## Testing` part, or both under the list's "
        "`## Testing` when it has no spec. Run the tests and lint for the changed code {tests}. "
        f"Run each check you can. {RAN} Say what showed each. Ask the person each of theirs, one at a time, and "
        "mark it the same way with `· by you`. Each failure becomes a step on the list, said rather than retried quietly."
    ),
    "pr": (
        "`git fetch`, then {bring_in}, fix conflicts, "
        "and ask the person when one touches someone else's change and what they meant isn't clear. Commit what's "
        "this thread's; name files that aren't and leave them. After the merge, run the tests and lint {tests}, and each of the "
        f"thread's `Test:` lines you can. {RAN}{{review}} Push the "
        "branch and open the PR with `gh pr create{create}`{base}, its title the thread's name. {layout} After those: the thread's "
        "spec (`<list>.spec.md`, when it has one) in a `<details>` fold, each part of its plan (`<list>.plan.md`; a "
        "spec with no plan file holds its own) in a fold of its own with its boxes as they stand. If the branch has an open PR "
        "already, update that one, and once the thread's steps are ticked and its review is in, mark a draft ready (`gh pr "
        "ready{pr}`): a draft Done opened has these parts, or the template's headings, to fill."
    ),
    "merge": (
        TO_MERGE + ": a "
        "merge with one failing or running is held. Merge with `gh pr merge{pr} --match-head-commit <the commit they passed on>` "
        "(`gh pr view{pr} --json headRefOid -q .headRefOid`) using the method the repo allows, pull the "
        "default branch. " + AFTER + "Then delete the branch on GitHub, and stop what this chat "
        "left running. Tell the person it's merged with the PR's link: the thread moves to "
        "Done."
    ),
    "archive": (
        "Stop what this chat left running (each background job with TaskStop) and check each is down. "
        + ARCHIVE_PR
        + "Delete only this thread's branches,"
        + ARCHIVE_ON_GITHUB
        + " here, and remove its work copies "
        "(`git worktree remove`); not the default branch or another thread's." + OWN_FOLDER + " Then archive "
        "the thread: write its name, a line `id: <its id>` and a line `close` as the chat's task file."
    ),
}

# a recorded thread's steps where they differ (threadfiles.recorded: the facts' `recorded`): Shabash writes its list,
# spec and plan from the helper's calls and refuses an edit of them (before_tool._thread_files), so its checks come
# from save_plan, the person's results are theirs to give in the app, and a failure is a new ask
LISTED = "a step on the list"  # what a found problem becomes, on an old thread's list
ASKED = "an ask (save_task with the thread's `id` and `asks`)"  # and on a recorded thread's
RECORDED_STEPS = {
    "test": (
        "Read the thread's checks: the ones its plan saved (`<list>.plan.md`, which Shabash writes from save_plan), "
        "if it has one. Run the tests and lint for the changed code {tests}. "
        f"Run each check you can. {RAN} Say what showed each. Ask the person to try each of theirs, one at a time: "
        f"its result is theirs to give in Shabash, never yours to write. Each failure becomes {ASKED}, said rather "
        "than retried quietly."
    ),
    # the description is Shabash's, from the record (prbody.write_pr_prompt's written file): the spec and plan aren't
    # copied in
    "pr": (
        "`git fetch`, then {bring_in}, fixing conflicts and asking the person where one touches someone else's change. "
        "Commit what's this thread's; name files that aren't and leave them.{review} Run the tests and lint "
        "{tests}, and your checks with ` # SHABASH_CHECK=<its ID>` after each. Push the branch and open the PR with "
        "`gh pr create{create}`{base}, its title the thread's name. {layout}"
    ),
}


def gh_words(f: Facts) -> dict[str, str]:
    """The words after `gh pr create` ("create") and the other `gh pr` verbs ("pr") in the steps, naming the thread's
    PR in the repo Shabash reads (f's "github", the engine's answer) when gh left to itself could pick another (a fork,
    or a second remote): "" otherwise."""
    words = {"create": "", "pr": ""}
    if f.get("branch") and isinstance(f.get("remotes"), list):  # remotes: read from git here; not read, nothing added
        import ghrepo  # here, not at the top: the prompt hook loads this file for every prompt

        for k in words:
            words[k] = ghrepo.gh_pr_words(f["remotes"], f.get("github"), f["branch"], create=k == "create")
    return words


REVIEW = "{review}"  # where a step's words take the review, with the PR review chosen (review_step)
BASE = "{base}"  # where /pr's step says the branch its PR goes into: the chat's own branch, when the thread has one
REVIEWER = "shabash-pr-reviewer"  # the agent Setup writes into Claude Code's agents folder (hooks_own_agents.REVIEWER)


def review_run(lst: str | None = None) -> str:
    """How Claude runs the review, said once for /pr, /merge and mergegate's refusal: the reviewer agent, the review
    page it reads, the guide's first page (which wins where it disagrees: E37), the thread's spec and plan and the person's messages (asks.py, written by the hook before this) when
    its list (lst) is known, and the sections of its repo's docs the plan read, ticked for PR (docs_read), so it checks the work is what was asked,
    and its `## Review` part in the PR's description."""
    import listindex, standards, threaddocs

    first = standards.guide(listindex.ROOT)
    page = standards.shown(os.path.join(os.path.dirname(first), "review.md"))
    import asks

    doc = (
        f", the thread's spec `{standards.shown(threaddocs.doc_path(lst))}` and plan "
        f"`{standards.shown(threaddocs.plan_path(lst))}`, and what the person asked in its chats "
        f"`{standards.shown(asks.name_asks_file(lst))}`"
        if lst
        else ""
    )
    read = docs_read(lst, "pr")
    if read:  # the repo's own docs the plan read, ticked for PR: the branch checked against their words (cited_docs)
        doc += f", and the sections of this repo's docs its plan read, to check the branch against their words: {read}"
    return (
        f"start the `{REVIEWER}` agent (the Agent tool, subagent_type `{REVIEWER}`), telling it the branch, the "
        f"default branch, the review page `{page}`, the guide's first page `{standards.shown(first)}`{doc}, and wait "
        f"for it. It commits its own fixes: after it, run the tests and "
        f"lint again {tests_way()}. Put the `## Review` part it returns in the PR's description as it returned it, in place "
        "of any older one"
    )


def review_short(lst: str | None) -> str:
    """/pr's review for a recorded thread whose description Shabash wrote (the facts' `written`): the reviewer by
    name with what it reads, since its own file says what it does with them, runs the tests after each fix and returns
    the `## Review` part, which prbody.write_pr_prompt's words put in that description. Of the thread's files: its list,
    which is its product spec, an older thread's spec file where it still has one, its plan and its asks."""
    import asks, listindex, own, standards, threaddocs

    first = standards.guide(listindex.ROOT)
    files = [os.path.join(os.path.dirname(first), "review.md"), first]
    spec = [threaddocs.doc_path(lst)] if lst and own.exists(threaddocs.doc_path(lst)) else []
    files += [lst, *spec, threaddocs.plan_path(lst), asks.name_asks_file(lst)] if lst else []
    read = docs_read(lst, "pr")
    return (
        f" Before the push, start the `{REVIEWER}` agent with the branch, the default branch and "
        + ", ".join(f"`{standards.shown(x)}`" for x in files)
        + (f", and these sections of this repo's docs: {read}" if read else "")
        + ", and wait for it."
    )


def docs_read(lst: str | None, step: str) -> str:
    """The sections of the thread's repo's docs its plan read, ticked for step, as a note names them; "" with none
    (docsread.read_for)."""
    if not lst:
        return ""
    import docsread

    return docsread.said(docsread.read_for(lst, step))


def review_step(name: str, agent: str = "claude", lst: str | None = None, held: bool = False) -> str:
    """Return the review step in /pr's and /merge's steps when the person added the review-first block.

    held is that block for the thread's repo, which prompt_note reads as the hold does, by R-pr-review's yes in the
    chat's folder. A fresh agent cleans the branch to the team's guidelines and the review page, and the PR's
    description carries what it did. mergegate holds `gh pr ready` and `gh pr merge` while that part is missing under
    that same block, so a draft PR opened by Done is reviewed too. Only Claude Code has the agent (Setup writes it
    into its agents folder).
    """
    if name not in ("pr", "merge") or agent != "claude" or not held:  # Claude Code only
        return ""
    if name == "pr":
        return f" Before the push, review the branch: {review_run(lst)}."
    return f" With a PR whose description has no `## Review` part, {review_run(lst)}, before anything below."


def _cannot_run(name: str, f: Facts, cmd: str) -> str | None:
    """Return the note for a command that can't run on this chat's thread here, or None when it can.

    It can't with no thread named, with the chat's folder on no branch of a known repo, or for /pr and /merge in a
    repo with no GitHub remote.
    """
    if not f.get("id"):
        # a chat whose agent saves with Shabash's helper (prompt_note.recorded_chat) names it with the call
        how = "with save_task (its `work` and `asks`)" if f.get("helper") else "(the chat's task file)"
        return (
            f"Shabash: {cmd} works on this chat's thread, and this chat hasn't named one. Name its task first {how}, "
            f"then run it again.{f.get('other_way', '')} Don't mention this note."
        )
    if f.get("nowhere"):
        return (
            f"Shabash: {cmd} works on this chat's thread, \"{f.get('task')}\" (id `{f['id']}`), but this chat's folder "
            "isn't on a branch of a repo Shabash knows (a checkout with no branch, or a folder not ticked in Setup), so "
            "its list and git can't be read here. Tell the person that in one line: switch this folder to the thread's "
            "branch (`git switch <branch>`), or run it from the repo itself. Do nothing else. Don't mention this note."
        )
    if f.get("on_github") is False and name in ("pr", "merge"):
        return (
            f"Shabash: {cmd} pushes the thread's branch and opens or merges its PR on GitHub, and this repo has no "
            "GitHub remote, so there's no branch to push and no PR. Tell the person that in one line: here a thread's "
            "branch is merged into its chat's branch, or the default branch, on this Mac. Do nothing else. Don't "
            "mention this note."
        )
    return None


def _git_said(f: Facts) -> str:
    """Return the thread's branch, how far it is from the default branch and what isn't pushed or committed."""
    return "; ".join(
        x
        for x in [
            f"branch `{f['branch']}`" if f.get("branch") else "",
            f"{f['ahead']} commit(s) ahead of and {f['behind']} behind origin/{f['default']}" if "ahead" in f else "",
            "no upstream yet" if f.get("unpushed") is None else f"{f['unpushed']} commit(s) not pushed",
            f"{f['uncommitted']} uncommitted file(s)" if f.get("uncommitted") else "",
            f"background jobs still running: {', '.join(f['jobs'])}" if f.get("jobs") else "",
        ]
        if x
    )


def _facts_said(f: Facts, git: str) -> str:
    """Return the thread's facts as the note says them: its list, steps done, checks and git.

    With the description Shabash wrote, which holds the list, steps and checks, only its name and git.
    """
    if f.get("written"):
        return f'the thread "{f.get("task")}": {git}.'
    import checklist_text, levers  # lazily, as the note is made: a check's words, cut as the note says them

    def whose(k: str | None) -> str:
        return "" if k == "claude" else " (the person's)"

    def shown(t: str) -> str:
        return checklist_text.shorten_text(t, levers.CHECK_SAID_MAX)

    tests = ", ".join(f"{r or 'not tried'}{whose(k)}: {shown(t)}" for t, r, k in f.get("tests") or []) or "none"
    kinds = ", ".join(f"{n} {k}" for k, n in (f.get("kinds") or {}).items())
    kinds = f" ({kinds})" if kinds else ""
    return (
        f'the thread "{f.get("task")}" (id `{f["id"]}`), its list `{f.get("list")}`: {f.get("done", 0)} of '
        f"{f.get('total', 0)} steps done{kinds}; tests: {tests}; {git}."
    )


def _steps_said(name: str, f: Facts, agent: str) -> str:
    """Return the command's steps with the thread's gh commands, review, PR layout and checks filled in.

    The gh commands name the repo Shabash reads; the review is there only with the review-first block; the PR's
    description is in the one layout every PR Shabash opens has. /test adds the sections of the repo's docs its plan
    read, for the work to be checked against their words.
    """
    import prbody

    gh = gh_words(f)
    review = review_step(name, agent, f.get("list"), bool(f.get("review")))
    if review and f.get("written"):
        review = review_short(f.get("list"))
    # /pr's short steps only with the description Shabash wrote: with the repo's own template, or a write that
    # failed, a recorded thread's /pr keeps its folds and its open PR's update
    short = f.get("recorded") and (name != "pr" or f.get("written"))
    steps = (RECORDED_STEPS.get(name) if short else None) or STEPS[name]
    if name == "merge" and f.get("merge_yours"):
        steps = MERGE_YOURS
    if f.get("on_github") is False:  # /archive in a repo with no GitHub: nothing of the thread's is there
        steps = steps.replace(ARCHIVE_PR, "").replace(ARCHIVE_ON_GITHUB, "")
    steps = (
        steps.replace("{create}", gh["create"])
        .replace("{pr}", gh["pr"])
        .replace(REVIEW, review)
        .replace(LAYOUT, prbody.write_pr_prompt(f.get("pr_doc"), f.get("written"), reviewed=bool(review)))
        .replace(TESTS, tests_way())
        .replace("{bring_in}", bring_in_words(bool(f.get("written"))))
        .replace(AFTER, after_merge(f.get("copies"), f.get("branch")) if AFTER in steps else "")
        .replace(BASE, f" into this chat's branch (`--base {f['chat']}`)" if f.get("chat") else "")
        .replace(RAN, f.get("ran") or MARK_RUN)
    )
    read = docs_read(f.get("list"), "test") if name == "test" else ""
    if read:
        steps += (
            f" Check the work against the words of each section of this repo's docs its plan read: {read}. Each "
            f"place it doesn't follow them becomes {ASKED if f.get('recorded') else LISTED}."
        )
    return steps


def note(name: str, f: Facts, said: str | None = None, agent: str = "claude") -> str:
    """Return what the agent is told with the command: the thread and its facts, what isn't ready, and the steps.

    said is the command as the person typed it (said_as), `/name` when not given. agent is the chat's, which names
    the commands the agent tells the person about as that agent types them (missing).
    """
    cmd = said or "/" + name
    cannot = _cannot_run(name, f, cmd)
    if cannot is not None:
        return cannot
    facts = _facts_said(f, _git_said(f))
    gaps = missing(name, f, agent)
    ask = (
        f" Not ready for {cmd}: {'; '.join(gaps)}. Say so to the person in one line each and ask once whether to "
        "go ahead; do nothing until they answer, and stop if they say no."
        if gaps
        else ""
    )
    steps = _steps_said(name, f, agent)
    if f.get("written"):  # what the facts and the description already hold isn't said again
        return (
            f"Shabash: the person ran {cmd} on {facts}{ask} The steps, in order: {steps} If the person does git here, "
            "show each command instead of running it. Say what each step did, a line each. Don't mention this note."
        )
    return (
        f"Shabash: the person ran {cmd} on {facts}{ask} The steps, in order: {steps} Where the person does "
        "git themselves (this repo's git notes say so), show each git and gh command instead of running it. When "
        "done, say what each step did in a line each. Don't mention this note."
    )
