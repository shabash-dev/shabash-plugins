"""Local MCP Apps renderer. No repo access, storage, network client or git commands."""

import json
import sys
from pathlib import Path
from typing import Any

URI = "ui://shabash/board-v1.html"
MIME = "text/html;profile=mcp-app"
VIEWS = ["Work", "Git", "PRs", "Recap", "Connections"]
RESOURCE = {"uri": URI, "name": "Shabash", "mimeType": MIME}
HELP = [
    (
        "Shabash for Mac",
        "Track work across repos and see which sessions need input. Free for individuals. https://shabash.tech/",
    ),
    (
        "Codex Cloud",
        "In Shabash for Mac, open Settings → Connections. Turn on Codex Cloud and select a folder for each environment. Turn it off to forget those task details.",
    ),
    (
        "Workflow",
        "For local reminders, enable shabash-workflow only if Mac hooks are off. It receives prompt and tool events in memory. Disable it in Plugins and start a fresh session to stop.",
    ),
    ("Repo access", "Each check is optional and expires after one report. Choose Session only to skip Git and GitHub."),
]
TEXT = {"type": "string", "minLength": 1}
FIELDS = {"title": TEXT, "evidence": TEXT, "status": TEXT}
ROW = {
    "type": "object",
    "properties": {**FIELDS, "view": {"enum": VIEWS[:4], "type": "string"}},
    "required": [*FIELDS, "view"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {"scope": TEXT, "view": {"type": "string", "enum": VIEWS}, "rows": {"type": "array", "items": ROW}},
    "required": ["scope", "view", "rows"],
    "additionalProperties": False,
}
TOOL = {
    "name": "show_board",
    "description": "Show session evidence. Use Verified, Missing or Unverified for Work. Include scope and unavailable sources.",
    "inputSchema": SCHEMA,
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
    "_meta": {"ui": {"resourceUri": URI}, "openai/outputTemplate": URI},
}


def report(data: dict[str, Any]) -> dict[str, Any]:
    rows = data.get("rows")
    scope = data.get("scope")
    if not isinstance(scope, str) or not scope.strip() or data.get("view") not in VIEWS or not isinstance(rows, list):
        raise ValueError("Choose a view and supply scope and rows.")
    lines = [scope]
    clean = []
    for row in rows:
        if not isinstance(row, dict) or row.get("view") not in VIEWS[:4]:
            raise ValueError("Choose Work, Git, PRs or Recap for each row.")
        if any(not isinstance(row.get(k), str) or not row[k].strip() for k in FIELDS):
            raise ValueError("Each row needs a title, status and evidence.")
        if row["view"] == "Work" and row["status"] not in ("Verified", "Missing", "Unverified"):
            raise ValueError("Use Verified, Missing or Unverified for Work.")
        clean.append({k: row[k] for k in (*FIELDS, "view")})
    clean.extend({"view": "Connections", "title": title, "status": "", "evidence": body} for title, body in HELP)
    for view in VIEWS:
        if view == "Connections" and data["view"] != view:
            continue
        group = [r for r in clean if r["view"] == view]
        if group:
            lines.append(view)
            lines.extend(f"- {r['title']} {r['status']} — {r['evidence']}" for r in group)
    if not rows and data["view"] != "Connections":
        lines.append("No results in this report.")
    return {
        "content": [{"type": "text", "text": "\n".join(lines)}],
        "structuredContent": {"scope": scope, "view": data["view"], "rows": clean},
    }


def respond(req: dict[str, Any]) -> dict[str, Any]:
    method = req.get("method")
    params = req.get("params", {})
    msg = {"jsonrpc": "2.0", "id": req.get("id")}
    if not isinstance(params, dict):
        return {**msg, "error": {"code": -32602, "message": "Expected an object."}}
    result: dict[str, Any]
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version
            if version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
            else "2025-11-25",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "shabash-board", "version": "0.4.11"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "resources/list":
        result = {"resources": [RESOURCE]}
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif method == "resources/read" and params.get("uri") == URI:
        html = Path(__file__).with_name("board.html").read_text(encoding="utf-8")
        result = {"contents": [{**RESOURCE, "text": html}]}
    elif method == "tools/call" and params.get("name") == TOOL["name"] and isinstance(params.get("arguments"), dict):
        try:
            result = report(params["arguments"])
        except ValueError as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    else:
        return {
            **msg,
            "error": {
                "code": -32602 if method in ("tools/call", "resources/read") else -32601,
                "message": "Unknown method, tool or resource.",
            },
        }
    return {**msg, "result": result}


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            print(
                json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}),
                flush=True,
            )
            continue
        if isinstance(request, dict) and "id" in request and "method" in request:
            print(json.dumps(respond(request)), flush=True)
