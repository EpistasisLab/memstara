# The Methods build uses these editorial inputs when assembling the flow summary cases material.
"""Observed Experiment 17 cases; no reconstructed private reasoning."""
from html import escape
import json
from pathlib import Path

CASES = json.loads(Path(__file__).with_suffix(".json").read_text())
CSS='''.case{display:block!important;box-sizing:border-box;padding:16mm 19mm;color:#183a49;font:15pt/1.6 "Noto Sans CJK KR",sans-serif}.case h1{font-size:27pt;margin:0 0 4mm}.case h2{font-size:18pt;margin:5mm 0 2mm}.case p{margin:2mm 0 4mm}.case table{width:100%;border-collapse:collapse;font-size:14pt}.case td,.case th{border-bottom:1px solid #c9dce0;padding:3mm;text-align:left;vertical-align:top}.case th{background:#e8f3f1}.case .band{background:#e8f3f1;padding:4mm;margin:4mm 0;font-weight:bold}.case footer{font-size:8.5pt;border-top:1px solid #c9dce0;margin-top:5mm;padding-top:3mm;color:#607783}.case .turn-guide{background:#e8f3f1;padding:3mm 4mm;margin:3mm 0 4mm;font-size:11.5pt;line-height:1.5}.case .turn-guide p{margin:1mm 0 0}.case .cols{display:grid;grid-template-columns:1fr 1fr;gap:10mm}'''
def render(lang):
 kr=lang=='KR';t=lambda a,b:a if kr else b
 pages=[];md=[]
 def page(title,lead,headers,rows,notes,foot):
  table='<table><thead><tr>'+''.join('<th>'+escape(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>'
  guide = ''
  if not pages:
   guide = t('여기서 회차(ReAct turn)는 질문 생성 에이전트가 지금까지 받은 입력·결과를 보고 다음 행동을 결정하는 한 번의 논리적 반복입니다. 도구를 요청하면 실행 결과를 받은 뒤 다음 회차로 넘어갑니다. 한 회차에 여러 도구·개념을 처리할 수 있고, 자료 조회만 하거나 도구 없이 종료할 수도 있습니다. 실험을 다시 수행하는 rep와는 다릅니다. 이 표는 rep 1 안의 질문 생성 호출 하나를 보여줍니다. 1–7회는 자료 탐색, 8회는 세 개념의 동시 제출, 9회는 종료이므로 “9회차 = 9개 개념”이 아닙니다. 원본 로그의 iteration 0을 여기서는 1회차로 표기합니다. 이후 매핑 호출은 회차가 다시 시작하며, 내부 응답 복구 요청 수와도 구분합니다.', 'A ReAct turn is one logical iteration in which the question-generation agent uses the input and results received so far to choose its next action. If it requests tools, their results feed the next turn. A turn may involve multiple tools or concepts, retrieval alone, or a final response without tools. It is not an experimental repetition (rep). This table follows one question-generation invocation within rep 1: turns 1–7 retrieve material, turn 8 submits three concepts together, and turn 9 ends the call. Nine turns therefore do not mean nine concepts. Log iteration 0 is displayed as turn 1. The subsequent mapping invocation starts a new count; internal response-repair requests are also counted separately.')
  guide_html = '<aside class="turn-guide"><b>'+t('표를 읽기 전에: 회차란?','Before reading the table: what is a turn?')+'</b><p>'+escape(guide)+'</p></aside>' if guide else ''
  pages.append('<section class="case"><h1>'+escape(title)+'</h1><p>'+escape(lead)+'</p>'+guide_html+table+'<div class="cols">'+''.join('<div><h2>'+escape(h)+'</h2><p>'+escape(p)+'</p></div>' for h,p in notes)+'</div><footer>'+f'{len(pages)+10} / 12</footer></section>')
  md.extend(['## '+title,lead,*([guide] if guide else []),' | '.join(headers),' | '.join(['---']*len(headers)),*[' | '.join(row) for row in rows],*['### '+h+'\n\n'+p for h,p in notes]])
 for values in CASES["KR" if kr else "EN"]:
  page(*values)
 return ''.join(pages),'\n\n'.join(md)
