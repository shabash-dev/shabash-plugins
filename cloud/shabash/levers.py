"""Levers: the product choices written into the code, in one place.

Each value here is a decision someone may want to change: a window, a cut, a count. Changing one here changes it
everywhere it's used: search for its name to see every effect. The reason is next to each value; where the truth doc
gives one, it's the truth doc's. The unit is in the name.

Not here:
  - values changed without a release: Supabase app_settings (trial caps), read by account.read_account_status
  - a person's own settings: ~/.shabash/shabash.config.json (models and effort for their AI, launcher)
  - a team's rules: .shabash/rules.json in their repo (PR size, sign-off areas)

Changing a value is a product change, not a refactor: it needs the product owner's yes. Some values are also written into
the page (web/), the Supabase functions, the Codex setup or the helper's tool description, which can't import this file:
tests/test_levers.py checks they still agree, and names each place to change with it. A value also written into
the text Claude is given (a step count, a PR size) changes that text, and what the AI is sent.

Standard library only, and nothing imported: the hooks (plugin/hooks) and the receipt (plugin/scripts) carry a byte
copy of this file (mac/build.sh) and read it on every prompt.
"""

# ---------- Rows: what counts as working, quiet and done (work.py, build.py) ----------

# A row is "working" if its session was heard from this recently.
ACTIVE_MINUTES = 20
# A session the hooks heard, but not its end, is working this long after its last turn: 6 hours (live.session_working)
HEARD_WORKING_MINUTES = 360
# A turn a prompt started, with no transcript to look at, reads as working this long with no Stop, 3 hours; past it,
# the Stop was missed (live.session_state)
TURN_WORKING_MINUTES = 180
# A started turn whose transcript hasn't changed in this long reads as over, not working (live.session_state)
TRANSCRIPT_QUIET_MINUTES = 15
# A permission question the agent asked is Needs input this long after it, 12 hours; past it, the session is idle
ASKING_MINUTES = 720
# A turn that ended saying it needs the person is Needs input this long after it; past it, the session reads as idle
WAITING_DAYS = 2
# A session the hooks heard nothing from in this long is left out, unless its process still runs (live.read_last_events)
HEARD_DAYS = 3
# How much of a turn's last message its event line keeps: what the agent needs from the person, else its last line
TURN_NEEDS_CHARS = 240
TURN_SAID_CHARS = 160
# How many of a repo's other sessions the helper names when an agent asks about them, latest heard first
SESSIONS_TOLD_MAX = 20
# A row on the default branch nobody touched in this long has gone quiet (three weeks let dozens pile up). A
# to-do list nobody has touched in this long no longer holds landed work open either.
ROW_QUIET_DAYS = 7
# A thread still open on paper but untouched this long is quiet, not a to-do (Forgotten? and loose ends raise what
# matters).
THREAD_QUIET_DAYS = 45
# What needs you counts only work with something on it in this many calendar days, today being the first: a longer
# window filled the menu bar with threads stopped weeks ago at a step of yours. A review asked of you and Claude waiting on you count whatever their age (rowreview.rank_of).
NEEDS_YOU_DAYS = 1
# A branch untouched this long drops out of work in progress: it isn't listed or compared for overlapping files,
# and uncommitted changes in its checkout count as quiet.
BRANCH_DAYS = 21
# A permission rule for one exact command is a leftover once that command hasn't run in the repo's chats for this many
# days (rulesmap.ran_lately): `npm test` saved once and run daily stays.
RULES_EXACT_DAYS = 30
# How long Undo waits for the tidy chat's hook to finish writing what it saw (tidystate.change_state): a hook holds that
# lock for as long as it takes to hash the copied files; one held longer is a stopped process, and the person is told
TIDY_UNDO_WAIT_SECONDS = 2
RULES_OLD_COPY_MIN = 3  # the rules map: repos repeating a section before it reads as a shared rule copied into each
# How long gitallowed keeps its answer to whether the sandbox stops a repo's push, when no settings file changed: the
# remote can change without one (gitallowed.sandbox_push)
PUSH_SANDBOX_KEPT_DAYS = 1
# The files a session with no unfinished thread edited are kept this long after its last edit, for Same-file warnings: its changes can
# sit uncommitted after its window closes (sessionfiles.py; Settings, the security review and blog/security.md say a day)
SAME_FILE_KEPT_DAYS = 1
# A session's last edit is written down at most this often: each write wakes the page (srv_work_list.WORK_FOLDERS)
SAME_FILE_LAST_SECONDS = 3600
# The most untracked files in one checkout compared with the default branch's history to find copies left behind
# (leftoverfiles.find_leftover_files); past this many, none are taken for copies and every one counts as work.
LEFTOVER_FILES_MAX = 50
# A merge with no checks reported waits this long after the PR last changed (a push): GitHub takes a few seconds to
# list a PR's checks, and a merge seconds after the PR opened would come before any were listed (mergegate.py).
CHECKS_START_SECONDS = 90
# the PR review reads what the person asked in each chat on the thread (asks.py): each message cut at this many
# characters, and the transcripts read within this many seconds of the /pr hook's five (the rest are named, not read).
# A 268 MB transcript reads in about 0.4 s within these.
ASK_CHARS = 4000
# a repo file Shabash hands the person's agent to write (srv_job.write_by_agent): at most this many characters in all, so
# the job's words keep it whole inside the launch's prompt (srv_launch.PROMPT_MAX, 12000)
REPO_FILE_CHARS = 9000
# a team's .shabash/blocks.json longer than this is one that can't be read (teamblocks.parse_blocks): every block's id
# fits many times over, and what's read is kept in the file each hook opens
TEAM_BLOCKS_CHARS = 20_000
ASKS_READ_SECONDS = 2.0
# Merged work stays under Done this long, your merged PRs are fetched from this far back, and a session from before
# Shabash's hooks that changed files shows under Done if it ended this recently (chat_rows.earlier_chats).
DONE_SHOWN_DAYS = 14
# A chat closed in the middle of its work needs you this long; after that it's left mid-work, not an alarm.
CLOSED_MID_WORK_ALARM_DAYS = 2
# Claude finished its turn and the window is still open: it's your turn for this long after its last words.
YOUR_TURN_MINUTES = 12 * 60
# Committers seen this far back say whether a project is a team's (build.py team_of).
TEAM_SEEN_DAYS = 90
# Team's board: PRs merged this recently show in its Merged column; open ones show at any age (team_board.team_feed).
TEAM_FEED_DAYS = 7
# Heads-up: a teammate's merge you have to act on (a migration, new env) shows this long after it merged
# (teammate_merges.heads_up).
HEADS_UP_DAYS = 7
# A card opened on Team's board lists its newest commits up to this many, then "N more commits on GitHub" (teamgit.read_card).
TEAM_CARD_COMMITS_AT_MOST = 4
# The agent's note about teammates' commits on its branch names this many, then "and N more" (branch_news.py).
INCOMING_COMMITS_AT_MOST = 5
# Commits this far back are what Checks counts the code no check has seen against (data.json recent_commits).
CHECKS_COMMITS_DAYS = 120
# The most windows' change streams open at once (events.py): a few of the server's MAX_HANDLERS slots, never all
# of them. Shabash opens two (the window, the panel); one more is refused and opened again at its window's next look.
STREAMS_AT_MOST = 8
# The list of running programs (ps, agentprocs.read_agent_processes) is read at most this often; a look sooner gets the last
# answer, except right after a watched chat's process ended (changes.read_tick_count). Setup says so.
PS_AT_MOST_EVERY_SECONDS = 5
# A list of All work built this recently is shown again rather than rebuilt (a change made in the app always
# rebuilds it): how soon something done outside the app can be late to show.
WORK_REUSE_SECONDS = 15
# How long a build of All work asked for by an agent's event (a hook line, a commit, GitHub due: srv_work_list.BURST_WHYS),
# and the menu bar's count with the window closed (srv_live_count.badge_needs), waits for the rest of its burst, every ask in
# that time joining it: one build a burst, never later than this. The person's own change builds at once (the shape of
# lodash's maxWait and VS Code's Throttler)
WORK_BURST_SECONDS = 0.5
# A run, the Stop hook's sends since the person last typed (stop_sends._send_capped), ends at this many whatever its
# targets: a backstop only, since each target goes at most SENDS_PER_TARGET_MAX times and only to steps open when the
# person typed. Their next message starts a run again. The agent never loops for ever, and goes on until the work is
# as far as their settings take it without extra usage: 10, since a send can re-read a chat of hundreds of thousands
# of tokens
STOP_SENDS_IN_A_ROW_MAX = 10
# A run sends the agent on for one target (a step, a fix, the merge) at most this many times: one not settled after
# that is stuck, and the row says so
SENDS_PER_TARGET_MAX = 2
# The same two limits for a task the person asked to have done without them (save_task's `hands_off`, their own words):
# one step can take a send each for its start, its commit and its check, then more to fix what a review finds, so six
# tries before it's set aside. The run's end is a backstop: 100 sends is about 16 steps that each use all six
HANDS_OFF_TRIES_MAX = 6
HANDS_OFF_SENDS_MAX = 100
# Keep going hands the next piece to a fresh subagent once the chat's context is past this many tokens: every step
# re-reads the whole chat, and the heaviest chats re-read a median 350k to 450k tokens a step, most of a week's usage.
# Anthropic's own guide hands long work to fresh subagents with a written handoff; below this a subagent's own start
# costs about what it saves (stop_sends.fresh_agent)
FRESH_AGENT_TOKENS = 150_000
# keep going's status (status_note.py): the person's first message shown as the chat's goal, cut to this
# many characters, and how many of the last ticked steps or merged PRs it names as done. Small: the agent re-reads the
# status at every step after it lands
STATUS_GOAL_CHARS = 150
STATUS_DONE_MAX = 3
# and each step or name it shows cut to this many characters, Waiting on you and Parked naming at most this many,
# then how many more (the cloud hook's status keeps the same: tests/test_cloud_sends.py)
STATUS_ITEM_CHARS = 80
STATUS_LIST_MAX = 3
# A chat's branch merges into the default branch while behind it if the default branch moved past their merge base
# no longer ago than this: main's newer commits passed their own checks, and GitHub still refuses a merge that
# conflicts. Main takes 12-19 commits during an hour-long full test run, so an up-to-date rule alone would hold a
# merge again and again (chatmerge_gate.held). (hours)
MERGE_BEHIND_DEFAULT_HOURS_MAX = 3
# The window coming to the front reads the history again when its last read is at least this many minutes old, so
# what you come back to is current without pressing Refresh, the way Mail does; a quicker switch between apps reads
# nothing (privacy.js readOnLook; the page repeats it: tests/test_levers.py). (minutes)
HISTORY_READ_ON_LOOK_AFTER_MINUTES = 5
# A look (the window to the front, the page visible again) skips a repo whose GitHub side was read less than
# ghdue.look_gap(repos) seconds ago: a limit on looks, never a cadence (it only removes a read a look would make;
# nothing is read because time passed). The gap is the larger of:
#   GITHUB_LOOK_AT_MOST_EVERY_SECONDS: main read a repo at most once every 90 s while the window was open, so a
#     person switching windows all day asks GitHub no more than main did;
#   3600 * repos * GITHUB_POINTS_PER_REPO_READ_AT_MOST / GITHUB_LOOK_POINTS_PER_HOUR_AT_MOST: so looks alone spend
#     at most half of GitHub's 5,000 GraphQL points an hour per gh sign-in (gh pr list is GraphQL too), leaving the
#     rest for pushes, turns, the CI watch, Refresh and the person's own gh. REST (core) is barely touched: 0 to 2
#     calls a read, of its own 5,000.
# A read of one repo (ghprs.fetch_your_prs) is 8 gh calls: open PRs, merged PRs, the search about you shared across
# repos, up to 4 searches of its own, your PRs' head commits. Measured on Shabash's own repo (3 open PRs, 100
# merged listed), `gh api rate_limit` before and after one read, six reads: graphql used 2, 6, 8, 10, 17 and 30
# points, core 0 to 2; other sessions on the same sign-in were using GitHub meanwhile, so the spread is theirs too
# and the measurement can't give one number. The bound is GitHub's documented cost instead (the requests each
# connection needs, first/last nested, over 100, at least 1 a query): the open list (200: two pages of 100, each with
# checks, files, reviews and review requests of 100) about 8, the merged list 1, the search about you 1, your own
# searches about 4 + 3 + 1 + 2, the head commits 1: about 21; 25 leaves room.
# Worked: 3 repos: 3600*3*25/2500 = 108 s: 33 reads an hour each, 2,500 points (main, every 90 s: 3,000). 20 repos:
# 720 s: 2,500 points (main: 20,000, past GitHub's limit). 60 repos: 2,160 s: 2,500 (main: 60,000).
GITHUB_LOOK_AT_MOST_EVERY_SECONDS = 90
GITHUB_OPEN_PRS_MAX = 200  # a repo's open PRs read at most: the open list above, two pages of 100
GITHUB_POINTS_PER_REPO_READ_AT_MOST = 25
GITHUB_LOOK_POINTS_PER_HOUR_AT_MOST = 2500
# After Claude's push, while your PRs' checks there still run, the repo is read again this often (ghwatch.watch_ci): a
# wait the push started, which ends when every check is final, or after CI_WATCH_MOST_MINUTES. 90 s: main's cadence,
# so a watched repo costs at most 40 reads (1,000 GraphQL points at GITHUB_POINTS_PER_REPO_READ_AT_MOST) an hour,
# as main's did.
CI_WATCH_SECONDS = 90
CI_WATCH_MOST_MINUTES = 60
# Shabash's server is asked for what Claude cloud sessions left in the person's inbox when All work is built, at most
# this often (cloudinbox.take_soon). The list is built when something happens (a look, a hook's line, a change made
# in the app), no longer every minute, so a cloud session's status shows on the next of those, at most this late after.
CLOUD_TAKE_SECONDS = 30
# The most cloud events a take keeps to file when Shabash's hook here doesn't take them (cloudinbox.UNFILED): past it
# the oldest go that hold no commits and no spec or plan (the server's own trim rule, 101), as each event carries its
# session's whole list and its newest files what its older ones did; then, past it still, the oldest of those.
UNFILED_AT_MOST = 1000

# ---------- What a scan keeps of an agent's replies (scan.py, codex.fill_turns and each agent's reader) ----------

# A reply this short or shorter is an acknowledgement ("Done.", "On it"), not what the agent said it did.
REPLY_MIN_CHARS = 80
# Each reply kept is cut to this many characters, and only the latest this many are kept: the write-up's why line
# (writeup.py) takes the last one.
REPLY_CHARS = 1200
# Each prompt the person typed is cut to this many characters when a scan keeps it (each agent's reader).
PROMPT_CHARS = 600
REPLIES_KEPT = 4

# ---------- What a write-up's agent is given to read (writeup.py) ----------

# One project's part of the evidence file is at most this many characters, and holds at most this many commits. Past
# either, the file says how many of each kind it leaves out.
WRITEUP_LOG_CHARS_MAX = 60_000
WRITEUP_COMMITS_MAX = 120
# When it doesn't all fit, threads are first offered this share of the room, in percent, so a period of many threads
# still shows what was done on each day. Room the sessions and commits leave goes to the threads that were skipped.
WRITEUP_THREADS_FIRST_PERCENT_MAX = 25

# ---------- Joining a new chat to open work (plugin/hooks/session_event.py) ----------

# On a chat's first message, the repo's open threads Claude is shown (the most recently active this many), and how
# many it may offer the person. Claude judges which, if any, the message carries on; a guess would file new work under
# an old thread, so the person picks (truth doc: "A new chat joins an open thread only if you pick it"). 15: in a
# sample of 93 chats, all 23 that carried on an earlier thread carried on one of the 15 most recently active.
OFFER_LISTED_TASKS = 15
OFFER_AT_MOST = 3
# finished threads a new chat can carry on (a new thread linked back), changed within this many days, at most so many
OFFER_FINISHED_DAYS = 7
OFFER_FINISHED_TASKS = 5
# A chat is asked once; the record that it was asked is kept this long (a week is long past any first message).
OFFER_ASKED_KEPT_DAYS = 7
# A chat's records of the rules it was told (standing_rules.standing) and of the moments a rule went again (a step
# ticked, a migration edited) are kept this long, then taken out when a chat starts: long past any chat that reads them.
CHAT_RECORDS_KEPT_DAYS = 7
# A chat's note on a prompt goes in full only when it changed (standing_rules.note_as_said). Each prompt is looked for
# in this much of the transcript's end, at its turn's first tool step, to tell whether a rewind cut out what came before
# it, and the last full note under its prompt before the short line goes: from a prompt to its first tool step is about
# 20 KB in the middle of measured chats and 1.4 MB at most. Not found within it counts as cut, or as not there,
# so the note goes in full again.
NOTE_CHECK_BYTES_MAX = 4 * 1024 * 1024
# The line the person sees in Claude Code's chat when Shabash steps in (shabash_line.py) is cut to this many characters:
# one terminal row at a usual width, since a second row breaks Claude Code's indent.
SHABASH_LINE_CHARS = 110
# What a press's failure says (failures.explain_failure) is cut to this many characters where it shows under a button
# or in a banner, so a long message from git, GitHub or the server stays a line or two the person reads.
SAID_CHARS = 300
# ... and to this many where it sits inside a smaller place: a status line of Setup, a search's or a run's answer.
SAID_SHORT_CHARS = 200

# ---------- To-do lists ----------

# A thread's list: Claude keeps this many steps, the git step last (the jobs and notes Claude is given say so, and a
# list Shabash's AI drafts is cut to the most).
STEPS_MIN, STEPS_MAX = 3, 7
# A step is one short line, its outcome in about ten words, verb first; its detail goes in the thread's spec: the
# notes that ask for a list say so.
STEP_WORDS_MAX = 12
# A list an agent writes with its task (listwrite.write_list from a task mark, the shabash helper's save_task) keeps
# at most this many steps, so a list pasted from a long plan stays one a person can scan; the rest are dropped.
LIST_STEPS_KEPT_MAX = 12
# Each step of a list a task mark writes (listwrite.write_list) is cut to this many characters: a step is one short
# line, so the cut only stops a paragraph pasted in as a step.
MARK_STEP_CHARS = 160
# Each step the shabash helper's save_task writes (its todo) is cut to this many characters, for the same reason as
# MARK_STEP_CHARS; the two were set apart and are kept as they are.
HELPER_STEP_CHARS = 200
# A typed thread's asks (callrefusals.list_missing; docs/THREAD-RECORD.md step 3): a save_task that would leave more asks open
# than this, or an ask of more words, is refused, so a thread stays one piece of work and an ask one short line
ASKS_MAX = 12
ASK_WORDS_MAX = 10
# the most words on the button of a question for the person (save_task's `button`): a verb and what it acts on
BUTTON_WORDS_MAX = 3
# How each line a teammate scans in the Work tab is written (standards/docs.md's copy brief says these):
# a check's text, what to try, verb first, is refused past CHECK_WORDS_MAX (callrefusals.list_missing); the others
# are told only, since a name or a reason over by a word is still readable
CHECK_WORDS_MAX = 10
NAME_WORDS_MAX = 10  # a thread's name
# a task's before and after, each what the person sees, are refused past this: two lines in the drawer, room to name the
# exact screen, number or message. At PICTURE_WORDS_MAX they were too vague to use ("exports are handled properly")
BEFORE_AFTER_WORDS_MAX = 16
# a short label of a plan (a product part an ask changes, what the plan decides, each outcome, where a risk leads) is
# refused past this
PICTURE_WORDS_MAX = 6
WHY_WORDS_MAX = 12  # a step's why line
# an ask's own plan in save_plan (how, the way picked, the one turned down): each one line its step opens to on the
# Work tab, refused past this (planrefusals.refuse_step_plan)
STEP_PLAN_WORDS_MAX = 14
COMMIT_WORDS_MAX = 10  # a commit's subject
# a commit of at most this many files has its lines added and removed counted when it's stamped
# (rewrites.count_commit_lines); git takes about 0.08 ms a file, so 200 keeps the commit hook inside its budget
# (ENGINEERING.md §5) where 500 held it past (tests/test_speed_budgets). A step with a commit of more shows no lines
LINES_COUNTED_FILES_AT_MOST = 200
PR_TITLE_WORDS_MAX = 10  # a PR's title
# the most asks a thread ever has, done and closed ones counted: the spec's and plan's part numbers (S12, P12) are read
# as two digits
ASKS_EVER_MAX = 99
# every word Shabash's hooks and helper send an agent over a recorded thread of three asks, from its first prompt to
# its last Stop (the step plan's section 4; tests/test_words_sent.py): an old thread's were about 1,500. What fills
# the 880: main's note to delete a merged branch at the merge moment (gitwho.DELETE_MERGED); save_plan's ask to start
# the plan reader (planread.ASK, 25 words); the line on keeping the chat short (prompt_note.lookups_part, rule
# R-lean-chat, 36 words once a chat on its first prompt), where a fix of one ask must stay under half a whole
# three-ask change; each block the person adds, told once a chat before it refuses a step (rulebook.HOLDS); and the
# note to take turns on the Mac's shared lock before a session's first test run (loadcheck.share_note, rule
# R-share-load, 72 words once a session, with where to run the job, how long to wait and what exit 75 means), since
# several sessions' runs at once heat the Mac and slow each other: 870 with every block on, and no more than before
# with none
THREAD_WORDS_MAX = 880
# the most characters a list's Owner, Company or Short line holds (checklist_text.OWNER, COMPANY and SHORT read no more,
# each by its own pattern), so a name an agent sends longer is refused, not cut (callrefusals.list_missing)
HEADER_CHARS = 60
# how much of a thread's doc (its spec and plan, threaddocs.read_doc) the drawer reads: a big change's plan is a few
# pages, and a runaway one shouldn't stall the drawer (in bytes)
DOC_READ_MAX = 64_000

# ---------- Git ----------

# The longest branch name Shabash gives a thread, from its short name: readable in previews and lists.
BRANCH_NAME_MAX = 40
# Changed lines a PR aims to stay under; bigger work splits into follow-ups (small PRs get better reviews). A team's
# rules.json "work.pr_lines" wins, never below the floor.
PR_LINES, PR_LINES_FLOOR = 400, 50
# Changed lines a change thread's branch reaches before it must save its plan: only bigger change threads are held
# for one. The thread-record eval (tools/design_eval/results/) found a plan cost
# without gain on changes of 20 to 96 lines, where no plan at all passed as many hidden tests in half the minutes;
# 150 is past all of them and well under one PR's 400, so the plan comes while most of a big change is still ahead.
# Counted as the size hold counts a branch (gates.lines_into), at an edit (before_tool._plan_first).
PLAN_LINES = 150
# The most standards a plan names, best first: save_plan answers with each one's whole text, and six of them (about
# 1,500 tokens) are the few a change is built to, not a second copy of the guide.
PLAN_STANDARDS_MAX = 6
# A P1 hold lets the work past on the agent's own reason, a line `<label>: <why>` with the why at least this long
# (rulebook.reason_given): the size's `Over the size:` in a PR's description (sizegate.passes), an agent's `Same folder:`
# in its prompt (before_tool._agent_folder). Long enough to be a reason, never a word typed to get past.
REASON_CHARS = 20
# The size is a soft rule, never exact and never a stop on merging: a PR of any size opens on Claude's own reason
# (REASON_CHARS), and its merge is never held for its size. The prompt note warns from SIZE_NEAR_BUDGET_MIN of the
# size, so the split is planned before the branch is over (work_level.over_budget).
SIZE_NEAR_BUDGET_MIN = 0.75
# A PR this many times its size budget is far past reviewable: merging it isn't a real finish, so it's never "ready"
# on Today (rowreview.rank_of; the page's bigPR files it last in its rank).
READY_PR_BUDGETS_AT_MOST = 10
# How long a build of All work waits for the app to hand over the changes it has seen so far, before reading every
# checkout as it would without a watcher. The app answers in milliseconds; this only bounds a hung one.
WATCH_SYNC_WAIT_MILLISECONDS = 250
# How long a press of Sign in to GitHub waits for gh to print its one-time code (ghsignin.py) before it says gh
# showed none. gh prints it within a second or two of asking GitHub; this only bounds a gh that can't reach GitHub.
GH_CODE_WAIT_SECONDS = 20.0
# Builds in a row the app may leave unanswered before the engine stops asking (each would wait the time above) until
# the app is heard from again.
WATCH_SYNC_MISSES_MAX = 3
# The most allowed folders the app is asked to watch; past this every checkout is read on each look, as without one.
WATCH_FOLDERS_MAX = 256

# ---------- Continue ----------

# What a fresh chat's brief carries of your answers to Claude: your short replies to its questions and your picks in
# its question boxes, the latest this many. Four would leave out a question box's second answer.
BRIEF_ANSWERS_MAX = 6
# The uncommitted files a brief names in the work's checkout; past this, a count of the rest.
BRIEF_DIRTY_FILES_MAX = 15
# The start of the plan you last approved in plan mode, in characters: its goal and approach, with the rest in its file.
BRIEF_PLAN_CHARS = 3000
# A thread's record (brief.lean_record): every prompt and reply about it, without tool output, newest kept whole. Past
# this many characters the oldest replies shrink to their last point. On a sample of 247 threads the median record
# was 6.8k characters, against a median of 10.7 MB of transcripts; a thread that was one long chat reaches the cut
# (the refactor's 15 MB chat held about 100k characters of prompts and replies), and keeps its newest turns whole.
BRIEF_RECORD_CHARS = 80000
# Open session reopens a thread's last chat whole when it was only about that thread and reloading it costs at most
# this many tokens (pickup.loaded_tokens: its messages since the last compaction). Past it, a new chat starts from the
# spec, the plan and the thread's record instead: Claude Code compacts near 160k of its 200k, and a chat this size
# leaves room for the work it reopens for. One button works out which to open.
OPEN_WHOLE_MAX_TOKENS = 60000
# Refusals a brief carries (brief.list_refused): tool calls you said no to, or Claude Code's auto mode blocked, in the work's
# chats, the latest this many. A fresh chat that isn't told tries them again, a blocked production deploy or a
# refused commit among them.
BRIEF_REFUSED_MAX = 6

# ---------- Fetches ----------

# the team's repos are fetched (teamgit), and read from GitHub for its recap (weekmake.team_changes), this many at a
# time: 20 folders wait for the slowest of each batch, not all of them in a row
FETCHES_AT_MOST = 6

# ---------- Requests kept ----------

# The last requests that left the Mac, kept to read word for word in Settings.
SENT_KEPT = 100

# ---------- What Shabash reads on this Mac (reads.py) ----------

# Each process writes what it read at most this often (and at exit): one line per folder per batch, however many of
# its files were read.
READS_BATCH_SECONDS = 60
# What Shabash read is kept this long, as Apple's App Privacy Report keeps an app's accesses for 7 days.
READS_KEPT_DAYS = 7
# All work's cheap check while its window is open (web/app/work-read.js watchWork, every this many seconds): it looks at
# each ticked repo's git files by their times, the privacy report's standing "Watching N repos" line
WORK_CHECK_SECONDS = 5
# Past this size, or once a line in it is a day past READS_KEPT_DAYS, has no time or is dated further ahead of the clock
# than a time zone can put it (readlog._ZONES_APART), reads.jsonl is compacted (by the engine, never on a read's
# thread): lines past the window or with no time go, one dated ahead is dated now, and the rest become one line per
# folder per day. Past the size, the oldest days then go, then the longest files lists are cut, until it's under
# READS_COMPACT_TO_MAX, so the next compaction is a long way off. One that can't get under it (a day alone past it) is
# due again once the file has doubled.
READS_FILE_BYTES_MAX = 2_000_000
READS_COMPACT_TO_MAX = 1_000_000

# ---------- App updates (macupdate.latest_build, mac/ShabashApp.swift) ----------

# The app asks for an update each time it comes forward, never on a timer. An answer that offered
# nothing new is kept this long, so someone switching back to Shabash all day asks Shabash's server about once an hour
# of use instead of every switch, and a new build is still noticed within the hour. Check for Updates and Start always
# ask. An answer that offers a build is used again only once the app has it or said Later to it (its download link lasts
# 10 minutes); a failed check is kept as long, so an outage isn't a request per switch.
UPDATE_CHECK_AT_MOST_EVERY_SECONDS = 3600

# ---------- Crash and problem reports (crashes.py, reports.py) ----------

# The crash inbox a hook or engine step appends to stops growing at this size until the engine gathers it, so a hook
# failing on every prompt while the engine is closed can't fill the disk.
REPORTS_INBOX_BYTES_MAX = 256 * 1024
# Kinds of crash (by signature) waiting to be sent, at most: offline for weeks, the oldest go first.
REPORTS_WAITING_MAX = 50
# Crash reports sent per account per UTC day: the server's own cap (supabase/functions/reports/schema.json).
REPORTS_CRASHES_PER_DAY_MAX = 20
# Crash reports sent in one pass, so a backlog goes out a few at a time rather than all at once.
REPORTS_SENDS_PER_PASS_MAX = 5
# How long a step waits for another engine to finish changing reports.json. Each hold is a small read and write, never a
# call to the server, so past this the other one is stuck: the step is left for the next event.
REPORTS_LOCK_WAIT_SECONDS = 1.0
# The last reports that left the Mac, kept to read in Settings.
REPORTS_LOG_KEPT = 50
# After a crash report couldn't be sent (the server down, a session it won't take), the window coming forward tries again
# at most this often, so days of an outage are about one request an hour of use, not one per switch back. A limit on
# events: time passing never sends; a launch always tries.
REPORTS_RETRY_AT_MOST_EVERY_SECONDS = 3600  # not a shortcut: a limit on the next event trying again; nothing waits
# /thread's openings kept in ~/.shabash/opened.jsonl: which row each one opened, or which way it went without one, so a
# /thread that found nothing is on record rather than waiting to be seen again
OPENED_KEPT = 200
# Jumps in the finished count kept in ~/.shabash/finished-jumps.jsonl: each row counted and why, and the decisions the
# page held, so a banner that read 55 and then 14 is on record rather than waiting to be seen again
FINISHED_JUMPS_KEPT = 100
# Rows named in one jump's line: past any real list, so a runaway page can't write an enormous line
FINISHED_JUMP_ROWS_MAX = 2000
# Builds of Threads kept in ~/.shabash/build-times.jsonl: each one's time by step and its slowest repos, so a change to
# how the list builds is measured in the app (numbers from a copy run without the app's watcher mislead), and
# how many of its slowest repos each line names
BUILD_TIMES_KEPT = 200
BUILD_TIMES_SLOWEST_MAX = 5
# Characters of git or gh's answer a failed read says (review.gh_said), the rest in errors.log: gh's
# whole answer would fill the note
GH_SAID_MAX = 140
# Crash reports a problem report can carry, and how long its text can be: the server's limits (schema.json).
REPORTS_ATTACH_MAX = 5
REPORTS_TEXT_CHARS = 4000

# ---------- Setup ----------

# A folder Claude Code ran in that no project is filed under (a planning repo whose sessions work in other repos, a
# folder of several repos) is listed on Setup's folders step once this many sessions started in it, so one where most
# of someone's sessions start is listed,
# while a folder used once is usually a slip, not where someone works.
SETUP_STARTED_SESSIONS_MIN = 3

# A folder that's gone is offered as renamed to another (projects_file.suggest_renames) on evidence it's the same work, never on
# dates: this many commits its chats made found in the other's history, or this share of the files its chats
# changed found there at the same paths, in percent (3 files at least).
RENAME_COMMITS_MIN = 2
RENAME_FILES_PERCENT_MIN = 50
# An MCP server you've used is described on Setup by at most this many of its tools, the most called first
# (setupmap.py); every count stays for what it can do.
SETUP_TOOLS_NAMED_MAX = 5

# ---------- Where work lives (places.py) ----------

# A folder Claude starts in counts as a folder of repos when it holds at least this many git repos directly: two is
# already work that has to choose a repo.
PLACE_REPOS_FOLDER_MIN = 2
# A repo's one line on what it's for (from its README, CLAUDE.md or manifest, or the person) is cut to this many
# characters: enough for "The Python backend: billing, auth and the job queue", short enough to list ten in a note.
PLACE_ABOUT_CHARS = 200
# A repo Claude starts in is a planning repo when its chats change other repos and at least this share of its files
# (in percent) are notes (.md, .txt): a pilot's "plans" repo of Markdown, from which he works in his team's repos.
PLACE_NOTES_PERCENT_MIN = 80
# A new task from a folder of repos is told the repos it may go in, each with its line: at most this many, so the note
# stays short where someone keeps dozens of repos in one folder.
PLACE_REPOS_LISTED_MAX = 12
# A task names at most this many repos (its `repos:` line, a list's `Repos:` line, Codex's save_task): one thread
# rarely spans more, and a longer line is likely a list pasted by mistake.
REPOS_NAMED_MAX = 8
# Not started reads the plan folders a person picked: it checks every notes file's date and opens at most this many (the
# most recently changed), each up to this many characters, so a folder of hundreds of old notes can't slow All threads.
PLAN_FILES_MAX = 200
PLAN_FILE_BYTES_MAX = 200_000

# ---------- A check's screenshots (checkshots.py) ----------
# The pictures and videos an agent saves of one check, shown under it on the Testing tab: at most this many a check,
# in name order (a phone, a tablet and a desktop width, light and dark, is 6), and each at most this big (a minute of
# screen recording at 1080p is about 30 MB). One past either isn't shown, so a folder an agent fills by mistake can't
# slow the drawer.
CHECK_SHOTS_AT_MOST = 12
CHECK_SHOT_BYTES_MAX = 50 * 1024 * 1024
# Each is deleted from this Mac this many days after its agent saved it, as the app opens (checkshots.delete_old_shots),
# so a folder of screen recordings can't fill the disk. 30: a task's PR has merged or gone quiet by then, and a picture
# put on its PR stays there (shotpost.py).
CHECK_SHOTS_KEPT_DAYS = 30

# ---------- A message to a working session (sessionmessage.py) ----------
# The longest message the person can leave for their agent from a session's row, in characters: a few sentences
# ("use the staging database, not prod"), since a longer brief belongs in the session's window. The box stops there.
MESSAGE_CHARS = 1000
# The longest thing an orchestrator can list as needed from the person, in characters: one question or one step, read in
# a list, since what's behind it is in the session it names.
NEED_CHARS = 300
# The most sessions an orchestrator is told are linked to one thread, the latest ones: enough to find who did the work,
# where a thread carried on for weeks can have dozens and every ID costs the agent tokens in a list of every thread.
THREAD_SESSIONS_AT_MOST = 8
# What an orchestrator reads of a linked session's chat (readchat.py), in characters. A page is about 5,000 tokens, half
# of where Claude Code warns that a tool's answer is long (10,000), so reading a few pages leaves room for the work.
CHAT_PAGE_CHARS = 20000
# The most of one message on a page: a pasted log can be longer than a page, where a prompt or a final report is not.
CHAT_MESSAGE_CHARS = 6000
# The most messages a search of a chat gives at once, the latest, and how much of each: enough to pick one to read.
CHAT_FOUND_AT_MOST = 20
CHAT_SNIPPET_CHARS = 300
# The longest one wait_for_sessions call of an orchestrator stays open with nothing to say (session_wait.py), in minutes:
# under the shortest total limit an agent documents for a tool call (Grok Build's 6,000 s), and long enough that a
# session on a long turn wakes it a few times at most.
SESSION_WAIT_MINUTES = 90
# How often an open wait tells its agent it's still there, in seconds: under the 60 s that the MCP TypeScript SDK gives
# a call by default, which progress restarts. Claude Code ends a call it has heard nothing from in 30 minutes.
SESSION_WAIT_PROGRESS_SECONDS = 45
# How long Codex lets one call to Shabash's helper take, in its entry in Codex's config (hooks_codex.py), in seconds.
# Without it Codex ends a call at 300 s, progress or not (measured on 0.179.0), before most turns end. A wait's longest
# and some room for its answer.
CODEX_CALL_SECONDS = SESSION_WAIT_MINUTES * 60 + 300

# ---------- Tickets ----------

# A guessed ticket prefix counts once PR titles use it with this many different numbers (so "run-13" isn't a ticket).
TICKET_PREFIX_SIGHTINGS = 2
# Linear issues read: yours, plus anything in your teams touched this many days back.
LINEAR_DAYS = 120
# A refresh reads every open issue a tracker gives it, page by page: yours, your Linear teams' recent ones, and the
# open issues of each project yours are in. This many pages of 100 a list is a safety limit, never the normal case:
# 5,000 issues, each page one request of up to 30 seconds, so a refresh can't run for hours on a workspace far past
# any pilot team's. A list that reaches it is said in errors.log (trackers.read_pages), never cut without a trace.
TRACKER_PAGES_AT_MOST = 50
# Pages of 100 issues a card's roadmap on Team reads of one project, done ones too, while the person waits for the
# card (a Linear project, a Jira parent, a GitHub milestone or parent issue); reaching it is said in errors.log too.
TRACKER_PROJECT_PAGES_AT_MOST = 8
# A refresh reads this many Linear projects at a time. Once it sees Linear refuse one, no new project starts beside
# another. Linear's documented limits are requests and points an hour, and the number sent stays the same.
TRACKER_PROJECTS_TOGETHER_AT_MOST = 4
# A ticket's description is kept to this many characters, whichever tracker it's from: all the page shows and the
# agent's job is given.
TICKET_DESCRIPTION_CHARS = 1500

# ---------- Checklists (listindex.py, listread.py, listwrite.py) ----------

# How long an agent's heavy job (a test run, a build, a headless browser) waits for its turn on the Mac's shared lock
# before lockf gives up with exit code 75 (loadcheck.share_note, rule R-share-load), so a wait has a limit
# (standards/concurrency.md). lockf -k gives turns in the order they were asked for, so a wait that ends early and is
# asked again starts at the back: agents told 5 minutes wrote waits of up to 4 hours of their own to keep their place.
# So the job runs as a background step, which has no step limit, and waits up to those 4 hours.
HEAVY_LOCK_WAIT_SECONDS = 4 * 60 * 60
# The same wait for an agent that can't run a step in the background: the wait and the job share one step, which has
# its own time limit (Claude Code's: 2 minutes unless the step asks for more, 10 at most), and a wait the agent cuts
# off never reaches exit 75. Five minutes leaves the job five in a 10-minute step.
HEAVY_LOCK_STEP_WAIT_SECONDS = 300
# How long a writer of a company's checklist index waits for another to let go of its lock. A writer holds it for a
# few milliseconds; past the wait the write is refused, with the error said, and never made without the lock, which
# could undo another writer's: a refused write is said, where one made over another's would be lost without a
# word.
INDEX_LOCK_WAIT_SECONDS = 2
# How long a writer of a thread's log (threadlog.append_event, and a chat's log through it) waits for the writers ahead
# of it to let go of its lock before its line is left out, said in errors.log. A writer holds it while it reads the
# log and writes its line, about 13 ms on a 2,000-line log, so a writer waits out every hold queued ahead of it:
# 102 ms behind 8 writers, 217 ms behind 16 (at 20 ms, 8 writers lost 123 of 160 lines). A second is git's
# own wait for its packed-refs lock (core.packedRefsTimeout) and five times the longest queue measured; a hold grows
# with the log's length, so a log past about 4,000 lines with 16 writers at once comes within half of it. It leaves
# a hook (given 5 s by its agent) its time when a holder has stopped: that costs each hook one wait, never one per
# line (base.lock_within). A tidy's lock is waited for as long (tidystate.change_state), where a hook holds it while it
# hashes the copied files, so its mark is kept rather than dropped too.
THREAD_LOG_WAIT_SECONDS = 1.0
# How long one gh call of a PR's receipt (receipt.py) may take before the receipt gives up on the PR.
RECEIPT_GH_SECONDS = 120
# How long a PR's receipt (receiptwrite.write_pr) waits for another receipt of the same PR to let go of its lock. The
# holder runs gh pr view and gh pr edit, each given RECEIPT_GH_SECONDS, and may record a failure (its lock waited for
# THREAD_LOG_WAIT_SECONDS); the last 30 s cover its own start and work, which take well under a second. So a waiter
# gives up only when a holder took longer than gh is ever given, and that is recorded as the repo's failure. The
# receipt runs detached after a push, so nobody waits on it.
RECEIPT_LOCK_WAIT_SECONDS = 2 * RECEIPT_GH_SECONDS + THREAD_LOG_WAIT_SECONDS + 30.0
# The next three are a git hook's own deadlines, inside the 5 seconds Claude Code gives a hook
# (playbook/security-review.md).
# A merge hook's reading of the checks on GitHub (mergegate): one call to GitHub, and the backstop for every merge in
# one command together, a second short of the hook's 5 so a refusal is said before the command runs unheld.
HOOK_GH_SECONDS = 4
# A push hook's questions to the remote (pushgate: git ls-remote), every one of a command's together, inside the
# merges' 4 seconds so a command that both pushes and merges still ends in time. Also a Stop's reads of the PRs it
# would send the agent to merge or fix (fix_ask.as_now), all together, so its own work still fits in the hook's 5.
HOOK_ASK_SECONDS = 3
# A session's start asking git about every selected folder's remote (chat_place), all together: two seconds leaves
# the hook's other reads their time, and a folder git hasn't answered for by then holds no merge by name.
HOOK_REMOTE_SECONDS = 2
# How long a run's start waits for another start's hold on runs_opened.json's lock (runs._mark_opened) before it is
# refused with the error said, and so a save of a run's approval, its record or a copied skill's line
# (runs_trust.save_trust, runs_config.set_tracking, playbooks.add_plan): a hold reads the small file and writes it back, a few milliseconds, so a second is
# git's own wait for its packed-refs lock and far past any queue of presses.
RUNS_OPENED_WAIT_SECONDS = 1.0
# How long a change to one of the small files the hooks and the app share waits for another's hold on its lock before
# it raises, with nothing written: opened-chats.json (openedchats._changing: the app's issue_token, a prompt hook's
# claim, a Save chat's ask moving on), a session's closes waiting in parking/ (parks.close_mark, flush_parks) and
# commit-marks.jsonl, when a rebase's copies are stamped (rewrites.stamp_copies). A hold reads the small file and writes it
# back, a few milliseconds, so a second is git's own wait for its packed-refs lock and leaves a hook most of the 5
# seconds its agent gives it.
HOOK_FILE_WAIT_SECONDS = 1.0
# How long a settings save (srv_store.hold_settings) waits for another copy of Shabash to finish its own before it's
# refused, with nothing saved and the person told. A hold reads the file and writes it back, a few milliseconds; one that
# changes the folders selected also reads the history, a quarter of a second for 18 MB of it. A
# second is well past both, and as long as a press may look like nothing happened.
SETTINGS_LOCK_WAIT_SECONDS = 1.0
# The most bytes a chat's log of what it was told (fixcheck.change) grows to before it's cut to one line of the marks
# it holds (base.trim_log): each hook reads it whole, and a line holds all the chat's marks of one kind, a few KB at most.
MARKS_LOG_BYTES_MAX = 64 * 1024
# The most bytes a chat's file of the shell steps and edits its hooks reported (hook_steps.py, for an agent whose own record
# says no step's result: Cursor) grows to before it's cut to its newest half: the commit checks read it whole at each
# commit, and a check counts only since the last edit, so the newest steps are the ones that decide. A step is a command
# of a few hundred bytes, so this holds thousands of a chat's steps.
HOOK_STEPS_BYTES_MAX = 1_000_000
# The most of a branch's own commits (those its default branch doesn't have) the prompt hook reads when it asks whether
# the branch is another thread's work before linking it to the chat's task: a task's branch has a handful, and the
# answer comes from the newest, so this only bounds the hook's time on a branch with an unrelated history.
BRANCH_COMMITS_READ_MAX = 200
# how alike a step's words must be to count as the same step reworded (keptsteps.score_alike): the share of the shorter
# wording's word stems the other has, in percent. Lower keeps more steps as reworded: a false "dropped" holds finished
# work open
STEP_ALIKE_PERCENT_MIN = 50

# ---------- Fixes that remove the cause (plugin/hooks/fixcheck.py, the design_checks switch) ----------

# How much of a prompt is read for a report of something broken: people say it up front, and a pasted log further down
# would match "error" in work that isn't a fix.
FIX_PROMPT_READ_CHARS = 600

# ---------- a thread's checks ----------
# how much of a check's words (and of a failed one's problem) is said outside its list: in what Claude is told
# (thread_cmd.build_note, checks_note) and a row's reason (settle). The check itself is read whole, however
# long (checklist_text.TEST_LINE), and Claude reads the rest on its line
CHECK_SAID_MAX = 300
# what listread.read_file keeps of a thread's Proof line (a row shows it) and Hand-off line (the Stop hook only checks
# there is one: stop_sends.left_open): each read whole, however long, then cut to these, so a long line is still
# read
PROOF_SHOWN_MAX, HANDOFF_SHOWN_MAX = 300, 500
# ---------- Retro (weekmake.py) ----------
# How many features Retro's Include lists before the rest fold under one line (web/app/retro.js RETRO_TOP): the
# ones you'd say out loud; in features
RETRO_FEATURES_SHOWN_AT_MOST = 5
# A retro covers everything since the last one; the first, made with none before it, looks back this many days.
RETRO_FIRST_DAYS = 14
# The most retros made in a day, per person and per team; a deleted one still counts. The database
# holds teams and Shabash's AI to the same number (058_retros_by_id.sql, private.retros_a_day).
RETROS_A_DAY_AT_MOST = 2
# The team's retro names at most this many changes (the team_week template says the same number to Claude).
WEEK_TEAM_CHANGES_AT_MOST = 12
# The most merged changes each of those links to: Claude's answer may cite any number, and the card is kept whole in one
# database row of at most 60,000 bytes (034_retros.sql).
WEEK_LINKS_AT_MOST = 3
# The most commits straight to a repo's default branch the team's retro lists, newest first (the same as when it read
# them from the local checkout's log). A listed PR's own commit never counts; past this many others, the card says so.
RETRO_TEAM_COMMITS_AT_MOST = 200
# The most pages of 100 commits the team's retro reads from GitHub per repo while looking for those: a busy week of
# merge-commit PRs lists every PR branch's commits too, which the walk passes over. When these run out first, nobody
# knows what's below them, so the card says some of the repo's changes may be missing.
RETRO_TEAM_COMMIT_PAGES_AT_MOST = 10
# The most PRs merged into a repo's default branch the team's retro reads from GitHub (gh pr list --limit, which pages
# 100 at a time): this repo merged 393 in 14 days, and the prompt holds about 550 lines. One more is asked for: past
# it, the card says not all of the repo's changes are in the recap.
RETRO_TEAM_PRS_AT_MOST = 500
# The most repos a line at the top of the team's card names, such as those only partly in it; the rest are counted ("and
# 27 more"), so the card stays small enough to save however many repos the team has.
RETRO_REPOS_NAMED_AT_MOST = 3
# The most calls a paged GitHub list is followed for in one read (ghcalls.read_all_pages: pages of 100, every list
# still going in one call): a PR's commits (GitHub lists at most 250, so three read them all) and a chat branch's merged
# PRs a side; a list that runs past it is read on next time.
GITHUB_LIST_CALLS_AT_MOST = 3
# The biggest changes the team's card lists before Copy full list, as for your own retro (week.js weekFocus).
WEEK_CARD_CHANGES_AT_MOST = 5

# ---------- the line typed into Claude Code (srv_chat_typing.job_line) ----------
# A job too long for the box goes in a file; the typed line leads with its first sentence when it's at most this long,
# so it fits a narrow window, else it says only where the file is.
JOB_LINE_LEAD_MAX = 240

# ---------- a shared chat's part (build._session) ----------
# each part keeps the first line of each of its prompts, which Continue's brief reads (brief.only_part); the drawer
# doesn't list a thread's chats, since a thread has one chat
PART_LINES_MAX = 40  # prompts kept per part; a longer part says how many more
PART_LINE_CHARS = 160  # of each prompt's first line

# ---------- a thread's short name (checklist_text.short_of) ----------
# Rows, the Map's pills and the status line show a name of a few words; the full sentence stays in the drawer. Claude
# writes one with the task (a `short:` line) of at most this many words; without one, they show the full name.
SHORT_NAME_WORDS = 5
# docs a person adds for Claude to cite (citeddocs.py): the longest name a doc or one of its sections takes
DOC_NAME_MAX = 60
TEAM_DOCS_MAX = (
    20  # docs folders a team's repo can offer its people (.shabash/rules.json's "docs"); the rest aren't offered
)
# the most a short name Claude wrote keeps, so a sentence written there still fits a pill
SHORT_NAME_CHARS = 40
# The status line names the thread's next step in at most this many characters, so the line stays one line under the
# prompt (row_link.move).
STATUS_STEP_CHARS = 40

# ---------- an update's release notes (changelog.py, tools/release_notes.py) ----------
# What's new shows each update as a few one-line bullets a pilot can try, not everything that merged: past this many,
# the release-notes skill keeps the ones a pilot would notice most and leaves the rest out.
RELEASE_NOTES_MAX = 5
RELEASE_NOTE_CHARS = 120  # one line each: what changed, then how to try it

# ---------- Close all sessions for the night (nightclose.py) ----------
# A chat Close all is closing waits for its turn to end, its message's reply to end, then closes. Past this it's left
# open and the record says so: a chat that's still going after two hours is doing something you'd want to see.
NIGHT_GIVE_UP_SECONDS = 2 * 3600

# ---------- Closing a finished chat's window (srv_close._end_claude) ----------
# Limits beside the exits each close waits for (waits.wait_for_exit), heard as each process ends: Claude after its
# SIGTERM, then what it started (and, in Terminal and Ghostty, the shells after their SIGHUP). Past the first the window
# stays ("claude-still-running"); past the second, with more than shells left, it stays too ("other-things-running").
CLOSE_CLAUDE_ENDS_SECONDS = 4.0
CLOSE_SHELLS_LEFT_SECONDS = 3.0


# a busy Claude is asked again at the time Anthropic states (retry.wait_until), but only while the waits come to no more
# than this, and at most this many times: past either, the step says Claude is busy and runs again at the next press
# or refresh. The fixed waits it replaced (5, 20 and 60 s) were three and came to 85 s
RELAY_STATED_WAIT_MOST_SECONDS, RELAY_STATED_TRIES_AT_MOST = 90, 3

# A chat's agent stops suggesting its issue once the person turns down too many (links are suggested, then confirmed
# by you): after at least this many suggestions across their chats, past this share turned down (Not this, or
# a Change after linking one). Exact keys and Link issue still work.
ISSUE_SUGGESTIONS_MIN = 8
ISSUE_TURNED_DOWN_AT_MOST = 0.25  # a share of them

# ---------- A key given as a plain word in an MCP entry (toolkit._named) ----------
# `npx <key>` has a package's shape, so a word is shown only when no run of its letters and digits this long mixes
# lowercase, capitals and digits (two of the three): npm names are lowercase only, and real keys' bodies (sk-, ghp_,
# xoxb-, AKIA, glpat-, hex and base64 tokens) are runs of 20 or more that mix them.
KEY_RUN_MIN_CHARS = 16

# ---------- Other agent (srv_setup.save_other_agent) ----------
# the longest name the person can give their own agent: it stands where "Claude Code" does, on a row and in a menu
OTHER_NAME_CHARS = 30
