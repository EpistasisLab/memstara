// This test imports local code from ../src/lib/outputTileFilters.ts.
// Check the following behavior in the named test: "filter identity uses saved source choices and
// result evidence, including retained executions".
import test from 'node:test';
import assert from 'node:assert/strict';
import {outputTileFilterIndex, filterOutputTiles, resultTestAveragePrecision, resultTestThresholdMetric, UNRECORDED_SKILL} from '../src/lib/outputTileFilters.ts';

test('filter identity uses saved source choices and result evidence, including retained executions',()=>{
  const snapshot={run_tag:'head',run_configuration:{books:{hypothesis:['new']}},skill_configurations:{old:{books:{hypothesis:['old']}}}};
  const tile=(loop,tag,results=[])=>({loop,record_run_tag:tag,results,explanations:[]});
  const tiles=[tile(1,'old'),tile(2,'head',[{run_tag:'old',auc:.8,evaluation:{skills:{hypothesis:['actual']}}},{run_tag:'old',auc:.6}]),tile(3,'unavailable')];
  const original=structuredClone(tiles);
  const {metadata}=outputTileFilterIndex(snapshot,tiles);
  assert.deepEqual(metadata.get(1).skills,['old']);
  assert.deepEqual(metadata.get(2).skills,['actual','old']);
  assert.equal(metadata.get(2).auroc,.7);
  assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:UNRECORDED_SKILL,sort:'schedule'}).map(t=>t.loop),[3]);
  assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'old',sort:'auroc_desc'}).map(t=>t.loop),[2,1]);
  assert.deepEqual(tiles,original);
});

test('numeric ranking keeps zero, stable ties and missing scores last in both directions',()=>{
  const tiles=[1,2,3,4,5].map(loop=>({loop}));
  const metadata=new Map([.7,null,0,.7,.9].map((auroc,i)=>[i+1,{auroc,skills:['h']}]));
  const order=sort=>filterOutputTiles(tiles,metadata,{skill:'',sort}).map(t=>t.loop);
  assert.deepEqual(order('auroc_desc'),[5,1,4,3,2]);
  assert.deepEqual(order('auroc_asc'),[3,1,4,5,2]);
  assert.deepEqual(order('schedule'),[1,2,3,4,5]);
});

test('BA sorts by Test counts independently of AUROC, with undefined tiles last',()=>{
 const result=(auc,cm)=>({auc,evaluation:{evaluation:{replicates:[{performance:{test:{confusion_matrix:cm}}}]}}});
 const tiles=[{loop:1,results:[result(.9,{tn:0,fp:90,fn:0,tp:10})]},{loop:2,results:[result(.6,{tn:90,fp:0,fn:0,tp:10})]},{loop:3,results:[result(.8,{tn:90,fp:0,fn:0,tp:0})]}].map(t=>({...t,record_run_tag:'run',explanations:[]}));
 const {metadata}=outputTileFilterIndex({run_tag:'run',run_configuration:{books:{hypothesis:['h']}}},tiles);
 assert.equal(metadata.get(1).ba,.5);assert.equal(metadata.get(2).ba,1);assert.equal(metadata.get(3).ba,null);
 assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'',sort:'ba_desc'}).map(t=>t.loop),[2,1,3]);
 assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'',sort:'ba_asc'}).map(t=>t.loop),[1,2,3]);
});


test('AP uses saved primary Test average precision only, requires all fits and sorts missing last',()=>{
 const fit=value=>({performance:{train:{metrics:{average_precision:1}},test:{metrics:{pr_auc:.99,average_precision:value}}}});
 const result=(...values)=>({auc:.8,evaluation:{evaluation:{replicates:values.map(fit)}}});
 assert.equal(resultTestAveragePrecision(result(.2,.4)),(.2+.4)/2);
 assert.equal(resultTestAveragePrecision(result(.2,undefined)),null);
 assert.equal(resultTestAveragePrecision(result(NaN)),null);
 assert.equal(resultTestAveragePrecision(result(-1)),null);
 const tiles=[result(.2),result(.8),result(undefined),result(0)].map((r,i)=>({loop:i+1,results:[r],explanations:[],record_run_tag:'r'}));
 const {metadata}=outputTileFilterIndex({run_tag:'r'},tiles);
 assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'',sort:'ap_desc'}).map(t=>t.loop),[2,1,4,3]);
 assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'',sort:'ap_asc'}).map(t=>t.loop),[4,1,2,3]);
});


test('AP uses the recorded two-score example and supports legacy Test AP without substituting trapezoidal area',()=>{
 const result=replicate=>({evaluation:{evaluation:{replicates:[replicate]}}});
 const metrics={pr_auc:0.46184108414314584,average_precision:0.1187611068150119};
 assert.equal(resultTestAveragePrecision(result({performance:{test:{metrics}}})),metrics.average_precision);
 assert.equal(resultTestAveragePrecision(result({average_precision:metrics.average_precision})),metrics.average_precision);
 assert.equal(resultTestAveragePrecision(result({pr_auc:metrics.pr_auc})),null);
 assert.equal(resultTestAveragePrecision(result({performance:{test:{metrics:{pr_auc:metrics.pr_auc}}}})),null);
});

test('threshold metrics retain Test values, zero and missing scores independently',()=>{
 const result=(s,p,f)=>({auc:.9,evaluation:{evaluation:{replicates:[{performance:{train:{metrics:{sensitivity:1,precision:1,f1:1}},test:{metrics:{sensitivity:s,precision:p,f1:f}}}}]}}});
 const tiles=[result(.2,.8,.3),result(.9,.1,.6),result(undefined,undefined,undefined),result(0,0,0)].map((r,i)=>({loop:i+1,results:[r],explanations:[],record_run_tag:'r'}));
 const {metadata}=outputTileFilterIndex({run_tag:'r'},tiles);
 for(const [metric,desc,asc] of [['recall',[2,1,4,3],[4,1,2,3]],['precision',[1,2,4,3],[4,2,1,3]],['f1',[2,1,4,3],[4,1,2,3]]]) {
  assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'',sort:metric+'_desc'}).map(t=>t.loop),desc);
  assert.deepEqual(filterOutputTiles(tiles,metadata,{skill:'',sort:metric+'_asc'}).map(t=>t.loop),asc);
  assert.equal(resultTestThresholdMetric(result(undefined,undefined,undefined),metric),null);
 }
});
