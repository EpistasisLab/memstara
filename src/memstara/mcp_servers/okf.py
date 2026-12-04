#!/usr/bin/env python3
# To trace how this module is used, follow its import in ../okf_expert.py and
# ../control/service.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_novelty.py and
# ../../../tests/test_research_inputs.py.
"""Core's OKF server, plus a reading surface that suits a real literature bundle."""

from __future__ import annotations

import dataclasses  # used to make _Doc a fixed box that only carries values
import json  # every tool returns a JSON string
import math  # the word weight (idf) uses a logarithm
import os  # one variable is read: the branch a run is confined to
import pathlib  # file paths. Used in place of os.path
import random
import re  # used for splitting words and for frontmatter patterns
from typing import Any, Literal

import yaml  # the frontmatter is YAML

# The `fields=` predicate lives in its own module so it can be tested. This file cannot
# be imported on a CI runner — `yaml` above and `motoro` below are both absent there —
# and `frontmatter.py` imports the standard library and nothing else. Placed here, with
# the imports, rather than beside the two `noqa: E402` imports further down: it has no
# ordering requirement, so it should not sit among the ones that do.
from memstara.mcp_servers.frontmatter import matches, merge_locked, parse_field_filter, values_for
from memstara.knowledge_sources.okf.knowledge_provenance import document_provenance
from memstara.knowledge_sources.okf.corpus import okf_source_path

#: The name of the tag PyYAML attaches when it decides "this is a date". Below,
#: only the rules that attach this tag are picked out and removed.
_TIMESTAMP_TAG = "tag:yaml.org,2002:timestamp"


def disable_yaml_timestamps() -> int:
    """Stop `yaml.safe_load` from turning ISO dates into datetimes. Returns the count."""
    removed = 0
    # Taken as a list(...) snapshot first — the original table is modified while
    # the loop runs.
    for first_char, resolvers in list(yaml.SafeLoader.yaml_implicit_resolvers.items()):
        # Keep every rule that is not the timestamp tag.
        kept = [(tag, regexp) for tag, regexp in resolvers if tag != _TIMESTAMP_TAG]
        removed += len(resolvers) - len(kept)  # count how many were dropped
        yaml.SafeLoader.yaml_implicit_resolvers[first_char] = kept
    return removed


# This is a child process, so the parent's debugger cannot reach it. It waits for a
# debugger only when MEMSTARA_DEBUGPY contains "okf" — otherwise it does nothing at
# all. See src/memstara/mcp_servers/debug_hook.py.
#
# The E402 is silenced rather than fixed: this import belongs after
# disable_yaml_timestamps() is defined and before core's server is imported,
# which is the ordering the next comment block describes. Moving it to the top of
# the file would satisfy the linter and break what the ordering is for.
from memstara.mcp_servers.debug_hook import quiet_child, wait_for_debugger  # noqa: E402

quiet_child()  # silences the three startup messages a child prints
wait_for_debugger("okf")

# Before importing core's server: it parses nothing at import time, but ordering this
# way means the resolver is already gone no matter when the first parse happens.
# It amounts to removing the ordering dependency rather than relying on it.
disable_yaml_timestamps()

# Core's own helpers are imported rather than copied. `_bundle_root` reads the same
# environment variable with the same error message, and `_parse_concept_file` uses the
# same frontmatter regex — reimplementing either would let the two drift apart while
# both claim to serve "the bundle".
#
# `mcp` is the server object on which core has already registered its own tools.
# Three more are attached to it below — which is how core's tools and this file's
# tools come out of one server together.
from motoro.mcp_servers.okf import (  # noqa: E402
    OKFError,
    _bundle_root,
    _parse_concept_file,
    mcp,
)


#: Filenames inside a domain folder that are not counted as documents. Such a file
#: is a cover sheet saying what the folder contains, not an evidence document.
_DOMAIN_INDEX = "index.md"

#: Names (without the extension) at the root of a flat bundle that are not counted
#: as documents.
#:
#: These are structure, not evidence. The list follows the convention of bundles
#: Loremaster produces, and adds README, which is common in hand-built bundles.
_ROOT_RESERVED = frozenset({"index", "log", "predictors", "search", "README", "readme"})

#: The curated fields a query is matched against, and what each is worth. These are the
#: fields an author filled in on purpose, so a hit means the bundle says this paper is
#: about that — not that the word appeared once in an abstract. A title match is a
#: stronger statement of aboutness than a journal match, on any bundle.
_FIELD_WEIGHTS = {"title": 3.0, "tags": 2.0, "description": 1.0, "journal": 1.0}

#: What a search returns unasked, and the ceiling it may be raised to. A request above
#: the ceiling is clamped and says so, so breadth can be taken without asking anybody.
#: Clamping silently would leave the caller believing it had seen everything.
_DEFAULT_K = 8
_MAX_K = 20

#: Words, not substrings. A run of letters and digits counts as one word. This is the
#: whole reason `"art"` stops matching `"heart"`.
_TOKEN = re.compile(r"[a-z0-9]+")

#: Common words dropped from a search (the, of, is and so on). Small and closed on
#: purpose. A long stopword list starts deciding what is a concept.
_STOP = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the their "
    "there these this to was were what when which who will with".split()
)

#: A single-hash heading opens a body section. A `##` inside one belongs to it, which is
#: what lets a section carry sub-structure. Every paper in the HIV bundle carries the
#: same five: Bottom line / Predictors reported / Null or non-significant findings /
#: Vocabulary hints / Caveats.
_HEADING = "# "


@dataclasses.dataclass(frozen=True)
class _Doc:
    """One evidence document: where it is, what it says about itself, and its body.

    `frozen=True` means the values cannot be changed once it is built. These are
    held in a cache and handed out many times over, so this is what stops one of
    them being quietly altered somewhere.

    The fields:
      path         where the file actually sits
      domain       the name of the topic folder this document belongs to
      address      the id these tools hand out. "domain/stem" when there are
                   folders, "stem" in a flat bundle
      fields       everything written in the frontmatter (YAML) — title, tags,
                   journal, PMID and the rest
      body         the whole body below the frontmatter
      field_tokens the words, pre-split for search. Splitting on every search
                   would repeat the work once per document, so it is done once
                   at load time
    """

    path: pathlib.Path
    domain: str
    address: str  # "domain/stem" — the id this surface hands out
    fields: dict[str, Any]
    body: str
    field_tokens: dict[str, frozenset[str]]

    @property
    def summary(self) -> dict[str, Any]:
        """The catalogue row. Scanned many at a time, so it carries no body.

        Dozens of these travel at once, so the body is left out deliberately. When
        the body is wanted, okf_read opens it separately.
        """
        f = self.fields
        return {
            "id": self.address,
            "title": _text(f.get("title")),
            "domain": self.domain,
            "tags": _tag_list(f.get("tags")),
            "journal": _text(f.get("journal")),
            "published": _text(f.get("published")),
            "strength": _text(f.get("strength")),
            "n": _text(f.get("n")),
            "pmid": _text(f.get("pmid")),
        }


def _text(value: Any) -> str:
    """A frontmatter value as a string, never a bool and never None.

    Values arrive as whatever YAML made of them. Returning the raw object would put a
    `None` or a `dict` into JSON where callers expect a string, and `str(None)` would
    put the word "None" on screen as if it were data.

    The frontmatter is written by hand, so there is no telling what a value will be
    read as — it may be empty, a list, or a table. Anything absent or of the wrong
    shape therefore comes back as an empty string.
    """
    if value is None:
        return ""  # no value -> blank
    if isinstance(value, (list, dict)):
        return ""  # a list or a table does not belong here -> blank
    return str(value).strip()


def _tag_list(value: Any) -> list[str]:
    """Turn tags into a list.

    Tags are written two ways in the frontmatter — as a YAML list, or as a single
    line like `a, b, c`. Both are accepted and give the same result. Empty pieces
    are dropped.
    """
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value or "").split(",") if p.strip()]


def _tokens(text: str) -> frozenset[str]:
    """Split text into a bag of words for searching.

    Lowercase it, take only the runs of letters and digits, and throw away the
    common words (_STOP) and the single characters. Order and count are discarded
    and only **which words were there** is kept — that is all a search needs, and
    two bags can be compared with a single intersection.
    """
    return frozenset(t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1)


def _sections(body: str) -> list[tuple[str, str]]:
    """`(heading, text)` for each `# ` section, in order. Preamble is not a section.

    The part before the first `#` is not counted as a section — it has no name, so
    there would be no way to point at it with `section=` either.
    """
    out: list[tuple[str, str]] = []
    heading = ""
    buf: list[str] = []  # Lines of the section being gathered.
    for line in body.splitlines():
        if line.startswith(_HEADING):
            if heading:
                # A new heading, so close the section gathered up to this point.
                out.append((heading, "\n".join(buf).strip()))
            heading, buf = line[len(_HEADING) :].strip(), []
        else:
            buf.append(line)
    if heading:
        out.append((heading, "\n".join(buf).strip()))  # close the last section
    return out


def _signature(root: pathlib.Path) -> tuple[tuple[str, int], ...]:
    """A cheap stamp of the bundle's current state — stat only, no reads.

    The bundle is re-read on every tool call otherwise, which on this bundle is a
    megabyte of markdown per call. Caching on the path alone would be wrong: core's
    `create_concept` and `update_concept` are still registered on this same server, so
    a bundle CAN change under us mid-run. Watching the path alone, we would not know
    it had changed and would keep handing out the old content.

    Only the names and the last-modified times are looked at; when the stamp is the
    same as last time, nothing is re-read and the cache is used.
    """
    stamps = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if folder.name.startswith((".", "_")):
            continue  # skip hidden folders and scratch folders beginning with `_`
        for md in sorted(folder.rglob("*.md")):
            # st_mtime_ns is the modification time in nanoseconds. Finer than whole
            # seconds, so two edits inside the same second are still told apart.
            stamps.append((str(md), md.stat().st_mtime_ns))
    return tuple(stamps)


#: bundle path -> (stamp, documents, skipped files). A different stamp throws it away
#: and re-reads.
_CACHE: dict[str, Any] = {}


def _load(root: pathlib.Path) -> tuple[list[_Doc], list[dict[str, str]]]:
    """Every evidence document in the bundle, and every file passed over, by name."""
    key = str(root)
    sig = _signature(root)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == sig:
        return cached[1], cached[2]  # same stamp -> done without touching a file

    domain_folders: dict[str, str] = {}
    docs: list[_Doc] = []  # the documents accepted as evidence
    skipped: list[dict[str, str]] = []  # files that could not be read, or broke a rule

    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if folder.name.startswith((".", "_")):
            continue
        domain = okf_source_path(folder.name)
        if domain in domain_folders:
            raise OKFError(f"Two OKF folders use the same domain ID: {domain_folders[domain]} and {folder.name}")
        domain_folders[domain] = folder.name
        for md in sorted(folder.rglob("*.md")):  # rglob: descends into subfolders too
            rel = md.relative_to(root).as_posix()  # short path, for error messages
            if md.name == _DOMAIN_INDEX:
                continue  # the shelf label, not evidence
            try:
                # core's parser. Splits the file into frontmatter (a dict) and body (a string).
                fields, body = _parse_concept_file(md)
            except (OKFError, OSError, UnicodeDecodeError) as exc:
                # One broken file must not stop the whole bundle. What could not be
                # read, and why, is always recorded instead.
                skipped.append({"path": rel, "why": str(exc)})
                continue
            title = _text(fields.get("title"))
            if not title:
                skipped.append({"path": rel, "why": "no `title` — required field"})
                continue
            docs.append(
                _Doc(
                    path=md,
                    domain=domain,
                    address=okf_source_path(rel.removesuffix(".md")),
                    fields=fields,
                    body=body,
                    # The search words are split once, here. Doing it at search time
                    # would repeat the work once per document.
                    field_tokens={
                        "title": _tokens(title),
                        "tags": _tokens(" ".join(_tag_list(fields.get("tags")))),
                        "description": _tokens(_text(fields.get("description"))),
                        "journal": _tokens(_text(fields.get("journal"))),
                    },
                )
            )

    # --- Branch 2: flat bundles — only when the domain folders yielded nothing. ---
    #
    # A bundle that has folders never reaches this branch. So hiv-suppression's 142
    # documents still come out above, and the root's predictors.md and search.md stay
    # excluded.
    #
    # The condition being "nothing was salvaged above" rather than "there are no
    # folders" matters. A bundle whose folders exist but whose every file is broken
    # also lands here, and in that case skipped already holds the reasons, so the
    # response alone shows what happened.
    if not docs:
        for md in sorted(root.glob("*.md")):
            if md.stem in _ROOT_RESERVED:
                continue  # a structure file, not evidence
            rel = md.name
            try:
                fields, body = _parse_concept_file(md)
            except (OKFError, OSError, UnicodeDecodeError) as exc:
                skipped.append({"path": rel, "why": str(exc)})
                continue
            title = _text(fields.get("title"))
            if not title:
                skipped.append({"path": rel, "why": "no `title` — the one required field"})
                continue
            # A flat bundle has no folder name to match against. Use `domain` if it is
            # written, and the bundle name otherwise — so no blank appears in the list.
            domain = _text(fields.get("domain")) or root.name
            docs.append(
                _Doc(
                    path=md,
                    domain=domain,
                    address=md.stem,  # flat, so the plain name, not `domain/name`
                    fields=fields,
                    body=body,
                    field_tokens={
                        "title": _tokens(title),
                        "tags": _tokens(" ".join(_tag_list(fields.get("tags")))),
                        "description": _tokens(_text(fields.get("description"))),
                        "journal": _tokens(_text(fields.get("journal"))),
                    },
                )
            )

    # Stored together with the stamp. The next call compares the stamp and stops there.
    _CACHE[key] = (sig, docs, skipped)
    return docs, skipped


def _idf(docs: list[_Doc]) -> dict[str, float]:
    """How much each word is worth. A word in every paper distinguishes nothing.

    The principle is simple. Count how many papers a word appears in, and give **the
    rarer word the higher value.** In the HIV bundle, for instance, 'hiv' is in almost
    every paper, so matching on it has singled out nothing — a low value. 'tenofovir',
    on the other hand, is in only a few, so matching on it really has pointed at those
    few — a high value.

    This is the common method known in information retrieval as idf (inverse document
    frequency).
    """
    n = len(docs) or 1  # at least 1, so as never to divide by zero
    df: dict[str, int] = {}  # word -> how many documents it appeared in
    for doc in docs:
        # The words of the four fields (title, tags, description, journal) are merged
        # and then counted. A word in several fields of one document still counts as
        # "one document".
        for token in frozenset().union(*doc.field_tokens.values()):
            df[token] = df.get(token, 0) + 1
    # A logarithm keeps the values from spreading too far apart.
    return {t: math.log(1.0 + n / c) for t, c in df.items()}


def _index(docs: list[_Doc]) -> dict[str, list[_Doc]]:
    """Every name a document answers to, lowercased.

    A paper is referred to by its PMID in one breath and its filename in the next. One
    id would be tidier and would send the agent back to look it up again.

    A phone book of **every name** a document goes by: the address, the filename, the
    filename without its extension, the `id` in the frontmatter, and the PMID — all of
    them work.

    The value is a list because two documents can answer to the same name. When that
    happens okf_read does not pick one at random; it says "ambiguous" and names the
    candidates.
    """
    by_ref: dict[str, list[_Doc]] = {}
    for doc in docs:
        # Wrapped in a set so that a name occurring twice is registered only once
        # (in a flat bundle, for instance, address and stem are the same).
        for key in {
            doc.address.lower(),
            doc.path.name.lower(),
            doc.path.stem.lower(),
            _text(doc.fields.get("id")).lower(),
            _text(doc.fields.get("pmid")).lower(),
        }:
            if key:  # no id or pmid in the frontmatter gives "", which is filtered out
                by_ref.setdefault(key, []).append(doc)
    return by_ref


def _split(raw: str) -> list[str]:
    """Split on commas, trim each piece, drop the empties.

    Used for okf queries, tags and document references — none of which contain a
    comma, which is the only reason splitting on one is safe here.

    This used to say it was deliberately aligned with `slice_columns`, so that
    both tools took input the same way. It is not aligned any more, on purpose:
    158 of the cohort's 1,393 column names carry a comma *inside* the name
    (`LAB__HDL CHOLESTEROL, DIRECT`), so `slice_columns` now takes a JSON list
    and splits nothing. Do not "make these consistent" again — the two tools
    differ because their values differ.
    """
    return [p.strip() for p in raw.split(",") if p.strip()]


# --------------------------------------------------------------------------- #
#  Tools — reading
# --------------------------------------------------------------------------- #


# For a worked input to okf_list_domains(), see test_choices_and_search_respect_lock in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_list_domains() -> str:
    """List the bundle's domains and how many documents each holds.

    Call this first. It is the cheapest possible picture of what the knowledge source
    covers, before a single search is spent finding out.

    Returns:
        JSON with domains (slug, title, documents), total, and — if any file was passed
        over — skipped, naming each one and why. A non-empty skipped list means the
        bundle holds files this surface did not read; report it rather than assuming the
        total is the whole bundle.
    """
    try:
        root = _bundle_root()  # the bundle location the env var points at
        docs, skipped = _load(root)
        locked = _locked_filter()
        if locked:
            docs = [doc for doc in docs if matches(doc.fields, locked)]
    except (OKFError, ValueError) as e:
        # The bundle is not configured, and the like. Reported as JSON rather than
        # dying on an exception.
        return json.dumps({"error": str(e)})

    # Count the documents per domain.
    counts: dict[str, int] = {}
    for doc in docs:
        counts[doc.domain] = counts.get(doc.domain, 0) + 1

    folder_for = {okf_source_path(p.name): p for p in root.iterdir() if p.is_dir()}
    domains = []
    for slug in sorted(counts):
        # If the domain folder's index.md carries a human-readable title, take it.
        # A flat bundle has no such file, so the folder name (the slug) is used.
        title = ""
        index = folder_for.get(slug, root / slug) / _DOMAIN_INDEX
        if index.is_file():
            try:
                fields, _ = _parse_concept_file(index)
                title = _text(fields.get("domain_title")) or _text(fields.get("title"))
            except (OKFError, OSError, UnicodeDecodeError):
                title = ""  # an unreadable cover still leaves the list itself usable
        domains.append({"slug": slug, "title": title or slug, "documents": counts[slug]})

    out: dict[str, Any] = {
        "domains": domains,
        "total": len(docs),
        "filter_options": _filter_options(docs),
    }
    if skipped:
        out["skipped"] = skipped  # included only when something was passed over
    return json.dumps(out)


# --------------------------------------------------------------------------- #
#  The branch a run is confined to
# --------------------------------------------------------------------------- #

#: Set by the driver (`src/memstara/pipeline/board.py`, `--skill`) and read here, in the
#: server, once per call. **The enforcement is here on purpose.** A skill written into a
#: prompt is an instruction, and an instruction is followed until the one call where it
#: is not — at which point the run reads the whole corpus and looks exactly like a run
#: that did as it was told. An agent cannot set this variable and cannot see it.
#:
#: It must also be on `mcp_allowed_env_vars` (`src/memstara/config.py:18-20`), or core
#: never forwards it to this child and the lock silently does not exist. That is how
#: `MEMSTARA_DEBUGPY` failed once already (`src/memstara/env.py:116-118`).
#:
#: Listing, search and read describe the same confined corpus. Domain counts
#: include only accessible documents; empty domains disappear under a lock.
_LOCK_VAR = "MEMSTARA_OKF_FIELDS"


def _locked_filter() -> dict[str, str]:
    """The branch this run may see, as a field filter. Empty when nothing is set.

    Raises:
        OKFError: the variable holds something that is not a filter expression. It is
            refused rather than ignored — an unreadable lock that fell back to "no lock"
            would open the whole bundle at the exact moment someone meant to close it.
    """
    raw = os.environ.get(_LOCK_VAR, "").strip()
    if not raw:
        return {}
    try:
        return parse_field_filter(raw)
    except ValueError as e:
        raise OKFError(f"{_LOCK_VAR}={raw!r} is not a filter: {e}") from e


def _render(wanted: dict[str, str]) -> str:
    """A filter mapping written back as the expression it was read from."""
    return ",".join(f"{key}={value}" for key, value in wanted.items())


def _filter_options(docs: list[_Doc]) -> dict[str, list[str]]:
    """Branch choices from accessible documents, never an invented vocabulary."""
    return {
        key: values_for((doc.fields for doc in docs), key)
        for key in ("terminus_kind", "mechanism_family")
        if any(key in doc.fields for doc in docs)
    }


# For a worked input to okf_search(), see test_choices_and_search_respect_lock in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_search(
    queries: str,
    k: int = _DEFAULT_K,
    domain: str = "",
    tags: str = "",
    fields: str = "",
    filters: dict[str, str] | None = None,
) -> str:
    """Search the bundle by what its authors said each document is about.

    Titles, tags, descriptions and journals are searched. **Bodies are not.** A hit
    therefore means the bundle says this document is about your query — not that the
    word appears somewhere inside it. Search by idea, not by column name — a column
    name lives in the body or in the data, never in the title of a paper.

    The score is the sum of (the field's weight) x (the worth of the word that
    matched). It carries no absolute meaning and is used **only to order the results
    within one search.**

    Args:
        queries: comma-separated; each is searched separately and results are merged.
            e.g. "adherence to therapy, viral load monitoring"
        k: results per query. Default 8, raised to at most 20.
        domain: restrict to one domain slug; "" = all. See okf_list_domains.
        tags: comma-separated; keep only documents carrying ANY of these tags.
        filters: Structured branch choices from okf_list_domains.filter_options.
            Omit for no additional restriction. Never infer a category from a topic.
        fields: Legacy front matter equalities, `key=value` separated by commas — e.g.
            "terminus_kind=sud" or "mechanism_family=treatment-toxicity,terminus_kind=sud".
            **ALL of them must hold**, which is what names one branch of the bundle.
            Use this and not `tags` to ask for a branch: this bundle's `terminus_kind`
            field says `psychiatric` on 212 documents and only 81 of them carry the
            matching tag, so the same question asked through `tags` quietly shows a
            third of the answer. Which keys exist is a property of the bundle, not of
            this tool; okf_list_domains and okf_read show what a document carries.
            A run may be confined to one branch from outside, in which case this
            argument may narrow further within it and an attempt to leave it is
            answered with an error naming the branch.

    Returns:
        JSON with one entry per query: its hits as catalogue rows (id, title, domain,
        tags, journal, published, strength, n, pmid) with a score, ordered best first.
        Open the promising ones with okf_read.
    """
    return _search_documents(queries, k, domain, tags, fields, filters)


def _search_documents(queries, k, domain="", tags="", fields="", filters=None, *, collection=None, offset=0):
    if type(offset) is not int or offset < 0:
        return json.dumps({"error": "offset must be a nonnegative integer"})
    try:
        root = _bundle_root()
        docs, _ = _load(root)
        locked = _locked_filter()
        accessible = [doc for doc in docs if matches(doc.fields, locked)]
        if collection == "literature":
            accessible = [d for d in accessible if _text(d.fields.get("type")).casefold() == "literature evidence"]
        elif collection == "addiction_kb":
            accessible = [d for d in accessible if d.domain == "addiction-kb"
                          and not d.address.startswith("addiction-kb/predictions/")]
        elif collection == "predictions":
            accessible = [d for d in accessible if d.address.startswith("addiction-kb/predictions/")]
    except OKFError as e:
        return json.dumps({"error": str(e)})

    wanted = queries if isinstance(queries, list) else _split(queries)
    if not wanted:
        return json.dumps({"error": "queries must not be empty"})

    if collection and not accessible:
        return json.dumps({"results": [{"query": q, "matched": 0, "hits": [], "next_offset": None} for q in wanted], "searched": 0})

    # Anything below 1 is pushed up to 1, anything above 20 is pushed down to 20.
    limit = max(1, min(int(k), _MAX_K))
    notes = []
    if int(k) > _MAX_K:
        # Not trimmed silently. Saying so in the response is what tells the caller
        # that this is not all of it.
        notes.append(f"k={k} was clamped to the ceiling {_MAX_K}.")

    # Narrowing what gets searched — by domain, by tags, and by front matter field.
    pool = accessible
    if domain:
        pool = [d for d in pool if d.domain == domain]
        if not pool:
            # When the domain name was mistyped, hand back the list of real names too.
            return json.dumps({"error": f"no domain {domain!r}", "domains": sorted({d.domain for d in accessible})})
    keep_tags = {t.lower() for t in _split(tags)}
    if keep_tags:
        # Kept when the intersection is not empty = ANY one tag in common passes (not AND).
        pool = [d for d in pool if keep_tags & {t.lower() for t in _tag_list(d.fields.get("tags"))}]

    try:
        # The lock first, so a caller cannot overrule it by passing the same key.
        asked = parse_field_filter(fields)
        for key, value in (filters or {}).items():
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"filter {key!r} requires a non-empty string")
            if key in asked and asked[key].casefold() != value.casefold():
                raise ValueError(f"conflicting legacy and structured filter for {key!r}")
            asked[key] = value
        wanted_fields = merge_locked(locked, asked)
        invalid = {
            key: value
            for key, value in asked.items()
            if value.casefold() not in {item.casefold() for item in values_for((doc.fields for doc in accessible), key)}
        }
        if invalid:
            return json.dumps(
                {
                    "error": "Unknown filter value; search was not executed.",
                    "code": "invalid_filter",
                    "requested_filters": asked,
                    "invalid_filters": invalid,
                    "values": {key: values_for((doc.fields for doc in accessible), key) for key in asked},
                    "filter_options": _filter_options(accessible),
                    "searched": 0,
                }
            )
    except (OKFError, ValueError) as e:
        # A malformed filter is not an empty one. Narrowing to nothing and reporting
        # zero hits would look exactly like a question the bundle cannot answer.
        return json.dumps({"error": str(e)})

    if wanted_fields:
        pool = [d for d in pool if matches(d.fields, wanted_fields)]
        if locked:
            # Said out loud for the same reason the clamped `k` is: a caller that is not
            # told how much was withheld will read a small result as a small literature.
            notes.append(
                f"confined to {_render(locked)} for this run — {len(pool)} of the bundle's {len(docs)} documents."
            )
        if not pool:
            # Same distinction the `no domain` branch above draws, for the same reason:
            # "nothing matched your words" and "no document is filed that way" call for
            # different next moves, and an agent told only "0" cannot tell which it got.
            # The values are taken from `docs` — the whole bundle — so a key really is
            # reported as absent only when the bundle never uses it.
            return json.dumps(
                {
                    "error": f"no document matches {_render(wanted_fields)!r}",
                    "values": {key: values_for((d.fields for d in accessible), key) for key in wanted_fields},
                }
            )

    idf = _idf(docs)  # weights come from the whole bundle, not the filtered slice
    # Taken from the filtered slice instead, the same word would be
    # worth something different on every narrowing, and the scores of
    # two searches could no longer be compared.
    results = []
    for query in wanted:
        q = _tokens(query)  # the query is split into words exactly as a document is
        scored = []
        body_pattern = re.compile(re.escape(query), re.IGNORECASE) if collection else None
        for doc in pool:
            score = 0.0
            for field, weight in _FIELD_WEIGHTS.items():
                hits = q & doc.field_tokens[field]  # the words in common
                if hits:
                    score += weight * sum(idf.get(t, 0.0) for t in hits)
            location = {}
            if body_pattern:
                match = body_pattern.search(doc.body)
                if match:
                    start = max(doc.body.rfind("\n", 0, match.start()) + 1, match.start() - 120)
                    location = {"text_offset": start, "excerpt": doc.body[start:match.end() + 120]}
                    score += 1.0
                if any(body_pattern.search(str(value)) for value in doc.fields.values()):
                    score += 1.0
            if score > 0.0:
                scored.append((score, doc, location))
        # Highest score first. Ties break on the address — a second criterion, so that
        # the same input always comes out in the same order (reproducibly).
        scored.sort(key=lambda pair: (-pair[0], pair[1].address))
        results.append(
            {
                "query": query,
                # How many matched (matched) and how many are actually shown (hits) are
                # different numbers. A large matched is a sign the query is too broad.
                "matched": len(scored),
                "hits": [{**doc.summary, **location, "score": round(score, 3)}
                         for score, doc, location in scored[offset:offset + limit]],
                **({"next_offset": offset + limit if offset + limit < len(scored) else None} if collection else {}),
            }
        )

    # searched = how many documents were actually swept this time (the count after
    # narrowing by domain, tags and fields).
    out: dict[str, Any] = {
        "results": results,
        "searched": len(pool),
        "requested_filters": asked,
        "applied_filters": wanted_fields,
    }
    if notes:
        out["notes"] = notes
    return json.dumps(out)


# For a worked input to _read_documents(), see test_nested_evidence_edits_invalidate_cache in
# ../../../tests/test_okf_bundle_surface.py.
def _read_documents(refs: str, section: str = "", max_chars: int = 0) -> str:
    """Open one or several documents — whole, or one section of each.

    Documents have different structures. section="auto" reads Instances for KG
    metapaths or Bottom line for literature, falling back to the full body. Returned
    section headings can be used verbatim for follow-up evidence reads.

    Args:
        refs: comma-separated. A document answers to its id, its PMID, its filename and
            its filename without the suffix — whichever you have.
        section: exact section heading; "" = the whole body. Each result lists the
            headings that document actually has, so a wrong guess is recoverable in one
            call rather than a search.
        max_chars: truncate the returned text; 0 = no limit. Truncation is reported.

    A run confined to one branch reads only that branch here too. Confining the search
    and not the read would leave the whole bundle open to anything holding an id — an id
    from an earlier run, from a report, or simply guessed.

    Returns:
        JSON with one entry per ref: its frontmatter fields, the text asked for, the
        available section headings, and export_safe as the STRING the bundle wrote.
    """
    try:
        root = _bundle_root()
        docs, _ = _load(root)
        locked = _locked_filter()
    except OKFError as e:
        return json.dumps({"error": str(e)})

    by_ref = _index(docs)  # the phone book of names
    wanted = _split(refs)
    if not wanted:
        return json.dumps({"error": "refs must not be empty"})

    out: list[dict[str, Any]] = []
    for ref in wanted:
        # One failure does not stop the rest from opening. Only the one that failed
        # gets its reason written in place.
        found = by_ref.get(ref.strip().lower(), [])
        if not found:
            out.append({"ref": ref, "error": "no document answers to that reference"})
            continue
        accessible = [doc for doc in found if matches(doc.fields, locked)] if locked else found
        if not accessible:
            # Keep an explicit scope error without listing inaccessible candidates.
            denied: dict[str, Any] = {
                "ref": ref,
                "error": f"outside {_render(locked)}, which this run is confined to",
            }
            if len(found) == 1:
                denied["id"] = found[0].address
            out.append(denied)
            continue
        found = accessible
        if len(found) > 1:
            # Two or more documents answer to the same name. Rather than pick one at
            # random, show the candidates.
            out.append({"ref": ref, "error": "ambiguous", "candidates": [d.address for d in found]})
            continue
        doc = found[0]
        sections = _sections(doc.body)
        headings = [name for name, _ in sections]  # the section names this document has

        selected_section = section
        if section == "auto":
            selected_section = next((h for h in headings if h.casefold() == "instances"), "")
            selected_section = selected_section or next((h for h in headings if h.casefold() == "bottom line"), "")
        if selected_section:
            # Look for an exactly equal section heading. None if there is none.
            text = next((body for name, body in sections if name == selected_section), None)
            if text is None:
                out.append(
                    {
                        "ref": ref,
                        "id": doc.address,
                        "error": f"no section {section!r}",
                        "sections": headings,
                    }
                )
                continue
        else:
            text = doc.body  # no section named -> the whole body

        truncated = False
        if max_chars and len(text) > max_chars:
            text, truncated = text[:max_chars], True

        entry = {
            **doc.summary,  # the catalogue row (title, tags, journal, PMID ...) laid on as is
            "ref": ref,  # exactly the name the caller used — easy to pair an answer to its request
            "section": selected_section or None,
            "text": text,
            "sections": headings,
            # As a STRING, on purpose. The bundle writes `export_safe: "false"` quoted,
            # and a non-empty string is truthy in Python — anything that tests this
            # value for truth redistributes every document while reporting it filtered.
            # 102 of this bundle's 142 papers say "false". The judgement is not made
            # here; the value is passed through as it stands and the caller is left to
            # compare it as a string.
            "export_safe": _text(doc.fields.get("export_safe")),
            "knowledge_provenance": document_provenance(doc.fields, doc.body),
        }
        if truncated:
            entry["truncated"] = True  # a truncation is always announced
        out.append(entry)

    # default=str is the last safety net. Even with a value in the frontmatter that
    # JSON does not know, this turns it into text rather than blowing up wholesale.
    return json.dumps({"documents": out}, default=str)


# For a worked input to okf_read(), see test_domains_respect_same_lock_as_reader in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_read(refs: str, section: str = "", max_chars: int = 0) -> str:
    """Read OKF documents and persist failed references in this run's source audit.

    refs: comma-separated document IDs or paths returned by search.
    section: exact heading, empty for full text, or "auto" for KG Instances /
        literature Bottom line (full text if neither exists). The response lists
        actual headings; copy them exactly for subsequent evidence reads.
    max_chars: 0 means no truncation. Truncation is explicitly marked.
    The read journal records reference/status metadata. New evidence-review runs
    also keep bounded returned excerpts in a private index for quote checks.
    Relation labels describe graph edges, not clinical predictors.
    """
    result = _read_documents(refs, section, max_chars)
    config = os.environ.get("MEMSTARA_RUN_CONFIG", "")
    if not config:
        return result
    payload = json.loads(result)
    records = payload.get("documents", [payload])
    try:
        from memstara.pipeline.evidence_review import record_reads
        record_reads(config, records)
    except (OSError, ValueError, TypeError):
        payload["review_warning"] = "Returned excerpt could not be indexed; evidence review may be incomplete."
        result = json.dumps(payload)
    audit = {
        "tool": "okf_read",
        "refs": refs,
        "section": section,
        "results": [
            {
                "ref": row.get("ref", refs),
                "id": row.get("id"),
                "status": "failed" if "error" in row else "read",
                "error": row.get("error"),
                "knowledge_provenance": row.get("knowledge_provenance"),
            }
            for row in records
        ],
    }
    try:
        # One append syscall per event avoids interleaving between MCP processes.
        # No retry loop: an audit failure is visible in the tool response.
        path = pathlib.Path(config).resolve().parent / "knowledge_reads.jsonl"
        event = (json.dumps(audit, ensure_ascii=True) + "\n").encode()
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            if os.write(fd, event) != len(event):
                raise OSError("incomplete audit write")
        finally:
            os.close(fd)
    except OSError:
        payload["audit_error"] = "Knowledge read audit could not be saved; source verification is incomplete."
        return json.dumps(payload)
    return result


def _draw_units(docs, collection, seen, count, rng, *, uniform=False):
    """Keep a uniform reservoir within each topic, then alternate distinct topics."""
    from memstara.knowledge_sources.okf.path_inventory import visible_paths
    from memstara.knowledge_sources.okf.source_discovery import classify

    pools, totals = {}, {}
    for doc in sorted(docs, key=lambda d: d.address):
        kind = _text(doc.fields.get("type"))
        source = classify(doc.address, kind)
        if source is None or collection not in ("all", source):
            continue
        parts = doc.address.split("/")
        if source == "literature":
            topic = "/".join(parts[:-1])
            paths = [None] if doc.body.strip() else []
        else:
            if source == "predicted_edges" and kind.casefold() != "predicted edges":
                continue
            topic = (_text(doc.fields.get("relation_type")) if source == "predicted_edges"
                     else "/".join(parts[:3]))
            topic = topic or "/".join(parts[:-1])
            paths = visible_paths(doc.body, doc.fields, 0, len(doc.body), include_offset=True)
        for path in paths:
            if source == "predicted_edges" and path["status"] != "predicted":
                continue
            unit = doc.address if path is None else doc.address + "#" + path["path_id"]
            if unit in seen:
                continue
            bucket = "all" if uniform or collection == "all" else topic
            pool = pools.setdefault(bucket, [])
            totals[bucket] = totals.get(bucket, 0) + 1
            entry = (unit, topic, doc, path)
            if len(pool) < count:
                pool.append(entry)
            else:
                slot = rng.randrange(totals[bucket])
                if slot < count:
                    pool[slot] = entry
    for pool in pools.values():
        rng.shuffle(pool)
    selected = []
    while pools and len(selected) < count:
        topics = list(pools)
        rng.shuffle(topics)
        for topic in topics:
            selected.append(pools[topic].pop())
            if not pools[topic]:
                del pools[topic]
            if len(selected) == count:
                break
    return selected, sum(totals.values())


# For a worked input to okf_read_random(), see
# test_one_per_source_does_not_replace_missing_collections in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_read_random(origin_wave: int, collection: str, pipeline: int, replicate: int,
                    draw_number: int, seen: list[str], count: int | None = None) -> str:
    """Draw a replayable batch of distinct source units, with no query or relevance ranking."""
    from memstara.knowledge_sources.okf import source_discovery
    from memstara.pipeline.evidence_review import record_reads
    from memstara.pipeline.no_knowledge import scope
    from memstara.knowledge_sources.okf.okf_concept_origin import enabled, save_packet

    config = os.environ.get("MEMSTARA_RUN_CONFIG")
    if not config or collection not in (*source_discovery.SEARCH, "all"):
        return json.dumps({"error": "Missing execution or invalid collection"})
    if draw_number < 0 or origin_wave < 0 or min(pipeline, replicate) < 1:
        return json.dumps({"error": "Invalid random read position"})
    plan = scope(json.loads(pathlib.Path(config).read_text()), origin_wave)
    version = plan.get("hypothesis_policy", {}).get("random_read")
    pooled = version in source_discovery.SHARED
    if not enabled(plan) or version not in (source_discovery.RANDOM_READ, *source_discovery.SHARED):
        return json.dumps({"error": "Random reading is unavailable for this condition"})
    if pooled != (collection == "all"):
        return json.dumps({"error": "Collection differs from the frozen sampling policy"})
    if pooled and count not in (None, 1):
        return json.dumps({"error": "The sampling policy fixes the draw size"})
    if not pooled and count is not None and (draw_number == 0 or not 1 <= count <= 5):
        return json.dumps({"error": "Specify count (1 to 5) only on a subsequent draw"})
    seed = json.dumps([version, plan["run_tag"], pipeline, replicate, origin_wave, collection, draw_number])
    rng = random.Random(seed)
    size = 1 if pooled else (count if count is not None else rng.randint(2, 5))
    docs, _ = _load(_bundle_root())
    locked = _locked_filter()
    eligible = [d for d in docs if matches(d.fields, locked)]
    excluded = set(seen)
    if version == source_discovery.PER_SOURCE:
        selected, available = [], 0
        size = len(source_discovery.SEARCH)
        for group in source_discovery.SEARCH:
            group_rng = random.Random(json.dumps([seed, group]))
            drawn, remaining = _draw_units(eligible, group, excluded, 1, group_rng, uniform=True)
            selected.extend(drawn)
            available += remaining
    else:
        selected, available = _draw_units(eligible, collection, excluded, size, rng)
    pages, units = {}, []
    for unit, topic, doc, path in selected:
        page = pages.setdefault(doc.address, {"id": doc.address, "domain": doc.domain,
            "title": doc.summary["title"], "document_type": _text(doc.fields.get("type")),
            "visible_paths": [], "text": "", "truncated": True})
        if path is None:
            page["text"] = doc.body[:900]
            page["truncated"] = len(doc.body) > 900
            page["sections"] = [{"title": m.group().strip(), "text_offset": m.start()}
                                for m in re.finditer(r"^#{1,6} [^\n]+", doc.body, re.M)]
        else:
            start = path["text_offset"]
            end = doc.body.find("\n", start)
            line = doc.body[start:end if end >= 0 else len(doc.body)]
            page["text"] += line + "\n"
            page["visible_paths"].append(path)
        item = {"id": unit, "group": topic}
        if version == source_discovery.PER_SOURCE:
            item["collection"] = source_discovery.classify(doc.address, page["document_type"])
        units.append(item)
    payload = {"documents": list(pages.values()), "random_draw": {"seed": seed, "collection": collection,
               "draw_number": draw_number, "requested": size, "returned": len(units),
               "remaining": available - len(units), "items": units}}
    packet = save_packet(config, origin_wave, payload)
    record_reads(config, payload["documents"])
    return json.dumps({**payload, "packet_id": packet}, ensure_ascii=False)


# For a worked input to okf_source_overview(), see
# test_first_search_overview_includes_actual_material_from_each_permitted_source in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_source_overview(focus: str) -> str:
    """Provide a bounded, source-balanced reading before the first model search."""
    from memstara.knowledge_sources.okf.path_inventory import visible_paths

    try:
        docs, _ = _load(_bundle_root())
        locked = _locked_filter()
    except (OKFError, ValueError) as exc:
        return json.dumps({"error": str(exc)})
    terms = _tokens(focus)
    groups = {"literature": [], "existing_graph": [], "predicted_edges": []}
    for doc in docs:
        if not matches(doc.fields, locked):
            continue
        kind = _text(doc.fields.get("type")).casefold()
        example = {"source_id": doc.address, "title": doc.summary["title"]}
        topic_words = set().union(*doc.field_tokens.values())
        score = len(terms & topic_words)
        if kind == "literature evidence" and doc.body.strip():
            group = "literature"
            example.update(text_offset=0, excerpt=doc.body[:900])
        else:
            if doc.address.startswith("addiction-kb/predictions/edges/") and kind == "predicted edges":
                group = "predicted_edges"
            elif doc.address.startswith("addiction-kb/mechanisms/"):
                group = "existing_graph"
            else:
                continue
            paths = visible_paths(doc.body, doc.fields, 0, len(doc.body), include_offset=True)
            if not paths:
                continue
            def row_overlap(path):
                return len(terms & _tokens(" ".join(path["row"].values())))
            row = max(paths, key=row_overlap)
            score += row_overlap(row)
            example.update(row)
        groups[group].append((score, doc.address, example))
    return json.dumps({"sources": {
        group: {"available_documents": len(entries),
                "examples": [example for _, _, example in sorted(entries, key=lambda e: (-e[0], e[1]))[:2]]}
        for group, entries in groups.items()
    }}, ensure_ascii=False)


def _topics(values):
    if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("Provide a nonempty list of nonempty search topics")
    return [v.strip() for v in values]


def _graph_row_results(query, offset, *, diversify=False):
    from memstara.knowledge_sources.okf.path_inventory import visible_paths

    terms = _tokens(query)
    docs, _ = _load(_bundle_root())
    locked = _locked_filter()
    ranked = []
    for doc in docs:
        if doc.domain != "addiction-kb" or doc.address.startswith("addiction-kb/predictions/") or not matches(doc.fields, locked):
            continue
        context = _tokens(doc.address + " " + _text(doc.fields.get("title")))
        for path in visible_paths(doc.body, doc.fields, 0, len(doc.body), include_offset=True):
            label = " ".join(path["row"].values())
            row_overlap = len(terms & _tokens(label))
            score = 2 * row_overlap + len(terms & context)
            if score:
                if diversify:
                    path = {**path, "schema_id": _text(doc.fields.get("schema_id"))}
                ranked.append((score, doc.address, path))
    ranked.sort(key=lambda r: (-r[0], r[1], r[2]["text_offset"]))
    if diversify:
        seen = set()
        representatives, remaining = [], []
        for item in ranked:
            schema = item[2].get("schema_id")
            if schema and schema not in seen:
                representatives.append(item)
                seen.add(schema)
            else:
                remaining.append(item)
        ranked = representatives + remaining
    end = offset + _DEFAULT_K
    return {"query": query, "total": len(ranked), "next_offset": end if end < len(ranked) else None,
            "hits": [{"source_id": source, **path} for _, source, path in ranked[offset:end]]}


@mcp.tool()
def okf_search_literature(queries: str | list[str], offset: int = 0) -> str:
    """Find published-study evidence documents in the permitted OKF corpus."""
    if isinstance(queries, list):
        queries = _topics(queries)
    return _search_documents(queries, _DEFAULT_K, collection="literature", offset=offset)


@mcp.tool()
def okf_search_addiction_kb(queries: str | list[str], offset: int = 0, diversify: bool = False) -> str:
    """Find AddictionKB documents outside its link-prediction collection."""
    if isinstance(queries, list):
        topics = _topics(queries)
        result = json.loads(_search_documents(topics, _DEFAULT_K, collection="addiction_kb", offset=offset))
        if "error" not in result:
            result["row_results"] = [_graph_row_results(topic, offset, diversify=diversify) for topic in topics]
        return json.dumps(result, ensure_ascii=False)
    return _search_documents(queries, _DEFAULT_K, collection="addiction_kb", offset=offset)


def _prediction_lead_page(docs, locked, terms, offset, seed):
    """Group endpoints by role, keeping weak lexical matches eligible on every page."""
    from collections import deque
    from memstara.knowledge_sources.okf.path_inventory import visible_paths

    groups = {}
    edge_count = 0
    for doc in docs:
        if (not doc.address.startswith("addiction-kb/predictions/")
                or _text(doc.fields.get("type")).casefold() != "predicted edges"
                or not matches(doc.fields, locked)):
            continue
        for path in visible_paths(doc.body, doc.fields, 0, len(doc.body)):
            row = path["row"]
            if path["status"] != "predicted" or not row.get("source") or not row.get("target"):
                continue
            edge_count += 1
            relation = path.get("relation_type", "")
            rank = row.get("overall rank", "").replace(",", "")
            priority = int(rank) if rank.isdecimal() else float("inf")
            ref = {"source_id": doc.address, "path_id": path["path_id"], "row": row}
            for role in ("source", "target"):
                endpoint = row[role]
                key = (endpoint, relation, role)
                groups.setdefault(key, []).append((priority, doc.address, path["path_id"], ref))

    # These are possible measurements, never claims about treatment or outcome.
    perspectives = {
        "DRUGTREATSDISEASE": ("drug exposure history", "condition history"),
        "DISEASEASSOCIATESWITHDISEASE": ("condition history", "associated condition history"),
        "SYMPTOMMANIFESTATIONOFDISEASE": ("symptom history", "condition history"),
        "DRUGINCLASS": ("individual drug exposure", "drug class exposure"),
    }
    matches_focus, exploratory = [], []
    for (endpoint, relation, role), evidence in sorted(groups.items()):
        overlap = sorted(terms & _tokens(endpoint))
        evidence.sort(key=lambda item: item[:3])
        perspectives_for_relation = perspectives.get(str(relation).upper(), ("source endpoint", "target endpoint"))
        lead = {"measurement_to_investigate": perspectives_for_relation[0 if role == "source" else 1],
                "candidate_endpoint": endpoint, "endpoint_role": role, "predicted_relation": relation,
                "matched_terms": overlap, "outcome_evidence_status": "not_established",
                "selection_basis": "endpoint_term_overlap" if overlap else "exploratory_no_term_overlap",
                "supporting_row_count": len(evidence), "rows": [item[3] for item in evidence[:3]]}
        if overlap:
            matches_focus.append((-len(overlap), evidence[0][0], lead))
        else:
            exploratory.append(lead)
    ranked = deque(item[2] for item in sorted(matches_focus, key=lambda item: item[:2]))
    random.Random(seed).shuffle(exploratory)
    # One of every four positions is available even without any matching term.
    # The stable order across requests makes every endpoint reachable by paging.
    ordered = []
    while ranked or exploratory:
        if exploratory and (not ranked or len(ordered) % 4 == 3):
            ordered.append(exploratory.pop())
        else:
            ordered.append(ranked.popleft())
    end = offset + _DEFAULT_K
    return {"scanned_edges": edge_count, "total_candidates": len(ordered), "offset": offset,
            "next_offset": end if end < len(ordered) else None, "candidates": ordered[offset:end]}


# For a worked input to okf_discover_prediction_leads(), see
# test_prediction_leads_include_unmatched_endpoints_and_verify_their_source in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_discover_prediction_leads(origin_wave: int, focus: str = "", offset: int = 0) -> str:
    """Find exploratory endpoints with relation roles and exact rows for okf_read_predicted_edge."""
    from memstara.combinations import task_books
    from memstara.pipeline.no_knowledge import scope
    from memstara.knowledge_sources.okf.source_discovery import PREDICTION_LEADS

    config = os.environ.get("MEMSTARA_RUN_CONFIG")
    if not config or origin_wave < 0 or offset < 0:
        return json.dumps({"error": "invalid_discovery_request"})
    try:
        plan = scope(json.loads(pathlib.Path(config).read_text()), origin_wave)
        if (plan.get("no_knowledge_condition") or
                plan.get("hypothesis_policy", {}).get("prediction_leads") != PREDICTION_LEADS):
            return json.dumps({"error": "prediction_leads_unavailable"})
        skills = task_books(plan, origin_wave).get("hypothesis") or []
        topics = [plan.get("question") or "", focus, *skills]
        for skill in skills:
            body = plan.get("prompts", {}).get(f"board/hypothesis_exploration:{skill}", {}).get("skill_body", "")
            section = re.search(r"(?ims)^## Domain focus[^\n]*\n(.*?)(?=^## |\Z)", body)
            if section:
                topics.append(section.group(1))
        docs, _ = _load(_bundle_root())
        page = _prediction_lead_page(docs, _locked_filter(), _tokens(" ".join(topics)), offset,
                                     f"{plan.get('run_tag', '')}:{origin_wave}")
        return json.dumps(page, ensure_ascii=False)
    except (OKFError, OSError, ValueError) as exc:
        return json.dumps({"error": str(exc)})


# For a worked input to okf_search_link_predictions(), see
# test_typed_prediction_read_separates_prose_from_a_row in
# ../../../tests/test_okf_bundle_surface.py.
@mcp.tool()
def okf_search_link_predictions(query: str | list[str], offset: int = 0, document_offset: int = 0) -> str:
    """Find predicted endpoint rows and topic-matched documents in the predictions collection."""
    if isinstance(query, list):
        rows, documents = [], []
        for topic in _topics(query):
            group = json.loads(_prediction_edge_results(topic, offset, addiction_only=True))
            docs = json.loads(_search_documents([topic], _DEFAULT_K, collection="predictions", offset=document_offset))
            if "error" in group or "error" in docs:
                return json.dumps(group if "error" in group else docs)
            rows.append(group)
            documents.extend(docs["results"])
        return json.dumps({"row_results": rows, "document_results": documents}, ensure_ascii=False)
    rows = json.loads(_prediction_edge_results(query, offset, addiction_only=True))
    if "error" not in rows:
        documents = json.loads(_search_documents(query, _DEFAULT_K, collection="predictions", offset=document_offset))
        if "error" in documents:
            return json.dumps(documents)
        rows["document_results"] = documents["results"]
    return json.dumps(rows, ensure_ascii=False)


@mcp.tool()
def okf_search_prediction_edges(query: str, offset: int = 0) -> str:
    """Find a literal topic phrase in either endpoint of a Predicted Edges row."""
    return _prediction_edge_results(query, offset, addiction_only=False)


def _prediction_edge_results(query, offset, *, addiction_only):
    from memstara.knowledge_sources.okf.path_inventory import visible_paths

    if not isinstance(query, str) or not query.strip():
        return json.dumps({"error": "Supply a nonempty endpoint phrase"})
    if type(offset) is not int or offset < 0:
        return json.dumps({"error": "offset must be a nonnegative integer"})
    try:
        docs, _ = _load(_bundle_root())
        locked = _locked_filter()
    except (OKFError, ValueError) as exc:
        return json.dumps({"error": str(exc)})
    phrase = query.strip().casefold()
    hits = []
    partial = []
    tokens = _tokens(phrase) if addiction_only else frozenset()
    for doc in docs:
        if addiction_only and not doc.address.startswith("addiction-kb/predictions/"):
            continue
        if _text(doc.fields.get("type")).casefold() != "predicted edges" or not matches(doc.fields, locked):
            continue
        for path in visible_paths(doc.body, doc.fields, 0, len(doc.body), include_offset=True):
            row = path["row"]
            if path["status"] != "predicted":
                continue
            labels = [row.get(key, "").casefold() for key in ("source", "target")]
            hit = {"source_id": doc.address, **path}
            if any(phrase in label for label in labels):
                hits.append(hit)
            elif len(tokens) > 1:
                overlap = max((tokens & _tokens(label) for label in labels), key=len)
                if overlap:
                    partial.append({**hit, "matched_terms": sorted(overlap)})

    match_mode = "literal_endpoint"
    if not hits and partial:
        hits = partial
        match_mode = "partial_endpoint_terms"

    def sort_key(hit):
        rank = hit["row"].get("overall rank", "").replace(",", "")
        return (-len(hit.get("matched_terms", [])), int(rank) if rank.isdecimal() else float("inf"),
                hit["source_id"], hit["text_offset"])

    hits.sort(key=sort_key)
    end = offset + _DEFAULT_K
    return json.dumps({"query": query, "match_mode": match_mode, "total": len(hits), "hits": hits[offset:end],
                       "next_offset": end if end < len(hits) else None}, ensure_ascii=False)


@mcp.tool()
def okf_browse(origin_wave: int, domain: str = "", offset: int = 0, text_offset: int = 0, source_id: str = "", collection: str = "") -> str:
    """Read a page in catalog order or open a permitted document by its full source_id.

    domain: exact slug from okf_list_domains, or empty for all permitted domains.
    offset: document page offset (next_offset is returned); two documents per page.
    text_offset: character offset within each document for reading later source text.
    origin_wave: controller-supplied zero-based Pipeline/Replicate position.
    Cite returned packet_id and exact source text in concept_origins at submission.
    """
    return _browse(origin_wave, domain, offset, text_offset, source_id, collection)


@mcp.tool()
def okf_read_literature_passage(origin_wave: int, source_id: str, text_offset: int = 0) -> str:
    """Read a bounded passage of a literature review at a search hit."""
    return _browse(origin_wave, "", 0, text_offset, source_id, "literature", typed=True)


@mcp.tool()
def okf_read_graph_path(origin_wave: int, source_id: str, path_id: str = "", text_offset: int = 0) -> str:
    """Read one identified existing-graph path, or a narrative passage when no row is specified."""
    return _browse(origin_wave, "", 0, text_offset, source_id, "existing_graph", typed=True, path_id=path_id)


@mcp.tool()
def okf_read_predicted_edge(origin_wave: int, source_id: str, path_id: str = "", text_offset: int = 0) -> str:
    """Read one identified predicted edge, or prediction-document prose when no row is specified."""
    return _browse(origin_wave, "", 0, text_offset, source_id, "predicted_edges", typed=True, path_id=path_id)


def _browse(origin_wave, domain, offset, text_offset, source_id, collection, *, typed=False, path_id=""):
    from memstara.knowledge_sources.okf.source_discovery import TYPED_READ
    from memstara.knowledge_sources.okf.path_inventory import visible_paths

    config = os.environ.get('MEMSTARA_RUN_CONFIG', '')
    if not config:
        return json.dumps({'error': 'Source-first browsing requires an execution configuration'})
    if any(type(n) is not int or n < 0 for n in (origin_wave, offset, text_offset)):
        return json.dumps({'error': 'origin_wave, offset and text_offset must be nonnegative integers'})
    try:
        plan = json.loads(pathlib.Path(config).read_text())
        from memstara.pipeline.no_knowledge import scope
        from memstara.knowledge_sources.okf.okf_concept_origin import enabled, save_packet
        if not enabled(scope(plan, origin_wave)):
            return json.dumps({'error': 'Source-first OKF browsing is not enabled for this condition'})
        docs, skipped = _load(_bundle_root())
        docs = [doc for doc in docs if matches(doc.fields, _locked_filter())]
        if collection:
            from memstara.knowledge_sources.okf.source_discovery import SEARCH, classify

            if collection not in (*SEARCH, "all"):
                return json.dumps({"error": "Unknown discovery collection"})
            skipped = []  # Unparsed files cannot be assigned to a discovery session.
            docs = [d for d in docs if classify(d.address, _text(d.fields.get("type"))) in
                    (SEARCH if collection == "all" else (collection,))]
        if typed and (not source_id or plan.get("hypothesis_policy", {}).get("source_followup") != TYPED_READ):
            return json.dumps({"error": "Source-specific reading requires a source ID and the typed reading policy"})
        domains = sorted({doc.domain for doc in docs})
        if domain and domain not in domains:
            return json.dumps({'error': 'Use an existing domain slug', 'domains': domains})
        docs = sorted((doc for doc in docs if not domain or doc.domain == domain), key=lambda doc: doc.address)
        if source_id:
            if not plan.get("hypothesis_policy", {}).get("okf_topic_search"):
                return json.dumps({"error": "Direct source lookup is unavailable for this execution"})
            if offset:
                return json.dumps({"error": "Use text_offset to continue reading one source_id"})
            docs = [doc for doc in docs if doc.address == source_id]
            if not docs:
                return json.dumps({"error": "Source ID not found in the permitted documents"})
        page = []
        for doc in docs[offset:offset + 2]:
            text = doc.body[text_offset:text_offset + 8000]
            page.append({'id': doc.address, 'title': _text(doc.fields.get('title')), 'domain': doc.domain,
                         'text': text, 'text_offset': text_offset, 'truncated': text_offset > 0 or text_offset + len(text) < len(doc.body),
                         'next_text_offset': text_offset + len(text) if text_offset + len(text) < len(doc.body) else None})
            if plan.get("hypothesis_policy", {}).get("concept_path_citations"):
                page[-1]["document_type"] = _text(doc.fields.get("type"))
                page[-1]["visible_paths"] = visible_paths(doc.body, doc.fields, text_offset, text_offset + len(text))
            if typed:
                if path_id:
                    selected = [p for p in visible_paths(doc.body, doc.fields, 0, len(doc.body), include_offset=True)
                                if p["path_id"] == path_id]
                    if not selected or (collection == "predicted_edges" and selected[0]["status"] != "predicted"):
                        return json.dumps({"error": "Select a valid row ID returned for this source and collection"})
                    if collection == "existing_graph" and plan["hypothesis_policy"].get("existing_graph_review"):
                        page[-1]["schema_id"] = _text(doc.fields.get("schema_id"))
                    start = selected[0]["text_offset"]
                    text = doc.body[start:].splitlines()[0]
                    kind = "predicted_edge" if collection == "predicted_edges" else "graph_path"
                else:
                    start = text_offset
                    text = doc.body[start:start + 2000]
                    if collection != "literature":
                        # Graph text receipts contain prose only, never a table row relabeled as prose.
                        if doc.body[doc.body.rfind("\n", 0, start) + 1:start].lstrip().startswith("|"):
                            return json.dumps({"error": "Use a path_id to read a table row"})
                        text = re.split(r"(?m)^\s*\|", text, maxsplit=1)[0]
                    if not text.strip():
                        return json.dumps({"error": "No narrative passage here; select a row ID or another passage"})
                    selected = []
                    kind = "literature_passage" if collection == "literature" else "document_text"
                end = start + len(text)
                page[-1].update(text=text, text_offset=start, visible_paths=selected, evidence_unit=kind,
                                truncated=start > 0 or end < len(doc.body),
                                next_text_offset=end if end < len(doc.body) and not path_id else None)
        payload = {'documents': page, 'offset': offset, 'next_offset': offset + 2 if offset + 2 < len(docs) else None,
                   'total_documents': len(docs), 'domain': domain, 'ordering': 'source_id_not_relevance', 'skipped': skipped}
        packet = save_packet(config, origin_wave, payload)
        from memstara.pipeline.evidence_review import record_reads
        record_reads(config, page)
        return json.dumps({**payload, 'packet_id': packet}, ensure_ascii=False)
    except (OSError, ValueError, OKFError) as exc:
        return json.dumps({'error': str(exc), 'code': 'source_read_failed'})


# For a worked input to register_search_schema(), see
# test_model_schema_uses_bundle_choices_and_rejects_invention in
# ../../../tests/test_okf_bundle_surface.py.
def register_search_schema() -> None:
    """Publish corpus-derived branch enums for this server's pinned bundle.

    Legacy Python callers retain fields=. Model-facing calls use the structured
    filters object only. Runtime validation still checks the current bundle.
    A missing bundle fails startup rather than publishing unrestricted choices.
    """
    from pydantic import ConfigDict, create_model

    docs, _ = _load(_bundle_root())
    locked = _locked_filter()
    docs = [doc for doc in docs if matches(doc.fields, locked)]
    options = _filter_options(docs)
    definitions: dict[str, Any] = {key: (Literal[tuple(values)] | None, None) for key, values in options.items()}
    filter_model = create_model(
        "KnowledgeFilters",
        __config__=ConfigDict(extra="forbid"),
        **definitions,
    )

    def search(
        queries: str, k: int = _DEFAULT_K, domain: str = "", tags: str = "", filters=None, fields: Literal[""] = ""
    ) -> str:
        selected = filters.model_dump(exclude_none=True) if filters is not None else {}
        return okf_search(queries, k, domain, tags, filters=selected)

    search.__annotations__["filters"] = filter_model | None
    mcp.remove_tool("okf_search")
    mcp.add_tool(
        search,
        name="okf_search",

    )


if __name__ == "__main__":
    # Running this file directly brings it up as an MCP server. core's tools and the
    # three tools above come out of the one server together.
    register_search_schema()
    mcp.run()
