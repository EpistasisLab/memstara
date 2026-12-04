"""Check registered research inputs and optional reader-specific examples without model calls."""
import argparse
import json
import os
import tempfile
from pathlib import Path

from memstara import research_inputs
from memstara.corpus_skills import corpus_profile
from memstara.knowledge_sources.exploration_sources import provider_for, source_mode


def main(recipe):
    settings = json.loads(recipe.read_text())
    config = json.loads((recipe.parent / settings["research"]).read_text())
    reader = provider_for(config)
    if reader.external:
        os.environ[reader.bundle_env] = config["knowledge_path"]
    os.environ.pop("MEMSTARA_RUN_CONFIG", None)
    with tempfile.TemporaryDirectory() as directory:
        if settings.get("selection"):
            Path(directory, "app-selection.json").write_bytes((recipe.parent / settings["selection"]).read_bytes())
        os.environ["MEMSTARA_INPUTS_DIR"] = directory
        checked = research_inputs.inspect(config)
        if not checked["input_checks_passed"]:
            raise ValueError(checked.get("issues"))
        expected = settings.get("expected_skill_profile")
        if expected and corpus_profile(checked, knowledge_mode=source_mode(config)) != expected:
            raise ValueError("Source did not resolve to the configured skill profile")
        extra = {}
        if settings.get("reader_checks"):
            extra = reader.verify_examples(Path(config["knowledge_path"]), settings["reader_checks"], Path(directory))
    print(json.dumps({"input_checks_passed": True, "fingerprint": checked["fingerprint"],
                      "model_calls": 0, **extra}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, default=Path(__file__).with_suffix(".json"))
    main(parser.parse_args().recipe)
