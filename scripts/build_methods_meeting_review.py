# The companion build_methods_meeting_review_pdf.cjs renders the generated material for
# distribution.
"""Paired meeting questions, requirements and evidence-based Methods answers."""
from pathlib import Path
from html import escape
import json
ROOT=Path(__file__).resolve().parents[1];D=ROOT/'docs'/'memstara_flowcharts'
from methods_meeting_questions import items
for lang,idx in [('KR',0),('EN',1)]:
 pick=lambda p:p[idx];kr=lang=='KR';title=pick(('회의에서 요구한 Methods: 질문·답변·미확인 사항','Methods requested in the meeting: questions, answers and open items'))
 intro=pick(('사용자 제공 SRT의 타임스탬프를 근거로 질문을 주제별로 묶었습니다. 발언자 이름은 추정하지 않았습니다. 회의의 추측·제안은 구현 사실과 구분합니다. 영어판이 기준본입니다.','Questions are grouped by topic from the user-supplied SRT timestamps. Speakers are not inferred. Meeting assumptions and proposals are distinguished from implementation facts. English is authoritative.'))
 md=[f'# {title}',intro,'<!-- repair-citations: off -->'];sections=[]
 for page in range(6):
  cards=[]
  for it in items[page*3:page*3+3]:
   fields=[(pick(('요구사항','Request')),pick(it['request'])),(pick(('현재 확인한 답변','Evidence-based answer')),pick(it['answer'])),(pick(('확인·결정이 남은 부분','Open check / decision')),pick(it['open']))]
   md.extend(['## '+pick(it['title']),it['time']+'\n\n> '+it['quote']]+[f'**{k}** — {v}' for k,v in fields]+['Methods reference: '+it['refs']])
   cards.append('<article><h2>'+escape(pick(it['title']))+'</h2><div class="quote">'+escape(it['time'])+' · “'+escape(it['quote'])+'”</div>'+''.join('<p><b>'+escape(k)+'</b> '+escape(v)+'</p>' for k,v in fields)+'<div class="ref">Methods reference: '+escape(it['refs'])+'</div></article>')
  sections.append('<section><header><span>MEMSTARA / MEETING REQUIREMENTS</span><h1>'+escape(title)+'</h1><p>'+escape(intro)+'</p></header>'+''.join(cards)+'<footer>'+str(page+1)+' / 6 · '+pick(('회의 원문 → 요구사항 → 확인한 동작 → 남은 검토','Meeting excerpt → request → verified behavior → remaining review'))+'</footer></section>')
 md.extend(['## '+pick(('근거와 범위','Evidence and scope')),f'[Detailed source citations](memstara_methods_flowcharts_{lang}.md) · [Trace provenance](memstara_visual_methods_react_evidence.json)\n\n'+pick(('이 부록은 새 코드 감사나 모든 과거 실행의 재검증을 주장하지 않습니다. 앞서 수행한 운영 코드 검토와 실제 사례를 회의 질문에 대응시킨 검토용 문서입니다.','This appendix does not claim a new code audit or revalidation of all historical runs. It maps the prior production-source review and actual cases to meeting questions.')),'<!-- repair-citations: on -->'])
 css='@page{size:A4;margin:12mm 14mm}*{box-sizing:border-box}body{margin:0;color:#193b49;font:9pt/1.5 "Noto Sans CJK KR",sans-serif}section{break-after:page}section:last-child{break-after:auto}header{border-bottom:2px solid #238a7d;padding-bottom:6px}header span{font-size:7pt;letter-spacing:1px;color:#238a7d}h1{font-size:17pt;margin:5px 0}header p{font-size:8pt;margin:3px 0}article{margin-top:13px;border-bottom:1px solid #d0dfe5;padding-bottom:10px;break-inside:avoid}h2{font-size:12pt;margin:0 0 5px}.quote{font-size:8pt;background:#edf5f6;padding:5px 8px}p{margin:5px 0}b{color:#14796f}.ref{font-size:7pt;color:#627d8b}footer{font-size:7pt;margin-top:12px;color:#627d8b}'
 base=D/f'memstara_methods_meeting_review_{lang}';base.with_suffix('.md').write_text('\n\n'.join(md)+'\n');base.with_suffix('.html').write_text('<!doctype html><html><head><meta charset="utf-8"><style>'+css+'</style></head><body>'+''.join(sections)+'</body></html>')
 print(base.name,len(items),'questions')
