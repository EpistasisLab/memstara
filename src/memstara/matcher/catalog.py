# To trace how this module is used, follow its import in matcher.py and service.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_matcher.py and
# ../../../tests/test_leakage_rules.py.
"""Column catalog for semantic matching.

The catalog record and persistence format derive from afc-forge. Memstara
builds entries from the registered header and optional study dictionary.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from memstara.matcher.vocab import VOCABULARIES

# ---------------------------------------------------------------------------
# Ported half — afc-forge `ade_forge/tools/impl/catalog.py`
# ---------------------------------------------------------------------------

#: Encode kinds. afc-forge's `encode.py` dispatches on exactly these; the
#: sandbox holds no encoder, so only `categorical` is load-bearing here — it is
#: half of the one-hot family expander's trigger (`matcher.py:_expand_onehot_family`).
ENCODE_KINDS = (
    "categorical",  # scalar_categorical level indicator
    "numeric",  # scalar_numeric passthrough
    "list_presence",  # one item present in a list column
    "list_presence_any",  # ROLLUP meta-feature: ANY member key present
    "lab_numeric",  # mean of a component's numeric + censored values
    "lab_censoring",  # companion indicator: -1 below / 0 uncensored / +1 above
    "lab_categorical",  # COMPONENT=LEVEL indicator for a qualitative result
    "lab_presence",  # component was MEASURED (administrative != measured)
    # Added by the sandbox. EcoXAI columns are already wide 0/1 and float, so
    # there is no source list column to parse. Borrowing `list_presence` or
    # `lab_numeric` would write an untrue instruction into the catalog — "parse
    # the list column named in source_col" — that nothing checks today and an
    # encoder would act on tomorrow.
    "wide_passthrough",
)


# SOURCE: PORTED VERBATIM from afc-forge catalog.py
def norm_upper(s: str) -> str:
    """Ported verbatim."""
    return s.strip().upper()


# SOURCE: PORTED VERBATIM from afc-forge catalog.py — field list, defaults,
#   comments and both methods are upstream's. Nothing here is sandbox-authored.
@dataclasses.dataclass(frozen=True)
class CatalogEntry:
    """One matchable feature. Frozen: an entry is an identity, not a workspace."""

    feature_name: str  # verbatim downstream key
    feature_type: str  # one of constants.FEATURE_TYPES
    match_text: str  # embedded + fuzzy-matched text
    encode_kind: str  # one of ENCODE_KINDS
    source_col: str  # for lab_*: the COMPONENTS/description column
    key: str | None = None  # level (categorical) / token (list_presence/lab_*)
    normalize: str | None = None  # "upper_strip" | "med_head"
    value_col: str | None = None  # paired VALUES column (lab_numeric/censoring/etc.)
    # ROLLUP meta-features only (`list_presence_any`): the SET of member keys, any
    # of which present -> 1.0. Kept LAST + defaulted so an older catalog.json (no
    # `keys`) still loads, and atomic entries stay `keys=None`. Ported.
    keys: tuple[str, ...] | None = None
    #: Declared vocabulary, carried so the matcher's code-injection path and the
    #: leakage layer are parameterized by it rather than by an ICD-10 literal.
    coding_system: str | None = None
    #: The aligned group this came from, so siblings are recoverable without
    #: re-deriving them from column names.
    group: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> CatalogEntry:
        if isinstance(d.get("keys"), list):  # a tuple round-trips as a list
            d = {**d, "keys": tuple(d["keys"])}
        fields = {f.name for f in dataclasses.fields(CatalogEntry)}
        return CatalogEntry(**{k: v for k, v in d.items() if k in fields})


# ---------------------------------------------------------------------------
# Persistence + the staleness guard
# SOURCE: PORTED FROM afc-forge catalog.py. The next five functions
#   (save_catalog, load_catalog, catalog_index, meta_path, save_catalog_meta)
#   are byte-identical to upstream. verify_catalog, at the end of this section,
#   is upstream's logic with only its rebuild hint changed — it is tagged there.
# ---------------------------------------------------------------------------
def save_catalog(entries: list[CatalogEntry], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps([e.to_dict() for e in entries], ensure_ascii=False, indent=0),
        encoding="utf-8",
    )
    return p


def load_catalog(path: str | Path) -> list[CatalogEntry]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [CatalogEntry.from_dict(d) for d in data]


def catalog_index(entries: list[CatalogEntry]) -> dict[str, CatalogEntry]:
    return {e.feature_name: e for e in entries}


def meta_path(catalog_json: str | Path) -> Path:
    p = Path(catalog_json)
    return p.parent / f"{p.stem}.meta.json"


def save_catalog_meta(
    entries: list[CatalogEntry],
    catalog_json: str | Path,
    fingerprint: dict[str, Any],
) -> dict[str, Any]:
    meta = {**fingerprint, "n_entries": len(entries)}
    meta_path(catalog_json).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return meta


# SOURCE: PORTED WITH EDITS from afc-forge catalog.py:647. The control flow and
#   the drift comparison are upstream's, unchanged. The only edit: upstream names
#   its own CLI (`ade-forge build-catalog`) in three separate message strings;
#   here that text is hoisted into `hint` and points at this repo's script, so a
#   reader of the message can act on it without a CLI this sandbox does not have.
def verify_catalog(catalog_json: str | Path, fingerprint: dict[str, Any]) -> str | None:
    """`None` if the catalog is current; a human-readable reason if it is stale.

    Fails loud with a rebuild hint. A stale catalog does not crash — it quietly
    encodes against a vocabulary the cohort no longer has, which is the failure
    this guard exists to make impossible.
    """
    p = meta_path(catalog_json)
    hint = "Rebuild it: `python scripts/build_matcher_cache.py`."
    if not Path(catalog_json).exists():
        return f"no catalog at {catalog_json}. {hint}"
    if not p.exists():
        return f"{Path(catalog_json).name} has no {p.name} sidecar, so it cannot be checked against its cohort. {hint}"
    stored = json.loads(p.read_text(encoding="utf-8"))
    drift = [f"{k}: built with {stored.get(k)!r}, now {v!r}" for k, v in fingerprint.items() if stored.get(k) != v]
    if not drift:
        return None
    return f"{Path(catalog_json).name} is STALE — " + "; ".join(drift) + f". {hint}"


# ---------------------------------------------------------------------------
# Build entries from the active study's columns
# SOURCE: SANDBOX-ORIGINAL. Nothing from here to the end of the file is copied
#   from afc-forge. `build_catalog` and `catalog_fingerprint` reuse upstream's
#   NAMES and return shapes so the ported half above still fits them, but the
#   bodies share no code with upstream's (which take a pandas DataFrame, a
#   CohortDescriptor and a leakage RuleSet). Diffing this half against upstream
#   is meaningless — it is a different builder for a different cohort layout.
# ---------------------------------------------------------------------------

def _column_rules() -> dict:
    """Use the dictionary explicitly supplied by the active study, if any."""
    path = os.environ.get("MEMSTARA_COLUMN_DICTIONARY_PATH")
    if not path:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _parse_column(col: str, rules: dict) -> CatalogEntry:
    if not rules:
        return CatalogEntry(col, "measurement", col.replace("_", " ").lower(), "wide_passthrough", "")
    separator = rules["separator"]
    prefix, delimiter, rest = col.partition(separator)
    rule = rules["prefixes"].get(prefix, {}) if delimiter and rest else {}
    kind = rule.get("kind")
    if kind == "code":
        code, _, description = rest.partition(separator)
        vocabulary = rule["vocabulary"]
        valid = VOCABULARIES[vocabulary].matches(code)
        return CatalogEntry(col, rule["type"], f"{description} ({code})" if description else code,
                            "wide_passthrough", "", key=code if valid else None,
                            coding_system=vocabulary if valid else None)
    if kind == "named":
        return CatalogEntry(col, rule["type"], f"{rest} {rule['suffix']}", "wide_passthrough", "")
    if kind == "category":
        family, _, level = rest.partition(separator)
        if family and level:
            label = rule.get("labels", {}).get(family, family.replace("_", " ").strip())
            return CatalogEntry(col, rule["type"], f"{label}: {level}", "categorical",
                                family, key=level, group=family)
    field = rules["fields"].get(col, {})
    return CatalogEntry(col, field.get("type", "measurement"),
                        field.get("label", col.replace("_", " ").lower()), "wide_passthrough", "")


def missing_declared_codes(concepts, columns):
    """Check explicit vocabulary references only when that naming convention is present."""
    import re
    missing = []
    rules = _column_rules()
    for rule in rules.get("explicit_codes", []):
        separator = rules["separator"]
        codes = {parts[1] for col in columns if len(parts := col.split(separator)) > 1 and parts[0] == rule["prefix"]}
        if not codes:
            continue
        for concept in concepts:
            markers = "|".join(re.escape(marker) for marker in rule["markers"])
            match = re.search(r"\b(?:" + markers + r")\s*[:=]?\s*([\w.-]+)", concept, re.I)
            if match:
                code = match.group(1).rstrip(".").upper()
                vocabulary = rules["prefixes"][rule["prefix"]]["vocabulary"]
                if not VOCABULARIES[vocabulary].matches(code):
                    continue
                suffix = rule["subcode_separator"]
                prefix = code if suffix in code else code + suffix
                if code not in codes and not any(c.startswith(prefix) for c in codes):
                    missing.append({"concept": concept, "reason": f"Specified {rule['display']} code {code} "
                                    "has no exact code or subcode in the frozen predictor catalog."})
    return missing


def build_catalog(columns: list[str], outcome_col: str, *, rules=None) -> list[CatalogEntry]:
    """Build entries for the header, excluding the outcome and approved exact names."""
    if rules is not None:
        rules.validate_columns(columns, outcome_col)
    excluded = rules.excluded if rules is not None else frozenset()
    annotations = _column_rules()
    entries = [_parse_column(c, annotations) for c in columns if c != outcome_col and c not in excluded]
    names = {e.feature_name for e in entries}
    if outcome_col in names:  # redundant with the filter above; an invariant should be stated
        raise AssertionError(f"outcome column {outcome_col!r} leaked into the catalog")
    return entries


# SOURCE: SANDBOX-ORIGINAL, upstream name reused. afc-forge's catalog_fingerprint
#   (ade_forge/tools/impl/catalog.py:587) hashes a CohortDescriptor and a leakage
#   RuleSet and stores `leakage_rules_sha1`. This one hashes a column list. The
#   adapter now also hashes the explicit resolved-column RuleSet (issue #5).
# For a worked input to catalog_fingerprint(), see
# test_the_fingerprint_sees_a_reordered_header_and_a_new_template in
# ../../../tests/test_ecoxai_catalog.py.
def catalog_fingerprint(
    *,
    cohort_file: str | Path,
    columns: list[str],
    outcome_col: str,
    schema_version: int,
    builder_version: int,
    embedding_model: str,
    embedding_revision: str | None,
    rules=None,
) -> dict[str, Any]:
    """The identity of the inputs this catalog was built from.

    afc-forge hashes the **whole CSV bytes**, because there the catalog is derived
    from cell values (the distinct tokens in a list column), so changed values mean
    a changed catalog. Memstara uses the header and optional column dictionary, so
    hashing rows would raise a false alarm on every resample. A deliberate
    divergence, recorded here.

    Why `builder_version` is needed: the same column list with a changed match_text
    template yields the same columns_sha1. The embedding stamp (match_text_sha1)
    catches that change but the catalog meta does not, and the two guards have to be
    independent.
    """
    from memstara.matcher.rules import EMPTY_RULES_SHA1

    if rules is not None:
        rules.validate_columns(columns, outcome_col)
    ordered = json.dumps(columns, ensure_ascii=False)
    return {
        "column_dictionary_sha256": hashlib.sha256(json.dumps(_column_rules(), sort_keys=True).encode()).hexdigest(),
        "leakage_rules_sha1": rules.sha1 if rules is not None else EMPTY_RULES_SHA1,
        "schema_version": schema_version,
        "builder_version": builder_version,
        "cohort_file": Path(cohort_file).name,
        "n_columns": len(columns),
        "columns_sha1": hashlib.sha1(ordered.encode("utf-8")).hexdigest(),
        "outcome_col": outcome_col,
        "embedding_model": embedding_model,
        "embedding_revision": embedding_revision,
    }
