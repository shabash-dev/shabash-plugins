#!/usr/bin/env python3
"""Compress one session's transcript into Shabash's archive, unless the company's policy forbids it.

It goes to ~/.shabash/archive/claude/<project folder>/<session>.jsonl.gz.

Same layout and index as Shabash's archive.py, so either can restore it for `claude --resume`.
"""

from __future__ import annotations

import gzip, json, os, sys, fcntl


os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flags  # the data folder
import own  # the data folder's files
import reads  # what this reads outside the data folder, and why (a copy of the engine's)


def company_policy(home: str) -> dict[str, object]:
    """Return the company's policy, empty when it has none and with archiving off when it can't be read.

    It's policy.json (see Shabash's policy.py), read here without the engine. Unreadable means strictest.
    """
    for p in flags.policy_files(home):
        policy = reads.at(p, "setup")
        policy.looked()
        if policy.exists(p):
            try:
                with policy.open_text() as fh:
                    d = json.load(fh)
                return d if isinstance(d, dict) else {"archive": False}
            except (OSError, ValueError):
                return {"archive": False}
    return {}


def main(src: str) -> None:
    home = flags.find_data_home()
    if company_policy(home).get("archive") is False:
        return
    sid = os.path.basename(src)[:-6]
    project_dir = os.path.basename(os.path.dirname(src))
    dst = os.path.join(home, "archive", "claude", project_dir, sid + ".jsonl.gz")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    chats = reads.at(os.path.dirname(src), "claude-history")  # the chat, named on its folder's line
    index = os.path.join(home, "archive", "index.json")
    # the copy and the index under one lock, as archive.py's archive_sessions holds it: sessions can end at the same moment, and a
    # Refresh's archive writes the same copy: without the lock, a chat ending during a Refresh takes its .tmp from
    # under it and the Refresh ends on FileNotFoundError
    with open(index + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        size = chats.getsize(src)  # the size the index keeps is the size copied, should the chat grow meanwhile
        with chats.open_bytes(src) as fi, gzip.open(dst + ".tmp", "wb", compresslevel=6) as fo:
            left = size
            while left > 0:
                chunk = fi.read(min(1 << 20, left))
                if not chunk:
                    break  # shorter than it was a moment ago: what's there is what's kept
                fo.write(chunk)
                left -= len(chunk)
        size -= left
        os.chmod(dst + ".tmp", 0o600)  # as private as Claude Code's own transcript
        os.replace(dst + ".tmp", dst)
        data = {}
        if own.is_path_there(index):
            with own.open_text(index) as fh:
                data = json.load(fh)
        data[sid] = {"project_dir": project_dir, "size": size, "archived": own.read_file_size(dst)}
        with own.open_text_to_write(
            index + ".tmp", "w"
        ) as out:  # closed, so its bytes are written, before it's renamed
            json.dump(data, out)
        os.replace(index + ".tmp", index)


def program_main() -> None:
    """Archive the one session whose transcript is named first on the command line.

    It's started by name (mac/shabash_engine.py) or as a script.
    """
    main(sys.argv[1])


if __name__ == "__main__":
    program_main()
