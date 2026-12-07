"""Every merge goes through `gh pr merge` (Robin, 5 Nov: "we need to make sure you can't 'ignore' shabash"). Shabash
checks a merge there (mergegate.py: its checks, its review, the person's merge choices), and a merge made
any other way went around all of it. So Claude's other routes to merging a PR, or marking one ready, are refused, each
naming the `gh` command to run instead, and the REST call that is checked as that command where gh's GraphQL API is
blocked (a Claude cloud session; Robin, 6 Dec). A `gh api` call that opens, readies or merges a PR with its fields
written out never comes here: every hook reads it as the gh command it is (restpr.py, through agentio.normalize), so
what is refused below is a call that can't be read that way: a PR's number as a placeholder, a body from a file, curl,
GraphQL and the tools of GitHub's MCP server and T3 Code:

  route                                          refused, run instead
  gh api -X PUT …/pulls/<n>/merge                gh pr merge <n> --merge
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

Commands are read with their wrappers off (env, command, sudo), and into what `bash -c` and $(...) run. The command
named keeps the merge method asked (squash, rebase). A read of the same API (a GET of …/merge, which says whether a PR
is merged) goes on, and so does a command other than gh api or curl that names a mutation (a grep); a gh api or curl
call whose text names one is refused even when it only searches for the word. Not read: a GraphQL query from a file
(-F query=@x, --input), curl to a host other than api.github.com or a URL in a variable, other programs (wget, xh,
python3 -c). before_tool.held runs this for every such step where the person added the checks-before-merge block
for the repo (blocks.py; Robin, 3 Dec: none until added), the block a merge's own checks wait under.
"""

from __future__ import annotations

import re

import rulebook  # each refusal's rule

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Mapping
    from rulebook import Said

# a PR's merge in GitHub's REST API, its number written out, a placeholder, or in a variable ($N, ${N})
REST_MERGE = re.compile(r"/pulls/([0-9]+|\{[^}]*\}|:[a-z_]+|\$\{?\w+\}?)/merge\b")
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
PR_OPEN = re.compile(r"repos/[^/\s]+/[^/\s]+/pulls/?(?=$|[?\s\"'])")  # a PR opened through the REST API (POST)
BRANCH_MERGE = re.compile(r"repos/[^/\s]+/[^/\s]+/merges\b")  # a branch merged into another with no PR at all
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
# the line the person sees, by what the refused call did (the rule audit, 14 Nov: a PR opened this way was called a
# merge), in their one home, shabash_line, which the cloud hook's are held equal to
from shabash_line import HELD_MARKED_READY as READY_LINE, HELD_OPENED as OPENED_LINE, HELD_ROUTE as MERGED_LINE


# T3 Code's own tools for a PR, as the hook gets them (Cursor's MCP:<server>:<tool>, or MCP:<tool>, made mcp__ names by
# agentio.normalize): its server is "t3-code" (pingdotgg/t3code apps/server/src/orchestration-v2/Adapters/
# ClaudeAdapterV2.ts, mcpServers), its tools pull_request_create, pull_request_update and pull_request_merge
# (apps/server/src/mcp/toolkits/pullRequests). Cursor's docs give MCP:<tool> with no server, so mcp__<tool> is read too.
T3_TOOLS = ("pull_request_create", "pull_request_update", "pull_request_merge")
T3_PREFIXES = ("mcp__t3-code__", "mcp__")


def _t3(tool: str, inp: Mapping[str, object]) -> tuple[str, str] | None:
    """(the refusal, its line) for T3 Code's tool that opens, marks ready or merges a PR around `gh`, else None: an
    update that doesn't mark it ready (a title, a label) goes on."""
    name = next((tool[len(p) :] for p in T3_PREFIXES if tool.startswith(p) and tool[len(p) :] in T3_TOOLS), "")
    n = inp.get("number") or "<number>"
    repo = f" -R {inp['repository']}" if inp.get("repository") else ""
    if name == "pull_request_merge":
        how = _how(str(inp.get("method") or "")) + (
            " --auto" if inp.get("auto") is True else ""
        )  # GitHub waits, as asked
        return REFUSED.format(
            verb="merge", route="merge through T3 Code's tool", instead=f"gh pr merge {n}{repo} {how}"
        ), MERGED_LINE
    if name == "pull_request_update" and inp.get("ready") is True:
        return REFUSED.format(
            verb="ready", route="mark-ready through T3 Code's tool", instead=f"gh pr ready {n}{repo}"
        ), READY_LINE
    if name == "pull_request_create":
        route = "PR opened through T3 Code's tool"
        return OPEN_REFUSED.format(
            route=route
        ) + " Then link it to this thread with T3 Code's `link_pull_request`.", OPENED_LINE
    return None


def held(tool: str, inp: Mapping[str, object]) -> tuple[Said, str] | None:
    """(why this step is refused as a merge, mark-ready or PR opened around `gh`, the line the person sees), or None."""
    t3 = _t3(tool, inp) if tool.startswith("mcp__") else None
    if t3:
        got: tuple[str, str] | None = t3
    elif tool.startswith("mcp__") and tool.endswith("merge_pull_request"):
        n = inp.get("pullNumber") or inp.get("pull_number") or "<number>"
        repo = f" -R {inp['owner']}/{inp['repo']}" if inp.get("owner") and inp.get("repo") else ""
        how = _how(str(inp.get("merge_method") or ""))
        got = (
            REFUSED.format(
                verb="merge", route="merge through GitHub's MCP tool", instead=f"gh pr merge {n}{repo} {how}"
            ),
            MERGED_LINE,
        )
    else:
        cmd = inp.get("command") if tool == "Bash" else None
        got = _in(cmd, 0) if isinstance(cmd, str) and ("api" in cmd or "curl" in cmd) else None
    return (rulebook.held("R-merge-routes", got[0] + REST_TOO[got[1]]), got[1]) if got else None


# the REST call each refusal also names: where gh's GraphQL API is blocked (a Claude cloud session), `gh pr create`,
# `gh pr ready` and `gh pr merge` can't run, and this call is read as them, with the same checks (restpr.py)
REST_TOO = {
    line: f" Where gh's GraphQL API is blocked (a Claude cloud session), run `{call}`: Shabash checks it the same way."
    for line, call in (
        (OPENED_LINE, "gh api repos/<owner>/<repo>/pulls -f title=<title> -f head=<branch> -f base=<branch> -f body=<body>"),
        (READY_LINE, "gh api -X POST repos/<owner>/<repo>/pulls/<number>/ccr/ready_for_review"),
        (MERGED_LINE, "gh api -X PUT repos/<owner>/<repo>/pulls/<number>/merge -f merge_method=<merge|squash|rebase>"),
    )
}  # fmt: skip


INSIDE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")  # a command run inside another's words: $(...) or `...`


def _in(cmd: str, depth: int) -> tuple[str, str] | None:
    """Why a command line is refused, read command by command with wrappers off (cmdwords: env, command, sudo...),
    and into what `bash -c` runs and what $(...) runs, a few levels deep."""
    import cmdwords

    if depth > 3:
        return None
    for m in INSIDE.finditer(cmd):
        why = _in(m.group(1) or m.group(2) or "", depth + 1)
        if why:
            return why
    for words in cmdwords.commands(cmd):
        inner = cmdwords.shell_c(words)
        why = _in(inner, depth + 1) if inner is not None else _call(words)
        if why:
            return why
    return None


def _call(words: list[str]) -> tuple[str, str] | None:
    """(why one command, its words, is refused, the person's line): a gh api or curl call that merges a PR, marks it
    ready or opens one."""
    if len(words) >= 2 and words[0].endswith("gh") and words[1] == "api":
        route, rest = "`gh api` call", words[2:]
    elif words and words[0].endswith("curl"):
        route, rest = "curl to GitHub's API", words[1:]
        if not any("api.github.com" in w for w in rest):
            return None
    else:
        return None
    text = " ".join(rest)
    m = REST_MERGE.search(text)
    how = _how(next((w.split("=", 1)[1] for w in rest if w.startswith("merge_method=")), ""))
    if m and _method(rest) == "PUT":
        n = m.group(1) if m.group(1).isdigit() else "<number>"
        return REFUSED.format(verb="merge", route=route, instead=f"gh pr merge {n} {how}"), MERGED_LINE
    posts = _posts(rest)
    if PR_OPEN.search(text) and posts or "createPullRequest" in text:
        return OPEN_REFUSED.format(route=route), OPENED_LINE
    if BRANCH_MERGE.search(text) and posts:  # gh api and curl post once fields or data are given
        return (
            REFUSED.format(verb="merge", route=route, instead="gh pr create, then gh pr merge <its number> --merge"),
            MERGED_LINE,
        )
    if any(x in text for x in MERGES):
        return REFUSED.format(verb="merge", route=route, instead=f"gh pr merge <the PR's number> {how}"), MERGED_LINE
    if READY in text:
        return REFUSED.format(verb="ready", route=route, instead="gh pr ready <the PR's number>"), READY_LINE
    return None


def _how(method: str) -> str:
    """gh pr merge's flag for the merge method a refused call asked for: squash, rebase, else a merge commit."""
    return {"squash": "--squash", "rebase": "--rebase"}.get(method.strip("\"'").lower(), "--merge")


def sends_body(word: str) -> bool:
    """Whether one word sends a body: a BODY_FLAGS flag, alone or with its value joined (--field=k=v, -fk=v, -d'{}');
    curl's own short flags (-fsSL) carry no `=` and aren't one."""
    if word in BODY_FLAGS or any(f.startswith("--") and word.startswith(f + "=") for f in BODY_FLAGS):
        return True
    return len(word) > 2 and (word.startswith("-d") or (word[:2] in ("-f", "-F") and "=" in word))


def _posts(words: list[str]) -> bool:
    """Whether a gh api or curl call POSTs: its method, else whether it sends a body (a -X GET with fields is a read,
    its fields the query)."""
    method = _method(words)
    return method == "POST" if method else any(sends_body(w) for w in words)


def _method(words: list[str]) -> str:
    """The HTTP method a gh api or curl call names (-X, --method, --request), upper case; "" when it names none."""
    for i, w in enumerate(words):
        if w in ("-X", "--method", "--request") and i + 1 < len(words):
            return words[i + 1].upper()
        for flag in ("--method=", "--request=", "-X"):
            if w.startswith(flag) and len(w) > len(flag):
                return w[len(flag) :].upper()
    return ""
