# The Methods build uses these editorial inputs when assembling the flow summary qa material.
"""Bullet-format Q&A appendix shared by both flow summary editions."""
import json
from pathlib import Path
from html import escape
import re
from methods_meeting_questions import items as source_items
from copy import deepcopy
items = deepcopy(source_items)
for item in items:
 item['refs'] = re.split(r';?\s*meeting\s', item['refs'], flags=re.I)[0].strip()
 item['answer'] = tuple(value.replace(' Random / All / Hybrid는 별도 선택 정책입니다.', '').replace(' Random / All / Hybrid use distinct selection policies.', '') for value in item['answer'])

# Presentation text is independent of transcript metadata; original source data stay untouched.
for item in items:
 item.pop('time', None)
 item.pop('quote', None)
 item['refs'] = ''
updates = json.loads(Path(__file__).with_suffix(".json").read_text())
for index,fields in updates.items():
 items[int(index)].update(fields)
CSS = '''.qa-page{display:block!important;box-sizing:border-box;padding:16mm 19mm;font:11.5pt/1.55 "Noto Sans CJK KR",sans-serif;color:#183a49}.qa-page h1{font-size:23pt;margin:0 0 3mm}.qa-page .lead{font-size:10pt;color:#607783;margin:0 0 6mm}.qa-grid{display:grid;grid-template-columns:1fr 1fr;gap:12mm}.qa-card{break-inside:avoid;margin:0 0 5mm;padding:0 0 4mm;border-bottom:1px solid #c9dce0}.qa-card h2{font-size:13pt;margin:0 0 2mm}.qa-card ul{padding-left:5mm;margin:2mm 0}.qa-card li{margin:0 0 2mm}.qa-card b{color:#19766e}.qa-ref{font-size:8pt;color:#627d88}.qa-page footer{font-size:9pt;color:#627d88;margin-top:4mm;border-top:1px solid #c9dce0;padding-top:2mm}'''
def render(lang):
 idx=0 if lang=='KR' else 1;pick=lambda a,b:a if idx==0 else b
 html=[];md=['## '+pick('주요 질문과 답변','Key questions and answers')]
 groups=[items[:5],items[5:10],items[10:14],items[14:]]
 for page,group in enumerate(groups):
  cards=[]
  for item in group:
   fields=[(pick('질문의 뜻','What was requested'),item['request'][idx]),(pick('답변','Answer'),item['answer'][idx]),(pick('추가 확인·결정','Open check / decision'),item['open'][idx])]
   cards.append('<article class="qa-card"><h2>'+escape(item['title'][idx])+'</h2><ul>'+''.join('<li><b>'+escape(label)+':</b> '+escape(value)+'</li>' for label,value in fields)+'</ul><div class="qa-ref">'+escape(item['refs'])+'</div></article>')
   md+=['### '+item['title'][idx],'\n'.join('- **'+label+'**: '+value for label,value in fields)]
  mid=(len(cards)+1)//2
  html.append('<section class="qa-page"><h1>'+pick('주요 질문과 답변','Key questions and answers')+' · '+str(page+1)+' / 4</h1><p class="lead">'+pick('가설 생성, 변수 선택, 반복과 종료, 연구 설계에 관한 질문과 답변입니다.','Questions and answers about hypothesis generation, variable selection, iteration, stopping and study design.')+'</p><div class="qa-grid"><div>'+''.join(cards[:mid])+'</div><div>'+''.join(cards[mid:])+'</div></div><footer>'+str(page+13)+' / 16</footer></section>')
 return ''.join(html),'\n\n'.join(md)
