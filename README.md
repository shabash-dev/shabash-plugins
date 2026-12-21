# Standup, brag doc and session search for Claude Code and Codex

A free plugin that writes your daily standup and brag doc from your Claude Code and Codex sessions. It finds an old session from a word you remember and gives you the command to resume it. It exports a chat as markdown, and stops Claude Code deleting your sessions after 30 days. It can also check what your agent finished against what you asked for.

## What it does

- `/shabash:standup` writes your standup from your sessions and your own commits since the start of your last workday (all of Friday, on a Monday or a weekend), ready to paste into Slack.
- `/shabash:search` finds an old session from words you typed in it, like a feature or an error, with the command to resume it. It looks through the prompts you typed in the last year.
- `/shabash:brag` writes your brag doc from your sessions and commits over the last 30 days (or a quarter), for a performance review or a 1:1.
- `/shabash:export` turns one session into a clean document: a write-up of what was decided and changed, or the whole conversation without the tool output.
- `/shabash:threads` lists what you worked on in the last 7 days, by project, with where each thread stopped and the command to resume it.
- `/shabash:keep` shows how long Claude Code keeps your transcripts (30 days unless you've changed it) and how many are already gone. Only if you say yes, it raises the limit.

You can also ask in your own words, like "what was I working on?", "find the session where I fixed the login bug" or "write my standup". In Codex, type `@shabash` or ask the same way.

## Check what your agent finished

Ask Shabash “What did I leave unfinished?” or “Did we cover everything I asked for?” In Claude Code use `/shabash:overview`. In Codex mention `@shabash` and ask for an overview.

Work shows the evidence for each request. Expand a row to prepare a follow-up prompt. Git and PRs show the repo checks you chose. Recap summarises confirmed outcomes. Open Connections for Shabash for Mac and Codex Cloud. Hosts without interactive cards get the same report as text.

The free Claude Code and Codex plugin can show a report from this session alone. For one report you can also allow your agent to read the current repo’s changed file names, branches and upstream counts. GitHub is a separate choice. Your agent asks GitHub for PR titles, numbers, branches, merge status, links and merge dates for the repo you confirm. Choose Session only to skip both. The board receives the report in your session and saves no copy of its own.

## Reminders, for people without the Mac app

The optional `shabash-workflow` plugin reminds your agent to keep a checklist and follow your git steps. It receives prompt and shell tool events in memory, writes no files and adds no blocks. Skip it if you have Shabash for Mac, which sends these reminders already. Review its hooks before you trust them: it offers advice in local sessions, your agent runs any git commands under your existing permissions, and a hook event doesn't prove a command succeeded. Disable it in Plugins and start a fresh session to stop.

## Install

Claude Code:

```
claude plugin marketplace add shabash-dev/shabash-plugins
claude plugin install shabash@shabash
```

Codex:

```
codex plugin marketplace add shabash-dev/shabash-plugins
codex plugin add shabash@shabash
```

The first command adds this repo as a plugin source, and the second installs the plugin from it.

Antigravity, to read your Claude Code and Codex sessions from there (the skills are `/standup`, `/search` and so on):

```
agy plugin install https://github.com/shabash-dev/shabash-plugins/tree/main/plugins/shabash
```

You need Python 3 on your computer. Depending on your permission settings, your agent may ask before running the script. In claude.ai chat there's no history to read, so it only works on the computer where you use Claude Code or Codex.

## What it reads, and what Claude sees

The six history commands run through one script, [`plugins/shabash/scripts/work.py`](plugins/shabash/scripts/work.py). It reads:

- your prompt history: `~/.claude/history.jsonl` (Codex: `~/.codex/history.jsonl`), with each prompt's date and folder
- for each session it lists, that session's transcript, only to find its title (Codex: the thread names in `~/.codex/session_index.jsonl`, and the first line of each transcript in `~/.codex/sessions` for its folder)
- for `export`, the one session you choose: your messages and the replies (each cut to 4,000 characters), and one line per tool used, with its description, file or command cut to 100 characters, never the tool's output
- for `keep`, the `cleanupPeriodDays` value in `~/.claude/settings.json`, and the number and size of the transcripts in `~/.claude/projects`
- in the folders those sessions ran in, read-only git commands: `git rev-parse` to find each repo, and for the standup and brag doc `git config user.email` (to find your commits), `git branch`, `git status` (how many files aren't committed) and `git log` (your commits in the window, on the branch that's checked out). If git has no email set, commits are left out.

It makes no network calls of its own and sends nothing to Shabash. Git runs with `--no-optional-locks`, so it doesn't even refresh its index. It changes files only when you say yes to `keep`: the first time, it saves a copy of `~/.claude/settings.json` as `settings.json.shabash-backup`, then it sets `"cleanupPeriodDays"` in the settings file. Your other settings stay the same, though the file is rewritten with two-space indents.

The script prints a list into your session, and that goes to Claude (or Codex) like anything else you do there. For each session, the list has its title, when it was, and the first and last thing you asked (cut to 200 to 240 characters). Threads and search add its folder and session id, to resume it, and search adds the prompt that matched. The standup and brag doc add each project's name, branch and your commit messages. It covers up to 12 sessions per project for threads, 10 for the standup, 20 for the brag doc and 15 search results. `export` sends up to 60,000 characters of the session you picked.

The plugin then tells Claude to leave out your prompts' wording, file paths, session ids and anything that looks like a key from the standup and brag doc, and keys and tool output from an export. Check them before you share them.

Claude is asked to end each answer with one line linking to Shabash.

## Licence and terms

The Shabash Standup & Session Search plugin is open source under the MIT licence ([its LICENSE](plugins/shabash/LICENSE)). The other plugins here are free to install and use, and you can read their code but not copy or reuse it ([LICENSE](LICENSE)). See also the [terms](https://shabash.tech/terms/) and the [privacy notice](https://shabash.tech/privacy/#free-plugins-for-claude-code). Made by Wonders AI, Inc.

Shabash works with Claude Code, Codex and Antigravity. It isn't affiliated with Anthropic, OpenAI or Google.
