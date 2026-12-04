# To trace how this module is used, follow its import in novelty.py and mcp_servers/okf.py.
# For concrete inputs and expected outcomes, see ../../tests/test_okf_bundle_surface.py and
# ../../tests/test_knowledge_provenance.py.
"""Inventory explicit Markdown instance rows without inferring edge provenance."""

from __future__ import annotations

import hashlib
import re
from typing import Any


def evidence_shard_header(fields: dict[str, Any], cells: list[str]) -> bool:
    """Recognize the explicit metapath evidence export, not arbitrary tables."""
    return (str(fields.get("type", "")).casefold() == "metapath evidence"
            and bool(fields.get("schema_id")) and bool(fields.get("terminus"))
            and [c.casefold() for c in cells[:3]] == ["#", "origin (hiv)", "bridge"])


# For a worked input to path_inventory(), see
# test_path_inventory_unknown_formats_fences_duplicates_and_bounds in
# ../../tests/test_knowledge_provenance.py.
def path_inventory(body: str, fields: dict[str, Any] | None = None) -> dict[str, Any]:
    """Recognize Instances and explicitly typed evidence-shard tables.

    Row identifiers are local to the parsed source fingerprint. They are not KG
    identifiers or evidence that the agent used the row. Never inherit a document
    evidence label onto an individual path.
    """
    rows: list[dict[str, str | int]] = []
    diagnostics: list[str] = []
    section = False
    header: list[str] | None = None
    table = False
    seen: set[str] = set()
    fence: str | None = None
    for line_number, line in enumerate(body.splitlines(), 1):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        heading = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if heading:
            section = heading.group(1).casefold() == "instances"
            header, table = None, False
            continue
        if not line.strip().startswith("|"):
            header, table = None, False
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if not section and not header and not evidence_shard_header(fields or {}, cells):
            continue
        if header is None:
            if cells and cells[0] in {"#", "id", "ID"}:
                header = cells
            continue
        if not table:
            table = len(cells) == len(header) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)
            if not table:
                diagnostics.append("unsupported_instance_table")
                header = None
            continue
        if len(cells) != len(header) or not cells[0].isdigit():
            diagnostics.append("malformed_instance_row")
            continue
        row_id = cells[0]
        if row_id in seen:
            diagnostics.append("duplicate_instance_identifier")
        seen.add(row_id)
        rows.append(
            {
                "local_id": row_id,
                "body_line": line_number,
                "row_sha256": hashlib.sha256(line.strip().encode()).hexdigest(),
                "evidence_status": "unknown",
            }
        )
    return {
        "version": "path_inventory_v1",
        "status": "partial" if diagnostics else "recorded" if rows else "unavailable",
        "format": "numbered_markdown_instances_table" if rows else None,
        "row_count": len(rows),
        "rows": rows[:25],
        "truncated": len(rows) > 25,
        "diagnostics": sorted(set(diagnostics)),
        "hypothesis_use": "not_assessed",
        "edge_provenance": "not_assessed",
    }


# For a worked input to visible_paths(), see test_metapath_source_semantics_and_document_local_ids
# in ../../tests/test_okf_bundle_surface.py.
def visible_paths(body, fields, start, end, *, include_offset=False):
    """Return addressable KG table rows fully contained in this browse window."""
    kind = str(fields.get("type", "")).casefold()
    if kind not in {"metapath evidence", "metapath schema", "predicted edges"}:
        return []
    observed_instances = kind == "metapath schema" and re.search(
        r"^All \d+ instances are edges present in AddictionKB\. No predicted edge is used\.$", body, re.M
    )
    paths = []
    header = []
    offset = 0
    for number, raw in enumerate(body.splitlines(keepends=True), 1):
        line_start = offset
        offset += len(raw)
        if line_start >= end:
            break
        line = raw.rstrip("\r\n")
        if not line.strip().startswith("|"):
            header = []
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if not cells[0].isdigit():
            if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                header = [cell.casefold() for cell in cells]
            continue
        if len(header) != len(cells) or line_start < start or line_start + len(line) > end:
            continue
        row = dict(zip(header, cells))
        edge = kind == "predicted edges" and {"source", "target"} <= row.keys()
        if not edge and not ({"bridge", "origin (hiv)"} <= row.keys() or "path" in row):
            continue
        status = row.get("evidence", "").casefold()
        if status not in {"observed", "predicted", "mixed"}:
            status = "predicted" if edge else "unknown"
            if observed_instances and not edge:
                status = "observed"
        path = {"path_id": f"line-{number}", "status": status, "row": row}
        if include_offset:
            path["text_offset"] = line_start
        for field in ("relations", "relation_type", "terminus"):
            if fields.get(field):
                path[field] = fields[field]
        paths.append(path)
    return paths
