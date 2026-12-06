"""The chats Shabash opens, known by their session IDs (Robin, 3 Nov for Sort with Claude, 4 Nov for every chat
Shabash opens: Claude there can't open Claude Code's settings files). Each launch gets a random token written into its
prompt. The prompt carries it into the chat, fresh or resumed, and the prompt hook claims it for that session. From
then on the hook before a tool runs (chatlock.py) knows the session as one Shabash opened by its ID, never by its name
or its words.

  issue(root, chore)       a new token for a launch in root, and the line its prompt ends with
  marked(prompt, root)     the prompt with that line, unless it carries a mark already
  chore_prompt(prompt)     whether the prompt carries the mark of a clean-up chat: no thread is made of it
  claim(session, prompt)   the session whose prompt carries an unclaimed token becomes one Shabash opened
  adopt(session, root)     a chat Shabash reopens with no prompt, known by its session ID already
  is_ours(session)         whether a session is one
  may_save(session, step)  whether a Save, Restore or Back up chat may take its one git step now ("commit" or
                           "push", the one its mark names): the turn answering the person's reply to its ask
                           (_saves_on; Robin, 22 Nov)
  saving(session)          whether a chat is one of those, asking or answered: its own words say its git steps

Kept in ~/.shabash/opened-chats.json (sort-chats.json until 4 Nov, moved on first use). Standard library, flags and own
only: the hooks carry a copy (mac/build.sh).
"""

from __future__ import annotations

import os, re, time

TYPE_CHECKING = False  # typing is for the type checker only: the hook before every tool step imports this
if TYPE_CHECKING:
    from typing import Dict, Optional, Tuple, TypedDict

    class OpenedChats(TypedDict):
        """opened-chats.json: each token issued ({root, at, chore?}) and each session that claimed one ({id: token}),
        as read (_load): each value is checked where it's used."""

        tokens: Dict[str, object]
        sessions: Dict[str, object]
        saves: Dict[str, object]


import base, flags, own

# the one git step a chat's save mark lets through: Save, Restore and init commit, Back up pushes
STEPS = ("commit", "push")
LINE = "Shabash's mark for this chat: chat-{}"
# sort- was the mark's prefix until 4 Nov: a token issued then is kept up to KEEP_S, so its prompt still claims it
TOKEN = re.compile(r"Shabash's mark for this chat: (?:chat|sort)-([0-9a-f]{24})\b")
KEEP_S = 30 * 86_400  # a token never claimed is dropped after this long


def _file() -> str:
    path = os.path.join(flags.home(), "opened-chats.json")
    old = os.path.join(flags.home(), "sort-chats.json")
    if not own.exists(path) and own.exists(old):  # its name until 4 Nov, when every chat Shabash opens joined Sort's
        try:
            os.replace(old, path)
        except FileNotFoundError:
            pass  # another hook moved it a moment ago: it's there now
    return path


def _load() -> OpenedChats:
    d = base.json_file_object(lambda: own.open_text(_file()))  # _file() inside: a move it can't make reads as none
    if d is None:  # none yet, or cut off: no chats of Shabash's known
        return {"tokens": {}, "sessions": {}, "saves": {}}
    tokens, sessions, saves = d.get("tokens"), d.get("sessions"), d.get("saves")
    return {
        "tokens": tokens if isinstance(tokens, dict) else {},
        "sessions": sessions if isinstance(sessions, dict) else {},
        "saves": saves if isinstance(saves, dict) else {},
    }


def _save(d: OpenedChats) -> None:
    own.write_json(_file(), d)


def issue(root: str, now: Optional[float] = None, chore: bool = False, saves: Optional[str] = None) -> Tuple[str, str]:
    """A new token for a chat Shabash opens in root, and the line its prompt ends with. chore: the chat is a clean-up
    (Clean them up), whose prompt gets no thread, list or branch (Robin, 13 Nov: "it's just a clean up task"). saves:
    the one git step (STEPS) of a Save, Restore, Start saving versions ("commit") or Back up ("push") press for
    someone who doesn't use git, whose agent asks before it takes it (may_save)."""
    if saves is not None and saves not in STEPS:
        raise ValueError(f"not a step a save mark allows: {saves!r}")  # a bug in its caller
    t = now if now is not None else time.time()
    d = _load()
    d["tokens"] = {
        k: v
        for k, v in d["tokens"].items()
        if isinstance(v, dict) and isinstance(v.get("at"), (int, float)) and t - v["at"] < KEEP_S
    }
    # a chat's mark goes with its token
    d["sessions"] = {s: k for s, k in d["sessions"].items() if isinstance(k, str) and k in d["tokens"]}
    d["saves"] = {s: v for s, v in d["saves"].items() if s in d["sessions"]}
    import secrets  # here, not at the top: only issue() makes a token, and the hooks never call it

    token = secrets.token_hex(12)
    d["tokens"][token] = {
        "root": root,
        "at": t,
        **({"chore": True} if chore else {}),
        **({"saves": saves} if saves else {}),
    }
    _save(d)
    return token, LINE.format(token)


def claim(session: object, prompt: object) -> bool:
    """The session becomes one Shabash opened when its prompt carries a token Shabash issued and no session claimed
    yet."""
    sid = _session(session)
    m = TOKEN.search(prompt) if sid and isinstance(prompt, str) else None
    if not sid or not m:
        return False
    d = _load()
    token = m.group(1)
    if token not in d["tokens"] or any(v == token for v in d["sessions"].values()):
        return False
    d["sessions"][sid] = token
    _save(d)
    return True


def _session(session: object) -> Optional[str]:
    """The session's ID, when the event carries one."""
    return session if isinstance(session, str) and session else None


def on_event(kind: str, session: object, prompt: object) -> None:
    """The prompt hook's call on every event: a prompt claims a token it carries; a prompt or a turn's end moves a Save
    or Restore chat's ask on (_saves_on)."""
    if kind == "UserPromptSubmit":
        claim(session, prompt)
    sid = _session(session)
    if kind in ("UserPromptSubmit", "Stop") and sid:
        _saves_on(kind, sid, prompt)


def _saves_on(kind: str, session: str, prompt: object) -> None:
    """A Save or Restore chat's state, moved on by its events (Robin, 22 Nov: no git step unless the agent asks and the
    person says yes):

      event                                   from      to
      a prompt with its save mark (issue's)   any       asked     the press; the agent's turn asks
      the turn ends (Stop)                    asked     waiting   the agent's ask is on screen
      the person's prompt, no mark            waiting   answered  their answer to it: may_save, for this turn
      the turn ends (Stop)                    answered  none      the pass ends with the turn it was for
      another prompt of Shabash's (a mark)    any       none      a new job, never their answer
      the person's prompt, no mark            answered  none      a second message: the turn moved on

    A prompt of the person's while the agent is still on its ask (asked) leaves it asked. Every other chat has none."""
    d = _load()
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
    """The git step a token's save mark lets through (STEPS), or None for a token with none. A token issued before
    23 Nov, when Back up got its own step, says True: those were all commits."""
    v = token.get("saves") if isinstance(token, dict) else None
    return "commit" if v is True else v if v in STEPS else None


def marked(prompt: str, root: str, chore: bool = False, saves: Optional[str] = None) -> str:
    """The prompt as Shabash opens a chat with it: ending with the chat's mark, unless it carries one already (Sort with
    Claude's brief adds its own). chore and saves: as issue's."""
    if TOKEN.search(prompt):
        return prompt
    _, line = issue(root, chore=chore, saves=saves)
    return prompt.rstrip("\n") + "\n\n" + line


def chore_prompt(prompt: object) -> bool:
    """Whether this prompt carries the mark of a clean-up chat Shabash opened (issue's chore), by its token. Only that
    prompt: what the person types later in the same chat is work like any other."""
    m = TOKEN.search(prompt) if isinstance(prompt, str) else None
    if not m:
        return False
    v = _load()["tokens"].get(m.group(1))
    return isinstance(v, dict) and v.get("chore") is True


def sent(prompt: object) -> bool:
    """Whether Shabash sent this prompt: it carries a mark Shabash issued (marked), as every prompt it opens a chat
    with or types into one does. A mark's words with a token Shabash never issued are the person's own typing."""
    m = TOKEN.search(prompt) if isinstance(prompt, str) else None
    return m is not None and m.group(1) in _load()["tokens"]


def adopt(session: str, root: str) -> None:
    """A chat Shabash reopens as it was, with no prompt to carry a mark (Continue's "or open session"): recorded by the
    session ID it reopens."""
    token, _ = issue(root)
    d = _load()
    d["sessions"][session] = token
    _save(d)


def is_ours(session: object) -> bool:
    sid = _session(session)
    return bool(sid) and sid in _load()["sessions"]


def may_save(session: object, step: str) -> bool:
    """Whether this chat is a press's whose mark lets step through ("commit" or "push", issue's saves), in the turn
    answering the person's reply to its ask (_saves_on): the one turn whogate lets its agent take that one step where
    the person said they don't use git."""
    sid = _session(session)
    if not sid:
        return False
    d = _load()
    return d["saves"].get(sid) == "answered" and _step_of(d["tokens"].get(str(d["sessions"].get(sid)))) == step


def saving(session: object) -> bool:
    """Whether this chat is a Save, Restore or Start saving versions press's, at any step (_saves_on): its own words
    say each git step, so the prompt hook adds no git ask of its own (prompt_note.nogit_part)."""
    sid = _session(session)
    return bool(sid) and (sid or "") in _load()["saves"]
