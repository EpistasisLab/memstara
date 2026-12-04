// This test imports local code from ../src/lib/researchSkills.ts.
// Check the following behavior in the named test: "source switch maps hypotheses while replacing
// retired Explanation choices".
import test from 'node:test';
import assert from 'node:assert/strict';
import {compatibleResearchSkill,resetResearchSkills,setCorpusSkillBindings} from '../src/lib/researchSkills.ts';
import {corpusSkillBindings} from './corpus-skill-bindings.fixture.mjs';
setCorpusSkillBindings(corpusSkillBindings);
for(const id of ['hiv','heart'])test(`registered ${id} hides Random even when an older catalog offers it`,()=>{
 const scope=corpusSkillBindings.research[id],form={research_input_id:id};
 const expected=corpusSkillBindings.profiles[scope].hypothesis.filter(id=>id!=='random_features');
 assert(!compatibleResearchSkill({stage:'hypothesis',id:'random_features'},form));
 assert.equal(expected.length,4);
 for(const skill of expected)assert(compatibleResearchSkill({stage:'hypothesis',id:skill},form));
 const other=corpusSkillBindings.profiles[id==='hiv'?'heart_failure':'hiv'].hypothesis.slice(0,3);
 for(const skill of [...other,'hypothesis_general'])assert(!compatibleResearchSkill({stage:'hypothesis',id:skill},form));
 for(const skill of corpusSkillBindings.report_skills){
  assert.equal(compatibleResearchSkill({stage:'report',id:skill},form),corpusSkillBindings.profiles[scope].report.includes(skill));
 }
 assert(compatibleResearchSkill({stage:'interpreter',id:'shared-shap'},form));
});
test('source switch maps hypotheses while replacing retired Explanation choices',()=>{
 const current={research_input_id:'hiv',playbook_hypothesis:'addiction-psychiatric-substance-use-v2-AI',playbook_explanation:'shared-hiv',combination_skills:{hypothesis:['addiction-psychiatric-substance-use-v2-AI','random_features'],data:['data_training_heavy'],ml:['ml_xgboost'],interpreter:['shared-shap'],report:['shared-hiv']}};
 const reset=resetResearchSkills(current,{research_input_id:'heart'});
 assert.deepEqual(reset.combination_skills.hypothesis,['heart-failure-all-categories']);
 assert.deepEqual(reset.combination_skills.report,['report_general']);
 assert.equal(reset.playbook_explanation,'report_general');
 assert.deepEqual(reset.combination_skills.ml,['ml_xgboost']);
 assert.deepEqual(reset.combination_skills.data,['data_training_heavy']);
 assert.deepEqual(reset.combination_skills.interpreter,['shared-shap']);
 assert.deepEqual(current.combination_skills.hypothesis,['addiction-psychiatric-substance-use-v2-AI','random_features']);
 assert.equal(reset.playbook_hypothesis,'heart-failure-all-categories');
 assert.equal(reset.skill,'');assert.deepEqual(reset.baseline_columns,[]);
 const returned=resetResearchSkills({...current,...reset,research_input_id:'heart'},{research_input_id:'hiv'});
 assert.deepEqual(returned.combination_skills.hypothesis,corpusSkillBindings.profiles.hiv.hypothesis.slice(0,1));
});
test('selecting the same corpus preserves the specialty and removes Random without mutating saved records',()=>{
 const current={research_input_id:'hiv',playbook_hypothesis:'addiction-psychiatric-substance-use-v2-AI',playbook_explanation:'shared-hiv',combination_skills:{hypothesis:['addiction-psychiatric-substance-use-v2-AI','random_features'],report:['shared-hiv']}};
 const reset=resetResearchSkills(current,{research_input_id:'hiv'});
 assert.equal(reset.playbook_hypothesis,'addiction-psychiatric-substance-use-v2-AI');
 assert.deepEqual(reset.combination_skills,{hypothesis:['addiction-psychiatric-substance-use-v2-AI'],report:['shared-hiv']});
 assert.deepEqual(current.combination_skills.report,['shared-hiv']);
 reset.combination_skills.hypothesis.push('changed');
 assert.equal(current.combination_skills.hypothesis.length,2);
});
test('unprofiled inputs use general skills and registered profiles also apply to LLM-only studies',()=>{
 for(const form of [{research_input_id:'unknown-hiv-name'},{knowledge_mode:'llm_only'}]){
  assert(compatibleResearchSkill({stage:'hypothesis',id:'hypothesis_general'},form));
  assert(!compatibleResearchSkill({stage:'hypothesis',id:'sdoh-v2-AI'},form));
 }
 assert(compatibleResearchSkill({stage:'hypothesis',id:'sdoh-v2-AI'},{research_input_id:'hiv',knowledge_mode:'llm_only'}));
});

test('registered user Hypothesis skills remain available across source changes',()=>{
 const id='user-hypothesis-ai-saved-custom';
 assert(compatibleResearchSkill({id,stage:'hypothesis'},{research_input_id:'hiv'}));
 assert(compatibleResearchSkill({id,stage:'hypothesis'},{}));
 for(const form of [{research_input_id:'heart'},
                   {research_input_id:'unknown'},{knowledge_mode:'llm_only'}]){
  assert(compatibleResearchSkill({id,stage:'hypothesis'},form));
  const reset=resetResearchSkills({research_input_id:'hiv',playbook_hypothesis:id,
   combination_skills:{hypothesis:[id],report:['shared-hiv']}},form);
  assert.equal(reset.playbook_hypothesis,id);
  assert.deepEqual(reset.combination_skills.hypothesis,[id]);
 }
 assert(compatibleResearchSkill({id:'user-interpreter-test',stage:'interpreter'},{research_input_id:'heart'}));
 assert(compatibleResearchSkill({id:'user-report-test',stage:'report'},{research_input_id:'heart'}));
});

test('a newly enabled study skill is offered only in its declared profile',()=>{
 const id='new-study-skill';
 const expanded=structuredClone(corpusSkillBindings);
 expanded.profiles.hiv.hypothesis.push(id);
 setCorpusSkillBindings(expanded);
 try {
  assert(compatibleResearchSkill({id,stage:'hypothesis'},{research_input_id:'hiv'}));
  assert(!compatibleResearchSkill({id,stage:'hypothesis'},{research_input_id:'heart'}));
  const current={research_input_id:'hiv',playbook_hypothesis:'hiv-all-domains-v2-AI',
   combination_skills:{hypothesis:['hiv-all-domains-v2-AI'],report:['shared-hiv']}};
  const reset=resetResearchSkills(current,{research_input_id:'hiv'});
  assert.equal(reset.playbook_hypothesis,'hiv-all-domains-v2-AI');
  assert.deepEqual(reset.combination_skills.hypothesis,['hiv-all-domains-v2-AI']);
  assert.deepEqual(current.combination_skills.hypothesis,['hiv-all-domains-v2-AI']);
 } finally {
  setCorpusSkillBindings(corpusSkillBindings);
 }
});
