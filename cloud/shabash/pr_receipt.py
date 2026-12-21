#!/usr/bin/env python3
"""Write the Shabash receipt into a PR's description when Claude Code opens or pushes to it.

A PostToolUse hook: when Claude Code opens a PR, or pushes to a branch that has one, in a repo with a team standard
(.shabash/checks.json), it writes the receipt in the background. On a push with no PR, receipt.py finds none and does
nothing. Repos without a standard are left alone: committing the standard file is the team's opt-in. The repo's
.shabash/rules.json decides for everyone working in it ("work": {"receipts": true} or false); where it says nothing,
the person's own Workflow → PR → PR receipts does ("pr_receipts" in ~/.shabash/shabash.config.json), by
gates.receipts_written. Nobody who hasn't said yes to GitHub in Setup ("consent": {"github": true}) gets one, since the
receipt goes through their own gh. The receipt is told this chat's transcript, the only one it reads while Claude Code
history is off in Settings."""

from __future__ import annotations

import json, os, sys

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentio  # Codex and Cursor run this hook too
import own, programruns, reads  # what this looks at and runs in the repo, and why (a copy of the engine's)


def main() -> None:
    """Start the receipt for a PR a shell command opened or pushed to, in a repo with a team standard."""
    import flags

    if flags.app_gone():
        return  # Shabash was deleted or is in the Trash: do nothing
    event = agentio.normalize(json.load(sys.stdin))
    if not agentio.heard(event, "pr_receipt"):
        # an agent that's off, a chat Shabash isn't in, or Cursor's copy from Claude Code's settings (its own entry
        # writes it)
        return
    given = agentio.tool_input(event).get("command")
    cmd = given if isinstance(given, str) else ""
    # a PR opened (gh or the GitHub MCP tool), or new commits pushed to one: the receipt must vouch for the latest code
    opened = str(event.get("tool_name") or "").startswith("mcp__github__create_pull_request")
    if not (opened or "push" in cmd or "create" in cmd):
        return  # most steps: the readers of a command's words aren't loaded for them
    here = event.get("cwd") or os.getcwd()
    folders = [here] if opened else _command_folders(cmd, here)
    if not folders:
        return

    # the receipt is written with the person's own gh, only once they said yes to GitHub in Setup (no config, or one
    # that doesn't read: no yes)
    consent = (flags.read_settings() or {}).get("consent")
    if not (isinstance(consent, dict) and consent.get("github") is True):
        return
    tops = dict.fromkeys(top for f in folders if (cwd := _ticked_folder(f, here)) and (top := _team_repo(cwd)))
    run = _receipt_program() if tops else None
    if not run:
        return
    bg = agentio.background()
    chat = flags.own_transcript(event.get("transcript_path"))
    for top in tops:
        # the receipt's run, recorded by its own name in the repo; started as Shabash's own program, which records what
        # it reads itself
        reads.record_run(run, "pr-receipt", top)
        own.start_detached_process(bg + run + ["--repo", top, "--pr"] + (["--chat", chat] if chat else []))


def _command_folders(cmd: str, cwd: str) -> list[str]:
    """List the folder of each push and each new PR in a command, or none when it runs neither.

    `cd other && gh pr create` or `git -C other push`: the repo is where the command ran, not the session's folder. One
    in a folder only the shell knew (`cd "$W"`) ran in the session's own, as far as the command's words say."""
    import gitcmd, tool_call

    ran = tool_call.shell(cmd)
    sent = [*gitcmd.PUSH_CMD.finditer(ran), *tool_call.PR_CMD.finditer(ran)]
    return [tool_call.ran_in(ran, m, cwd) or cwd for m in sent]


def _ticked_folder(there: str, cwd: str) -> str | None:
    """Return the folder a push ran in, or None where the person didn't choose it in Setup.

    Nothing in one they didn't choose is read.
    A folder that isn't there (a relative one, once the step's `cd` has moved the session into it) is the session's own.
    An unticked one isn't even looked for by name."""
    import flags

    if not flags.is_folder_ticked(there, "pr-receipt"):
        return None
    folder = there if reads.is_folder(there, "pr-receipt") else cwd
    return folder if flags.is_folder_ticked(folder, "pr-receipt") else None


def _team_repo(cwd: str) -> str | None:
    """Find the top of the repo at cwd when it has a team standard and takes receipts, else None."""
    import subprocess  # only for a push or a PR: this hook runs after every shell command
    import flags, programpaths

    try:
        argv = [programpaths.require_program("git"), "rev-parse", "--show-toplevel"]
        top = programruns.run_process(
            argv, "pr-receipt", cwd=cwd, capture_output=True, text=True, timeout=2
        ).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return None  # git gave no answer inside the hook's time, or the folder went away: no receipt this time
    if not top:
        return None
    team = reads.at(os.path.join(top, ".shabash"), "pr-receipt")
    team.looked()  # the team's checks and standards, by name, with it
    if not (team.exists("checks.json") or team.isdir("standards")):
        return None
    import gates  # the team's rules.json, read as the engine reads it (copied beside this hook)

    if not gates.receipts_written(top, flags.person_on("pr_receipts")):
        # the repo's .shabash/rules.json says no receipts ("work": {"receipts": false}), or says nothing and this
        # person hasn't turned them on in Settings (flags.OPT_IN); a repo that says true takes them from everyone
        return None
    return top


def _receipt_program() -> list[str] | None:
    """Find how to run the receipt writer from where this hook is installed, or None where it has none."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # installed hooks and the plugin keep it in scripts/ next to hooks/; run from the app (managed settings) it's the engine's own
    script = next(
        (
            x
            for x in (os.path.join(here, "scripts", "receipt.py"), os.path.join(here, "receipt.py"))
            if own.is_file(x)  # Shabash's script beside this hook
        ),
        None,
    )
    # the app's hooks are one compiled program, which writes the receipt when it's run by that name
    if "__compiled__" in globals():
        return [os.path.join(os.path.dirname(os.path.abspath(__file__)), "receipt")]
    if script:
        return [sys.executable, script]
    return None


def program_main() -> None:
    """Run the PR receipt hook, started by name or as a script.

    The app starts it by name (mac/shabash_engine.py)."""
    with agentio.traced("pr_receipt"):  # a hook must never get in the way
        main()


if __name__ == "__main__":
    program_main()
