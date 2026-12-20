"""Define in one table every choice that changes what the agent is told or held to.

It's the one place for every choice (docs/SETTINGS.md §4.10), so Setup, Settings, every hook and the tests
can read the same definition.

Each choice says its key in the file that keeps it, its values in order, its default in a settings file a
new person's Setup wrote (marked opt_in: settingsfile.new_settings) and in one from before that mark, a team
repo's default where it differs, the layers that set it today (docs/SETTINGS.md §4.2) and what the cloud
follows of it. Which modules read each choice isn't kept here: no test could keep that list true without
reading the source, so it would go stale; `git grep` finds them until they read resolve_choices().

resolve_choices() says, from the table, what applies in one repo for one agent in one place, each answer
with where it came from. It's made of the parts below it (git_level, read_merge_choices, read_choice), which
the hooks call for the one answer each needs, so a hook and resolve_choices() can't disagree. Today's
readers move onto them one group at a time, each move changing nothing (tests/test_choices.py checks them
against gitwho's and flags' own readers): the hooks read them, and so do a job's text, a row's finish, Open
its PR and Pull (srv_job_asked, finish, review, bringmain).

Product numbers stay in levers.py and closed sets of values in kinds.py. Imports agents, flags, gitwho,
kinds and levers, and blocks, gates and repochoices where they're asked, so a hook can import it: the hooks
carry a copy of each and of this (mac/build.sh).
"""

from __future__ import annotations

import agents, flags, gitwho, kinds, levers

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Iterable, Literal, Mapping, TypedDict, Union

    # where a choice is set, strongest first (docs/SETTINGS.md §4.2); today none of these is set by safety or company
    Layer = Literal["team", "person", "repo", "default"]
    # the file that keeps a choice: shabash.config.json, repo-choices.json (repochoices), the repo's .shabash/rules.json
    Home = Literal["settings", "repo-choices", "team-rules"]
    # what the cloud hook follows of it: sealed with the person's choices (cloudchoices.choices_body), the repo's file
    # read in the session, or nothing
    Cloud = Literal["sealed", "repo", "none"]
    Value = Union[bool, str, int, None]
    from kinds import GitLevel
    from records_settings import RepoChoicesRepo

    # where an answer came from: saved by the person, read from the old key a choice replaced, a default (a team
    # repo's own where it differs), the team's .shabash/rules.json, the repo's choices on this Mac, Claude Code's
    # permissions capping it, or not followed here (in the cloud, for this agent)
    Source = Literal[
        "person",
        "old key",
        "default",
        "team default",
        "team file",
        "team file unread",
        "repo",
        "permissions",
        "not here",
    ]

    class Merges(TypedDict):
        """Which pull requests the agent merges itself, and whether that's known yet.

        Whether Claude merges a thread's PR into its chat's branch (thread) and a chat's branch into main (main),
        whether that one ends in a PR left for review (review), and whether its end is known (gitwho.merges_chosen).
        """

        thread: bool
        main: bool
        review: bool
        known: bool

    class Resolved(TypedDict):
        """Every choice that applies in one repo, for one agent, on the Mac or in the cloud.

        It holds each choice's value (CHOICES), how far Claude takes git (None with the git standard off), the
        merges, and where each came from (by key, git_level and merges too). In the cloud, what it doesn't follow is
        None, said "not here" (resolve_choices).
        """

        git_standards: bool
        repo_rules: bool | None
        design_checks: bool | None
        pr_receipts: bool | None
        keep_going: bool
        pr_review: bool | None
        git_who: str | None
        bring_in: str
        thread_prs: str | None
        checks: list[str] | None
        checks_main: list[str] | None
        pr_lines: int
        git_level: GitLevel | None
        merges: Merges | None
        sources: dict[str, Source]

    class Choice(TypedDict):
        key: str  # the key it's saved under in its file
        home: Home
        values: tuple[Value, ...]  # its values in order, loosest first; () for a list of commands or a number
        new: Value  # the default in a settings file marked opt_in, or with none yet
        old: Value  # the default in a settings file from before the opt_in mark
        team: Value  # the default in a team's repo, where it isn't the same as an own repo's; None where it is
        was: tuple[str, Mapping[bool, str]] | None  # the old key it replaced, and how its saved true and false read
        layers: tuple[Layer, ...]  # who can set it today, strongest first
        cloud: Cloud


SWITCH = (False, True)  # a switch's values, off first


def _choice(
    key: str,
    values: tuple[Value, ...],
    new: Value,
    old: Value,
    cloud: Cloud = "none",
    home: Home = "settings",
    layer: Layer = "person",
    team: Value = None,
    was: tuple[str, Mapping[bool, str]] | None = None,
) -> Choice:
    """Build one row of the choices table.

    The choice is set by one layer (the person's, unless given) over its default.
    """
    return {
        "key": key,
        "home": home,
        "values": values,
        "new": new,
        "old": old,
        "team": team,
        "was": was,
        "layers": (layer, "default"),
        "cloud": cloud,
    }


def _switch(key: str, new: bool, old: bool, cloud: Cloud = "none") -> Choice:
    """Build the table row for an on-or-off choice in the person's settings.

    It's kept in shabash.config.json as true or false.
    """
    return _choice(key, SWITCH, new, old, cloud)


def _repo(key: str, home: Home, layer: Layer, default: Value, cloud: Cloud) -> Choice:
    """Build the table row for a choice kept for one repo, not in the person's settings.

    Its commit checks and the team's PR size are two.
    """
    return _choice(key, (), default, default, cloud, home, layer)


# Each choice, by its key. The opt-in switches (flags.OPT_IN) are off in a new file and on in an old one unless turned
# off; keep going is on in both. The git reminders are on for everyone with no toggle (flags.HIDDEN_SWITCHES); this
# switch holds no step, and Claude's PR review is the review-first block
CHOICES: dict[str, Choice] = {
    c["key"]: c
    for c in (
        _switch("git_standards", True, True, "sealed"),
        _switch("repo_rules", False, True),
        _switch("design_checks", False, True, "sealed"),  # the cloud asks for the spec and plan
        _switch("pr_receipts", False, True),
        _switch("keep_going", True, True, "sealed"),
        _choice("bring_in", kinds.BRING_IN_CHOICES, "merge", "merge", "sealed"),
        # each thread's PR into its chat's feature branch, or into main: the cloud routes each task's PR by it, as the
        # Mac's chat_branch does
        _choice("thread_prs", kinds.THREAD_PR_CHOICES, "feature", "feature", "sealed"),
        # a repo's commit checks: none until the person sets them (None)
        _repo("checks", "repo-choices", "repo", None, "sealed"),
        _repo("checks_main", "repo-choices", "repo", None, "sealed"),
        _repo("pr_lines", "team-rules", "team", levers.PR_LINES, "repo"),
    )
}


def plain_git(cfg: object) -> bool:
    """Whether git's steps are said in plain words, because the person doesn't use git or isn't sure.

    They answered Setup's git question No or Not sure (kinds.USES_GIT): a step is a save, not a commit.
    """
    return isinstance(cfg, dict) and cfg.get("uses_git") in ("no", "unsure")


def find_default_value(c: Choice, marked: bool, team: bool | None) -> Value:
    """Return the value a choice has when the person saved none.

    In a team's repo (team) its team default where it has one, else the default for a settings file marked opt_in or
    with none yet (marked), else for one from before the mark.
    """
    if team and c["team"] is not None:
        return c["team"]
    return c["new"] if marked else c["old"]


def read_saved_value(cfg: object, c: Choice, team: bool | None) -> tuple[Value, Source]:
    """Give a choice's value for this kind of repo, and where it came from.

    From the person's settings (cfg as flags.read_settings reads them), for team (None when not known): its value where one of its values is saved (a switch only as true or false), else the old key's where it
    replaced one, else its default (default; no file counts as a new one). A hidden switch (flags.HIDDEN_SWITCHES) is
    on, whatever is saved."""

    if c["key"] in flags.HIDDEN_SWITCHES:
        return True, "default"
    got = cfg.get(c["key"]) if isinstance(cfg, dict) else None
    if any(type(got) is type(v) and got == v for v in c["values"]):
        return got, "person"
    was = c["was"]
    old = cfg.get(was[0]) if was and isinstance(cfg, dict) else None
    if was and isinstance(old, bool):
        return was[1][old], "old key"
    marked = not isinstance(cfg, dict) or bool(cfg.get("opt_in"))
    return find_default_value(c, marked, team), "team default" if team and c["team"] is not None else "default"


# where an answer came from when the person saved it: their value, or the old key's it replaced
SAVED: tuple[Source, ...] = ("person", "old key")


def _cfg(cfg: object) -> object:
    """Return the settings given, or the person's settings read now when none were given.

    They're as flags.read_settings reads them. With no file, reading now gives None again, which
    read_saved_value() reads as a new one.
    """
    if cfg is not None:
        return cfg

    return flags.read_settings()


def read_choice(key: str, cfg: object = None, team: bool | None = None) -> Value:
    """Return the value of one choice in the person's settings, for the kind of repo given.

    It's read_saved_value's, from cfg as flags.read_settings reads it, else read now. The repo is a team's
    (team), an own one, or one whose kind isn't known (None).
    """
    return read_saved_value(_cfg(cfg), CHOICES[key], team)[0]


def is_switch_on(key: str, cfg: object = None, team: bool | None = None) -> bool:
    """Whether a switch is on in the person's settings for this kind of repo.

    The value is read_choice's.
    """
    return read_choice(key, cfg, team) is True


def git_level(
    root: str | None,
    cfg: object = None,
    team: bool | None = None,
    c: RepoChoicesRepo | None = None,
) -> tuple[GitLevel | None, Source]:
    """Return how far the agent takes git in a repo with the git standard on, and what decided it.

    The repo is at root and of the kind team says (gitwho.who_level; c, its choices, as gitwho.who_level takes
    them). The level is None with the git standard off, and the source is then the git standard's. It's the same
    in the cloud, which holds by the repo's choices sealed from the Mac (cloudchoices.choices_body).
    """
    cfg = _cfg(cfg)
    std, src = read_saved_value(cfg, CHOICES["git_standards"], team)
    if std is not True:
        return None, src

    return gitwho.who_level(root, c)


def told_level(
    root: str | None,
    team: bool | None = None,
    c: RepoChoicesRepo | None = None,
) -> GitLevel | None:
    """Say how far Shabash's own words take the agent in git in a repo.

    For the repo at root, for a job, a send or a note that says who commits, pushes, opens the PR and merges: git_level with Git reminders on, as they are for everyone while their
    toggle is hidden (flags.HIDDEN_SWITCHES). With them off, the same level where the
    person added who-does-git for the repo (their team's, once they use it), else None. Who merges never gives one:
    Setup saves an answer for every repo, so it says whose a merge is (blocks.no_merge), not to take work that far.
    Where Claude Code's settings deny a commit, "hand" with no level said too: the words never ask for a step the
    person's own permissions refuse (trust rule 4)."""
    import blocks, repochoices  # lazy: start-up

    lv = git_level(root, team=team, c=c)[0]
    if lv is not None:
        return lv
    c = repochoices.get_choices(root) if c is None else c
    if blocks.who_of(c):
        return gitwho.who_level(root, c)[0]
    return "hand" if gitwho.perm_level(gitwho.read_git_permissions(root)) == "hand" else None


def read_merge_choices(project: Mapping[str, object] | None = None) -> tuple[Merges, Source]:
    """Return which pull requests the agent merges in a repo, and where that answer came from.

    That's whether Claude merges a thread's PR into its chat's branch, and one into the default branch or leaves
    it for review, as the person chose for the repo (gitwho.merges_chosen).

    Known once a project is given; with none (a job's text: srv_job_prompt.work_prompt), not known, and the hooks,
    which know the repo, say it.
    """

    m = gitwho.merges_chosen(project)
    got: Merges = {"thread": m["thread"], "main": m["main"], "review": m["review"], "known": m["known"]}
    return got, "repo" if project is not None else "default"


def review_chosen() -> bool:
    """Whether the person chose to have the agent review pull requests, in any repo.

    Shabash's reviewer agent is there for it then (hooks_own_agents._own_agent_install). Its block
    (review-first) was added for any repo, by the person or by a team whose blocks they use (repochoices).
    """
    import repochoices  # lazy: start-up

    return repochoices.added_anywhere("review-first")


def kind_of(project: Mapping[str, object] | None) -> bool | None:
    """Whether a project's repo is a team's, or None when there's no project to tell from.

    It's gitwho.team_project's answer.
    """

    return None if project is None else gitwho.team_project(project)


def kind_in(projects: Iterable[Mapping[str, object]]) -> bool | None:
    """Whether a folder's repo is a team's, or None when its projects disagree or there are none.

    It's kind_of for each of the projects whose folders hold it, for a caller with only a folder (bringmain).
    None is not known, so the stricter value holds (docs/SETTINGS.md §4.2).
    """
    found = {kind_of(p) for p in projects}
    return found.pop() if len(found) == 1 else None


def resolve_choices(
    root: str | None, agent: str = "claude", place: str = "mac", project: Mapping[str, object] | None = None
) -> Resolved:
    """Return every choice that applies in a repo for one agent, on the Mac or in the cloud.

    The repo is at root (None: Claude Code's own settings only), the agent is "claude", "codex" or "cursor", and
    the place is "mac", or "cloud", where only what the cloud's hooks follow has a value (the switches and each
    repo's choices sealed from the Mac, cloudchoices.choices_body, and the repo's PR size) and the rest is None,
    said "not here" (cloud_hook.mjs).

    project is the repo's project as data.json holds it, for whether it's a team's (gitwho.team_project); None
    when none is known, so how a chat's branch ends is known only once the person chose it.
    """
    import blocks, gates, repochoices  # lazy: start-up

    cfg = flags.read_settings()
    team = kind_of(project)
    got = {k: read_saved_value(cfg, c, team) for k, c in CHOICES.items()}
    src: dict[str, Source] = {k: s for k, (_, s) in got.items()}

    def is_on(key: str) -> bool:
        return got[key][0] is True

    def word(key: str) -> str:
        return str(got[key][0])

    cloud = place == "cloud"
    repo = repochoices.get_choices(root)  # sealed for the cloud too (cloudchoices.choices_body)
    level, src["git_level"] = git_level(root, cfg, team, repo)
    src["git_who"] = "repo" if blocks.who_of(repo) else "default"
    chosen, src["merges"] = read_merge_choices(project)
    rules = gates.repo_rules(root)
    lines = gates.read_pr_budget(rules)
    # the team file's number where budget took it (it differs from the default); one that says the default, or
    # isn't a whole number, is the default. With a file that can't be read the default holds too, and isn't what the
    # team has (gates.budget_said)
    unread = bool(rules.get("_unreadable"))
    src["pr_lines"] = "team file unread" if unread else "team file" if lines != gates.read_pr_budget({}) else "default"
    src["checks"] = "repo" if repo["checks"] else "default"
    src["checks_main"] = "repo" if repo["checks_main"] else "default"
    # Claude's review: the repo's review-first block (blocks.py), held in Claude Code only
    reviews = agents.get_profile(agent).has_review_agent
    review = reviews and "review-first" in repo["blocks"]
    src["pr_review"] = "not here" if not reviews else "repo" if "review-first" in repo["blocks"] else "default"
    if cloud:  # the cloud follows what the Mac sealed and the repo's file only (cloud_hook.mjs)
        for k in [k for k, c in CHOICES.items() if c["cloud"] == "none"]:
            src[k] = "not here"
    mac = not cloud
    return {
        "git_standards": is_on("git_standards"),
        "repo_rules": is_on("repo_rules") if mac else None,
        "design_checks": is_on("design_checks"),
        "pr_receipts": gates.receipts_written(root, is_on("pr_receipts")) if mac else None,
        "keep_going": is_on("keep_going"),
        "pr_review": review,
        "git_who": blocks.who_of(repo),
        "bring_in": word("bring_in"),
        "thread_prs": word("thread_prs"),
        "checks": repo["checks"],
        "checks_main": repo["checks_main"],
        "pr_lines": lines,
        "git_level": level,
        "merges": chosen,
        "sources": src,
    }
