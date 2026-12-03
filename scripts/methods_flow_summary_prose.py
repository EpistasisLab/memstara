# The Methods build uses these editorial inputs when assembling the flow summary prose material.
"""Methods overview for a general scientific audience."""
INTRO = {'KR': 'Methods · 에이전트 기반 가설 생성 및 검증 파이프라인', 'EN': 'Methods · Agent-based hypothesis generation and evaluation pipeline'}
SCOPE = {"KR":"", "EN":""}
PARAGRAPHS = [('연구 목적과 구성. 본 파이프라인은 지식에서 도출한 가설을 실제 데이터의 변수에 연결하고, 그 변수들이 지정된 결과를 예측하는 데 유용한지 평가한다. 과정은 가설 생성, 데이터 준비, 모델 학습과 평가, 결과 '
  '해석, 최종 설명의 다섯 역할로 구성된다. 각 단계는 앞 단계의 결과를 받아 다음 단계에 필요한 산출물을 만든다. 여기서 가설 검증은 주로 예측 성능을 평가하는 것을 의미하며, 예측에 도움이 되는 변수가 '
  '결과의 원인이라는 뜻은 아니다.',
  'Objective and organization. The pipeline connects knowledge-derived hypotheses to measurable variables and '
  'evaluates whether those variables help predict a specified outcome. It comprises five roles: hypothesis generation, '
  'data preparation, model training and evaluation, interpretation, and final explanation. Each stage uses the '
  'preceding results and produces material for the next stage. Hypothesis evaluation here primarily concerns '
  'predictive performance; a useful predictor is not necessarily a cause of the outcome.'),
 ('가설 생성. 지식 기반 에이전트는 OKF에 정리된 질환·치료·생물학적 관계를 읽고, 자료에 근거가 있는 개념을 선택한다. 예를 들어 어떤 질환이나 치료가 예측 목표와 연결될 가능성이 있는지를 탐색한다. No '
  'Knowledge 에이전트는 외부 지식 자료를 검색하지 않고 언어모델이 사전학습에서 습득한 지식으로 개념을 제안한다. 따라서 No Knowledge는 지식이 전혀 없다는 뜻이 아니라 외부 지식 자료를 '
  '사용하지 않는 비교 조건이다. 두 조건 모두 개념을 먼저 제안한 뒤 실제 데이터에서 측정 가능한지를 확인한다. 질문 생성 단계에서는 데이터의 전체 변수 목록이나 환자별 값을 먼저 보고 예측 변수를 고르지 '
  '않도록 입력과 도구를 제한한다. 지식 기반 조건에서는 자료를 먼저 읽고 그 안에 등장하는 개념과 근거를 연결한다. 선택한 여러 개념은 하나의 예측 질문으로 묶을 수 있다. 질문에는 무엇을 예측하려는지, 어떤 '
  '개념을 사용하려는지, 그 관계를 예상하는 이유와 근거의 한계를 포함한다. 지식 자료에 함께 등장하거나 간접 경로로 연결된다는 사실만으로 실제 예측력이나 인과관계가 입증되지는 않는다.',
  'Hypothesis generation. The knowledge-based agent reads disease, treatment and biological relationships organized in '
  'OKF and selects concepts supported by that material. It explores, for example, whether a disease or treatment could '
  'be relevant to the prediction objective. The No Knowledge agent proposes concepts from knowledge acquired during '
  'language-model pretraining without retrieving external knowledge material. No Knowledge therefore denotes the '
  'absence of external retrieval, not an absence of knowledge. Both conditions propose concepts before checking their '
  'availability in the dataset. During question generation, inputs and tools are restricted to prevent predictor '
  'selection by first inspecting the full variable list or patient values. In the knowledge-based condition, source '
  'material is read before concepts are selected and linked to evidence. Several concepts may be combined into one '
  'prediction question. The question specifies the outcome, proposed concepts, rationale and limits of supporting '
  'evidence. Co-occurrence or an indirect connection in a knowledge source does not establish predictive value or '
  'causality.'),
 ('변수 선택. 질문과 개념이 정해진 뒤, 가설 에이전트가 변수 매핑 단계의 ReAct 과정에서 semantic matcher를 호출한다. 실행 시스템은 에이전트의 도구 호출을 matcher 서비스에 전달하며, 서비스는 환자별 실제 값이 아닌 변수 이름과 설명에서 후보를 찾는다. 후보는 같은 가설 에이전트로 돌아오고, 에이전트는 설명을 검토하여 변수를 선택하거나 추가 검색한다. 선택 변수와 매핑 근거를 제출하고 필요한 검증을 거친 뒤 데이터 에이전트가 저장된 작업을 받는다. 데이터 에이전트가 matcher를 호출하거나 후보를 곧바로 받는 구조가 아니다. 초기 질문·개념 생성 단계에는 matcher가 제공되지 않는다. 한 번의 호출에 여러 개념을 보낼 수 있으므로 ReAct 한 회차가 개념 하나를 뜻하지 않는다.',
  'Variable selection. After the question and concepts are established, the hypothesis agent calls the semantic matcher during its variable-mapping ReAct process. The execution system routes the agent’s tool call to the matcher service, which searches variable names and descriptions rather than patient-level values. Candidates return to the same hypothesis agent, which reviews their descriptions, selects variables or requests another search. After the agent submits selected variables and mapping rationales and the required checks are performed, the data agent receives the saved task. The data agent does not call the matcher or receive its candidates directly. The matcher is not available during initial question and concept generation. One call can contain multiple concepts; a ReAct turn does not equal one concept.'),
 ('데이터 준비와 평가. 데이터는 선택된 변수와 결과를 추출한 뒤 훈련용과 평가용으로 나눈다. 학습되는 전처리는 훈련 데이터에만 적합한다. 설정된 모델을 학습하고 평가 데이터에서 성능을 측정하며 '
  '모델·변수·분할과 결과를 함께 보존한다.',
  'Data preparation and evaluation. Selected predictors and outcomes are extracted and allocated to training and '
  'evaluation sets. Learned preprocessing is fitted on training data only. The assigned model is trained and evaluated '
  'on held-out data, with models, variables, splits and results retained together.'),
 ('해석과 설명. 분석 도구가 계산한 변수 기여도를 해석하고, 최초 가설과 실제 변수, 측정 성능 및 한계를 연결해 최종 보고서를 작성한다. 예측 성능과 변수 기여도는 인과관계의 증명이 아니다.',
  'Interpretation and explanation. Computed feature contributions are interpreted and connected to the original '
  'hypothesis, actual variables, measured performance and limitations in a final report. Predictive performance and '
  'feature contributions do not establish causality.'),
 ('반복과 완료. 에이전트는 정보를 확인하고 다음 행동을 선택하는 ReAct 과정을 반복한다. 한 번의 반복이 개념 하나를 의미하지 않으며, 종료 응답이나 반복 한도로 호출이 끝난다. 질문 수락과 종료만으로 개념의 충분성이나 종료 판단의 이유가 입증되지는 않는다. '
  '이후 필요한 산출물의 저장을 별도로 확인한다. 오류 수정과 재시도는 단계별 정책에 따르며 미해결 한계를 기록한다.',
  'Iteration and completion. Agents iteratively observe information and select actions through ReAct. An iteration '
  'does not equal one concept; an invocation ends with a final response or when the iteration '
  'limit is reached. Acceptance and termination do not establish concept sufficiency or the reason for stopping. Required saved outputs are then checked separately. Corrections and retries follow stage-specific '
  'policies, with unresolved limitations recorded.')]
