# The companion build_agent_swimlane_pdf.cjs renders the generated material for distribution.
"""Generate mirrored, fixed-layout vector swimlanes from the reviewed Methods atlas."""
from pathlib import Path
from html import escape
import re, textwrap
ROOT=Path(__file__).resolve().parents[1]; D=ROOT/'docs'/'memstara_flowcharts'
# Each lane uses the same input -> work -> validation -> saved output convention.
lanes=[('Hypothesis agent',[
('고정 타깃·스킬·지식 조건','Frozen target, skill and knowledge condition'),
('질문·개념 생성 → 질문 저장\nNK: 외부 OKF 없음\nOKF: 저장된 탐색 정책 적용','Generate concepts and persist questions\nNK: no external OKF\nOKF: saved exploration policy'),
('개념 → Semantic matcher 호출\n후보 변수 선택 → create_task\nRandom / All / Hybrid는 별도 정책','Concepts → Semantic matcher\nSelect candidates → create_task\nRandom / All / Hybrid follow policy'),
('질문·매핑·출처·범위\n검증 통과?','Question, mapping, provenance\nand scope valid?'),
('저장된 가설 작업\n질문·선택 변수·근거\nready / data','Persisted hypothesis task\nQuestion, features and evidence\nready / data'),
('거절 사유로 질문·매핑 수정\n정책별 반복 / 검토 대기 / defer\n같은 항목 재시도 여부 확인','Repair question / mapping from rejection\nPolicy: retry / review pause / defer\nCheck same-item retry behavior')]),
('Data agent',[
('가설 작업 claim\n타깃·선택 변수·원본 데이터','Claim hypothesis task\nTarget, selected features, source data'),
('slice_columns 호출\n필요한 열 추출·누락 확인\n원본 행과 타깃 보존','Call slice_columns\nExtract columns; check missing columns\nPreserve source rows and target'),
('데이터·분할 계약 검증\n원본 identity와 열·행 일치 확인\nsubmit_result 제출','Validate data and allocation contract\nCheck source identity, columns and rows\nSubmit result'),
('소유권·데이터·분할\n계약 유효?','Ownership, data and\nallocation contract valid?'),
('검증된 Data 결과 저장\n데이터 artifact·분할 정보\n다음 ML 작업','Persist validated Data result\nData artifact and allocation details\nNext ML task'),
('수정 가능한 입력은 보완\n종료 worker의 handoff 제한적 복구\n복구 실패는 기술 실패 기록','Revise recoverable input\nBounded handoff recovery for ended worker\nUnresolved recovery: technical failure')]),
('ML agent',[
('ML 작업 claim\n검증 데이터·고정 평가 설정','Claim ML task\nValidated data and frozen evaluation'),
('모델·학습 설정 결정\n저장 정책·identity·cache 검사\n유효한 완료 fit은 재사용','Resolve model and training settings\nCheck saved policy, identity and cache\nReuse valid completed fit'),
('훈련 데이터로 전처리·학습\n선택적 탐색 / CV → holdout 평가\n모델·예측·측정값 artifact 생성','Train-only preprocessing and fitting\nOptional search / CV → holdout evaluation\nProduce model, predictions and metrics'),
('평가·모델 identity·\n산출물 유효?','Evaluation, model identity\nand artifacts valid?'),
('측정된 ML 결과 저장\n모델·예측·성능 지표\n다음 Interpreter 작업','Persist measured ML result\nModel, predictions and metrics\nNext Interpreter task'),
('자원 초과·실행 오류 기록\n유효한 저장 artifact만 복구·재사용\n가짜 점수로 대체하지 않음','Record resource / execution errors\nRecover or reuse only valid artifacts\nNever replace with invented scores')]),
('Interpreter agent',[
('해석 작업 claim\n학습 모델·평가·XAI 입력','Claim interpretation task\nFitted model, evaluation and XAI input'),
('XAI backend: SHAP / LIME\n동일 모델·split·hash 확인\n수치 근거를 해석 입력으로 전달','XAI backend: SHAP / LIME\nCheck same model, split and hashes\nSupply numeric evidence for interpretation'),
('설정된 해석 skill별 실행\nsubmit_result로 각 해석 저장\n컨트롤러가 필수 분기 집계','Run configured interpretation skills\nPersist each interpretation via submit_result\nController aggregates required branches'),
('필수 해석 분기\n모두 저장·완료?','All required branches\npersisted and complete?'),
('완료된 해석 집계 저장\n평가·XAI 근거·해석 receipt\n보고서 입력으로 전달','Persist completed interpretation aggregate\nEvaluation, XAI and interpretation receipts\nSupply report input'),
('남은 분기 대기 / 계속 실행\n미제출 worker는 제한적 복구\n필수 해석 미완료면 보고 불가','Await or run remaining branches\nBounded recovery for unsubmitted results\nNo report on incomplete required analysis')]),
('Explanation agent',[
('현재 범위의 완료 결과 읽기\n필수 분석·해석 완료 확인','Read completed results in current scope\nRequire completed analysis and interpretation'),
('specialist / scoped / historical 경로\nreceipt·identity·입력 범위 검증\nNK는 외부 검색 없이 근거 전달','Choose specialist / scoped / historical route\nValidate receipts, identity and input scope\nNK: supply evidence without external retrieval'),
('저장된 근거로 설명 생성\n필요한 길이 수정·인용 검토\n최종 집계는 저장 보고서 조립','Generate explanation from saved evidence\nRevise length and audit citations as needed\nFinal assembly uses saved reports'),
('완료된 유효 보고서\n확보됨?','Completed valid\nreport available?'),
('Explanation 보고서 저장\nLoop 상태 확인 → 다음 Loop\n또는 최종 보고·감사 산출물','Persist Explanation report\nCheck Loop status → next Loop\nOr final report and audit artifacts'),
('경로별 제한적 보고 재시도\n마지막 유효 텍스트·분석 보존\n실패 시 report-only 복구 가능','Route-specific bounded report retry\nPreserve last valid text and analysis\nReport-only recovery after failure')])]
for lang,idx in [('KR',0),('EN',1)]:
 kr=lang=='KR'; choose=lambda a,b:a if kr else b
 title=choose('Memstara · 에이전트별 통합 실행 흐름','Memstara · Agent-based execution swimlanes')
 subtitle=choose('왼쪽에서 오른쪽으로 결과가 전달됩니다. 각 영역은 위에서 아래로 읽습니다. 검증·저장은 도구 서버와 컨트롤러가 강제합니다.','Read each lane top to bottom; saved results move left to right. Tool servers and the controller enforce validation and persistence.')
 parts=['<svg xmlns="http://www.w3.org/2000/svg" width="2360" height="1670" viewBox="0 0 2360 1670">', '<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><path d="M0,0 L9,4.5 L0,9 Z" fill="#247c76"/></marker><marker id="retry" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><path d="M0,0 L9,4.5 L0,9 Z" fill="#b07927"/></marker></defs>', '<rect width="2360" height="1670" fill="white"/>']
 def text(x,y,lines,size=23,color='#173949',anchor='middle',weight='400'):
  if isinstance(lines,str):lines=lines.split('\n')
  parts.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" font-size="{size}" font-weight="{weight}" font-family="Noto Sans CJK KR, sans-serif">'+''.join(f'<tspan x="{x}" dy="{0 if j==0 else size*1.5}">{escape(l)}</tspan>' for j,l in enumerate(lines))+'</text>')
 def path(d,retry=False):parts.append(f'<path d="{d}" fill="none" stroke="'+('#b07927' if retry else '#247c76')+'" stroke-width="2.5" '+('stroke-dasharray="7 5" ' if retry else '')+'marker-end="url(#'+('retry' if retry else 'arrow')+')"/>')
 text(40,65,title,42,anchor='start',weight='700');text(40,110,subtitle,23,anchor='start')
 text(40,145,choose('실선: 실행·저장 결과 전달     점선: 조건별 보완·재시도     황색: 검증·복구','Solid: execution / saved-result handoff     Dashed: conditional revision / retry     Amber: validation / recovery'),20,anchor='start',color='#657d8a')
 md=[f'# {title}',subtitle,'<!-- repair-citations: off -->'];mer=['flowchart LR']
 for i,(name,rows) in enumerate(lanes):
  x=40+i*464;cx=x+194
  parts.append(f'<rect x="{x}" y="180" width="388" height="1170" rx="16" fill="#f3f7fa" stroke="#c6d6df"/>')
  parts.append(f'<rect x="{x}" y="180" width="388" height="65" rx="16" fill="#173949"/>');text(cx,222,f'{i+1:02}  {name}',26,'white',weight='700')
  centers=[310,475,665,860,1040,1235];heights=[100,140,140,140,140,140]
  mer.append(f'subgraph L{i}["{name}"]');mer.append('direction TB')
  for j,(row,cy,h) in enumerate(zip(rows,centers,heights)):
   label=row[idx];lines=label.split('\n')
   # Wrapping is explicit for both editions; long English lines use a smaller node font.
   sz=21 if kr else 18
   if not kr:
    lines=[part for line in lines for part in textwrap.wrap(line,width=34 if j!=3 else 28)]
    if len(lines)>4:sz=16
   if j==3:
    parts.append(f'<path d="M {cx} {cy-75} L {x+354} {cy} L {cx} {cy+75} L {x+34} {cy} Z" fill="#fff0d7" stroke="#bc8a35"/>')
   else:
    fill='#fff5e5' if j==5 else ('#e3f1ee' if j==4 else 'white');stroke='#bc8a35' if j==5 else '#7fb5ae'
    parts.append(f'<rect x="{x+28}" y="{cy-h/2}" width="332" height="{h}" rx="9" fill="{fill}" stroke="{stroke}"/>')
   text(cx,cy-(len(lines)-1)*sz*.75+sz*.34,lines,sz)
   a,b=('{','}') if j==3 else ('[',']');mer.append(f'n{i}_{j}'+a+'"'+label.replace('\n','<br/>')+'"'+b)
  for j in range(3):path(f'M {cx} {centers[j]+heights[j]/2} V {centers[j+1]-heights[j+1]/2-4}');mer.append(f'n{i}_{j} --> n{i}_{j+1}')
  path(f'M {cx} 935 V 966');text(cx+20,958,choose('예','Yes'),18,anchor='start')
  path(f'M {x+354} 860 H {x+375} V 1235 H {x+363}',True);text(x+366,1135,choose('아니오','No'),17,anchor='end',color='#95671f')
  path(f'M {x+28} 1235 H {x+13} V 475 H {x+25}',True)
  mer.extend([f'n{i}_3 -->|"'+choose('예','Yes')+f'"| n{i}_4',f'n{i}_3 -->|"'+choose('아니오','No')+f'"| n{i}_5',f'n{i}_5 -.->|"'+choose('복구 가능한 경우','When recoverable')+f'"| n{i}_1','end'])
  md.extend([f'## {i+1}. {name}','\n\n'.join(row[idx].replace('\n',' · ') for row in rows)])
  if i<4:
   # Handoff routes stay in the gutter, never through another lane's nodes.
   # Handoff arrows are drawn after lane backgrounds.
   text(x+423,275,choose('전달','Handoff'),18)
   mer.append(f'n{i}_4 --> n{i+1}_0')
 for i in range(4):
  x=40+i*464;path(f'M {x+360} 1040 H {x+423} V 310 H {x+464+24}')
 foot=[choose('공통 실행: 설정·checkpoint 고정 → ready 작업 claim → 저장 결과 확인. 서로 다른 작업의 Data·ML·Interpreter는 병렬 진행할 수 있습니다.','Shared execution: freeze settings / checkpoint → claim ready work → verify saved outputs. Data, ML and Interpreter can overlap across different tasks.'),choose('ReAct: 관측 → 모델 요청 → 허용 도구 실행 → 결과 관측. 한 turn은 개념 하나가 아니며, 호출 종료와 결과 저장은 별개입니다.','ReAct: observe → model request → allowed tools → observe results. A turn is not one concept; invocation completion is not persistence.'),choose('복구: 점선은 조건부 경로입니다. 단계별 한도·same_item 정책을 적용하며, 기술 실패는 중단·기록합니다. 모든 오류가 다음 항목 진행으로 바뀌지는 않습니다.','Recovery: dashed paths are conditional. Stage budgets and same_item apply; technical failures stop and are recorded. Not every error permits advancement.'),choose('범위: 일반 분석 경로의 책임별 통합 지도. proposal·report-only·역사적 정책·세부 한도는 25개 상세 흐름도 참조. 기준: 2026-11-16 운영 코드 검토. 영어판이 기준본입니다.','Scope: responsibility-based normal analysis map. See the 25-chart atlas for proposal, report-only, historical policies and detailed budgets. Basis: 16 Nov 2026 review; English is authoritative.')]
 for j,line in enumerate(foot):text(40,1405+j*46,line,21 if kr else 20,anchor='start')
 text(40,1615,'Evidence: memstara_methods_flowcharts_'+lang+'.md · F03–09, F10–20, F22–24 | memstara_methods_flowcharts_evidence.json',19,anchor='start',color='#657d8a')
 parts.append('</svg>');base=D/f'memstara_agent_swimlane_{lang}';svg=''.join(parts);base.with_suffix('.svg').write_text(svg)
 base.with_suffix('.html').write_text('<!doctype html><html><head><meta charset="utf-8"><title>'+title+'</title><style>body{margin:0;background:white}svg{display:block;width:100%;height:auto}@page{size:620mm 439mm;margin:0}</style></head><body>'+svg+'</body></html>')
 mer+=['classDef validation fill:#fff0d7,stroke:#bc8a35','class '+','.join(f'n{i}_3,n{i}_5' for i in range(5))+' validation']
 md.insert(3,'```mermaid\n'+'\n'.join(mer)+'\n```')
 md.extend(['## '+choose('공통 제어와 읽는 법','Shared controls and reading guide'),'\n\n'.join(foot),'## '+choose('근거','Evidence')])
 source=(D/f'memstara_methods_flowcharts_{lang}.md').read_text()
 citations=[line for line in source.splitlines() if line.startswith('근거:') or line.startswith('Sources:')]
 if not citations:citations=[line for line in source.splitlines() if 'src/memstara/' in line][:25]
 md.append('\n\n'.join(citations));md.append('<!-- repair-citations: on -->');base.with_suffix('.md').write_text('\n\n'.join(md)+'\n')
 print(base.name)
