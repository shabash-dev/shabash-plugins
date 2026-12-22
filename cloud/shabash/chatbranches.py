"""Record each chat's own branch and the threads carried on it.

Kept in the company's sessions.json (listindex.CHAT_BRANCHES_FILE). Which chat holds each thread now is
threadstore.py's, in threadstore.json.

A chat's threads go into its branch until that branch merges (note_merged); then they go into the default branch.
The asks a chat has said and been answered are kept beside it. Standalone, so the hook can use it as is.
"""

from __future__ import annotations

import json, os, re
import belowfiles, listindex, threadid

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, Final, Iterable
    from records_files import ChatAsks
    from records_row import ChatBranch


# a chat's record once its own branch merged into the default branch: the merged PR's number (note_merged). Its
# threads then have no chat branch, so their PRs go into the default branch: a thread carried on after its chat's
# branch merged is never held to that branch
MERGED: Final = "merged"


def chat_of_thread(company: str, tid: str | None) -> tuple[str, ChatBranch] | None:
    """Return the chat and its record whose branch a thread's PR goes into; None when no chat holds it.

    By the thread's ID. None for a thread no chat started on a branch of its own, one from before chats had branches
    or where the person does git, or whose chat's branch has merged (MERGED)."""
    return next(((sid, r) for sid, r in listindex.read_chat_branches(company).items() if _holds_thread(r, tid)), None)


def _holds_thread(r: ChatBranch, tid: str | None) -> bool:
    """Whether this chat's branch is where the thread's PR goes: it started it and hasn't merged.

    chat_of_thread asks it of every chat; chat_branch's index asks it of a chat whose threads aren't a list, and
    holds the same two parts itself for one whose are: a list's text IDs, merged chats left out. False for no thread."""
    return bool(tid) and tid in (r.get("threads") or []) and MERGED not in r


# each company's sessions.json as chat_branch reads it: the file's identity then (file_identity), {thread id: (its chat's
# place in the file, the chat's branch)} for the first chat in the file's order holding it (_holds_thread), and, in
# order, the chats whose threads aren't a list, which _holds_thread is asked of one by one
_CHAT_BRANCHES: dict[str, tuple[tuple[int, ...], dict[str, tuple[int, str]], list[tuple[int, ChatBranch]]]] = {}


def chat_branch(company: str, tid: str | None) -> str | None:
    """Return the branch of the chat a thread belongs to, or None.

    The chat is as chat_of_thread finds it. The file is parsed again only when it changed (read_below's identity),
    then each thread is one dict read rather than parsing the file and passing over every chat for every row, which
    made each build of All work slow. None for no thread, a chats file that can't be read, or no chat holding the
    thread."""
    if not tid:
        return None
    p = os.path.join(listindex.find_company_folder(company), listindex.CHAT_BRANCHES_FILE)
    try:
        text, st = belowfiles.read_below(listindex.ROOT, p)
    except OSError:  # no chat has a branch yet: none has one, as chats says
        return None
    key = belowfiles.file_identity(st)
    hit = _CHAT_BRANCHES.get(p)
    if hit is None or hit[0] != key:
        try:
            d = json.loads(text)
        except ValueError:  # a broken file: no chat has one, as chats says
            d = {}
        by_thread: dict[str, tuple[int, str]] = {}
        odd: list[tuple[int, ChatBranch]] = []
        for i, r in enumerate(d.values() if isinstance(d, dict) else ()):
            if not listindex.names_chat_branch(r) or MERGED in r:
                continue  # never a thread's chat (_holds_thread)
            ts = r.get("threads") or []
            if isinstance(ts, list):
                for t in ts:
                    if isinstance(t, str):  # only text can be a thread's ID (tid)
                        by_thread.setdefault(t, (i, r["branch"]))
            else:
                odd.append((i, r))  # threads written some other way: asked as chat_of_thread asks it
        if len(_CHAT_BRANCHES) >= listindex.INDEXES_MAX:
            _CHAT_BRANCHES.clear()
        hit = _CHAT_BRANCHES[p] = (key, by_thread, odd)
    first = hit[1].get(tid)
    for i, chat in hit[2]:  # none in a file Shabash wrote: each chat's threads are a list
        if (first is None or i < first[0]) and _holds_thread(chat, tid):
            return chat["branch"]
    return first[1] if first else None


def pr_base(company: str, branch: str | None) -> str | None:
    """Return the chat's branch a row's branch goes into; None when its PR goes into the default branch.

    Found by the thread the index links to the branch (thread_of_branch, then chat_branch). None for the chat's own
    branch, a branch no thread holds, a thread no chat started on a branch, or a chat whose branch merged. It's what
    a row's branch keeps up with: otherwise a PR kept up with main while its chat's branch was behind it, and counted
    main's changes as its own."""
    return chat_branch(company, listindex.thread_of_branch(company, branch))


def _save_chats(company: str, d: dict[str, ChatBranch]) -> None:
    """Write the company's chats with a branch of their own whole, readable by their owner only.

    The caller holds the company's lock. Raises OSError."""
    belowfiles.replace_below(
        listindex.ROOT,
        os.path.join(listindex.find_company_folder(company), listindex.CHAT_BRANCHES_FILE),
        json.dumps(d, indent=1, sort_keys=True),
        mode=0o600,
    )


def chat_home(company: str, sid: str, threads: list[str]) -> str | None:
    """Return the chat whose record this chat's work is filed under, or None when neither has a branch.

    Its own, when it has one, else the one that started the first of the threads it has worked on (threads: its own,
    in the order it took them up), so a Continue chat joins its thread's session. Its work goes into that chat's
    branch unless the branch has merged (MERGED): then into the default branch, as keep_chat_branch and
    chat_of_thread say."""
    d = listindex.read_chat_branches(company)
    if sid in d:
        return sid
    return next((c for t in threads for c, r in d.items() if t in (r.get("threads") or [])), None)


def note_chat(company: str, sid: str, asked: dict[str, str]) -> None:
    """Save facts with a chat's record in the chats file, when the chat has a record.

    asked: for each chat in it, the person's message, the ask file's state and the chat's threads the ask check was
    last asked about. Written under the company's lock. A chat with no record is left as it is. Raises TimeoutError
    or OSError when the lock or the write fails."""
    with listindex.locked(company):
        d = listindex.read_chat_branches(company)
        if sid in d:
            d[sid]["asked"] = asked
            _save_chats(company, d)


def chat_asks_path(company: str, sid: str) -> str:
    """Return the path of a chat's ask check: one line per thing the person asked, and what did it.

    Written by design_checks.asks_at_stop. The chat's id is kept to letters, digits and dashes, at most 80."""
    return os.path.join(
        listindex.find_company_folder(company), f"chat-{re.sub(r'[^A-Za-z0-9-]', '', sid)[:80]}.asks.md"
    )  # its ID, as marks/ names it


def chat_said_path(company: str, sid: str) -> str:
    """Return the path where what the person typed in a chat is kept, beside its ask file.

    Kept when the ask check is sent (design_checks._keep_typed)."""
    return chat_asks_path(company, sid)[: -len(".asks.md")] + ".said.md"


def chat_asks(company: str, sid: str) -> ChatAsks | None:
    """Return when a chat's ask file was written and its asks with what did each; None when there's none.

    {at: when it was written, in epoch seconds, asks: [(the ask, what did it)]}. None also when it can't be read."""
    try:
        text, st = belowfiles.read_below(listindex.ROOT, chat_asks_path(company, sid))
    except OSError:  # never checked
        return None
    asks = [x for x in map(_ask_line, text.splitlines()) if x]
    return {"at": st.st_mtime, "asks": asks}


def asks_said(company: str, sid: str) -> list[dict[str, str]]:
    """Return each thing the person asked in a chat with what did it, as the drawer and PR show it.

    Each ask is linked to what did it: {"ask", "to": what the check wrote, a thread's ID as it is now, an old ID's
    replacement, else its words: answered, gap, not doing}. [] when the chat was never checked."""

    got, resolve = chat_asks(company, sid), threadid.load_resolver()
    return [{"ask": ask, "to": resolve(to) or to} for ask, to in (got["asks"] if got else [])]


def chat_of_branch_id(company: str, branch: str | None) -> str | None:
    """Return the ID of the chat whose own branch has this name, or None."""
    return next(
        (sid for sid, r in listindex.read_chat_branches(company).items() if branch and r["branch"] == branch), None
    )


def _ask_line(line: str) -> tuple[str, str] | None:
    """Return the ask and what did it from one line of an ask file, or None for any other line.

    The line is `- <ask> → <what did it>`, or with `->`; both parts must have words."""
    body = line.strip()
    if not body.startswith("- "):
        return None
    ask, arrow, to = body[2:].partition("→") if "→" in body else body[2:].partition("->")
    return (ask.strip(), to.strip()) if arrow and ask.strip() and to.strip() else None


def keep_chat_branch(company: str, root: str | None, sid: str, tid: str, short: str) -> tuple[str | None, bool]:
    """Return the chat's branch and whether it's new, filing the thread under it; makes one if needed.

    The one the chat has already, else a new name kept now, `session/<the first thread's short name>`, free here
    (free_branch, which can run git). The chats file is written under the company's lock each time. (None, False) for
    a chat whose branch has merged (MERGED), which files nothing more."""
    with listindex.locked(company):
        d = listindex.read_chat_branches(company)
        if MERGED in d.get(sid, {}):
            return None, False
        made = sid not in d
        rec: ChatBranch = d.get(sid) or {
            "branch": "session/" + listindex.free_branch(root, company, short, prefix="session/"),
            "threads": [],
        }
        if tid not in rec["threads"]:
            rec["threads"].append(tid)
        d[sid] = rec
        _save_chats(company, d)
    return rec["branch"], made


def drop_cloud_chats(companies: Iterable[str], is_cloud: Callable[[str], bool]) -> int:
    """Remove the chat branch kept for each Claude cloud session, and return how many were removed.

    A cloud session is told by its ID (is_cloud: cloudrecord.find_record_path is there), in each company's chats. The
    prompt hook once kept a `session/<short>` name for a cloud chat's first thread as for a local one; the cloud never
    made it, so its chat said Branch deleted. Run as Shabash opens; a company's chats file is written under its lock
    only when something was removed. Raises TimeoutError or OSError when the lock or the write fails."""
    gone = 0
    for company in companies:
        with listindex.locked(company):
            d = listindex.read_chat_branches(company)
            keep = {sid: r for sid, r in d.items() if not is_cloud(sid)}
            if len(keep) != len(d):
                gone += len(d) - len(keep)
                _save_chats(company, keep)
    return gone


def release_chat_thread(company: str, tid: str) -> None:
    """Take a thread out of every chat's record, so it no longer belongs to its chat's feature branch.

    For a task routed independently. The chats file is written under the company's lock only when a record changed."""
    with listindex.locked(company):
        d = listindex.read_chat_branches(company)
        changed = False
        for rec in d.values():
            threads = rec.get("threads") or []
            if tid in threads:
                rec["threads"] = [t for t in threads if t != tid]
                changed = True
        if changed:
            _save_chats(company, d)


def note_merged(company: str, branch: str, pr: int) -> bool:
    """Record once that the chat whose own branch this is merged into the default branch, by PR number.

    Written under the company's lock. Returns whether it was written now: False when no chat has this branch or it
    was already marked merged."""
    with listindex.locked(company):
        d = listindex.read_chat_branches(company)
        sid = next((k for k, r in d.items() if r["branch"] == branch), None)
        if sid is None or MERGED in d[sid]:
            return False
        d[sid][MERGED] = pr
        _save_chats(company, d)
    return True
