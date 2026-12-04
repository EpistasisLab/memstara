"""Generate a reproducible synthetic study from its table and document specification."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from memstara.paths import DEFAULT_OUTPUT_DIR

DEFAULT_RECIPE = Path(__file__).with_suffix(".json")


def build_dataset(n_rows, seed, recipe=None):
    if recipe is None:
        recipe = json.loads(DEFAULT_RECIPE.read_text())
    rng = np.random.default_rng(seed)
    draws = {"normal": rng.normal, "lognormal": rng.lognormal}
    frame = pd.DataFrame()
    for name, (distribution, loc, scale, low, high, decimals) in recipe["signals"].items():
        frame[name] = draws[distribution](loc, scale, n_rows).clip(low, high).round(decimals)
    for name, (mean, sd, low, high, decimals) in recipe["decoys"].items():
        frame[name] = rng.normal(mean, sd, n_rows).clip(low, high).round(decimals)
    for index in range(1, recipe["noise_columns"] + 1):
        frame[f"XVAR{index:03d}"] = rng.normal(0, 1, n_rows).round(3)
    logit = np.full(n_rows, recipe["intercept"], dtype=float)
    for name, weight in {**recipe["strong_weights"], **recipe["weak_weights"]}.items():
        logit += weight * (frame[name] - frame[name].mean()).div(frame[name].std())
    frame[recipe["target"]] = (rng.random(n_rows) < 1 / (1 + np.exp(-logit))).astype(int)
    return frame


def write_okf_bundle(okf_dir, stamp, recipe=None):
    if recipe is None:
        recipe = json.loads(DEFAULT_RECIPE.read_text())
    root = Path(okf_dir).resolve()
    for relative, template in recipe["documents"].items():
        path = (root / relative).resolve()
        if Path(relative).is_absolute() or not path.is_relative_to(root):
            raise ValueError("Document paths must be relative to the selected output directory")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template.replace("{{stamp}}", stamp), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, default=DEFAULT_RECIPE)
    parser.add_argument("--rows", type=int, default=1700)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--stamp", default="2026-08-10T00:00:00Z")
    args = parser.parse_args()
    recipe = json.loads(args.recipe.read_text())
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    dataset = DEFAULT_OUTPUT_DIR / "dataset.csv"
    root = DEFAULT_OUTPUT_DIR / "okf_synthetic_sample"
    frame = build_dataset(args.rows, args.seed, recipe)
    frame.to_csv(dataset, index=False)
    write_okf_bundle(root, args.stamp, recipe)
    print(f"Dataset: {dataset} ({len(frame)} rows, target {recipe['target']})")
    print(f"Research material: {root} ({len(recipe['documents'])} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
