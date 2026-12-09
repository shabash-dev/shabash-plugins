"""Where a human decides: the parts of a change a person should sign off on. Shared by the dashboard (work.py marks
PRs that touch them), the job brief (loop.sensitive), the PR receipt and the hooks (a migration's check after an edit,
the PR size budget). Standalone: no imports from the engine but levers.py, which the hooks carry beside it, so a hook
can run it from ~/.shabash/hooks.

A team tunes them in the repo's .shabash/rules.json:
  {"protected_paths": {"services/ledger/*": "the ledger"},   more gates
   "ignore_paths": ["docs/**", "apps/web/app/(marketing)/*"], never a gate
   "ignore_gates": ["payments"],                              drop a kind of gate (a payments squad's own code)
   "default_gates": false}                                   only the team's own gates (and the rule files themselves)
ignore_paths never silences migrations, schema, .env or production settings; only ignore_gates can, by name.
"""

from __future__ import annotations

import fnmatch, json, os, re

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import levers

if TYPE_CHECKING:
    from typing import Callable, Iterable, Mapping
    from typing_extensions import TypeGuard  # typing's own from 3.10
    from records import Gate, GhPR, TeamRules

# folder names in a change's paths, plus the team's own (.shabash/rules.json protected_paths)
GATE_DIRS = [
    ("migrations", "database migrations"),
    ("alembic", "database migrations"),
    ("drizzle", "database migrations"),
    ("terraform", "infrastructure"),
    ("infra", "infrastructure"),
    ("k8s", "Kubernetes config"),
    ("helm", "deploy config"),
    ("auth", "auth"),
    ("billing", "billing"),
    ("payments", "payments"),
    ("stripe", "payments"),
]
# files by name, wherever they are
GATE_FILES = {
    "schema.prisma": "the database schema",
    "schema.rb": "the database schema",
    "structure.sql": "the database schema",
    "middleware.ts": "request middleware",
    "middleware.js": "request middleware",
    "vercel.json": "deploy config",
    "netlify.toml": "deploy config",
    "fly.toml": "deploy config",
    "render.yaml": "deploy config",
    "Dockerfile": "deploy config",
    "Procfile": "deploy config",
    "app.yaml": "deploy config",
    ".npmrc": "package registry config",
    ".yarnrc.yml": "package registry config",
    "CODEOWNERS": "team rules",
}
FILES_LC = {k.lower(): v for k, v in GATE_FILES.items()}
# what's never worth a sign-off: tests, stories, styles, docs, snapshots
SKIP_DIRS = {"test", "tests", "__tests__", "spec", "fixtures", "e2e", "__snapshots__", "stories", "docs", "doc"}
SKIP_ENDS = (
    ".test.ts",
    ".test.tsx",
    ".test.js",
    ".test.jsx",
    ".spec.ts",
    ".spec.tsx",
    ".spec.js",
    ".stories.tsx",
    ".stories.ts",
    ".stories.jsx",
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".md",
    ".mdx",
    ".snap",
    ".png",
    ".svg",
    ".jpg",
)
ENV_OK = (".example", ".sample", ".template", ".test", ".defaults")
# ignore_paths never silences these: only ignore_gates can, by name
KEEP = {"database migrations", "the database schema", "environment files", "production settings"}
# worst first, so a PR that touches several leads with the one that matters
ORDER = [
    "database migrations",
    "the database schema",
    "environment files",
    "production settings",
    "infrastructure",
    "deploy config",
    "CI config",
    "auth",
    "payments",
    "billing",
    "request middleware",
    "Kubernetes config",
    "package registry config",
    "team rules",
]


def _strs(v: object) -> list[str]:
    """A list of strings from what a person may have written: a list, one string, or something else (ignored)."""
    if isinstance(v, str):
        return [v] if v.strip() else []
    return [x for x in v if isinstance(x, str) and x.strip()] if isinstance(v, (list, tuple)) else []


def _kept(d: object) -> TypeGuard[TeamRules]:
    """rules.json's object, its keys kept as written: clean sets the ones it normalizes."""
    return isinstance(d, dict)


def clean(raw: object) -> TeamRules:
    """rules.json as the code expects it, whatever shape it was written in. A wrong type never turns a gate off:
    protected_paths as a list protects each path; ignore_paths as one string is that one pattern."""
    got: dict[str, object] = dict(raw) if isinstance(raw, dict) else {}
    cfg: TeamRules = got if _kept(got) else {}  # got is always a dict: the else is for the type checker
    pp = got.get("protected_paths")
    cfg["protected_paths"] = (
        {str(k): str(v or "protected paths") for k, v in pp.items()}
        if isinstance(pp, dict)
        else {x: "protected paths" for x in _strs(pp)}
    )
    cfg["ignore_paths"], cfg["ignore_gates"] = _strs(got.get("ignore_paths")), _strs(got.get("ignore_gates"))
    work = got.get("work")
    if "work" in got and not isinstance(work, dict):  # "work": 300 meant the size budget
        cfg["work"] = {"pr_lines": work} if isinstance(work, (int, float, str)) else {}
    return cfg


def receipts_said(root: str | None) -> bool | None:
    """What this repo's .shabash/rules.json says of Shabash's PR receipts ("work": {"receipts": …}), for everyone
    working in it: False, a repo that writes its own PR descriptions takes none (Robin, 3 Nov); True, a team's repo
    takes them from each person whether or not they turned receipts on for themselves (Robin, 26 Nov); None, it says
    nothing, something that is neither, or can't be read: what it says isn't known then, so it decides nothing."""
    work = repo_rules(root).get("work")
    said = work.get("receipts") if isinstance(work, dict) else None
    return said if isinstance(said, bool) else None


def receipts_on(root: str | None) -> bool:
    """Whether this repo takes Shabash's PR receipts at all: every repo but one that says no (receipts_said)."""
    return receipts_said(root) is not False


def receipts_written(root: str | None, person: bool) -> bool:
    """Whether a PR from this repo gets its receipt: what the repo says for everyone in it (receipts_said), else the
    person's own choice on Workflow (person: flags.person_on("pr_receipts")). The one rule for the hook and for
    receipt.py --pr. GitHub's yes in Setup, the folder ticked and the repo's own checks are asked apart, by each."""
    said = receipts_said(root)
    return person if said is None else said


def _builtin_gates(f: str, dirs: list[str], base: str) -> list[str]:
    """The kinds of gate Shabash knows that one file meets (f, its folders lowercased, its name lowercased); none for
    a test, story, style or doc."""
    if any(x in SKIP_DIRS for x in dirs) or base.endswith(SKIP_ENDS):
        return []
    hits = [what for name, what in GATE_DIRS if name in dirs]
    if "migrate" in dirs and (dirs.index("migrate") > 0 and dirs[dirs.index("migrate") - 1] == "db"):
        hits.append("database migrations")  # Rails' db/migrate
    if base in FILES_LC:
        hits.append(FILES_LC[base])
    if (
        re.fullmatch(r"(prod|production)(uction)?(_settings)?\.py", base)
        and "settings" in dirs
        or base in ("settings_prod.py", "production.py")
        and "settings" in dirs
    ):
        hits.append("production settings")
    if base.startswith(".env") and not base.endswith(ENV_OK):
        hits.append("environment files")  # .env, .env.local, .envrc
    if f.lower().startswith((".github/workflows/", ".circleci/", ".buildkite/")) or base in (
        ".gitlab-ci.yml",
        "jenkinsfile",
        "bitbucket-pipelines.yml",
    ):
        hits.append("CI config")
    return hits


def gates_in(paths: Iterable[str], cfg: object = None) -> list[Gate]:
    """[{what, paths, and team: True for a kind the team's protected_paths named}] for the parts of a change a human
    should sign off on. Tests, stories, styles and docs don't count.
    cfg is the team's rules.json: protected_paths add gates, ignore_paths remove them, default_gates: false keeps only
    the team's own."""
    rules = clean(cfg)
    found: dict[str, list[str]]
    found, builtin = {}, rules.get("default_gates") is not False
    ignore = rules["ignore_paths"]
    # a whole kind of gate a team doesn't want (a payments squad: "payments"); migrations, secrets and the rules
    # themselves stay unless named here
    off = {x.lower() for x in rules["ignore_gates"]}
    for f in paths:
        f = f.replace("\\", "/")
        while f.startswith("./"):
            f = f[2:]
        ignored = any(fnmatch.fnmatch(f, pat) for pat in ignore)
        parts = f.split("/")
        # Next.js route groups name a folder "(auth)": it's still auth
        dirs = [x.strip("()").lower() for x in parts[:-1]]
        base = parts[-1].lower()  # macOS names are case-insensitive: SCHEMA.PRISMA is schema.prisma
        hits = _builtin_gates(f, dirs, base) if builtin else []
        for what in hits:
            if what.lower() in off:
                continue
            if ignored and what not in KEEP:
                continue
            found.setdefault(what, []).append(f)
        # the rules themselves, Shabash's and Claude Code's: always a person's call
        # (a squad's standard too: dropping a required check is the team's call)
        if f.lower() in (
            ".shabash/checks.json",
            ".shabash/rules.md",
            ".shabash/rules.json",
        ) or f.lower().startswith((".claude/settings", ".shabash/standards/")):
            found.setdefault("team rules", []).append(f)
    # the team's rules.json exists but can't be read: its own gates can't be checked, so every change waits for a person
    # until it's fixed, rather than those gates being silently off
    # the kinds rules.json decides, said as set in it, never Shabash's default: the hold while it can't be read (its
    # fix is in that file), and the kinds its protected_paths name
    team: set[str] = set()
    unread = unread_kind(rules)
    if unread and paths:
        found.setdefault(unread, []).extend(paths)
        team.add(unread)
    for pat, what in rules["protected_paths"].items():
        hit = [f for f in paths if fnmatch.fnmatch(f, pat)]
        if hit:
            found.setdefault(str(what), []).extend(hit)
            team.add(str(what))

    rank: Callable[[str], int] = lambda k: ORDER.index(k) if k in ORDER else len(ORDER)

    return [_gate(k, v, k in team) for k, v in sorted(found.items(), key=lambda kv: rank(kv[0]))]


def unread_kind(rules: Mapping[str, object]) -> str:
    """The kind every change is while the team's file can't be read, with its fix, or ""."""
    return (
        f"changes while {RULES_FILE} can't be read ({UNREAD_FIX[_unread(rules)]})" if rules.get("_unreadable") else ""
    )


def _unread(rules: Mapping[str, object]) -> str:
    """Why a team's file that can't be read can't be, one of UNREAD_FIX: damaged, whatever else a hand-written one says."""
    why = str(rules.get("_unreadable"))
    return why if why in UNREAD_FIX else "damaged"


def _gate(what: str, paths: list[str], team: bool) -> Gate:
    """One kind of gate a change meets, with up to five of its files, and whether the team's rules named it."""
    out: Gate = {"what": what, "paths": sorted(set(paths))[:5]}
    if team:
        out["team"] = True
    return out


def pr_paths(pr: GhPR) -> list[str]:
    """The files a PR changes, as gh's answer lists them (its "files"), "" for an entry with no path."""
    return [f.get("path", "") for f in pr.get("files") or []]


def paths_of(paths: Iterable[str], cfg: object, what: str) -> list[str]:
    """Of paths, every one that's a gate of this kind, each read on its own (gates_in names at most five of a kind)."""
    return [p for p in paths if p and any(g["what"] == what for g in gates_in([p], cfg))]


# Why a PR into the default branch waits for a person (docs/SETTINGS.md §4.6, "One phrase per reason"): the words the hold,
# the row and the ◆ Shabash line all say, kept here once
WAITS = {
    "review": "Waiting on a person: GitHub requires a review",
    "changes": "Changes requested",
    "unread": "GitHub didn't say whether a review is needed",
    "damaged": "{}'s .shabash/rules.json doesn't parse",
    "shut": "{}'s .shabash/rules.json can't be opened",
    "held": "{}'s .shabash/rules.json can't be read while Claude Code history is off",
    "rules": "Waiting on a person: changes the team's rules",
    "touches": "Waiting on a person: touches {}",
    "files": "Waiting on a person: GitHub listed {} of its {} files",
    "approval": "Waiting on a person: a teammate's approval on GitHub",
    "reviews": "GitHub's reviews couldn't be read",
}
# who gets each wait past, as Claude is told it: GitHub's own review ends with a review there; a path wait
# stays after an approval, so the person merges it on GitHub; a file that can't be read is fixed (gates_in's words)
PAST = {
    "review": "it goes on once a review on GitHub passes",
    "changes": "it goes on once the changes asked for on GitHub are made and the review passes",
    "unread": "run `gh pr view` and fix what it says, then try again",
    "damaged": "fix .shabash/rules.json (often a stray comma), then try again",
    "shut": "fix .shabash/rules.json (check its permissions, and that it's a file and not a folder), then try again",
    "held": "the person turns on Claude Code history in Settings → Access, then try again",
    "rules": "the person merges it on GitHub",
    "touches": "the person merges it on GitHub",
    "files": "the person merges it on GitHub",
    "approval": "it goes on once a teammate approves its latest commit on GitHub, with no changes asked for",
    "reviews": "try again, and if it says the same, run `gh pr view` and fix what it says",
}
TEAM_MARK = "{} (marked in {}'s team file)"
WORKFLOWS = ".github/workflows/"  # a CI workflow file, by the name GitHub lists for it
# what to do about one that can't be read (flags.repo_json's why), as the Sign-off line says it
UNREAD_FIX = {
    "held": "turn on Claude Code history in Settings → Access",
    "shut": "check its permissions, and that it's a file and not a folder",
    "damaged": "fix it, often a stray comma",
}
RULES_FILE = ".shabash/rules.json"  # read from the working copy (repo_rules), so a PR that changes it waits
DECISIONS = {"REVIEW_REQUIRED": "review", "CHANGES_REQUESTED": "changes"}  # GitHub's reviewDecision that asks a person
# where GitHub's own decision isn't one of those, a team's PR into the default branch still needs an approval
# (approved): Robin, 24 Nov, "for anyone on a team, they need to have pr reviews so the agent cannot merge the feature
# branch into main by itself until the review is done"
# a PR's reviews, every page, one per line as JSON with only what approved reads (the REST list carries each review's
# commit; gh's latestReviews leave it empty, seen on a real PR on 24 Nov)
REVIEWS_JQ = ".[] | {user: {login: .user.login, type: .user.type}, state, commit_id} | tojson"
PR_URL = re.compile(r"^https://github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)$")


def reviews_argv(url: str) -> list[str] | None:
    """gh's arguments that read the reviews of the PR at url (its own repo, never the folder's), or None for a url
    that isn't a GitHub PR's."""
    m = PR_URL.match(url)
    return ["api", "--paginate", f"repos/{m[1]}/{m[2]}/pulls/{m[3]}/reviews", "--jq", REVIEWS_JQ] if m else None


# the people (never a bot) GitHub gave write access to a repo, one login a line: who can approve its PRs, and who makes
# it a team's (gitstate.access_people; Robin, 24 Nov: a tool that commits is never a teammate)
WRITE_ACCESS_JQ = (
    '.[] | select(.type == "User" and (.permissions.push or .permissions.maintain or .permissions.admin)) | .login'
)


def access_argv(repo: str) -> list[str]:
    """gh's arguments that list the people with write access to repo (owner/name), one login a line (WRITE_ACCESS_JQ)."""
    return ["api", "--paginate", f"repos/{repo}/collaborators", "--jq", WRITE_ACCESS_JQ]


def approvers_argv(url: str) -> list[str] | None:
    """access_argv for the repo of the PR at url: who can approve it. None for a url that isn't a GitHub PR's."""
    m = PR_URL.match(url)
    return access_argv(f"{m[1]}/{m[2]}") if m else None


def others_with_access(logins: Iterable[str], me: str) -> list[str]:
    """The logins (gh's answer to access_argv, a line each, or as kept) other than me, sorted, each once."""
    return sorted({x.strip() for x in logins if x.strip() and x.strip().lower() != me.lower()})


def others_can_approve(out: str, author: str) -> bool:
    """Whether gh's answer to approvers_argv names anyone but the PR's author: GitHub never lets an author approve
    their own PR, so where no one else can, a teammate's approval can never come (24 Nov: a one-person repo read as a
    team's waited for one)."""
    return bool(others_with_access(out.splitlines(), author))


def reviews_of(out: str) -> list[object] | None:
    """The reviews in gh's answer to reviews_argv, or None where a line isn't JSON."""
    try:
        return [json.loads(x) for x in out.splitlines() if x.strip()]
    except ValueError:
        return None


def approved(reviews: object, author: str, head: str) -> bool:
    """Whether GitHub's reviews of a PR (the REST list, oldest first) hold a teammate's approval of its head commit: a
    person's (never a bot's, never the PR's author's) latest review that decides (approves, asks for changes or was
    dismissed) is an approval of head, and no person's latest such review asks for changes. A head not known is never
    approved."""
    if not head or not isinstance(reviews, list):
        return False
    latest: dict[str, dict[str, object]] = {}
    for r in reviews:
        user = r.get("user") if isinstance(r, dict) else None
        # a comment decides nothing; nor does a draft (PENDING), which GitHub lists only to its own writer
        if not isinstance(user, dict) or user.get("type") != "User" or r.get("state") in ("COMMENTED", "PENDING"):
            continue
        login = str(user.get("login") or "")
        if login and login.lower() != author.lower():
            latest[login] = r
    states = [r.get("state") for r in latest.values()]
    return "CHANGES_REQUESTED" not in states and any(
        r.get("state") == "APPROVED" and r.get("commit_id") == head for r in latest.values()
    )


def person_waits(
    decision: str, paths: Iterable[str], rules: object, repo: str, changed: int | None = None
) -> list[tuple[str, str]]:
    """[(its key in WAITS and PAST, its phrase)] for each reason a PR into the default branch waits for a person, none
    when it needs none: GitHub's reviewDecision asks for one (decision, "" for none), the team's rules.json can't
    be read or the PR changes it, a changed path is in the team's needs-a-person list (the folder gates, GATE_DIRS, and
    its protected_paths, as gates_in reads them) or is a CI workflow file, or GitHub listed fewer paths than the PR
    changes (changed: its changedFiles), so a path may be missed. repo: the folder's name."""
    out = [(DECISIONS[decision], WAITS[DECISIONS[decision]])] if decision in DECISIONS else []
    cfg = clean(rules)
    if isinstance(rules, dict) and rules.get("_unreadable"):
        key = _unread(rules)
        out.append((key, WAITS[key].format(repo)))
    paths = [p for p in paths if p]
    if any(p.lower() == RULES_FILE for p in paths):
        out.append(("rules", WAITS["rules"]))
    folders = dict(GATE_DIRS)
    touched: list[str] = []
    for p in paths:
        dirs = [x.strip("()").lower() for x in p.split("/")[:-1]]
        for g in gates_in([p], cfg):
            pat = next((k for k, v in cfg["protected_paths"].items() if v == g["what"] and fnmatch.fnmatch(p, k)), None)
            name = next((d + "/" for d in dirs if folders.get(d) == g["what"]), None)
            if pat is not None and g.get("team"):
                mark = TEAM_MARK.format(pat.rsplit("/", 1)[0] + "/" if "/" in pat else pat, repo)
            elif name or g["what"] == "database migrations" and "migrate" in dirs:
                mark = name or "db/migrate/"
            else:
                continue
            if mark not in touched:
                touched.append(mark)
    if any(p.startswith(WORKFLOWS) for p in paths):
        touched.append(WORKFLOWS)
    if touched:
        out.append(("touches", WAITS["touches"].format(", ".join(touched))))
    if changed is not None and changed > len(paths):
        out.append(("files", WAITS["files"].format(len(paths), changed)))
    return out


def budget(rules: object) -> int:
    """The team's PR size budget in changed lines (rules.json "work": {"pr_lines": 400}), levers.PR_LINES when unset,
    never below levers.PR_LINES_FLOOR."""
    lines = (clean(rules).get("work") or {}).get("pr_lines") or levers.PR_LINES
    if isinstance(lines, (int, float, str)):
        try:
            return max(levers.PR_LINES_FLOOR, int(lines))
        except ValueError:
            return levers.PR_LINES  # text that isn't a whole number ("300.5", "abc"): the default
    return levers.PR_LINES  # a budget that isn't a number: the default


def broken(rules: TeamRules) -> str:
    """What the page says while the team's file can't be read (flags.mend), or ""."""
    import flags

    return str(flags.mend("read this repo's rules", _unread(rules), RULES_FILE)) if rules.get("_unreadable") else ""


def budget_said(rules: TeamRules) -> tuple[str, str]:
    """The size budget gives as a note names it, and a sentence for after it: "" unless the team's file can't be read.
    Their number isn't known then, so the default stands and isn't called theirs."""
    import flags

    n = budget(rules)
    if not rules.get("_unreadable"):
        return f"the team's {n}", ""
    return str(n), (
        f" {n} is Shabash's own size: the team's, which may be smaller, can't be read "
        f"{flags.until(_unread(rules), RULES_FILE)}."
    )


def budget_held(rules: TeamRules) -> str:
    """The size budget gives as the line on what's held names it (hold_words): whose it is when the team's file can't be
    read. Said the same in the cloud (cloud_hook.mjs budgetHeld); what to do about the file comes with the size itself
    (budget_said)."""
    return f"{budget(rules)}" + (" (Shabash's own size: the team's can't be read)" if rules.get("_unreadable") else "")


def skipped(path: str) -> bool:
    """Whether a changed file is left out of a PR's size: lockfiles, snapshots, minified and generated files."""
    return bool(re.search(r"(lock|\.lock|\.snap|\.min\.js|/generated/)", path))


def diff_lines(root: str, against: str = "origin/HEAD", head: str | None = None, fallback: bool = True) -> int | None:
    """Changed lines on this branch against the default branch, lockfiles and snapshots left out: the working tree
    against the merge base of HEAD and origin/HEAD, or None when there is no merge base (no origin/HEAD, no commits
    yet, unrelated histories, not a repo). against: the branch it goes into, when not the default (a thread's PR into
    its chat's branch); head: a commit or branch to count instead of the working tree (what a PR carries); fallback:
    False to answer None at once when the one diff fails (no such branch), without the merge-base pair.

    One `git diff --merge-base` (git 2.30+) does what `git merge-base` then `git diff <base>` did, in one process
    instead of two (the prompt hook's budget is 3, ENGINEERING.md section 5). When it fails, the old pair runs, so
    every failure case answers as before: no merge base is still None, and a criss-cross history (several merge
    bases, which `--merge-base` refuses) still diffs against the one `git merge-base` picks. Each git run is recorded
    (reads.run: git in root, never its arguments)."""
    import subprocess
    import flags  # the git Setup saved (copied beside this module in the hooks and the receipt's scripts)
    import reads

    try:
        tip = [head] if head else []
        argv = [flags.program("git"), "-C", root, "diff", "--numstat", "--merge-base", against, *tip]
        r = reads.run_captured(argv, "git", timeout=8)
        if r.returncode == 0:
            out = r.stdout
        elif not fallback:
            return None  # lines_into tries the next base: one git process, never the pair below
        else:
            argv = [flags.program("git"), "-C", root, "merge-base", head or "HEAD", against]
            base = reads.run_captured(argv, "git", timeout=3).stdout.strip()
            if not base:
                return None
            argv = [flags.program("git"), "-C", root, "diff", "--numstat", base, *tip]
            out = reads.run_captured(argv, "git", timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):  # no git, or too slow: size unknown
        return None
    n = 0
    for line in out.splitlines():
        a, d, f = (line.split("\t") + ["", "", ""])[:3]
        if a.isdigit() and d.isdigit() and not skipped(f):
            n += int(a) + int(d)
    return n


def lines_into(root: str, base: str, head: str | None = None) -> int | None:
    """Changed lines against the branch a PR goes into (diff_lines against base): as GitHub has it (origin/<base>),
    else as this Mac has it, before it's pushed. head: the commits a PR carries, else the working tree."""
    # the branch on GitHub first, answered in one process when it isn't pushed yet (the prompt hook's budget of 3)
    n = diff_lines(root, "origin/" + base, head, fallback=False)
    return n if n is not None else diff_lines(root, base, head)


def inflated(root: str, base: str, head: str | None, default: str, local: bool = True) -> int | None:
    """How many commits of GitHub's default branch (origin/<default>) the PR's commits (head, else HEAD) carry and the
    branch it goes into lacks, as GitHub has that branch (origin/<base>), else, with local, as this Mac has it: the
    default branch's own changes, counted as this PR's (13 Nov: a 6-line change read as 1,464 lines against a chat's
    branch 11 commits behind main, with main merged into the thread). 0 when none; None when git can't tell. Two git
    reads for each branch tried: the default's commits the base lacks, less those the head lacks too."""
    import flags  # the git Setup saved (copied beside this module in the hooks and the receipt's scripts)

    def count(*refs: str) -> int | None:
        r = flags.ask_git(root, "rev-list", "--count", *refs, why="git", timeout=3)  # None: no git, or too slow
        return int(r.stdout.strip()) if r is not None and r.returncode == 0 and r.stdout.strip().isdigit() else None

    for b in ("origin/" + base, *([base] if local else [])):
        lacks = count(f"origin/{default}", f"^{b}")
        if lacks is None:
            continue
        both = count(f"origin/{default}", f"^{b}", f"^{head or 'HEAD'}") if lacks else 0
        return None if both is None else lacks - both
    return None


def inflated_words(base: str, default: str, n: int, lines: int) -> str:
    """The size notes' words for a PR carrying n of the default branch's commits its base lacks (inflated): bring the
    base up first, then the count is the work's alone."""
    return (
        f"its {lines:,} changed lines against `{base}` include {n:,} commit{'s' if n != 1 else ''} of `{default}` that "
        f"`{base}` doesn't have yet: merge `origin/{default}` into `{base}` and push it (merge rather than "
        "rebase, so nothing is force-pushed), then the count is this work's alone."
    )


def repo_rules(root: str | None) -> TeamRules:
    """The team's .shabash/rules.json in this repo, or {} when there is none. One that's there but can't be read is
    {"_unreadable": why} (flags.repo_json): never treated as no rules, which would turn the team's gates off."""
    import flags

    if not root:
        return {}
    got, unread = flags.repo_json(os.path.join(root, RULES_FILE), "team")
    if unread:
        return {"_unreadable": unread}
    return {} if got is None else clean(got)
