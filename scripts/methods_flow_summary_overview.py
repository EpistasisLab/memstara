# The Methods build uses these editorial inputs when assembling the flow summary overview
# material.
"""Plain-language, one-page overview of the reviewed pipeline."""
import json
from pathlib import Path
from html import escape
STEPS = json.loads(Path(__file__).with_suffix(".json").read_text())
CSS='''.overview{display:block!important;box-sizing:border-box;padding:15mm 19mm;color:#183a49;font:12pt/1.55 "Noto Sans CJK KR",sans-serif}.overview h1{font-size:25pt;margin:0 0 2mm}.overview .intro{font-size:10.5pt;color:#607783;margin:0 0 5mm}.overview-grid{display:grid;grid-template-columns:1fr 1fr;gap:12mm}.overview article{margin:0 0 4mm;break-inside:avoid}.overview h2{font-size:14pt;margin:0 0 1mm;color:#19766e}.overview p{margin:0}.overview .react-note{padding:4mm;background:#e8f3f1;margin-top:3mm;font-size:11.5pt}.overview footer{font-size:8.5pt;color:#607783;margin-top:4mm;border-top:1px solid #c9dce0;padding-top:2mm}'''
def render(lang):
 i=0 if lang=='KR' else 1
 title=('전체 과정 한눈에 · 단계별 설명','The complete process · step by step')[i]
 intro=('왼쪽 1–5단계, 오른쪽 6–10단계 순서로 읽습니다.','Read steps 1–5 on the left, then 6–10 on the right.')[i]
 note=('ReAct의 역할: 각 에이전트 호출 안에서 “다음 행동 선택 → 도구 실행 → 결과 확인 → 계속 또는 종료”를 반복합니다. 한 회차는 개념 하나·변수 하나가 아니며, 자료 조회와 오류 수정에도 쓰입니다. 호출 종료 후 필수 저장 결과를 별도로 확인합니다. 미완료·오류는 정책별 재시도·검토·실패 경로로 처리하며, 모든 호출이 자동으로 다음 단계에 진입하지는 않습니다.','ReAct operates within each agent invocation: select an action → execute tools → observe results → continue or finish. A turn is not one concept or one variable; retrieval and error correction also consume turns. Required persisted outputs are checked separately after the call ends. Incomplete outputs and errors follow policy-specific retry, review or failure paths; not every invocation automatically advances.')[i]
 cards=['<article><h2>'+str(n)+'. '+escape(h[i])+'</h2><p>'+escape(p[i])+'</p></article>' for n,(h,p) in enumerate(STEPS,1)]
 foot='6 / 12'
 html='<section class="overview"><h1>'+escape(title)+'</h1><p class="intro">'+escape(intro)+'</p><div class="overview-grid"><div>'+''.join(cards[:5])+'</div><div>'+''.join(cards[5:])+'</div></div><p class="react-note">'+escape(note)+'</p><footer>'+foot+'</footer></section>'
 md='\n\n'.join(['## '+title,intro,*['### '+str(n)+'. '+h[i]+'\n\n'+p[i] for n,(h,p) in enumerate(STEPS,1)],note,foot])
 return html,md
