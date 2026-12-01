"""Live hypothesis provenance probe. Run in a dedicated worker with a disposable test DB."""
import asyncio
import csv
import json
import os
import shutil
import sys
from pathlib import Path

import asyncpg

SKILL = "addiction-psychiatric-substance-use-v2-AI"
PAPER = "hiv-suppression/mental-health-substance-use/36541638_Lang"
PRED = "addiction-kb/predictions/edges/diseaseassociateswithdisease-p9"
OBS = "addiction-kb/mechanisms/comorbidity/mp010-comorbidity-psychiatric"
UNK = "addiction-kb/mechanisms/treatment-toxicity/mp004-treatment-toxicity-psychiatric/bipolar-disorder"
DOC_MIX = "addiction-kb/predictions/metapaths/shared-pharmacology/pmp001-shared-pharmacology-psychiatric/bipolar-disorder"
CASES = {"free": [], "literature": [PAPER], "observed": [OBS], "predicted": [PRED],
         "unknown": [UNK], "mixed_document": [DOC_MIX], "combined": [PAPER, PRED]}
TOOLS = ("okf_read_random", "okf_source_overview", "okf_search", "okf_list_domains", "okf_browse", "okf_search_prediction_edges",
         "okf_search_literature", "okf_search_addiction_kb", "okf_search_link_predictions")


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    tmp.replace(path)


async def main():
    case, directory, source_config = sys.argv[1:]
    if case not in CASES:
        raise ValueError(f"Unknown test condition: {case}")
    root = Path(directory)
    plan = json.loads(Path(source_config).read_text())
    dsn = os.environ["OKF_PROBE_TEST_DSN"]
    if not dsn.startswith("postgresql://runner@/memstara_test?host=/live-pg&"):
        raise ValueError("Expected isolated test database socket")
    os.environ.update(json.loads(Path("/settings/settings.json").read_text()))
    from memstara.model_connections import execution_environment
    argv = json.loads(Path(source_config).with_name("resume_arguments.json").read_text())
    os.environ.update(execution_environment(argv.get("model_connection_id", "")))
    research = Path(plan["research_profile"]["root"])
    scratch = root.parent / "matcher"
    scratch.mkdir(exist_ok=True)
    for f in (research / "derived").glob("matcher_catalog*"):
        if not (scratch / f.name).exists():
            shutil.copyfile(f, scratch / f.name)
    os.environ.update(MEMSTARA_DATABASE_URL=dsn, MEMSTARA_OUTPUT_DIR=str(scratch),
                      MEMSTARA_OUTCOME_COLUMN=plan["y_column"], MEMSTARA_DATASET_PATH=str(research/"dataset.csv"),
                      MEMSTARA_LEAKAGE_RULES_PATH=str(research/"matcher_rules.json"),
                      OMP_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
    corpus = Path(plan["knowledge_path"])
    root.mkdir(exist_ok=True)
    tag = "probe_" + case
    sources = CASES[case]
    if sources:
        selected = root / "okf"
        for name in sources:
            rel = Path(name + ".md")
            (selected / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(corpus / rel, selected / rel)
        corpus = selected
    os.environ["AGENTIC_OKF_BUNDLE_DIR"] = str(corpus)
    from memstara import blackboard, path_reporting
    from memstara.pipeline.blind_exploration import explore
    from memstara.pipeline.concept_path_review import VERSION
    from memstara.mcp_servers import okf

    plan.update(run_tag=tag, trials=1, knowledge_path=str(corpus))
    plan["books"]["hypothesis"] = [SKILL]
    plan["hypothesis_policy"]["concept_path_review"] = VERSION
    plan["hypothesis_policy"]["source_specific_search"] = True
    plan["hypothesis_policy"]["pre_search_overview"] = "three_sources_v1"
    from memstara.pipeline import source_discovery
    plan["hypothesis_policy"]["random_read"] = source_discovery.PER_SOURCE
    plan["hypothesis_policy"]["source_discovery"] = source_discovery.PER_SOURCE
    plan["hypothesis_policy"]["prediction_edge_search"] = True
    plan["hypothesis_policy"]["prediction_edge_review"] = "search_and_review_v1"
    # The source set varies; no concept, path or predictor is prescribed.
    if sources:
        definition = plan["prompts"]["board/blind_exploration:" + SKILL]
        definition["system_prompt"] += ("\nThis test input contains only the OKF source IDs listed below. "
            "Browse the supplied sources before proposing. Decide for yourself which concepts and paths "
            "to use, if any. You may abstain.\n" + "\n".join(sources))
    config = root / "config.json"
    write(config, plan)
    os.environ["MEMSTARA_RUN_CONFIG"] = str(config)
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(blackboard.SCHEMA)
        async def read(name, args):
            if name not in TOOLS:
                raise ValueError("Invalid OKF tool")
            return json.loads(getattr(okf, name)(**args))
        print("START", case, flush=True)
        reasons = {}
        task = await explore(conn, root, plan, 0, 0, read_okf=read, no_task_reasons=reasons)
        exp = await conn.fetchrow("select * from memstara_hypothesis_explorations where run_tag=$1", tag)
        records = await conn.fetch("select * from memstara_hypothesis_concepts where exploration_id=$1 order by concept_id", exp["exploration_id"])
        matches = await conn.fetch("""select m.* from memstara_hypothesis_feature_matches m
              join memstara_hypothesis_concepts c using(concept_id) where c.exploration_id=$1""", exp["exploration_id"])
        selected = set()
        handoff = {}
        if task:
            row = dict(await conn.fetchrow("select * from memstara_blackboard where task_id=$1", task))
            handoff = path_reporting.handoff(plan, row)
            selected = set(json.loads(row["columns"]))
            write(root / "explanation-input.json", handoff)
            maps = json.loads(row["evaluation"])["feature_mapping"]
            assert {(m["concept_id"],m["column"]) for m in maps} == {
                (m["concept_id"],m["feature_name"]) for m in matches if m["feature_name"] in selected}
            assert {m["concept_id"]:m["concept_origin"] for m in maps} == {
                c["concept_id"]:json.loads(c["okf_evidence"]) for c in records if any(
                    m["concept_id"]==c["concept_id"] and m["feature_name"] in selected for m in matches)}
            assert sorted(handoff["evidence"].get("concept_origins", []),key=str) == sorted(
                {m["concept_id"]:m["concept_origin"] for m in maps}.values(),key=str)
        types = set()
        with (root / "mappings.csv").open("w",newline="") as stream:
            w=csv.writer(stream);w.writerow(["concept_id","concept","origin_document","quote","candidate","cosine",
                "selected","path_source","path_id","path_status","use_reason","review_declaration","excluded","offered_count","unconfirmed_count","discovery_source","outcome_evidence_status"])
            for c in records:
                o=json.loads(c["okf_evidence"]);review=o.get("path_review", {})
                for p in o["path_citations"] or [{}]:
                    types.add(p.get("status","text_only"))
                    for m in [m for m in matches if m["concept_id"]==c["concept_id"]] or [{}]:
                        w.writerow([c["concept_id"],c["concept_name"],o["source_id"],o["evidence_quote"],
                             m.get("feature_name"),m.get("cosine_similarity"),m.get("feature_name") in selected,
                             p.get("source_id"),p.get("path_id"),p.get("status"),p.get("reason"),review.get("status"),
                             json.dumps(review.get("excluded", [])),review.get("offered_count"),review.get("unconfirmed_count"),
                             o.get("discovery_source"),o.get("outcome_evidence_status")])
        state = json.loads(exp["resume_state"])
        write(root/"source-results.json", state.get("source_results", {}))
        transcript = state["messages"]
        write(root/"first-turn.json", {"input": json.loads(transcript[1]["content"]),
                                      "response": {k: v for k, v in transcript[2].items() if k != "usage_record"}})
        audit = []
        for message in transcript:
            if message["role"] == "assistant":
                for call in message.get("tool_calls", []):
                    audit.append({"tool": call["function"]["name"]})
            if message["role"] == "tool":
                result = json.loads(message["content"])
                if result.get("rejected") or result.get("error"):
                    audit.append({"issue": result.get("rejected") or result.get("error")})
                if "query" in result and "hits" in result:
                    audit.append({"query": result["query"], "total": result["total"]})
                if "documents" in result:
                    audit.append({"opened": [d["id"] for d in result["documents"] if not d.get("error")]})
        write(root/"prediction-search-audit.json", audit)
        write(root/"last-agent-message.json", {"text": transcript[-1].get("content", "")})
        info=dict(case=case,concepts=len(records),matches=len(matches),selected=len(selected),types=sorted(types),
                  disclosure=handoff.get("evidence",{}).get("disclosure_required"),stop=exp["stop_reason"],
                  model_turns=exp["model_turns"])
        write(root/"result.json",info)
        print("RESULT",json.dumps(info),flush=True)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
