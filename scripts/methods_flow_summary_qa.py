# The Methods build uses these editorial inputs when assembling the flow summary qa material.
"""Bullet-format Q&A appendix shared by both flow summary editions."""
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
updates = {
 0: {'open': ('현재 지시문과 과거 실행의 지시문은 다를 수 있습니다. 특정 실행의 동작은 그 실행에 저장된 입력으로 확인해야 합니다.', 'Current instructions may differ from those used previously. Verify an execution against its own saved inputs.')},
 2: {'request': ('개념을 실제 변수에 연결하는 단계와 이후 데이터 준비·학습 단계를 구분합니다.', 'Distinguish concept-to-variable mapping from subsequent data preparation and training.'), 'open': ('매핑은 ML 학습 전에 수행됩니다. 구체적인 검색 방식과 후보 선택 기준은 적용 설정을 확인해야 합니다.', 'Mapping occurs before ML training. The retrieval method and candidate-selection criteria depend on the applicable settings.')},
 3: {'open': ('변수 이름·설명의 구체적인 결합 방식과 유사도 기준은 검색 설정과 실제 반환 결과를 확인해야 합니다.', 'The exact use of variable names and descriptions and similarity criteria require the retrieval settings and actual responses.')},
 6: {'request': ('반복 횟수와 개념 수, 도구 호출 수, 변수 수의 관계를 구분합니다.', 'Distinguish iterations from concept counts, tool calls and variable counts.'), 'open': ('한 회차를 개념 하나로 해석하면 안 됩니다. 실제 질문 생성과 매핑 기록에서도 회차 수와 도구 호출 수는 다릅니다.', 'A turn should not be interpreted as one concept. Observed generation and mapping records also show different turn and tool-call counts.')},
 8: {'answer': ('답할 정보가 충분하면 종료하라는 공통 지시가 있으며 반복 한도 이전에 끝낼 수 있습니다. 적은 변수 수만으로 종료 이유나 탐색의 충분성을 판단할 수는 없습니다.', 'A common instruction permits completion when enough information is available, before the iteration cap. A small predictor set alone does not establish why the call ended or whether exploration was sufficient.'), 'open': ('반복 예산의 절반 시점에 마무리를 유도하는 자동 알림은 확인되지 않았습니다. 개념·변수의 충분성을 자동 판정하는 명확한 기준도 확인되지 않았습니다.', 'No automatic halfway-budget reminder was found. An explicit automatic criterion for concept or feature sufficiency was also not identified.')},
 11: {'open': ('포함 빈도는 각 결과의 실제 변수 목록으로 집계해야 합니다. 변수 수가 적어진 이유는 해당 실행의 선택·매핑·종료 기록으로 확인해야 합니다.', 'Inclusion frequency must be counted from actual variable lists. Explain smaller predictor sets using the corresponding selection, mapping and termination records.')},
 12: {'open': ('예측력과 새로움의 우선순위, 평가 기준은 연구 설계에서 별도로 정해야 합니다. 제안된 기준을 이미 적용된 기준처럼 기술하지 않습니다.', 'The priority and assessment of predictiveness and novelty must be specified in the study design. Proposed criteria should not be presented as already implemented.')},
 14: {'answer': ('가능한 설계는 지식 기반 가설을 무작위 기준선과 비교한 뒤, 선택된 지식 기반 방식·내부 지식 방식·혼합 방식을 비교하는 것입니다. 이는 설계안이며 이미 수행된 실험을 뜻하지 않습니다.', 'One possible design first compares knowledge-based hypotheses with a random baseline, then compares a selected knowledge-based approach, internal knowledge and a hybrid. This is a proposed design, not evidence of a completed experiment.'), 'open': ('변수 수, 반복 단위, 데이터 분할·평가 조건을 미리 정하고, 우수한 방식을 고르는 자료와 최종 평가 자료의 독립성을 확보해야 합니다.', 'Predefine predictor counts, replication units, splits and evaluation conditions, and separate selection of the preferred approach from final evaluation.')},
 15: {'answer': ('기존 변수 집합에서 CD4를 제거하는 비교와 처음부터 CD4 없이 생성된 가설은 다른 분석입니다. 이를 구분해야 하며 박스플롯만으로 성능 차이의 통계적 유의성을 확정하지 않습니다.', 'Removing CD4 from an existing predictor set differs from generating a hypothesis without CD4 from the outset. These analyses must be distinguished; boxplots alone do not establish statistical significance.'), 'open': ('재실행 범위는 변경한 지시문과 분석 조건에 따라 정해야 합니다. 기존 결과의 재정리와 새로운 모델 학습은 구분합니다.', 'The scope of reruns depends on changed instructions and analysis conditions. Reorganizing existing results is distinct from new model training.')},
 16: {'request': ('각 단계가 받는 입력, 수행하는 작업, 다음 단계로 전달하는 결과와 반복·종료 조건을 설명합니다.', 'Describe each stage’s inputs, actions, outputs and iteration and termination conditions.'), 'answer': ('Methods는 가설 생성·변수 매핑, 데이터 준비, 학습·평가, 결과 해석, 최종 설명의 연결을 보여줘야 합니다. 오류 처리와 근거의 한계도 설명해야 합니다.', 'Methods should connect hypothesis generation and mapping, data preparation, training and evaluation, interpretation and final explanation. Error handling and evidence limitations also need explanation.'), 'open': ('일반 과학자가 연구 과정을 이해할 수 있도록 설명하고, 필요한 분석 설정을 빠뜨리지 않되 불필요한 구현 세부사항은 구분합니다.', 'Explain the process for a general scientific audience, retaining necessary analytical settings while separating unnecessary implementation details.')},
 17: {'answer': ('실제 작동, 제안된 변경과 미확인 사항을 구분하고, 작성된 설명을 사용한 지시문과 실행 기록에 대조합니다.', 'Separate actual behavior, proposed changes and unresolved questions, and compare the description with the instructions and execution records used.'), 'open': ('검토 자료에는 Methods, 실제 사용 지시문과 남은 확인 항목을 포함합니다. 연구 목적과 평가 기준이 설명된 절차와 일치하는지도 확인해야 합니다.', 'Review materials should include Methods, actual instructions and outstanding checks. Confirm that the study objectives and assessment criteria match the described procedure.')},
}
for index,fields in updates.items():
 items[index].update(fields)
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
