"""What the hooks read of the docs a person added (citeddocs.py, Robin, 12 Nov), and only
that: the store's list of docs, where each doc's JSON and section files are, its sections' ids and contents, and
whether its files changed since its JSON was checked, by each file's size and last-changed time looked up by name,
never by opening it. citeddocs builds on these; the hooks carry a copy, so nothing here writes, or imports what the
hooks don't carry."""

from __future__ import annotations

import hashlib, json, os, re

import own

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Callable, Dict, List, Optional, TypedDict

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from records import SectionRead

    Stat = Callable[[str], "tuple[int, float] | None"]  # a file's (size, last-changed time) by name, None when gone

    class DocSection(TypedDict):
        """One section of a doc's JSON, as Claude wrote it (citeddocs.FIELDS)."""

        name: str
        title: str
        about: str
        text: str

    class DocFile(TypedDict):
        about: str  # one line on what the file covers
        sections: List[DocSection]

    class DocJson(TypedDict):
        """A doc's JSON once its format passed (citeddocs.check): its files by full path."""

        files: Dict[str, DocFile]

    class _AddedFields(TypedDict):
        id: str

    class AddedDoc(_AddedFields, total=False):
        """A doc added for a repo, as the store keeps it (STORE): each field but its id read where it's used."""

        name: str
        folder: str
        repo: str
        steps: List[str]
        checked: str  # the hash of the JSON last found ready; "" before
        seen: Dict[str, List[float]]  # each file's (size, last-changed time) when it was checked (citeddocs.stamp)

    class CitedDoc(TypedDict):
        """A ready doc a thread is shown (cited)."""

        id: str
        name: Optional[str]
        repo: Optional[str]
        dir: str  # where its section files are
        contents: List[Dict[str, str]]  # contents(): each section's id, title and about line


# in the data folder: [{"id", "name", "folder", "repo", "steps", "checked", "seen"}], one per doc added for a repo. repo:
# the project key the doc is used for (Robin, 12 Nov: "docs uploaded need to be tagged per repo"), whose rows alone are
# shown its contents, its superscripts drawn in that repo's color. checked: the hash of the JSON last found ready, so a
# JSON Claude writes again (after a change) is checked, stamped and its sections written again
STORE = "cited-docs.json"


def stem(path: str) -> str:
    """A file's name without its extension, lower case: the first half of its sections' ids."""
    return os.path.splitext(os.path.basename(path))[0].lower()


def section_id(path: str, name: str) -> str:
    """A section's id, as plans cite it: its file's stem, a slash and its name."""
    return f"{stem(path)}/{name}"


def is_doc(v: object) -> TypeGuard[DocJson]:
    """Whether v has a doc's shape, every section's fields text: what a JSON that passed citeddocs.check has."""
    files = v.get("files") if isinstance(v, dict) else None
    return isinstance(files, dict) and all(
        isinstance(f, dict)
        and isinstance(f.get("about"), str)
        and isinstance(f.get("sections"), list)
        and all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in SECTION) for x in f["sections"])
        for f in files.values()
    )


SECTION = ("name", "title", "about", "text")  # what each section holds


def contents(data: DocJson) -> list[dict[str, str]]:
    """The table of contents a plan is shown: each section's id, title and about line, in the files' order."""
    return [
        {"id": section_id(path, s["name"]), "title": s["title"], "about": s["about"]}
        for path, f in data["files"].items()
        for s in f["sections"]
    ]


def doc_stat(path: str) -> tuple[int, float] | None:
    """A doc file's size and last-changed time, looked up by name and never opened (read reason cited-docs); None
    when it's moved or deleted, so the doc reads as changed, to format again."""
    import reads

    try:
        st = reads.stat(path, "cited-docs")
    except OSError:
        return None
    return st.st_size, st.st_mtime


def changed(data: DocJson, seen: dict[str, list[float]], at: Stat) -> list[str]:
    """The doc's files whose size or last-changed time differ from seen (stamp), or that are gone: format them again."""
    out = []
    for path in data["files"]:
        got = at(path)
        if got is None or seen.get(path) != [float(got[0]), float(got[1])]:
            out.append(path)
    return out


def load(path: str) -> object:
    """A JSON file of Shabash's own (the store, or a doc's JSON in the checklists folder), or None when it isn't there
    or isn't JSON yet."""
    try:
        with own.open_text(path, encoding="utf-8") as fh:
            got: object = json.load(fh)
            return got
    except (OSError, ValueError):  # not written yet, or written halfway: shown as not ready, never used
        return None


def json_path(root: str, doc_id: str) -> str:
    """Where Claude writes a doc's JSON: the checklists folder (root)'s _docs/, which Claude may already write."""
    return os.path.join(root, "_docs", doc_id + ".json")


def read_json(root: str, doc_id: str) -> tuple[str, object] | None:
    """A doc's JSON as Claude wrote it, read once so its hash and contents are of the same bytes, whatever Claude
    writes meanwhile: (the bytes' sha256, what they parse to); None when it isn't written yet, or is written halfway."""
    try:
        with own.open_bytes(json_path(root, doc_id)) as fh:
            raw = fh.read()
        return hashlib.sha256(raw).hexdigest(), json.loads(raw)
    except (OSError, ValueError):
        return None


def section_dir(root: str, doc_id: str) -> str:
    """Where each of a ready doc's sections is written as its own file, for Claude to read only the ones it picks."""
    return os.path.join(root, "_docs", doc_id)


def _is_added(v: object) -> TypeGuard[AddedDoc]:
    """Whether v is a doc the store keeps: an object with a text id (its other fields are read where they're used)."""
    return isinstance(v, dict) and isinstance(v.get("id"), str)


def added(data: str) -> list[AddedDoc]:
    """The docs added, as the store keeps them; [] for none."""
    got = load(os.path.join(data, STORE))
    return [d for d in got if _is_added(d)] if isinstance(got, list) else []


def ready(root: str, doc: AddedDoc, at: Stat) -> DocJson | None:
    """A doc's JSON when it's ready as citeddocs.state last found it: the same bytes it checked (`checked`, set only
    once the format passed, its section files written from them), and none of its files changed since; None
    otherwise. Writes nothing."""
    read = read_json(root, doc["id"])
    if read is None:
        return None  # not written yet, or written halfway: not ready
    sha, got = read
    if sha != doc.get("checked") or not is_doc(got):
        # written again since the Docs tab checked it: it waits. is_doc only narrows the type: the bytes `checked` names
        # already passed citeddocs.check, so it can't fail here
        return None
    return None if changed(got, doc.get("seen") or {}, at) else got


def cited(
    root: str, data: str, step: str | None, mine: Callable[[str], bool], at: Stat | None = None
) -> list[CitedDoc]:
    """The ready docs a thread is shown at step: those whose repo (its project key) mine says is the thread's, with
    step ticked (any step, for None): [{"id", "name", "repo", "dir", "contents"}], dir where their section files are. at: doc_stat unless given."""
    at = at or doc_stat  # looked up when called, so a test's stand-in for the stat by name reaches here
    out: list[CitedDoc] = []
    for doc in added(data):
        if not mine(str(doc.get("repo") or "")) or (step and step not in (doc.get("steps") or [])):
            continue
        got = ready(root, doc, at)
        if got is not None:
            out.append(
                {
                    "id": doc["id"],
                    "name": doc.get("name"),
                    "repo": doc.get("repo"),
                    "dir": section_dir(root, doc["id"]),
                    "contents": contents(got),
                }
            )
    return out


DOCS_READ = "Docs read:"  # a thread plan's line naming the sections it read, by id, under its `Standards read:` line


def docs_named(text: str) -> list[str] | None:
    """What a plan's DOCS_READ line names, each word once, in order: every one is checked as a section id, so a
    misspelt or reworded one is caught, never dropped; [] for `none`; None with no line."""
    for line in str(text or "").splitlines():
        if line.strip().startswith(DOCS_READ):
            words = [w for w in re.split(r"[\s,`]+", line.strip()[len(DOCS_READ) :]) if w]
            return [] if words == ["none"] else list(dict.fromkeys(words))
    return None


def for_list(lst: str, step: str | None) -> list[CitedDoc]:
    """The ready docs of the thread whose list is at lst, ticked for step (cited): its repo's, matched by the project
    key checklist.path files a list under, both by real path (a tick's list is its real path, checklist.listed)."""
    import checklist

    here = os.path.dirname(os.path.realpath(lst))
    return cited(checklist.ROOT, checklist.DATA, step, lambda repo: os.path.realpath(checklist.folder(repo)) == here)


def sections_read(lst: str, step: str | None) -> list[SectionRead]:
    """The sections the thread's plan read (plan_read) that are in its repo's ready docs ticked for step, in the
    plan's order: [{"id", "title", "doc" (its doc's id), "name" (its doc's), "repo", "file"}]. What the drawer cites
    (None: whichever steps the doc is ticked for now, since the plan read it) and the work is checked against at a step: a tick (build), /test (test) and the PR's review (pr)."""

    docs = for_list(lst, step)
    by = {x["id"]: (d, x) for d in docs for x in d["contents"]}
    return [
        {
            "id": k,
            "title": by[k][1]["title"],
            "doc": by[k][0]["id"],
            "name": by[k][0]["name"],
            "repo": by[k][0]["repo"],
            "file": os.path.join(by[k][0]["dir"], k + ".md"),
        }
        for k in (plan_read(lst) if docs else [])
        if k in by
    ]


def plan_read(lst: str) -> list[str]:
    """The section ids the thread's plan says it read: a recorded thread's saved plan's, by id (checklist.from_record's
    `docs_read`), never from the plan file Shabash writes from it, which has no DOCS_READ line; any other's, a moved
    thread's old plan among them, from its plan's DOCS_READ line (docs_named). With design checks off, none: the plan
    is hidden (checklist.doc_files)."""
    import checklist, flags

    c = checklist.read_file(lst)
    if c and "docs_read" in c:
        return list(c["docs_read"]) if flags.person_on("design_checks") else []
    return docs_named(dict(checklist.doc_files(lst)).get(checklist.plan_path(lst)) or "") or []


def read_for(lst: str, step: str) -> list[tuple[str, str]]:
    """sections_read's (id, file) pairs: what a note names."""
    return [(x["id"], x["file"]) for x in sections_read(lst, step)]


def said(read: list[tuple[str, str]]) -> str:
    """Those sections as a note names them: each id and its file, as Claude is shown paths."""
    import standards

    return ", ".join(f"`{k}` (`{standards.shown(f)}`)" for k, f in read)
