"""No branch's history on GitHub is written over (Robin, 5 Nov: "we need to make sure you
can't 'ignore' shabash"). Shabash's notes say "merge, never rebase or force-push" once a branch is on GitHub
(gitwho.keep_current); now the step is refused, saying to merge instead; and a step that goes against the person's
Merge or Rebase is refused, naming the step their choice takes (Robin, 20 Nov):

  step                                                            held
  git push --force, -f (alone or -uf), --force-with-lease,      with no-force-push: it writes over commits on GitHub
    --force-if-includes, --mirror, a +refspec
  git rebase that rewrites a commit already on GitHub (one on     those commits would have to be force-pushed
    origin/<branch> its upstream hasn't)
  git rebase that replays only commits never pushed; --abort,     goes on
    --continue, --skip, --quit
  git pull that rebases (--rebase, or git's pull.rebase or         judged as the rebase it makes: onto what it pulls
    branch.<name>.rebase set, -c included) and rewrites a commit
    already on GitHub
  git pull that merges (--no-rebase, --ff-only, or nothing set)    goes on
  a rebase (or rebasing pull) onto the default branch or the      the person chose Merge (gitwho.bring_in)
    chat's branch, never pushed
  a merge (or merging pull) of either into a branch not yet on     the person chose Rebase; on GitHub it goes on
    GitHub

Not read here: a branch on a GitHub remote not named origin, and a push that deletes a branch (`:branch`, --delete).

Each step is judged where it runs (whogate.commands_in: its -C, else the last `cd`, into what `bash -c` runs). Nothing
is held in a folder Shabash doesn't know, and each hold only where the person added its block for the repo (blocks.py;
Robin, 3 Dec: none until added): a force-push and a rebase of a branch on GitHub under no-force-push, a step against
their Merge or Rebase under merge-or-rebase. A refusal, never a permission rule.
before_tool runs this for a command that names `push`, `rebase`, `pull` or `merge`.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event, Place
    from rulebook import Said, Yes

FORCE = ("--force", "-f", "--force-with-lease", "--force-if-includes")
GOES_ON = {"--abort", "--continue", "--skip", "--quit", "--edit-todo", "--show-current-patch"}
PUSH_REFUSED = (
    "Don't force-push: it writes over commits on GitHub that others (or a PR's review) may have. Merge instead: "
    "`git pull --no-rebase` (or `git merge origin/<branch>`), then push as usual."
)
# the person's Merge or Rebase (gitwho.bring_in), by what they chose: what a step going the other way is told
CHOSEN = {
    "merge": "Don't rebase `{branch}` onto `{ref}`: the person chose Merge in Shabash's Workflow → Push. Merge it in "
    "instead: `git merge {ref}` (or `git pull --no-rebase`).",
    "rebase": "Don't merge `{ref}` into `{branch}`: the person chose Rebase in Shabash's Workflow → Push, and this branch "
    "isn't on GitHub yet. Rebase onto it instead: `git rebase {ref}` (or `git pull --rebase`). Once the branch is on "
    "GitHub, it merges.",
}
# git merge's options that take the next word
MERGE_VALUED = {
    "-m",
    "--message",
    "-F",
    "--file",
    "-s",
    "--strategy",
    "-X",
    "--strategy-option",
    "--into-name",
    "--cleanup",
}
REBASE_REFUSED = (
    "Don't rebase `{branch}`: it would rewrite commits already on GitHub, which would then have to be force-pushed. "
    "Merge instead: {onto}."
)


def held(e: Event, home: str) -> Said | None:
    """Why this command's push, rebase or pull would write over a branch's history on GitHub, or why its way of
    bringing the default branch (or the chat's branch) in goes against the person's Merge or Rebase; else None."""
    import chat_place, gitcmd, rulebook, tool_call, whogate

    cmd, cwd = tool_call.command(e), e.get("cwd")
    if not cmd or not cwd:
        return None
    for words, here in whogate.commands_in(cmd, str(cwd)):
        got = gitcmd.git_args(words, here)
        if not got or got[0][0] not in ("push", "rebase", "pull", "merge"):
            continue
        (sub, *args), where = got
        w = chat_place.repo_at(where, home)
        if not w:
            continue  # a folder Shabash doesn't know
        due = rulebook.due(w[1])
        force = due.rule("R-force-push")
        if sub == "push":
            if force and any(_forces(a) for a in args):
                return force.refuse(PUSH_REFUSED)
            continue
        step = _bringing(sub, args, words, where)
        if not step:
            continue
        kind, upstream, branch, as_merge = step
        branch = branch or _git(where, "rev-parse", "--abbrev-ref", "HEAD")
        if not branch:
            continue  # a detached checkout: no branch whose history or choice is at stake
        pushed, choice = due.rule("R-rebase-pushed"), due.rule("R-bring-in-choice")
        if pushed and kind == "rebase" and _rewrites_pushed(where, upstream, branch):
            onto = f"`{as_merge}`" if upstream != "@{upstream}" else "a merge of the branch it's behind"
            return pushed.refuse(REBASE_REFUSED.format(branch=branch, onto=onto))
        said = _against_choice(choice, kind, upstream, branch, w, where) if choice else None
        if said:
            return said
    return None


def _bringing(sub: str, args: list[str], words: list[str], where: str) -> tuple[str, str, str | None, str] | None:
    """(rebase or merge, what it replays onto or merges in, the branch it changes or None for the one checked out, the
    same step as a merge) for a rebase, a pull or a merge that brings commits in; None for one backing out or going on
    (--abort, --continue), and for a merge that only fast-forwards (--ff-only) or names nothing."""
    if GOES_ON & set(args):
        return None
    if sub == "rebase":
        upstream, branch = _rebase_args(args)
        return "rebase", upstream, branch, f"git merge {upstream}"
    if sub == "pull":
        upstream, merge = _pull_args(args)
        return ("rebase" if _pull_rebases(args, _settings_given(words), where) else "merge"), upstream, None, merge
    plain, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in MERGE_VALUED:
            skip = True
        elif not a.startswith("-"):
            plain.append(a)
    if "--ff-only" in args or len(plain) != 1:
        return None  # only a fast-forward, or an octopus or nothing named: not bringing one branch in
    return "merge", plain[0], None, f"git merge {plain[0]}"


def _against_choice(yes: Yes, kind: str, upstream: str, branch: str, w: Place, where: str) -> Said | None:
    """The refusal when a step bringing the default branch or the chat's branch into another branch goes against the
    person's Merge or Rebase in Workflow → Push (gitwho.bring_in; Robin, 20 Nov: "they can't ignore the setting"):
    a rebase where they chose Merge; a merge into a branch not yet on GitHub where they chose Rebase. A branch on
    GitHub always merges (R-rebase-pushed), so a merge into one goes on either way."""
    import checklist, chat_place, choices

    default = chat_place.default_of(w[0])
    if not default or branch == default:
        return None  # Shabash can't say which is the default branch, or it's the default branch keeping up itself
    into = checklist.pr_base(str(w[0].get("key") or ""), branch)
    names = {b for b in (default, into) if b}
    if upstream == "@{upstream}":  # a bare pull or rebase: the branch it tracks, as git names it (origin/main)
        upstream = _git(where, "rev-parse", "--abbrev-ref", "--symbolic-full-name", f"{branch}@{{upstream}}") or ""
    ref = upstream.removeprefix("refs/heads/").removeprefix("refs/remotes/")
    if not any(ref in (b, f"origin/{b}") for b in names):
        return None  # not bringing either in: its own copy on GitHub, another thread's branch, an agent's
    choice = choices.value("bring_in")
    if kind == "rebase" and choice == "merge":
        return yes.refuse(CHOSEN["merge"].format(branch=branch, ref=upstream))
    pushed = _git(where, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}")
    if kind == "merge" and choice == "rebase" and not pushed:
        return yes.refuse(CHOSEN["rebase"].format(branch=branch, ref=upstream))
    return None


def _forces(arg: str) -> bool:
    """Whether one of git push's arguments forces it: --force and its kin (git takes an option cut short, --forc), a
    cluster of short flags with f in it (-uf), --mirror (which forces every ref), or a +refspec (+main)."""
    name = arg.split("=", 1)[0]
    # not a shortcut: git reads an option cut short as the one it starts (--forc is --force), so the prefix is git's rule
    if name in FORCE or name == "--mirror" or name.startswith("--forc") and any(f.startswith(name) for f in FORCE):
        return True
    if arg.startswith("-") and not arg.startswith("--") and "f" in arg[1:]:
        return True
    return arg.startswith("+") and len(arg) > 1


VALUED = {"--onto", "-x", "--exec", "-s", "--strategy", "-X", "--strategy-option", "--empty"}  # take the next word


def _rebase_args(args: list[str]) -> tuple[str, str | None]:
    """(the upstream a rebase replays onto, the branch it rewrites or None for the one checked out). With --onto,
    the commits rewritten are still those after the upstream argument; with none, the branch's own upstream."""
    plain, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in VALUED:
            skip = True
        elif not a.startswith("-"):
            plain.append(a)
    return (plain[0] if plain else "@{upstream}"), (plain[1] if len(plain) > 1 else None)


PULL_VALUED = {
    "-s",
    "--strategy",
    "-X",
    "--strategy-option",
    "--depth",
    "--deepen",
    "--shallow-since",
    "--shallow-exclude",
    "-j",
    "--jobs",
    "--upload-pack",
    "--recurse-submodules-default",
    "-o",
    "--server-option",
}  # git pull's options that take the next word
# git's values of pull.rebase that rebase: its true words, and the kinds of rebase
REBASE_ON = {"true", "yes", "on", "1", "merges", "interactive", "i", "m", "preserve", "p"}


def _options_given(words: list[str]) -> list[str]:
    """git's own -c options before its subcommand, each as it was typed (git -c pull.rebase=true pull)."""
    import gitcmd

    out, i = [], 1
    while i < len(words) and words[i].startswith("-"):
        if words[i] == "-c" and i + 1 < len(words):
            out.append(words[i + 1])
        i += 2 if words[i] in gitcmd.GIT_VALUED else 1
    return out


def _settings_given(words: list[str]) -> dict[str, str]:
    """{key: value} of those options, keys lower-cased as git reads them."""
    given = (x.partition("=") for x in _options_given(words))
    return {key.lower(): value or "true" for key, _, value in given}


def _pull_rebases(args: list[str], given: dict[str, str], where: str) -> bool:
    """Whether this git pull rebases, as git decides: its last --rebase/-r/--no-rebase/--ff-only wins, else
    branch.<name>.rebase, else pull.rebase (each from -c first, then git's own settings files, read by git)."""
    said = None  # type: bool | None
    for a in args:
        if a in ("--rebase", "-r") or a.startswith("--rebase="):
            said = a.partition("=")[2].lower() not in ("false", "no", "off", "0")
        elif a in ("--no-rebase", "--ff-only"):
            said = False
    if said is not None:
        return said
    branch = _git(where, "rev-parse", "--abbrev-ref", "HEAD")
    for key in ([f"branch.{branch}.rebase"] if branch else []) + ["pull.rebase"]:
        value = given.get(key.lower())
        if value is None:
            value = _git(where, "config", "--get", key)
        if value is not None:
            return value.lower() in REBASE_ON
    return False


def _pull_args(args: list[str]) -> tuple[str, str]:
    """(what a git pull rebases onto, as this Mac last fetched it; the same pull as a merge). git pull with no remote
    pulls the branch's upstream; with a remote and a branch, that remote's copy of it."""
    plain, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in PULL_VALUED:
            skip = True
        elif not a.startswith("-"):
            plain.append(a)
    if len(plain) < 2:
        return "@{upstream}", "git pull --no-rebase"
    ref = plain[1].lstrip("+").split(":", 1)[0]
    return f"{plain[0]}/{ref}", f"git pull --no-rebase {plain[0]} {ref}"


def _rewrites_pushed(where: str, upstream: str, branch: str) -> bool:
    """Whether the rebase rewrites a commit already on GitHub: one on origin/<branch> (as this Mac last fetched it)
    that the upstream doesn't have. A rebase that replays only commits never pushed goes on."""
    n = _git(where, "rev-list", "--count", f"origin/{branch}", f"^{upstream}", "--")
    return bool(n and n.isdigit() and int(n) > 0)


def _git(where: str, *argv: str) -> str | None:
    """git's answer in the folder, or None when it fails."""
    import flags, reads

    r = reads.run_captured([flags.program("git"), "-C", where, *argv], "chat-tracking", timeout=2)
    out = r.stdout.strip()
    return out if r.returncode == 0 and out and out != "HEAD" else None
