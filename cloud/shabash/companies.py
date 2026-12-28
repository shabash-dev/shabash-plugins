"""The companies a person names: groups that say where their work is shown.

Each is a group of their work in All threads, such as Sprint, Reported bugs or New product.

D55: they're called companies, and the sorting underneath works the same. docs/WHERE-WORK-LIVES.md.

Kept in shabash.config.json → companies, a list in the person's order:

    [{"name": "New product", "about": "The new app nobody uses yet: move fast.", "repos": ["/Users/a/work/newapp"]},
     {"name": "Sprint", "about": "Tickets in the current sprint."}]

Underneath nothing moves: every row stays in its repo's company (its project), where Continue, Done, git, PRs and the
to-do lists find it. A named company only says where a row is shown: under the company Claude picked for its thread
(the list's `Company:` line), else under the company that has the row's repo, else under its repo's company as before.
Someone who names none sees exactly what they saw before. Standard library and base.py only: the prompt hook carries
a copy of each (mac/build.sh), so the note offers the companies these same rules keep.
"""

from __future__ import annotations

import os, unicodedata

import base
from base import ensure_list

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Callable, Iterable, Mapping, Optional

    from records_files import Company, CompanyKept, CompanyProposal, CompanyRule
    from records_settings import Config
    from records_setup import Places
    from records_row import Row

    Titled = Optional[Callable[[str], str]]  # a folder's name for a company made from it (names.folder_name)

PREFIX = "co/"  # a named company's key, so it never clashes with a repo's company (a folder's name)


def clean_name(name: object) -> str:
    """Return a company's name as it's kept and shown: at most 60 characters, no space at either end.

    An accented letter is made one character before the cut, so a name cuts at the same letter however it was typed.
    """
    return unicodedata.normalize("NFC", str(name or "").strip())[:60].strip()


def match_name(name: object) -> str:
    """Return what a company's name is matched by, the same in any case and however its accents are typed.

    Every place that asks whether two names are one company compares these; "" is no name.
    """
    return _fold(clean_name(name))


def _fold(name: str) -> str:
    """Return a whole name in lower case, each accented letter as one character."""
    return unicodedata.normalize("NFC", name.strip().lower())


def read_named_companies(cfg: Mapping[str, object] | None) -> list[Company]:
    """List the companies the person named, in their order.

    Each is {"key", "name", "about", "repos"}, with its "rule" when it has one.

    A company with no name, or a second with the same name (match_name), is left out; repos are real paths. The key is
    the name's (base.make_name_key), with its hash when an earlier company of another name has it already ("C" and
    "C++").

    Settings can hold one company twice, its name typed another way or cut at a space: upsert_company once compared
    only the letters as typed. Which was saved last isn't recorded, so the first shows until the next save, which
    leaves one.
    """
    out: list[Company] = []
    seen: set[str] = set()  # the names, by match_name
    keys: set[str] = set()
    raw = (cfg or {}).get("companies")
    for c in raw if isinstance(raw, list) else []:
        name = clean_name(c.get("name")) if isinstance(c, dict) else ""
        whole = match_name(name)
        if not name or whole in seen:
            continue
        seen.add(whole)
        key = PREFIX + base.make_name_key(name)
        if key in keys:
            key += "-" + base.hash_name(name)
        keys.add(key)
        repos = c.get("repos") if isinstance(c.get("repos"), list) else []
        co: Company = {
            "key": key,
            "name": name,
            "about": str(c.get("about") or "").strip()[:200],
            "repos": [os.path.realpath(os.path.expanduser(str(r))) for r in repos if r],
        }
        rule = rule_of(c.get("rule"))
        if rule:
            co["rule"] = rule
        out.append(co)
    return out


def rule_of(x: object) -> CompanyRule:
    """Return a company's ticket rule as it's kept, or an empty one when it isn't a rule.

    It's {"cycle": "current"} for the sprint or cycle running now, or {"label": name}; {} for anything
    else.
    """
    if not isinstance(x, dict):
        return {}
    if x.get("cycle") == "current":
        return {"cycle": "current"}
    label = x.get("label")
    if isinstance(label, str) and label.strip():
        return {"label": label.strip()[:60]}
    return {}


def takes_ticket(rule: CompanyRule, ticket: Mapping[str, object] | None) -> bool:
    """Whether a row's ticket falls under a company's rule.

    The ticket is data.json's linear.issues entry.
    """
    if not ticket or not rule:
        return False
    if rule.get("cycle") == "current":
        return bool(ticket.get("cycle_now"))
    want = str(rule.get("label") or "").lower()
    labels = ticket.get("labels")
    return bool(want) and want in {str(x).lower() for x in (labels if isinstance(labels, list) else [])}


def shown_in(
    cos: list[Company], picked: str | None, roots: Iterable[str], ticket: Mapping[str, object] | None = None
) -> str | None:
    """Return the key of the company a row is shown under, or None for its repo's own company.

    It's the one Claude picked for its thread (by its whole name, then as match_name cuts it), else the first whose
    ticket rule takes the row's ticket (the running sprint, a label), else the first whose repos hold the row's repo
    (roots: its company's folders, as real paths).
    """
    if not cos:
        return None
    if picked:
        # a folder's company keeps its whole name, so two can share the 60 characters a named one is cut to
        whole = {_fold(c["name"]): c for c in reversed(cos)}
        hit = whole.get(_fold(picked)) or whole.get(match_name(picked))
        if hit:
            return str(hit["key"])
    hit = next((c for c in cos if takes_ticket(c.get("rule") or {}, ticket)), None)
    if hit:
        return str(hit["key"])
    real = set(roots)
    return next((str(c["key"]) for c in cos if not real.isdisjoint(c["repos"])), None)


def find_folder_companies(places: Places | None, title: Titled = None) -> list[Company]:
    """List the folders of repos the person works from, each as a company.

    Each is a company by default, when they've named none: people start Claude at the root of a folder of
    repos and Claude picks the repo, so the folder is one employer's work.

    Only where most chats in its repos started at the folder itself or in a planning repo inside it: someone who keeps
    unrelated products in one folder and starts Claude inside each repo keeps a company per repo. [{"key", "name",
    "about", "repos", "folder"}]. title(folder) names it (the folder's own heading or name).
    """
    starts = [s for s in (places or {}).get("starts") or [] if isinstance(s, dict) and s.get("path")]
    by_path = {s["path"]: s for s in starts}
    out: list[Company] = []
    for f in starts:
        if f.get("kind") != "repos":
            continue
        inside = f["path"].rstrip(os.sep) + os.sep
        plans = [s for s in starts if s.get("kind") == "planning" and s["path"].startswith(inside)]
        root = int(f.get("sessions") or 0) + sum(int(s.get("sessions") or 0) for s in plans)
        in_repos = sum(
            int(by_path[r].get("sessions") or 0)
            for r in f.get("repos") or []
            if by_path.get(r, {}).get("kind") == "repo"
        )
        if root and root >= in_repos:
            name = (title(f["path"]) if title else "") or os.path.basename(f["path"].rstrip(os.sep))
            out.append(
                {
                    "key": PREFIX + "folder-" + base.make_name_key(f["path"])[-60:],
                    "name": name,
                    "about": "",
                    "repos": [*(f.get("repos") or []), *(s["path"] for s in plans)],
                    "folder": f["path"],
                }
            )
    return out


def list_effective_companies(
    cfg: Mapping[str, object] | None, places: Places | None = None, title: Titled = None
) -> list[Company]:
    """List the companies that rows are grouped by: the ones the person named, then their folders of repos.

    The folders they work from (find_folder_companies) are there so a row none of theirs takes still lands
    in its folder (without the folders, naming Sprint alone would drop every other row back to a company
    per repo).

    None of either: a company per repo, as before.
    """
    return read_named_companies(cfg) + find_folder_companies(places, title)


def assign_companies(
    items: list[Row],
    projects: Iterable[Mapping[str, object]],
    cfg: Mapping[str, object] | None,
    places: Places | None = None,
    title: Titled = None,
    issues: Mapping[str, object] | None = None,
) -> None:
    """Mark each row with the company it's shown under, when one takes it.

    It's the row's "co", from list_effective_companies.

    issues: data.json's tickets by key, for the companies made from the board.
    """
    cos = list_effective_companies(cfg, places, title)
    if not cos:
        return
    used = {it.get("company") for it in items}
    roots = {  # each project's folders resolved once, however many rows it has
        p.get("key"): [os.path.realpath(r) for r in ensure_list(p.get("paths")) if isinstance(r, str)]
        for p in projects
        if p.get("key") in used
    }
    for it in items:
        tk, ck = it.get("ticket"), it.get("checklist")
        found = (issues or {}).get((tk.get("key") if tk else None) or "")
        ticket = found if isinstance(found, dict) else None
        k = shown_in(cos, ck.get("company") if ck else None, roots.get(it.get("company")) or [], ticket)
        if k:
            it["co"] = k


def list_page_companies(
    cfg: Mapping[str, object] | None,
    projects: Iterable[Mapping[str, object]],
    places: Places | None = None,
    title: Titled = None,
) -> list[Company]:
    """List the companies for the page, each with the projects whose rows can show under it.

    They're list_effective_companies' in the person's order, [] when there are none. A company's "members"
    are the repo companies of its repos.
    """
    cos = list_effective_companies(cfg, places, title)
    by_root = {
        os.path.realpath(x): k
        for p in projects
        if isinstance(k := p.get("key"), str)
        for x in ensure_list(p.get("paths"))
        if isinstance(x, str)
    }
    for c in cos:
        c["members"] = [by_root[r] for r in c["repos"] if r in by_root]
    return cos


def upsert_company(cfg: Config, name: str, about: str, repos: Iterable[str], rule: object = None) -> None:
    """Add the person's company of this name to their settings, or change the one that's there.

    The name matches as match_name has it. cfg (shabash.config.json, parsed) is changed in place: the company's
    line and its repos (real paths).

    A new one goes last, so the person's order holds. One that's there takes the new text where it is, and any second
    record of the same name goes (read_named_companies).
    """
    name = clean_name(name)
    if not name:
        return
    raw = cfg.get("companies")
    cos: list[CompanyKept] = raw if isinstance(raw, list) else []
    rec: CompanyKept = {
        "name": name,
        "about": str(about or "").strip()[:200],
        "repos": [os.path.realpath(r) for r in repos],
    }
    kept = rule_of(rule)
    if kept:
        rec["rule"] = kept
    whole = match_name(name)
    same = [k for k, c in enumerate(cos) if isinstance(c, dict) and match_name(c.get("name")) == whole]
    if same:
        cos[same[0]] = rec
        for k in reversed(same[1:]):
            del cos[k]
    else:
        cos.append(rec)
    cfg["companies"] = cos


def propose_companies(issues: Mapping[str, object] | None, cfg: Mapping[str, object] | None) -> list[CompanyProposal]:
    """Propose companies from the person's ticket board: the running sprint and their most used labels.

    Shabash proposes, the person edits in place: the sprint or cycle running now, when some of their open
    tickets are in it, and each label on at least LABEL_MIN of their open tickets, most used first, at
    most LABELS.

    A rule already among their companies, or one they dropped, isn't proposed again. [{name, about, rule, count,
    came}]: came says where it was read.
    """
    mine = [
        i
        for i in (issues or {}).values()
        if isinstance(i, dict) and i.get("mine") and i.get("type") in ("unstarted", "started")
    ]
    have = {json_key(c.get("rule")) for c in read_named_companies(cfg) if c.get("rule")}
    dropped = {json_key(r) for r in ensure_list((cfg or {}).get("companies_dropped"))}  # not a list: none dropped
    out: list[CompanyProposal] = []
    running = [i for i in mine if i.get("cycle_now")]
    if running and json_key({"cycle": "current"}) not in have | dropped:
        where = running[0].get("cycle") or "the current cycle"
        out.append(
            {
                "name": "Sprint",
                "about": f"Tickets in {where}, whatever repo they touch.",
                "rule": {"cycle": "current"},
                "count": len(running),
                "came": f"{SOURCES.get(running[0].get('source') or 'linear', 'Your tickets')}: {where}",
            }
        )
    counts: dict[str, list[dict[str, object]]] = {}
    for i in mine:
        # no ID: labels are kept by name, as a rule is: two boards' labels of one name count as one
        for name in ensure_list(i.get("labels")):
            counts.setdefault(str(name), []).append(i)
    for name, xs in sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))[:LABELS]:
        rule: CompanyRule = {"label": name}
        if len(xs) < LABEL_MIN or json_key(rule) in have | dropped:
            continue
        out.append(
            {
                "name": name[:1].upper() + name[1:],
                "about": f"Tickets labelled {name}.",
                "rule": rule,
                "count": len(xs),
                "came": f"{SOURCES.get(str(xs[0].get('source') or 'linear'), 'Your tickets')}: the {name} label",
            }
        )
    return out


LABEL_MIN = 2  # a label on fewer of the person's open tickets isn't a group of work yet
LABELS = 4  # labels proposed at most, the most used first
SOURCES = {"linear": "Linear", "jira": "Jira", "github": "GitHub Issues"}


def json_key(rule: object) -> str:
    """Return a company's rule as one string, so two rules can be compared.

    {"label": "Bug"} and {"label": "bug"} are the same rule.
    """
    r = rule_of(rule)
    return f"cycle:{r['cycle']}" if r.get("cycle") else f"label:{r.get('label', '').lower()}" if r else ""


def write_companies_note(cfg: Mapping[str, object] | None) -> str:
    """List the person's companies in words, for a new task's note.

    Each comes with what goes in it, for Claude to pick one; "" with none.
    """
    cos = read_named_companies(cfg)
    if not cos:
        return ""
    return "; ".join(f"{c['name']}" + (f" ({c['about']})" if c["about"] else "") for c in cos)
