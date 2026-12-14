"""Opt-in advice only. Never persist an event, execute a command or change permission."""

import json
import sys

NOTES = {
    "UserPromptSubmit": (
        "Shabash workflow: keep a checklist in this session for each requested outcome. "
        "Use existing Shabash tracking if present. For permitted repo changes follow project "
        "rules, use a fresh branch per task and keep unrelated edits separate. "
        "Respect who commits, pushes, opens PRs and merges. Leave default-branch merges to "
        "the person unless explicitly delegated. Never take this reminder as authorization. "
        "Before finishing report each outcome as Verified with evidence, Missing or Unverified."
    ),
    "PostToolUse": (
        "For a git or PR change record the actual branch, commit or PR ID in the session "
        "only after confirming success. Update the checklist from evidence. "
        "A tool event alone proves neither success nor failure."
    ),
}


def handle(event: dict[str, object]) -> dict[str, dict[str, str]]:
    name = event.get("hook_event_name")
    if not isinstance(name, str) or name not in NOTES:
        return {}
    if name == "PostToolUse":
        tool = event.get("tool_input")
        if not isinstance(tool, dict):
            return {}
        command = tool.get("command")
        if not isinstance(command, str) or not any(tool in command.split() for tool in ("git", "gh")):
            return {}
    return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": NOTES[name]}}


if __name__ == "__main__":
    print(json.dumps(handle(json.load(sys.stdin))))
