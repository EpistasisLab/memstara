# To trace how this module is used, follow its import in ../preflight.py and ../pipeline/board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_leakage_rules.py and
# ../../../tests/test_selection_search.py.
# SOURCE: SANDBOX-ORIGINAL — not copied from afc-forge. This file exists so that
#   the ported files stay copies: everything EcoXAI-specific is collected here
#   rather than edited into matcher.py. Do not move code from here into a ported
#   file; that is what makes the port checkable with a diff.
"""The single home for sandbox glue — one matcher per process.

`matcher.py` is a byte-for-byte port of afc-forge. The moment a singleton or an
environment lookup goes inside it, the claim "this is identical to upstream" can
no longer be checked with a diff. So everything EcoXAI needs — which CSV, which
outcome column, how an encoder is obtained — lives here instead.
"""

from __future__ import annotations

import csv
import json
import logging
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from memstara.matcher import config as cfg_mod
from memstara.matcher.catalog import catalog_fingerprint
from memstara.matcher.config import RunConfig
from memstara.matcher.rules import load_rules
from memstara.matcher.embedder import l2_normalize, sentence_transformer_encoder
from memstara.matcher.matcher import Match, Matcher, MatchResult

log = logging.getLogger(__name__)

# Catalog metadata only: candidate ranking does not filter by these types.
FEATURE_TYPES = ("diagnosis", "medication", "lab", "demographic")


class VerifiedMatcher(Matcher):
    """Validate cached vectors and rank all columns by cosine similarity only.

    The historical class name remains compatible with existing callers. The
    upstream port is retained unchanged; its code injection, type filtering and
    family expansion are bypassed here. Scores are not evidence of equivalence.
    """

    def __init__(self, entries, embeddings, *, encoder, config=None):
        matrix = np.asarray(embeddings, dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[1] == 0 or not np.isfinite(matrix).all():
            raise ValueError(
                "Invalid matcher embedding matrix: expected finite two-dimensional vectors. "
                "Rebuild the matcher cache before running."
            )
        super().__init__(entries, l2_normalize(matrix), encoder=encoder, config=config)

    def _match_one(self, concept, query_vector, *, feature_type, top_k, threshold):
        # Accept the old feature_type argument for replay compatibility, but never
        # let it restrict the candidate pool under the cosine-only policy.
        # The legacy threshold argument is also ignored: even low/negative scores
        # remain eligible. top_k limits response size, not semantic eligibility.
        if not concept or query_vector is None:
            return MatchResult(concept, (), note="no concept was given, so nothing was looked up")
        if top_k < 1:
            raise ValueError("top_k must be positive")
        cos = self.embeddings @ query_vector
        ranked = sorted(
            ((i, float(score)) for i, score in enumerate(cos)),
            key=lambda item: (-item[1], self.entries[item[0]].feature_name),
        )[:top_k]
        matches = tuple(Match(self.entries[i].feature_name, self.entries[i].feature_type, score)
                        for i, score in ranked)
        note = "" if matches else "The catalog contains no candidate columns."
        return MatchResult(concept, matches, note=note)


def valid_feature_types() -> tuple[str, ...]:
    return FEATURE_TYPES


def dataset_path() -> Path:
    """The cohort CSV. **No fallback.**

    The previous version fell back to `outputs/dataset.csv` (a 41-column NHANES
    file) when this was unset, and silently built a 41-entry catalog. The matcher
    then works perfectly and the agent concludes the columns it wants are simply
    not in the cohort — nobody ever sees an error.
    """
    raw = os.environ.get("MEMSTARA_DATASET_PATH", "").strip()
    if not raw:
        raise RuntimeError(
            "MEMSTARA_DATASET_PATH is not set. There is no default: the fallback that "
            "used to live here silently built a 41-entry catalog from a different cohort."
        )
    p = Path(raw).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"MEMSTARA_DATASET_PATH points at {p}, which does not exist.")
    return p


def outcome_column() -> str:
    """The label column. Fails rather than defaulting.

    A literal here goes quietly wrong the first time the cohort changes.
    """
    raw = os.environ.get("MEMSTARA_OUTCOME_COLUMN", "").strip()
    if not raw:
        raise RuntimeError(
            "MEMSTARA_OUTCOME_COLUMN is not set. The catalog must know which column is "
            "the label so it can be excluded; guessing it is how a label reaches an agent."
        )
    return raw


def read_columns(csv_path: str | Path) -> list[str]:
    """Header only — the catalog is derived from column names, never from rows."""
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(f))
    return [c.strip() for c in header]


def build_run_config() -> RunConfig:
    return RunConfig()


_LOAD_RULES = object()


def current_fingerprint(run_config: RunConfig | None = None, *, rules=_LOAD_RULES) -> dict:
    """The identity of the catalog this environment would produce right now.

    The builder and the server call the same function, which is what makes the
    staleness guard meaningful rather than decorative.
    """
    run_config = run_config or build_run_config()
    path = dataset_path()
    return catalog_fingerprint(
        cohort_file=path,
        columns=read_columns(path),
        outcome_col=outcome_column(),
        schema_version=cfg_mod.SCHEMA_VERSION,
        builder_version=cfg_mod.CATALOG_BUILD_VERSION,
        embedding_model=run_config.embedding.model,
        embedding_revision=run_config.embedding.revision,
        rules=load_rules() if rules is _LOAD_RULES else rules,
    )


# Both controller code and the matcher service can enter here to obtain the matcher for the
# current catalog.
def get_matcher() -> Matcher:
    # Re-read policy on each request so an edited policy cannot reuse a stale singleton.
    rules = load_rules()
    fingerprint = current_fingerprint(rules=rules)
    import fcntl

    # Coordinate with automatic builders so multi-file publication is never read
    # halfway through. Cached matchers remain valid for their own fingerprint.
    with (cfg_mod.CATALOG_JSON.parent / ".matcher.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        return _get_matcher_cached(
            json.dumps(fingerprint, sort_keys=True), rules.model_dump_json() if rules is not None else None
        )


# For a worked input to _get_matcher_cached(), see
# test_runtime_rejects_excluded_entry_even_if_metadata_matches in
# ../../../tests/test_leakage_rules.py.
@lru_cache(maxsize=1)
def _get_matcher_cached(fingerprint_json, rules_json) -> Matcher:
    """Loaded once per process — the model (~420MB) and matrix cannot be re-read
    on every call."""
    from memstara.matcher.rules import RuleSet
    from memstara.matcher.catalog import meta_path

    rules = RuleSet.model_validate_json(rules_json) if rules_json is not None else None
    fingerprint = json.loads(fingerprint_json)
    # Legacy unstamped caches remain eligible only for policies with no exclusions.
    # An explicit empty policy cannot remove entries; activation verifies and stamps
    # the existing artifacts. Nonempty policies always require a matching stamp.
    metadata = meta_path(cfg_mod.CATALOG_JSON)
    if (rules is None or not rules.exclusions) and metadata.exists():
        if "leakage_rules_sha1" not in json.loads(metadata.read_text()):
            fingerprint.pop("leakage_rules_sha1", None)
    run_config = build_run_config()
    matcher = VerifiedMatcher.from_catalog(
        cfg_mod.CATALOG_JSON,
        encoder=sentence_transformer_encoder(run_config.embedding),
        config=run_config,
        fingerprint=fingerprint,
    )
    # Runtime backstop. The builder excluding the outcome is a guarantee that holds
    # at build time; this is an invariant that must also hold for a catalog someone
    # hand-edited or copied in from another build.
    if rules is not None and any(e.feature_name in rules.excluded for e in matcher.entries):
        raise RuntimeError("Catalog contains study-excluded features; rebuild the matcher cache")
    outcome = outcome_column()
    if any(e.feature_name == outcome for e in matcher.entries):
        raise RuntimeError(
            f"{cfg_mod.CATALOG_JSON.name} contains the outcome column {outcome!r}. "
            "Refusing to serve it: the matcher would hand the label to an agent as a "
            "feature. Rebuild: `python scripts/build_matcher_cache.py`."
        )
    log.info(
        "matcher ready: %d entries, policy=cosine_only_no_floor_v1, top_k=%d",
        len(matcher.entries),
        run_config.matcher.top_k,
    )
    return matcher
