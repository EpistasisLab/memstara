# The Methods build uses these editorial inputs when assembling the flow summary stop material.
"""Bilingual stop-decision diagram, grounded in the existing ReAct review."""
def build(Diagram, lang):
 t=lambda k,e:k if lang=='KR' else e
 d=Diagram(t('03 · 가설 생성의 ReAct는 언제 멈추는가?','03 · When does hypothesis-generation ReAct stop?'),t('종료 선택, 반복 한도, 저장 확인은 서로 다른 판단입니다.','Choosing to finish, reaching the turn cap and checking persistence are separate decisions.'))
 d.font=23
 d.node('choose',320,235,t('입력·관측을 보고\n모델이 다음 행동 선택','Model selects an action\nfrom input and observations'),430,100)
 d.node('isfinal',850,235,t('종료 응답?','Final response?'),330,150,'decision')
 d.node('end',1430,235,t('현재 호출 종료\n파이프라인 전체 종료 아님','Current invocation ends\nNot the entire pipeline'),470,100,'output')
 d.node('tools',850,450,t('요청 도구 실행\n결과를 다음 회차 입력에 추가','Execute requested tools\nAdd results to next-turn input'),450,105)
 d.node('cap',850,670,t('반복 한도 도달?\n이 사례는 최대 15회','Turn cap reached?\n15 turns in this case'),380,170,'decision')
 d.node('saved',1430,450,t('필수 질문·작업\n저장됐는가?','Required question / task\npersisted?'),370,170,'decision')
 d.node('next',1430,670,t('저장 확인 → 다음 단계\n질문 저장 시 별도 매핑 실행','Verified → next phase\nSaved question → mapping call'),460,110,'output')
 d.node('recover',1740,890,t('정책별 재시도\n검토 또는 실패 기록','Policy-specific retry,\nreview or failure record'),290,100,'recovery')
 d.edge('choose','isfinal','M535 235 H683')
 d.edge('isfinal','end','M1015 235 H1193',t('예','Yes'),1100,212)
 d.edge('isfinal','tools','M850 310 V395',t('아니오','No'),920,360)
 d.edge('tools','cap','M850 503 V583')
 d.edge('cap','choose','M660 670 H320 V287',t('아니오: 계속 탐색·수정 가능','No: exploration / revision can continue'),335,740)
 d.edge('cap','end','M1040 670 H1120 V235 H1193',t('예','Yes'),1080,635)
 d.edge('end','saved','M1430 285 V363')
 d.edge('saved','next','M1430 535 V613',t('예','Yes'),1475,575)
 d.edge('saved','recover','M1615 450 H1830 V838',t('아니오','No'),1775,570,True)
 d.rect(45,800,1450,155,'#e8f3f1')
 d.text(70,838,t('실제 Loop 73: 질문 저장과 종료 응답은 별개의 사건','Observed Loop 73: saving the question and ending the call are separate events'),25,'start',bold=True)
 d.text(70,886,t('1–7회: OKF 탐색  →  8회: 세 개념 제출·질문 1245 저장  →  9회: 종료 응답','Turns 1–7: browse OKF → turn 8: submit three concepts / save question 1245 → turn 9: finish'),23,'start')
 d.text(70,928,'max_iterations = 15   |   max_iterations_hit = false',22,'start')
 d.text(45,1000,t('로그는 종료 응답·반복 한도를 보여줍니다. 질문 수락·저장은 개념의 충분성이나 최적성을 입증하지 않습니다.','Logs show a final response or turn cap. Accepting and saving a question does not establish concept sufficiency or optimality.'),23,'start')
 d.text(45,1040,t('개념·변수가 얼마나 있어야 충분한지 자동 판정하는 명확한 기준과, 반복 예산 절반 시점의 알림은 확인되지 않았습니다.','No explicit automatic criterion for sufficient concepts / features, or halfway-through-budget reminder, was found in the review.'),23,'start')
 d.text(45,1080,t('실제 Whole Graph 사례는 세 개념을 제출하고 9회차에 종료했습니다. 15회 한도 소진 때문에 멈춘 것이 아닙니다.','The observed Whole Graph case submitted three concepts and ended on turn 9; it did not exhaust its 15-turn budget.'),23,'start')
 d.text(45,1120,t('이는 세 개념이 최적이거나 충분히 탐색했다는 뜻은 아닙니다. 호출 종료 후에는 필수 저장 결과를 별도로 확인합니다.','This does not establish that three concepts were optimal or exploration sufficient. Required saved outputs are checked separately.'),23,'start')
 d.text(45,1160,t('조사 근거: 실험 17 질문 생성·매핑 모델 입력 2,097개 요청과 엔진 코드. 기술 오류는 별도 복구·실패 경로를 따릅니다.','Review: 2,097 Experiment 17 generation / mapping model inputs and engine code. Technical errors follow separate recovery / failure paths.'),20,'start')
 d.text(45,1200,'9 / 12',18,'start',color='#637a88')
 return d

SUMMARY = {
 'KR': '에이전트의 종료 응답 또는 반복 한도로 호출이 끝납니다. 로그의 종료 기록만으로 개념이 충분하다는 판단의 이유는 확인할 수 없습니다.\n\n다만 “개념이나 변수가 얼마나 있어야 충분한가”를 자동으로 판정하는 명확한 기준은 확인되지 않았습니다. “반복 예산의 절반을 썼으니 마무리하라”는 알림도 확인되지 않았습니다.\n\n따라서 실제 Whole Graph 사례는 15회 한도를 소진해서 멈춘 것이 아니라, 세 개념을 제출한 뒤 9회차에 종료한 것입니다. 이것이 세 개념이 최적이거나 충분히 탐색했다는 의미는 아닙니다.',
 'EN': 'The agent can end an invocation with a final response; this record alone does not establish why its concepts were considered sufficient. If it continues, the system stops it when the iteration cap is reached.\n\nThe review did not identify an explicit automatic criterion for how many concepts or variables are sufficient, nor a reminder to wrap up halfway through the iteration budget.\n\nThe observed Whole Graph case therefore did not stop because it exhausted its 15-turn budget: it submitted three concepts and ended on turn 9. This does not establish that three concepts were optimal or that exploration was sufficient.'
}
