# Follow question_isolation.py for the content used by this rendering step.
"""Build a six-page, Korean reading guide. Render PDF with its companion script."""
from pathlib import Path
import json
from html import escape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/memstara_flowcharts/memstara_agent_quick_guide_KR.html'

STAGES = json.loads(Path(__file__).with_suffix(".json").read_text())

def box(label, body, cls=''):
    return f'<div class="box {cls}"><b>{escape(label)}</b><p>{escape(body)}</p></div>'

def page(title, subtitle, body, index):
    return f'<section class="page"><header>MEMSTARA · 쉽게 읽는 에이전트 흐름</header><h1>{title}</h1><p class="lead">{subtitle}</p>{body}<footer>2026-11-17 · 정상 경로 중심 / 실제 호출은 실행 정책에 따름 <span>{index} / 6</span></footer></section>'

overview = '<div class="overview">'
for i, (name, question, *_) in enumerate(STAGES):
    if i: overview += '<div class="arrow">↓</div>'
    overview += f'<a class="stage" href="#stage-{i+1}"><strong>{i+1:02d} {name}</strong><span>{question}</span></a>'
overview += '</div>'
overview += box('상자 사이에는 무엇이 이동하나요?', '가설·열 목록 → CSV·분할 → 모델·평가 → 해석 → 보고서. 공용 작업 저장소(블랙보드)와 파일 경로로 전달합니다.')
overview += '<h2>도구는 누가 호출하나요?</h2><div class="roles">'
overview += box('에이전트가 결정', 'LLM → Motoro 실행 루프 → MCP 도구 서버', 'small')
overview += box('컨트롤러가 결정', '파이프라인 코드 → MCP 도구 호출', 'small')
overview += box('서버가 계산', '도구 처리 코드 → 분할·학습·SHAP/LIME 계산', 'small')
overview += '</div><p class="note">Motoro는 에이전트 실행과 도구 호출을 연결합니다. 모든 계산이 LLM의 도구 선택을 거치는 것은 아닙니다. 아래 페이지에서 호출 주체를 구분합니다.</p>'
pages = [page('전체 흐름을 먼저 봅니다', '한 작업이 다섯 역할을 거쳐 최종 보고서가 되는 과정입니다.', overview, 1)]
for i, (name, question, inp, steps, out, example, note, source) in enumerate(STAGES, 1):
    content = box('받는 것 · INPUT', inp, 'input') + '<div class="arrow">↓</div>'
    content += '<div class="work"><h2>하는 일 · 도구 호출</h2>'
    for n,(title,detail) in enumerate(steps,1):
        if n > 1: content += '<div class="mini-arrow">↓</div>'
        content += f'<div class="step"><strong>{n}. {escape(title)}</strong><p>{escape(detail)}</p></div>'
    content += '</div><div class="arrow">↓</div>' + box('넘기는 것 · OUTPUT', out, 'output')
    content += box('구체적으로 보면', example, 'example')
    content += f'<p class="note">{escape(note)}</p><p class="source">근거: 상세 흐름도 {escape(source)}<br>실행 예시: 실험 19 / loop 69 / task 1183의 데이터 단계 기록. 이후 단계는 코드·선택 스킬에 따른 설명입니다.</p>'
    pages.append(page(f'{i:02d} {name} 에이전트', question, f'<div id="stage-{i}">{content}</div>', i+1))

CSS = '''
@page {size:A4;margin:0} *{box-sizing:border-box} body{margin:0;background:#e9eef3;color:#172a3a;font-family:"Noto Sans CJK KR","Noto Sans KR",sans-serif;font-size:15px;line-height:1.55}
.page{width:210mm;height:297mm;padding:15mm 17mm 18mm;margin:18px auto;background:white;position:relative;break-after:page}.page:last-child{break-after:auto}
header{font-size:11px;letter-spacing:1.5px;color:#557083} h1{font-size:29px;line-height:1.25;margin:18px 0 9px} .lead{font-size:17px;color:#526577;margin:0 0 23px} h2{font-size:16px;margin:12px 0} p{margin:5px 0 0} .box{padding:13px 17px;border:1px solid #cbd7df;border-radius:10px;margin:12px 0}.box b{font-size:13px;color:#34617a}.input{background:#f0f6fc}.output{background:#eef8f4}.example{background:#fff8e9;border-color:#edddb5}.arrow{text-align:center;color:#3b8296;font-size:23px;line-height:24px;margin:4px}.work{border-left:4px solid #497995;padding:1px 0 2px 16px}.step{background:#f7f9fb;padding:8px 12px;border-radius:6px}.step p{font-size:13px;color:#4c6170;overflow-wrap:anywhere}.mini-arrow{font-size:17px;line-height:19px;margin-left:18px;color:#638a9c}.note{font-size:13px;color:#4c6170;margin:13px 0}.source{font-size:10px;color:#72808b;line-height:1.5;margin-top:13px}footer{position:absolute;bottom:10mm;left:17mm;right:17mm;border-top:1px solid #dbe3e9;padding-top:8px;font-size:10px;color:#657888}footer span{float:right}.stage{display:flex;align-items:center;gap:22px;padding:14px 18px;background:#f0f6fa;border:1px solid #cadce8;border-radius:10px;text-decoration:none;color:inherit}.stage strong{min-width:90px;font-size:18px}.stage span{font-size:15px}.roles .box{margin:7px 0;padding:8px 14px}.roles p{font-size:14px}.roles b{font-size:12px}
@media print{body{background:white}.page{margin:0}}
@media screen and (max-width:800px){.page{width:100%;height:auto;min-height:100vh;padding:24px;margin:0 0 12px}footer{position:static;margin-top:24px}.stage{gap:10px}.stage strong{min-width:75px}}
'''
OUT.write_text('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Memstara 에이전트 흐름 — 쉬운 설명</title><style>'+CSS+'</style><body>'+''.join(pages)+'</body></html>')
print(OUT)
