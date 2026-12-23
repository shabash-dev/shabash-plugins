# Find and resume an old Claude Code or Codex session

You fixed this once, in a session from last month, and now you can't find it. This free plugin finds the session from a word you typed in it and gives you the command to resume it.

Ask your agent "find the session where I fixed the payment webhook", or type `/shabash:search webhook`. This is what the search gives it, here on a sample history:

```
# Sessions matching: webhook (2 found)

## checkout
  matched: the webhook retries twice when a card payment fails, find out why
- Thu 10 Dec 16:51 · Retry failed card payments · 2 prompts
  first ask: the webhook retries twice when a card payment fails, find out why
  last ask: add a test for the double retry
  resume: cd /Users/you/code/checkout && claude --resume 7afc8e33-cfd5-57a0-ba5e-8de2f0d96cb6

## checkout
  matched: verify the webhook signature before we parse the body
- Thu 05 Nov 16:36 · verify the webhook signature before we parse the body · 1 prompt
  first ask: verify the webhook signature before we parse the body
  can't resume: the transcript is no longer on this computer
```

The second one can't be resumed because Claude Code deletes a session's transcript after 30 days unless you change that. `/shabash:keep` shows how many of yours are already gone and, only if you say yes, raises the limit. It can't bring back the ones already deleted.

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

The first command adds this repo as a plugin source, and the second installs the plugin from it. Start a new session to use it.

Antigravity, to read your Claude Code and Codex sessions from there (the skills are `/search`, `/standup` and so on):

```
agy plugin install https://github.com/shabash-dev/shabash-plugins/tree/main/plugins/shabash
```

You need Python 3, and no account. Depending on your permission settings, your agent may ask before running the script. It works on the computer where you use Claude Code or Codex. In claude.ai chat there's no history to read.

## What else it does

In Codex, type `@shabash` or ask in your own words.

- `/shabash:threads` lists what you worked on in the last 7 days, by project, with where each one stopped and the command to resume it.
- `/shabash:standup` writes your standup from your sessions and your own commits since the start of your last workday (all of Friday, on a Monday or a weekend), ready to paste into Slack.
- `/shabash:brag` writes your brag doc from your sessions and commits over the last 30 days, or a quarter, for a performance review or a 1:1.
- `/shabash:export` turns one session into a markdown document: a write-up of what was decided and changed, or the whole conversation without the tool output.
- `/shabash:overview` checks what your agent finished in this session against what you asked for, with the evidence for each request. It uses this session alone unless you allow it to read the current repo's changed file names, branches and upstream counts. GitHub is a separate choice: your agent then asks it for the PR titles, numbers, branches, merge status, links and merge dates of the repo you confirm. The report is shown in your session, and the plugin saves no copy.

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

## The other plugins here

- `shabash-workflow` reminds your agent to keep a checklist and follow your git steps. It receives prompt and shell tool events in memory, writes no files and blocks nothing. Skip it if you have Shabash for Mac, which sends these reminders already. It adds hooks (commands that run by themselves on events), so read them before you trust them.
- `shabash-cloud` is for people who use [Shabash](https://shabash.tech/?utm_source=github&utm_medium=readme&utm_campaign=shabash_plugin), a Mac app that tracks coding agents' work. It connects their Claude Code cloud sessions to their Mac, and does nothing without their key.

## Licence and terms

The Shabash Standup & Session Search plugin is open source under the MIT licence ([its LICENSE](plugins/shabash/LICENSE)). The other plugins here are free to install and use, and you can read their code but not copy or reuse it ([LICENSE](LICENSE)). See also the [terms](https://shabash.tech/terms/) and the [privacy notice](https://shabash.tech/privacy/#free-plugins-for-claude-code). Made by Wonders AI, Inc.

Shabash works with Claude Code, Codex and Antigravity. It isn't affiliated with Anthropic, OpenAI or Google.
