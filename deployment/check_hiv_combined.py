# Local dependencies used here include ../src/memstara/corpus_skills.py and
# ../src/memstara/mcp_servers/okf.py.
"""Validate combined HIV inputs in the runtime image, without model calls."""
import json
import os
import tempfile
from pathlib import Path

from memstara import research_inputs
from memstara.corpus_skills import corpus_profile
from memstara.mcp_servers import okf


def main():
    deployment = Path(__file__).resolve().parent
    config = json.loads((deployment / "hiv-combined-research.json").read_text())
    root = Path(config["knowledge_path"])
    os.environ["AGENTIC_OKF_BUNDLE_DIR"] = str(root)
    os.environ.pop("MEMSTARA_OKF_FIELDS", None)
    os.environ.pop("MEMSTARA_RUN_CONFIG", None)
    assert corpus_profile() == "hiv", "Combined corpus must retain the HIV skill profile"
    docs, skipped = okf._load(root)
    assert not skipped, f"Unreadable documents: {skipped}"
    assert any(doc.address.startswith("addiction-kb/mechanisms/") for doc in docs)
    papers = [doc for doc in docs if doc.address.startswith("hiv-suppression/")
              and doc.path.name.split("_", 1)[0].isdigit()]
    literature = root / "HIV-Suppression-Literature"
    catalog = {
        (catalog_file.parent / json.loads(line)["file"]).relative_to(literature).as_posix()
        for catalog_file in literature.rglob("_catalog.jsonl")
        for line in catalog_file.read_text().splitlines()
    }
    assert catalog and {doc.path.relative_to(literature).as_posix() for doc in papers} == catalog
    result = json.loads(okf.okf_search("housing food insecurity stigma", domain="hiv-suppression"))
    assert not result.get("error"), result
    assert any(row.get("hits") for row in result.get("results", [])), "SDOH literature search returned no hits"
    read = json.loads(okf._read_documents("hiv-suppression/social-structural-determinants/36449782_Harp"))
    assert read.get("documents") and not read["documents"][0].get("error"), read
    with tempfile.TemporaryDirectory() as directory:
        Path(directory, "app-selection.json").write_bytes((deployment / "hiv-combined-selection.json").read_bytes())
        os.environ["MEMSTARA_INPUTS_DIR"] = directory
        checked = research_inputs.inspect(config)
        from memstara.pipeline.okf_concept_origin import VERSION
        plan = Path(directory, "config.json")
        plan.write_text(json.dumps({"run_tag": "combined-readiness", "question_concept_origin_policy": VERSION}))
        os.environ["MEMSTARA_RUN_CONFIG"] = str(plan)
        for domain in ("addiction-kb", "hiv-suppression"):
            page = json.loads(okf.okf_browse(0, domain=domain))
            assert page.get("packet_id") and page["documents"][0]["text"], page.get("error")
            print("Verified hypothesis source packet:", page["documents"][0]["id"])
    assert checked["input_checks_passed"], checked.get("issues")
    print(json.dumps({"input_checks_passed": True, "literature_papers": len(papers),
                      "readable_documents": len(docs), "fingerprint": checked["fingerprint"],
                      "model_calls": 0}, indent=2))


if __name__ == "__main__":
    main()
