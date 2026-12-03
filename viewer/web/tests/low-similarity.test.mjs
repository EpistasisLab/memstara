// This test imports local code from ../src/lib/lowSimilarity.ts and
// ../src/lib/outputTileFilters.ts.
// Check the following behavior in the named test: "strict 0.8 boundary, multiple selected links
// and partial evidence".
import test from 'node:test';
import assert from 'node:assert/strict';
import {similarityReview} from '../src/lib/lowSimilarity.ts';
import {filterOutputTiles} from '../src/lib/outputTileFilters.ts';
const result=(scores,columns=['a','b'])=>({result_id:1,task_id:2,columns_used:columns,y_column:'target',evaluation:{selection_search:{version:'cosine_ranked_unique_combinations_v1',mappings:scores.map((score,i)=>({column:['a','b'][i],concept:'concept',matcher_query:'query',retrieval_id:'receipt',similarity_score:score,rank:i+1}))}}});
test('strict 0.8 boundary, multiple selected links and partial evidence',()=>{
 assert.equal(similarityReview([result([.8,.9])]).status,'clear');
 const low=similarityReview([result([.7999,.3])]); assert.equal(low.count,2);assert.equal(low.status,'low');
 assert.equal(similarityReview([result([.9])]).status,'unknown');
 const partial=similarityReview([result([.7])]);assert.equal(partial.status,'low');assert.equal(partial.unknown,true);
 for(const score of [null,NaN,Infinity,'0.9',-2]) assert.equal(similarityReview([result([score],['a'])]).status,'unknown');
 assert.equal(similarityReview([]).status,'unknown');
});
test('unselected candidates cannot flag a result; duplicate concepts retain all links',()=>{
 assert.equal(similarityReview([result([.9,.2],['a'])]).status,'clear');
 const r=result([.9,.2],['a']);r.evaluation.selection_search.mappings[1].column='a';
 const review=similarityReview([r]);assert.equal(review.mappings.length,2);assert.equal(review.count,1);
});
test('filter combines with skills before pagination without changing records',()=>{
 const tiles=[{loop:1,results:[result([.8,.9])]},{loop:2,results:[result([.4,.9])]},{loop:3,results:[]}];
 const original=structuredClone(tiles);const metadata=new Map(tiles.map(t=>[t.loop,{skills:['h'],auroc:.8}]));
 for(const [status,loop] of [['clear',1],['low',2],['unknown',3]]) assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'h',sort:'schedule',similarity:status}).map(t=>t.loop),[loop]);
 assert.equal(filterOutputTiles(tiles,metadata,{skill:'',sort:'schedule',similarity:'all'}).length,3);
 assert.deepEqual(tiles,original);
});
