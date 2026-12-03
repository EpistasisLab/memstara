# Follow question_isolation.py for the content used by this rendering step.
"""Two-page, diagram-first reading edition of the verified Methods."""
from pathlib import Path
from html import escape
from methods_flow_summary_overview import CSS as OVERVIEW_CSS, render as render_overview
from methods_flow_summary_stop import build as build_stop, SUMMARY as STOP_SUMMARY
from methods_flow_summary_detail import CSS as DETAIL_CSS, render as render_detail
from methods_flow_summary_prose import INTRO, SCOPE, PARAGRAPHS
from methods_flow_summary_cases import CSS as CASE_CSS, render as render_cases
from methods_flow_summary_qa import CSS as QA_CSS, render as render_qa
R=Path(__file__).resolve().parents[1];D=R/'docs'/'memstara_flowcharts'
W,H=1900,1240
class Diagram:
 def __init__(self,title,sub):
  self.parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">','<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8 Z" fill="#236f70"/></marker></defs>',f'<rect width="{W}" height="{H}" fill="white"/>'];self.nodes=[];self.edges=[]
  self.text(45,65,title,38,'start',bold=True);self.text(45,112,sub,23,'start')
 def text(self,x,y,lines,size=23,anchor='middle',color='#183a49',bold=False):
  lines=lines.split('\n');self.parts.append(f'<text x="{x}" y="{y}" font-family="Noto Sans CJK KR,sans-serif" font-size="{size}" text-anchor="{anchor}" fill="{color}" font-weight="{700 if bold else 400}">'+''.join(f'<tspan x="{x}" dy="{0 if j==0 else size*1.45}">{escape(line)}</tspan>' for j,line in enumerate(lines))+'</text>')
 def rect(self,x,y,w,h,fill='#f3f7f9',stroke='#c2d4dd'):
  self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}"/>')
 def node(self,id,cx,cy,label,w=280,h=100,kind='work'):
  fill={'work':'#eef6f4','decision':'#fff2d8','recovery':'#fff6e8','output':'#dcefeb'}.get(kind,'#eef6f4')
  if kind=='decision':self.parts.append(f'<path d="M{cx} {cy-h/2} L{cx+w/2} {cy} L{cx} {cy+h/2} L{cx-w/2} {cy} Z" fill="{fill}" stroke="#b78b3b"/>')
  else:self.rect(cx-w/2,cy-h/2,w,h,fill,'#7eaca7')
  lines=label.split('\n');sz=getattr(self,'font',22);self.text(cx,cy-(len(lines)-1)*sz*.725+sz*.34,label,sz)
  self.nodes.append((id,label,kind))
 def edge(self,a,b,d,label='',lx=0,ly=0,dash=False):
  self.parts.append(f'<path d="{d}" fill="none" stroke="#236f70" stroke-width="2.7" '+('stroke-dasharray="7 5" ' if dash else '')+'marker-end="url(#arr)"/>')
  if label:self.text(lx,ly,label,19,color='#526c7b')
  self.edges.append((a,b,label,dash))
 def finish(self):return ''.join(self.parts)+'</svg>'
 def mermaid(self):
  s=['flowchart TD']
  for id,l,k in self.nodes:
   a,b=('{','}') if k=='decision' else ('[',']');s.append(id+a+'"'+l.replace('\n','<br/>')+'"'+b)
  for a,b,l,dash in self.edges:s.append(a+(' -.->' if dash else ' -->')+('|"'+l.replace('\n',' ')+'"|' if l else '')+' '+b)
  return '\n'.join(s)
for lang in ['KR','EN']:
 kr=lang=='KR';t=lambda k,e:k if kr else e
 titles=[t('01 · 에이전트가 결과를 넘기는 전체 흐름','01 · How the agents pass results forward'),t('02 · ReAct: 반복 → 도구 실행 → 종료 또는 복구','02 · ReAct: iterate → use tools → finish or recover')]
 g=Diagram(titles[0],t('각 영역은 위에서 아래로, 에이전트 간 전달은 왼쪽에서 오른쪽으로 읽습니다.','Read each lane downward, and agent-to-agent handoffs from left to right.'))
 g.font=22 if kr else 19
 labels=[('Hypothesis',[
 t('타깃·스킬·지식 조건','Target, skill and knowledge'),t('개념·질문 저장 → 매핑 ReAct\nMatcher 호출 → 후보 검토·선택','Save concepts → mapping ReAct\nCall matcher → review / select'),t('질문·매핑\n유효?','Question / mapping\nvalid?'),t('가설 작업 저장\n선택 변수·근거','Persist hypothesis task\nSelected features / evidence'),t('거절 사유로 수정\n질문·매핑 정책별 복구','Revise from rejection\nQuestion / mapping recovery')]),('Data',[
 t('저장된 가설 작업 수령','Claim saved hypothesis task'),t('선택 열 추출\n데이터·분할 계약 확인','Extract selected columns\nCheck data / allocation'),t('데이터 계약\n유효?','Data contract\nvalid?'),t('검증 데이터 저장\nML 입력으로 전달','Persist validated data\nSupply ML input'),t('입력 수정·제한적 복구\n미해결 오류 기록','Revise / bounded recovery\nRecord unresolved errors')]),('ML',[
 t('검증 데이터·고정 설정','Validated data / settings'),t('훈련 데이터로 학습\n→ Holdout 평가','Train on training data\n→ evaluate holdout'),t('측정 결과·모델\n유효?','Metrics / model\nvalid?'),t('모델·예측·성능 저장\n해석 입력으로 전달','Persist model / predictions\nand measured performance'),t('유효 artifact만 복구\n기술 실패 기록','Recover only valid artifacts\nRecord technical failure')]),('Interpreter',[
 t('저장 모델·평가 결과','Saved model / evaluation'),t('SHAP·LIME 근거 확인\n→ 해석 스킬별 결과 제출','Validate SHAP / LIME\n→ submit interpretations'),t('필수 해석\n모두 저장?','All required\ninterpretations saved?'),t('완료된 해석 집계\n보고서 입력으로 전달','Aggregate interpretations\nSupply report evidence'),t('남은 분기 계속·복구\n미완료면 보고 불가','Continue / recover branches\nNo report if incomplete')]),('Explanation',[
 t('완료된 분석·해석 근거','Completed analysis evidence'),t('근거 범위 검증\n→ 설명 생성·검토','Validate evidence scope\n→ generate / review report'),t('유효 보고서\n확보?','Valid report\navailable?'),t('보고서 저장\n다음 Loop / 최종 집계','Persist report\nNext Loop / final assembly'),t('제한적 보고 재시도\n기존 분석 보존','Bounded report retry\nPreserve prior analysis')])]
 for i,(name,L) in enumerate(labels):
  x=45+i*370;c=x+165;g.rect(x,165,330,840);g.rect(x,165,330,65,'#183a49','#183a49');g.text(c,207,f'{i+1}. {name}',26,color='white',bold=True)
  for j,(y,h) in enumerate([(300,90),(460,120),(635,130),(810,110),(940,95)]):g.node(f'a{i}_{j}',c,y,L[j],280,h,('decision' if j==2 else 'output' if j==3 else 'recovery' if j==4 else 'work'))
  g.edge(f'a{i}_0',f'a{i}_1',f'M{c} 345 V398');g.edge(f'a{i}_1',f'a{i}_2',f'M{c} 520 V568');g.edge(f'a{i}_2',f'a{i}_3',f'M{c} 700 V753',t('예','Yes'),c+25,729)
  g.edge(f'a{i}_2',f'a{i}_4',f'M{c+140} 635 H{x+315} V940 H{c+142}',t('아니오','No'),x+298,885,True)
  g.edge(f'a{i}_4',f'a{i}_1',f'M{c-140} 940 H{x+12} V460 H{c-142}',dash=True)
 for i in range(4):
  x=45+i*370;c=x+165;g.edge(f'a{i}_3',f'a{i+1}_0',f'M{c+140} 810 H{x+350} V300 H{x+370+23}')
 g.text(45,1060,t('실선 = 실행·저장 결과 전달   |   점선 = 정책이 허용하는 수정·재시도   |   황색 = 조건 분기','Solid = execution / saved-result handoff   |   Dashed = policy-permitted repair / retry   |   Amber = decision'),23,'start')
 g.text(45,1110,t('검증·저장은 서버와 컨트롤러가 강제합니다. 기술 실패는 중단·기록하며, 모든 오류가 다음 항목 진행으로 바뀌지는 않습니다.','Servers and the controller enforce validation and persistence. Technical failures stop and are recorded; errors do not always permit advancement.'),21,'start')
 g.text(45,1150,t('서로 다른 작업은 병렬 진행할 수 있습니다. 이 그림은 일반 분석 경로이며, 세부 정책과 예외는 상세본을 참조하세요.','Different tasks may overlap. This chart covers the normal analysis path; see the detailed edition for policy-specific exceptions.'),21,'start')
 g.text(45,1200,'7 / 12',18,'start',color='#637a88')
 r=Diagram(titles[1],t('한 turn은 개념 하나가 아닙니다. 질문 생성과 매핑 호출도 각각 별도의 반복 예산을 가집니다.','One turn is not one concept. Question generation and mapping also have separate invocation budgets.'))
 r.node('input',205,250,t('입력·허용 도구·\n지금까지의 관측','Input, allowed tools\nand observations'),280,110)
 r.node('model',610,250,t('모델이 다음 행동 결정','Model selects next action'),300,110)
 r.node('final',1010,250,t('종료 응답?\nfinal / implicit','Final response?\nfinal / implicit'),300,150,'decision')
 r.node('end',1580,250,t('호출 종료','Invocation returns'),300,110,'output')
 r.node('tools',1010,490,t('요청 도구 실행\n반환값을 관측에 추가','Execute requested tools\nAdd results to observations'),320,110)
 r.node('cap',1010,720,t('반복 한도 도달?\n기본 15 turns / 호출','Iteration cap reached?\nDefault: 15 per invocation'),360,160,'decision')
 r.node('saved',1580,490,t('필수 결과\n저장 완료?','Required output\npersisted?'),310,150,'decision')
 r.node('next',1580,720,t('다음 단계 진행','Proceed to next phase'),300,100,'output')
 r.node('repair',1580,930,t('정책별 재시도 / 검토 대기\n허용된 진행 또는 실패 기록','Policy: retry / review pause\nAllowed advancement or failure'),470,110,'recovery')
 r.node('fail',355,670,t('요청·도구의 기술 오류\n허용된 복구 소진 시\n실패 기록·추가 호출 차단','Technical request / tool error\nIf permitted recovery is exhausted:\nrecord failure and block calls'),520,145,'recovery')
 r.edge('input','model','M345 250 H458');r.edge('model','final','M760 250 H858');r.edge('final','end','M1160 250 H1428',t('예','Yes'),1295,230)
 r.edge('final','tools','M1010 325 V433',t('아니오: 도구 요청','No: tool request'),1130,390)
 r.edge('tools','cap','M1010 545 V638')
 r.edge('cap','model','M830 720 H660 V307',t('아니오 → 다음 turn','No → next turn'),720,795)
 r.edge('cap','end','M1190 720 H1280 V250 H1428',t('예','Yes'),1240,700)
 r.edge('end','saved','M1580 305 V413');r.edge('saved','next','M1580 565 V668',t('예','Yes'),1610,615)
 r.edge('saved','repair','M1735 490 H1850 V930 H1817',t('아니오','No'),1810,820)
 r.edge('model','fail','M460 250 H390 V595',t('오류','Error'),425,445,True)
 r.text(45,1060,t('여러 도구·개념을 한 turn에서 처리할 수 있습니다. final_answer가 다른 도구와 함께 오면 종료가 우선합니다.','A turn may include multiple tools or concepts. If final_answer arrives with other tool calls, termination takes priority.'),22,'start')
 r.text(45,1100,t('15 turns와 도구 실행 전 응답·인수 복구 최대 6회는 다른 한도입니다. 호출 종료는 저장 성공을 뜻하지 않습니다.','The 15-turn cap differs from up to six pre-tool response / argument repair calls. Invocation completion does not imply persistence.'),22,'start')
 r.text(45,1140,t('실제 예: 실험 17 / Loop 73 — 질문 생성 9 turns·8 도구 호출, 별도 매핑 7 turns·9 도구 호출 → 작업 1093 저장.','Actual example: Experiment 17 / Loop 73 — question: 9 turns / 8 tool calls; mapping: 7 turns / 9 calls → task 1093 saved.'),22,'start')
 r.text(45,1200,'8 / 12',18,'start',color='#637a88')
 base=D/f'memstara_methods_flow_summary_{lang}'
 stop=build_stop(Diagram,lang)
 svg=[g.finish(),r.finish(),stop.finish()]
 for i,s in enumerate(svg):base.with_name(base.name+f'_{i+1}').with_suffix('.svg').write_text(s)
 css='@page{size:A3 landscape;margin:0}body{margin:0}section{width:420mm;height:297mm;display:flex;align-items:center;break-after:page}section:last-child{break-after:auto}svg{display:block;width:420mm;height:auto}'
 css += '.methods{display:block!important;padding:18mm 20mm;box-sizing:border-box;font:13pt/1.65 "Noto Sans CJK KR",sans-serif;color:#183a49}.methods h1{font-size:25pt;margin:0 0 4mm}.methods .scope{font-size:10pt;color:#607783;margin:0 0 7mm}.columns{columns:2;column-gap:13mm;column-rule:1px solid #d8e3e7}.columns p{margin:0 0 4mm;text-align:justify;break-inside:avoid}.methods .source{font-size:9pt;color:#607783;border-top:1px solid #d8e3e7;margin-top:5mm;padding-top:3mm}'
 if not kr:css += '.methods{font-size:11.5pt;line-height:1.55}.methods h1{font-size:24pt}.columns p{margin-bottom:3.5mm}'
 prose=[pair[0 if kr else 1] for pair in PARAGRAPHS]
 opening='<section class="methods"><h1>'+escape(INTRO[lang])+'</h1><div class="columns">'+''.join('<p>'+escape(p)+'</p>' for p in prose)+'</div><div class="source">'+'1 / 12</div></section>'
 detail,detail_md=render_detail(lang)
 overview,overview_md=render_overview(lang)
 appendix,appendix_md=render_qa(lang)
 cases,cases_md=render_cases(lang)
 css += QA_CSS + CASE_CSS + OVERVIEW_CSS + DETAIL_CSS
 if not kr:css += ".qa-page{font-size:10.5pt;line-height:1.5}.qa-card h2{font-size:12.5pt}"
 base.with_suffix('.html').write_text('<!doctype html><html><head><meta charset="utf-8"><style>'+css+'</style></head><body>'+opening+detail+overview+''.join('<section>'+s+'</section>' for s in svg)+cases+'</body></html>')
 md=['# '+t('Memstara Methods · 흐름도 핵심본','Memstara Methods · Flowchart essentials'),'<!-- repair-citations: off -->']
 md.extend(['## '+INTRO[lang],*prose])
 md.append(detail_md)
 md.append(overview_md)
 for title,obj in zip(titles+[t('가설 생성 ReAct의 종료 과정','How hypothesis-generation ReAct ends')],[g,r,stop]):md.extend(['## '+title,'```mermaid\n'+obj.mermaid()+'\n```'])
 md.append(STOP_SUMMARY[lang])
 md.extend(['## '+t('근거와 읽는 법','Evidence and reading guide'),t('점선은 정책이 허용하는 복구 경로입니다. 기술 실패는 별도로 기록·중단합니다. 한 turn에 여러 도구·개념이 가능하며 15 turns와 응답·인수 복구 6회는 다른 계층입니다.','Dashed paths show policy-permitted recovery. Technical failures are recorded and stopped separately. Turns may contain multiple tools/concepts; the 15-turn cap and six response/argument repair calls are separate layers.'),'src/memstara/pipeline/question_isolation.py:66; src/memstara/mcp_servers/blackboard.py:110; src/memstara/mcp_servers/data.py:131; src/memstara/evaluation.py:270; src/memstara/specialist_xai.py:265; src/memstara/pipeline/board.py:834; ReAct execution review; src/memstara/pipeline/llm.py:490',f'[Detailed conditions](memstara_methods_flowcharts_{lang}.pdf) · [Trace provenance](memstara_visual_methods_react_evidence.json)','<!-- repair-citations: on -->'])
 md.insert(-1,cases_md)

 base.with_suffix('.md').write_text('\n\n'.join(md)+'\n');print(base.name)

 qa_base=D/f'memstara_meeting_answers_{lang}'
 qa_base.with_suffix('.html').write_text('<!doctype html><html><head><meta charset="utf-8"><style>'+css+'</style></head><body>'+appendix+'</body></html>')
 qa_base.with_suffix('.md').write_text(appendix_md+'\n')
 print(qa_base.name)
