"""Record the database migrations an agent applied, as it applied them.

So a PR's migrations can be said as applied, changed since, or not seen applied, matched by blob (the
engine reads the file: applied.py).

Git tracks a migration file, not that it ran; the chat is the one place that shows it did. Once an agent's hook says
its shell step succeeded (agents.read_step_result) with an apply command, after_tool.log_applied writes one line to
~/.shabash/migrations-applied.jsonl: the repo, its branch and commit, the command's own words (never its arguments:
they can carry a password, rule 2), when, the chat, and each migration file's git blob in the work copy. Shabash never
reads the database (rule 2), so "applied" means an apply command ran with this exact file, never that the database has
it.
"""

from __future__ import annotations

import os, re

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import applied, gates, programpaths, reads

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

WHY = "chat-tracking"  # git in the ticked folder the chat ran in, as the commit stamps ask it
# the commands that apply a repo's migrations, each as its words: a repo adds its own in .shabash/rules.json
# "migration_apply". Only these words are kept when one runs, never the arguments after them (rule 2)
MIGRATION_APPLY = (
    ("supabase", "db", "push"),
    ("supabase", "migration", "up"),
    ("prisma", "migrate", "deploy"),
    ("prisma", "migrate", "dev"),
    ("alembic", "upgrade"),
    ("rails", "db:migrate"),
    ("rake", "db:migrate"),
    ("drizzle-kit", "migrate"),
    ("knex", "migrate:latest"),
    ("sequelize", "db:migrate"),
    ("flyway", "migrate"),
    ("manage.py", "migrate"),
    ("goose", "up"),
)
# the shell's own punctuation, which ends a command: what follows is the next command, not an argument
PUNCT = ";&|()"
# what may come before an apply command in its own command: a runner, a shell, or a VAR=value (`npx prisma migrate
# deploy`, `bundle exec rails db:migrate`, `sh supabase/deploy.sh`); any other word means the words are an argument
RUNNERS = set("npx bunx pnpm yarn npm exec bundle uv run poetry python python3 sh bash zsh time env sudo".split())
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")


def _own(rules: Mapping[str, object]) -> list[tuple[str, ...]]:
    """List the repo's own commands for applying migrations, each as its words.

    They're rules.json's "migration_apply": a list, or one string.
    """
    v = rules.get("migration_apply")
    return [
        tuple(x.split())
        for x in ([v] if isinstance(v, str) else v if isinstance(v, list) else [])
        if isinstance(x, str) and x.split()
    ]


def _same(word: str, want: str) -> bool:
    """Whether a command's word names the same program as the apply command's word.

    It's the same word, or a path to the same program (./supabase/deploy.sh, /abs/repo/supabase/deploy.sh
    for supabase/deploy.sh; ~/bin/alembic for alembic).
    """
    w = word[2:] if word.startswith("./") else word
    return w == want or w.endswith("/" + want)


def apply_in(cmd: str, cwd: str, rules_of: Callable[[str], Mapping[str, object] | None]) -> tuple[str, str] | None:
    """Return the apply command a shell line runs and the folder it runs in, or None when it runs none.

    The command is its words as MIGRATION_APPLY or the repo's rules write them; the folder is the last `cd`
    before it, else cwd.

    rules_of(folder) is that folder's repo rules, or None where nothing may be read (not ticked, not a repo): no
    command there counts. Only the command's words come back, never the arguments after them. A command the shell
    can't split, or a cd to a variable, runs nothing we can read.
    """
    import shwords

    try:
        words = shwords.split_words(cmd, punct=PUNCT)
    except ValueError:  # an open quote: not a command we can read
        return None
    here: str | None = cwd
    for i, w in enumerate(words):
        if not _runs(words, i):
            continue
        if w == "cd":
            nxt = words[i + 1] if i + 1 < len(words) and not set(words[i + 1]) <= set(PUNCT) else "~"
            here = (
                None
                if here is None or "$" in nxt or "`" in nxt
                else os.path.normpath(os.path.join(here, os.path.expanduser(nxt)))
            )
            continue
        rules = rules_of(here) if here is not None else None
        if rules is None:
            continue
        for want in [*_own(rules), *MIGRATION_APPLY]:
            if _same(w, want[0]) and tuple(words[i + 1 : i + len(want)]) == want[1:]:
                return " ".join(want), here or ""
    return None


def _runs(words: list[str], i: int) -> bool:
    """Whether a word is the program its command runs, not one of its arguments.

    The word is words[i]: only runners and VAR=value may come between it and the command's start (the
    line's, or the shell punctuation before it).
    """
    j = i - 1
    while j >= 0 and not set(words[j]) <= set(PUNCT):
        if words[j] not in RUNNERS and not ASSIGN.match(words[j]):
            return False
        j -= 1
    return True


def _git(git: str, root: str, *a: str, stdin: str | None = None) -> str | None:
    """Return git's output in a repo, or None when it failed or took over 3 seconds.

    The record isn't written then. git is the program, as Setup saved it.
    """
    done = programpaths.ask_git(root, *a, why=WHY, timeout=3, stdin=stdin, git=git)
    return done.stdout if done is not None and done.returncode == 0 else None


def blobs_now(git: str, root: str, rules: Mapping[str, object]) -> dict[str, str] | None:
    """Return each migration file's git blob as it is in the worktree now, or None when git didn't answer.

    They're by path, from git hash-object.

    A file git lists but the work copy no longer has is left out: it can't have been applied as is.
    """
    listed = _git(git, root, "ls-files", "-z")
    if listed is None:
        return None
    paths = [
        p for p in gates.paths_of(listed.split("\0"), rules, applied.KIND) if reads.is_file(os.path.join(root, p), WHY)
    ]
    if not paths:
        return {}
    got = _git(git, root, "hash-object", "--stdin-paths", stdin="\n".join(paths) + "\n")
    shas = (got or "").split()
    return dict(zip(paths, shas)) if got is not None and len(shas) == len(paths) else None


def record(home: str, rec: Mapping[str, object]) -> None:
    """Add one applied migration command to the record of them.

    It's one line in ~/.shabash/migrations-applied.jsonl, written while other chats may write theirs.
    """
    import base

    base.append_lines(os.path.join(home, applied.FILE), [rec])
