// This test imports local code from ../src/developer/ConceptFeatureMappings.tsx and
// ../src/components/HypothesisGenerationAudit.tsx.
// This fixture is loaded by developer-mappings.fixture.html.
import {createRoot} from 'react-dom/client';
import ConceptFeatureMappings from '../src/developer/ConceptFeatureMappings';
import type {Audit} from '../src/components/HypothesisGenerationAudit';
import '../src/index.css';
const audit={run_tag:'saved',result_id:17,pipeline_number:2,replicate_number:3,predictor_evidence:[{column:'unscored',concept:'C'}],selection_search:{mappings:[{column:'feature_a',concept:'A',matcher_query:'query A',similarity_score:.9},{column:'feature_a',concept:'B',matcher_query:'query B',similarity_score:.7}]}} as Audit;
createRoot(document.getElementById('root')!).render(<ConceptFeatureMappings audit={audit}/>);
