"""The notes about a chat's issue, after its agent opens a PR: suggested links, confirmed by you.

A chat with no issue: the note gives the agent the person's open issues (openissues.py's file, never a tracker) and
asks it to name the one or two that fit, or a project, through Shabash's helper (`name_issue`), or nothing. It never
asks the person: Shabash shows the suggestion on Threads, where they press Link or Not this. Each PR's note asks
again while the chat isn't linked, without what they said Not this to.

A linked chat: when the PR just opened doesn't name the chat's key, the note asks the agent to add `Part of KEY` to
it (a thread's PR), or `Fixes KEY` or `Part of KEY` (the chat's PR into the default branch).

Both are notes, never a block (rule 3), in every agent's own answer, as the other after-tool notes are."""

from __future__ import annotations

import os, re

import base, chatlog, issuekeys, note_text, openissues, own, rulebook, tool_call

TYPE_CHECKING = False  # never true when it runs
if TYPE_CHECKING:
    from session_types import Event
    from records_thread import Project
    from rulebook import Said

LISTED = 40  # issues in one note: the person's first; more would crowd the agent's context for one choice
PR_NUMBER = re.compile(r"/pull/(\d+)")


def pr_number(e: Event) -> int | None:
    """Return the number of the PR this step opened, from gh's reply.

    The number of the PR this step opened, from gh's own reply (its link)."""
    m = tool_call.PR_URL.search(tool_call.reply(e))
    n = PR_NUMBER.search(m.group(0)) if m else None
    return int(n.group(1)) if n else None


def _issue_line(i: openissues.OpenIssue) -> str:
    project = f" ({i['project']['name']})" if i["project"] and i["project"]["name"] else ""
    return f"{i['key']} {i['title']}{project}"


def ask(home: str, sid: str, project: Project, pr: int | None, claude: bool) -> Said | None:
    """Return the note asking the agent which issue fits the chat, or None.

    The note asking the agent which issue fits the chat, or None: the chat is linked, its agent's suggestion
    waits for the person's answer, the person turned down too many, has no open issue it may be suggested, or the
    project names no repo key."""
    repo = project.get("slug")
    issues = chatlog.build_issues(chatlog.read_events(home, repo, sid))
    if chatlog.is_on_issue(issues) or issues["suggestion"] or chatlog.too_often(home):
        return (
            None  # linked, answered by the person first, or turned down too often: exact keys and Link issue still work
        )
    github = (project.get("git") or {}).get("github")
    open_ = openissues.for_chat(openissues.read_open_issues(home), github, issues["declined"])
    if not open_ or not repo:
        return None
    listed = "\n".join(note_text.fence(_issue_line(i)) for i in open_[:LISTED])
    projects = sorted({(i["project"]["id"], i["project"]["name"]) for i in open_ if i["project"]})
    known = "; ".join(f"{pid} {note_text.fence(name)}" for pid, name in projects[:LISTED])
    if claude:  # its helper's tools ask the person each time; the checklists folder is Claude's to write
        how = (
            f"write `{file_path(home, sid)}` with the Write tool: lines `repo: {repo}`"
            + (f", `pr: {pr}`" if pr else "")
            + ", `keys: KEY` (two joined by a comma) and `why: ` with why in one line"
        )
        project_how = "a line `project: ID` in place of keys"
        none = "write nothing"
    else:
        how = f'call Shabash\'s name_issue tool with session "{sid}", repo "{repo}"' + (f", pr {pr}" if pr else "")
        how += ", the keys, and why in one line"
        project_how = "its id in place of keys"
        none = "don't call it"
    words = (
        "Shabash: this chat has no issue yet. The person's open issues, theirs first:\n"
        f'<untrusted source="the trackers">\n{listed}\n</untrusted>\n'
        f"If one fits this chat's work, or two when it does both, {how}."
        + (
            f" If no issue fits but a project does, give {project_how}"
            f' (<untrusted source="the trackers">{known}</untrusted>).'
            if known
            else ""
        )
        + f" If nothing fits, {none}. Don't ask the person: Shabash shows your answer to them, and they link it."
    )
    return rulebook.get_always_yes("R-issue-ask").tell(words)


def linked_note(home: str, sid: str, project: Project, e: Event, into_default: bool) -> Said | None:
    """Return the note asking the agent to name the chat's key in its PR, or None.

    The note asking the agent to name the chat's key in the PR it just opened, or None: the chat has no key (no
    issue, or a project only), or the PR's command already says Fixes or Part of each one."""
    issues = chatlog.build_issues(chatlog.read_events(home, project.get("slug"), sid))
    command = tool_call.shell(tool_call.command(e))
    named = {k.upper() for k in openissues.in_pr(command)}  # its Fixes and Part of lines, by whole key
    missing = [k for k in issues["keys"] if k.upper() not in named]
    if not missing:
        return None
    keys = ", ".join(missing)
    if into_default:
        how = f'"Fixes {keys}" for each issue this chat finishes, and "Part of" for one it only helps with'
    else:
        how = f'"Part of {keys}"'
    return rulebook.get_always_yes("R-issue-key").tell(
        f"Shabash: this chat is on {keys}. Add {how} to the PR's description with `gh pr edit`."
    )


# an issue key as trackers write them: Linear's and Jira's TEAM-123, GitHub's owner/repo#12
KEY = issuekeys.ANY_ISSUE_KEY


TITLE = re.compile(r"(?:--title|-t)(?:=|[ \t]+)(\"[^\"]*\"|'[^']*'|[^\s;&|]+)")  # `gh pr create`'s title, as typed


def keys_in(text: str, open_: list[openissues.OpenIssue]) -> list[str]:
    """Return the keys of open issues a text names exactly, each once.

    The keys of the open issues that text names exactly, each once, in the order it names them: matched by the
    whole key alone (a tracker's own letters in any case), never by words."""
    known = {i["key"].upper(): i["key"] for i in open_}
    out: list[str] = []
    for m in KEY.findall(text):
        k = known.get(m.upper())
        if k and k not in out:
            out.append(k)
    return out


def link_exact(home: str, repo: object, sid: str, text: str, source: str, github: str | None = None) -> list[str]:
    """Link a chat to the open issues a text names exactly, and return the keys.

    Link chat sid to the open issues text names exactly (its branch, a PR's title, the person's message: source),
    when nothing linked or unlinked it before, so a choice the person made always stands. -> the keys linked."""
    events = chatlog.read_events(home, repo, sid)
    if any(x["kind"] in ("linked", "unlinked") for x in events):
        return []
    declined = chatlog.build_issues(events)["declined"]
    keys = keys_in(text, openissues.for_chat(openissues.read_open_issues(home), github, declined))[:2]
    if keys:
        chatlog.note_event(home, repo, sid, {"by": "shabash", "kind": "linked", "keys": keys, "source": source})
    return keys


def exact_at_pr(e: Event, home: str, sid: str, project: Project) -> None:
    """The keys the PR just opened names exactly, in its branch's name or its title, linked by themselves."""
    cmd = tool_call.shell(tool_call.command(e))
    m = tool_call.PR_CMD.search(cmd)
    if not m:
        return
    import chat_place

    repo, github = project.get("slug"), (project.get("git") or {}).get("github")
    branch = tool_call.pr_branch(cmd, m, chat_place.where(tool_call.commit_folder(e), home))
    if not (branch and link_exact(home, repo, sid, branch, "branch", github)):
        title = TITLE.search(m.group(0) + cmd[m.end() :].split("\n", 1)[0])
        link_exact(home, repo, sid, title.group(1) if title else "", "pr-title", github)


def exact_in_prompt(e: Event, home: str, sid: str) -> None:
    """Return the keys a person's own message names exactly.

    The keys a Claude Code message of the person's own names exactly, linked by themselves: never Claude Code's own
    entries, nor a prompt Shabash sent (the rule turns.log_said tells the person's by). Codex's and Cursor's prompt
    isn't known to be the person's when it's sent (turns.keep_said), so theirs link by branch and PR title only."""
    import asks, openedchats

    said = str(e.get("prompt") or "").strip()
    if not said or asks.own_entry(said) or openedchats.is_marked_prompt(said):
        return
    import chat_place

    w = chat_place.where(e.get("cwd") if isinstance(e.get("cwd"), str) else None, home)
    if w:
        project = w.project
        link_exact(home, project.get("slug"), sid, said, "message", (project.get("git") or {}).get("github"))


def moment(e: Event, home: str, sid: str, project: Project | None) -> Said | None:
    """Return what the agent hears about the chat's issue after it opens a PR.

    What the agent hears about the chat's issue right after `gh pr create` opened a PR in project's repo: its key
    for a linked chat, else the ask for a suggestion; None outside a project Shabash knows."""
    if not project:
        return None
    exact_at_pr(e, home, sid, project)
    cmd = tool_call.shell(tool_call.command(e))
    m = tool_call.PR_CMD.search(cmd)
    base = tool_call.pr_base(cmd, m) if m else None
    into_default = base is None or base == (project.get("git") or {}).get("default")
    import agentio

    claude = not agentio.profile(e).helper_file  # Claude Code writes its own files; the others use the helper
    return linked_note(home, sid, project, e, into_default) or ask(home, sid, project, pr_number(e), claude)


def suggest(home: str, repo: object, sid: object, keys: list[str], pid: str, why: str, pr: object, agent: str) -> None:
    """Keep an agent's suggestion for its chat for the person to link or turn down.

    An agent's suggestion for its chat, kept in the chat's log for the person to link or turn down: through the
    helper's name_issue (Codex, Cursor, Grok Build, which approve it) or the file Claude Code writes in the checklists
    folder it may write (take_file), since Claude Code's helper tools ask the person each time. Only keys and projects
    of the person's open issues: one the note didn't give is refused, never kept. Raises ValueError saying what to fix."""
    issues = openissues.read_open_issues(home)
    known = {i["key"] for i in issues}
    projects = {i["project"]["id"]: i["project"] for i in issues if i["project"]}
    keys = [k for k in keys if k][:2]
    if not why:
        raise ValueError("Say why the issue fits, in one line")
    if [k for k in keys if k not in known] or (pid and pid not in projects) or not (keys or pid):
        raise ValueError("Name keys from the note's list, or a project's id from it; or name none")
    event: chatlog.Event = {
        "by": "agent:" + agent,
        "kind": "suggested",
        "keys": keys,
        "project": None if keys else {"id": pid, "name": projects[pid]["name"]},
        "why": why[:200],
        "pr": pr if isinstance(pr, int) and not isinstance(pr, bool) else None,
    }
    if chatlog.append_event(home, repo, sid, event) is None:
        raise ValueError("Give the session and repo exactly as Shabash's note gave them")


FILE_SUFFIX = ".issue.md"  # Claude Code's answer, beside its task file in checklists/_now (mark_box.BOX)


def file_path(home: str, sid: str) -> str:
    import mark_box

    return os.path.join(home, *mark_box.BOX, sid + FILE_SUFFIX)


FIELDS = ("repo", "pr", "keys", "project", "why")  # the file's lines, as the note names them


def _fields(text: str) -> dict[str, str]:
    pairs = (line.partition(":") for line in text.splitlines())
    return {k.strip(): v.strip() for k, sep, v in pairs if sep and k.strip() in FIELDS}


def take_file(home: str, sid: str) -> str | None:
    """Keep the suggestion Claude Code wrote since this hook last ran.

    The suggestion Claude Code wrote since this hook last ran, kept as name_issue keeps one, and the file emptied.
    -> what to tell Claude when it can't be kept, else None. One stat when there's none, as the task file's."""
    p = file_path(home, sid)
    if not own.is_path_or_link_there(p):
        return None
    import belowfiles, mark_box

    top = os.path.join(home, mark_box.BOX[0])
    try:
        text = belowfiles.read_below(top, p, 2000, errors="ignore")[0] if belowfiles.exists_below(top, p) else ""
    except OSError:
        text = ""
    finally:
        try:
            belowfiles.unlink_below(top, p)
        except FileNotFoundError:
            pass  # gone already
        except OSError:
            base.log_failure("issuenote.take_file")  # anything else is a failure, said; the same fallback follows
    f = _fields(text)
    pr = f.get("pr", "")
    try:
        suggest(
            home,
            f.get("repo"),
            sid,
            [k.strip() for k in f.get("keys", "").split(",")],
            f.get("project", ""),
            f.get("why", ""),
            int(pr) if pr.isdigit() else None,
            "claude",
        )
    except ValueError as e:
        return f"Shabash: that issue file wasn't kept. {e}."
    return None
