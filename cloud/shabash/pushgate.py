"""Refuse a push that lands work on a branch the person merges into themselves.

Such a push is a merge, so who merges holds there too (mergestage.py holds the same two choices at `gh
pr merge`, and the two must agree).

For the default branch that's whoever blocks.agent_merges says, as for a PR into it and on Workflow: the person where
they picked You, and where who-does-git is added with a value that leaves it to them. For a chat's branch it's refused
only where they picked You:

  a push that lands on                        from                                       the person's choice
  the default branch                          any branch: the default's own, with work   blocks.agent_merges
                                              merged or committed on it, another's
                                              (feat:main), HEAD:main
  a chat's branch                             the branch of one of the chat's threads    merge_feature
                                              (thread:chat), by the index's link

Where a push goes is every address its remote pushes to, or the one typed in the command, each as git itself works it out
here (insteadOf, pushInsteadOf, -c): one that's the project's repo is enough, reached by https or ssh. Where it lands is read as git reads it: its refspecs, else remote.<name>.push, else push.default (-c included), with
the branch checked out where it runs, after each `git checkout`, `git switch` or `git branch -m` before it on the same
line. `--all`, `--branches`, `--mirror` and a matching or * refspec send every branch, so they count for the default one
only when it's checked out or has commits its remote copy hasn't.

Whether the remote has the branch yet is git's own copy of it here, and where there's none (a clone of one branch, a
branch never fetched) what the remote answers when it's asked: `git ls-remote --heads`, only for a push refused
otherwise, with no way to ask for a login (Asked), and never of GitHub once the person turned it off (mergegate.asks_github).
One that can't be asked, or not in the hook's time, is refused, saying so.

Goes on: every other push, an agent's own branch above all; one to a branch its remote doesn't have yet (a new repo's
first push: nothing is there to merge into); one to another repo (a fork's own copy, a host that deploys from a push);
a dry run, a delete, tags alone; Back up's one push after the person's own yes (whogate.answered), never a forced one;
and any push in a repo whose remote answers that it has no default branch yet.

The default branch is every one git's copy of the remote's HEAD or the last build names (default_branch.default_now): each
lags in its own way. Where neither names one (a remote added and never fetched, before a build reads it), the remote is
asked, the same way as for a branch: `git ls-remote --symref <address> HEAD`, only where the person merges into the
default branch. One that can't answer holds every push that lands on a branch, saying so: any of them could be the
default one, and a network failure must not skip the person's choice.

Not read: another host that stands for the project's (ghrepo.same_address), a refspec the shell makes ($BRANCH, $(...)), a push inside a script, GitHub's API writing a branch itself
(gh api …/git/refs/heads/main). And a thread merged into its chat's branch on this Mac, then pushed as that branch, is
the same push as the chat's own commits: nothing recorded tells them apart, so it goes on.

before_tool runs this for a command that names `push`, after whogate (a person who pushes themselves) and historygate.
"""

from __future__ import annotations

import os, re, time
from typing import TYPE_CHECKING, NamedTuple

import gitcmd, levers

if TYPE_CHECKING:
    from typing import Callable

    from rulebook import Said
    from session_types import Event, ChatPlace


class Push(NamedTuple):
    """What a git push's own words say: its remote, what it sends, and whether it sends every branch."""

    remote: str  # its name or address, "" when the words name none
    specs: "list[str]"  # its refspecs
    every: bool  # --all, --branches or --mirror: every branch


class Goes(NamedTuple):
    """Where a push goes, when that's the repo whose PRs the person merges."""

    named: str  # the remote's name, or the address, as git was given it
    said: str  # what the person calls it: the remote's name, or owner/name for an address, which can hold a login
    urls: "list[str]"  # its addresses that are that repo's
    copies: "list[str]"  # the remotes that fetch from them: their branches here are that repo's


# checkout's and switch's options that take the new branch's name
NAMES_BRANCH = ("-b", "-B", "-c", "-C", "--create", "--force-create", "--orphan")
EVERY = ("--all", "--branches", "--mirror")
TYPED = "shabash-typed"  # what `git remote -v` is told to call the address a push names, for that one run
ASK_SECONDS = levers.HOOK_ASK_SECONDS  # every question of a command together, never past the hook's own deadline
# git and ssh fail where they'd ask for a login or a host's key, in a terminal or a window: "" is no askpass program
NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS_REQUIRE": "never"}


class Asked:
    """What a push's remote answered about its branches, each question asked once in a command.

    They're the branches git keeps no copy of here.
    """

    def __init__(self, home: str, began: float) -> None:
        import mergegate

        self.home = home
        # the questions' one deadline: Claude Code gives the hook 5 seconds and runs the push past them, so what a merge
        # before it on the line took (mergegate.hold) comes off. began: when before_tool.held started
        self.until = min(time.monotonic() + ASK_SECONDS, began + mergegate.GH_SECONDS)
        self.tips: dict[tuple[str, str, str], str | None] = {}
        self.defaults: dict[tuple[str, str], set[str] | None] = {}
        self.why = ""  # why the last question got no answer, and what that leaves

    def tip(self, where: str, to: Goes, branch: str) -> str | None:
        """Return the commit the remote has a branch at, or None where the remote can't be asked.

        "" where it answers it has none. Where it can't be asked, why says the reason.
        """
        key = (where, "\n".join(to.urls), branch)
        if key not in self.tips:
            self.tips[key] = self._ask(where, to.urls, f"refs/heads/{branch}")
        return self.tips[key]

    def default(self, where: str, to: Goes) -> set[str] | None:
        """Name the branches a push's remote calls its default, asking it once a command.

        None of them where it answers it has none (a new repo); None where it can't be asked or doesn't answer, and why
        says what kept it."""
        key = (where, "\n".join(to.urls))
        if key not in self.defaults:
            askable = self._askable(to.urls)
            said = [self._run(where, "--symref", "--", url, "HEAD") for url in askable]
            self.defaults[key] = (
                None
                if not askable or None in said
                else {
                    m.removeprefix("refs/heads/")
                    for out in said
                    for m in re.findall(r"^ref: (refs/heads/\S+)\tHEAD$", out or "", re.M)
                }
            )
        return self.defaults[key]

    def _askable(self, urls: list[str]) -> list[str]:
        """List the addresses that may be asked, none on GitHub once the person turned it off in Settings.

        Sets why when that leaves none."""
        import ghrepo, mergegate

        if any(ghrepo.parse_github(u) for u in urls) and not mergegate.asks_github(self.home):
            self.why = "GitHub is off in Settings → Connections, so it wasn't asked. The person makes this push."
            return []
        return urls

    def _ask(self, where: str, urls: list[str], ref: str) -> str | None:
        askable = self._askable(urls)
        if not askable:
            return None
        tip = ""
        for url in askable:
            out = self._run(where, "--heads", "--", url, ref)
            if out is None:
                self.why += " If the branch isn't there yet, this first push is allowed once it answers."
                return None
            tip = tip or next((x.split()[0] for x in out.splitlines() if x.split()[1:] == [ref]), "")
        return tip

    def _run(self, where: str, *args: str) -> str | None:
        """Give what the remote says to an ls-remote with args in the time left, or None where it can't answer.

        Sets why then."""
        import subprocess

        import programpaths, programruns

        try:
            r = programruns.run_process(
                # credential.interactive: a credential helper opens no window either
                [
                    programpaths.require_program("git"),
                    "-C",
                    where,
                    "-c",
                    "credential.interactive=false",
                    "ls-remote",
                    *args,
                ],
                "chat-tracking",
                capture_output=True,
                text=True,
                timeout=max(0.0, self.until - time.monotonic()),
                env={**os.environ, **NO_PROMPT},
                stdin=subprocess.DEVNULL,
                start_new_session=True,  # no terminal for ssh to ask at
            )
        except subprocess.TimeoutExpired:
            self.why = "it didn't answer in time."
            return None
        if r.returncode:
            self.why = "git couldn't reach it without asking for anything."
            return None
        return r.stdout


def held(e: Event, home: str, began: float) -> Said | None:
    """Say why a command's push would be a merge that's the person's to make, or None.

    began is when before_tool.held started (monotonic seconds), for how long a remote can be asked.
    """
    import repotop, tool_call, whogate

    cmd, cwd = tool_call.command(e), e.get("cwd")
    if not cmd or not cwd:
        return None
    asked = Asked(home, began)
    moved: dict[str, str] = {}  # each checkout's branch, once this line changed it
    for words, here in whogate.commands_in(cmd, str(cwd)):
        got = gitcmd.git_args(words, here)
        if not got or got[0][0] not in ("push", "checkout", "switch", "branch"):
            continue
        (sub, *args), where = got
        top = repotop.toplevel(where)
        if not top:
            continue  # no repo the person ticked: git isn't run there, and nothing is held
        on = moved[top] if top in moved else _git(where, "symbolic-ref", "--short", "-q", "HEAD") or ""
        if sub != "push":
            moved[top] = _moved(sub, args, where, on)
            continue
        if whogate.answered(e, "push") and not whogate.forces_or_deletes(words, here):
            continue
        yes = repotop.due(where).rule("R-push-merges")
        why = _merges(args, words, where, on, home, asked) if yes else None
        if yes and why:
            return yes.refuse(why)
    return None


def _why(into: str, unasked: str) -> str:
    """Write the refusal for a push into a branch the person merges into.

    It's in the words a `gh pr merge` into the same branch gets. unasked is what kept the remote from saying
    whether it has the branch yet, "" where that's known.
    """
    import mergestage

    said = mergestage.REVIEW[1].format(into=f"`{into}`", step="push to it (push the work's own branch instead)")
    return f"{said} {unasked}" if unasked else said


def _git(where: str, *argv: str) -> str | None:
    """git's answer in the folder, or None when it has none."""
    import historygate

    return historygate.git(where, *argv)


def _moved(sub: str, args: list[str], where: str, on: str) -> str:
    """Return the branch checked out after a git checkout, switch or branch command.

    on is the one checked out before it. "" for none (a detached checkout).
    """
    plain = [a for a in args if not a.startswith("-")]
    if sub == "branch":  # only a rename changes it: `-m new`, or `-m old new` of the one checked out
        renames = any(a in ("-m", "-M", "--move") for a in args)
        return plain[-1] if renames and plain and (len(plain) == 1 or plain[0] == on) else on
    for i, a in enumerate(args):
        if a in NAMES_BRANCH and i + 1 < len(args):
            return args[i + 1]
    if "--" in args or len(plain) != 1 and "-" not in args:
        return on  # files put back, or nothing named
    if "-" in args:
        return _git(where, "rev-parse", "--abbrev-ref", "@{-1}") or ""
    if "--detach" in args or "-d" in args:
        return ""
    name = plain[0]
    if sub == "checkout" and not _has(where, f"refs/heads/{name}") and _git(where, "ls-files", "--", name):
        return on  # `git checkout app.py`: a file put back, as git reads a name that's no branch
    return name


def _has(where: str, ref: str) -> bool:
    return _git(where, "rev-parse", "--verify", "-q", ref) is not None


def _read(args: list[str]) -> Push | None:
    """A push's words, or None for one that lands nothing on a branch: a dry run, a delete, tags alone."""
    import whogate

    plain: list[str] = []
    remote, every, tags, skip = "", False, False, False
    named = False  # --repo gave the remote
    for a in args:
        if skip:
            skip, remote = False, a if named and not remote else remote
        elif a in gitcmd.PUSH_VALUED:
            skip, named = True, named or a == "--repo"
        elif a.startswith("--repo="):
            remote, named = a.partition("=")[2], True
        elif not a.startswith("-"):
            plain.append(a)
        elif a.startswith("-o"):
            continue  # -o with its value joined (-oci.skip)
        elif a == "--dry-run" or whogate.deletes(a) or a[1] != "-" and "n" in a:
            return None
        else:
            every, tags = every or a in EVERY, tags or a == "--tags"
    if plain:  # git takes the first word as the remote, --repo given or not
        remote = plain.pop(0)
    return None if tags and not plain and not every else Push(remote, plain, every)


def _unknown_default(to: Goes, why: str) -> str:
    """Refuse a push when the remote can't say which branch is its default.

    Only where merging into the default branch is the person's. why: what kept the remote from answering."""
    import mergestage

    said = mergestage.REVIEW[1].format(
        into="the default branch", step="push while Shabash can't tell which branch that is"
    )
    return f"{said} Shabash couldn't ask `{to.said}` which branch is its default: {why}"


def _merges(args: list[str], words: list[str], where: str, on: str, home: str, asked: Asked) -> str | None:
    """Say why a push would merge work into a branch against the person's choice, or None.

    The push runs in where, with on checked out. words: the whole command, for git's own -c settings."""
    import blocks, chat_place, default_branch, historygate, repotop

    push, w = _read(args), chat_place.repo_at(where, home)
    if not push or not w:
        return None
    choices = repotop.choices(w.folder or "")
    main_yours, feature_yours = not blocks.agent_merges(choices, into_main=True), choices["merge_feature"] == "you"
    if not (main_yours or feature_yours):
        return None

    given = historygate.settings_given(words)

    def setting(key: str) -> str | None:
        """A git setting as this command has it: its -c, else git's own files."""
        return given.get(key.lower()) or _git(where, "config", "--get", key)

    remote = push.remote or (
        on and (setting(f"branch.{on}.pushRemote") or setting("remote.pushDefault") or setting(f"branch.{on}.remote"))
    )
    to = _own_remote(remote or "origin", w, where, historygate.options_given(words))
    if not to:
        return None  # another repo's copy: its branches aren't the ones the person merges into
    defaults = default_branch.default_now(w.project, to.copies, lambda *a: _git(where, *a))
    if main_yours and not defaults:  # a remote added and never fetched, before a build reads it
        answered = asked.default(where, to)
        if answered is None:  # any branch it lands on could be the default one
            return _unknown_default(to, asked.why) if _lands(push, to, where, on, None, setting, asked) else None
        defaults = answered
    for src, dst in _lands(push, to, where, on, defaults if main_yours else set(), setting, asked):
        if dst in defaults:
            theirs = main_yours
        else:
            theirs = feature_yours and src != dst and _threads_into(str(w.project.get("key") or ""), src, dst)
        if not theirs:
            continue
        if _copies(where, to, dst):
            return _why(dst, "")
        tip = asked.tip(where, to, dst)
        if tip is None:
            return _why(dst, f"Shabash couldn't tell whether `{to.said}` already has `{dst}`: {asked.why}")
        if tip:
            return _why(dst, "")
        # not on the remote yet: nothing there to merge into
    return None


def _threads_into(company: str, src: str, dst: str) -> bool:
    """Whether one branch is that of a task whose PR goes into the other, its feature branch.

    That's src's thread and dst, its chat's branch, both by the links Shabash keeps.
    """
    import chatbranches, listindex

    chat = chatbranches.chat_of_thread(company, listindex.thread_of_branch(company, src))
    return bool(chat and chat[1]["branch"] == dst)


def _own_remote(named: str, w: ChatPlace, where: str, options: list[str]) -> Goes | None:
    """Return where a push goes when it reaches the repo whose PRs the person merges, else None.

    named is a remote's name or an address, and one of the addresses it pushes to must be that repo (the
    project's GitHub repo, as the engine found it; origin where it's not on GitHub). options are the
    command's own -c settings.

    Git works each address out, with nothing asked online: the typed one is a remote of its own for this one run,
    since only a remote's push address has pushInsteadOf in it.
    """
    import ghrepo

    says = [x for o in options if o.lower().startswith(("url.", "remote.")) for x in ("-c", o)]
    listed = _git(where, *says, "-c", f"remote.{TYPED}.url={named}", "remote", "-v") or ""
    fetched: dict[str, list[str]] = {}
    pushed: dict[str, list[str]] = {}  # a remote can push to more than one
    for name, url, way in re.findall(r"^(.+)\t(.+) \((fetch|push)\)", listed, re.M):
        (pushed if way == "push" else fetched).setdefault(name, []).append(url)
    typed = pushed.pop(TYPED, [])
    fetched.pop(TYPED, None)
    repo, origin = (w.project.get("git") or {}).get("github"), pushed.get("origin", [])
    origin_on_github = any(
        ghrepo.is_same_repo(repo, ghrepo.parse_github(u)) for u in origin
    )  # origin's own says which of its is the repo

    def ours(url: str) -> bool:
        slug = ghrepo.parse_github(url)
        if repo and slug:
            return ghrepo.is_same_repo(repo, slug)
        return not origin_on_github and any(ghrepo.same_address(url, u) for u in origin + fetched.get("origin", []))

    urls = [u for u in pushed.get(named, typed) if ours(u)]
    if not urls:
        return None
    # a remote can fetch one repo and push to another (a fork and its project): its branches here are the first one's
    copies = [n for n, got in fetched.items() if any(ghrepo.same_address(f, u) for f in got for u in urls)]
    return Goes(named, named if named in pushed else ghrepo.parse_github(urls[0]) or "origin", urls, copies)


def _copies(where: str, to: Goes, branch: str) -> list[str]:
    """List git's own copies here of one of the repo's branches, none where it keeps none."""
    return [ref for ref in (f"refs/remotes/{n}/{branch}" for n in to.copies) if _has(where, ref)]


def _lands(
    push: Push,
    to: Goes,
    where: str,
    on: str,
    defaults: set[str] | None,
    setting: Callable[[str], str | None],
    asked: Asked,
) -> list[tuple[str, str]]:
    """List each branch a push sends with the branch it lands on, as git works it out.

    Each is (the branch sent, the branch it lands on). Of every branch (--all, matching), only the default
    one is listed (defaults: its names, default_branch.default_now; empty: none of them matters), when it may
    have something to send (_may_send). With defaults None, which branch is the default isn't known, so
    every branch sent counts, as ("", "").
    """
    how = setting("push.default") or "simple"
    tracks = how in ("upstream", "tracking")
    configured = (_git(where, "config", "--get-all", f"remote.{to.named}.push") or "").splitlines()
    specs = push.specs or ([] if push.every else configured)
    if not specs and not push.every:
        if how == "nothing" or how != "matching" and not on:
            return []
        specs = [":" if how == "matching" else on]
    every, out = push.every, []
    for spec in specs:
        src, colon, dst = spec.lstrip("+").partition(":")
        if "*" in spec or colon and not src and not dst:
            every = True  # a matching or * refspec
            continue
        src = (on or "HEAD") if src in ("HEAD", "@") else _branch(src)
        if not colon:
            # no landing place named: the branch's own name, or the one it tracks where push.default says upstream
            dst = tracks and setting(f"branch.{src}.merge") or src
        if src and dst:  # ":old" deletes it
            out.append((src, _branch(dst)))
    if every and defaults is None:
        out.append(("", ""))
    elif every and defaults:  # an empty set sends none of them
        out += [(d, d) for d in sorted(defaults) if _may_send(where, to, d, on, asked)]
    return out


def _branch(ref: str) -> str:
    """Return a branch's name, however its ref is written.

    The ref can be refs/heads/main or heads/main.
    """
    return ref.removeprefix("refs/").removeprefix("heads/")


def _may_send(where: str, to: Goes, default: str, on: str, asked: Asked) -> bool:
    """Whether a push of every branch may send something of the default one.

    It may when it's checked out, where the same line may have just merged into it, or when it has commits
    its remote copy hasn't.
    """
    if on == default:
        return True
    mine = _git(where, "rev-parse", "--verify", "-q", f"refs/heads/{default}")
    if not mine:
        return False
    copies = _copies(where, to, default)
    if not copies:
        return asked.tip(where, to, default) != mine
    return all(_git(where, "rev-list", "--count", f"{ref}..{mine}") != "0" for ref in copies)
