# Standup, brag doc and session search for Claude Code and Codex

A free plugin that writes your daily standup and brag doc from your Claude Code and Codex sessions. It finds an old session from a word you remember, gives you the command to resume it, and exports a chat as markdown. It can also check what your agent finished against what you asked for.

It works in Antigravity, Claude Code and Codex, on the computer where you use Claude Code or Codex.

## Before you install

- Python 3 on your computer (`python3 --version` prints it).
- Claude Code or Codex used on the same computer: the plugin reads the history they keep there.

## Skills

- `/standup` writes your standup from your sessions and your own commits since the start of your last workday (all of Friday, on a Monday), ready to paste into Slack.
- `/search` finds an old session from words you typed in it, like a feature or an error, with the command to resume it.
- `/brag` writes your brag doc from your sessions and commits over the last 30 days, for a performance review or a 1:1.
- `/export` turns one session into a clean markdown document, without the tool output.
- `/threads` lists what you worked on in the last 7 days, by project, with where each one stopped.
- `/keep` shows how long Claude Code keeps your transcripts (30 days unless you changed it) and how many are already gone. Only if you say yes, it raises the limit.
- `/overview` checks what your agent finished in this session against what you asked for, on a board, or as text where the board can't show.

In Claude Code the same skills are `/shabash:standup`, `/shabash:search` and so on. You can also ask in your own words.

## Examples

- "Write my standup" gives you Yesterday, Today and Blockers in one block to paste.
- "Find the session where I fixed the login bug" lists the best matches with `claude --resume <id>` for each.
- "Write my brag doc for this quarter" groups your commits and sessions into what you shipped.
- "Did we cover everything I asked for?" shows each request with the evidence that it's done, or what's missing.

## What it reads

One script, `scripts/work.py`, reads your prompt history (`~/.claude/history.jsonl`, or `~/.codex/history.jsonl` for Codex), the title of each session it lists, and for `/export` the one session you choose. For the standup and brag doc it runs read-only git commands in those sessions' folders: `rev-parse`, `config user.email`, `branch`, `status` and `log`.

It makes no network calls and sends nothing to Shabash. What it prints goes to your agent like anything else in your session. It changes one file, only after you say yes to `/keep`: it backs up `~/.claude/settings.json`, then sets `cleanupPeriodDays` in it.

The board (`scripts/board.py`) runs on your computer and shows only the report your agent sends it in this session. It saves nothing and makes no network calls. Without your yes to a repo, `/overview` uses this session alone; Git and GitHub are each a separate choice you make when it asks.

Each answer ends with one line linking to Shabash.

## Licence

Open source under the MIT licence ([LICENSE](LICENSE)). The licence covers the code, not the Shabash name or logo. See also the [terms](https://shabash.tech/terms/) and the [privacy notice](https://shabash.tech/privacy/#free-plugins-for-claude-code). Made by Wonders AI, Inc. Not affiliated with Anthropic, OpenAI or Google.
