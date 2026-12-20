"""Read the docs a person added for their agent, from Shabash's own copy of them.

It's what the hooks read of them (citeddocs.py), and only that: the store's list of docs, where each doc's
JSON and section files are, and its sections' ids and contents.

The hooks read only the copy, so a doc edited, moved or deleted since stays in use; whether its files changed is for
its row, by each one's size and last-changed time looked up by name, never by opening it. citeddocs builds on these;
the hooks carry a copy, so nothing here writes, or imports what the hooks don't carry.
"""

from __future__ import annotations

import hashlib, json, os, re

import flags, own, reads, standards

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Callable, Dict, List, Optional, TypedDict

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from records_job import SectionRead

    Stat = Callable[[str], "tuple[int, float] | None"]  # a file's (size, last-changed time) by name, None when gone

    class DocSection(TypedDict):
        """One section of a doc the person added, as the agent wrote it down.

        It's in the doc's JSON, with citeddocs.FIELDS.
        """

        name: str
        title: str
        about: str
        text: str

    class DocFile(TypedDict):
        about: str  # one line on what the file covers
        sections: List[DocSection]

    class DocJson(TypedDict):
        """One added doc's files and their sections, once its format was checked.

        It's the doc's JSON, passed by citeddocs.check_doc_json: its files by full path.
        """

        files: Dict[str, DocFile]

    class _AddedFields(TypedDict):
        id: str

    class AddedDoc(_AddedFields, total=False):
        """One doc the person added for a repo, as Shabash's list of them keeps it.

        The list is the store (STORE). Each field but its id is read where it's used.
        """

        name: str
        folder: str  # the folder of docs, or the one file, as picked
        repo: str
        steps: List[str]
        checked: str  # the hash of the JSON last found ready; "" before
        seen: Dict[str, List[float]]  # each file's (size, last-changed time) as copied (citeddocs.stamp_file_times)
        asked: float  # when the chat that copies it was last opened (citeddocs.add_doc)
        wrote: float  # the last-changed time of the JSON last found ready

    class CitedDoc(TypedDict):
        """One ready doc that a task's agent is shown, with its table of contents.

        list_cited_docs makes it.
        """

        id: str
        name: Optional[str]
        repo: Optional[str]
        dir: str  # where its section files are
        contents: List[Dict[str, str]]  # contents(): each section's id, title and about line


# in the data folder: [{"id", "name", "folder", "repo", "steps", "checked", "seen", "asked", "wrote"}], one per doc added for a repo. repo:
# the project key the doc is used for (each doc is tagged with one repo), whose rows alone are
# shown its contents, its superscripts drawn in that repo's color. checked: the hash of the JSON last found ready, so a
# JSON Claude writes again (after a change) is checked, stamped and its sections written again
STORE = "cited-docs.json"


def make_file_stem(path: str) -> str:
    """Turn a file's name into the part of its sections' ids that names the file.

    It's the name without its extension, lower case, each space as a dash ("Coding Style.md" is coding-style).

    A name an id still can't hold ("(Draft) notes.md", one in Japanese) keeps the words it can and ends in a short
    hash of the whole name, so any file can be added and two names stay two ids.
    """
    name = os.path.splitext(os.path.basename(path))[0].lower()
    plain = re.sub(r"\s+", "-", name)
    if re.fullmatch(r"[a-z0-9][a-z0-9._-]*", plain):
        return plain
    import unicodedata  # lazy: start-up

    whole = unicodedata.normalize("NFC", name)  # macOS may spell an accent as two characters: one name, one hash
    words = re.sub(r"[^a-z0-9._-]+", "-", whole).strip("._-") or "doc"
    return f"{words}-{hashlib.sha256(whole.encode('utf-8', 'surrogateescape')).hexdigest()[:8]}"


def section_id(path: str, name: str) -> str:
    """Return a section's id within its doc: its file's short name, a slash and the section's name.

    The file's part is make_file_stem's. Plans cite it after its doc's id (list_contents), since two docs of a
    repo may each have a README.
    """
    return f"{make_file_stem(path)}/{name}"


def in_doc(cited_id: str) -> str:
    """Return the part of a cited section's id that's within its doc, without the doc's own id.

    It's the section_id in an id as plans cite it (list_contents): what follows its doc's id, which has no
    slash.
    """
    return cited_id.partition("/")[2]


def section_file(d: str, sid: str) -> str:
    """Return the path of the file that holds a section's words.

    d is its doc's section_dir, sid its section_id.
    """
    return os.path.join(d, sid + ".md")


def is_doc(v: object) -> TypeGuard[DocJson]:
    """Whether a value has the shape of a checked doc, with every section's fields as text.

    It's what a JSON that passed citeddocs.check_doc_json has.
    """
    files = v.get("files") if isinstance(v, dict) else None
    return isinstance(files, dict) and all(
        isinstance(f, dict)
        and isinstance(f.get("about"), str)
        and isinstance(f.get("sections"), list)
        and all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in SECTION) for x in f["sections"])
        for f in files.values()
    )


SECTION = ("name", "title", "about", "text")  # what each section holds


def list_contents(data: DocJson, doc_id: str) -> list[dict[str, str]]:
    """List a doc's sections as the table of contents a plan is shown.

    It gives each section's id, its title and its about line, in the files' order.

    The id starts with its doc's own, so no other doc's section has it, and is the path of its words under _docs/.
    """
    return [
        {"id": f"{doc_id}/{section_id(path, s['name'])}", "title": s["title"], "about": s["about"]}
        for path, f in data["files"].items()
        for s in f["sections"]
    ]


def doc_stat(path: str) -> tuple[int, float] | None:
    """Return a doc file's size and last-changed time, or None when it's moved or deleted.

    It's looked up by name and never opened (read reason cited-docs).
    """

    try:
        st = reads.read_stat(path, "cited-docs")
    except OSError:
        return None
    return st.st_size, st.st_mtime


def list_changed_files(data: DocJson, seen: dict[str, list[float]], at: Stat) -> list[str]:
    """List a doc's files that changed or went away since Shabash copied them.

    Their size or last-changed time differs from seen (citeddocs.stamp_file_times), or they're gone: the copy is
    older than they are.
    """
    out = []
    for path in data["files"]:
        got = at(path)
        if got is None or seen.get(path) != [float(got[0]), float(got[1])]:
            out.append(path)
    return out


def load_own_json(path: str) -> object:
    """Read one of Shabash's own JSON files, or return None when it isn't there or isn't JSON yet.

    It's the store, or a doc's JSON in the checklists folder.
    """
    try:
        with own.open_text(path, encoding="utf-8") as fh:
            got: object = json.load(fh)
            return got
    except (OSError, ValueError, RecursionError):
        return None  # not written yet, written halfway, or nested past reading: shown as not ready, never used


def json_path(root: str, doc_id: str) -> str:
    """Return the path where the agent writes down a doc's sections.

    The doc's JSON goes in the checklists folder (root)'s _docs/, which Claude may already write.
    """
    return os.path.join(root, "_docs", doc_id + ".json")


def read_json(root: str, doc_id: str) -> tuple[str, object] | None:
    """Read what the agent wrote down of a doc, with a hash of it, or None when it isn't finished.

    It's the doc's JSON, read once so its hash and contents are of the same bytes, whatever Claude writes
    meanwhile: (the bytes' sha256, what they parse to). None when it isn't written yet, or is written halfway.
    """
    try:
        with own.open_bytes(json_path(root, doc_id)) as fh:
            raw = fh.read()
        return hashlib.sha256(raw).hexdigest(), json.loads(raw)
    except (OSError, ValueError):
        return None


def section_dir(root: str, doc_id: str) -> str:
    """Return the folder where each section of a ready doc is its own file.

    For Claude to read only the ones it picks.
    """
    return os.path.join(root, "_docs", doc_id)


def kept_path(root: str, doc_id: str) -> str:
    """Return the path of the last good version of a doc's sections that Shabash kept.

    It's the JSON last found ready, kept beside its section files (citeddocs.read_doc_state).

    No file's sections are in a folder of this name: a stem never starts with _.
    """
    return os.path.join(section_dir(root, doc_id), "_copy.json")


def _is_added(v: object) -> TypeGuard[AddedDoc]:
    """Whether a value is a doc in Shabash's list of added docs: an object with an id that's text.

    Its other fields are read where they're used.
    """
    return isinstance(v, dict) and isinstance(v.get("id"), str)


def read_added_docs(data: str) -> list[AddedDoc]:
    """List the docs the person added, or none when there are none.

    They come as the store keeps them.
    """
    got = load_own_json(os.path.join(data, STORE))
    return [d for d in got if _is_added(d)] if isinstance(got, list) else []


def read_ready_doc(root: str, doc: AddedDoc) -> DocJson | None:
    """Return a doc's sections as last found ready, or None before they first were.

    citeddocs.read_doc_state finds them ready, and they're given whatever became of the original since.

    While the agent writes a new one, and until the Docs tab finds that ready, it's the one kept (kept_path), which
    the section files are from. Writes nothing.
    """
    read = read_json(root, doc["id"])
    if read is not None and read[0] == doc.get("checked"):
        got = read[1]  # the bytes checked
    else:
        got = load_own_json(kept_path(root, doc["id"]))
    return got if is_doc(got) else None


def list_cited_docs(root: str, data: str, step: str | None, mine: Callable[[str], bool]) -> list[CitedDoc]:
    """List the ready docs a task's agent is shown at a step of the work.

    They're those whose repo (its project key) mine says is the thread's, with step ticked (any step, for None):
    [{"id", "name", "repo", "dir", "contents"}], dir where their section files are.
    """
    out: list[CitedDoc] = []
    for doc in read_added_docs(data):
        if not mine(str(doc.get("repo") or "")) or (step and step not in (doc.get("steps") or [])):
            continue
        got = read_ready_doc(root, doc)
        if got is not None:
            out.append(
                {
                    "id": doc["id"],
                    "name": doc.get("name"),
                    "repo": doc.get("repo"),
                    "dir": section_dir(root, doc["id"]),
                    "contents": list_contents(got, doc["id"]),
                }
            )
    return out


DOCS_READ = "Docs read:"  # a thread plan's line naming the sections it read, by id, under its `Standards read:` line


def docs_named(text: str) -> list[str] | None:
    """List the docs a plan says it read, or None when it doesn't say.

    It's what the plan's DOCS_READ line names, each word once, in order: every one is checked as a section id,
    so a misspelt or reworded one is caught, never dropped. [] for `none`; None with no line.
    """
    for line in str(text or "").splitlines():
        if line.strip().startswith(DOCS_READ):
            words = [w for w in re.split(r"[\s,`]+", line.strip()[len(DOCS_READ) :]) if w]
            return [] if words == ["none"] else list(dict.fromkeys(words))
    return None


def for_list(lst: str, step: str | None) -> list[CitedDoc]:
    """List the ready docs for the task whose checklist is at a given path, at a step of the work.

    They're ticked for step (list_cited_docs) and its repo's, matched by the project key
    listindex.make_list_path files a list under, both by real path (a tick's list is its real path,
    listindex.find_listed_path).
    """
    import listindex  # lazy: start-up

    here = os.path.dirname(os.path.realpath(lst))
    return list_cited_docs(
        listindex.ROOT, listindex.DATA, step, lambda repo: os.path.realpath(listindex.find_company_folder(repo)) == here
    )


def sections_read(lst: str, step: str | None) -> list[SectionRead]:
    """List the doc sections a task's plan read that are still in its repo's ready docs.

    They're plan_read's, in the plan's order, from the docs ticked for step: [{"id", "title", "doc" (its doc's
    id), "name" (its doc's), "repo", "file"}].

    What the drawer cites (None: whichever steps the doc is ticked for now, since the plan read it) and the work is
    checked against at a step: a tick (build), /test (test) and the PR's review (pr). A plan saved before ids had
    their doc's cites only in_doc's part, which can't say whose section it read: it's every doc's that has one, of
    those ready and ticked for step.
    """

    docs = for_list(lst, step)
    by: dict[str, list[SectionRead]] = {}
    for d in docs:
        for x in d["contents"]:
            sid = in_doc(x["id"])
            read: SectionRead = {
                "id": x["id"],
                "title": x["title"],
                "doc": d["id"],
                "name": d["name"],
                "repo": d["repo"],
                "file": section_file(d["dir"], sid),
            }
            for k in (x["id"], sid):  # two slashes and one: never the same key
                by.setdefault(k, []).append(read)
    found = [x for k in (plan_read(lst) if docs else []) for x in by.get(k, [])]
    return list({x["id"]: x for x in found}.values())  # once each, for a plan that cites one both ways


def plan_read(lst: str) -> list[str]:
    """List the ids of the doc sections a task's plan says it read.

    A recorded thread's saved plan's, by id (listread.from_record's `docs_read`), never from the plan file Shabash
    writes from it, which has no DOCS_READ line; any other's, a moved thread's old plan among them, from its plan's
    DOCS_READ line (docs_named). With design checks off, none: the plan is hidden (threaddocs.doc_files).
    """
    import listread, threaddocs  # lazy: start-up

    c = listread.read_file(lst)
    if c and "docs_read" in c:
        return list(c["docs_read"]) if flags.person_on("design_checks") else []
    return docs_named(dict(threaddocs.doc_files(lst)).get(threaddocs.plan_path(lst)) or "") or []


def read_for(lst: str, step: str) -> list[tuple[str, str]]:
    """List the id and file of each doc section a task's plan read, for a note to name.

    They're sections_read's, as (id, file) pairs.
    """
    return [(x["id"], x["file"]) for x in sections_read(lst, step)]


def name_sections(read: list[tuple[str, str]]) -> str:
    """Those sections as a note names them: each id and its file, as Claude is shown paths."""

    return ", ".join(f"`{k}` (`{standards.shorten_shown_path(f)}`)" for k, f in read)
