# The Methods build uses these editorial inputs when assembling the flow summary detail material.
"""Detailed Methods for a general scientific audience."""
from html import escape
PAGES = [(('상세 Methods 1 · 연구 접근과 가설 생성', 'Detailed Methods 1 · Research approach and hypothesis generation'),
  [(('연구 목적과 전체 구성', 'Objective and overall design'),
    ('본 파이프라인은 지식에서 도출한 가설을 실제 데이터의 변수에 연결하고, 그 변수들이 지정된 결과를 예측하는 데 유용한지 평가한다. 과정은 가설 생성, 데이터 준비, 모델 학습과 평가, 결과 해석, 최종 '
     '설명의 다섯 역할로 구성된다. 각 단계는 앞 단계의 결과를 받아 다음 단계에 필요한 산출물을 만든다. 여기서 가설 검증은 주로 예측 성능을 평가하는 것을 의미하며, 예측에 도움이 되는 변수가 결과의 '
     '원인이라는 뜻은 아니다.',
     'The pipeline connects knowledge-derived hypotheses to measurable variables and evaluates whether those variables '
     'help predict a specified outcome. It comprises five roles: hypothesis generation, data preparation, model '
     'training and evaluation, interpretation, and final explanation. Each stage uses the preceding results and '
     'produces material for the next stage. Hypothesis evaluation here primarily concerns predictive performance; a '
     'useful predictor is not necessarily a cause of the outcome.')),
   (('개념을 만드는 두 가지 지식 조건', 'Two sources of concepts'),
    ('지식 기반 에이전트는 OKF에 정리된 질환·치료·생물학적 관계를 읽고, 자료에 근거가 있는 개념을 선택한다. 예를 들어 어떤 질환이나 치료가 예측 목표와 연결될 가능성이 있는지를 탐색한다. No '
     'Knowledge 에이전트는 외부 지식 자료를 검색하지 않고 언어모델이 사전학습에서 습득한 지식으로 개념을 제안한다. 따라서 No Knowledge는 지식이 전혀 없다는 뜻이 아니라 외부 지식 자료를 '
     '사용하지 않는 비교 조건이다. 두 조건 모두 개념을 먼저 제안한 뒤 실제 데이터에서 측정 가능한지를 확인한다.',
     'The knowledge-based agent reads disease, treatment and biological relationships organized in OKF and selects '
     'concepts supported by that material. It explores, for example, whether a disease or treatment could be relevant '
     'to the prediction objective. The No Knowledge agent proposes concepts from knowledge acquired during '
     'language-model pretraining without retrieving external knowledge material. No Knowledge therefore denotes the '
     'absence of external retrieval, not an absence of knowledge. Both conditions propose concepts before checking '
     'their availability in the dataset.')),
   (('개념에서 연구 질문으로', 'From concepts to a research question'),
    ('질문 생성 단계에서는 데이터의 전체 변수 목록이나 환자별 값을 먼저 보고 예측 변수를 고르지 않도록 입력과 도구를 제한한다. 지식 기반 조건에서는 자료를 먼저 읽고 그 안에 등장하는 개념과 근거를 '
     '연결한다. 선택한 여러 개념은 하나의 예측 질문으로 묶을 수 있다. 질문에는 무엇을 예측하려는지, 어떤 개념을 사용하려는지, 그 관계를 예상하는 이유와 근거의 한계를 포함한다. 지식 자료에 함께 '
     '등장하거나 간접 경로로 연결된다는 사실만으로 실제 예측력이나 인과관계가 입증되지는 않는다.',
     'During question generation, inputs and tools are restricted to prevent predictor selection by first inspecting '
     'the full variable list or patient values. In the knowledge-based condition, source material is read before '
     'concepts are selected and linked to evidence. Several concepts may be combined into one prediction question. The '
     'question specifies the outcome, proposed concepts, rationale and limits of supporting evidence. Co-occurrence or '
     'an indirect connection in a knowledge source does not establish predictive value or causality.')),
   (('반복 탐색과 종료', 'Iterative exploration and stopping'),
    ('에이전트는 ReAct 회차마다 추가 탐색, 질문 제출 또는 종료를 선택한다. 한 회차가 개념 하나를 뜻하지 않는다. 로그에는 제출 내용, 도구 응답, 종료 응답과 반복 한도 도달 여부가 남는다. 질문이 수락·저장되고 질문 생성 호출이 끝나면 컨트롤러가 별도의 가설 매핑 호출로 연결하며, 이 매핑 호출에서 가설 에이전트가 semantic matcher를 호출한다. 질문 생성 회차 안에서 matcher로 직접 전환하는 것은 아니다. 질문의 수락은 제출 요건을 통과했다는 뜻이며 개념의 충분성·최적성·탐색 완료를 검증했다는 뜻은 아니다. 관측된 종료 기록만으로 모델이 왜 개념을 충분하다고 판단했는지는 알 수 없다.',
     'At each ReAct turn, the agent chooses further retrieval, question submission or termination. A turn is not one concept. Logs record submissions, tool responses, termination and whether the iteration cap was reached. Once a question is accepted and saved and the question-generation invocation ends, the controller proceeds to a separate hypothesis-mapping invocation, where the hypothesis agent calls the semantic matcher. This is not a direct switch to the matcher within a question-generation turn. Acceptance establishes submission compliance, not concept sufficiency, optimality or exhaustive exploration. A termination record alone does not reveal why the model considered its concepts sufficient.')),
   (('로그로 확인되는 전환과 확인되지 않는 판단', 'Observed transition versus unverified judgment'),
    ('실험 19의 파이프라인 58·rep 1에서는 1·2회차의 질문 제출이 거절되고, 3회차에 다섯 개념의 질문 1356이 수락·저장됐다. 4회차는 final_answer로 종료됐으며 최대 15회에 도달하지 않았다. 이후 별도 매핑 호출의 1회차에서 match_concepts가 실행됐다. 확인되는 순서는 질문 수락·저장 → 호출 종료 → 별도 매핑 시작이다. “다섯 개면 충분하다”, “새 개념이 더 없다”, “과학적 품질 기준을 충족했다”는 종료 근거는 확인되지 않았다. 이 사례는 실행 전환을 보여주며 개념의 충분성을 입증하지 않는다.',
     'In Experiment 19, pipeline 58, rep 1, question submissions on turns 1 and 2 were rejected. Turn 3 saved question 1356 with five concepts; turn 4 ended with final_answer, below the 15-turn cap. The subsequent, separate mapping invocation called match_concepts on its first turn. The observed sequence is acceptance and persistence → termination → separate mapping. The trace does not establish a stopping rule such as “five concepts are sufficient,” “no new concepts remain,” or “scientific quality is adequate.” This example demonstrates an execution transition, not concept sufficiency.'))],
  ''),
 (('상세 Methods 2 · 가설을 측정 가능한 변수로 연결', 'Detailed Methods 2 · Connecting hypotheses to measurable variables'),
  [(('질문과 근거의 확인', 'Checking the question and its evidence'),
    ('제출된 질문은 연구 목표에 맞는지, 필요한 개념과 설명이 포함됐는지, 이미 처리한 질문과 중복되지 않는지 확인한다. 지식 기반 조건에서는 제시한 근거가 실제로 읽은 자료에 존재하는지도 확인한다. 문제가 '
     '있으면 이유를 반환하고 수정할 수 있게 한다. 이러한 검사는 질문을 추적하고 일관되게 처리하기 위한 절차다. 형식과 출처 검사를 통과했다고 임상적 설명이 옳거나 가설의 예측력이 입증된 것은 아니다.',
     'Submitted questions are checked for consistency with the study objective, inclusion of required concepts and '
     'explanations, and duplication of previously handled questions. In the knowledge-based condition, cited evidence '
     'is checked against the material actually retrieved. Problems are returned for revision. These checks support '
     'traceability and consistent processing; passing format and source checks does not establish clinical validity or '
     'predictive performance.')),
   (('개념과 변수의 대응', 'Matching concepts to variables'),
    ('질문과 개념이 정해진 뒤, 가설 에이전트가 변수 매핑 단계의 ReAct 과정에서 semantic matcher를 호출한다. 실행 시스템은 에이전트의 도구 호출을 matcher 서비스에 전달하며, 서비스는 환자별 실제 값이 아닌 변수 이름과 설명에서 후보를 찾는다. 후보는 같은 가설 에이전트로 돌아오고, 에이전트는 설명을 검토하여 변수를 선택하거나 추가 검색한다. 선택 변수와 매핑 근거를 제출하고 필요한 검증을 거친 뒤 데이터 에이전트가 저장된 작업을 받는다. 데이터 에이전트가 matcher를 호출하거나 후보를 곧바로 받는 구조가 아니다. 초기 질문·개념 생성 단계에는 matcher가 제공되지 않는다. 한 번의 호출에 여러 개념을 보낼 수 있으므로 ReAct 한 회차가 개념 하나를 뜻하지 않는다.',
     'After the question and concepts are established, the hypothesis agent calls the semantic matcher during its variable-mapping ReAct process. The execution system routes the agent’s tool call to the matcher service, which searches variable names and descriptions rather than patient-level values. Candidates return to the same hypothesis agent, which reviews their descriptions, selects variables or requests another search. After the agent submits selected variables and mapping rationales and the required checks are performed, the data agent receives the saved task. The data agent does not call the matcher or receive its candidates directly. The matcher is not available during initial question and concept generation. One call can contain multiple concepts; a ReAct turn does not equal one concept.')),
   (('직접 측정과 대리 변수의 구분', 'Direct measurements and proxies'),
    ('의미가 비슷하다는 이유만으로 두 변수를 같은 측정으로 취급하지 않는다. 예를 들어 현재 나이는 치료 시작 당시 나이와 다르며, 검사 이름만으로 측정 시점이 확인되지는 않는다. 개념과 실제 변수의 대응이 '
     '불완전하거나 대리 변수를 사용하는 경우에는 그 차이와 한계를 설명해야 한다. 적절한 변수를 찾지 못하면 매핑을 수정하거나 정해진 복구 절차를 따른다. 측정되지 않은 개념을 데이터에 존재하는 것처럼 '
     '취급하거나, 관련 없는 변수를 조용히 대체하지 않는다.',
     'Semantic similarity alone does not make two variables equivalent measurements. Current age, for example, differs '
     'from age at treatment initiation, and a test name does not establish its measurement time. Imperfect matches and '
     'proxy variables require explicit explanation of the discrepancy and its limitations. If no suitable variable is '
     'found, mapping is revised or follows the designated recovery procedure. Unmeasured concepts should not be '
     'treated as observed, and unrelated variables should not silently replace them.')),
   (('최종 변수 집합의 확인', 'Checking the selected predictor set'),
    ('선택한 변수가 실제로 존재하는지, 저장된 질문과 연결되는지, 예측할 결과 자체가 입력에 포함되지 않았는지를 확인한다. 필요한 대응 관계가 누락되거나 선택 내용을 확인할 수 없으면 수정하도록 한다. 변수 '
     '수는 목표 범위를 둘 수 있지만, 적용 정책에 따라 예외를 기록하고 진행할 수 있다. 단순히 개수를 맞추기 위해 근거가 없는 변수를 추가해서는 안 된다. 확인된 질문·변수·선택 이유를 함께 저장하고 '
     '데이터 준비 단계로 전달한다. 이 절차를 통과해도 측정 시점이나 대리 변수의 타당성에 관한 한계는 남을 수 있다.',
     'The selected set is checked for variable availability, connection to the saved question and exclusion of the '
     'prediction outcome itself from inputs. Missing or unverifiable mappings require revision. A target range for the '
     'number of predictors may be specified, with documented exceptions allowed under the applicable policy. '
     'Unsupported variables should not be added solely to meet a numerical target. The question, variables and '
     'selection rationale are saved together for data preparation. Measurement-timing and proxy-validity limitations '
     'can remain despite these checks.'))],
  ''),
 (('상세 Methods 3 · 데이터 준비와 예측 성능 평가', 'Detailed Methods 3 · Data preparation and predictive evaluation'),
  [(('분석 데이터의 준비', 'Preparing the analysis dataset'),
    ('데이터 에이전트는 선택된 예측 변수와 결과 변수를 원본 데이터에서 추출한다. 필요한 열이 존재하는지, 원본의 대상자별 행과 결과가 일관되게 유지되는지 확인한다. 일부 변수가 없거나 입력 자료가 맞지 '
     '않으면 해당 문제를 기록하고 수정 또는 실패 처리한다. 에이전트의 설명만을 다음 단계에 넘기는 것이 아니라, 실제 준비된 데이터와 선택 변수 정보를 함께 전달한다.',
     'The data agent extracts the selected predictors and outcome from the source dataset. It checks that required '
     'columns exist and that source rows and outcomes remain consistent. Missing variables or incompatible inputs are '
     'recorded and lead to correction or failure handling. The next stage receives the prepared data and '
     'selected-variable information, rather than only the agent’s description of the preparation.')),
   (('훈련 데이터와 평가 데이터의 분리', 'Separating training and evaluation data'),
    ('데이터는 설정된 배분 방식에 따라 훈련용과 평가용으로 나눈다. 층화 분할을 사용하는 경우 각 집합에서 결과 클래스의 비율을 고려한다. 훈련·평가 데이터를 균등하게 배분하는 것은 양성·음성 표본을 같은 '
     '수로 만든다는 뜻은 아니다. 선택한 배분 비율과 무작위 시드를 기록하고, 클래스별 표본 수가 분할을 수행하기에 충분한지 확인한다. 평가용 데이터는 새로운 자료에 대한 예측 성능을 측정하기 위해 학습 '
     '과정과 구분한다.',
     'Data are divided into training and evaluation sets according to the configured allocation. Stratified splitting '
     'accounts for outcome-class proportions in each set. Equal allocation to training and evaluation does not mean '
     'equal numbers of positive and negative cases. The allocation ratio and random seed are recorded, and per-class '
     'sample sizes are checked for split feasibility. Evaluation data are kept separate from fitting to measure '
     'predictive performance on held-out observations.')),
   (('전처리와 모델 학습', 'Preprocessing and model fitting'),
    ('결측값 처리와 변수 인코딩 등 데이터에서 학습하는 전처리는 훈련 데이터에만 적합하고 평가 데이터에는 그 결과를 적용한다. 결과 변수의 결측을 임의로 대체하지 않는다. ML 에이전트는 지정된 모델과 학습 '
     '설정을 확인하고 학습 도구를 실행한다. 하이퍼파라미터 탐색이나 교차검증이 설정되어 있으면 훈련 데이터 안에서 수행하며, 각 fold의 전처리도 해당 훈련 부분에 한정한다. 모델 종류와 학습 설정은 '
     '분석별로 기록하며 모든 분석이 동일한 설정을 사용한다고 가정하지 않는다.',
     'Preprocessing learned from data, including imputation and encoding, is fitted on training data and then applied '
     'to evaluation data. Missing outcomes are not arbitrarily imputed. The ML agent checks the assigned model and '
     'training settings and invokes the fitting procedure. Configured hyperparameter search or cross-validation is '
     'conducted within training data, with fold-specific preprocessing fitted only on the corresponding training '
     'portion. Model families and training settings are recorded for each analysis rather than assumed identical '
     'across analyses.')),
   (('성능 측정과 결과 보존', 'Measuring and retaining performance'),
    ('학습된 모델은 평가 데이터에 대해 예측값을 생성한다. 예측 클래스와 실제 결과를 비교해 혼동행렬과 Balanced Accuracy, Sensitivity, Specificity, Precision, '
     'F1 등의 지표를 계산한다. AUROC와 AP는 이진 예측 클래스만이 아니라 연속적인 예측 점수를 사용한다. 성능 수치는 학습·평가 도구가 만든 실제 결과에서 가져오며 언어모델이 임의로 작성하지 '
     '않는다. 모델, 사용 변수, 분할 및 평가 결과를 함께 보존해 서로 같은 분석에 속하는지 확인한다. 평가 결과는 해당 데이터와 분할 조건에서의 성능이며 외부 집단에서의 일반화나 인과적 효과를 직접 '
     '입증하지 않는다.',
     'The fitted model generates predictions for evaluation data. Predicted classes are compared with observed '
     'outcomes to compute the confusion matrix and metrics such as balanced accuracy, sensitivity, specificity, '
     'precision and F1. AUROC and AP use continuous prediction scores rather than binary classes alone. Performance '
     'values come from the actual fitting and evaluation outputs, not values invented by the language model. The '
     'model, variables, split and evaluation results are retained together and checked for consistency. These results '
     'describe performance under the evaluated data and split conditions; they do not directly establish external '
     'generalizability or causal effects.'))],
  ''),
 (('상세 Methods 4 · 해석, 설명 및 완료 판단', 'Detailed Methods 4 · Interpretation, explanation and completion'),
  [(('변수의 예측 기여 해석', 'Interpreting predictive contributions'),
    ('Interpreter 에이전트는 저장된 모델과 평가 결과, SHAP 또는 LIME과 같은 해석 방법의 계산 결과를 받는다. 수치적 기여도는 분석 도구가 계산하며 에이전트는 어떤 변수가 예측에 어떻게 '
     '기여했는지 설명한다. 해석 근거가 같은 모델과 같은 데이터 분할에서 나온 것인지 확인한다. 여러 해석 방법을 적용하더라도 같은 모델을 다른 관점에서 설명하는 것이므로 독립적인 학습 실험이 추가된 것으로 '
     '세지 않는다. 변수 기여도는 모델의 예측 행동을 설명하며 해당 변수가 결과를 일으킨다는 뜻은 아니다.',
     'The Interpreter agent receives the saved model and evaluation results together with calculations from methods '
     'such as SHAP or LIME. Numerical contributions are computed by analytical tools; the agent explains how variables '
     'contribute to predictions. Interpretation evidence is checked against the same model and data split. Applying '
     'multiple interpretation methods provides different views of the same model and does not create additional '
     'independent training experiments. Feature contributions explain predictive behavior, not causation.')),
   (('가설과 결과를 연결한 설명', 'Connecting the hypothesis to the findings'),
    ('Explanation 에이전트는 완료된 분석과 해석을 바탕으로 최초 질문, 실제 사용 변수, 측정된 성능과 한계를 연결해 보고서를 작성한다. 제안한 개념이 어떤 변수로 측정됐는지와 그 대응의 한계를 '
     '함께 설명해야 한다. 일부 해석이 끝나지 않았으면 전체 분석이 완료된 것처럼 기술하지 않는다. 보고서의 내용과 인용은 제공된 근거 범위에서 검토하고, 필요한 경우 설명을 수정한다. 보고서 문장을 고치는 '
     '것은 데이터 분석이나 모델 학습을 다시 수행하는 것과 구분된다.',
     'The Explanation agent connects the original question, actual predictors, measured performance and limitations '
     'using completed analyses and interpretations. It should explain how proposed concepts were measured and where '
     'those mappings were imperfect. Incomplete interpretations should not be described as a fully completed analysis. '
     'Report content and citations are checked against the supplied evidence and revised where needed. Revising the '
     'narrative is distinct from repeating data analysis or retraining the model.')),
   (('오류, 수정과 재시도', 'Errors, revisions and retries'),
    ('각 단계의 결과가 필요한 조건을 충족하지 못하면 문제를 기록하고 정해진 범위에서 수정하거나 다시 시도한다. 질문의 수정, 변수 매핑의 재시도, 데이터 준비 오류, 모델 실행 실패와 보고서 수정은 서로 '
     '다른 과정이다. 반복 실패 시 동일 항목을 검토하도록 멈출 수 있으며, 다음 항목으로 진행할 수 있는지는 적용 정책에 따른다. 낮은 예측 성능이나 불확실한 해석을 기술적 실행 실패와 혼동하지 않는다. '
     '문제를 기록하고 진행하는 경우에도 해결되지 않은 한계가 없어지는 것은 아니다.',
     'If a stage output fails required checks, the problem is recorded and correction or retry is attempted within the '
     'designated scope. Question revision, mapping retries, data preparation errors, model execution failures and '
     'report editing are distinct processes. Repeated failures may pause the same item for review; permission to '
     'advance depends on the applicable policy. Low predictive performance and uncertain interpretation are '
     'distinguished from technical execution failure. Recording a problem and continuing does not remove the '
     'unresolved limitation.')),
   (('완료 기준과 재현 가능한 기록', 'Completion and reproducible records'),
    ('에이전트가 작업을 끝냈다고 말하는 것만으로 완료를 판단하지 않는다. 질문과 선택 변수, 준비된 데이터, 학습·평가 결과, 필요한 해석과 보고서가 실제로 저장되었는지 확인한다. 후속 설명이 실패하더라도 '
     '이미 완료된 분석 결과는 보존한다. 연구를 추적하고 재현할 수 있도록 사용한 지식과 지시문, 데이터, 선택 변수, 분할 방식, 학습 설정, 측정 결과 및 수정 이력을 연결해 기록한다. 다만 기록과 '
     '절차의 일관성이 곧 가설의 임상적 타당성이나 외부 데이터에서의 재현성을 보장하지는 않으며, 이러한 판단에는 별도의 과학적 검토와 검증이 필요하다.',
     'Completion is not determined solely by an agent’s statement that it has finished. The system checks that the '
     'question and predictors, prepared data, training/evaluation results, required interpretations and report have '
     'actually been saved. Completed analyses are preserved even if a later explanation fails. Knowledge sources, '
     'instructions, data, selected variables, splitting procedures, training settings, measured results and revision '
     'history are linked to support traceability and reproduction. Procedural consistency and complete records do not '
     'themselves establish clinical validity or reproducibility in external data; those require separate scientific '
     'review and validation.'))],
  '')]
CSS = '.detail-methods{display:block!important;box-sizing:border-box;padding:17mm 20mm;color:#183a49;font:13pt/1.65 "Noto Sans CJK KR",sans-serif}.detail-methods h1{font-size:25pt;margin:0 0 3mm}.detail-methods .scope{font-size:10pt;color:#607783;margin-bottom:6mm}.detail-methods .grid{display:grid;grid-template-columns:1fr 1fr;gap:12mm}.detail-methods h2{font-size:16pt;color:#19766e;margin:0 0 3mm}.detail-methods article{margin-bottom:7mm}.detail-methods p{margin:0;text-align:justify}.detail-methods footer{border-top:1px solid #c9dce0;padding-top:3mm;margin-top:3mm;font-size:9pt;color:#607783}'
def render(lang):
 i=0 if lang=='KR' else 1;html=[];md=[]
 for n,(title,sections,refs) in enumerate(PAGES,2):
  cards=['<article><h2>'+escape(h[i])+'</h2><p>'+escape(p[i])+'</p></article>' for h,p in sections]
  scope=('상세 Methods · 입력, 처리, 검증, 저장 및 단계 간 전달','Detailed Methods · inputs, processing, validation, persistence and handoffs')[i]
  html.append('<section class="detail-methods"><h1>'+escape(title[i])+'</h1><div class="grid"><div>'+''.join(cards[:2])+'</div><div>'+''.join(cards[2:])+'</div></div><footer>'+f'{n} / 12</footer></section>')
  md.extend(['## '+title[i],*['### '+h[i]+'\n\n'+p[i] for h,p in sections]])
 return ''.join(html),'\n\n'.join(md)
