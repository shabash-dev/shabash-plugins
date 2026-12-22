"""Refuse every route to merging a PR but GitHub's own command, so none skips Shabash's checks.

That command is `gh pr merge`.

Shabash checks a merge there (mergegate.py: its checks, its review, the person's merge choices), and a merge made any
other way went around all of it. So Claude's other routes to merging a PR, or marking one ready, are refused, each
naming the `gh` command to run instead, and the REST call that is checked as that command where gh's GraphQL API is
blocked (a Claude cloud session). A `gh api` call that opens, readies or merges a PR with its fields written out never
comes here: every hook reads it as the gh command it is (restpr.py, through agentio.normalize), so what is refused
below is a call that can't be read that way: a PR's number as a placeholder, a PR opened with a body from a file, a
call in a loop, an if or a line handed to a shell, curl, GraphQL and the tools of GitHub's MCP server and T3 Code:

  route                                          refused, run instead
  gh api -X PUT …/pulls/<n>/merge                gh pr merge <n> --merge
    and a cloud session's …/ccr/auto_merge
  gh api …/pulls/<n>/ccr/ready_for_review        gh pr ready <n>
  gh api graphql: mergePullRequest,              gh pr merge <the PR's number> --merge
    enablePullRequestAutoMerge
  gh api graphql: markPullRequestReadyForReview  gh pr ready <the PR's number>
  curl to api.github.com, the same calls         the same
  GitHub's MCP tool *merge_pull_request          gh pr merge <pullNumber> -R <owner>/<repo> --merge
  T3 Code's tools (T3_TOOLS), which T3 Code       the same, by its number and repository:
    gives the agents it runs:
    pull_request_merge                           gh pr merge <number> --merge
    pull_request_update with ready true          gh pr ready <number>
    pull_request_create                          gh pr create, then T3 Code's link_pull_request

  gh api / curl: POST repos/<o>/<r>/pulls,      gh pr create
    GraphQL createPullRequest (a PR opened)
  gh api / curl: POST repos/<o>/<r>/merges,     gh pr create, then gh pr merge
    GraphQL mergeBranch (a branch merged with no PR)

Commands are read with their wrappers off (env, command, sudo), after a shell's own words (do, then, if, !, a case's
x)), and into what `bash -c`, `bash -lc`, `eval` and $(...) run. A REST call is known by its endpoint, never by text in
its fields, a GraphQL mutation only in a call to graphql, and a method in a variable counts as one that merges. The
command named keeps the merge method asked (squash, rebase). A read of the same API (a GET of …/merge, which says
whether a PR is merged) goes on, and so does a comment, a search or a grep that names a mutation. A call written in
$(...) or backquotes is refused in quotes too, where no shell runs it (a note that quotes one): the same text in a
heredoc, or handed to another program, does run. Not read: a GraphQL query from a file (-F query=@x, --input), an
endpoint whose …/pulls/ is in a variable ($URL/merge), curl to a host other than api.github.com or after its --next,
curl to GraphQL with a {graphql,x} list or with GitHub's host only in a header, --resolve or --connect-to, other
programs (wget, xh, python3 -c). before_tool.held runs this for every such step where the person added a block for the
repo that holds it (blocks.py; none until added): checks-before-merge for each route above, and for a merge every
other block that holds a `gh pr merge`, and wherever the person merges one kind of PR themselves
(before_tool._routes_held). A merge that names another ticked repo is held by that repo's blocks, not the folder's
(held's own).
"""

from __future__ import annotations

import functools, re


TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Callable, Iterator, Mapping
    from rulebook import Said, Yes

    # a call that's refused: why, the line the person sees, and the repos it names, "" for one that names none
    Route = tuple[str, str, tuple[str, ...]]
    Names = Callable[[], tuple[str, ...]]  # gives the ticked repos' names (OnGitHub.names)

# the endpoint of one PR's merge, or of a Claude cloud session's auto-merge or mark-ready, its number written any way
# (4, {n}, :number, $N, and ${URL##*/}, whose / is its own), a redirection joined to its end or not (merge>/dev/null)
ONE_PR = re.compile(
    r"/pulls/((?:\$\{[^}]*\}|\$(?!\{)|[^/$])+)/(merge|ccr/auto_merge|ccr/ready_for_review)/?(?:[?<>].*)?$"
)
# the flags that make gh api or curl send a body, and so POST: fields, a body file (gh api --input) or curl's data
BODY_FLAGS = (
    "-f",
    "-F",
    "--field",
    "--raw-field",
    "--input",
    "-d",
    "--data",
    "--data-raw",
    "--data-binary",
    "--data-urlencode",
    "--json",
)
# a PR opened through the REST API (POST), or a branch merged into another with no PR at all; the repo may be a variable
REPO_POST = re.compile(r"repos/(?:[^/\s]+/[^/\s]+|\$[^/\s]+)/(pulls|merges)(?:[$`].*|/?(?:[?#<>].*)?)$")
PATH_END = re.compile(r"[?#<>]")  # what follows an endpoint's path: a query, a fragment, a redirect written beside it
MERGES = ("mergePullRequest", "enablePullRequestAutoMerge", "mergeBranch")
READY = "markPullRequestReadyForReview"
OPEN_REFUSED = (
    "Shabash checks a new PR at `gh pr create` (its thread, its size, whether it's Claude's to open), so this {route} "
    "isn't run. Run `gh pr create` instead."
)
REFUSED = (
    "Shabash checks a merge at `gh pr {verb}` (its checks, its review and the person's merge choices), so this "
    "{route} isn't run. Run `{instead}` instead."
)
# the line the person sees, by what the refused call did, so a PR opened this way is never called a merge, in their
# one home, shabash_line, which the cloud hook's are held equal to
from chat_lines import HELD_MARKED_READY as READY_LINE, HELD_OPENED as OPENED_LINE, HELD_ROUTE as MERGED_LINE


# T3 Code's own tools for a PR, as the hook gets them (Cursor's MCP:<server>:<tool>, or MCP:<tool>, made mcp__ names by
# agentio.normalize): its server is "t3-code" (pingdotgg/t3code apps/server/src/orchestration-v2/Adapters/
# ClaudeAdapterV2.ts, mcpServers), its tools pull_request_create, pull_request_update and pull_request_merge
# (apps/server/src/mcp/toolkits/pullRequests). Cursor's docs give MCP:<tool> with no server, so mcp__<tool> is read too.
T3_TOOLS = ("pull_request_create", "pull_request_update", "pull_request_merge")
T3_PREFIXES = ("mcp__t3-code__", "mcp__")


def _t3(tool: str, inp: Mapping[str, object]) -> Route | None:
    """Refuse another app's tool that opens a PR, marks one ready or merges one, or return None.

    The tools are T3 Code's, and those go around `gh`. An update that doesn't mark it ready (a title, a label)
    goes on.
    """
    name = next((tool[len(p) :] for p in T3_PREFIXES if tool.startswith(p) and tool[len(p) :] in T3_TOOLS), "")
    n = inp.get("number") or "<number>"
    named = str(inp.get("repository") or "")
    repo = f" -R {named}" if named else ""
    if name == "pull_request_merge":
        how = _how(str(inp.get("method") or "")) + (
            " --auto" if inp.get("auto") is True else ""
        )  # GitHub waits, as asked
        return (
            REFUSED.format(
                verb="merge",
                route="merge through T3 Code's tool",
                instead=f"gh pr merge {n}{repo} {how} {_pin(_sha(inp.get('expectedHeadSha')))}",
            ),
            MERGED_LINE,
            (_owner_name(named),),
        )
    if name == "pull_request_update" and inp.get("ready") is True:
        return (
            REFUSED.format(verb="ready", route="mark-ready through T3 Code's tool", instead=f"gh pr ready {n}{repo}"),
            READY_LINE,
            (_owner_name(named),),
        )
    if name == "pull_request_create":
        route = "PR opened through T3 Code's tool"
        return (
            OPEN_REFUSED.format(route=route) + " Then link it to this thread with T3 Code's `link_pull_request`.",
            OPENED_LINE,
            (_owner_name(named),),
        )
    return None


EVERY = (MERGED_LINE, READY_LINE, OPENED_LINE)


# the repo in a REST endpoint, whatever the endpoint starts with: a host, its port, curl's --url=
IN_REPO = re.compile(r"(?:^|/)repos/([^/\s]+/[^/\s]+)/")
GIVEN = ("{owner}/{repo}", ":owner/:repo")  # gh's own words for the repo GH_REPO names, else the folder's


def _owner_name(said: str) -> str:
    """A repo as Route has it: owner/name from any way gh takes one, "" for one that isn't written out."""
    import mergegate

    return mergegate.repo_named(["--repo=" + said]) or ""


def named(tool: str, inp: Mapping[str, object], names: Names) -> list[str]:
    """List the GitHub repos a step merges in by a route Shabash refuses.

    They're owner/name, merged in around `gh`: those written out in the step, and each of names (the ticked
    repos') a variable in it may spell (ghsteps.spellings).

    GraphQL gives a PR by GitHub's own ID for it, which names no repo.
    """
    merged = [repo for _, line, repos in _refused(tool, inp, names) if line == MERGED_LINE for repo in repos]
    return [repo for repo in dict.fromkeys(merged) if repo]


def held(
    yes: Yes,
    tool: str,
    inp: Mapping[str, object],
    routes: tuple[str, ...] = EVERY,
    own: Callable[[str], bool] | None = None,
    names: Names = tuple,
) -> tuple[Said, str] | None:
    """Refuse a step that merges a PR, marks one ready or opens one by a route Shabash can't check.

    It gives (why this step is refused as one of those around `gh`, the line the person sees), or None. Only the
    calls whose lines are in routes are refused here; a step that does another goes on.

    Whether a repo a merge names (Route: "" where it can't be told) is this repo's to hold is own's to say; a
    merge that may be of one that is, is refused. The ticked repos' names come from names, each a repo own is
    asked about where a variable in the step may spell it, asked only for a step with a variable in it.
    """
    for why, line, repos in _refused(tool, inp, names):
        if line in routes and (not own or line != MERGED_LINE or any(map(own, repos or ("",)))):
            return yes.refuse(why + REST_TOO[line]), line
    return None


def _refused(tool: str, inp: Mapping[str, object], names: Names) -> tuple[Route, ...]:
    """List each call in a step that merges a PR, marks one ready or opens one by a refused route.

    Each goes around `gh`, and they're in the order they're refused. The argument names is as held's.
    """
    cmd = inp.get("command")
    if tool == "Bash":
        if not isinstance(cmd, str) or not ("api" in cmd or "curl" in cmd):
            return ()
        return _in_line(cmd, names() if "$" in cmd else ())
    t3 = _t3(tool, inp) if tool.startswith("mcp__") else None
    if t3 or not (tool.startswith("mcp__") and tool.endswith("merge_pull_request")):
        return (t3,) if t3 else ()
    n = inp.get("pullNumber") or inp.get("pull_number") or "<number>"
    repo = f"{inp['owner']}/{inp['repo']}" if inp.get("owner") and inp.get("repo") else ""
    how = (f"-R {repo} " if repo else "") + _how(str(inp.get("merge_method") or ""))
    why = REFUSED.format(
        verb="merge", route="merge through GitHub's MCP tool", instead=f"gh pr merge {n} {how} {_pin()}"
    )
    return ((why, MERGED_LINE, (_owner_name(repo),)),)


@functools.lru_cache(maxsize=2)  # each repo's blocks ask about the same command
def _in_line(cmd: str, names: tuple[str, ...]) -> tuple[Route, ...]:
    found = dict.fromkeys(_in(cmd, 0, cmd, names))
    if not any(repo in GIVEN for _, _, repos in found for repo in repos):
        return tuple(found)
    given = _given(cmd, names)
    return tuple(
        (why, line, tuple(n for r in repos for n in (given if r in GIVEN else [r]))) for why, line, repos in found
    )


def _given(cmd: str, names: tuple[str, ...]) -> list[str]:
    """List the repos a command's calls mean when they leave the repo for the GitHub command to fill in.

    They write one of GIVEN, which may stand for each repo that GH_REPO names where one of them runs, "" where
    it names none, and each of names a variable in it may spell (ghsteps.spellings).
    """
    import ghsteps

    calls = [(_call(words), repos) for words, repos in ghsteps.api_calls(cmd)]
    given = [repo for call, repos in calls if call and any(r in GIVEN for r in call[2]) for repo in repos]
    spelled = [s for r in given for s in ((r,) if r == ghsteps.ANY_REPO else ghsteps.spellings(r, cmd, names))]
    return list(dict.fromkeys(map(_owner_name, spelled))) or [""]


# the REST call each refusal also names: where gh's GraphQL API is blocked (a Claude cloud session), `gh pr create`,
# `gh pr ready` and `gh pr merge` can't run, and this call is read as them, with the same checks (restpr.py)
REST_TOO: dict[str, str] = {
    line: f" Where gh's GraphQL API is blocked (a Claude cloud session), run `{call}`: Shabash checks it the same way."
    for line, call in (
        (OPENED_LINE, "gh api repos/<owner>/<repo>/pulls -f title=<title> -f head=<branch> -f base=<branch> -f body=<body>"),
        (READY_LINE, "gh api -X POST repos/<owner>/<repo>/pulls/<number>/ccr/ready_for_review"),
        (MERGED_LINE, "gh api -X PUT repos/<owner>/<repo>/pulls/<number>/merge -f merge_method=<merge|squash|rebase>"),
    )
}  # fmt: skip


INSIDE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")  # a command run inside another's words: $(...) or `...`
# curl's short flags as one word up to -X (those before it take no value), and the method joined to it: -sXPUT
CURL_X = re.compile(r"-[aBfgGiIjJklLMnNOpqRsSvVZ0-6#]*X(.*)")


def _in(cmd: str, depth: int, line: str, names: tuple[str, ...]) -> Iterator[Route]:
    """Yield each refused call in a command line, and in the commands it runs inside others.

    It's read command by command with wrappers off (cmdwords: env, command, sudo...), and into what `bash -c` or
    `eval` runs and what $(...) runs, a few levels deep. The whole command is line, whose variables an
    endpoint's repo may be written into (_repos), and names is as held's.
    """
    import cmdwords

    if depth > 3:
        return
    # what each $(...) runs, and each text shaped like one, as an apostrophe in a heredoc can hide the first
    shaped = [m[1] or m[2] or "" for m in INSIDE.finditer(cmd)]
    for inside in dict.fromkeys([r[2] for r in cmdwords.runs(cmd)] + shaped):
        yield from _in(inside, depth + 1, line, names)
    # the line as it's written, then with each $(...) as one word, so one's own spaces and pipes don't split the call
    # it's in: both, as a ` in quoted text can pair with a later one and take a command between them out of the second
    for written in dict.fromkeys((cmd, _outer(cmdwords.without_heredocs(cmd)))):
        for found in cmdwords.commands(written):
            words = cmdwords.led(found)
            inner = cmdwords.handed(words)
            if inner is not None:
                yield from _in(inner, depth + 1, line, names)
                continue
            call = _call(words, line, names)
            if call:
                yield call


def _outer(cmd: str) -> str:
    """Return a command line with each command substitution in it written as a variable.

    Those are each $(...) and `...` in it: those it runs, then any text shaped like one, the innermost first.
    """
    import cmdwords

    parts, at = [], 0
    for start, end, _ in cmdwords.runs(cmd):
        parts.append(cmd[at:start])
        at = end
    cmd = "$RUN".join([*parts, cmd[at:]])
    n = 1
    while n:
        cmd, n = INSIDE.subn("$RUN", cmd)
    return cmd


def _may_be_graphql(end: str) -> bool:
    """Whether an endpoint is GitHub's GraphQL one, or could be once the shell fills it in.

    It could be when only the shell knows its last part ($EP, https://api.github.com/$P, $(cat ep)), unless it's
    under repos/.
    """
    path = PATH_END.split(end, maxsplit=1)[0].rstrip("/")
    last = path.rsplit("/", 1)[-1]
    if last == "graphql":
        return True
    known = "$" not in path and "`" not in path
    return not known and "repos/" not in path and ("$" in last or "`" in last or last.endswith((")", "}")))


def _call(words: list[str], line: str = "", names: tuple[str, ...] = ()) -> Route | None:
    """Return why one command is refused for merging, marking ready or opening a PR, or None.

    The command is given as its words, and it's a gh api or curl call that does one of these, by its endpoints.
    A merge comes first where one call does more. The arguments line and names are as _repos has them.
    """
    import restpr

    if len(words) >= 2 and words[0].endswith("gh") and words[1] == "api":
        route, rest = "`gh api` call", words[2:]
        method, path = restpr.call_parts(rest)[:2]
        ends = [path]
    elif words and words[0].endswith("curl"):
        route, rest = "curl to GitHub's API", words[1:]
        method, ends = _curl_method(rest), [w for w in rest if "api.github.com" in w]
        if not ends:
            return None
    else:
        return None
    text = " ".join(rest)
    ones = [m for m in map(ONE_PR.search, ends) if m]
    merged = [m for m in ones if m[2] != "ccr/ready_for_review" and restpr.may_be(method, "PUT")]
    readied = [m for m in ones if m[2] == "ccr/ready_for_review"]
    how = _how(next((w.split("=", 1)[1] for w in rest if w.startswith("merge_method=")), ""))
    sha = next((w.split("=", 1)[1] for w in rest if w.startswith("sha=")), None)  # the REST merge's own pin
    n = next((m[1] for m in merged or readied if m[1].isdigit()), "<number>")
    filled = ("",) if "$" in text or "`" in text else ()  # a word the shell fills in may name another repo
    if merged:
        auto = " --auto" if merged[0][2] == "ccr/auto_merge" else ""
        return (
            REFUSED.format(verb="merge", route=route, instead=f"gh pr merge {n}{auto} {how} {_pin(sha)}"),
            MERGED_LINE,
            _repos(merged, line, names) + filled,
        )
    # its method, else whether it sends a body: a -X GET's fields are its query
    posts = restpr.may_be(method, "POST") if method else any(sends_body(w) for w in rest)
    posted = [m for m in map(REPO_POST.search, ends) if m and posts]
    merges, pulls = ([m for m in posted if m[1] == what] for what in ("merges", "pulls"))
    query = text if any(map(_may_be_graphql, ends)) else ""
    if merges:  # gh api and curl post once fields or data are given
        return (
            REFUSED.format(
                verb="merge", route=route, instead=f"gh pr create, then gh pr merge <its number> --merge {_pin()}"
            ),
            MERGED_LINE,
            _repos(merges, line, names) + filled,
        )
    if any(x in query for x in MERGES):
        return (
            REFUSED.format(verb="merge", route=route, instead=f"gh pr merge <the PR's number> {how} {_pin()}"),
            MERGED_LINE,
            ("",),
        )
    if readied:
        return (
            REFUSED.format(verb="ready", route=route, instead=f"gh pr ready {n}"),
            READY_LINE,
            _repos(readied, line, names),
        )
    if pulls or "createPullRequest" in query:
        return OPEN_REFUSED.format(route=route), OPENED_LINE, _repos(pulls, line, names) or ("",)
    if READY in query:
        return REFUSED.format(verb="ready", route=route, instead="gh pr ready <the PR's number>"), READY_LINE, ("",)
    return None


def _repos(ends: list[re.Match[str]], line: str = "", names: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Return the repos named by the endpoints a call was refused for.

    Each is as Route has it. With them goes each of names (the ticked repos') a variable line writes in may make
    it (ghsteps.spellings: repos/$R/pulls/1/merge after R=o/r).
    """
    import ghsteps

    texts = [t for m in ends for t in (ghsteps.spellings(m.string, line, names, "repos/{}/") if line else (m.string,))]
    found = [(IN_REPO.search(t), t) for t in texts]
    said = [m[1] if m and "/.." not in t and "%" not in t else "" for m, t in found]
    return tuple(dict.fromkeys(r if r in GIVEN else _owner_name(r) for r in said))


def _sha(given: object) -> str | None:
    """Return the head a refused merge already named, so the merge Shabash suggests keeps it.

    T3 Code's merge names it as expectedHeadSha."""
    return given if isinstance(given, str) and given else None


def _pin(head: str | None = None) -> str:
    """Give the flag that pins the suggested merge to the commit its checks passed on.

    That's head when the refused call named one; gitwho.head_pin words it."""
    import gitwho

    return gitwho.head_pin(head)


def _how(method: str) -> str:
    """Return the flag for the merge method a refused call asked for, a merge commit when it named neither.

    The flag is gh pr merge's, for squash or rebase, else a merge commit.
    """
    return {"squash": "--squash", "rebase": "--rebase"}.get(method.strip("\"'").lower(), "--merge")


def sends_body(word: str) -> bool:
    """Whether one word of a command sends a request body.

    It does when it's a BODY_FLAGS flag, alone or with its value joined (--field=k=v, -fk=v, -d'{}'); curl's own
    short flags (-fsSL) carry no `=` and aren't one.
    """
    if word in BODY_FLAGS or any(f.startswith("--") and word.startswith(f + "=") for f in BODY_FLAGS):
        return True
    return len(word) > 2 and (word.startswith("-d") or (word[:2] in ("-f", "-F") and "=" in word))


def _curl_method(words: list[str]) -> str:
    """Return the HTTP method a curl call names, in upper case, or nothing when it names none.

    It's named with -X, --request or -sXPUT, and "" stands for none.
    """
    for i, w in enumerate(words):
        short = CURL_X.fullmatch(w)
        if w == "--request" or short and not short[1]:
            return words[i + 1].upper() if i + 1 < len(words) else ""
        if short or w.startswith("--request="):
            return (short[1] if short else w.split("=", 1)[1]).upper()
    return ""
