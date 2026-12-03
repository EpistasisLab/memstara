# To trace how this module is used, follow its import in env.py and prep/hiv.py.
# For concrete inputs and expected outcomes, see ../../tests/test_combinations.py and
# ../../tests/test_prompt_files.py.
"""Central paths for package resources, dependencies and generated artifacts."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

PACKAGE_ROOT = Path(__file__).resolve().parent

AGENT_GUIDANCE_DIR = PACKAGE_ROOT / "agent_guidance"

WORKSPACE_ROOT = REPO_ROOT.parent

MOTORO_ROOT = WORKSPACE_ROOT / "motoro"

DEFAULT_OUTPUT_DIR = REPO_ROOT / "outputs"

LOG_DIR = DEFAULT_OUTPUT_DIR / "logs"
RUNS_DIR = DEFAULT_OUTPUT_DIR / "runs"

ENV_FILES = (
    REPO_ROOT / ".env",
    MOTORO_ROOT / ".env",
)


def output_dir() -> Path:
    """Resolve the configured directory for generated artifacts at call time."""
    return Path(os.environ.get("MEMSTARA_OUTPUT_DIR", "").strip() or DEFAULT_OUTPUT_DIR).resolve()
