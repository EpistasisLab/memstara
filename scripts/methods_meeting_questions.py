# The Methods build uses these editorial inputs when assembling the meeting questions material.
"""Shared, bilingual meeting questions and evidence-based answers."""
items=[]
def add(time,quote,title,request,answer,open_,refs):items.append(dict(time=time,quote=quote,title=title,request=request,answer=answer,open=open_,refs=refs))
add('14:33–17:49','look at this feature list and select something from it?',
('Q01. No Knowledge는 무엇을 보고 개념을 만드는가?','Q01. What informs No Knowledge concept generation?'),
('타깃과 사전학습 지식으로 개념을 먼저 생성하는지, 전체 변수 목록·설명을 보고 선택하는지 구분하라는 요구입니다.','Distinguish concept generation from the target and pretrained knowledge from selection after viewing the full feature catalogue.'),
('검토한 데이터셋을 보지 않는 질문 생성은 매핑과 분리됩니다. NK 질문 호출은 외부 OKF 없이 질문을 제출하며, 전체 CSV 변수 목록을 질문 입력으로 제공하는 경로와 다릅니다. 이후 매핑 호출은 반환된 후보를 볼 수 있습니다.','The reviewed question invocation without dataset access is separate from mapping. NK submits questions without external OKF; it is distinct from supplying the full CSV catalogue as question input. The later mapping invocation can see returned candidates.'),
('회의 때 화면에 보인 프롬프트, 실험 17의 저장 프롬프트, 현재 수정본을 동일한 것으로 간주하면 안 됩니다. 과거 호출의 실제 입력은 해당 trace로 확인해야 합니다.','Do not equate the prompt shown at the meeting, Experiment 17 saved prompts and current edits. Historical inputs require the corresponding traces.'),'F03, F06, F09')
add('16:45–17:49; 30:31–31:19','we have to make sure the agents can’t access the CSV.',
('Q02. CSV 문구 삭제와 실제 접근 차단은 같은가?','Q02. Does removing CSV wording prevent access?'),
('프롬프트 정리뿐 아니라 가설 생성의 도구 허용 목록·입력·메모리에서 직접 데이터 접근이 가능한지 검증하라는 요구입니다.','Audit tool allowlists, inputs and memory for direct data access, in addition to cleaning prompt wording.'),
('데이터셋을 보지 않는 질문 단계는 격리된 호출이고 episodic memory를 끕니다. source-first OKF와 NK는 서로 다른 제한된 도구 구성을 사용합니다. 데이터 처리는 Data 도구가, 후보 검색은 matcher가 담당합니다.','Questions generated without dataset access use an isolated invocation with episodic memory disabled. Source-first OKF and NK have different restricted tool sets. Data tools process data; the matcher retrieves candidates.'),
('문구 삭제만으로 보안 경계를 증명할 수 없습니다. 실제 실행별 컨텍스트·도구·반환값 감사가 필요하며, 현재 구조를 과거 모든 실행의 무접근 증명으로 확대하지 않습니다.','Wording alone cannot prove isolation. Run-specific context, tool and response audits are needed; current structure is not proof for every historical run.'),'F03, F06, F11')
add('17:58–20:14; 31:54–34:55','I thought the mapping happens in the ML uh agent.',
('Q03. 개념을 실제 변수로 연결하는 주체와 시점은?','Q03. Who maps concepts to variables, and when?'),
('가설 단계인지 ML 단계인지 팀의 서로 다른 이해를 해소하고, 입력·호출·반환·다음 단계 전달을 명시하라는 요구입니다.','Resolve disagreement over hypothesis-stage versus ML-stage mapping; specify inputs, calls, returns and handoff.'),
('일반 경로는 질문 저장 후 가설 매핑 단계에서 matcher로 후보를 받고 선택 변수를 create_task에 저장합니다. Data는 그 선택으로 데이터를 준비하고 ML은 검증된 데이터를 학습합니다. Random / All / Hybrid는 별도 선택 정책입니다.','Normally, after question persistence, hypothesis mapping retrieves matcher candidates and saves selected variables through create_task. Data prepares those variables; ML trains on validated data. Random / All / Hybrid use distinct selection policies.'),
('회의에서 “ML에서 매핑한다”는 발언은 확인된 구현 설명이 아닙니다. matcher의 embedding 모델·카탈로그 필드·검색 한도는 별도 matcher 사양에 정확히 명시해야 합니다.','The meeting statement that mapping occurs in ML is not verified implementation. Embedding model, catalogue fields and retrieval limits need an explicit matcher specification.'),'F06, F07, F11, F13')
add('18:15–19:14; 32:41–33:26','it doesn’t see in a list, yeah.',
('Q04. Matcher는 무엇을 반환하고 에이전트는 무엇을 볼 수 있는가?','Q04. What does the matcher return, and what can the agent see?'),
('전체 변수 목록 제공과 개념 질의에 대한 후보 반환을 구분하고, 이름·설명·유사도 정보의 범위를 설명하라는 요구입니다.','Distinguish full-catalogue exposure from query-specific candidates, including names, descriptions and similarity information.'),
('매핑은 검색 결과의 실제 열과 receipt를 바탕으로 저장되며 create_task가 질의·데이터·열의 일치와 선택 근거를 검사합니다. 질의에 맞는 후보를 보는 것과 원본 환자 행을 직접 읽는 것은 다른 경로입니다.','Mapping persistence uses retrieved real columns and receipts. create_task checks query, dataset, column identity and selection evidence. Seeing query-specific candidates is distinct from reading raw patient rows.'),
('회의의 “이름과 설명 양쪽에 cosine matching”은 요구된 설명입니다. 정확한 전처리·결합 방식·threshold는 이 개요만으로 확정하지 않으며 matcher 코드·실제 응답으로 확인해야 합니다.','The meeting description of cosine matching against names and descriptions needs verification. Exact preprocessing, combination and thresholds require matcher code and actual responses.'),'F06, F07')
add('35:03–35:55','what if the semantic matcher returns nothing?',
('Q05. 매칭 결과가 없거나 부적합하면 어떻게 되는가?','Q05. What happens when matching returns nothing or unsuitable candidates?'),
('빈 결과·불만족 후보·작업 미저장을 구분하고 재질의, 질문 교체, 재시도 소진 이후의 상태를 설명하라는 요구입니다.','Distinguish empty results, unsuitable candidates and absent tasks; explain re-query, question replacement and exhausted recovery.'),
('에이전트는 도구 피드백으로 수정할 수 있고, 호출자가 저장된 task 존재를 다시 검사합니다. 매핑 복구에서 후보 재시도·질문 재생성이 가능하며, same_item과 defer 정책에 따라 검토 대기 또는 허용된 진행으로 갈립니다.','The agent may revise from tool feedback; the caller rechecks for a persisted task. Mapping recovery can retry candidates or regenerate questions, with same_item and deferral policies deciding review pauses or permitted advancement.'),
('“매칭이 없으면 바로 죽는다”는 일반 규칙이 아닙니다. 실험 17의 same_item 경로는 반복·검토 일시정지하며, 기술 실패는 별도로 중단됩니다.','No match does not universally mean immediate termination. Experiment 17 uses same-item retries and review pauses; technical failures stop separately.'),'F05, F08, F21–23')
add('33:55–34:55; 38:05–38:38','it could pick all three, it’s gonna pick one',
('Q06. 한 개념이 여러 변수에 연결될 수 있는가?','Q06. Can one concept map to multiple variables?'),
('개념 수와 선택 변수 수를 분리하고, 복수 후보 중 선택 규칙·중복 제거·타깃 제외를 설명하라는 요구입니다.','Separate concept counts from selected-feature counts; explain candidate selection, deduplication and target exclusion.'),
('매핑은 개념과 실제 열의 연결을 저장하고, 저장 검증은 요청된 개념의 커버리지와 선택 열 일치를 확인합니다. 개념 수, 후보 수, 최종 열 수는 동일한 수량이 아닙니다.','Mapping stores concept-to-column links; persistence validates concept coverage and exact selected columns. Concepts, candidates and final columns are different quantities.'),
('개념 하나당 항상 한 변수라는 제한을 가정하면 안 됩니다. 특정 실험의 다대일·일대다 사례와 선택 개수는 저장된 mapping receipt로 제시해야 합니다.','Do not assume one feature per concept. Show concrete many-to-one or one-to-many cases and counts using saved mapping receipts.'),'F06, F07')
add('35:59–36:17; 37:44–39:05; 42:04–43:36','Each React loop is one concept.',
('Q07. ReAct 한 번은 개념 하나인가?','Q07. Is one ReAct turn one concept?'),
('회의에서 충돌한 설명을 해소하고, 반복 단위와 개념·도구 호출·변수 수의 관계를 정확히 정의하라는 핵심 요구입니다.','Resolve conflicting meeting explanations and define the unit of iteration versus concepts, tool calls and variables.'),
('검토한 구현에서 한 turn은 관측·모델 응답·도구 처리 단위입니다. 여러 도구 호출을 포함할 수 있고 matcher 질의도 여러 개념을 묶을 수 있습니다. 지식 탐색에만 쓰이는 turn도 있습니다.','In the reviewed implementation a turn is an observe/model-response/tool-processing unit. It may contain multiple tool calls, and matcher queries may batch concepts. Some turns perform only knowledge exploration.'),
('따라서 인용한 발언을 현재 Memstara의 사실로 쓰면 안 됩니다. 기존 실제 사례 문서는 질문·매핑 trace를 분리해 turn 수와 도구 수가 다름을 보여줍니다.','The quoted statement must not be presented as a Memstara fact. The existing case document separates question and mapping traces and shows different turn and tool counts.'),'F09, F24; memstara_visual_methods_react_evidence.json')
add('35:50–36:05; 39:05–40:04; 41:57–43:36','the max iteration is 15 times',
('Q08. 최대 반복 수와 종료 조건은 무엇인가?','Q08. What are the iteration cap and stopping conditions?'),
('설정값의 위치·적용 단위·조기 종료·한도 도달·미저장 결과 처리를 설명하라는 요구입니다.','Specify the configuration, scope, early termination, cap exhaustion and handling of missing persisted results.'),
('검토한 ReAct 기본 한도는 호출당 15 turns입니다. final_answer 또는 허용된 implicit final로 먼저 종료할 수 있습니다. 한도에 도달해 반환되어도 호출자는 저장된 질문·task·결과를 별도로 확인합니다.','The reviewed default is 15 ReAct turns per invocation. final_answer or a permitted implicit final may terminate earlier. Returning at the cap does not replace the caller’s persistence checks.'),
('15는 전체 실험의 총 시도 수가 아닙니다. 응답·인수 복구 최대 6회, artifact 복구, 질문 재생성 및 매핑 복구는 서로 다른 계층입니다.','Fifteen is not the experiment-wide attempt budget. Up to six response/argument repairs, artifact recovery, question regeneration and mapping recovery are separate layers.'),'F05, F08, F09, F24')
add('39:24–40:39; 44:26–44:47','you don’t have to use all of your iterations.',
('Q09. 충분하면 일찍 끝내며, 중간 경고가 있는가?','Q09. Can it finish early, and is there a halfway warning?'),
('좋은 가설이 확보되면 모든 반복을 쓰지 않아도 된다는 지시와, 반복 예산 경고의 필요성을 검토하라는 요구·제안입니다.','Review early-stop instructions and whether iteration-budget warnings should be added.'),
('현재 루프는 명시적 종료를 허용하므로 모든 15 turns 사용이 필수는 아닙니다. 하지만 feature 수가 적다는 사실만으로 조기 종료했거나 예산이 충분했다고 결론낼 수 없습니다.','The loop permits explicit termination; using all 15 turns is not mandatory. A small feature set alone does not establish early termination or adequate budget.'),
('회의의 “절반에서 경고한다”는 다른 구현 경험입니다. Memstara에도 구현됐다고 쓰지 않습니다. 경고·조기 종료 문구의 도입 여부는 프롬프트/런타임을 별도 검토할 항목입니다.','The halfway warning was experience from another implementation, not proof of a Memstara feature. Adoption requires separate prompt/runtime review.'),'F09; actual ReAct cases')
add('37:19–37:44; 41:05–41:52','the new concept always comes from the the knowledge',
('Q10. 개념 출처와 이전 후보의 피드백은 어떻게 통제되는가?','Q10. How are concept provenance and candidate feedback controlled?'),
('OKF 개념은 근거에 묶이는지, NK는 내부 지식인지, 반환된 후보를 보고 후속 개념을 만드는지 구분하라는 요구입니다.','Distinguish OKF-grounded concepts, NK internal knowledge and feedback from returned candidates into later concepts.'),
('source-first 경로는 질문 전에 OKF 출처를 요구하고, 질문 생성은 매핑과 분리합니다. 같은 매핑 호출의 도구 응답은 후속 turn에 보일 수 있으나, 이를 격리된 질문 생성에 전체 목록이 제공된 것으로 해석할 수는 없습니다.','Source-first requires OKF evidence before questions; question generation and mapping are separate. Tool responses can inform later turns within a mapping invocation, but this does not mean isolated question generation received the full catalogue.'),
('복구 시 생성되는 새 질문에 어떤 feedback이 전달되는지는 별도 호출 입력을 봐야 합니다. “한 번 본 변수는 영구 기억한다” 또는 “아무 피드백도 없다”는 단정은 피합니다.','Inspect recovery-invocation inputs to determine feedback into regenerated questions. Neither permanent memory nor zero feedback should be assumed.'),'F03–08, F09')
add('44:55–45:45','I kind of want to try to level the playing field.',
('Q11. OKF와 NK의 반복 예산은 공정한가?','Q11. Are OKF and NK iteration budgets comparable?'),
('OKF는 탐색에 반복을 쓰고 NK는 바로 개념을 만들 수 있어 동일 cap이 동일 작업 기회를 뜻하는지 검토하라는 요구입니다.','Assess whether an identical cap gives comparable opportunity when OKF must spend turns on retrieval and NK need not.'),
('도구 탐색도 ReAct turns를 소비하므로 같은 15라는 수치만으로 동일한 탐색 비용이나 개념 생성 기회를 보장하지 않습니다. 질문과 매핑의 호출·도구 횟수는 분리해서 측정해야 합니다.','Retrieval consumes ReAct turns. An identical cap does not guarantee equal retrieval cost or concept-generation opportunity. Measure question and mapping invocations and tool calls separately.'),
('실제 trace에서 탐색/매핑/수정 turn, 지연, 비용, cap 도달률을 비교한 후 예산 설계를 결정해야 합니다. 현재 자료만으로 성능 차이의 원인이 반복 예산이라고 확정하지 않습니다.','Compare exploration/mapping/repair turns, latency, cost and cap-hit rates before choosing budgets. Available evidence does not establish budget imbalance as the cause of performance differences.'),'F03, F09; actual ReAct cases')
add('11:37–13:43; 39:24–39:43','how many features did each of them select?',
('Q12. 변수 수와 CD4 선택 빈도는 어떻게 설명할 것인가?','Q12. How should feature counts and CD4 frequency be explained?'),
('각 결과의 실제 선택 변수 수·CD4 포함 여부를 표로 확인하고, 적은 변수 수가 cap 때문인지 분리하라는 요구입니다.','Tabulate actual feature counts and CD4 inclusion per result; distinguish a small feature set from a cap effect.'),
('Methods에는 선택 변수의 저장 위치와 개념→변수 추적을 설명하고, 결과에는 task별 목록·고유 열 수·CD4 계열 포함 여부를 표시해야 합니다. 이 흐름도는 그 전달 및 저장 위치를 보여줍니다.','Methods should identify persisted features and concept-to-variable traceability. Results should show task-level lists, unique counts and CD4-family inclusion; the swimlane locates those handoffs and stores.'),
('회의의 “대부분 포함”은 정확한 빈도 집계가 아닙니다. 이 부록에서는 새 빈도나 성능 수치를 만들어 넣지 않았으며, 변수 수 감소 원인도 trace 없이 확정하지 않습니다.','The meeting’s “most” is not an exact frequency. This appendix adds no invented counts or performance values and does not assign a cause without traces.'),'F06–09; Experiment 17 result artifacts')
add('22:18–23:14; 24:07–25:40; 27:03–28:06','Judge the quality of a hypothesis by its novelty, not by its predictiveness',
('Q13. 연구 목표는 예측 성능인가, 새로운 가설인가?','Q13. Is the objective prediction or novel hypotheses?'),
('성능과 새로움의 평가 축을 구분하고, 에이전트 프롬프트와 비교 실험이 같은 연구 질문을 겨냥하도록 합의하라는 요구입니다.','Agree on predictive versus novelty objectives so prompts and comparisons address the same research question.'),
('현재 파이프라인은 선택된 입력으로 ML 평가를 수행하고 근거·해석·보고서를 저장합니다. 높은 AUROC 자체가 새로운 가설을 뜻하지 않으며 낮은 성능이 새로움을 증명하지도 않습니다.','The pipeline evaluates selected inputs and stores evidence, interpretations and reports. High AUROC does not establish novelty, and low performance does not prove it either.'),
('인용 문장은 프롬프트 수정 제안입니다. 이미 적용된 목표나 합의된 novelty 지표로 쓰지 않습니다. 1차 목적·보조 목적·판정 규칙은 팀의 설계 결정이 필요합니다.','The quote is a proposed prompt change, not an implemented objective or agreed novelty metric. Primary and secondary aims and judgment rules need a team decision.'),'F07, F13–20; meeting 22:18–28:06')
add('23:14–23:58','highlight features that came from link predictions?',
('Q14. Predicted link/path의 새로움을 어떻게 표시하는가?','Q14. How should predicted-link/path novelty be marked?'),
('실제 관측된 graph 근거와 link prediction 근거를 분리하고, 선택 변수까지 출처를 추적하라는 요구입니다.','Separate observed-graph evidence from predicted-link evidence and trace provenance through to selected variables.'),
('create_task는 출처와 검토 정보를 보존하는 경로를 갖습니다. Methods에는 출처 검증을, 결과에는 개념→변수→OKF 근거를 연결해야 합니다. Graph에 없다는 것과 문헌에 없다는 것은 다른 주장입니다.','create_task includes provenance and review persistence. Methods should describe provenance checks; results should connect concepts, variables and OKF evidence. Absence from a graph differs from absence from literature.'),
('모든 선택 변수가 predicted 여부로 완전 태깅되었다는 주장은 이 부록에서 검증하지 않았습니다. 실제 receipt의 태그 누락과 문헌 새로움은 별도 감사·평가가 필요합니다.','This appendix does not establish complete predicted-link tagging for all selected features. Missing receipt tags and literature novelty need separate audits and assessment.'),'F03, F07; meeting 23:14–23:58')
add('29:14–30:30; 50:04–50:33','it’s like two phases basically.',
('Q15. Random·NK·Hybrid 비교는 어떤 설계인가?','Q15. What is the Random / NK / Hybrid comparison design?'),
('1단계에서 OKF 가설들과 Random을 비교하고, 2단계에서 선택한 OKF·NK·Hybrid를 비교하는 제안을 정리하라는 요구입니다.','Document the proposal to compare OKF hypotheses against Random first, then selected OKF, NK and Hybrid in phase two.'),
('회의 말미에는 NK를 완전히 배제하기보다 비교 대상으로 유지하는 방향이 논의됩니다. Random과 Hybrid 선택 경로가 존재한다는 것과 이 2단계 설계를 이미 수행했다는 것은 구분해야 합니다.','Later discussion retains NK as a comparator rather than simply removing it. Existing Random and Hybrid paths do not prove that the proposed two-phase study has been run.'),
('변수 수 매칭, 반복 단위, 동일 분할·평가 조건, 최상위 에이전트 선택과 최종 평가의 독립성은 실행 전 명시해야 합니다. 회의 제안을 완료된 실험으로 표기하지 않습니다.','Predefine feature-count matching, replicate units, shared splits/evaluation and separation of winner selection from final assessment. Do not label this proposal as a completed experiment.'),'F06, F12–15; meeting 29:14–30:30, 50:04–50:33')
add('09:41–10:40; 21:25–21:42; 30:59–31:09','there’s no statistical test, yeah.',
('Q16. CD4 제거·성능 차이·재실행 범위는 어떻게 구분하는가?','Q16. How should CD4 ablation, performance differences and reruns be distinguished?'),
('원래 선택된 가설과 CD4를 사후 제거한 비교를 구분하고, 통계 검증 및 재실행 대상을 명확히 하라는 요구입니다.','Distinguish originally selected hypotheses from post-hoc CD4 removal, statistical verification and the scope of reruns.'),
('회의는 NK-without-CD4를 기존 선택에서 CD4를 제거한 비교로 설명합니다. 이를 에이전트가 처음부터 CD4 없이 생성한 가설로 바꾸어 설명하면 안 됩니다. 박스플롯만으로 유의성을 확정하지 않습니다.','The meeting describes NK-without-CD4 as removal from existing selections. Do not recast it as a hypothesis generated without CD4 from the outset. A boxplot alone does not establish significance.'),
('초반에는 일부 재실행, 뒤에는 전체 재실행이 논의됩니다. 최종 실행 계획은 수정된 프롬프트·정책과 함께 확정해야 합니다. 이번 작업은 문서화이며 새 실험·재학습은 수행하지 않았습니다.','The discussion shifts from partial reruns to broader reruns. Confirm the final plan with revised prompts and policies. This task documents behavior; it does not launch experiments or retrain.'),'Meeting 09:41–10:40, 21:25–21:42, 30:59–31:09')
add('43:07–44:18; 45:46–46:04','exactly how the A was work, like what each iteration you do on the hypothes',
('Q17. 전체 Methods에는 무엇이 들어가야 하는가?','Q17. What must the full Methods describe?'),
('지금 출판한다는 가정으로 실제 에이전트 동작 전반과 각 반복의 수행 내용을 정확히 쓰라는 요구입니다. 인용의 불완전한 자동 전사를 보존했습니다.','Describe actual agent behavior and iteration contents as if publishing today. The incomplete automatic transcript is preserved in the quote.'),
('이 문서는 가설 생성·매핑, Data 검증, ML 설정·훈련·평가, SHAP/LIME 및 해석 집계, Explanation 입력·저장, 복구·종료를 구분합니다. 앞의 스윔레인은 책임과 전달을, F01–25는 세부 조건을 설명합니다.','This document separates hypothesis/mapping, Data validation, ML settings/training/evaluation, SHAP/LIME and aggregation, Explanation inputs/persistence, and recovery/stopping. The swimlane shows responsibilities and handoffs; F01–25 show detailed conditions.'),
('회의가 downstream의 모든 하위 질문을 하나씩 명시한 것은 아닙니다. Data·ML·Interpreter·Explanation의 상세 항목은 “전체 실제 동작” 요구를 충족하기 위한 문서 구성입니다.','The meeting did not enumerate every downstream sub-question. Data, ML, Interpreter and Explanation details operationalize its request for the complete actual behavior.'),'F01–25; meeting 43:07–46:04')
add('43:41–44:18; 46:25–46:44; 49:25–50:04','we have to decide whether that’s what we want the methods to be.',
('Q18. Methods 초안을 어떻게 검토하고 무엇을 공유해야 하는가?','Q18. How should the Methods draft be reviewed and shared?'),
('초안을 작성자가 확인한 뒤 프롬프트와 함께 팀이 읽고, 실제 구현이 원하는 설계인지 판단해 수정하라는 요구입니다.','Have the author check the draft, then review it with prompts as a team and decide whether actual implementation matches the intended design.'),
('현재 동작, 회의 중 추측, 제안된 변경, 확인이 남은 항목을 분리하는 것이 이 부록의 목적입니다. 운영 코드와 로컬 수정본의 차이는 기존 근거 페이지에 명시되어 있습니다.','This appendix separates current behavior, meeting assumptions, proposed changes and unresolved checks. Existing evidence pages identify deployed/local source differences.'),
('완료 조건은 예쁜 문서 생성만이 아닙니다. 팀의 구현 대조·프롬프트 검토·연구 목적 합의가 남습니다. 공유할 검토 자료는 Methods 초안, 실제 사용 프롬프트, 확인이 남은 항목입니다.','A polished document is not the full acceptance criterion. Team implementation checks, prompt review and research-objective agreement remain. The review package comprises the Methods draft, actual prompts and outstanding checks.'),'Meeting 43:41–44:18, 46:25–46:44, 49:25–50:04')
