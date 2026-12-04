# This test imports local code from ../../src/memstara/path_reporting.py and
# ../../src/memstara/mcp_servers/okf.py.
# Cases include "okf provenance matrix" and "discovery without outcome evidence".
# Some cases replace okf._bundle_root with test doubles; follow those substitutions when
# interpreting the assertions.
"""Trace known OKF sources through the hypothesis writer, matcher handoff and Explanation."""
import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from memstara import path_reporting
from memstara.mcp_servers import okf
from memstara.pipeline.hypothesis_exploration import explore
from memstara.pipeline.experiment_policy import freeze
from memstara.knowledge_sources.okf.okf_concept_origin import VERSION
from memstara.pipeline.question_isolation import VERSION as ISOLATED_INPUT

pytestmark = pytest.mark.integration

LITERATURE = "hiv-suppression/mental-health-substance-use/36541638_Lang"
OBSERVED = "addiction-kb/mechanisms/comorbidity/mp010-comorbidity-psychiatric"
PREDICTED = "addiction-kb/predictions/edges/diseaseassociateswithdisease-p9"
UNKNOWN = "addiction-kb/mechanisms/treatment-toxicity/mp004-treatment-toxicity-psychiatric/bipolar-disorder"
MIXED_DOCUMENT = "addiction-kb/predictions/metapaths/shared-pharmacology/pmp001-shared-pharmacology-psychiatric/bipolar-disorder"
MIXED_ROW = "synthetic/mixed-row"
FEATURE = "DX__F31.9__Bipolar disorder, unspecified"
SECOND_FEATURE = "DX__F90.9__ADHD (attention deficit hyperactivity disorder)"
CONCEPT = "Bipolar disorder"
# Real rows are identified by source-local table rank and independently expected status.
ROWS = {OBSERVED: ("4", "observed"), PREDICTED: ("1490", "predicted"),
        UNKNOWN: ("1", "unknown"), MIXED_DOCUMENT: ("1", "unknown"), MIXED_ROW: ("1", "mixed")}


@dataclass(frozen=True)
class Case:
    name: str
    origin: str
    cited: tuple = ()
    extra_read: tuple = ()
    action: str = "select"


CASES = [
    Case("literature_only", LITERATURE),
    Case("graph_text_only", PREDICTED),
    Case("observed_graph", OBSERVED, (OBSERVED,)),
    Case("predicted_graph", PREDICTED, (PREDICTED,)),
    Case("unknown_graph", UNKNOWN, (UNKNOWN,)),
    Case("mixed_document_unknown_row", MIXED_DOCUMENT, (MIXED_DOCUMENT,)),
    Case("synthetic_explicit_mixed", MIXED_ROW, (MIXED_ROW,)),
    Case("literature_plus_observed", LITERATURE, (OBSERVED,)),
    Case("literature_plus_predicted", LITERATURE, (PREDICTED,)),
    Case("literature_plus_unknown", LITERATURE, (UNKNOWN,)),
    Case("literature_plus_synthetic_mixed", LITERATURE, (MIXED_ROW,)),
    Case("multiple_path_types", LITERATURE, (OBSERVED, PREDICTED, UNKNOWN)),
    Case("read_without_citation", LITERATURE, extra_read=(PREDICTED,)),
    Case("reviewed_and_excluded", LITERATURE, extra_read=(PREDICTED,), action="exclude"),
    Case("two_concepts_share_column", LITERATURE, (PREDICTED,), action="shared_column"),
    Case("one_concept_multiple_columns", PREDICTED, (PREDICTED,), action="two_columns"),
    Case("no_match", PREDICTED, (PREDICTED,), action="no_match"),
    Case("candidate_not_selected", PREDICTED, (PREDICTED,), action="decline"),
    Case("invalid_path", LITERATURE, (PREDICTED,), action="invalid"),
]


def tool_call(name, arguments):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
async def test_okf_provenance_matrix(database, tmp_path, monkeypatch, case):
    corpus = os.environ.get("MEMSTARA_TEST_PREDICTION_OKF")
    if not corpus:
        pytest.skip("Use scripts/test_okf_provenance.sh to select experiment 31's source corpus")
    bundle = tmp_path / "okf"
    sources = list(dict.fromkeys([case.origin, *case.cited, *case.extra_read]))
    for source in sources:
        dest = bundle / (source + ".md")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source == MIXED_ROW:
            dest.write_text("---\ntype: Metapath Evidence\ntitle: Synthetic mixed row\n---\n"
                            "| # | path | evidence |\n|---|---|---|\n| 1 | Bipolar disorder | mixed |\n")
        else:
            dest.write_bytes((Path(corpus) / (source + ".md")).read_bytes())
    monkeypatch.setattr(okf, "_bundle_root", lambda: bundle)
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    plan = {"run_tag": "okf-matrix", "trials": 1, "y_column": "HIV_DETECTABLE", "config_hash": "test",
            "evaluation": {}, "feature_context": {"features": [{"column": FEATURE}]},
            "prompts": {"board/hypothesis_exploration:": {"system_prompt": "Trace source evidence."}},
            "hypothesis_policy": {"question_contract": "fixed_target_v1"},
            "question_input_policy": ISOLATED_INPUT, "question_concept_origin_policy": VERSION,
            "path_reporting_policy": path_reporting.VERSION}
    if case.action == "two_columns":
        plan["feature_context"]["features"].append({"column": SECOND_FEATURE})
    if case.name == "predicted_graph":
        plan["knowledge_hashes"] = {PREDICTED + ".md": "test"}
    freeze(plan, SimpleNamespace(hypothesis_mode="matcher_no_feedback"))
    if case.name == "predicted_graph":
        # Replay the prior, single-conversation protocol for this compatibility case.
        plan["hypothesis_policy"].pop("source_discovery")
        plan["hypothesis_policy"].pop("random_read")
        plan["hypothesis_policy"]["pre_search_overview"] = "three_sources_v1"
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    packets = {}
    expected_refs = []
    pending_proposal = None

    async def browse(name, args):
        assert name in {"okf_browse", "okf_search_link_predictions", "okf_source_overview"}
        return json.loads(getattr(okf, name)(**args))

    def reference(source):
        packet, doc = packets[source]
        rank, expected = ROWS[source]
        path, = [p for p in doc["visible_paths"] if p["row"].get("#", p["row"].get("overall rank")) == rank]
        assert path["status"] == expected
        return dict(source_id=source, packet_id=packet, path_id=path["path_id"], reason="Test the recorded relation")

    async def ask(scoped, messages):
        nonlocal pending_proposal
        previous = messages[-1]
        if previous["role"] == "user":
            if case.name == "predicted_graph":
                overview = json.loads(previous["content"])["okf_overview"]
                assert overview["predicted_edges"]["examples"][0]["source_id"] == PREDICTED
                assert not overview["literature"]["examples"]
            return tool_call("okf_browse", {"source_id": sources[0]})
        reply = json.loads(previous["content"])
        if "hits" in reply:
            assert case.name == "predicted_graph"
            assert any(hit["row"]["overall rank"] == ROWS[PREDICTED][0] for hit in reply["hits"])
            return tool_call("register_concepts", {"proposals": [pending_proposal]})
        if "documents" in reply:
            doc, = reply["documents"]
            packets[doc["id"]] = reply["packet_id"], doc
            if len(packets) < len(sources):
                return tool_call("okf_browse", {"source_id": sources[len(packets)]})
            packet, origin_doc = packets[case.origin]
            quote = next(line for line in origin_doc["text"].splitlines() if CONCEPT.lower() in line.lower())
            expected_refs.extend(reference(s) for s in case.cited)
            refs = list(expected_refs)
            excluded = []
            if case.action == "invalid":
                refs = [{**refs[0], "path_id": "absent-row"}]
            if case.action in {"exclude", "shared_column"} or case.name == "graph_text_only":
                ref = reference(PREDICTED)
                excluded = [{"packet_id": ref["packet_id"], "source_id": PREDICTED,
                             "path_ids": [ref["path_id"]], "reason": "Does not specify the measured diagnosis"}]
            origin = dict(concept=CONCEPT, packet_id=packet, source_id=case.origin, evidence_quote=quote,
                          path_citations=refs, path_review={"declaration": "reviewed" if refs or excluded
                                                           else "none_reviewed", "excluded": [] if refs else excluded})
            origins = [origin]
            if case.action == "shared_column":
                origins[0] = {**origin, "path_citations": [],
                              "path_review": {"declaration": "reviewed", "excluded": excluded}}
                # A second, narrower concept comes directly from the prediction row.
                other_packet, other_doc = packets[PREDICTED]
                second = "Bipolar disorder in partial remission"
                other_quote = next(l for l in other_doc["text"].splitlines() if second in l)
                origins.append({**origin, "concept": second, "source_id": PREDICTED,
                                "packet_id": other_packet, "evidence_quote": other_quote})
            proposal = {"predictor_concepts": [o["concept"] for o in origins], "concept_origins": origins,
                        "rationale": "Test provenance independently of predictive performance",
                        "source_ids": list(dict.fromkeys([case.origin, *case.cited])), "source_tags": ["diagnosis"]}
            pending_proposal = proposal
            return tool_call("register_concepts", {"proposals": [proposal]})
        if "registered" in reply:
            if case.name == "predicted_graph" and reply["rejected"]:
                assert "Search prediction edges" in reply["rejected"][0]["reason"]
                return tool_call("okf_search_link_predictions", {"query": "Bipolar disorder in partial remission"})
            if case.action == "invalid":
                assert not reply["registered"] and "path_id" in reply["rejected"][0]["reason"]
                return {"role": "assistant", "content": "INSUFFICIENT_EVIDENCE: invalid path reference"}
            if case.name == "read_without_citation" and reply["rejected"]:
                assert pending_proposal is not None
                assert "Assess a visible graph row" in reply["rejected"][0]["reason"]
                ref = reference(PREDICTED)
                pending_proposal["concept_origins"][0]["path_review"] = {
                    "declaration": "reviewed", "excluded": [{"packet_id": ref["packet_id"],
                    "source_id": PREDICTED, "path_ids": [ref["path_id"]],
                    "reason": "The relationship does not support the literature-derived concept."}]}
                corrected, pending_proposal = pending_proposal, None
                return tool_call("register_concepts", {"proposals": [corrected]})
            assert not reply["rejected"], reply
        assert reply["registered"][0]["concept_ids"]
        return {"role": "assistant", "content": "Done"}

    def score(concept, allowed):
        assert FEATURE in allowed and concept.lower().startswith("bipolar disorder")
        # Controlled match; the matrix tests provenance, not embedding performance.
        if case.action == "no_match":
            return {}
        return {FEATURE: 0.93, SECOND_FEATURE: 0.89} if case.action == "two_columns" else {FEATURE: 0.93}

    async def select(scoped, messages, *, tools):
        candidates = json.loads(messages[-1]["content"])["candidates"]
        assert candidates == ([FEATURE, SECOND_FEATURE] if case.action == "two_columns" else [FEATURE])
        return tool_call("submit_final_features", {"columns": [] if case.action == "decline" else candidates})

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, read_source=browse, score=score, select_features=select)
    records = await database.fetch("SELECT concept_id, concept_evidence FROM memstara_hypothesis_concepts ORDER BY concept_id")
    origins = [json.loads(r["concept_evidence"]) for r in records]
    matches = await database.fetch("SELECT concept_id, feature_name FROM memstara_hypothesis_feature_matches ORDER BY concept_id, feature_name")
    report = []
    disclosure = None
    if case.action == "invalid":
        assert not origins and not matches and task is None
    else:
        assert len(origins) == (2 if case.action == "shared_column" else 1)
        assert origins[0]["source_id"] == case.origin
        for o in origins:
            assert o["evidence_quote"] in packets[o["source_id"]][1]["text"]
            expected = [] if case.action == "shared_column" and o["concept"] == CONCEPT else expected_refs
            assert [(p["source_id"], p["path_id"], p["status"]) for p in o["path_citations"]] == [
                (ref["source_id"], ref["path_id"], ROWS[ref["source_id"]][1]) for ref in expected]
        if case.action == "exclude":
            assert origins[0]["path_review"]["excluded"][0]["source_id"] == PREDICTED
        expected_columns = [FEATURE, SECOND_FEATURE] if case.action == "two_columns" else [FEATURE]
        assert len(matches) == (0 if case.action == "no_match" else len(origins) * len(expected_columns))
        if case.action in {"no_match", "decline"}:
            assert task is None
        else:
            row = dict(await database.fetchrow("SELECT * FROM memstara_blackboard WHERE task_id=$1", task))
            assert json.loads(row["columns"]) == expected_columns
            mappings = json.loads(row["evaluation"])["feature_mapping"]
            assert {(m["concept_id"], m["column"]) for m in mappings} == {(r["concept_id"], col) for r in records for col in expected_columns}
            evidence = path_reporting.handoff(plan, row)["evidence"]
            assert sorted(evidence["concept_origins"], key=lambda o: o["concept"]) == sorted(origins, key=lambda o: o["concept"])
            disclosure = evidence["disclosure_required"]
            assert disclosure == any(ROWS[s][1] in {"predicted", "mixed"} for s in case.cited)
    for rec in records or [None]:
        o = json.loads(rec["concept_evidence"]) if rec else {}
        columns = [m["feature_name"] for m in matches if rec and m["concept_id"] == rec["concept_id"]]
        review = o.get("path_review", {})
        for column in columns or [""]:
            for path in o.get("path_citations") or [{}]:
                report.append(dict(
                    case=case.name, material="includes synthetic mixed row" if MIXED_ROW in sources else "actual OKF",
                    concept=o.get("concept"), origin_source=o.get("source_id"), quote=o.get("evidence_quote"),
                    matched_feature=column, selected_feature=column if task else "",
                    path_source=path.get("source_id"), path_id=path.get("path_id"), path_type=path.get("status"),
                    use_reason=path.get("reason"), review_status=review.get("status"),
                    offered_count=review.get("offered_count"), unconfirmed_count=review.get("unconfirmed_count"),
                    excluded=json.dumps(review.get("excluded", [])), disclosure_required=disclosure,
                    outcome="rejected" if not origins else "selected" if task else case.action,
                ))
    destination = os.environ.get("MEMSTARA_TEST_PROVENANCE_REPORT_DIR")
    if destination:
        with (Path(destination) / (case.name + ".csv")).open("w", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=report[0])
            writer.writeheader()
            writer.writerows(report)


@pytest.mark.parametrize("pooled", ["typed", "typed-unused", "typed-unresolved", "typed-final-decision", "followup", "no_hits", "incomplete", "each", "pooled", False],
                         ids=["typed-rows", "unused-row", "unresolved-row-handoff", "registration-after-missing-decisions", "search-and-open", "empty-searches", "incomplete", "one-per-source", "frozen-combined", "frozen-independent"])
async def test_discovery_without_outcome_evidence(database, tmp_path, monkeypatch, pooled):
    from memstara.knowledge_sources.okf import source_discovery
    from memstara.knowledge_sources.okf.okf_exploration import exploration_tools

    sources = {"literature": LITERATURE, "existing_graph": OBSERVED, "predicted_edges": PREDICTED}
    kinds = {"literature": "Literature Evidence", "existing_graph": "Metapath Evidence",
             "predicted_edges": "Predicted Edges"}
    bundle = tmp_path / "okf"
    for group, source in sources.items():
        document = bundle / (source + ".md")
        document.parent.mkdir(parents=True, exist_ok=True)
        body = f"{CONCEPT} appears here."
        if group == "existing_graph":
            body = f"| # | path | evidence |\n|---|---|---|\n| 1 | {CONCEPT} | observed |"
        if group == "predicted_edges":
            body = f"| rank | source | target |\n|---|---|---|\n| 1 | {CONCEPT} | Anxiety |"
        document.write_text(f"---\ntype: {kinds[group]}\ntitle: {group}\n---\n{body}\n")
    monkeypatch.setattr(okf, "_bundle_root", lambda: bundle)
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    plan = {"run_tag": "independent", "trials": 1, "y_column": "HIV_DETECTABLE", "config_hash": "test",
            "evaluation": {}, "feature_context": {"features": [{"column": FEATURE}]},
            "prompts": {"board/hypothesis_exploration:": {"system_prompt": "Discover candidate concepts."}},
            "hypothesis_policy": {"question_contract": "fixed_target_v1"},
            "knowledge_hashes": {src + ".md": "test" for src in sources.values()},
            "question_input_policy": ISOLATED_INPUT, "question_concept_origin_policy": VERSION}
    freeze(plan, SimpleNamespace())
    assert plan["hypothesis_policy"]["random_read"] == source_discovery.PER_SOURCE
    # This matrix replays the direct register_concepts protocol. Later policies add
    # separate row comparisons and a final extraction call with a different tool schema.
    for key in ("source_candidate_extraction", "existing_graph_review", "recover_graph_alternative",
                "prediction_leads", "prediction_lead_review"):
        plan["hypothesis_policy"].pop(key, None)
    typed = pooled in {"typed", "typed-unused", "typed-unresolved", "typed-final-decision"}
    followup = typed or pooled in {"followup", "no_hits", "incomplete"}
    if followup and not typed:
        plan["hypothesis_policy"]["source_followup"] = source_discovery.SEARCH_AND_OPEN
    if not followup:
        plan["hypothesis_policy"].pop("source_followup")
    if pooled == "pooled":
        plan["hypothesis_policy"].update(source_discovery=source_discovery.POOLED, random_read=source_discovery.POOLED)
    if not pooled:
        plan["hypothesis_policy"].update(source_discovery=source_discovery.VERSION, random_read=source_discovery.RANDOM_READ)
    received = set()
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))

    async def read(name, args):
        return json.loads(getattr(okf, name)(**args))

    async def ask(scoped, messages):
        group = scoped["_discovery_group"]
        names = {t["function"]["name"] for t in exploration_tools(scoped)}
        assert sum(m["role"] == "system" for m in messages) == 1
        if followup and len(messages) > 2:
            def batch(actions):
                calls = [tool_call(name, args)["tool_calls"][0] for name, args in actions]
                for i, call in enumerate(calls):
                    call["id"] = f"call-{len(messages)}-{i}"
                return {"role": "assistant", "content": "", "tool_calls": calls}

            last = messages[-1]
            done = {"role": "assistant", "content": "Done"}
            if typed and len(messages) == 4:
                assert "register_concepts" not in names
                return tool_call("register_concepts", {"proposals": []})
            if typed and last["role"] == "tool":
                reply = json.loads(last["content"])
                if "remaining" in reply:
                    assert reply["remaining"] == [{"collection": k, "pending_tool": n} for k, n in source_discovery.SEARCH.items()]
            if pooled == "typed-final-decision":
                if scoped.get("_registration_decision"):
                    assert names == {"register_concepts"}
                    packet = next(json.loads(m["content"]) for m in messages if m["role"] == "tool"
                                  and json.loads(m["content"]).get("documents", [{}])[0].get("evidence_unit") == "predicted_edge")
                    return tool_call("register_concepts", {"proposals": [{"concept": CONCEPT,
                        "source_id": PREDICTED, "packet_id": packet["packet_id"], "rationale": "Source only."}]}) if not any(
                        m["role"] == "tool" and json.loads(m["content"]).get("registered") for m in messages) else done
                if not scoped.get("_registration_gaps"):
                    return done
            if pooled == "incomplete":
                return done
            if last["role"] == "user":
                pending = json.loads(last["content"]).get("pending", [])
                if any(g.get("pending_tool") in source_discovery.SEARCH.values() for g in pending):
                    topic = [CONCEPT, "nomatchzz"] if typed else (CONCEPT if pooled == "followup" else "zznonexistentzz")
                    return batch([(name, {"query" if g == "predicted_edges" else "queries": topic})
                                  for g, name in source_discovery.SEARCH.items()])
                if any(g.get("pending_tool") in (*source_discovery.READ.values(), "okf_browse") for g in pending):
                    if typed:
                        assert "register_concepts" not in names
                    actions = []
                    for message in messages:
                        if message["role"] != "tool":
                            continue
                        reply = json.loads(message["content"])
                        if typed:
                            groups = reply.get("row_results", reply.get("results"))
                            if not groups:
                                continue
                            assert [q["query"] for q in groups] == [CONCEPT, "nomatchzz"]
                            hit = groups[0]["hits"][0]
                            source = hit.get("source_id") or hit["id"]
                            key = next(k for k, value in sources.items() if value == source)
                            args = {"source_id": source, "text_offset": hit.get("text_offset", 0)}
                            if key != "literature":
                                args["path_id"] = hit["path_id"]
                            actions.append((source_discovery.READ[key], args))
                            continue
                        if "results" in reply:
                            hit = reply["results"][0]["hits"][0]
                        elif "hits" in reply:
                            hit = reply["hits"][0]
                        else:
                            continue
                        actions.append(("okf_browse", {"source_id": hit.get("source_id") or hit["id"],
                                                       "text_offset": hit.get("text_offset", 0)}))
                    return batch(actions)
                if any(g.get("status") == "unreviewed" for g in pending):
                    if pooled == "typed-unresolved":
                        return done
                    packet = next(json.loads(m["content"])["packet_id"] for m in messages if m["role"]=="tool"
                                  and json.loads(m["content"]).get("documents", [{}])[0].get("evidence_unit")=="graph_path")
                    return tool_call("record_unused_row", {"packet_id": packet, "reason_code": "outside_research_scope",
                                                           "reason": "No relevant predictor."})
                return done
            if last["role"] == "tool" and "documents" in json.loads(last["content"]) and len(messages) > 4:
                if typed:
                    assert "register_concepts" in names
                entries = []
                for message in messages[-3:]:
                    packet = json.loads(message["content"])
                    doc, = packet["documents"]
                    if pooled in {"typed-unused", "typed-unresolved"} and doc["id"] == OBSERVED:
                        continue
                    entries.append({"concept": CONCEPT, "source_id": doc["id"], "packet_id": packet["packet_id"],
                                    "path_ids": [] if typed else [p["path_id"] for p in doc["visible_paths"]], "rationale": "Source only."})
                return tool_call("register_concepts", {"proposals": entries})
            return done
        if messages[-1]["role"] == "user":
            assert len(messages) == 2 and names == {"okf_read_random"}
            initial = json.loads(messages[-1]["content"])
            assert initial["collection"] == group and "overview" not in initial
            return tool_call("okf_read_random", {})
        searches = set(source_discovery.SEARCH.values()) if pooled else {source_discovery.SEARCH[group]}
        assert names == searches | {"okf_browse", "register_concepts", "okf_read_random"}
        reply = json.loads(messages[-1]["content"])
        if "documents" in reply:
            if pooled == "each":
                assert not received
                assert {item["collection"] for item in reply["random_draw"]["items"]} == set(sources)
                assert len(reply["documents"]) == reply["random_draw"]["returned"] == 3
                received.update(doc["id"] for doc in reply["documents"])
                return tool_call("register_concepts", {"proposals": [
                    {"concept": CONCEPT, "source_id": doc["id"], "packet_id": reply["packet_id"],
                     "path_ids": [p["path_id"] for p in doc["visible_paths"]], "rationale": "Source only."}
                    for doc in reply["documents"]]})
            doc, = reply["documents"]
            source = doc["id"]
            assert source not in received
            received.add(source)
            if pooled:
                assert group == "all" and reply["random_draw"]["requested"] == 1
                assert reply["random_draw"]["remaining"] == 3 - len(received)
            else:
                assert source == sources[group]
            return tool_call("register_concepts", {"proposals": [{"concept": CONCEPT, "source_id": source,
                "packet_id": reply["packet_id"], "path_ids": [p["path_id"] for p in doc["visible_paths"]],
                "rationale": "Outcome evidence is unavailable."}]})
        assert reply["registered"] and not reply["rejected"], reply
        if pooled and len(received) < 3:
            return tool_call("okf_read_random", {})
        return {"role": "assistant", "content": "Done"}

    async def select(scoped, messages, *, tools):
        assert json.loads(messages[-1]["content"])["candidates"] == [FEATURE]
        return tool_call("submit_final_features", {"columns": [FEATURE]})

    task = await explore(database, tmp_path, plan, 0, 0, ask=ask, read_source=read,
                         score=lambda concept, allowed: {FEATURE: 0.95}, select_features=select)
    if followup:
        record = await database.fetchrow("SELECT stop_reason, resume_state FROM memstara_hypothesis_explorations")
        progress = json.loads(record["resume_state"])["source_followup"]
        if pooled == "incomplete":
            assert task is None and record["stop_reason"] == "source_followup_incomplete"
            return
        assert all(entry["searched"] for entry in progress.values())
        if pooled == "no_hits":
            assert task is None and all(not entry["had_matches"] for entry in progress.values())
            return
        assert all(entry.get("opened") for entry in progress.values())
    assert task is not None
    row = await database.fetchrow("SELECT evaluation FROM memstara_blackboard WHERE task_id=$1", task)
    mapping = json.loads(row["evaluation"])["feature_mapping"]
    expected_groups = set(sources) - ({"existing_graph"} if pooled in {"typed-unused", "typed-unresolved"} else set())
    if pooled == "typed-final-decision":
        expected_groups = {"predicted_edges"}
    assert len(mapping) == len(expected_groups)
    assert {m["concept_origin"]["discovery_source"] for m in mapping} == expected_groups
    if typed:
        assert all(m["concept_origin"]["evidence_unit"] in {"literature_passage", "graph_path", "predicted_edge"}
                   for m in mapping)
        review, = progress["existing_graph"]["row_reviews"].values()
        if pooled == "typed":
            assert review["concept_ids"]
        elif pooled in {"typed-unresolved", "typed-final-decision"}:
            assert not review.get("unused_reason") and not review.get("concept_ids")
            assert json.loads(record["resume_state"])["source_results"]["all"]["unresolved_row_reviews"]
        else:
            assert review["reason_code"] == "outside_research_scope"
            assert review["unused_reason"] == "No relevant predictor."
    if not followup:
        assert all(m["concept_origin"]["read_method"] == "random_draw" for m in mapping)
    assert all(m["concept_origin"]["outcome_evidence_status"] == "not_established" for m in mapping)
    prediction, = [m["concept_origin"] for m in mapping if m["concept_origin"]["discovery_source"] == "predicted_edges"]
    assert [r["status"] for r in prediction["path_citations"]] == ["predicted"]
