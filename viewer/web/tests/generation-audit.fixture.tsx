// This test imports local code from ../src/components/HypothesisGenerationAudit.tsx.
// This fixture is loaded by generation-audit.fixture.html.
import {useState} from 'react';
import {createRoot} from 'react-dom/client';
import HypothesisGenerationAudit from '../src/components/HypothesisGenerationAudit';
import '../src/index.css';
function App(){
 const [result,setResult]=useState(1);
 return <main className="mx-auto max-w-3xl p-4"><button onClick={()=>setResult(2)}>Select another result</button><HypothesisGenerationAudit key={result} resultId={result} runTag={result===1?'original':'continued'}/></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
