// To trace how this module is used, follow its import in ../store/control.ts and
// newPipelineConfiguration.ts.
// For concrete inputs and expected outcomes, see ../../tests/research-skills.test.mjs.
import type {RunRequest} from '../store/control';

type Profile={label:string;hypothesis:string[];report:string[]};
type Bindings={profiles:Record<string,Profile>;default:string;research:Record<string,string>;report_skills?:string[];hypothesis_skills?:string[]};
const generalReports=['report_general'];
const general:Profile={label:'General research',hypothesis:['hypothesis_general'],report:generalReports};
let bindings:Bindings={profiles:{general},default:'general',research:{}};

/** The registered study determines which supplied skills appear in a new design. */
export function setCorpusSkillBindings(value?:Bindings):void {
  bindings=value??{profiles:{general},default:'general',research:{}};
}
export function setResearchCorpusProfile(id:string,profile:string):void {
  bindings.research[id]=profile;
}
function researchSkillProfileKey(form:Partial<RunRequest>):string {
  return form.research_input_id?bindings.research[form.research_input_id]??'general':bindings.default;
}
export function researchSkillProfile(form:Partial<RunRequest>):Profile {
  const key=researchSkillProfileKey(form);
  const profile=bindings.profiles[key]??general;
  const hypothesis=profile.hypothesis.filter(id=>id!=='random_features'&&id!=='heart-failure-all'
    &&(!bindings.hypothesis_skills||bindings.hypothesis_skills.includes(id)));
  const explanationSkills=bindings.report_skills??generalReports;
  const reports=profile.report.filter(id=>explanationSkills.includes(id));
  return {...profile,hypothesis,report:reports.length?reports:generalReports.filter(id=>explanationSkills.includes(id))};
}
export function compatibleResearchSkill(skill:{id:string;stage:string},form:Partial<RunRequest>):boolean {
  const id=skill.id??'';
  if(skill.stage==='interpreter')return id.startsWith('user-interpreter-')||['shared-shap','shared-lime'].includes(id);
  if(skill.stage==='hypothesis'||skill.stage==='report'){
    return id.startsWith(`user-${skill.stage}-`)||researchSkillProfile(form)[skill.stage].includes(id);
  }
  return true;
}
export function resetResearchSkills(current?:Partial<RunRequest>,next?:Partial<RunRequest>):Partial<RunRequest> {
  const target={...current,...next};
  const profile=researchSkillProfile(target);
  const reset:Partial<RunRequest>={skill:'',baseline_columns:[],combination_skills:{},
    playbook_hypothesis:current?.playbook_hypothesis&&compatibleResearchSkill({id:current.playbook_hypothesis,stage:'hypothesis'},target)?current.playbook_hypothesis:profile.hypothesis[0],
    playbook_explanation:current?.playbook_explanation&&compatibleResearchSkill({id:current.playbook_explanation,stage:'report'},target)?current.playbook_explanation:profile.report[0]};
  if(Object.keys(current?.combination_skills??{}).length){
    const combinations=structuredClone(current?.combination_skills??{});
    for(const stage of ['hypothesis','report'] as const){
      const choices=combinations[stage]??[];
      const retained=choices.filter(id=>compatibleResearchSkill({id,stage},target));
      // Retain explicit compatible choices; new sources start with one default.
      // Never carry retired random-feature selections into a new draft.
      combinations[stage]=retained.length?retained:profile[stage].slice(0,1);
    }
    reset.combination_skills=combinations;
  }
  return reset;
}
