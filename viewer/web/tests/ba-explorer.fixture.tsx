// This test imports local code from ../src/types.ts and ../src/components/ResultExplorer.tsx.
// This fixture is loaded by ba-explorer.fixture.html.
import {createRoot} from 'react-dom/client';
import {useState} from 'react';
import ResultExplorer from '../src/components/ResultExplorer';
import type {Result} from '../src/types';
import '../src/index.css';
function Fixture(){
 const [results,setResults]=useState<Result[]>([]);
 Object.assign(window,{deliverMetricResults:setResults});
 return <ResultExplorer results={results} selected="" onSelect={()=>{}}/>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
