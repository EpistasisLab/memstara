# Follow question_isolation.py for the content used by this rendering step.
"""Build a six-page, Korean reading guide. Render PDF with its companion script."""
from pathlib import Path
from html import escape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/memstara_flowcharts/memstara_agent_quick_guide_KR.html'

STAGES = [
    ('가설', '무엇을 어떤 변수로 검증할까?',
     '예측 대상 + 선택된 가설 스킬 + 허용된 지식. 질문을 만든 뒤에는 CSV 열 목록도 받습니다.',
     [('질문 만들기', 'source-first 조건: okf_list_domains → okf_browse → propose_questions'),
      ('질문을 실제 CSV 열에 연결하기', 'claim_question → match_concepts / match_concept'),
      ('선택 근거와 작업 저장하기', '설정에 따라 review_candidate → create_task')],
     '질문·가설 / 입력 열 목록 / 정답 열 / 선택 근거·출처 / 검토 결과 → 데이터 에이전트',
     '실험 19 · 69번: 양극성장애와 공황장애 관련 개념을 CSV의 진단 열 2개에 연결했습니다.',
     '질문 생성과 CSV 매핑은 별도 호출입니다. No Knowledge 조건에서는 외부 지식을 조회하지 않습니다. 실제 추가 도구는 고정된 정책에 따릅니다.',
     'F03–08 · pipeline/question_isolation.py · mcp_servers/blackboard.py'),
    ('데이터', '가설을 검증할 데이터 파일을 준비합니다.',
     '가설 작업 + 원본 CSV + 선택된 입력 열·정답 열 + 시스템이 정한 분할 조건',
     [('현재 실험의 작업 받기', 'claim_task(task_type="data")'),
      ('지정한 열을 추출하기', 'slice_columns · 필요하면 describe_dataset'),
      ('파일 경로와 분할 계획 저장하기', 'submit_result · 서버가 분할을 수행·기록')],
     '추출 CSV 경로 / 사용·누락 열 / 저장된 분할 정보 / 한계 사항 → ML 에이전트',
     '실험 19 · 69번: 입력 열 2개 + HIV_DETECTABLE, 1,707행 유지. 학습 70%·평가 30%, 층화 분할과 지정 seed를 제출했습니다.',
     '데이터 에이전트는 이 사례에서 행 삭제나 결측값 대체를 하지 않았습니다. 데이터 분할 조건은 가설 에이전트가 정하지 않습니다.',
     'F11–12 · mcp_servers/data.py · data_allocation.py'),
    ('ML', '모델을 학습하고 예측 성능을 측정합니다.',
     '추출 CSV + 입력 X·정답 y + 저장된 분할 + 선택된 모델 스킬 + 설정 제약',
     [('작업과 설정 제약 읽기', 'claim_task(task_type="ml") → get_ml_configuration'),
      ('허용 범위에서 학습 설정 제출하기', 'train_and_score · 서버가 전처리·학습·평가'),
      ('평가 결과 저장하기', 'submit_result · 서버가 실제 평가 파일을 검증')],
     '학습 모델 / 성능 지표 / 사용 변수 / 분할·평가 산출물 → 해석 단계',
     '69번에서 선택된 모델 스킬은 XGBoost입니다. 두 진단 열로 HIV_DETECTABLE을 예측하도록 분석합니다. 이 페이지는 그 실행의 성능 수치를 제시하지 않습니다.',
     '결측값 처리 통계는 학습 데이터에서만 계산합니다. 실제 모델 학습은 LLM이 숫자를 작성하는 과정이 아니라 서버의 학습 코드 실행입니다.',
     'F13–15 · mcp_servers/ml.py · paired_ml.py'),
    ('해석', '어떤 변수가 예측에 기여했는지 설명합니다.',
     '저장된 모델·성능 + 동일한 분할의 SHAP/LIME 근거 + 선택된 해석 스킬',
     [('분석 결과 받기', 'claim_task(task_type="interpret")'),
      ('수치 근거를 읽고 의미 설명하기', '서버가 SHAP/LIME 근거를 준비·검증 · 에이전트는 설명 작성'),
      ('해석 저장하기', 'submit_result')],
     '예측 기여도에 대한 해석 / 근거 연결 / 한계 → 보고서 에이전트',
     '69번의 선택 스킬은 SHAP입니다. 양극성장애·불안발작 열의 예측 기여도를 해석하는 경로입니다.',
     'SHAP/LIME 계산은 백엔드 코드가 수행합니다. LLM이 SHAP 도구를 반드시 직접 호출하는 구조는 아닙니다. 예측 기여도는 인과효과가 아닙니다.',
     'F16–18 · specialist_xai.py · mcp_servers/blackboard.py'),
    ('보고서', '가설부터 해석까지 하나의 설명으로 정리합니다.',
     '현재 실행의 가설·모델 성능·완료된 해석 + 허용된 지식 근거 + 보고서 스킬',
     [('컨트롤러가 현재 결과 모으기', '컨트롤러 → read_results · 범위와 해석 완료 여부 검증'),
      ('보고서 에이전트가 설명 작성하기', 'specialist 경로: 준비된 입력을 받고 외부 도구 목록은 tools=[]'),
      ('검토 후 보고서 저장하기', '컨트롤러가 길이·인용 등을 검토하고 응답·상태 저장')],
     '실행별 설명문 / 보고 상태 / 근거와 한계. 마지막에 실행별 보고서를 모읍니다.',
     '보고서는 “어떤 질문을 어떤 변수로 검증했고, 어떤 성능과 해석이 나왔는지”를 연결합니다.',
     '여기는 specialist 보고 경로입니다. 역사적·다른 정책의 보고 경로에는 도구 허용 범위가 다를 수 있습니다.',
     'F19–21 · specialist_explanation.py · pipeline/board.py'),
]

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
