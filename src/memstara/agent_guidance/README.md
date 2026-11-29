# agent_guidance 개발자 안내서

먼저 담당 역할의 폴더를 여세요. 각 역할의 `instructions/`에는 작업 절차가, `skills/`에는 선택 가능한 방법과 과거 스킬이 있습니다. 현재 실험에서 선택 가능한 항목은 스킬 카탈로그가 결정합니다.

| 역할 | 작업 절차 | 스킬 또는 참고서 |
|---|---|---|
| 가설 생성 | [instructions](hypothesis_agent/instructions/) | [skills](hypothesis_agent/skills/) |
| 근거 검토 | [instructions](concept_evidence_review/instructions/) | — |
| 데이터 준비 | [instructions](data_agent/instructions/) | [skills](data_agent/skills/) |
| ML 학습·평가 | [instructions](ml_agent/instructions/) | [skills](ml_agent/skills/) · [references](ml_agent/references/) |
| 결과 해석 | [instructions](interpreter_agent/instructions/) | [skills](interpreter_agent/skills/) |
| 보고서 작성 | [instructions](explanation_agent/instructions/) | [skills](explanation_agent/skills/) |

여러 단계가 함께 사용하는 작업 수령 절차는 [shared](shared/)에 있고, 이전 스킬 ID로 불러오는 문서는 [legacy](legacy/)에서도 찾을 수 있습니다.

## 무엇을 바꾸려는가?

| 변경하려는 동작 | 먼저 열 파일 | 적용 범위 |
|---|---|---|
| 한 스킬의 연구 관점이나 모델별 작업 방법 | 해당 역할의 `skills/` | 그 스킬을 선택한 실행. 예를 들어 로지스틱 회귀의 작업 방법은 [ml_logistic_regression.md](ml_agent/skills/ml_logistic_regression.md)에 있습니다. |
| 같은 단계에서 공유하는 절차나 제출 지침 | 해당 역할의 `instructions/` | 그 템플릿을 사용하는 호출. 어떤 파일을 쓰는지는 아래 단계별 표에서 확인하세요. |
| ML 에이전트가 참고하는 도구 사용 설명 | [ml_agent/references](ml_agent/references/) | 해당 문서가 설정된 ML 호출. 가설 생성에 필요한 임상 근거는 별도의 OKF 경로에서 조회합니다. |
| 가설 매처의 점수 기준이나 concept당 후보 수 | [experiment_policy.py](../pipeline/experiment_policy.py)와 [blind_matching.py](../pipeline/blind_matching.py) | 새 실험에 저장할 설정과 매처가 실제로 반환하는 후보. 최종 선택 요청에 전달하는 필드는 [final_feature_review.py](../pipeline/final_feature_review.py)에서 구성합니다. |

## 한 번의 ML 호출을 따라가기

로지스틱 회귀를 선택한 새 실험을 예로 들면 다음과 같습니다.

1. **템플릿 선택.** 실행 단계 키 `board/ml`은 `ml_agent/instructions/ml.md`에 연결됩니다. 템플릿의 `goal`은 에이전트의 목표, 본문은 시스템 지침의 바탕입니다. [ML 템플릿](ml_agent/instructions/ml.md)
2. **스킬과 공통 문구 조립.** `load_prompt("board/ml", "ml_logistic_regression")`은 `{{playbook}}`에 선택된 스킬 본문을 넣고, `{{_claim_preamble}}`에 작업 수령·제출 절차를 넣습니다. 이 ML 스킬에는 `_ml_common.md`와 설정된 참고서 본문도 추가됩니다. 단계 키와 파일 경로의 연결은 `BOARD_FOLDERS`와 `prompt_file()`에서 볼 수 있습니다. [프롬프트 로더](../pipeline/prompts.py)
3. **실행별 저장.** 실험 설정을 확정할 때 조립 결과를 실행 디렉터리의 `config.json`에 저장합니다. 이 예시의 조회 키는 `prompts["board/ml:ml_logistic_regression"]["system_prompt"]`입니다. 과거 회차를 조사할 때는 해당 실행의 저장본을 열고, 실제로 전달된 입력은 호출 기록과 대조하세요. [실험 설정 저장 코드](../pipeline/snapshot.py)

## 개념 제안과 질문 기록

`matcher_no_feedback`에서는 가설 에이전트가 예측 개념과 근거를 제안하면 컨트롤러가 고정된 예측 대상과 결합해 질문 문장을 기록합니다. 새 실행의 도구는 `register_concepts(proposals)`이며, 실험 29처럼 이전에 설정이 확정된 실행은 같은 동작에 기존 도구명 `propose_questions(questions)`를 사용합니다.

## 피처 선택 규칙은 어디에서 바꾸는가?

1. **후보 검색 조건**은 코드에서 정합니다. 새 `matcher_no_feedback` 실험은 각 concept에서 허용된 열 중 코사인 유사도가 0.85 이상인 상위 5개까지 남깁니다. 설정은 [실험 정책](../pipeline/experiment_policy.py), 적용은 [매칭 코드](../pipeline/blind_matching.py)에서 확인할 수 있습니다.
2. **최종 선택 기준**은 가설 에이전트의 지침입니다. [최종 검토 코드](../pipeline/final_feature_review.py)는 여러 concept에 매칭된 열 이름을 합쳐 중복을 제거한 뒤 데이터셋 순서로 전달합니다. 입력 필드는 `objective`, `target`, `hypothesis_skill`, `candidates`입니다. 에이전트는 원래 가설 스킬과 [최종 선택 지침](hypothesis_agent/instructions/final_feature_review.md)에 따라 후보 중 필요한 열을 고릅니다. 최종 선택 개수는 고정되어 있지 않습니다.

## ML 참고자료는 언제 들어가는가?

[scikit_learn.md](<ml_agent/references/scikit_learn.md>)는 전처리, 교차검증, 튜닝, 평가 지표를 설명합니다. ML 프롬프트를 새로 조립할 때 설정된 참고 문서가 있으면 본문을 자동으로 덧붙입니다. 가설 단계에서 No Knowledge 스킬을 선택한 실행에도 ML 단계에서는 이 참고서를 사용할 수 있습니다. 학습 조건은 해당 실험에 저장된 평가 계획과 선택된 ML 스킬을 따릅니다.

[문서 로더](../control/catalog.py)는 개별 경로(`MEMSTARA_ML_REFERENCE_PATH`), 공유 디렉터리(`MEMSTARA_SHARED_SKILLS_DIR`의 `ml-reference.md`), 저장소 기본 문서 순으로 **설정된 경로 하나**를 선택합니다. 선택된 위치에 파일이 없으면 참고자료를 생략합니다. 새 참고서를 연결하려면 이 경로 설정 또는 로더를 사용하세요. [프롬프트 조립 코드](../pipeline/prompts.py)

## 수정 후 확인

저장소 루트에서 개발용 Python 환경으로 실행합니다. 아래 첫 명령은 템플릿 조립과 가설 스킬 노출 규칙을 검사합니다. 두 번째 명령은 로지스틱 회귀 스킬을 넣어 조립한 시스템 프롬프트를 출력하므로 수정한 문구의 위치와 주변 지침을 함께 확인할 수 있습니다.

```bash
python -m pytest -q tests/test_prompt_files.py tests/test_hypothesis_skill_visibility.py
python -c 'from memstara.pipeline.prompts import load_prompt; print(load_prompt("board/ml", "ml_logistic_regression")["system_prompt"])'
```

## 단계별 공통 지침

밑줄로 시작하는 파일은 다른 지침에 포함하거나 실행 조건에 따라 덧붙이는 문구입니다.

| 파일 | 누가, 언제 사용하는가 | 역할 |
|---|---|---|
| [blind_exploration.md](hypothesis_agent/instructions/blind_exploration.md) | 가설 에이전트 · OKF를 사용하는 블라인드 탐색 | 근거를 찾아 고정된 예측 대상에 맞는 concept를 제안합니다. |
| [blind_exploration_no_knowledge.md](hypothesis_agent/instructions/blind_exploration_no_knowledge.md) | 가설 에이전트 · No Knowledge 스킬 또는 LLM 지식만 사용하는 블라인드 탐색 | 모델의 일반 지식으로 concept를 제안합니다. |
| [final_feature_review.md](hypothesis_agent/instructions/final_feature_review.md) | 가설 에이전트 · 탐색 종료 후 최종 검토가 활성화되고 매칭 후보가 있을 때 | 원래 스킬의 연구 관점으로 후보를 검토하고 최종 열 이름을 제출합니다. |
| [question.md](hypothesis_agent/instructions/question.md) | 가설 에이전트 · 별도 질문 작성기를 사용하는 기존 실행 경로 | 데이터셋을 열람하지 않고 연구 질문을 작성합니다. |
| [hypothesis.md](hypothesis_agent/instructions/hypothesis.md) | 가설 에이전트 · 근거 기반 질문을 배정받아 매핑하는 단계 | 질문의 concept를 원본 CSV 열에 연결하고 근거를 기록합니다. |
| [hypothesis_no_knowledge.md](hypothesis_agent/instructions/hypothesis_no_knowledge.md) | 가설 에이전트 · No Knowledge 스킬로 배정된 질문을 매핑할 때 | 배정받은 concept를 유지하며 의미 매처로 열을 찾습니다. |
| [_knowledge_reasoning.md](hypothesis_agent/instructions/_knowledge_reasoning.md) | 가설 에이전트 · 근거 기반 질문·매핑 지침에 포함될 때 | 지식 근거가 가설을 뒷받침하는지, predictor에 결과 정보가 새어 들어가는지 판단합니다. |
| [concept_evidence_review.md](concept_evidence_review/instructions/concept_evidence_review.md) | 근거 검토 에이전트 · concept 근거 검토를 수행할 때 | 제안된 각 concept의 의미가 제공된 OKF 발췌문으로 뒷받침되는지 검토합니다. |
| [data.md](data_agent/instructions/data.md) | 데이터 에이전트 · 데이터 작업을 받을 때 | 요청된 열로 데이터를 준비하고 분할 계획과 결과를 제출합니다. |
| [_two_way_data.md](data_agent/instructions/_two_way_data.md) | 데이터 에이전트 · 학습·테스트 2분할 정책을 적용할 때 | 사용자가 지정한 분할 조건을 따르고 별도 검증 세트나 내부 반복을 추가하지 않도록 합니다. |
| [ml.md](ml_agent/instructions/ml.md) | ML 에이전트 · 모델 학습 작업을 받을 때 | 준비된 데이터로 학습하고 평가 결과를 기록합니다. |
| [_ml_common.md](ml_agent/instructions/_ml_common.md) | ML 에이전트 · 로지스틱 회귀 또는 XGBoost 스킬을 사용할 때 | 선택한 모델, 데이터 분할, 학습·평가 범위 및 결과 기록 규칙을 따릅니다. |
| [interpreter.md](interpreter_agent/instructions/interpreter.md) | 해석 에이전트 · 모델 결과 해석 단계 | 선택된 해석 스킬을 적용하고 결과 전체를 저장합니다. |
| [report.md](explanation_agent/instructions/report.md) | 설명 에이전트 · 보고서 작성 단계 | 선택된 설명 스킬로 작성한 Markdown 보고서 전체를 반환합니다. |
| [_claim_preamble.md](shared/_claim_preamble.md) | 데이터·ML·해석 에이전트 · 공유 작업판에서 작업을 받을 때 | 지정된 실행과 작업자 이름으로 작업을 받고 같은 이름으로 결과를 제출합니다. |
