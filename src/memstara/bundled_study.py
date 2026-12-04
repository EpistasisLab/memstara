# To trace how this module is used, follow its import in dataset_upload.py and
# startup_research.py.
# For concrete inputs and expected outcomes, see ../../tests/test_csv_only_check.py.
"""Create an explicit complete-case installation demo without modifying donor data."""

import csv
import hashlib
import json
from pathlib import Path

from memstara.paths import REPO_ROOT


def recipe_for(root=REPO_ROOT):
    path = Path(root) / "examples/bundled-study.json"
    return json.loads(path.read_text()) if path.is_file() else None


MISSING = {"", "?", "na", "nan", "null", "none", "n/a"}


def prepare(source, corpus, destination, recipe):
    features = recipe["features"]
    target = recipe["research"]["target"]["column"]
    labels = {recipe["research"]["target"][key] for key in ("positive_label", "negative_label")}
    source, corpus, destination = Path(source).resolve(), Path(corpus).resolve(), Path(destination).resolve()
    if destination.exists():
        raise ValueError("Destination exists; choose a new directory to preserve prior evidence")
    original = source.read_bytes()
    sha = hashlib.sha256(original).hexdigest()
    kept, dropped, total = [], 0, 0
    with source.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not set((*features, target)).issubset(reader.fieldnames or []):
            raise ValueError("Required documented demo columns are missing")
        for row in reader:
            total += 1
            if row[target] not in labels:
                raise ValueError("Target labels must match the study definition; source unchanged")
            if any(row[k].strip().lower() in MISSING for k in features):
                dropped += 1
                continue
            kept.append({k: row[k] for k in (*features, target)})
    if not kept or {r[target] for r in kept} != labels:
        raise ValueError("The demo requires both target classes after complete-case selection")
    if hashlib.sha256(source.read_bytes()).hexdigest() != sha:
        raise ValueError("Source changed during preparation")
    destination.mkdir(parents=True)
    csv_path = destination / "dataset.csv"
    with csv_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[*features, target])
        writer.writeheader()
        writer.writerows(kept)
    config = {**recipe["research"], "dataset_path": str(csv_path), "knowledge_path": str(corpus)}
    (destination / "research.json").write_text(json.dumps(config, indent=2) + "\n")
    evidence = {
        "source_sha256": sha,
        "derived_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
        "source_rows": total,
        "retained_rows": len(kept),
        "excluded_rows": dropped,
        "features": features,
        "policy": "complete cases on the configured predictors; no imputation",
        "purpose": "installation acceptance, not clinical validation",
        "limitations": "Complete-case selection may bias the sample; endpoint timing is unverified.",
    }
    (destination / "preparation.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return evidence
