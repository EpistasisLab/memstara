# Local dependencies used here include ../src/memstara/pipeline/checkpoint.py and
# ../src/memstara/pipeline/feature_audit.py.
"""Refresh experiment CSVs without changing running pipeline code or checkpoints."""

import argparse
import asyncio
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from memstara.pipeline.checkpoint import atomic_json
from memstara.pipeline.feature_audit import generate_experiment

LOG = logging.getLogger("feature-audit-worker")


async def refresh(outputs):
    experiments = {}
    failures = []
    for config_path in sorted((outputs / "runs").glob("*/config.json")):
        try:
            config = json.loads(config_path.read_text())
            if config.get("pipeline_id"):
                experiments[config["pipeline_id"]] = config_path.parent
        except (OSError, ValueError, TypeError, AttributeError):
            failures.append(str(config_path.parent))
            LOG.exception("Cannot read saved execution configuration: %s", config_path.parent.name)
    results = {}
    for identity, root in experiments.items():
        try:
            result = await generate_experiment(root)
            results[identity] = {key: result.get(key) for key in
                                 ("status", "result_count", "mapping_rows", "updated_at")}
            LOG.info("Experiment %s: %s", identity, results[identity])
        except Exception:
            results[identity] = {"status": "failed"}
            LOG.exception("Experiment export failed: %s", identity)
    atomic_json(outputs / "experiment_feature_audits" / "worker_status.json", {
        "updated_at": datetime.now(UTC).isoformat(),
        "experiments": results,
        "unreadable_runs": failures,
        "scope": "Saved results only. An export can be complete while its experiment is still running.",
    })


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--outputs", type=Path, default=Path("/app/outputs"))
    args = parser.parse_args()
    if args.interval < 10:
        parser.error("Interval must be at least 10 seconds")
    os.environ.update(json.loads(Path("/settings/settings.json").read_text()))
    while True:
        await refresh(args.outputs)
        if args.once:
            return
        await asyncio.sleep(args.interval)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main())
