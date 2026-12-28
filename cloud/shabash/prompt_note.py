"""Build the note the agent gets with each prompt, and answer the commands a person types about a task.

The note is made part by part (NOTE_PARTS, in the order the agent reads them), and the thread commands are
/thread, /test, /pr, /merge and /archive.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, json, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, chat_lines, flags, levers, own, programpaths, shabash_line  # the hooks' shared modules, most of them copies of the engine's
from base import shorten_home_path  # a path as Shabash shows one: ~ for your home folder

# the prompt hook's other parts (session_event.py)
import chat_marks, chat_place, chat_tools, cleanup_ask, mark_box, standing_rules, turns, work_level

# work_note loads where it's used: it brings the checklist readers (listprogress, listread, threadrecord), which
# most steps after a tool call don't need
import kinds  # the hook events' names

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from session_types import Event, ChatPlace, PlaceFn
    from thread_cmd import Facts

    from typing import Protocol

    import rulebook  # a note's words and their rule (rulebook.Said; prompt_note's own Said is a prompt's shape)

    class Said(Protocol):
        """The facts about a prompt that two parts of its note read.

        They're done_part and nogit_part, and a Prompt is one.
        """

        e: Event
        home: str
        sid: str
        w: ChatPlace | None
        lv: str | None
        dry: bool


def _command_file(home: str, sid: str) -> str:
    # a Cursor chat's /test, /pr, /merge or /archive, not yet handed over
    return os.path.join(home, "command-notes", sid)


def keep_command(e: Event, home: str, sid: str, place: PlaceFn) -> None:
    """Keep the note for a task command typed in Cursor until the agent's next tool step.

    Cursor's prompt hook can't add to what the agent reads (cursor.com/docs/agent/hooks), so a thread command's
    note (command_part) is kept for the answer to the chat's next tool step (command_note).

    Any other prompt clears one that was never handed over, so it can't land on a later prompt's work. The file is
    kept empty when only what's held here changed (changed_rules), so a tool step after a prompt with neither costs
    one failed open.
    """
    import thread_cmd

    if not sid:
        return
    p = _command_file(home, sid)
    said, changed = None, False
    # the hook never gets in the chat's way: on a failure, written down, and Cursor's copy of the command says what to
    # tell the person
    with agentio.traced("session_event keep_command"):
        n = Prompt(e, home, sid, place)
        if thread_cmd.find_command(e.get("prompt"), agentio.profile(e).id):
            said = command_part(n)
        changed = bool(changed_rules(n))  # not said here, so nothing is recorded as given: worked out again then
    try:
        if said or changed:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            own.write_text(p, said or "")
        else:
            os.remove(p)
    except FileNotFoundError:
        pass  # nothing waiting: the usual case


def changed_rules(n: Prompt) -> str:
    """Return the rules turned off since this session got them, and the holds it hasn't been told of.

    That's all a Cursor chat is told of its settings after its start, where its whole note goes
    (session_event.start_note).
    """
    return " ".join(x for x in (off_part(n), holds_part(n)) if x)


def command_note(e: Event, home: str, sid: str) -> str | None:
    """Hand a Cursor session its waiting command note and changed rules once, or None when none wait.

    They go with the answer to its first tool step after the prompt: the chat's thread command note, and the
    rules changed since it was last told them.
    """
    if agentio.profile(e).note_each_prompt or not sid:
        return None
    p = _command_file(home, sid)
    try:
        with own.open_text(p) as fh:
            said = fh.read()
        os.remove(p)
    except FileNotFoundError:
        return None  # nothing waiting: the usual case, one failed open
    rules = changed_rules(Prompt(e, home, sid))
    standing_rules.gave(home, sid, rules)
    return " ".join(x for x in (rules, said) if x) or None


def say_popup(e: Event, home: str, ours: bool, where: object) -> None:
    """Say once on each Mac that a macOS popup about notifications comes from Claude Code, not Shabash.

    It's said in the first Claude Code chat Shabash opens in macOS's Terminal, in the chat rather than the Mac
    app, so the person doesn't take the popup for Shabash's.

    To notify you, Claude Code asks Terminal for its profile's name, and macOS asks you about that under the name of
    Claude Code's program file, which is its version number unless Homebrew installed it ("claude", which says whose
    it is). ours: Shabash sent this prompt (openedchats.on_event); where: the record's (event_log.surroundings).
    """
    if not ours or agentio.profile(e).id != "claude" or not isinstance(where, dict) or where.get("tmux"):
        return
    if os.path.basename(str(where.get("app") or "")) != "Terminal.app":
        return
    try:
        os.close(own.os_open(os.path.join(home, "popup-told"), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError:
        return  # said already, or it can't be noted as said: never in every chat
    shabash_line.say(chat_lines.POPUP, first=True)


def opens_row(e: Event, kind: str) -> bool:
    """Open this session's tasks in the app when the prompt asks for that, and say whether it did.

    The prompt is /thread, and it stops here, so Claude isn't asked anything.
    """
    sid = agentio.session_id(e)
    if not (kind == kinds.PROMPT and sid and asks_for_row(e.get("prompt"), agentio.profile(e).id)):
        return False
    import row_link, thread_cmd

    prof = agentio.profile(e)
    first = str(e.get("prompt") or "").split(None, 1)[0:1]
    # the command's text pasted in: its own name, as the agent types it (/thread, $shabash-thread)
    typed = first[0] if first and first[0].startswith(prof.typed) else thread_cmd.as_typed("thread", prof.id)
    print(json.dumps(agentio.block_prompt(e, row_link.open_row(sid, e.get("cwd"), typed, prof.id))))
    return True


def asks_for_row(prompt: object, agent: str) -> bool:
    """Whether the prompt is the command that opens the session's tasks in the app.

    That's /thread: its text, or the typed name.

    In Codex ($shabash-thread) and Cursor the typed name counts only when that agent's command of that name is
    Shabash's (thread_cmd.typed_as).
    """
    import thread_cmd

    p = str(prompt or "").strip()
    first = p.split(None, 1)[0] if p else ""  # /thread with words after it is still /thread
    if thread_cmd.ROW_MARK in p:  # in /thread's text (commands/*.md), however it reaches the hook
        return True
    if agents.get_profile(agent).commands_dir is None:  # Claude Code's: the command's own name, or the plugin's
        return first in ("/thread", "/threads:thread")
    return thread_cmd.typed_as(p, agent, ("thread",)) == "thread"


# ---------- the note on a prompt: its parts, in the order the agent reads them ----------
#
# notes() is NOTE_PARTS, each a sentence or two (or None), joined with a space; then, for Codex and Cursor, how to
# change a checklist with Shabash's helper. To change what a part says, change its function; to change the order,
# change NOTE_PARTS.


class Prompt:
    """One prompt's facts, worked out once for every part of its note to read.

    They're worked out in this order: the event, the data folder, the session, whether the agent saves with
    Shabash's helper (Codex, Cursor), where the folder is in Shabash (place_of, and its answer, or None), and
    how far Claude takes git there (git_level).
    """

    __slots__ = ("e", "home", "sid", "tool", "place", "w", "lv", "start", "dry")

    def __init__(self, e: Event, home: str, sid: str, place: PlaceFn | None = None, dry: bool = False) -> None:
        self.e, self.home, self.sid = e, home, sid
        self.dry = dry  # the note built only for its words (notes' dry): no part writes a file
        self.tool = bool(agentio.profile(e).helper_file)
        self.place = place or chat_place.place_of(e.get("cwd"), home, sid)
        self.start = chat_place.start_of(e.get("cwd"), home)  # a folder of repos or a planning repo
        try:
            self.w = self.place()
        except (
            Exception
        ):  # where() answers git and data.json failures itself: the parts that need the place say nothing
            agentio.trace("session_event place")
            self.w = None
        self.lv = work_level.git_level(self.w.folder) if self.w else work_level.git_level(e.get("cwd"))


def off_part(n: Prompt) -> str | None:
    """Return the rules this session was given that the person has turned off since, or None.

    They're standing_rules.taken_back's.
    """
    if n.dry or not n.sid:
        return None
    # a switch's rule given with no repo (how to carry on) is marked with none
    import hold_words

    got = [standing_rules.taken_back(n.home, n.sid, root) for root in ("", *hold_words.roots(n))]
    return " ".join(x for x in got if x) or None


def work_part(n: Prompt) -> str | None:
    """Return the checklist of the task this session is on.

    It's work_context's.

    From a folder of repos, git is the task's repo's.
    """
    import work_note

    cwd = n.w.folder if n.start and n.w else n.e.get("cwd")
    return work_note.work_context(
        cwd,
        n.home,
        n.e.get("session_id"),
        lv=n.lv,
        place=n.place,
        tool=n.tool,
        cloud=n.e.get("cloud") is True,
        recorded=recorded_chat(n),
        dry=n.dry,
    )


def repos_part(n: Prompt) -> rulebook.Said | None:
    """Say where each of a task's repos is and to read its guides first, or None when it names none.

    It's for a chat in a folder of repos, on a task whose list names its repos.

    Claude Code loads a repo's CLAUDE.md only once it opens a file there; this says so before it plans.
    """
    if not (n.start and n.w and n.sid):
        return None
    tasks = chat_marks.session_tasks(n.home, n.sid)
    if not tasks:
        return None
    import checklist_text

    tid = tasks[-1][1]
    c = chat_marks.thread_list(n.w.project["key"], tid)
    by = {checklist_text.repo_name(r.get("name")): r for r in n.start.get("all") or []}
    rs = [by[x] for x in (c["repos"] if c else []) if x in by]
    if not rs:
        return None
    shown = shorten_home_path
    where_ = "; ".join(
        f"`{checklist_text.repo_name(r['name'])}` at `{shown(r['path'])}`"
        + (f" (read {', '.join(f'`{g}`' for g in r.get('guides') or [])} there first)" if r.get("guides") else "")
        for r in rs
    )
    many = (
        " Each repo's change is its own PR: use the same branch name in each, so Shabash shows them as one thread."
        if len(rs) > 1
        else ""
    )
    import rulebook

    return rulebook.get_always_yes("R-read-guides").tell(
        f"Shabash: this thread's repos: {where_}. Read each one's guides before you plan or change its files; run each repo's git and "
        f"checks in that repo.{many} Don't mention this note unless asked.",
    )


def ask_part(n: Prompt) -> str | None:
    """Have the agent ask before a new session joins an open task, or return None when there's none to ask.

    It's for a fresh session in a repo Shabash knows, with open tasks: Claude asks before joining one, only when
    the message carries one on (ask_note).

    Said once per session: an answer that names the task isn't asked again.
    """
    w, home, sid = n.w, n.home, n.sid
    if not ((w or n.start) and sid) or chat_marks.session_tasks(home, sid):
        return None
    once = os.path.join(home, "offered", sid)
    if own.is_path_there(once):
        return None
    import work_note

    if n.start:
        offered = work_note.offers_here(home, n.start)
    elif w:
        offered = work_note.offers(w.project)
    else:
        return None  # neither: returned above
    if not offered:
        return None
    if not n.dry:  # asked: not again this session
        os.makedirs(os.path.dirname(once), exist_ok=True)
        open(once, "w").close()
        standing_rules.prune(
            os.path.dirname(once), levers.OFFER_ASKED_KEPT_DAYS
        )  # long past any first message: the folder stays small
    whose = "the open threads in the repos here" if n.start else "this repo's open threads"
    shabash_line.say(agentio.for_caller(chat_lines.OFFERED).format(n=len(offered), s="s" if len(offered) != 1 else ""))
    return work_note.ask_note(offered, mark_box.box_path(home, sid), tool=n.tool, sid=sid, whose=whose)


# the person saying the work is done is the usual way it ends: Claude ticks
# what's true and says what git still holds, since Shabash counts it done only once git shows it landed (settle.py).
# Said only when the message talks of being done, so other prompts' notes stay as short as they were
SAYS_DONE = re.compile(r"\b(done|finished|complete|completed|ship(ped)? it|close (it|this) out)\b", re.I)


def done_part(n: Said) -> rulebook.Said | None:
    """Tell the agent what to settle when the person says the task is done, or return None.

    It's for a session on a task that hasn't merged: tick what's true, and say what's left; then its git, as the
    Stop hook says it for the repo (work_level.git_ask), wherever the chat stands.

    Merged work gets nothing here: the work note already says it merged, and a merged task is never told to be moved
    on.
    """
    import fixcheck

    said = n.e.get("prompt")  # the person's own words only: never a job's "completed" or an agent's report
    tasks = (
        chat_marks.session_tasks(n.home, n.sid)
        if n.sid and fixcheck.typed(said) and SAYS_DONE.search(str(said or ""))
        else []
    )
    if not tasks:
        return None

    w = n.w  # the prompt's own place, as its other parts read it
    tid = tasks[-1][1]  # the task it's on now, as current_task reads it
    mine = chat_marks.thread_list(w.project["key"], tid) if w else None
    if mine and mine["archived"]:
        return None
    # the repo's level, as finished_note reads it on the default branch, and its git in the Stop hook's words
    # (work_level.git_ask); a folder with no git has none to name
    ask = work_level.git_ask(n.lv or work_level.told_level(w.folder), w) if w and chat_place.in_git(w) else ""
    import rulebook

    # its git before "it's finished", so the person hears it once the git is done
    return rulebook.get_always_yes("R-done-said").tell(
        "Shabash: if the person is saying this thread is done, tick the steps that are. If any isn't (theirs included), "
        "say in one line what's left. "
        + (
            f"Otherwise: {ask} Then tell them in one line it's finished."
            if ask
            else "Otherwise tell them in one line it's finished."
        ),
    )


def fix_part(n: Prompt) -> str | None:
    """Ask for the cause and the fix on the checklist when a message reports something broken, or None.

    It's with design checks on in the person's Settings: the cause as seen and what the fix changes go first on
    the list (fixcheck.fix_note), once per task in a session.
    """
    import repotop

    yes = repotop.due().rule("R-fix-cause") if n.sid else None
    if not yes:
        return None
    import fixcheck

    if n.dry or not fixcheck.asks_for_fix(n.e.get("prompt")):
        return None  # a note built only for its words has no prompt, and note_due marks the note as given
    tasks = chat_marks.session_tasks(n.home, n.sid)
    if not fixcheck.note_due(n.home, n.sid, tasks[-1][0] if tasks else ""):
        return None
    shabash_line.say(agentio.for_caller(chat_lines.ASKED_CAUSE))
    return fixcheck.fix_note(yes, on_a_list=bool(tasks))


# A ticked folder with no git (plenty of people vibe-code without it): the agent asks the person once whether to set up
# git and a GitHub repo, and does as much of it as their "Who does git" choice lets it. Instructions only (rule 4): Shabash runs no git in the folder and changes nothing there.
NEW_REPO = "private"  # the new GitHub repo's visibility: private unless the person makes it public
NO_GIT_FIRST = (
    "write a `.gitignore` for what shouldn't be shared (dependencies like `node_modules`, build output, `.env` files, "
    "`.DS_Store`), run `git init`, and check `git status` lists only the project's own files before the first commit"
)
NO_GIT_STEPS = {
    "hand": "they do git themselves: write the `.gitignore` for them (dependencies, build output, `.env` files, "
    "`.DS_Store`), then give them the commands to run in Terminal in this folder: `git init`, `git add -A`, "
    '`git commit -m "First commit"`, then `{create}`',
    "local": NO_GIT_FIRST + "; you don't push here, so give them `{create}` to run in Terminal",
    "push": NO_GIT_FIRST + "; then, if `gh auth status` passes, run `{create}`. If it doesn't, give them "
    "`gh auth login --web` to run in Terminal first",
}
NO_GIT_STEPS["pr"] = NO_GIT_STEPS["push"]


def nogit_part(n: Said) -> rulebook.Said | None:
    """Have the agent offer to set up git in a project folder without it, once per folder, or return None.

    It's for a prompt in a ticked folder with no git, Git reminders on: once per project folder, ever (a no
    isn't asked again), the ask to set up git and a GitHub repo there.

    The folder is the project's own path the chat is in, never a folder inside it (chat_place.where gives the chat's
    own). A detached checkout is in git (its project's git isn't NO_GIT), and says nothing; nor does a Start saving
    versions chat, whose own words set git up on the person's yes (openedchats.is_save_chat).
    """
    import repotop

    yes = repotop.due().rule("R-no-git")
    if not (yes and n.w and not chat_place.in_git(n.w)):
        return None
    import openedchats

    if openedchats.is_save_chat(n.sid):
        return None
    here = os.path.realpath(n.w.folder)
    folder = next(
        (
            r
            for r in (os.path.realpath(x) for x in n.w.project.get("paths") or [])
            if here == r or here.startswith(r + os.sep)
        ),
        here,
    )
    import hashlib

    once = os.path.join(n.home, "nogit-offered", hashlib.sha256(folder.encode()).hexdigest()[:24])
    if own.is_path_there(once):
        return None
    if not n.dry:  # asked: never again for this folder
        os.makedirs(os.path.dirname(once), exist_ok=True)
        try:  # made by this prompt alone (O_EXCL): two chats in the folder at once are offered it once
            fd = own.os_open(once, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:  # another chat's prompt made it since the look above, and offers it
            return None
        with os.fdopen(fd, "w") as fh:
            fh.write(folder)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(folder)).strip("-") or "my-project"
    create = f"gh repo create {name} --{NEW_REPO} --source=. --push"
    shabash_line.say(agentio.for_caller(chat_lines.ASKED_GIT))
    return yes.tell(
        f"Shabash: `{shorten_home_path(folder)}` has no git, so Shabash can't keep its work on a branch or show its pull requests. "
        f"Before you start, ask the person in one line whether to set up git and a {NEW_REPO} GitHub repo for it. If "
        f"they say yes, in `{shorten_home_path(folder)}`, {NO_GIT_STEPS[work_level.who_level(n.w.folder)].format(create=create)}. If they say no, carry on "
        "without it. Shabash asks this once per folder. Don't mention this note unless asked.",
    )


def task_part(n: Prompt) -> str | None:
    """Say which task this session is on, and how to name the next one.

    It's task_note's.
    """
    import work_note

    return work_note.task_note(
        n.home,
        n.sid,
        tool=n.tool,
        start=n.start,
        helper=recorded_chat(n),
        may_lack=agentio.profile(n.e).id if chat_tools.may_lack(n.e) else None,
    )


def recorded_chat(n: Prompt) -> bool:
    """Whether a session's notes tell the agent to save its task through Shabash's helper.

    They name save_task with `work` and `asks`, which makes a recorded thread, when the agent has the helper
    (agentio.helper_here), and the chat has no thread yet or is on a recorded one (list_note.typed, by its log).

    A chat on an old thread keeps the words it's been given, in every agent, until its thread ends.
    """
    if not agentio.helper_here(n.e):
        return False
    import list_note

    now = chat_marks.current_task(n.home, n.sid) if n.sid else None
    return not (now and now.thread_id) or list_note.typed(n.home, now.thread_id)


# each step re-reads the whole chat, tool output and screenshots included, so a chat is told once how to keep its lookups out of it: broad searches and screenshot
# checks in a subagent where the agent has one (agents.Profile.subagent_lookups), files read by the lines needed, tests
# and lint run so only failures print. Advice only, never held. Said once a chat for every agent (standing, no thread),
# and again only after Claude Code compacts, resumes or clears the chat: once_text would leave a short line on every
# later note, and give Codex and Cursor the whole line each time
LOOKUPS = (
    "Keep this chat short: {sub}read files by the lines needed; run tests and lint so only failures print. Don't "
    "mention this note unless asked."
)


def lookups_part(n: Prompt) -> rulebook.Said | None:
    """Say how to keep this session's lookups short, once a session, or None when it's been said.

    The words are LOOKUPS, kept track of by standing_rules.standing: they go with their rule's tag, whole, so
    the note's record takes all of them out (_note_key) and gave() finds them as said.
    """
    import rulebook

    said = rulebook.get_always_yes("R-lean-chat").tell(LOOKUPS.format(sub=agentio.profile(n.e).subagent_lookups))
    return said if standing_rules.standing(n.home, n.sid, None, "lookups", said) else None


def holds_part(n: Prompt) -> str | None:
    """Say what the person's blocks and picks hold a step to here, or None when there's nothing to say.

    The words are hold_words'. They go first, so a chat that opens with a thread command, whose note stops after
    it, is told too; and, before them, that the rules an older Shabash gave this chat are replaced
    (standing_rules.replaced).
    """
    import hold_words

    old = standing_rules.replaced(n.home, n.sid) if n.sid else None
    return " ".join(x for x in (old, hold_words.part(n)) if x) or None


def command_part(n: Prompt) -> str | None:
    """Return the steps for a task command the person typed, or None for any other prompt.

    The command is /test, /pr, /merge or /archive (thread_cmd). The note has the chat's thread, its facts worked
    out here, what isn't ready for the command, and its steps. Any other prompt costs one look at its first word
    or mark.
    """
    import thread_cmd, work_note

    agent = agentio.profile(n.e).id
    name = thread_cmd.find_command(n.e.get("prompt"), agent)
    if not name:
        return None
    f: Facts = {"helper": recorded_chat(n)}  # how a chat with no thread names one (thread_cmd.build_note)
    tasks = chat_marks.session_tasks(n.home, n.sid) if n.sid else []
    task, tid = tasks[-1] if tasks else ("", None)
    if not tid and f["helper"] and chat_tools.may_lack(n.e):
        f["other_way"] = work_note.other_way(n.home, n.sid, agent, n.start)
    if tid and not n.w:  # a thread, in a folder with no place (no branch, or not ticked)
        f["task"], f["id"], f["nowhere"] = task, tid, True
    elif tid and n.w:  # a mark with no thread ID names no thread: note() asks for one
        add_thread_facts(n, n.w, f, name, agent, task, tid)
    shabash_line.say(agentio.for_caller(chat_lines.GAVE_STEPS).format(name=name))
    import rulebook

    return rulebook.get_always_yes("R-thread-commands").tell(
        thread_cmd.build_note(name, f, thread_cmd.said_as(n.e.get("prompt"), agent, name), agent)
    )


def add_thread_facts(n: Prompt, w: ChatPlace, f: Facts, name: str, agent: str, task: str, tid: str) -> None:
    """Add the chat's thread facts to a command's note.

    What it says: its list, its branches, whose its review and merge
    are, its git where the person ticked the folder, and what the command's steps need from them."""
    import chatbranches, listread, reviewstep, thread_cmd

    f["task"], f["id"] = task, tid
    f.update(thread_cmd.list_facts(listread.find_list(w.project["key"], thread=tid)))
    import threadfiles, threadpr

    if threadfiles.is_recorded_list(n.home, f.get("list")):  # its files are Shabash's: its checks marked, not written
        import check_runs

        f["ran"], f["recorded"] = check_runs.MARK, True
    # the branch its PR goes into (threadgate refuses others)
    chat = chatbranches.chat_branch(w.project["key"], f["id"])
    if chat:
        f["chat"] = chat
    import blocks, gitwho, repotop

    # the review, where the person added its block for the repo, read in the chat's folder as mergegate holds it
    f["review"] = repotop.due(n.e.get("cwd")).rule("R-pr-review") is not None

    # whose merge /merge ends in, as mergestage holds it: into the chat's branch, or the default one
    f["merge_yours"] = not blocks.agent_merges(repotop.choices(w.folder or ""), into_main=not chat)
    # a repo with no GitHub has no branch to push or PR (thread_cmd.build_note)
    f["on_github"] = gitwho.on_github(w.project)
    cwd = n.e.get("cwd")
    if cwd and flags.is_folder_ticked(
        cwd, "chat-tracking"
    ):  # git only in a folder the person ticked (AGENTS.md rule 1)
        g = w.project.get("git") or {}
        f.update(
            thread_cmd.git_facts(
                programpaths.require_program("git"), cwd, g.get("default") or None, g.get("github") or None
            )
        )
        if thread_cmd.AFTER in thread_cmd.STEPS[name] and f.get("root"):  # /merge's clean-up, when it's due
            f["copies"] = chat_place.linked_copies(f["root"])
        if thread_cmd.LAYOUT in thread_cmd.STEPS[name]:  # a step that writes a PR's description: /pr's
            import prbody

            f["pr_doc"] = prbody.find_pr_guide(f.get("root"), "chat-tracking")  # the repo's PR template, for its layout
            own = f.get("list") if f.get("recorded") and not f["pr_doc"] else None
            recorded = threadfiles.thread_of(n.home, own) if own else None
            if recorded:  # a recorded thread's description, written by Shabash from its record for --body-file
                f["written"] = threadpr.write_pr(n.home, recorded)
    # /pr and /merge, the review where its block is added
    lst = f.get("list")
    if lst and reviewstep.review_step(name, agent, held=f["review"]):
        # what the person asked in each chat on the thread, for the reviewer
        asks_for(w.project["key"], lst, turns.own_transcript(n.e))
    if name == "archive":
        f["jobs"] = cleanup_ask.running_jobs(turns.own_transcript(n.e), n.home, n.sid) if n.sid else []


def asks_for(company: str, lst: str, chat: str | None) -> None:
    """Write the person's messages about a task to a file beside its checklist, for the PR review.

    The file is <list>.asks.md, with the messages in every chat filed under the list (asks.py), written fresh.

    With Claude Code history off in Settings, only this chat's transcript is read (chat, where it's Claude Code's),
    with what the hooks kept of the others. A failure is traced and the review goes on with the spec and plan: the
    file then says nothing new.
    """
    import asks, chatbranches, levers, listindex, listread, own

    try:
        sids = listindex.sessions_of(company, listread.read_file(lst))
        alone = None
        if not flags.history_yes("claude"):
            kept = {}
            for sid in sids:
                try:
                    with own.open_text(chatbranches.chat_said_path(company, sid), encoding="utf-8") as fh:
                        kept[sid] = fh.read()
                except FileNotFoundError:
                    continue  # the ask check was never sent in that chat: nothing of it is kept
            alone = (chat, kept)
        asks.write_asks_file(lst, sids, flags.claude_dir(), levers.ASKS_READ_SECONDS, levers.ASK_CHARS, alone)
    except OSError:
        agentio.trace("session_event asks")  # a full disk or an unwritable folder: the review still has the doc


# the note's parts, in the order the agent reads them
NOTE_PARTS = (
    holds_part,
    command_part,
    off_part,
    nogit_part,
    work_part,
    repos_part,
    ask_part,
    done_part,
    fix_part,
    task_part,
    lookups_part,
)

# Codex and Cursor can't edit a file in ~/.shabash without asking each time: they change a checklist with the helper
MCP_HINT = (
    " To change a checklist or write one, call the `save_checklist` tool of the `shabash` MCP server with session `{}`, "
    "its path and the whole text."
)


def notes(e: Event, home: str, sid: str, place: PlaceFn | None = None, dry: bool = False) -> str:
    """Return what the agent is told with a prompt, or nothing for a chore session Shabash opened.

    It's the current task's checklist, and how to name a new task. The place is place_of for e's folder, when
    the caller has it. A chore chat gets none, at any message: no thread, list or branch is made of it
    (openedchats.chore_chat).

    With dry it gives only its words, for a note given back after a rewind (standing_rules.rewound): no part
    writes a file (its once marks, a list's session) and the caller takes back the lines they say
    (shabash_line.back_to).
    """
    import openedchats

    if openedchats.chore_chat(sid, e.get("prompt")):
        return ""
    n = Prompt(e, home, sid, place, dry)
    out = []
    for part in NOTE_PARTS:
        with agentio.traced("session_event note part"):  # a part that fails is left out: the others still go
            out.append(part(n))
        if part is command_part and out and out[-1] and recorded_chat(n):
            break  # a recorded chat's thread command: its note has the thread's facts; the rest waits for a message
    ctx = " ".join(x for x in out if x)
    if ctx and n.tool and ("checklist" in ctx or "to-do list is" in ctx or "no to-do list yet" in ctx):
        ctx += MCP_HINT.format(sid)
    return ctx
