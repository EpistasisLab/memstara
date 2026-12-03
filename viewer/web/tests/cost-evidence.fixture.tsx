// This test imports local code from ../src/components/CostEvidence.tsx.
// This fixture is loaded by cost-evidence.fixture.html.
import React from 'react';
import {createRoot} from 'react-dom/client';
import CostEvidence from '../src/components/CostEvidence';
import '../src/index.css';
createRoot(document.getElementById('root')!).render(<CostEvidence runTag="cost-fixture" loop={new URLSearchParams(location.search).has('loop')?Number(new URLSearchParams(location.search).get('loop')):null}/>);
