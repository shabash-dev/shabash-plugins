"""What a PR's database migrations are, from the records of the ones Claude applied: applied, changed since, or not
seen applied, matched by the file's blob at the PR's head, never by its name or by time; and whether a migration's
number is already taken on the PR's base branch.

The hook after a tool runs writes the records (plugin/hooks/migration_apply.py) to ~/.shabash/migrations-applied.jsonl:
the repo, its branch and commit, the apply command's own words, when, the chat, and each migration file's blob as the
work copy had it. Shabash never reads the database (rule 2), so "applied" means an apply command ran with this exact
file, never that the database has it. The hooks and the PR receipt carry a copy (the hook's record, notes_left's taken number, the receipt's Migrations)."""

from __future__ import annotations

import os, re

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import gates, kinds, own

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from records_carried import MigrationRun

FILE = "migrations-applied.jsonl"  # where the hook writes them (migration_apply.record)
KIND = "database migrations"  # the gate a migration file is (gates.GATE_DIRS)
STATES = kinds.MIGRATION_STATES  # a PR's migration, one of these
# a migration's number: the leading digits of its first part under the migrations folder, then _ or -
NUMBER = re.compile(r"^(\d+)[_-]")


def load_apply_records(home: str) -> list[dict[str, object]]:
    """Every record the hook wrote, oldest first. A line cut short or not a record is skipped: the others still count."""
    import base

    path = os.path.join(home, FILE)
    if not own.exists(path):
        return []
    with own.open_text(path) as fh:
        return [d for d in base.json_records(fh) if isinstance(d.get("blobs"), dict) and isinstance(d.get("root"), str)]


def find_migration_state(path: str, blob: str | None, mine: Sequence[Mapping[str, object]]) -> MigrationRun:
    """A PR's migration file at blob, against this repo's records (mine): {"state", and for applied or changed the
    record's "at", "commit", "cmd"}. applied: a record has this exact blob for this path (the latest such, so the
    line says the last time it ran); changed: records name the path, none with this blob (the latest one named);
    unseen: none names it, or the file at the PR's head isn't here to compare."""
    if not blob:
        return {"state": "unseen"}  # its file at the PR's head isn't here to compare (a head not fetched)
    import base

    same = [
        r for r in mine if base.ensure_object(r.get("blobs")).get(path) == blob
    ]  # load kept only records with blobs
    named = [r for r in mine if path in base.ensure_object(r.get("blobs"))]
    got = same or named
    if not got:
        return {"state": "unseen"}
    # not a shortcut: every one of got ran with this file (or named it); the line says the last time, by its own time
    r = max(got, key=lambda r: str(r.get("at") or ""))
    return {
        "state": "applied" if same else "changed",
        "at": base.maybe_text(r.get("at")),
        "commit": base.maybe_text(r.get("commit")),
        "cmd": base.maybe_text(r.get("cmd")),
    }


def find_migration_number(path: str) -> tuple[str, str] | None:
    """(the folder the migration's number is counted in, its number), or None for a file with no number: the
    first part under its migrations folder (supabase/migrations/053_x.sql: 053; prisma/migrations/2024…_init/
    migration.sql: 2024…)."""
    parts = path.split("/")
    for i, p in enumerate(parts[:-1]):
        if p in {d for d, what in gates.GATE_DIRS if what == KIND}:
            m = NUMBER.match(parts[i + 1])
            return ("/".join(parts[: i + 1]), m.group(1)) if m else None
    return None


def find_taken_number(path: str, base: list[str]) -> str | None:
    """The file on the base branch (base: its paths under the same folder) that already has path's number, or None. Only
    where every entry in that folder is numbered: a folder of revision ids (alembic's hex) isn't counted by number."""
    n = find_migration_number(path)
    if not n:
        return None
    first = path[len(n[0]) + 1 :].split("/")[0]
    tops = {b[len(n[0]) + 1 :].split("/")[0] for b in base if b.startswith(n[0] + "/")}
    if not tops or not all(NUMBER.match(t) for t in tops):
        return None
    same = sorted(t for t in tops if t != first and t.split("_")[0].split("-")[0] == n[1])
    return f"{n[0]}/{same[0]}" if same else None


def next_free(path: str, names: list[str]) -> str | None:
    """The number one past the highest in path's migrations folder among names (its folder's entries on both
    branches), written as wide as path's own (053 -> 059), or None for a file with no number."""
    n = find_migration_number(path)
    if not n:
        return None
    tops = {x[len(n[0]) + 1 :].split("/")[0] for x in names if x.startswith(n[0] + "/")}
    got = [int(m.group(1)) for m in map(NUMBER.match, tops) if m]
    return str(max([int(n[1]), *got]) + 1).zfill(len(n[1]))


# the receipt's bounds in a PR description (receipt.START and END), and its hidden line inside them: each migration
# applied at the PR's head, as path@blob (receipt.markdown writes it)
RECEIPT = ("<!-- shabash:receipt -->", "<!-- /shabash:receipt -->")
MARK = re.compile(r"<!-- shabash:applied=(\S*) -->")


def nothing_to_run(body: str | None, paths: list[str], blob_at: Callable[[str], str | None]) -> bool:
    """Whether every one of a merged PR's migration files (paths) is one its receipt's hidden line names as applied at
    the same blob the file has at the merge commit (blob_at), so a teammate has nothing to run. Only the line inside the
    description's last receipt counts. A push after the
    receipt changes the blob, and a merge commit git can't read here gives None: both leave it to run."""
    text = body or ""
    start, end = text.rfind(RECEIPT[0]), text.rfind(RECEIPT[1])
    m = MARK.search(text, start, end) if 0 <= start < end else None  # only the receipt's own, never typed text
    named = dict(x.rsplit("@", 1) for x in (m.group(1).split(",") if m else []) if "@" in x)
    return bool(paths) and all(named.get(p) and named[p] == blob_at(p) for p in paths)
