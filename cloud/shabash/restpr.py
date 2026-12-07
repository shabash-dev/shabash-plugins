"""A PR opened, marked ready or merged through GitHub's REST API with `gh api`, read as the `gh pr` command it is, so
every hook checks it the way it checks that command (Robin, 6 Dec: "Yes" to letting the REST calls through with the
same checks). In a Claude cloud session GitHub's GraphQL API is blocked, and `gh pr create`, `gh pr ready` and
`gh pr merge` use it, so there `gh api` is the agent's only way to open, ready or merge a PR; mergeroutes.py refused
it, which left the agent no route at all.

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
html_url) as gh prints it. A command whose call can't be read that way stays as it was, and mergeroutes refuses it,
naming the command to run: a body from a file (--input), a PR's number written as a placeholder ({n}, :number), a
command line with a heredoc other than a description written inline (tool_call.inlined), or with $(...) in a command
beside the call. curl isn't read: `gh api` is the one REST route the refusal names.
"""

from __future__ import annotations

import json, re, shlex

import cmdwords, tool_call

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event

# gh api's own flags that take the next word as their value
VALUED = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "--hostname", "--input",
          "-q", "--jq", "-t", "--template", "--cache", "-p", "--preview"}  # fmt: skip
FIELDS = {"-f", "--raw-field", "-F", "--field"}
TYPED = ("-F", "--field")  # a typed field: its @<file> value is the file's text
# the endpoint, after an optional host: a repo's PRs, or one PR's merge, ready or auto-merge route
PULLS = re.compile(r"^(?:https://api\.github\.com)?/?repos/([^/\s]+)/([^/\s]+)/pulls/?$")
ONE = re.compile(r"^(?:https://api\.github\.com)?/?repos/([^/\s]+)/([^/\s]+)/pulls/(\d+|\$\{?\w+\}?)/(merge|ccr/ready_for_review|ccr/auto_merge)$")  # fmt: skip
HOW = {"squash": "--squash", "rebase": "--rebase"}  # gh pr merge's flag for a merge method; else --merge


def as_gh(cmd: str) -> str | None:
    """The command with each `gh api` call that opens, readies or merges a PR written as its `gh pr` command, the
    other commands as they were, joined as they were; None when it has no such call, or one that can't be read."""
    if "api" not in cmd or "pulls" not in cmd:
        return None  # two string tests for every other step
    text = tool_call.inlined(cmd)
    if cmdwords.without_heredocs(text) != text:
        return None  # a heredoc's text isn't the command's words: read as it was
    found, joins = cmdwords.split_joined(text)
    out, changed = [], False
    for words in found:
        gh = _call(cmdwords.strip(words))
        if gh is _UNREAD:
            return None
        if gh is None and any(cmdwords.SUBSTITUTED.search(w) for w in words):
            return None  # $(...) beside the call: its words aren't what runs
        changed = changed or gh is not None
        out.append(shlex.join(gh if isinstance(gh, list) else words))
    if not changed:
        return None
    return "".join(c + (f" {j} " if i < len(joins) else "") for i, (c, j) in enumerate(zip(out, [*joins, ""])))


_UNREAD: list[str] = []  # a call that does open, ready or merge a PR, but whose words can't be read as gh's


def _call(words: list[str]) -> list[str] | None:
    """gh's words for one command that is a `gh api` call opening, readying or merging a PR; _UNREAD for one that is
    but can't be read; None for any other command."""
    if len(words) < 3 or not words[0].endswith("gh") or words[1] != "api":
        return None
    method, path, unread = "", "", False
    fields: dict[str, str] = {}
    typed: set[str] = set()
    i, rest = 0, words[2:]
    while i < len(rest):
        w, nxt = rest[i], rest[i + 1] if i + 1 < len(rest) else ""
        flag, value = w.split("=", 1) if w.startswith("--") and "=" in w else (w, None)
        if len(flag) > 2 and flag[:2] in ("-X", "-f", "-F") and not flag.startswith("--"):
            flag, value = flag[:2], flag[2:]  # -XPUT, -fk=v
        if flag in VALUED:
            value = nxt if value is None else value
            i += 2 if w == flag else 1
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
    pulls, one = PULLS.match(path), ONE.match(path)
    if pulls and (method == "POST" or not method and fields or unread):
        return _UNREAD if unread else _create(f"{pulls[1]}/{pulls[2]}", fields, typed)
    if not one:
        return None  # another call, or a PR's number gh can't be given ({n}, :number): mergeroutes reads it
    repo, n, route = f"{one[1]}/{one[2]}", one[3], one[4]
    how = HOW.get(fields.get("merge_method", "").lower(), "--merge")
    if route == "merge" and method == "PUT":
        return ["gh", "pr", "merge", n, "-R", repo, how, *_pairs(fields, (("sha", "--match-head-commit"),
                ("commit_title", "--subject"), ("commit_message", "--body")))]  # fmt: skip
    if route == "ccr/ready_for_review":
        return ["gh", "pr", "ready", n, "-R", repo]
    if route == "ccr/auto_merge" and method == "PUT":
        return ["gh", "pr", "merge", n, "-R", repo, "--auto", how]
    return None  # a read of a merge (GET …/merge) or an auto-merge turned off (DELETE): no step gh's checks hold


def _create(repo: str, fields: dict[str, str], typed: set[str]) -> list[str]:
    """gh pr create's words for a PR opened through the REST API with these fields."""
    body = fields.get("body")
    file = body[1:] if body is not None and body.startswith("@") and "body" in typed else None
    words = ["gh", "pr", "create", "-R", repo, *_pairs(fields, (("head", "--head"), ("base", "--base"), ("title", "--title")))]  # fmt: skip
    words += ["--body-file", file] if file is not None else ["--body", body] if body is not None else []
    return words + (["--draft"] if fields.get("draft", "").lower() == "true" else [])


def _pairs(fields: dict[str, str], names: tuple[tuple[str, str], ...]) -> list[str]:
    """Each named field given, as gh's flag and its value."""
    return [x for k, flag in names if k in fields for x in (flag, fields[k])]


def read_as_gh(e: Event) -> Event:
    """The event with its shell step's `gh api` PR calls read as gh's (as_gh), and, after a PR opened that way,
    GitHub's answer read as what gh prints: the PR's link alone. The event as it was otherwise."""
    inp = e.get("tool_input")
    cmd = inp.get("command") if e.get("tool_name") == "Bash" and isinstance(inp, dict) else None
    gh = as_gh(cmd) if isinstance(cmd, str) else None
    if gh is None or not isinstance(inp, dict):
        return e
    e["tool_input"] = {**inp, "command": gh}
    if "tool_response" in e and " pr create " in f" {gh} ":
        link = _link(tool_call.reply(e))
        e["tool_response"] = {"stdout": link} if link else e["tool_response"]
    return e


def _link(answer: str) -> str | None:
    """The PR's page from GitHub's answer to a PR opened (its html_url), else the one link in a --jq answer."""
    try:
        got = json.loads(answer)
    except ValueError:
        links = set(tool_call.PR_URL.findall(answer))
        return links.pop() if len(links) == 1 else None
    url = got.get("html_url") if isinstance(got, dict) else None
    return url if isinstance(url, str) and tool_call.PR_URL.fullmatch(url) else None
