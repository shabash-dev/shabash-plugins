"""The companies a person names: groups of their work in All threads, such as Sprint, Reported bugs or New product
(D55, Robin, 12 Oct: "we call them companies in shabash ... shabash still needs to work the same underneath with our
semantic sorting"). docs/WHERE-WORK-LIVES.md, 12 Oct.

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

import os, re

from base import listed

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Callable, Iterable, Mapping, Optional

    from records import Company, CompanyKept, CompanyProposal, CompanyRule, Config, Places, Row

    Titled = Optional[Callable[[str], str]]  # a folder's name for a company made from it (names.folder_name)

PREFIX = "co/"  # a named company's key, so it never clashes with a repo's company (a folder's name)


def named(cfg: Mapping[str, object] | None) -> list[Company]:
    """The person's companies, in their order: [{"key", "name", "about", "repos"}]. A company with no name, or a
    second with the same name, is left out; repos are real paths."""
    out: list[Company] = []
    seen: set[str] = set()
    raw = (cfg or {}).get("companies")
    for c in raw if isinstance(raw, list) else []:
        name = str((c or {}).get("name") or "").strip()[:60] if isinstance(c, dict) else ""
        key = PREFIX + "-".join(re.findall(r"[a-z0-9]+", name.lower()))
        if not name or key == PREFIX or key in seen:
            continue
        seen.add(key)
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
    """A company's ticket rule, as kept: {"cycle": "current"} for the sprint or cycle running now, or {"label": name};
    {} for anything else."""
    if not isinstance(x, dict):
        return {}
    if x.get("cycle") == "current":
        return {"cycle": "current"}
    label = x.get("label")
    if isinstance(label, str) and label.strip():
        return {"label": label.strip()[:60]}
    return {}


def takes(rule: CompanyRule, ticket: Mapping[str, object] | None) -> bool:
    """Whether a row's ticket (data.json's linear.issues entry) falls under a company's rule."""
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
    """The key of the company a row is shown under: the one Claude picked for its thread (by name, any case), else the
    first whose ticket rule takes the row's ticket (the running sprint, a label), else the first whose repos hold the
    row's repo (roots: its company's folders), else None (its repo's company)."""
    if not cos:
        return None
    if picked:
        p = picked.strip().lower()
        hit = next((c for c in cos if c["name"].lower() == p), None)
        if hit:
            return str(hit["key"])
    hit = next((c for c in cos if takes(c.get("rule") or {}, ticket)), None)
    if hit:
        return str(hit["key"])
    real = {os.path.realpath(r) for r in roots}
    return next((str(c["key"]) for c in cos if real & set(c["repos"])), None)


def folders(places: Places | None, title: Titled = None) -> list[Company]:
    """The folders of repos the person works from: each a company by default, when they've named none (Robin, 12 Oct:
    people start Claude at the root of a folder of repos and Claude picks the repo, so the folder is one employer's
    work). Only where most chats in its repos started at the folder itself or in a planning repo inside it: someone who
    keeps unrelated products in one folder and starts Claude inside each repo keeps a company per repo.
    [{"key", "name", "about", "repos", "folder"}]. title(folder) names it (the folder's own heading or name)."""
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
                    "key": PREFIX + "folder-" + "-".join(re.findall(r"[a-z0-9]+", f["path"].lower()))[-60:],
                    "name": name,
                    "about": "",
                    "repos": [*(f.get("repos") or []), *(s["path"] for s in plans)],
                    "folder": f["path"],
                }
            )
    return out


def effective(cfg: Mapping[str, object] | None, places: Places | None = None, title: Titled = None) -> list[Company]:
    """The companies All threads groups by: the ones the person named first, then the folders of repos they work from
    (folders), so a row none of theirs takes still lands in its folder (keeping Sprint used to drop the folder company,
    and the rest fell back to a company per repo: fact check of Anthony's plan, 12 Oct). None of either: a company per
    repo, as before."""
    return named(cfg) + folders(places, title)


def assign(
    items: list[Row],
    projects: Iterable[Mapping[str, object]],
    cfg: Mapping[str, object] | None,
    places: Places | None = None,
    title: Titled = None,
    issues: Mapping[str, object] | None = None,
) -> None:
    """Each row's "co": the company it's shown under (effective), when one takes it. issues: data.json's tickets by
    key, for the companies made from the board."""
    cos = effective(cfg, places, title)
    if not cos:
        return
    roots = {p.get("key"): [r for r in listed(p.get("paths")) if isinstance(r, str)] for p in projects}
    for it in items:
        tk, ck = it.get("ticket"), it.get("checklist")
        found = (issues or {}).get((tk.get("key") if tk else None) or "")
        ticket = found if isinstance(found, dict) else None
        k = shown_in(cos, ck.get("company") if ck else None, roots.get(it.get("company")) or [], ticket)
        if k:
            it["co"] = k


def listing(
    cfg: Mapping[str, object] | None,
    projects: Iterable[Mapping[str, object]],
    places: Places | None = None,
    title: Titled = None,
) -> list[Company]:
    """The companies for the page (effective): each with the repo companies whose rows can show under it (its repos'),
    in the person's order. [] when there are none."""
    cos = effective(cfg, places, title)
    by_root = {
        os.path.realpath(x): k
        for p in projects
        if isinstance(k := p.get("key"), str)
        for x in listed(p.get("paths"))
        if isinstance(x, str)
    }
    for c in cos:
        c["members"] = [by_root[r] for r in c["repos"] if r in by_root]
    return cos


def upsert(cfg: Config, name: str, about: str, repos: Iterable[str], rule: object = None) -> None:
    """The person's company of this name (any case) made or changed in cfg (shabash.config.json, parsed), in place:
    its line and its repos (real paths). A new one goes last, so the person's order holds."""
    name = str(name or "").strip()[:60]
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
    for k, c in enumerate(cos):
        if isinstance(c, dict) and str(c.get("name") or "").strip().lower() == name.lower():
            cos[k] = rec
            break
    else:
        cos.append(rec)
    cfg["companies"] = cos


def proposals(issues: Mapping[str, object] | None, cfg: Mapping[str, object] | None) -> list[CompanyProposal]:
    """Companies Shabash proposes from the person's ticket board (Robin, 12 Oct: "Shabash proposes, you edit in place"):
    the sprint or cycle running now, when some of their open tickets are in it, and each label on at least
    LABEL_MIN of their open tickets, most used first, at most LABELS. A rule already among their companies, or one
    they dropped, isn't proposed again. [{name, about, rule, count, came}]: came says where it was read."""
    mine = [
        i
        for i in (issues or {}).values()
        if isinstance(i, dict) and i.get("mine") and i.get("type") in ("unstarted", "started")
    ]
    have = {json_key(c.get("rule")) for c in named(cfg) if c.get("rule")}
    dropped = {json_key(r) for r in listed((cfg or {}).get("companies_dropped"))}  # not a list: none dropped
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
        for name in listed(i.get("labels")):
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
    """A rule as one comparable string: {"label": "Bug"} and {"label": "bug"} are the same rule."""
    r = rule_of(rule)
    return f"cycle:{r['cycle']}" if r.get("cycle") else f"label:{r.get('label', '').lower()}" if r else ""


def note(cfg: Mapping[str, object] | None) -> str:
    """For a new task's note: the person's companies, each with what goes in it, for Claude to pick one; "" with none."""
    cos = named(cfg)
    if not cos:
        return ""
    return "; ".join(f"{c['name']}" + (f" ({c['about']})" if c["about"] else "") for c in cos)
