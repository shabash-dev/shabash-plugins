#!/usr/bin/env python3
"""Link a Claude window to its row in Shabash.

Which thread this session is on, how far along its checklist is, and the shabash:// link that opens it in the Mac
app.

  row_link.py --statusline   Claude Code's status line (settings.json "statusLine"): one line under the prompt, e.g.
                             "Shabash · Sending limits · 2 of 4 done · next: Log table · send-limits ↑2 ↓0 main, 3
                             uncommitted · /thread": the thread's short name (else its name), what moves it on
                             (/pr, /test, /merge, or the next step), and the checkout's git (git_said).
                             Where the terminal can click links, the name is a link to its row; Apple's Terminal can't,
                             so /thread opens it there.
  open_row(...)              /thread (session_event.py): opens the chat's threads in the app
                             and says where each stands.

Reads only what the hooks already keep (marks/<session>.jsonl, the checklists, data.json, next-moves.json), which of
Shabash's thread commands are in ~/.claude/commands, and git's status in the chat's folder when the person ticked it;
writes nothing.
"""

from __future__ import annotations

import json, os, sys, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentio, flags, programpaths  # the session id as files name it, the data folder
import agents  # what a sentence calls the chat's agent
import own  # the data folder's files
import programruns  # the program this runs, and why (a copy of the engine's)

HOME = flags.find_data_home()
TYPE_CHECKING = False  # typing is for the type checker: the status line runs on every redraw
if TYPE_CHECKING:
    from nextmove import Facts
    from records_carried import ListFile
    from session_types import ChatPlace, Now
    from typing import Mapping


def opener(home: str = HOME) -> str:
    """Return the program that opens a Shabash link.

    macOS's open, or the program shabash.config.json names as "open_link": the tests' stand-in, so running them
    doesn't bring the app forward."""
    p = (own.read_dict(os.path.join(home, "shabash.config.json")) or {}).get("open_link")  # none: macOS's own open
    return p if isinstance(p, str) and os.path.isabs(p) else "/usr/bin/open"


def open_list(cur: Now | None, sid: str, home: str) -> ListFile | None:
    """Return this session's thread's list while it's open, else None.

    cur: current's, read once by the caller. Open: it has a path, isn't put away and its thread isn't parked. A list put
    away, or a thread parked, has nothing open for a note to send Claude back to."""
    import parks

    c = cur["list"] if cur else None
    if not c or not c.get("path") or c.get("archived") or parks.parked(home, sid, cur["thread"] if cur else None):
        return None
    return c


def current(sid: str, cwd: str | None, home: str = HOME) -> Now | None:
    """Return this session's current task, or None before it names one.

    {task, thread, company, list, where}. where: the folder's place (chat_place.where), for the status line's git
    line."""
    import chat_marks, chat_place  # the prompt hook's parts (session_event.py)

    now = chat_marks.current_task(home, sid)
    if not now:
        return None
    task, mid = now
    w = chat_place.where(cwd, home)
    out: Now = {"task": task, "thread": None, "company": None, "list": None, "where": w}
    import listread

    if not w:
        # a folder that's no repo, such as the checklists folder after ticking a list there, where the newest row
        # could be an old thread with none: the task's thread by the id its mark carries
        if mid:
            import threadid

            out.update({"thread": mid, "company": threadid.project_slug(mid), "list": listread.by_id(mid)})
        return out

    p, _, branch, on_main = w
    out.update({"thread": mid, "company": p.get("title") or p["key"]})
    out["list"] = (listread.find_list(p["key"], thread=mid) if mid else None) or listread.find_list(
        p["key"], branch=None if on_main else branch, sessions=[sid], thread=mid, chat=True
    )
    return out


def target(sid: str, cwd: str | None, home: str = HOME) -> Now | None:
    """Return the thread the thread command opens: this chat's current task, finished or not.

    Always the latest one, never the newest task still in progress before a finished current one, which can be a
    thread the chat left days before. {task, thread, company, list, where} like current(), or None before any task."""
    return current(sid, cwd, home)


def launcher() -> str:
    """Return where the person told Shabash they run Claude Code, or "".

    Read from the config file's "launcher"."""
    v = (own.read_dict(os.path.join(HOME, "shabash.config.json")) or {}).get("launcher")
    return v if isinstance(v, str) else ""  # not said: treated as a terminal that can click links


def link(sid: str, thread: str | None = None) -> str:
    q = {"session": sid, **({"thread": thread} if thread else {})}
    return "shabash://open?" + urllib.parse.urlencode(q, safe="/")


def progress(c: ListFile | None) -> str:
    return f"{c['done']} of {c['total']} done" if c and c.get("total") else ""


def seen_row(cur: Now, home: str = HOME) -> Facts | None:
    """Return the thread's row as the app last saw it, or None before the app has saved one.

    Read from next-moves.json."""
    import nextmove

    return nextmove.read_saved_facts(home, cur["thread"])


def steps_said(c: ListFile | None, f: Facts | None) -> str:
    """Say the thread's steps for the status line.

    "2 of 3 done", or, once the app has its row as Done (its work on the default branch, shipped even with steps
    left), "Done" and how many to-dos it left."""
    if not (f and f.get("stage") == "done"):
        return progress(c)
    left = (c["total"] - c["done"]) if c and c.get("total") else 0
    return "Done" + (f" · {left} to-do{'s' if left > 1 else ''} left" if left > 0 else "")


def move(cur: Now, f: Facts | None) -> str:
    """Say what moves the thread on, for the status line.

    "next: /pr" (/test, /merge; /thread-pr where the person has a /pr of their own), "next: <the next step>", or "" when
    nothing does or the command isn't installed. The drawer's rule (nextmove.for_thread), from the row as the app last
    saw it (f, next-moves.json) and the list as it is now."""
    import datetime, levers, nextmove, taskbox, thread_cmd

    c = cur["list"]
    if not c or c.get("archived"):
        return ""  # no list, or put away: nothing to read the next move from
    kind, what = nextmove.for_thread(f, c, datetime.date.today().isoformat())
    if kind == "command":
        typed = thread_cmd.find_typed_command(what, "claude")  # the status line is Claude Code's
        return f"next: {typed}" if typed else ""
    return f"next: {taskbox.clean_line(what, levers.STATUS_STEP_CHARS)}" if kind == "step" else ""


def git_said(cwd: str | None, w: ChatPlace | None) -> str:
    """Say the checkout's git line for the status line.

    Its branch, its commits ahead of and behind
    the default branch ("↑2 ↓0 main") and the uncommitted files of the folder Claude is in, read now with two git
    calls, in a folder the person ticked (w: chat_place.where found it), so it's as of Claude's last step. Counted
    against the ref the page counts against (gitstate.read_local_state's "main": a fork's parent's default branch), else
    the default branch. "" off a branch; a part git didn't answer is left out, and why is in hook-errors.log."""
    if not (cwd and w and w.branch):
        return ""
    import subprocess

    p, _, branch, on_main = w
    default = str((p.get("git") or {}).get("default") or "")
    ref = str((p.get("git") or {}).get("main") or default)

    def g(*a: str) -> str | None:
        try:
            argv = [programpaths.require_program("git"), "-C", cwd, *a]
            r = programruns.run_captured(argv, "chat-tracking", timeout=2)
        except (OSError, subprocess.TimeoutExpired) as x:  # git missing or too slow: that part isn't said
            agentio.trace(f"statusline git: {type(x).__name__}")
            return None
        if r.returncode != 0:  # git said no (the default branch not here, say): that part isn't said
            agentio.trace(f"statusline git {a[0]}: exit {r.returncode}")
            return None
        return str(r.stdout)

    # a repo can carry a default branch named "--output=<file>": never read as an option
    asked = ("rev-list", "--left-right", "--count", "--end-of-options", f"{ref}...HEAD")
    counts = (g(*asked) or "").split() if default and not on_main else []
    status = g("status", "--porcelain")
    dirty = len([l for l in (status or "").splitlines() if l.strip()])
    said = str(branch) + (f" ↑{counts[1]} ↓{counts[0]} {default}" if len(counts) == 2 else "")
    return said + (f", {dirty} uncommitted" if dirty else "")


def statusline(e: Mapping[str, object]) -> str:
    sid = agentio.session_id(e)
    import chat_place, whose_chat  # the prompt hook's part (session_event.py)

    # what this writes in ~/.shabash (reads.jsonl) is yours alone, as when this loaded the whole prompt hook
    os.umask(0o077)
    room = e.get("workspace") or {}  # Claude Code's status line input: never normalized, so each field is checked here
    here = room.get("current_dir") if isinstance(room, dict) else None
    given = e.get("cwd") or here
    if not whose_chat.ours({"cwd": given, "session_id": sid}):
        return ""
    cwd = chat_place.chat_cwd(given if isinstance(given, str) else None, HOME, sid, keep=False)
    cur = current(sid, cwd) if sid else None
    if not cur:
        return ""
    # the thread's short name, as Claude wrote it on its list; without one, its name
    lst = cur["list"]
    name = (lst.get("short") if lst else None) or cur["task"]
    name = name if len(name) <= 60 else name[:59].rstrip() + "…"
    # a link where the terminal can click one (iTerm2, Ghostty, WezTerm, Kitty); Apple's Terminal shows it as plain text.
    # Which terminal it is comes from Shabash's own setting (Settings → Where you work), never the environment (rule 2)
    if launcher() != "Terminal":
        name = f"\033]8;;{link(sid, cur['thread'])}\a{name}\033]8;;\a"
    dim, off = "\033[2m", "\033[0m"
    f = seen_row(cur)
    parts = [
        f"{dim}Shabash{off}",
        name,
        steps_said(cur["list"], f),
        move(cur, f),
        git_said(cwd, cur["where"]),
        f"{dim}/thread{off}",
    ]
    return f" {dim}·{off} ".join(x for x in parts if x)


def thread_status(c: ListFile | None, f: Facts | None, today: str) -> str:
    """Say where one thread stands, after its name.

    Its stage as All work's tabs name it, its steps, the checks still to
    try and its PR, from its list as it is now (c) and its row as the app last saw it (f, next-moves.json: None before
    the app has seen its row, when the stage isn't known and isn't guessed). Each part that isn't known is left out."""
    import nextmove

    # the stage only from the row: a list put away (checklists/<company>/done/) is merged or archived alike
    seen = f.get("stage") if f else None
    stage = nextmove.STAGE_WORDS.get(str(seen), "") if seen != "todo" else ""
    left = len(nextmove.open_tests(c, today)) if c else 0
    checks = f"{left} check to try" if left == 1 else f"{left} checks to try" if left else ""
    pr = f"PR {f['url']}" if f and f.get("url") else ""
    return " · ".join(x for x in (stage, progress(c), checks, pr) if x)


def chat_threads(sid: str, home: str = HOME) -> list[tuple[str, str]]:
    """Return the name and ID of every thread this chat has been on, newest first.

    By the IDs its marks carry; a mark with no ID names no thread and is left out."""
    import chat_marks  # the prompt hook's part (session_event.py)

    return [(t, tid) for t, tid in reversed(chat_marks.session_tasks(home, sid)) if tid]


TIDY_LINK = "shabash://open?show=tidy"  # Tidy up on the Workflow page (keyboard.js openFromSession)


def open_row(sid: str, cwd: str | None, typed: str, agent: str) -> str:
    """Open this chat's threads in the Mac app, and return what the terminal shows of them.

    The current thread's drawer opens. Shown: each thread of the chat and where it stands, the current one's steps
    under it. typed: the command as typed;
    agent: the chat's ("claude", "codex", "cursor")."""
    import subprocess, openedchats

    tidying = openedchats.tidy_of(sid) is not None
    if openedchats.chore_chat(sid) and not tidying:
        return "Shabash opened this chat for one small job. It has no thread."
    cur = None if tidying else target(sid, cwd)
    argv = [opener(), TIDY_LINK if tidying else link(sid, cur["thread"] if cur else None)]
    try:
        r = programruns.run_process(
            argv, "open-thread", capture_output=True, timeout=5
        )  # its name only: the link is Shabash's
        opened = r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        opened = False  # no opener, or it hung: said below as the app not being there
    if tidying:
        return "This chat is tidying your instruction files. It has no thread." + (
            " Opened Clean up in Shabash." if opened else ""
        )
    if not opened:
        return "Shabash's Mac app isn't installed on this Mac, so there's nothing to open the thread in."
    ok = f"{typed} worked. " + (
        agents.get_profile(agent).blocked_says
        or f"Shabash stops this message on purpose, before {agents.name_agent(agent)} sees it."
    )
    if not cur:
        return ok + "\nOpened Shabash. This session hasn't started a thread yet, so it shows All threads."
    return chat_threads_said(sid, cur, ok, typed)


def chat_threads_said(sid: str, cur: Now, ok: str, typed: str) -> str:
    """Return the terminal's lines for the chat's threads once the app opened its current one.

    The current thread's stage and steps, the chat's other threads newest first, what's asked for up next, and how
    the command waits while the agent is working. ok: the line saying the command worked."""
    import datetime, listread, nextmove

    today = datetime.date.today().isoformat()
    try:
        with own.open_text(os.path.join(HOME, nextmove.FILE)) as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        saved = {}  # the app hasn't saved its rows yet, or mid-write: each thread's stage and PR are left out
    saved = saved if isinstance(saved, dict) else {}
    lines = [ok, f"Opened in Shabash: {cur['task']}"]
    c = cur["list"]
    here = thread_status(c, saved.get(cur["thread"] or ""), today)
    lines.append(" · ".join(x for x in (cur["company"], here) if x))
    if c:
        lines += [("✓ " if i["done"] else "○ ") + i["text"] for i in c["items"]]
    others = [(t, tid) for t, tid in chat_threads(sid) if tid != cur["thread"]]
    if others:
        lines.append("This chat's other threads, newest first:")
        for t, tid in others:
            st = thread_status(listread.by_id(tid), saved.get(tid), today)
            lines.append(f"- {t}" + (f" · {st}" if st else ""))
    import chat_marks  # the prompt hook's part (session_event.py)

    later = chat_marks.waiting_here(HOME, sid)
    if later:
        lines.append("Asked for in this chat, up next: " + "; ".join(name for name, _ in later))
    # Claude Code holds a slash command typed mid-turn until the turn ends (documented): the status line's link doesn't wait
    wait = f"Typed while Claude is working, {typed} opens the row when the turn ends."
    lines.append(
        wait + (" To open it at once, click the thread's name in the status line." if launcher() != "Terminal" else "")
    )
    return "\n".join(lines)


def program_main() -> None:
    """Print Claude Code's status line, when started with --statusline.

    By name (mac/shabash_engine.py) or as a script. Started any other way, it does nothing."""
    if "--statusline" not in sys.argv[1:]:
        return
    with agentio.traced("row_link statusline"):  # a status line never shows a traceback: it goes to hook-errors.log
        # Claude Code's settings alone have this line: off, it's empty, and nothing is kept (agentio.answered)
        on = not flags.app_gone() and flags.hooks_on("claude")
        print(statusline(json.load(sys.stdin)) if on else "")


if __name__ == "__main__":
    program_main()
