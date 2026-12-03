// To trace how this module is used, follow its import in ../../developer.html.
import {lazy, StrictMode, Suspense} from 'react';
import {createRoot} from 'react-dom/client';
const Atlas = lazy(() => import('./Atlas'));

const PerformanceTrends = lazy(() => import('./PerformanceTrends'));
const GenerationReviewPage = lazy(() => import('./GenerationReviewPage'));
const ExecutionReplay = lazy(() => import('./ExecutionReplay'));
const requested = new URLSearchParams(location.search).get('view');
const replay = !requested || ['overview','execution-replay'].includes(requested);
const performance = new URLSearchParams(location.search).get('view') === 'performance';
const generation = new URLSearchParams(location.search).get('view') === 'generation-review';
createRoot(document.getElementById('root')!).render(<StrictMode>
  {replay ? <Suspense fallback={<p>Loading execution replay…</p>}><ExecutionReplay/></Suspense> : generation ? <Suspense fallback={<p>Loading evidence review…</p>}><GenerationReviewPage/></Suspense> : performance ? <Suspense fallback={<p>Loading developer diagnostics…</p>}><PerformanceTrends/></Suspense> : <Suspense fallback={<p>Loading Code Atlas…</p>}><Atlas/></Suspense>}
</StrictMode>);
