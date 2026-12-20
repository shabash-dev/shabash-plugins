"""PR steps made through GitHub's REST API, read as the gh commands they stand for.

It's a PR opened, marked ready or merged with `gh api`, read as the `gh pr` command it is, so every hook checks it the
way it checks that command: a REST call goes through only with the same checks. In a Claude cloud session GitHub's
GraphQL API is blocked, and `gh pr create`, `gh pr ready` and `gh pr merge` use it, so there `gh api` is the agent's
only way to open, ready or merge a PR; mergeroutes.py refused it, which left the agent no route at all.

  gh api call                                          read as
  POST repos/<o>/<r>/pulls -f title= -f head=           gh pr create -R <o>/<r> --head <head> --base <base>
    -f base= -f body= (or -F body=@<file>), -F draft=     --title <title> --body <body> (--body-file <file>) --draft
  PUT repos/<o>/<r>/pulls/<n>/merge -f merge_method=    gh pr merge <n> -R <o>/<r> --merge|--squash|--rebase
    -f sha= -f commit_title= -f commit_message=           --match-head-commit <sha> --subject … --body …
  repos/<o>/<r>/pulls/<n>/ccr/ready_for_review          gh pr ready <n> -R <o>/<r>
    (a Claude cloud session's own route)
  PUT repos/<o>/<r>/pulls/<n>/ccr/auto_merge             gh pr merge <n> -R <o>/<r> --auto --merge|--squash|--rebase
    -f merge_method= (a Claude cloud session's own route)

agentio.normalize reads every hook's event through as_gh, so the hook before a step holds it as the gh command, and
the hooks after it stamp the PR it opened as one gh opened: the PR's link is taken from GitHub's answer (its
html_url) as gh prints it. A PR's number only the shell knows ($(...), ${N:-4}) is read as NUMBER, the commands in its
$(...) written before the call, with a `cd` back after any of theirs (_ran), and a method in a variable as the one
that opens, readies or merges, so each block on those steps holds them. A command whose call can't be read that way
stays as it was, and mergeroutes refuses it, naming the command to run: a PR opened with a body from a file (--input),
a PR's number written as a placeholder ({n}, :number), a call after a shell's own word (do, then) or in a line handed
to a shell (bash -c, eval), a command line with a heredoc other than a description written inline (tool_call.inlined),
with
$(...) in a command beside the call, or with a `cd` in a number's $(...) where the folder's own name has a ; or | in
it (CUT). curl isn't read: `gh api` is the one REST route the refusal names.
"""

from __future__ import annotations

import json, os, re, shlex

import cmdwords, stepwrites, tool_call

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event

# gh api's own flags that take the next word as their value
VALUED = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "--hostname", "--input",
          "-q", "--jq", "-t", "--template", "--cache", "-p", "--preview"}  # fmt: skip
FIELDS = {"-f", "--raw-field", "-F", "--field"}
TYPED = ("-F", "--field")  # a typed field: its @<file> value is the file's text
# the endpoint, after an optional host: a repo's PRs, or one PR's merge, ready or auto-merge route, a
# redirection joined to its end or not (merge>/dev/null)
PULLS = re.compile(r"^(?:https://api\.github\.com)?/?repos/([^/\s]+)/([^/\s]+)/pulls/?$")
ONE = re.compile(r"^(?:https://api\.github\.com)?/?repos/([^/\s]+)/([^/\s]+)/pulls/(\d+|\$\w+|\$\{[^}]*\})/(merge|ccr/ready_for_review|ccr/auto_merge)(?:[<>].*)?$")  # fmt: skip
PLAIN = re.compile(r"\d+|\$\{?\w+\}?")  # a number as gh's words can carry it: written out, or a variable
NUMBER = "$number"  # stands for a number only the shell knows
RUN = re.compile(r"\$\{shabash_run_(\d+)\}")  # stands for a $(...), by its place, while a line is read
# gh api's short flags as one word: -i, which takes no value, then one that does, its value joined to it or after an =
SHORT = re.compile(r"-i*([XfFHqtp])(?:=?(.+))?", re.S)
CD = re.compile(r"\bcd\b")
ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")
# where mergegate cuts a line, in quotes too: no `cd` to a folder named with one is followed
CUT = re.compile(r"[;|\n]")
QUOTES = ("'", '"')
HOW = {"squash": "--squash", "rebase": "--rebase"}  # gh pr merge's flag for a merge method; else --merge


def as_gh(cmd: str, cwd: str) -> str | None:
    """Rewrite a command's API calls on PRs as gh's own, or None when it has none or can't be read.

    Each `gh api` call that opens, readies or merges a PR is written as its `gh pr` command, the other commands as
    they were, joined as they were; None when it has no such call, or one that can't be read. cwd is the folder it
    runs in.
    """
    if "api" not in cmd or "pulls" not in cmd:
        return None  # two string tests for every other step
    return _written(tool_call.inlined(cmd), cwd, 0)


def _written(whole: str, here: str, depth: int) -> str | None:
    """Rewrite one command line's API calls on PRs as gh's own, or None when it has none or can't be read.

    It's as_gh for a command line run in the folder here, or for one in a $(...) that gives a number, depth deep.
    """
    if cmdwords.without_heredocs(whole) != whole:
        return None  # a heredoc's text isn't the command's words: read as it was
    text, inner = _runs_out(cmdwords.uncommented(whole), numbers=True)
    found, joins = cmdwords.split_joined(text)
    out, changed = [], False
    for words in found:
        call = cmdwords.strip(words)
        gh = _call(call)
        if gh is _UNREAD:
            return None
        if gh is not None:
            # with the GH_REPO its own {owner}/{repo} stands for, and what a merge is run by, which may take it out (env -u)
            before = words[: len(words) - len(call)]
            sets = ("GH_REPO=", "GH_REPO+=")
            kept = [w for w in before if w.startswith(sets) or gh[2] != "create" and not ASSIGN.match(w)]
            gh = [*kept, *gh]
        ran = _runs_in(words, inner)
        if gh is None and (ran or any(cmdwords.SUBSTITUTED.search(w) for w in words)):
            return None  # $(...) beside the call: its words aren't what runs
        changed = changed or gh is not None
        if CUT.search(here) and any(CD.search(r) for r in ran):
            return None
        # the commands that give the call's number run before it, so each block reads them there
        before = [_ran(r, here, depth + 1) for r in ran]
        here = _moved(words, here)
        out.append(" ; ".join([*before, RUN.sub(NUMBER, shlex.join(words if gh is None else gh))]))
    if not changed:
        return None
    return "".join(c + (f" {j} " if i < len(joins) else "") for i, (c, j) in enumerate(zip(out, [*joins, ""])))


def _ran(run: str, here: str, depth: int) -> str:
    """Write out the commands that give a call its PR number, so they can go before the call.

    They're what a $(...) in the folder here runs: its own, each `gh api` call as gh's, after those of each $(...) in
    it, a few levels deep, in the folder that one runs in. A `cd` in it ends with it, so one back to here follows, for
    a `cd` in quotes too, as the blocks follow those. The line is split once, however many $(...) are in it: a hook
    has 5 seconds.
    """
    run = cmdwords.uncommented(run).strip()
    gh = _written(run, here, depth) if depth < 4 else None
    out: list[str] = []
    text, inner = _runs_out(run, numbers=False) if gh is None and depth < 4 else ("", [])
    there = here
    for words in cmdwords.split(text) if inner else []:
        deeper = [_ran(r, there, depth + 1) for r in _runs_in(words, inner)]
        out += [_cd(there), *deeper, _cd(here)] if deeper and there != here else deeper
        there = _moved(words, there)
    return " ; ".join([*out, gh or run, *([_cd(here)] if CD.search(run) else [])])


def _moved(words: list[str], here: str) -> str:
    """Return the folder the line is in after a command that ran here.

    It's the one a `cd` goes to, else here.

    A subshell's ends with it.
    """
    folder = stepwrites.cd_folder(cmdwords.strip(words))
    return here if folder is None else os.path.normpath(os.path.join(here, cmdwords.home_written(folder)))


def _cd(folder: str) -> str:
    return shlex.join(["cd", folder])


def _runs_out(cmd: str, numbers: bool) -> tuple[str, list[str]]:
    """Replace each command written inside a command line with a variable, and list what each one runs.

    It's each $(...) or `...`, written as a variable (RUN), as its own words (a |) would split the command it's in;
    and the command line inside each. numbers: only those that give a PR's number, quotes around one or not.
    """
    out, at = "", 0
    inner: list[str] = []
    for start, end, run in cmdwords.runs(cmd):
        left, right = start, end
        while left and cmd[left - 1] in QUOTES:
            left -= 1
        while cmd[right : right + 1] in QUOTES:
            right += 1
        if not numbers or cmd.endswith("/pulls/", 0, left) and cmd.startswith("/", right):
            out += f"{cmd[at:start]}${{shabash_run_{len(inner)}}}"
            inner.append(run)
            at = end
    return out + cmd[at:], inner


def _runs_in(words: list[str], inner: list[str]) -> list[str]:
    """List the command lines that were written inside a command's words.

    They're those of each $(...) the words had, from _runs_out's.
    """
    return [inner[int(n)] for w in words for n in RUN.findall(w) if int(n) < len(inner)]


_UNREAD: list[str] = []  # a call that does open, ready or merge a PR, but whose words can't be read as gh's


def may_be(method: str, wanted: str) -> bool:
    """Whether a call's method is the one wanted, or one only the shell knows.

    Only the shell knows a variable or a $(...).
    """
    return method == wanted or "$" in method or "`" in method


def call_parts(rest: list[str]) -> tuple[str, str, dict[str, str], set[str], bool]:
    """Split an API call's words into its method, endpoint, fields and where its body comes from.

    They're a `gh api` call's words, after `api`. It gives (its method, upper case, "" when none is named; its
    endpoint; its fields; which of them are typed (-F); whether its body comes from a file).
    """
    method, path, unread = "", "", False
    fields: dict[str, str] = {}
    typed: set[str] = set()
    rest = cmdwords.plain(rest)  # a redirection before the endpoint isn't the endpoint
    i = 0
    while i < len(rest):
        w, nxt = rest[i], rest[i + 1] if i + 1 < len(rest) else ""
        flag, value = w.split("=", 1) if w.startswith("--") and "=" in w else (w, None)
        short = SHORT.fullmatch(w)
        if short:
            flag, value = f"-{short[1]}", short[2]  # -XPUT, -X=PUT, -iXPUT, -fk=v
        if flag in VALUED:
            i += 2 if value is None else 1
            value = nxt if value is None else value
            if flag in ("-X", "--method"):
                method = value.upper()
            elif flag in FIELDS and "=" in value:
                k, v = value.split("=", 1)
                fields[k] = v
                typed |= {k} if flag in TYPED else set()
            elif flag == "--input":
                unread = True
            continue
        if not w.startswith("-") and not path:
            path = w
        i += 1
    return method, path, fields, typed, unread


def _call(words: list[str]) -> list[str] | None:
    """Return the gh PR command that does what one API call does, or None for any other command.

    It's for a `gh api` call opening, readying or merging a PR; _UNREAD for one that is but can't be read.
    """
    if len(words) < 3 or not words[0].endswith("gh") or words[1] != "api":
        return None
    method, path, fields, typed, unread = call_parts(words[2:])
    pulls, one = PULLS.match(path), ONE.match(path)
    if pulls and (may_be(method, "POST") or not method and fields or unread):
        return _UNREAD if unread else _create(_repo(pulls), fields, typed)
    if not one:
        return None  # another call, or a PR's number gh can't be given ({n}, :number): mergeroutes reads it
    repo, n, route = _repo(one), one[3] if PLAIN.fullmatch(one[3]) else NUMBER, one[4]
    how = HOW.get(fields.get("merge_method", "").lower(), "--merge")
    if route == "merge" and may_be(method, "PUT"):
        return ["gh", "pr", "merge", n, *repo, how, *_pairs(fields, (("sha", "--match-head-commit"),
                ("commit_title", "--subject"), ("commit_message", "--body")))]  # fmt: skip
    if route == "ccr/ready_for_review":
        return ["gh", "pr", "ready", n, *repo]
    if route == "ccr/auto_merge" and may_be(method, "PUT"):
        return ["gh", "pr", "merge", n, *repo, "--auto", how]
    return None  # a read of a merge (GET …/merge) or an auto-merge turned off (DELETE): no step gh's checks hold


def _repo(at: re.Match[str]) -> list[str]:
    """Return the flag that names an endpoint's repo to gh, or nothing when gh fills the repo in itself.

    Nothing for gh's own {owner}/{repo} or :owner/:repo, which is the repo GH_REPO names or the folder's, as it is for
    a `gh pr` command with no -R.
    """
    return [] if (at[1], at[2]) in (("{owner}", "{repo}"), (":owner", ":repo")) else ["-R", f"{at[1]}/{at[2]}"]


def _create(repo: list[str], fields: dict[str, str], typed: set[str]) -> list[str]:
    """gh pr create's words for a PR opened through the REST API with these fields."""
    body = fields.get("body")
    file = body[1:] if body is not None and body.startswith("@") and "body" in typed else None
    words = ["gh", "pr", "create", *repo, *_pairs(fields, (("head", "--head"), ("base", "--base"), ("title", "--title")))]  # fmt: skip
    words += ["--body-file", file] if file is not None else ["--body", body] if body is not None else []
    return words + (["--draft"] if fields.get("draft", "").lower() == "true" else [])


def _pairs(fields: dict[str, str], names: tuple[tuple[str, str], ...]) -> list[str]:
    """Each named field given, as gh's flag and its value."""
    return [x for k, flag in names if k in fields for x in (flag, fields[k])]


def read_as_gh(e: Event) -> Event:
    """Return an event with its API calls on PRs read as gh's own commands.

    They're its shell step's `gh api` PR calls (as_gh), and, after a PR opened that way, GitHub's answer read as what
    gh prints: the PR's link alone. The event as it was otherwise.
    """
    inp = e.get("tool_input")
    cmd = inp.get("command") if e.get("tool_name") == "Bash" and isinstance(inp, dict) else None
    gh = as_gh(cmd, str(e.get("cwd") or os.getcwd())) if isinstance(cmd, str) else None
    if gh is None or not isinstance(inp, dict):
        return e
    e["tool_input"] = {**inp, "command": gh}
    if "tool_response" in e and " pr create " in f" {gh} ":
        link = _link(tool_call.reply(e))
        e["tool_response"] = {"stdout": link} if link else e["tool_response"]
    return e


def _link(answer: str) -> str | None:
    """Return the link to a PR that was just opened, from GitHub's answer, or None with no one link.

    It's the answer's html_url, else the one link in a --jq answer.
    """
    try:
        got = json.loads(answer)
    except ValueError:
        links = set(tool_call.PR_URL.findall(answer))
        return links.pop() if len(links) == 1 else None
    url = got.get("html_url") if isinstance(got, dict) else None
    return url if isinstance(url, str) and tool_call.PR_URL.fullmatch(url) else None
