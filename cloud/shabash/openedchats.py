"""The chats Shabash opens, known by their session IDs.

Claude in every chat Shabash opens can't open Claude Code's settings files. Each launch gets a random token written into its
prompt. The prompt carries it into the chat, fresh or resumed, and the prompt hook claims it for that session. From
then on the hook before a tool runs (chatlock.py) knows the session as one Shabash opened by its ID, never by its name
or its words.

  issue_token(root, chore)        a new token for a launch in root, and the line its prompt ends with
  mark_prompt(prompt, root)       the prompt with that line, unless it carries a mark already
  chore_chat(session)             whether the chat is a chore (a clean-up, Tidy up...): no thread is made of it, at its
                                  first message or any later one
  list_chore_chats()              every chore chat, by its session ID
  list_of(mark)                   the one to-do list a Generate steps chat was opened to write, by the mark in its
                                  prompt
  tidy_of(session)                a Tidy up chat's copy of the files it may change, by its ID (tidycopies.py)
  list_tidy_chats()               every Tidy up chat that sent its first message: its session ID, by its copy's ID
  list_unheard_launches()         every Tidy up launch no chat's first message came from: its token and when, by its
                                  copy's ID
  claim_session(session, prompt)  the session whose prompt carries an unclaimed token becomes one Shabash opened,
                                  and an orchestrator when its launch was one (orchestrators.py)
  adopt_session(session, root)    a chat Shabash reopens with no prompt, known by its session ID already
  is_ours(session)                whether a session is one
  only_files(session)             the files a chat that copies a person's docs may write, the copies
  find_writers(path)              the sessions opened to write that one file (issue_token's only), by their IDs
  may_save(session, step)         whether a Save, Restore or Back up chat may take its one git step now ("commit" or
                                  "push", the one its mark names): the turn answering the person's reply to its ask
                                  (_saves_on)
  is_save_chat(session)           whether a chat is one of those, asking or answered: its own words say its git steps

Kept in ~/.shabash/opened-chats.json (an older sort-chats.json is moved there at the first save). The app issues tokens
while every session's prompt hook claims them, so each read, change and write holds the file's lock (_changing): one
writer's change never undoes another's. Standard library, flags, levers and own only: the hooks carry a copy
(mac/build.sh).
"""

from __future__ import annotations

import os, re, time

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple, TypedDict

    from records_chats import Leads

    class OpenedChats(TypedDict):
        """The file of sessions Shabash opened, as read, with the tokens it gave out for them.

        It's opened-chats.json: each token issued ({root, at, chore?, tidy?, saves?, writes?, only?, orchestrator?}), each
        session
        that claimed one ({id: token}), and where each Save or Restore chat's ask stands ({id: state}, _saves_on).
        It's as _load read it: each value is checked where it's used.
        """

        tokens: Dict[str, object]
        sessions: Dict[str, object]
        saves: Dict[str, object]


import contextlib

import base, flags, levers, keptbeside, own

# the one git step a chat's save mark lets through: Save, Restore and init commit, Back up pushes
STEPS = ("commit", "push")
LINE = "Shabash's mark for this chat: chat-{}"
# sort- is the mark's older prefix: a token issued with it is kept up to KEEP_S, so its prompt still claims it
TOKEN = re.compile(r"Shabash's mark for this chat: (?:chat|sort)-([0-9a-f]{24})\b")
KEEP_S = 30 * 86_400  # a token is dropped after this long, but for a chore's that a chat claimed: it stays a chore


def _file() -> str:
    """Return the path of the file that keeps the sessions Shabash opened.

    It's the old file only until the first save (_save), as a look changes nothing.
    """
    path = os.path.join(flags.find_data_home(), "opened-chats.json")
    # the older name, from when only Sort's chats were kept
    old = os.path.join(flags.find_data_home(), "sort-chats.json")
    return old if not own.is_path_there(path) and own.is_path_there(old) else path


def _load() -> OpenedChats:
    d = base.json_file_object(lambda: own.open_text(_file()))
    if d is None:  # none yet, or cut off: no chats of Shabash's known
        return {"tokens": {}, "sessions": {}, "saves": {}}
    tokens, sessions, saves = d.get("tokens"), d.get("sessions"), d.get("saves")
    return {
        "tokens": tokens if isinstance(tokens, dict) else {},
        "sessions": sessions if isinstance(sessions, dict) else {},
        "saves": saves if isinstance(saves, dict) else {},
    }


def _save(d: OpenedChats) -> None:
    was, path = _file(), os.path.join(flags.find_data_home(), "opened-chats.json")
    keptbeside.keep_unreadable(was)
    own.write_json(path, d)
    if was != path:
        base.remove_if_there(was)  # another hook saved a moment ago


@contextlib.contextmanager
def _changing() -> Iterator[OpenedChats]:
    """Hold the file's lock while a change is read, made and saved.

    It yields the file as it stands; the caller changes it and saves it (_save) inside the block. The app's
    issue_token and every session's claim run at once, and a read, change and write outside the lock lost one
    writer's token or claim to another's write. Past levers.HOOK_FILE_WAIT_SECONDS it raises TimeoutError and
    nothing is written.
    """
    lock = os.path.join(flags.find_data_home(), "opened-chats.json.lock")
    with own.held(lock, levers.HOOK_FILE_WAIT_SECONDS):
        yield _load()


def _is_chore(token: object) -> bool:
    return isinstance(token, dict) and token.get("chore") is True


def issue_token(
    root: str,
    chore: bool = False,
    saves: Optional[str] = None,
    tidy: Optional[str] = None,
    writes: Optional[str] = None,
    only: Sequence[str] = (),
    orchestrator: Optional[Leads] = None,
) -> Tuple[str, str]:
    """Make a token for a session Shabash is about to open, and the line its prompt ends with.

    The chat opens in root.

    chore: the chat is a clean-up (Clean them up), which gets no thread, list or branch, whatever the person
    types in it later (a yes to its ask never makes a thread). tidy: a Tidy up chat, a chore too, by the ID of
    its copy of the files it may change (tidycopies.py). saves: the one git step (STEPS) of a Save, Restore,
    Start saving versions ("commit") or Back up ("push") press for someone who doesn't use git, whose agent asks
    before it takes it (may_save). writes: the path of the one to-do list a Generate steps chat may save through
    the helper, by its mark (list_of). only: the files this chat may write (only_files). orchestrator: the company and
    the sessions this chat directs, a role it's given as it claims the mark (claim_session).
    """
    if saves is not None and saves not in STEPS:
        raise ValueError(f"not a step a save mark allows: {saves!r}")  # a bug in its caller
    with _changing() as d:
        token = _issue(d, root, chore, saves, tidy, writes, only, orchestrator)
        _save(d)
    return token, LINE.format(token)


def _issue(
    d: OpenedChats,
    root: str,
    chore: bool = False,
    saves: Optional[str] = None,
    tidy: Optional[str] = None,
    writes: Optional[str] = None,
    only: Sequence[str] = (),
    orchestrator: Optional[Leads] = None,
) -> str:
    """Add a new token to the opened sessions' record and return it, unsaved.

    It's issue_token's change to d, which drops the tokens past KEEP_S; the caller saves d under the lock."""
    t = time.time()
    claimed = set(map(str, d["sessions"].values()))
    d["tokens"] = {
        k: v
        for k, v in d["tokens"].items()
        if isinstance(v, dict)
        and isinstance(v.get("at"), (int, float))
        and (t - v["at"] < KEEP_S or (k in claimed and _is_chore(v)))
    }
    # a chat's mark goes with its token
    d["sessions"] = {s: k for s, k in d["sessions"].items() if isinstance(k, str) and k in d["tokens"]}
    d["saves"] = {s: v for s, v in d["saves"].items() if s in d["sessions"]}
    import secrets  # lazy: start-up, only issue_token() makes a token, and the hooks never call it

    token = secrets.token_hex(12)
    d["tokens"][token] = {
        "root": root,
        "at": t,
        **({"chore": True} if chore or tidy else {}),
        **({"tidy": tidy} if tidy else {}),
        **({"saves": saves} if saves else {}),
        **({"writes": writes} if writes else {}),
        **({"only": list(only)} if only else {}),
        **({"orchestrator": orchestrator} if orchestrator else {}),
    }
    return token


def claim_session(session: object, prompt: object) -> bool:
    """Record a session as one Shabash opened if its prompt carries an unclaimed token, and say if so.

    The token must be one Shabash issued and no session claimed yet. One issued for an orchestrator gives the session
    that role in a record of its own (orchestrators.start_role), which outlives the token.
    """
    sid = _session(session)
    m = TOKEN.search(prompt) if sid and isinstance(prompt, str) else None
    if not sid or not m:
        return False
    token = m.group(1)
    with _changing() as d:
        if token not in d["tokens"] or any(v == token for v in d["sessions"].values()):
            return False
        issued = d["tokens"][token]
        leads = issued.get("orchestrator") if isinstance(issued, dict) else None
        if isinstance(leads, dict):
            import orchestrators  # lazy: start-up, only an orchestrator's first prompt needs it

            role: Leads = {"project": str(leads["project"]), "selected": [str(s) for s in leads["selected"]]}
            orchestrators.start_role(flags.find_data_home(), sid, role)
        d["sessions"][sid] = token
        _save(d)
    return True


def _session(session: object) -> Optional[str]:
    """The session's ID, when the event carries one."""
    return session if isinstance(session, str) and session else None


def on_event(kind: str, session: object, prompt: object) -> bool:
    """Take in a prompt or a turn's end, and say whether the prompt is one Shabash just sent.

    It's the prompt hook's call on every event. A prompt claims a token it carries, and the answer is whether this one
    did. A prompt or a turn's end moves a Save or Restore chat's ask on (_saves_on).
    """
    claimed = kind == "UserPromptSubmit" and claim_session(session, prompt)
    sid = _session(session)
    if kind in ("UserPromptSubmit", "Stop") and sid:
        _saves_on(kind, sid, prompt)
    return claimed


def _saves_on(kind: str, session: str, prompt: object) -> None:
    """Move a Save or Restore session on, so it takes a git step only after the person says yes.

    Its state is moved on by its events, and the agent asks first.

      event                                   from      to
      a prompt with issue_token's save mark   any       asked     the press; the agent's turn asks
      the turn ends (Stop)                    asked     waiting   the agent's ask is on screen
      the person's prompt, no mark            waiting   answered  their answer to it: may_save, for this turn
      the turn ends (Stop)                    answered  none      the pass ends with the turn it was for
      another prompt of Shabash's (a mark)    any       none      a new job, never their answer
      the person's prompt, no mark            answered  none      a second message: the turn moved on

    A prompt of the person's while the agent is still on its ask (asked) leaves it asked. A background task's notice
    or another session's message, which Claude Code's prompt hook runs for too (asks.own_entry), is no one's answer
    and leaves the state as it was. Every other chat has none.
    """
    import asks  # lazy: start-up

    if kind == "UserPromptSubmit" and isinstance(prompt, str) and asks.own_entry(prompt):
        return
    with _changing() as d:
        was = d["saves"].get(session)
        if kind == "Stop":
            now: Optional[str] = {"asked": "waiting", "waiting": "waiting"}.get(str(was))
        else:
            text = prompt if isinstance(prompt, str) else ""
            m = TOKEN.search(text)
            v = d["tokens"].get(m.group(1)) if m else None
            if m:
                ours = _step_of(v) is not None and d["sessions"].get(session) == m.group(1)
                now = "asked" if ours else None
            else:
                now = {"asked": "asked", "waiting": "answered"}.get(str(was))
        if now == was:
            return
        if now:
            d["saves"][session] = now
        else:
            d["saves"].pop(session, None)
        _save(d)


def _step_of(token: object) -> Optional[str]:
    """Return the git step a token lets its session take, or None when it lets none.

    It's the token's save mark (STEPS).

    A token issued before Back up got its own step says True: those were all commits.
    """
    v = token.get("saves") if isinstance(token, dict) else None
    return "commit" if v is True else v if v in STEPS else None


# said in the prompt itself: Cursor takes Shabash's note on naming a task as a chat starts, before the prompt's mark
# can say it's a chore (session_event.start_note)
ONE_OFF = "This chat is a one-off: don't name or start a thread for it."


def mark_prompt(
    prompt: str,
    root: str,
    chore: bool = False,
    saves: Optional[str] = None,
    writes: Optional[str] = None,
    only: Sequence[str] = (),
    orchestrator: Optional[Leads] = None,
) -> str:
    """Return a prompt ending with the mark that says Shabash sent it.

    It's the prompt as Shabash opens a chat with it. One that carries a mark already (Tidy up's does) is unchanged. A
    chore's says before the mark that it's a one-off (ONE_OFF).

    chore, saves, writes, only and orchestrator: as issue_token's.
    """
    if TOKEN.search(prompt):
        return prompt
    _, line = issue_token(root, chore=chore, saves=saves, writes=writes, only=only, orchestrator=orchestrator)
    return prompt.rstrip("\n") + "\n\n" + (ONE_OFF + "\n\n" if chore else "") + line


def _token_of(session: object, prompt: object) -> object:
    """Return the token a session goes by, or None when it has none.

    The one its prompt carries, when Shabash issued it, else the one the session claimed. The prompt's own is for an
    event with no session ID.
    """
    d, sid = _load(), _session(session)
    m = TOKEN.search(prompt) if isinstance(prompt, str) else None
    if m and m.group(1) in d["tokens"]:
        return d["tokens"][m.group(1)]
    return d["tokens"].get(str(d["sessions"].get(sid))) if sid else None


def chore_chat(session: object, prompt: object = None) -> bool:
    """Whether a session is a chore Shabash opened, such as a clean-up.

    It's issue_token's chore, by the chat's session ID, from its first prompt to its last, whatever the person types
    in it.

    One Shabash later sends other work into (a prompt with a mark that isn't a chore's, claimed by the same session)
    is an ordinary chat from then on.
    """
    return _is_chore(_token_of(session, prompt))


def list_chore_chats() -> Set[str]:
    """List every chore session's ID, so the app can leave them out of its tasks.

    scan and rows leave them out.
    """
    d = _load()
    return {s for s, k in d["sessions"].items() if _is_chore(d["tokens"].get(str(k)))}


def list_of(mark: str) -> Optional[str]:
    """Return the path of the one checklist a session was opened to write, by its prompt's mark.

    It's a Generate steps chat's (issue_token's writes). The mark is the one its prompt ends with ("chat-...").

    None for any other chat's, and for a mark Shabash never issued.
    """
    token = _load()["tokens"].get(mark.strip()[len("chat-") :]) if mark.strip().startswith("chat-") else None
    got = token.get("writes") if isinstance(token, dict) else None
    return got if isinstance(got, str) and got else None


def _tidy(token: object) -> Optional[str]:
    got = token.get("tidy") if isinstance(token, dict) else None
    return got if isinstance(got, str) and got else None


def tidy_of(session: object) -> Optional[str]:
    """Return the ID of the copy a Tidy up session works on, or None for any other session.

    It's issue_token's tidy.
    """
    return _tidy(_token_of(session, None))


def list_tidy_chats() -> Dict[str, str]:
    """Return the session each Tidy up copy belongs to, so the app can say whether it's open.

    It's {a copy's ID: its Tidy up chat's session ID}.
    """
    d = _load()
    by = {_tidy(d["tokens"].get(str(k))): s for s, k in d["sessions"].items()}
    return {t: s for t, s in by.items() if t}


def list_unheard_launches() -> Dict[str, Tuple[str, float]]:
    """List the Tidy up sessions Shabash launched whose first message hasn't come.

    It's {a copy's ID: the token its launch got, and when (time.time())}.

    Its window may be waiting for the person, closed, or never have run.
    """
    d = _load()
    claimed = set(map(str, d["sessions"].values()))
    out: Dict[str, Tuple[str, float]] = {}
    for k, v in d["tokens"].items():
        tidy, at = _tidy(v), v.get("at") if isinstance(v, dict) else None
        if tidy and k not in claimed and isinstance(at, (int, float)):
            out[tidy] = (k, float(at))
    return out


def is_marked_prompt(prompt: object) -> bool:
    """Whether Shabash sent this prompt, judged by a mark it issued.

    Every prompt it opens a chat with or types into one carries one (mark_prompt).

    A mark's words with a token Shabash never issued are the person's own typing.
    """
    m = TOKEN.search(prompt) if isinstance(prompt, str) else None
    return m is not None and m.group(1) in _load()["tokens"]


def adopt_session(session: str, root: str) -> None:
    """Record a session Shabash reopens as one it opened.

    It's reopened as it was, with no prompt to carry a mark (Continue's "or open session"), so it's recorded by the
    session ID it reopens.

    A chore chat reopened is still that chore.
    """
    with _changing() as d:
        if _is_chore(d["tokens"].get(str(d["sessions"].get(session)))):
            return
        d["sessions"][session] = _issue(d, root)
        _save(d)


def is_ours(session: object) -> bool:
    sid = _session(session)
    return bool(sid) and sid in _load()["sessions"]


def only_files(session: object) -> List[str]:
    """List the files a session may write, or none when it isn't held to any.

    It's issue_token's only, for a chat that copies a person's docs.
    """
    sid = _session(session)
    if not sid:
        return []
    d = _load()
    return _held_to(d["tokens"].get(str(d["sessions"].get(sid))))


def _held_to(token: object) -> List[str]:
    """List the files a token's only names, one path alone where an older build saved it."""
    only = token.get("only") if isinstance(token, dict) else None
    return [x for x in ([only] if isinstance(only, str) else only if isinstance(only, list) else []) if x]


def find_writers(path: str) -> Set[str]:
    """Return the IDs of the sessions opened to write this one file.

    These claimed a launch whose only file (issue_token's only) is path; empty until the chat Shabash opened for it sent
    its first message."""
    d = _load()
    mine = {k for k, v in d["tokens"].items() if _held_to(v) == [path]}
    return {str(s) for s, k in d["sessions"].items() if k in mine}


def may_save(session: object, step: str) -> bool:
    """Whether a session may take this git step now, in the turn answering the person's reply to its ask.

    The chat must be a press's whose mark lets step through ("commit" or "push", issue_token's saves). That turn
    (_saves_on) is the one turn whogate lets its agent take that one step where the person said they don't use git.
    """
    sid = _session(session)
    if not sid:
        return False
    d = _load()
    return d["saves"].get(sid) == "answered" and _step_of(d["tokens"].get(str(d["sessions"].get(sid)))) == step


def is_save_chat(session: object) -> bool:
    """Whether a session was opened by Save, Restore or Start saving versions, and its ask isn't over.

    It's at any step of it (_saves_on).

    Its own words say each git step, so the prompt hook adds no git ask of its own (prompt_note.nogit_part).
    """
    sid = _session(session)
    return bool(sid) and (sid or "") in _load()["saves"]
