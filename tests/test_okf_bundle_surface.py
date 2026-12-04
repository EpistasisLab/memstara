# This test imports local code from ../src/memstara/path_inventory.py and
# ../src/memstara/path_reporting.py.
# Cases include "nested bundle loads and is addressable" and "graph search paginates different
# schemas without losing rows".
# Some cases replace okf._bundle_root and okf._idf with test doubles; follow those substitutions
# when interpreting the assertions.
"""Exercise the real OKF reader with a synthetic nested bundle, no cohort data."""
import json

import pytest

pytest.importorskip("motoro.mcp_servers.okf")
from memstara.mcp_servers import okf


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    for relative, branch in [("alpha/deep/one.md", "a"), ("beta/two.md", "b")]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\ntitle: Synthetic finding\nbranch: {branch}\n---\n## Evidence\nSynthetic only.\n")
    monkeypatch.setattr(okf, "_bundle_root", lambda: tmp_path)
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    return tmp_path


def test_nested_bundle_loads_and_is_addressable(bundle):
    result = json.loads(okf.okf_list_domains())
    assert result["total"] == 2
    assert {d["slug"]: d["documents"] for d in result["domains"]} == {"alpha": 1, "beta": 1}
    result = json.loads(okf.okf_read("alpha/deep/one"))
    assert "Synthetic only." in json.dumps(result)
    assert '"error"' not in json.dumps(result)


def test_nested_evidence_edits_invalidate_cache(bundle):
    assert "Synthetic only." in okf._read_documents("alpha/deep/one")
    path = bundle / "alpha/deep/one.md"
    path.write_text("---\ntitle: Updated nested evidence\n---\nNew evidence text.\n")
    assert "New evidence text." in okf._read_documents("alpha/deep/one")


@pytest.mark.parametrize(("folder", "slug"), [
    ("Addiction-KB-MetaPath", "addiction-kb"),
    ("Addiction KB MetaPath", "addiction-kb"),
    ("HIV-Suppression-Literature", "hiv-suppression"),
    ("HIV Suppression Literature", "hiv-suppression"),
])
def test_renamed_hiv_folders_preserve_citations_and_domain_titles(bundle, folder, slug):
    (bundle / "alpha").rename(bundle / slug)
    (bundle / slug / "index.md").write_text("---\ntitle: Domain title\n---\n")
    ref = f"{slug}/deep/one"
    before = json.loads(okf._read_documents(ref))["documents"]
    (bundle / slug).rename(bundle / folder)
    assert json.loads(okf._read_documents(ref))["documents"] == before
    assert {"slug": slug, "title": "Domain title", "documents": 1} in json.loads(okf.okf_list_domains())["domains"]


def test_domains_respect_same_lock_as_reader(bundle, monkeypatch):
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")
    result = json.loads(okf.okf_list_domains())
    assert result["total"] == 1
    assert [d["slug"] for d in result["domains"]] == ["alpha"]
    assert "outside" in okf.okf_read("beta/two")


def test_invalid_lock_is_an_error_not_an_unconfined_count(bundle, monkeypatch):
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "invalid")
    assert "error" in json.loads(okf.okf_list_domains())


@pytest.mark.parametrize('lock', ['', 'branch=a', 'branch=b', 'branch=absent'])
def test_reader_resolves_duplicate_names_within_locked_branch(bundle, monkeypatch, lock):
    (bundle / 'beta/one.md').write_text(
        '---\ntitle: Other finding\nbranch: b\n---\nOther evidence.\n')
    if lock:
        monkeypatch.setenv('MEMSTARA_OKF_FIELDS', lock)
    row = json.loads(okf._read_documents('one'))['documents'][0]
    if not lock:
        assert row['error'] == 'ambiguous'
        assert set(row['candidates']) == {'alpha/deep/one', 'beta/one'}
    elif lock == 'branch=absent':
        assert 'outside' in row['error']
        assert 'candidates' not in row
    else:
        assert 'error' not in row
        assert row['id'] == ('alpha/deep/one' if lock == 'branch=a' else 'beta/one')


def test_reader_ambiguity_lists_only_accessible_candidates(bundle, monkeypatch):
    for relative, branch in [('alpha/one.md', 'a'), ('beta/one.md', 'b')]:
        (bundle / relative).write_text(
            f'---\ntitle: Duplicate\nbranch: {branch}\n---\nSynthetic.\n')
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'branch=a')
    row = json.loads(okf._read_documents('one'))['documents'][0]
    assert row['error'] == 'ambiguous'
    assert set(row['candidates']) == {'alpha/one', 'alpha/deep/one'}


def test_search_domain_suggestions_remain_inside_locked_branch(bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'branch=a')
    result = json.loads(okf.okf_search('synthetic', domain='missing-domain'))
    assert result['domains'] == ['alpha']


def test_invalid_lock_is_checked_before_domain_suggestions(bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'invalid')
    result = json.loads(okf.okf_search('synthetic', domain='missing-domain'))
    assert 'not a filter' in result['error']
    assert 'domains' not in result


def test_empty_search_filter_suggestions_remain_inside_locked_branch(bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'branch=a')
    result = json.loads(okf.okf_search('synthetic', tags='absent-tag'))
    assert result['values']['branch'] == ['a']


def test_failed_read_is_saved_outside_trace_files(bundle, monkeypatch):
    config = bundle / "run-config.json"
    config.write_text("{}")
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    response = okf.okf_read("alpha/deep/one,absent-document")
    assert "no document answers" in response
    event = json.loads((bundle / "knowledge_reads.jsonl").read_text())
    assert [row["status"] for row in event["results"]] == ["read", "failed"]
    assert event["results"][1]["ref"] == "absent-document"
    assert "Synthetic only." not in json.dumps(event)


def test_audit_failure_is_not_silently_hidden(bundle, monkeypatch):
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(bundle / "missing-directory" / "config.json"))
    assert "audit_error" in json.loads(okf.okf_read("alpha/deep/one"))


def test_auto_section_reads_kg_instances_instead_of_nonexistent_bottom_line(bundle):
    path = bundle / 'alpha' / 'kg.md'
    path.write_text('---\ntitle: KG example\n---\n# Metapath\nSYMPTOMMANIFESTATIONOFDISEASE\n'
                    '# Evidence — OBSERVED\nObserved support.\n# Instances\nDelirium → clinical entity\n')
    result = json.loads(okf._read_documents('kg', section='auto'))
    row = result['documents'][0] if 'documents' in result else result['results'][0]
    assert row['section'] == 'Instances'
    assert 'Delirium' in row['text']
    assert 'SYMPTOMMANIFESTATIONOFDISEASE' not in row['text']
    assert 'Evidence — OBSERVED' in row['sections']


def test_auto_section_preserves_literature_and_whole_body_fallback(bundle):
    (bundle / 'alpha' / 'paper.md').write_text('---\ntitle: Paper\n---\n# Bottom line\nConclusion.\n')
    assert 'Conclusion.' in okf._read_documents('paper', section='auto')
    assert 'Synthetic only.' in okf._read_documents('alpha/deep/one', section='auto')


@pytest.fixture
def classified_bundle(bundle):
    (bundle / 'alpha/deep/one.md').write_text(
        '---\ntitle: HIV synthetic finding\nterminus_kind: psychiatric\n'
        'mechanism_family: comorbidity\n---\nSynthetic.\n')
    (bundle / 'beta/two.md').write_text(
        '---\ntitle: HIV synthetic finding\nterminus_kind: sud\nmechanism_family: toxicity\n---\nSynthetic.\n')
    return bundle


def test_invalid_filter_never_reaches_scoring(classified_bundle, monkeypatch):
    def forbidden(_):
        pytest.fail('Invalid filters must be rejected before search scoring')
    monkeypatch.setattr(okf, '_idf', forbidden)
    for kwargs in ({'fields': 'terminus_kind=hiv'}, {'filters': {'terminus_kind': 'hiv'}}):
        result = json.loads(okf.okf_search('HIV', **kwargs))
        assert result['code'] == 'invalid_filter'
        assert result['searched'] == 0
        assert result['values']['terminus_kind'] == ['psychiatric', 'sud']
        assert result['requested_filters'] == {'terminus_kind': 'hiv'}


def test_topic_search_correction_and_legacy_equivalence(classified_bundle):
    assert json.loads(okf.okf_search('HIV'))['searched'] == 2
    selected = json.loads(okf.okf_search('HIV', filters={'terminus_kind': 'sud'}))
    assert selected == json.loads(okf.okf_search('HIV', fields='terminus_kind=sud'))
    assert selected['searched'] == 1
    assert selected['applied_filters'] == {'terminus_kind': 'sud'}
    assert 'error' in json.loads(okf.okf_search('HIV', fields='terminus_kind=sud',
                                              filters={'terminus_kind': 'psychiatric'}))


def test_choices_and_search_respect_lock(classified_bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'terminus_kind=sud')
    choices = json.loads(okf.okf_list_domains())['filter_options']
    assert choices == {'terminus_kind': ['sud'], 'mechanism_family': ['toxicity']}
    assert 'error' in json.loads(okf.okf_search('HIV', filters={'terminus_kind': 'psychiatric'}))
    assert json.loads(okf.okf_search('HIV'))['searched'] == 1
    result = json.loads(okf.okf_search('HIV', filters={'mechanism_family': 'comorbidity'}))
    assert result['code'] == 'invalid_filter'
    assert result['values'] == {'mechanism_family': ['toxicity']}


def test_valid_values_with_empty_intersection_do_not_broaden(classified_bundle):
    result = json.loads(okf.okf_search('HIV', filters={
        'terminus_kind': 'sud', 'mechanism_family': 'comorbidity'}))
    assert 'error' in result
    assert 'results' not in result


def test_model_schema_uses_bundle_choices_and_rejects_invention(classified_bundle):
    import asyncio
    from mcp.server.fastmcp.exceptions import ToolError

    okf.register_search_schema()

    async def check():
        tool = next(t for t in await okf.mcp.list_tools() if t.name == 'okf_search')
        schema = tool.inputSchema
        assert schema['properties']['fields']['const'] == ''
        assert 'filters' in schema['properties']
        encoded = json.dumps(schema)
        assert 'psychiatric' in encoded and 'sud' in encoded
        assert '"hiv"' not in encoded
        with pytest.raises(ToolError):
            await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'filters': {'terminus_kind': 'hiv'}})
        with pytest.raises(ToolError):
            await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'filters': {'unknown': 'sud'}})
        with pytest.raises(ToolError):
            await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'fields': 'terminus_kind=hiv'})
        response = await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'filters': {'terminus_kind': 'sud'}})
        assert 'applied_filters' in str(response)
    asyncio.run(check())


def test_schema_without_classifications_allows_unfiltered_search(bundle):
    import asyncio
    okf.register_search_schema()
    async def check():
        result = await okf.mcp.call_tool('okf_search', {'queries': 'Synthetic'})
        assert 'searched' in str(result)
    asyncio.run(check())


def test_source_first_browse_is_paged_and_has_no_concept_query(bundle, monkeypatch):
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION, validate
    config=bundle/'config.json'
    plan={'run_tag':'run','question_concept_origin_policy':VERSION}
    config.write_text(json.dumps(plan));monkeypatch.setenv('MEMSTARA_RUN_CONFIG',str(config))
    result=json.loads(okf.okf_browse(0))
    assert [d['id'] for d in result['documents']]==['alpha/deep/one','beta/two']
    assert result['ordering']=='source_id_not_relevance'
    item={'origin_wave':0,'predictor_concepts':['Synthetic'],'source_ids':['alpha/deep/one'],
          'concept_origins':[{'concept':'Synthetic','packet_id':result['packet_id'],'source_id':'alpha/deep/one','evidence_quote':'Synthetic only.'}]}
    assert validate(item,plan)[0]['source_text_sha256']
    assert json.loads(okf.okf_browse(0,domain='invented concept'))['error']
    assert json.loads(okf.okf_browse(0,offset=2))['documents']==[]
    assert json.loads(okf.okf_browse(0,text_offset=3))['documents'][0]['text_offset']==3
    plan['no_knowledge_condition']=True;config.write_text(json.dumps(plan))
    assert 'error' in json.loads(okf.okf_browse(0))


def test_hypothesis_topic_search_to_citable_read(bundle, monkeypatch, tmp_path):
    import asyncio
    from memstara.knowledge_sources.okf.okf_exploration import dispatch
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION, validate

    plan = {"run_tag": "search-test", "question_concept_origin_policy": VERSION,
            "hypothesis_policy": {"okf_topic_search": True}}
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")

    async def read(name, arguments):
        return json.loads(getattr(okf, name)(**arguments))

    def invoke(name, arguments, settings=plan):
        return asyncio.run(dispatch(None, {}, settings, 0, name, arguments, read))

    hits = invoke("okf_search", {"queries": "synthetic", "domain": "alpha"})
    assert "packet_id" not in hits
    source = hits["results"][0]["hits"][0]["id"]
    assert source == "alpha/deep/one"
    packet = invoke("okf_browse", {"source_id": source})
    doc, = packet["documents"]
    assert doc["id"] == source and "Synthetic only." in doc["text"]
    origin = dict(concept="Synthetic", evidence_quote="Synthetic only.", source_id=source, packet_id=packet["packet_id"])
    assert validate(dict(origin_wave=0, predictor_concepts=["Synthetic"], concept_origins=[origin], source_ids=[source]), plan)[0]["source_id"] == source
    for ref in ["beta/two", "../beta/two", "/etc/passwd", "missing"]:
        assert "packet_id" not in invoke("okf_browse", {"source_id": ref})
    assert "error" in invoke("okf_search", {"queries": "synthetic"}, {})
    assert "error" in invoke("okf_browse", {"source_id": source}, {})


def test_proposal_path_citations_from_real_browse_to_report(bundle, monkeypatch):
    from memstara import path_reporting
    from memstara.knowledge_sources.okf.source_audit import proposal_path_candidates
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION, validate

    plan = {"run_tag": "citation-test", "question_concept_origin_policy": VERSION,
            "path_reporting_policy": path_reporting.VERSION,
            "hypothesis_policy": {"okf_topic_search": True, "concept_path_citations": True}}
    config = bundle / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    graph = "beta/two"
    (bundle / (graph + ".md")).write_text(
        "---\ntitle: Predictions\ntype: Predicted Edges\n---\n"
        "| overall rank | source | target |\n|---|---|---|\n| 1 | Synthetic | Beta |\n"
    )
    packet = json.loads(okf.okf_browse(0, source_id=graph))
    doc, = packet["documents"]
    path, = doc["visible_paths"]
    assert path["status"] == "predicted" and path["row"]["target"] == "Beta"
    offset = doc["text"].index("| 1 |") + 2
    partial = json.loads(okf.okf_browse(0, source_id=graph, text_offset=offset))
    assert not partial["documents"][0]["visible_paths"]

    source = "alpha/deep/one"
    (bundle / (source + ".md")).write_text("---\ntitle: Study\ntype: Literature Evidence\n---\nSynthetic only.\n")
    text = json.loads(okf.okf_browse(0, source_id=source))
    assert not text["documents"][0]["visible_paths"]
    ref = dict(packet_id=packet["packet_id"], source_id=graph, path_id=path["path_id"], reason="Links the two concepts.")
    origin = dict(concept="Synthetic", evidence_quote="Synthetic only.", source_id=source,
                  packet_id=text["packet_id"], path_citations=[ref])
    item = dict(origin_wave=0, predictor_concepts=["Synthetic"], concept_origins=[origin], source_ids=[source, graph])
    checked, = validate(item, plan)
    assert checked["document_type"] == "Literature Evidence"
    assert validate({**item, "concept_origins": [checked]}, plan) == [checked]
    assert proposal_path_candidates(checked, doc["text"])[0] == "predicted"
    task = dict(run_tag=plan["run_tag"], trial=0, task_id=1,
                evaluation={"feature_mapping": [{"concept_id": 7, "concept_origin": checked}]})
    report = path_reporting.handoff(plan, task)["evidence"]
    assert report["disclosure_required"] and report["concept_origins"] == [checked]
    for bad in [dict(path_id="unknown"), dict(packet_id=partial["packet_id"]), dict(reason=" "),
                dict(packet_id=json.loads(okf.okf_browse(1, source_id=graph))["packet_id"])]:
        origin["path_citations"] = [{**ref, **bad}]
        with pytest.raises(ValueError):
            validate(item, plan)
    origin["path_citations"] = []
    checked, = validate(item, plan)
    assert proposal_path_candidates(checked, "Synthetic only.")[1] == "Source text only"
    del origin["path_citations"]
    with pytest.raises(ValueError, match="path_citations"):
        validate(item, plan)


@pytest.mark.parametrize("fields,expected", [
    ({"type": "Metapath Schema"}, "observed"),
    ({"type": "Metapath Evidence", "terminus": "Beta"}, "unknown"),
    ({"type": "Literature"}, None),
])
def test_metapath_source_semantics_and_document_local_ids(fields, expected):
    from memstara.knowledge_sources.okf.path_inventory import visible_paths

    body = ("All 2 instances are edges present in AddictionKB. No predicted edge is used.\n"
            "| # | origin (HIV) | bridge |\n|---|---|---|\n| 1 | Alpha | A |\n| 1 | Alpha | B |\n")
    paths = visible_paths(body, fields, 0, len(body))
    if expected is None:
        assert paths == []
    else:
        assert [p["path_id"] for p in paths] == ["line-4", "line-5"]
        assert all(p["status"] == expected for p in paths)
        assert visible_paths(body, fields, body.index("Alpha"), len(body) - 3) == []


def test_prediction_endpoint_search_returns_browsable_row(bundle, monkeypatch):
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION

    (bundle / "beta/two.md").write_text(
        "---\ntitle: Predictions\nbranch: b\ntype: Predicted Edges\n---\n" + "background " * 850
        + "\n| overall rank | source | target |\n|---|---|---|\n"
        "| 10 | Beta | Target term |\n| 2 | Target term | Gamma |\n"
    )
    plan = {"run_tag": "edge-test", "question_concept_origin_policy": VERSION,
            "hypothesis_policy": {"okf_topic_search": True, "concept_path_citations": True}}
    config = bundle / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    hits = json.loads(okf.okf_search_prediction_edges("TARGET term"))["hits"]
    assert [hit["row"]["overall rank"] for hit in hits] == ["2", "10"]
    for hit in hits:
        assert hit["text_offset"] > 8000
        packet = json.loads(okf.okf_browse(0, source_id=hit["source_id"], text_offset=hit["text_offset"]))
        path = packet["documents"][0]["visible_paths"][0]
        assert (path["path_id"], path["row"], path["status"]) == (hit["path_id"], hit["row"], "predicted")
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")
    assert json.loads(okf.okf_search_prediction_edges("Target term"))["total"] == 0


def test_source_specific_search_separates_identically_titled_documents(bundle, monkeypatch):
    from memstara.knowledge_sources.okf.okf_exploration import exploration_tools
    from memstara.knowledge_sources.okf.graph_path_assessment import VERSION

    paper = "papers/paper"
    graph = "addiction-kb/mechanisms/graph"
    prediction = "addiction-kb/predictions/edges/page"
    for source, kind in [(paper, "Literature Evidence"), (graph, "Metapath Schema"),
                         (prediction, "Predicted Edges"), ("external/edges", "Predicted Edges")]:
        f = bundle / (source + ".md")
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(f"---\ntitle: Shared topic\ntype: {kind}\nbranch: a\n---\n"
                     "| overall rank | source | target |\n|---|---|---|\n| 1 | Shared topic | beta |\n")
    def sources(reply):
        return [h["id"] for h in reply[0]["hits"]]

    assert sources(json.loads(okf.okf_search_literature("Shared topic"))["results"]) == [paper]
    assert sources(json.loads(okf.okf_search_addiction_kb("Shared topic"))["results"]) == [graph]
    edges = json.loads(okf.okf_search_link_predictions("Shared topic"))
    assert sources(edges["document_results"]) == [prediction]
    assert [h["source_id"] for h in edges["hits"]] == [prediction]
    partial = json.loads(okf.okf_search_link_predictions("shared unrelated words"))
    assert partial["match_mode"] == "partial_endpoint_terms"
    assert partial["hits"][0]["matched_terms"] == ["shared"]
    policy = {"concept_path_review": VERSION, "source_specific_search": True,
              "concept_registration_tool": "register_concepts"}
    names = {t["function"]["name"] for t in exploration_tools({"hypothesis_policy": policy})}
    assert "okf_search" not in names
    assert {"okf_search_literature", "okf_search_addiction_kb", "okf_search_link_predictions", "okf_browse"} <= names
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=b")
    assert not sources(json.loads(okf.okf_search_literature("Shared topic"))["results"])
    assert not json.loads(okf.okf_search_link_predictions("Shared topic"))["hits"]


def test_full_text_search_reaches_every_document_and_table_page(bundle):
    locations = {"papers": "Literature Evidence", "addiction-kb/paths": "Metapath Schema",
                 "addiction-kb/predictions/edges": "Predicted Edges"}
    for folder, kind in locations.items():
        for i in range(11):
            path = bundle / folder / f"doc-{i:02}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"---\ntitle: Document {i}\ntype: {kind}\n---\n" + "background " * 900
                            + "\n| overall rank | source | target |\n|---|---|---|\n"
                            + f"| {i + 1} | Needle | Entity |\n")
    for folder, search in zip(locations, [okf.okf_search_literature, okf.okf_search_addiction_kb,
                                         okf.okf_search_link_predictions]):
        found = []
        offset = 0
        while offset is not None:
            if folder.endswith("edges"):
                reply = json.loads(search("needle", document_offset=offset))
                page, = reply["document_results"]
                assert reply["next_offset"] == 8
            else:
                page, = json.loads(search("needle", offset))["results"]
            assert page["matched"] == 11
            assert all("Needle" in hit["excerpt"] and hit["text_offset"] > 8000 for hit in page["hits"])
            found.extend(hit["id"] for hit in page["hits"])
            offset = page["next_offset"]
        assert found == [f"{folder}/doc-{i:02}" for i in range(11)]
    assert "error" in json.loads(okf.okf_search_link_predictions("needle", document_offset=-1))


def test_first_search_overview_includes_actual_material_from_each_permitted_source(bundle, monkeypatch):
    for source, kind, body in [
        ("papers/study", "Literature Evidence", "Clinical study excerpt."),
        ("addiction-kb/mechanisms/graph", "Metapath Schema",
         "| # | path | evidence |\n|---|---|---|\n| 1 | A to B | observed |"),
        ("addiction-kb/predictions/edges/page", "Predicted Edges",
         "| overall rank | source | target |\n|---|---|---|\n| 1 | C | D |"),
    ]:
        path = bundle / (source + ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\ntitle: Evidence\ntype: {kind}\nbranch: visible\n---\n{body}\n")
    sources = json.loads(okf.okf_source_overview("clinical"))["sources"]
    assert "Clinical study excerpt." in sources["literature"]["examples"][0]["excerpt"]
    assert sources["existing_graph"]["examples"][0]["row"]["path"] == "A to B"
    assert sources["predicted_edges"]["examples"][0]["status"] == "predicted"
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=hidden")
    hidden = json.loads(okf.okf_source_overview("clinical"))["sources"]
    assert all(group == {"examples": [], "available_documents": 0} for group in hidden.values())


def test_random_batches_cover_topics_replay_and_exhaust_without_repeats(bundle, monkeypatch):
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION
    from memstara.knowledge_sources.okf.source_discovery import RANDOM_READ

    config = bundle / "config.json"
    config.write_text(json.dumps({"run_tag": "draw-test", "question_concept_origin_policy": VERSION,
                                 "hypothesis_policy": {"random_read": RANDOM_READ}}))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")
    for topic in ("mental-health", "care", "adherence", "treatment", "other"):
        for i in range(2):
            path = bundle / "literature" / topic / f"paper{i}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("---\ntitle: Study\ntype: Literature Evidence\nbranch: a\n---\n# Results\nStudy.")
    def draw(rep, number=0, seen=(), count=None):
        return json.loads(okf.okf_read_random(0, "literature", 1, rep, number, list(seen), count))

    first = draw(1)
    batch = first["random_draw"]
    assert 2 <= batch["requested"] == batch["returned"] <= 5
    assert len({item["group"] for item in batch["items"]}) == batch["returned"]
    assert all(doc["sections"][0]["title"] == "# Results" for doc in first["documents"])
    assert draw(1)["random_draw"] == batch
    assert draw(2)["random_draw"]["seed"] != batch["seed"]
    assert "error" in draw(1, count=3)
    seen = {item["id"] for item in batch["items"]}
    for number in range(1, 4):
        batch = draw(1, number, seen, 5)["random_draw"]
        ids = {item["id"] for item in batch["items"]}
        assert seen.isdisjoint(ids)
        seen.update(ids)
        assert batch["remaining"] == 10 - len(seen)
    assert len(seen) == 10 and batch["returned"] == 0


def test_one_per_source_does_not_replace_missing_collections(bundle, monkeypatch):
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION
    from memstara.knowledge_sources.okf.source_discovery import PER_SOURCE

    config = bundle / "config.json"
    config.write_text(json.dumps({"run_tag": "partial-corpus", "question_concept_origin_policy": VERSION,
                                 "hypothesis_policy": {"random_read": PER_SOURCE}}))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    (bundle / "papers").mkdir()
    for name in ("first", "second"):
        (bundle / "papers" / f"{name}.md").write_text("---\ntitle: Study\ntype: Literature Evidence\n---\nResults.\n")

    seen = []
    for turn in range(3):
        batch = json.loads(okf.okf_read_random(0, "all", 1, 1, turn, seen))["random_draw"]
        assert batch["requested"] == 3
        assert batch["returned"] == (1 if turn < 2 else 0)
        for item in batch["items"]:
            assert item["collection"] == "literature" and item["id"] not in seen
            seen.append(item["id"])


def test_typed_prediction_read_separates_prose_from_a_row(bundle, monkeypatch):
    from memstara.knowledge_sources.okf.okf_concept_origin import VERSION
    from memstara.knowledge_sources.okf.source_discovery import TYPED_READ

    source = "addiction-kb/predictions/edges/sample"
    path = bundle / (source + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\ntitle: Sample\ntype: Predicted Edges\nrelation_type: treats\n---\n"
                    "Description of the model.\n| rank | source | target | score |\n|---|---|---|---|\n"
                    "| 1 | Example drug | Example condition | 0.93 |\n")
    config = bundle / "config.json"
    config.write_text(json.dumps({"run_tag": "typed-read", "question_concept_origin_policy": VERSION,
                                 "hypothesis_policy": {"okf_topic_search": True, "source_followup": TYPED_READ}}))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    searches = json.loads(okf.okf_search_link_predictions(["Example drug", "nothingzz"]))
    first, empty = searches["row_results"]
    assert empty["total"] == 0
    row, = first["hits"]
    doc, = json.loads(okf.okf_read_predicted_edge(0, source, row["path_id"]))["documents"]
    assert doc["evidence_unit"] == "predicted_edge" and doc["visible_paths"][0]["row"]["score"] == "0.93"
    assert doc["visible_paths"][0]["relation_type"] == "treats"
    prose, = json.loads(okf.okf_read_predicted_edge(0, source))["documents"]
    assert prose["evidence_unit"] == "document_text" and "Example drug" not in prose["text"]
    assert not prose["visible_paths"]
    assert "error" in json.loads(okf.okf_read_graph_path(0, source, row["path_id"]))
    assert "error" in json.loads(okf.okf_read_predicted_edge(0, source, "line-999"))


def test_prediction_leads_include_unmatched_endpoints_and_verify_their_source(bundle, monkeypatch):
    from memstara.knowledge_sources.okf import okf_concept_origin as origin, source_discovery as discovery

    source = "addiction-kb/predictions/edges/sample"
    path = bundle / (source + ".md")
    path.parent.mkdir(parents=True)
    path.write_text("---\ntitle: Example\ntype: Predicted Edges\nrelation_type: DRUGTREATSDISEASE\n---\n"
                    "| overall rank | source | target | consensus |\n|---|---|---|---|\n" +
                    "".join(f"| {i} | Compound {i} | Anxiety type {i} | 0.01 |\n" for i in range(1, 12)))
    config = bundle / "config.json"
    policy = {"prediction_leads": discovery.PREDICTION_LEADS, "source_followup": discovery.TYPED_READ,
              "source_discovery": discovery.PER_SOURCE, "concept_path_citations": True, "okf_topic_search": True}
    plan = {"run_tag": "test-leads", "question": "Anxiety", "question_concept_origin_policy": origin.VERSION,
            "hypothesis_policy": policy}
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    first = json.loads(okf.okf_discover_prediction_leads(0))
    assert first["total_candidates"] == 22 and first["scanned_edges"] == 11
    weak = next(x for x in first["candidates"] if not x["matched_terms"])
    assert weak["endpoint_role"] == "source" and weak["measurement_to_investigate"] == "drug exposure history"
    candidates = first["candidates"][:]
    page = first
    while page["next_offset"] is not None:
        page = json.loads(okf.okf_discover_prediction_leads(0, offset=page["next_offset"]))
        candidates.extend(page["candidates"])
    assert len({x["candidate_endpoint"] for x in candidates}) == len(candidates) == 22
    ref, = weak["rows"]
    packet = json.loads(okf.okf_read_predicted_edge(0, ref["source_id"], ref["path_id"]))
    item = discovery.proposal({"concept": weak["candidate_endpoint"], "rationale": "Exploratory exposure",
                               "source_id": source, "packet_id": packet["packet_id"],
                               "path_ids": [ref["path_id"]], "evidence_quote": weak["candidate_endpoint"]}, "all")
    checked, = origin.validate({**item, "origin_wave": 0},
                               {**plan, "_discovery_group": "all", "offered_review_paths": {packet["packet_id"]: []}})
    assert checked["outcome_evidence_status"] == "not_established"
    assert checked["path_citations"][0]["path_id"] == ref["path_id"]
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")
    assert json.loads(okf.okf_discover_prediction_leads(0))["scanned_edges"] == 0
    config.write_text(json.dumps({**plan, "hypothesis_policy": {}}))
    assert "error" in json.loads(okf.okf_discover_prediction_leads(0))


def test_graph_search_paginates_different_schemas_without_losing_rows(bundle, monkeypatch):
    directory = bundle / "addiction-kb/mechanisms"
    directory.mkdir(parents=True)
    for schema in ("mp001", "mp002"):
        (directory / f"{schema}.md").write_text(
            f"---\ntitle: Synthetic association\ntype: Metapath Evidence\nschema_id: {schema}\nterminus: disorder\n---\n"
            "| # | Origin (HIV) | Bridge |\n| --- | --- | --- |\n"
            "| 1 | HIV | alpha |\n| 2 | HIV | beta |\n")
    monkeypatch.setattr(okf, "_DEFAULT_K", 2)
    def page(offset, diversify):
        data = json.loads(okf.okf_search_addiction_kb(["association"], offset, diversify))
        return data["row_results"][0]
    def keys(result):
        return [(r["source_id"], r["path_id"]) for r in result["hits"]]

    first = page(0, True)
    assert [r["schema_id"] for r in first["hits"]] == ["mp001", "mp002"]
    second = page(first["next_offset"], True)
    assert first["total"] == 4 and second["next_offset"] is None
    assert sorted(keys(first) + keys(second)) == sorted(keys(page(0, False)) + keys(page(2, False)))


async def test_default_read_connection_follows_the_frozen_source(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from motoro.services import mcp_service
    from memstara.knowledge_sources.exploration_sources import discovery_session

    server = AsyncMock(return_value=SimpleNamespace(id="bundle-server"))
    forward = AsyncMock(return_value=(False, '{"total": 2}'))
    monkeypatch.setattr(mcp_service, "get_server_by_name", server)
    monkeypatch.setattr(mcp_service, "call_server_tool", forward)
    run = {"exploration_id": 1, "resume_state": "{}"}
    plan = {"knowledge_mode": "okf", "hypothesis_policy": {}}
    registry = object()
    session = discovery_session(None, run, plan, 0, "", "", None, None, registry=registry)
    assert await session.dispatch(None, run, plan, 0, "okf_list_domains", {}) == {"total": 2}
    server.assert_awaited_once_with("okf")
    forward.assert_awaited_once_with("bundle-server", "okf_list_domains", {}, registry=registry)

    with pytest.raises(ValueError, match="Unsupported discovery source"):
        discovery_session(None, run, {**plan, "knowledge_mode": "unknown"}, 0, "", "", None, None)
