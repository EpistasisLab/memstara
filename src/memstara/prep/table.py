"""Prepare a binary-outcome CSV using an explicitly selected column recipe."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

import pandas as pd

from memstara.paths import output_dir


def prepare(raw, recipe, top=8):
    target = recipe["target"]
    labels = recipe["labels"]
    if set(labels.values()) != {0, 1} or top < 0:
        raise ValueError("Supply both binary label mappings and a nonnegative category limit")
    rows = raw.loc[raw[target].astype("string").isin(labels)].copy()
    if minimum := recipe.get("minimum"):
        rows = rows.loc[pd.to_numeric(rows[minimum["column"]], errors="raise") >= minimum["value"]]
    if rows.empty:
        raise ValueError("No rows satisfy the study's label and inclusion criteria")
    data = rows.loc[:, recipe["keep"]].copy() if "keep" in recipe else rows.drop(columns=[target])
    data = data.drop(columns=recipe.get("exclude", []), errors="ignore")
    data = data.replace("", pd.NA)
    for column in recipe.get("numeric", []):
        data[column] = pd.to_numeric(data[column], errors="raise")
    if "max_missing" in recipe:
        limit = recipe["max_missing"]
        if not 0 <= limit <= 1:
            raise ValueError("max_missing must be between zero and one")
        data = data.loc[:, data.isna().mean() <= limit]
    for spec in recipe.get("lists", []):
        tokens = rows[spec["column"]].fillna("").astype(str).map(
            lambda value, separator=spec["separator"]: sorted({v.strip() for v in value.split(separator) if v.strip()})
        )
        values = {spec["count"]: tokens.map(len)}
        if prefix := spec.get("prefix"):
            frequency = Counter(value for row in tokens for value in row)
            for label, _ in frequency.most_common(top):
                slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40].rstrip("_")
                name = f"{prefix}_{slug}"
                if name in values:
                    raise ValueError(f"Derived labels collide on column {name!r}")
                values[name] = tokens.map(lambda row, label=label: int(label in row))
        for name, series in values.items():
            if name == target or name in data:
                raise ValueError(f"Derived column {name!r} already exists")
            data[name] = series
    data[target] = rows[target].astype("string").map(labels).astype(int)
    return data


def main(default_recipe=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, default=default_recipe, required=default_recipe is None)
    parser.add_argument("--source", "--raw", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--top", type=int, default=8)
    args = parser.parse_args()
    recipe = json.loads(args.recipe.read_text())
    source = args.source or (output_dir() / recipe["input"] if recipe.get("input") else None)
    if source is None:
        parser.error("Supply --source for this recipe")
    destination = args.out or output_dir() / recipe["output"]
    if destination.resolve() == source.resolve():
        parser.error("The prepared output must have a separate path from the original CSV")
    raw = pd.read_csv(source, dtype=str, keep_default_na=False, low_memory=False)
    data = prepare(raw, recipe, args.top)
    destination.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(destination, index=False)
    print(f"Saved {len(data)} rows and {len(data.columns)} columns to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
