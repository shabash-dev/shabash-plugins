#!/usr/bin/env python3
"""PostToolUse hook: when Claude Code opens a PR, or pushes to a branch that has one, in a repo with a team standard
(.shabash/checks.json), write the Shabash receipt into the PR description, in the background. On a push with no PR,
receipt.py finds none and does nothing. Repos without a standard are
left alone: committing the standard file is the team's opt-in. The repo's .shabash/rules.json decides for everyone
working in it ("work": {"receipts": true} or false); where it says nothing, the person's own Workflow → PR →
PR receipts does ("pr_receipts" in ~/.shabash/shabash.config.json), by gates.receipts_written. Nobody who hasn't said
yes to GitHub in Setup ("consent": {"github": true}) gets one, since the receipt goes through their own gh. The receipt
is told this chat's transcript, the only one it reads while Claude Code history is off in Settings."""

from __future__ import annotations

import json, os, re, sys

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentio  # Codex and Cursor run this hook too
import own, reads  # what this looks at and runs in the repo, and why (a copy of the engine's)
import whose_chat  # whether this chat is one Shabash is in


def main() -> None:
    import flags

    if flags.app_gone():
        return  # Shabash was deleted or is in the Trash: do nothing
    event = agentio.normalize(json.load(sys.stdin))
    if not agentio.answered(event) or not whose_chat.ours(event) or agentio.twin(event, "pr_receipt"):
        # an agent that's off, a chat Shabash isn't in, or Cursor's copy from Claude Code's settings (its own entry
        # writes it)
        return
    given = agentio.tool_input(event).get("command")
    cmd = given if isinstance(given, str) else ""
    # a PR opened (gh or the GitHub MCP tool), or new commits pushed to one: the receipt must vouch for the latest code
    opened = re.search(r"\bgh\s+pr\s+create\b", cmd) or str(event.get("tool_name") or "").startswith(
        "mcp__github__create_pull_request"
    )
    if not (opened or re.search(r"\bgit\s+push\b", cmd)):
        return
    import flags

    # the receipt is written with the person's own gh, only once they said yes to GitHub in Setup (no config, or one
    # that doesn't read: no yes)
    consent = (flags.settings() or {}).get("consent")
    if not (isinstance(consent, dict) and consent.get("github") is True):
        return
    import subprocess  # only for a push or a PR: this hook runs after every shell command

    cwd = event.get("cwd") or os.getcwd()
    # `cd other && gh pr create` or `git -C other push`: the repo is where the command ran, not the session's folder
    m = re.search(r"(?:^|&&|;)\s*cd\s+(\"[^\"]+\"|'[^']+'|\S+)\s*(?:&&|;)", cmd) or re.search(
        r"\bgit\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+)", cmd
    )
    if m:
        there = os.path.join(cwd, os.path.expanduser(m.group(1).strip("\"'")))
        # a shell variable read literally (`cd $W`) or a worktree path joined to itself names no folder here: the
        # session's own folder is the best guess left, as with no `cd` at all
        if not flags.ticked(there, "pr-receipt"):
            return  # a repo the person didn't tick in Setup: not even looked for by name
        if reads.isdir(there, "pr-receipt"):
            cwd = there
    if not flags.ticked(cwd, "pr-receipt"):
        return  # a repo the person didn't tick in Setup: nothing in it is read
    try:
        argv = [flags.program("git"), "rev-parse", "--show-toplevel"]
        top = reads.run_process(argv, "pr-receipt", cwd=cwd, capture_output=True, text=True, timeout=2).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return  # git gave no answer inside the hook's time, or the folder went away: no receipt this time
    if not top:
        return
    team = reads.at(os.path.join(top, ".shabash"), "pr-receipt")
    team.looked()  # the team's checks and standards, by name, with it
    if not (team.exists("checks.json") or team.isdir("standards")):
        return
    import gates  # the team's rules.json, read as the engine reads it (copied beside this hook)

    if not gates.receipts_written(top, flags.person_on("pr_receipts")):
        # the repo's .shabash/rules.json says no receipts ("work": {"receipts": false}), or says nothing and this
        # person hasn't turned them on in Settings (flags.OPT_IN); a repo that says true takes them from everyone
        return
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bg = agentio.background()
    # installed hooks and the plugin keep it in scripts/ next to hooks/; run from the app (managed settings) it's the engine's own
    script = next(
        (
            x
            for x in (os.path.join(here, "scripts", "receipt.py"), os.path.join(here, "receipt.py"))
            if own.isfile(x)  # Shabash's script beside this hook
        ),
        None,
    )
    # the app's hooks are one compiled program, which writes the receipt when it's run by that name
    if "__compiled__" in globals():
        run = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "receipt")]
    elif script:
        run = [sys.executable, script]
    else:
        return
    # the receipt's run, recorded by its own name in the repo; started as Shabash's own program, which records what it
    # reads itself
    reads.run(run, "pr-receipt", top)
    chat = flags.own_transcript(event.get("transcript_path"))
    own.detached(bg + run + ["--repo", top, "--pr"] + (["--chat", chat] if chat else []))


def program_main() -> None:
    """The hook for a PR's receipt, started by name (mac/shabash_engine.py) or as a script."""
    try:
        main()
    except Exception:
        agentio.trace("pr_receipt")  # a hook must never get in the way


if __name__ == "__main__":
    program_main()
