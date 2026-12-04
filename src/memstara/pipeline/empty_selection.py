# To trace how this module is used, follow its import in hypothesis_exploration.py and
# final_feature_selection.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_empty_selection.py.
"""Link an empty final selection to its matched concepts without changing the model input."""

import json
import re

from memstara.pipeline.experiment_policy import MATCH_COSINE_MINIMUM

CATEGORIES = ("complementary_measurement", "outside_hypothesis", "insufficient_context", "other")


def label_comparison(concept, column):
    """Describe only literal name agreement; other pairs still require interpretation."""
    phrase = concept.split("(", 1)[0].strip()
    label = column.rsplit("__", 1)[-1].strip()
    if phrase.casefold() == label.casefold():
        return "same_label"
    words = re.findall(r"[A-Za-z]+", phrase)
    if len(words) >= 3 and label.isupper() and label == "".join(w[0].upper() for w in words):
        return "matches_initials"
    return "no_literal_agreement"


# This audit runs after an empty selection. It records the evidence available to explain the
# outcome.
async def audit(conn, exploration, notes=()):
    rows = await conn.fetch(
        """SELECT c.concept_id,c.concept_name,c.rationale,c.okf_evidence,
                  m.feature_name,m.cosine_similarity
           FROM memstara_hypothesis_concepts c
           LEFT JOIN memstara_hypothesis_feature_matches m ON m.concept_id=c.concept_id AND m.cosine_similarity >= $2
           WHERE c.exploration_id=$1 ORDER BY c.concept_id,m.cosine_similarity DESC,m.feature_name""",
        exploration, MATCH_COSINE_MINIMUM,
    )
    names = {r["feature_name"] for r in rows if r["feature_name"] is not None}
    reasons = {}
    invalid = []
    for note in notes if isinstance(notes, list) else []:
        if not isinstance(note, dict) or note.get("category") not in CATEGORIES or not isinstance(note.get("reason"), str):
            invalid.append(note)
            continue
        columns = note.get("columns")
        if (not isinstance(columns, list) or not columns or not note["reason"].strip()
                or any(not isinstance(c, str) or c not in names for c in columns)):
            invalid.append(note)
            continue
        for column in dict.fromkeys(columns):
            reasons.setdefault(column, []).append({"category": note["category"], "reason": note["reason"].strip()})

    concepts = {}
    for row in rows:
        evidence = row["okf_evidence"] or {}
        if isinstance(evidence, str):
            evidence = json.loads(evidence)
        concept = concepts.setdefault(row["concept_id"], {
            "concept_id": row["concept_id"], "concept": row["concept_name"], "proposal_rationale": row["rationale"],
            "origin": evidence, "matches": [],
        })
        if row["feature_name"] is not None:
            concept["matches"].append({"column": row["feature_name"], "similarity": row["cosine_similarity"],
                                       "label_comparison": label_comparison(row["concept_name"], row["feature_name"])})
    return {"concepts": list(concepts.values()), "candidate_exclusion_reasons": reasons,
            "without_individual_reason": sorted(names - reasons.keys()), "invalid_notes": invalid}
