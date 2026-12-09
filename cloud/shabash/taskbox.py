"""How Shabash reads what an agent wrote to its task mailbox (~/.shabash/checklists/_now/<session>.md): the task's
name on the first line, optional `route:` and `scope:` lines for its PR destination and reason, `id:`, `short:` and
`did:` lines, and a new task's to-do list as `- [ ] item` lines.

One reading for both readers: the prompt hook, which takes the file as Claude writes it (plugin/hooks/session_event.py),
and marks.py, which reads the same text from a Codex session's record. The hooks carry a copy
(plugin/hooks/taskbox.py, made by mac/build.sh), so this imports only the standard library."""

from __future__ import annotations

import re

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

if TYPE_CHECKING:  # records.py is the engine's: an installed hooks folder has no copy, so it's never loaded here
    from records import TookMark  # a MailboxNote, typed as the prompt hook carries it on (mark_box.take_mark)
    from kinds import TaskRoute

ITEM = re.compile(r"^\s*[-*]\s+\[( |x|X)\]\s+(.*\S|[^\S\n])\s*$")  # a to-do line
# the setup chat (setupchat.prompt) names its answers' file (setupanswers.SETUP, days/setup.md) in its first line, and
# Start of day's chats, before Start came out (Nov 2026), named a day's file (days/<date>.md): matched still, so those old
# chats in events.jsonl never become a task or a row either (Robin, 9 Oct: "this session itself should never be included
# in shabash as a thread")
DAY_FILE = re.compile(r"/checklists/days/(\d{4}-\d{2}-\d{2}(-[A-Za-z0-9._-]+)?|setup)\.md\b")


def day_chat(prompt: object) -> bool:
    """A chat's first prompt is the setup chat's (or an old Start of day chat's): its file named in its first line."""
    return bool(DAY_FILE.search(str(prompt or "").lstrip().split("\n", 1)[0]))


def plain(t: str, n: int) -> str:
    """One line of plain text, at most n characters: no comment markers, no quotes around it or inside it."""
    t = re.sub(r"\s+", " ", t.replace("<!--", "").replace("-->", "").replace('"', "").replace("`", ""))
    t = t.strip().strip("'“”‘’").strip()
    if len(t) <= n:
        return t
    cut = t[: n + 1].rsplit(" ", 1)[0] if " " in t[: n + 1] else t[: n - 1]  # at a word, never halfway through one
    return cut.rstrip(" ,;:–—-") + "…"


def day_of(t: object) -> str:
    """The first real date in t as YYYY-MM-DD ("2026-11-08", "after 2026-11-08"), or "" when it names none."""
    import datetime

    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", str(t or ""))
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat() if m else ""
    except ValueError:  # 2026-02-30: not a day
        return ""


# the lines that are a word of Shabash's own, with nothing after it: never a task's name (26 Nov: a file holding only
# `id: …` and `ignored` named its task "ignored"). own_word is the one place that says what such a line is
OWN_WORDS = ("ignored", "not ignored", "park", "close", "up next")
_MARK = re.compile(r"^\s*(#+|[-*])\s*")  # a heading's or a bullet's mark before a line's words


def _bare(line: object) -> str:
    """A line as it's compared with Shabash's own: its heading or bullet mark and its backticks off, in lower case
    (a note names `ignored` in backticks, and agents copy them)."""
    return _MARK.sub("", str(line or "")).replace("`", "").strip().lower()


def own_word(line: object) -> str:
    """Which of Shabash's own lines a line is: one of OWN_WORDS; "after" or "until" for `after: <a day>` or
    `until: <a day>`; "" for any other line. A line `After: the launch, remove the banner` names no day, so it is a
    task's name like any other."""
    bare = _bare(line)
    if bare in OWN_WORDS:
        return bare
    key, _, rest = bare.partition(":")
    return key if key in ("after", "until") and day_of(rest) else ""


def earlier_names(marks: Sequence[Mapping[str, object]]) -> dict[int, str]:
    """{a mark's place in a chat's marks, oldest first: the name it carries instead of its own}, for each mark named
    by one of Shabash's own lines (own_word) whose thread, by its ID, was named before it in the chat: the name the
    thread last had there. The hook took such a line for a task's name until 26 Nov 2026, and those marks are kept as
    written; read through this, one never renames its thread "ignored". A mark with no ID, or whose thread has no
    name before it, isn't in the answer: nothing says another name."""
    names: dict[object, str] = {}
    out: dict[int, str] = {}
    for i, m in enumerate(marks):
        tid, task = m.get("id"), m.get("task")
        if not tid or not isinstance(task, str):
            continue
        if not own_word(task):
            names[tid] = task
        elif tid in names:
            out[i] = names[tid]
    return out


def _lines(text: object) -> Iterator[tuple[str, re.Match[str] | None, bool]]:
    """Each line of a task file or a cloud list (split as str.splitlines splits), with its match when it is a step
    and whether it is a step's own: indented under a step (its kind, result, Now or Why), so never a task's name.
    A line is under a step from the step until the next line that is neither indented nor blank."""
    under = False
    for line in str(text or "").splitlines():
        item = ITEM.match(line)
        indented = line[:1] in (" ", "\t")
        under = bool(item) or (under and (indented or not line.strip()))
        yield line, item, under and indented and not item


def name_line(text: object) -> str:
    """The line of a list that could name its task, whole: its first that isn't blank, a step, a step's own (_lines)
    or a mark (_MARK) with no words; "" when it has none. The cloud's two readers ask this rule (cloudinbox._task
    here, cloud_hook.mjs nameLine in the cloud); parse follows it too and also leaves out Shabash's own lines."""
    return next((l.strip() for l, item, own in _lines(text) if not item and not own and _MARK.sub("", l).strip()), "")


def id_of(text: object) -> str:
    """The thread a task file's `id:` line names, "" when it has none."""
    for line in str(text or "").splitlines():
        if line.strip().lower().startswith("id:"):
            return re.sub(r"[^A-Za-z0-9/._:-]", "", line.split(":", 1)[1])[:120]
    return ""


def parked(text: object) -> tuple[str, str]:
    """(park, until) from a mailbox (parse's "park" and "until"): a line `park` or `close` after the task's name, the
    last one said, and with `park`, the day of a line `until: 2026-11-12`; ("", "") when it asks for neither."""
    lines = [x for x in str(text or "").splitlines() if x.strip()][1:]  # the first names the task
    park = next((own_word(x) for x in reversed(lines) if own_word(x) in ("park", "close")), "")
    until = next((day_of(_bare(x).partition(":")[2]) for x in reversed(lines) if own_word(x) == "until"), "")
    return park, until if park == "park" else ""


def parse(text: object) -> TookMark | None:
    """{"task", "short"?, "id"?, "prev_did"?, "follows"?, "later"?, "ignored"?, "after"?, "park"?, "until"?, "repos"?, "owner"?, "company"?, "route"?, "scope"?, "way"?, "todo"?} from what an agent
    wrote to its mailbox, in that order, or None when it names no task. "follows": the finished task this new one carries on, by its id (the hook
    keeps it only when it is the session's last task). "later": a line `up next`, work asked for to do after the
    current task: its own thread from the message that asked, and the chat goes back to its task (Robin, 7 Oct: a
    redesign asked for mid-task was lost). "after": a line `after: 2026-11-08`, the day before which filed work isn't
    offered (Robin, 8 Oct: "remove the link around Nov 8"); a date that isn't one is left out. "repos": a line
    `repos: api, web`, the repos the task's work goes in, by name, for a chat started in a folder of repos
    (docs/WHERE-WORK-LIVES.md). "owner": a line `owner: Dana`, whose work it is when it's someone else's (a part handed to
    another engineer; docs/HOW-EACH-REPO-SHIPS.md). "company": a line `company: Sprint`, which of the person's own companies
    the work is in, where they've named some (companies.py). "park": a line `park` or `close`, the person asking in
    the chat to park the task (back under Not started, its list and chats kept) or close it, as the row's Close does
    (Robin, 12 Oct: "move it back to the backlog with retaining the data it has"); "until": with `park`, a line
    `until: 2026-11-12`, the day before which it isn't offered. "short": a line `short: Sending limits`, the task's name
    in a few words for rows, pills and the status line (Robin, 16 Oct); without one, they show the full name. "ignored": a
    line `ignored`, the work only changes files git ignores (Robin, 13 Nov): its row gets no branch or PR; False for a
    line `not ignored`, which takes that back. "way": the line save_task adds to the note it writes (TOOL_LINE)."""
    import kinds, levers  # beside this file in the hooks, and top-level modules in the engine

    todo: list[dict[str, str | bool]] = []
    task, later, day = "", False, ""
    said: dict[str, str] = {}  # each `key: words` line by its key (_PLAIN_LINES, _ID_LINES), the last one said
    repos: list[str] = []
    route: TaskRoute | None = None
    for line, item, steps_own in _lines(text):
        key, colon, rest = line.strip().lower().partition(":")
        rest = line.split(":", 1)[1] if colon else ""
        if item:
            t = plain(item.group(2), 160)
            if t and len(todo) < 12:
                todo.append({"text": t, "done": True} if item.group(1) in "xX" else {"text": t})
        elif colon and key in _PLAIN_LINES:
            said[key] = plain(rest, _PLAIN_LINES[key] or levers.SHORT_NAME_CHARS)
        elif colon and key in _ID_LINES:
            said[key] = re.sub(r"[^A-Za-z0-9/._:-]", "", rest)[:120]
        elif own_word(line):
            # one of Shabash's own lines, never a task's name. `up next` and `after:` count once the task is named;
            # park, close, until and ignored are read below, from the lines after the file's first
            own = own_word(line)
            later = later or (own == "up next" and bool(task))
            if own == "after" and task:
                day = day_of(_bare(line).partition(":")[2]) or day
        elif colon and key == "repos":
            import checklist  # beside this file in the hooks, and a top-level module in the engine

            repos = checklist.repo_list(rest.split(","))
        elif colon and key == "route":
            candidate = rest.strip().lower()
            route = candidate if kinds.is_task_route(candidate) else None
        elif not task and line.strip() and not steps_own:
            task = plain(_MARK.sub("", line), 120)
    if not task:
        return None
    # a line `ignored` after the task's name: its work only changes files git ignores; `not ignored` takes that back
    # for a task named so before that turned out to change a tracked file (the start note's words, chat_branch)
    words = {own_word(x) for x in str(text or "").splitlines()[1:]}
    ignored = True if "ignored" in words else False if "not ignored" in words else None
    note = _note(task, said, later, ignored, text, day, repos, route)
    if TOOL_LINE in str(text or "").splitlines()[1:]:
        note["way"] = "tool"
    if todo:
        note["todo"] = todo
    return note


TOOL_LINE = "way: tool"  # in a note Shabash's save_task wrote, never the agent itself (shabash_mcp.save_task)
# the `key: words` lines parse reads as plain words, each key with its most characters ("short": levers.SHORT_NAME_CHARS)
_PLAIN_LINES = {"did": 160, "owner": 60, "scope": 240, "company": 60, "short": 0}
_ID_LINES = ("id", "follows")  # the lines that name a thread by its ID


def _note(
    task: str,
    said: dict[str, str],
    later: bool,
    ignored: bool | None,
    text: object,
    after: str,
    repos: list[str],
    route: TaskRoute | None,
) -> TookMark:
    """parse's note: the task and each line it said, in this order, the ones it didn't say left out."""
    park, until = parked(text)
    note: TookMark = {"task": task}  # each line it said, in this order
    if said.get("short"):
        note["short"] = said["short"]
    if route:
        note["route"] = route
    if said.get("scope"):
        note["scope"] = said["scope"]
    if said.get("id"):
        note["id"] = said["id"]
    if said.get("did"):
        note["prev_did"] = said["did"]
    if said.get("follows"):
        note["follows"] = said["follows"]
    if later:
        note["later"] = True
    if ignored is not None:
        note["ignored"] = ignored
    if after:
        note["after"] = after
    if park:
        note["park"] = park
    if until:
        note["until"] = until
    if repos:
        note["repos"] = repos
    if said.get("owner"):
        note["owner"] = said["owner"]
    if said.get("company"):
        note["company"] = said["company"]
    return note
