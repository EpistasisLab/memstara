# For concrete inputs and expected outcomes, see
# ../../tests/test_link_prediction_concept_ratio.py.
# Local dependencies used here include feature_evidence.py.
"""Developer-only measurement of recorded AddictionKB prediction use in a result."""

import argparse
import json
from pathlib import Path

from memstara.feature_evidence import lookup


def _ratio(count, total):
    return {"numerator": count, "denominator": total, "percent": 100 * count / total if total else None}


def get_link_prediction_concept_ratio(evidence):
    """Count each registered concept once across the final features it matched."""
    groups = {}
    unmapped = []
    for feature, matches in evidence["features"].items():
        identified = False
        for match in matches:
            name = (match.get("concept") or "").strip()
            concept_id = match.get("concept_id")
            if concept_id is None and not name:
                continue
            identified = True
            # Older records can have labels without a registration ID.
            key = ("label", name.casefold()) if concept_id is None else ("id", concept_id)
            group = groups.setdefault(key, {
                "concept_id": concept_id, "concept": name, "features": [], "sources": [], "path_citations": [],
            })
            if feature not in group["features"]:
                group["features"].append(feature)
            source = match.get("source_id")
            if source:
                origin = {"source_id": source, "evidence_unit": match.get("evidence_unit"),
                          "evidence_quote": match.get("evidence_quote")}
                if origin not in group["sources"]:
                    group["sources"].append(origin)
            for citation in match.get("path_citations") or []:
                if citation not in group["path_citations"]:
                    group["path_citations"].append(citation)
        if not identified:
            unmapped.append(feature)

    confirmed = predicted = 0
    for group in groups.values():
        existing = any(
            source["evidence_quote"] and (
                source["evidence_unit"] == "literature_passage"
                or (source["evidence_unit"] == "document_text"
                    and source["source_id"].startswith("addiction-kb/")
                    and not source["source_id"].startswith("addiction-kb/predictions/"))
            )
            for source in group["sources"]
        )
        prediction = False
        for citation in group["path_citations"]:
            if (citation.get("validation") != "source_validated_declared_use"
                    or not citation.get("path_id") or not citation.get("source_id")):
                continue
            status = citation.get("status")
            if citation["source_id"].startswith("addiction-kb/") and status in {"predicted", "mixed"}:
                prediction = True
            if status in {"observed", "mixed"}:
                existing = True
        if prediction and existing:
            category = "mixed"
        elif prediction:
            category = "link_prediction_only"
        elif existing:
            category = "existing_only"
        else:
            category = "unconfirmed"
        group["category"] = category
        confirmed += int(existing or prediction)
        predicted += int(prediction)

    return {
        **{key: evidence[key] for key in ("run_tag", "trial", "result_id", "task_id")},
        "link_prediction_concept_ratio": _ratio(predicted, confirmed),
        "evidence_coverage": _ratio(confirmed, len(groups)),
        "features_without_identified_concept": unmapped,
        "concepts": list(groups.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="Run directory containing config.json and feature_evidence/")
    parser.add_argument("reference", help="Saved feature_evidence_reference for one result")
    args = parser.parse_args()
    config = json.loads((args.run_dir / "config.json").read_text())
    evidence = lookup(args.run_dir, config["run_tag"], args.reference)
    print(json.dumps(get_link_prediction_concept_ratio(evidence), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
