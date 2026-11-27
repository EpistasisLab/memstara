# 에이전트 지침과 참고자료

Memstara는 실험의 단계와 설정에 맞춰 시스템 프롬프트를 조립합니다. 새 실험의 동작을 살펴볼 때는 아래 표에서 해당 단계의 파일을 찾으면 됩니다. 과거 회차에 전달된 문구를 확인할 때는 해당 실행의 설정에 저장된 프롬프트와 호출 기록을 확인하세요.

| 폴더 | 무엇을 담는가 | 예시 |
|---|---|---|
| [common_instructions](common_instructions/board/) | 같은 단계에서 재사용하는 작업 절차와 제출 규칙 | 가설 에이전트가 후보 열을 검토하고 선택 결과를 제출하는 절차 |
| [agent_skills](agent_skills/) | 실험에서 선택하는 연구 관점이나 작업 방법 | 정신질환 관점의 가설 생성, 로지스틱 회귀를 이용한 학습 |
| [reference_knowledge](reference_knowledge/) | 도구와 방법을 설명하는 기술 참고자료 | ML 에이전트의 scikit-learn 참고서. 가설 생성에 쓰는 임상 근거는 별도의 OKF 탐색 경로에서 가져옵니다. |

## 단계별 공통 지침

밑줄로 시작하는 파일은 다른 지침에 포함하거나 실행 조건에 따라 덧붙이는 문구입니다.

| 파일 | 누가, 언제 사용하는가 | 역할 |
|---|---|---|
| [blind_exploration.md](common_instructions/board/hypothesis_agent/blind_exploration.md) | 가설 에이전트 · OKF를 사용하는 블라인드 탐색 | 근거를 찾아 고정된 예측 대상에 맞는 concept를 제안합니다. |
| [blind_exploration_no_knowledge.md](common_instructions/board/hypothesis_agent/blind_exploration_no_knowledge.md) | 가설 에이전트 · No Knowledge 스킬 또는 LLM 지식만 사용하는 블라인드 탐색 | 모델의 일반 지식으로 concept를 제안합니다. |
| [final_feature_review.md](common_instructions/board/hypothesis_agent/final_feature_review.md) | 가설 에이전트 · 탐색 종료 후 최종 검토가 활성화되고 매칭 후보가 있을 때 | 원래 스킬의 연구 관점으로 후보를 검토하고 최종 열 이름을 제출합니다. |
| [question.md](common_instructions/board/hypothesis_agent/question.md) | 가설 에이전트 · 별도 질문 생성 단계 | 데이터셋을 열람하지 않고 연구 질문을 작성합니다. |
| [hypothesis.md](common_instructions/board/hypothesis_agent/hypothesis.md) | 가설 에이전트 · 근거 기반 질문을 배정받아 매핑하는 단계 | 질문의 concept를 원본 CSV 열에 연결하고 근거를 기록합니다. |
| [hypothesis_no_knowledge.md](common_instructions/board/hypothesis_agent/hypothesis_no_knowledge.md) | 가설 에이전트 · No Knowledge 스킬로 배정된 질문을 매핑할 때 | 배정받은 concept를 유지하며 의미 매처로 열을 찾습니다. |
| [_knowledge_reasoning.md](common_instructions/board/hypothesis_agent/_knowledge_reasoning.md) | 가설 에이전트 · 근거 기반 질문·매핑 지침에 포함될 때 | 지식 근거가 가설을 뒷받침하는지, predictor에 결과 정보가 새어 들어가는지 판단합니다. |
| [concept_evidence_review.md](common_instructions/board/concept_evidence_review/concept_evidence_review.md) | 근거 검토 에이전트 · concept 근거 검토를 수행할 때 | 제안된 각 concept의 의미가 제공된 OKF 발췌문으로 뒷받침되는지 검토합니다. |
| [data.md](common_instructions/board/data_agent/data.md) | 데이터 에이전트 · 데이터 작업을 받을 때 | 요청된 열로 데이터를 준비하고 분할 계획과 결과를 제출합니다. |
| [_two_way_data.md](common_instructions/board/data_agent/_two_way_data.md) | 데이터 에이전트 · 학습·테스트 2분할 정책을 적용할 때 | 사용자가 지정한 분할 조건을 따르고 별도 검증 세트나 내부 반복을 추가하지 않도록 합니다. |
| [ml.md](common_instructions/board/ml_agent/ml.md) | ML 에이전트 · 모델 학습 작업을 받을 때 | 준비된 데이터로 학습하고 평가 결과를 기록합니다. |
| [_ml_common.md](common_instructions/board/ml_agent/_ml_common.md) | ML 에이전트 · 로지스틱 회귀 또는 XGBoost 스킬을 사용할 때 | 선택한 모델, 데이터 분할, 학습·평가 범위 및 결과 기록 규칙을 따릅니다. |
| [interpreter.md](common_instructions/board/interpreter_agent/interpreter.md) | 해석 에이전트 · 모델 결과 해석 단계 | 선택된 해석 스킬을 적용하고 결과 전체를 저장합니다. |
| [report.md](common_instructions/board/explanation_agent/report.md) | 설명 에이전트 · 보고서 작성 단계 | 선택된 설명 스킬로 작성한 Markdown 보고서 전체를 반환합니다. |
| [_claim_preamble.md](common_instructions/board/shared/_claim_preamble.md) | 데이터·ML·해석 에이전트 · 공유 작업판에서 작업을 받을 때 | 지정된 실행과 작업자 이름으로 작업을 받고 같은 이름으로 결과를 제출합니다. |

## 피처 선택 규칙은 어디에서 바꾸는가?

1. **후보 검색 조건**은 코드에서 정합니다. 새 `matcher_no_feedback` 실험은 각 concept에서 허용된 열 중 코사인 유사도가 0.85 이상인 상위 5개까지 남깁니다. 설정은 [실험 정책](../pipeline/experiment_policy.py), 적용은 [매칭 코드](../pipeline/blind_matching.py)에서 확인할 수 있습니다.
2. **최종 선택 기준**은 가설 에이전트의 지침입니다. [최종 검토 코드](../pipeline/final_feature_review.py)는 여러 concept에 매칭된 열 이름을 합쳐 중복을 제거한 뒤 데이터셋 순서로 전달합니다. 입력 필드는 `objective`, `target`, `hypothesis_skill`, `candidates`입니다. 에이전트는 원래 가설 스킬과 [최종 선택 지침](common_instructions/board/hypothesis_agent/final_feature_review.md)에 따라 후보 중 필요한 열을 고릅니다. 최종 선택 개수는 고정되어 있지 않습니다.

## ML 참고자료는 언제 들어가는가?

[ML Knowledge (1).md](<reference_knowledge/ml_agent/ML Knowledge (1).md>)는 전처리, 교차검증, 튜닝, 평가 지표를 설명합니다. ML 프롬프트를 새로 조립할 때 설정된 참고 문서가 있으면 본문을 자동으로 덧붙입니다. 가설 단계에서 No Knowledge 스킬을 선택한 실행에도 ML 단계에서는 이 참고서를 사용할 수 있습니다. 학습 조건은 해당 실험에 저장된 평가 계획과 선택된 ML 스킬을 따릅니다.

[문서 로더](../control/catalog.py)는 개별 경로(`MEMSTARA_ML_REFERENCE_PATH`), 공유 디렉터리(`MEMSTARA_SHARED_SKILLS_DIR`의 `ml-reference.md`), 저장소 기본 문서 순으로 **설정된 경로 하나**를 선택합니다. 선택된 위치에 파일이 없으면 참고자료를 생략합니다. 새 참고서를 연결하려면 이 경로 설정 또는 로더를 사용하세요. [프롬프트 조립 코드](../pipeline/prompts.py)
