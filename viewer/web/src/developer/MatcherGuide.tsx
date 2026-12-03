// To trace how this module is used, follow its import in Atlas.tsx.
import {useState} from 'react';
import {ArrowRight, ArrowUpRight, ChevronLeft, ChevronRight} from 'lucide-react';
import './matcher-guide.css';

const steps = [
  {title:'Define a concept', owner:'Question agent → hypothesis agent', input:'Selected skill, study contract and permitted knowledge.', action:'The question stage records concepts. OKF conditions extract them from retrieved sources; No Knowledge uses general knowledge. CSV matching happens later.', output:'A saved question with predictor concepts and its knowledge boundary.', file:'src/memstara/pipeline/question_contract.py', symbol:'Question contract', note:'A source-supported concept is not yet a CSV measurement.'},
  {title:'Call the tool', owner:'MCP interface', input:'concepts, top_k and offset supplied by the hypothesis agent.', action:'match_concepts validates the request and passes it to _retrieve. match_concept provides a single-concept entry point.', output:'A request to the configured CSV catalog matcher.', file:'src/memstara/mcp_servers/matcher.py', symbol:'match_concepts → _retrieve', note:'This tool reads catalog metadata, not OKF documents or patient values.'},
  {title:'Rank the catalog', owner:'Matcher service', input:'Query embeddings and normalized catalog embeddings.', action:'VerifiedMatcher ranks eligible catalog entries by cosine similarity. The compatibility arguments threshold and feature_type do not filter candidates under this policy.', output:'Ranked candidates across the eligible catalog.', file:'src/memstara/matcher/service.py', symbol:'VerifiedMatcher._match_one', note:'Similarity is a ranking signal, not a probability or evidence of clinical equivalence.'},
  {title:'Return candidates', owner:'MCP interface + retrieval receipt', input:'A ranked candidate list.', action:'The wrapper pages the response and records the retrieval. Large responses use shorter pages; next_offset exposes the remaining candidates.', output:'feature_name, similarity_score, rank, next_offset and a retrieval_id for recorded executions.', file:'src/memstara/mcp_servers/matcher.py', symbol:'_retrieve → record_retrieval', note:'top_k is a page limit, not a minimum similarity or the final feature count.'},
  {title:'Select and persist', owner:'Hypothesis agent + task validation', input:'Candidate receipts and the assigned question concepts.', action:'The agent submits selected columns and mappings to create_task. The server checks retrieval references and combination reuse, and records the accepted selection.', output:'A task with original CSV columns, concept mappings, scores and selection reasons.', file:'src/memstara/pipeline/selection_search.py', symbol:'Selection receipts and combination checks', note:'A valid receipt proves the candidate was returned. It does not prove that the concept and column mean the same thing.'},
];

export default function MatcherGuide({onSource}:{onSource:(path:string)=>void}) {
  const [active,setActive]=useState(1);
  const step=steps[active];
  return <section className="matcher-guide" id="learn-knowledge" aria-labelledby="matcher-guide-title">
    <div className="matcher-guide-heading"><span className="eyebrow">UNDERSTAND THE TOOL / CURATED CODE GUIDE</span><span className="tag">Read-only · no model calls</span></div>
    <h2 id="matcher-guide-title">From a question concept to CSV candidates</h2>
    <p className="matcher-lead">The matcher ranks possible columns. The hypothesis agent chooses features; the server validates and records the selection.</p>
    <div className="matcher-boundaries"><span><b>Knowledge boundary</b> Skill + question</span><ArrowRight aria-hidden="true"/><span><b>Candidate ranking</b> Semantic matcher</span><ArrowRight aria-hidden="true"/><span><b>Final selection</b> Agent + task checks</span></div>
    <p className="matcher-caption">Conceptual workflow, not a recorded execution or a static import graph. Select a step to inspect its input, processing and output.</p>
    <ol className="matcher-step-list" aria-label="Matcher workflow steps">{steps.map((s,i)=><li key={s.title}><button aria-pressed={active===i} aria-controls="matcher-step-detail" onClick={()=>setActive(i)}><span className="matcher-step-number">{i+1}</span><span>{s.title}</span></button></li>)}</ol>
    <article id="matcher-step-detail" className="matcher-detail" aria-labelledby="matcher-step-title">
      <div className="matcher-detail-heading"><div><p className="eyebrow">STEP {active+1} OF 5 · {step.owner}</p><h3 id="matcher-step-title">{step.title}</h3></div><div className="matcher-step-controls"><button disabled={active===0} aria-label="Previous workflow step" onClick={()=>setActive(active-1)}><ChevronLeft size={18}/></button><button disabled={active===4} aria-label="Next workflow step" onClick={()=>setActive(active+1)}><ChevronRight size={18}/></button></div></div>
      <dl className="matcher-io"><div><dt>Input</dt><dd>{step.input}</dd></div><div><dt>Processing</dt><dd>{step.action}</dd></div><div><dt>Output</dt><dd>{step.output}</dd></div></dl>
      <p className="matcher-caution">{step.note}</p>
      <button className="matcher-source" onClick={()=>onSource(step.file)}><span><b>{step.symbol}</b><code>{step.file}</code></span><ArrowUpRight size={18}/></button>
    </article>
    <details className="matcher-example"><summary>Why a high score can still be a wrong mapping</summary><p>Illustrative example: a question asks for a treatment duration, but a candidate column records medication presence. Similar wording does not make that column a duration measurement. Inspect the original concept, actual matcher query, column definition and selection rationale separately.</p><p>The current matcher has no score floor. A below-0.8 UI warning is a reporting rule; it does not exclude candidates. Scores above 0.8 are not a semantic validation pass.</p></details>
    <details className="matcher-example"><summary>Where to debug an actual selection</summary><p>Follow the saved question, tool arguments and retrieval response, then the final create_task submission. Compare the assigned concept with matcher_query: a rewritten query can introduce specificity that the original source did not support.</p><p>Use Execution replay or evidence review for a chosen execution. This guide is static documentation and cannot establish which calls ran.</p><a href="/developer.html?view=generation-review">Open recorded evidence review <ArrowUpRight size={14}/></a></details>
  </section>;
}
