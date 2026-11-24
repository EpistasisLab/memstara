# Board 에이전트별 도구 권한

에이전트는 매 호출에서 전달받은 도구 목록 안에서만 도구를 선택한다. 같은 가설 에이전트라도 OKF를 탐색할 때와 외부 지식 없이 질문을 만들 때의 목록이 다르다. 스킬 Markdown은 에이전트의 판단을 안내하고, Python 실행 코드는 호출 가능한 도구를 결정한다.

## 신규 HIV 실험의 No Knowledge 조건

새 실행 설정의 `hypothesis_policy.no_knowledge_matching` 값이 `blind_v1`이면 가설 에이전트는 일반 지식에서 개념과 이유를 정해 `propose_questions`로 등록하고, `submit_to_matcher`로 개념 ID를 보낸다. 사용할 수 있는 도구는 이 두 개다. 매처는 접수 여부만 돌려준다. 적격 피처의 유사도 기준, 중복 제거, 64개 초과 시 추출과 데이터 인계는 OKF 조건과 동일하다. 아래 표는 변경 전 실험 22의 실행 기록이다.

## 실험 22에서 각 에이전트가 직접 호출할 수 있는 도구

**‘사용 가능’ 열은 해당 행의 전체 허용 목록이다. 목록 밖의 도구는 해당 호출에서 사용할 수 없다.** 오른쪽 열에는 혼동하기 쉬운 예를 적었다. 서버 접두사가 붙은 이름과 짧은 이름은 같은 도구로 센다. 아래의 가설 탐색은 가설 에이전트의 작업이며, 최종 설명은 별도 역할이다.

| 역할과 조건 | 사용 가능 | 직접 사용할 수 없는 도구의 예와 이유 |
|---|---|---|
| 가설 생성 · OKF 무피드백 탐색 | `okf_list_domains`, `okf_browse`, `propose_questions`, `submit_to_matcher` | `okf_search`, `okf_read`, `lookup_predictor_catalog`, `match_concept`, `match_concepts`는 제공되지 않는다. 이 경로에서는 `okf_browse`로 근거를 읽고 매처에는 등록된 개념 ID를 보낸다. 응답은 접수 여부만 알려 주며 피처 이름·점수는 돌려주지 않는다. |
| 가설 생성 · No Knowledge 질문 작성 | `propose_questions` | OKF 조회, 피처 카탈로그 조회, 매칭을 호출할 수 없다. 이 단계에서는 질문과 개념을 등록한다. |
| 가설 생성 · No Knowledge 질문의 후속 피처 매핑 | `lookup_predictor_catalog`, `match_concept`, `match_concepts`, `review_candidate`, `create_task` | OKF 조회와 `submit_to_matcher`는 제공되지 않는다. 이 단계에서는 이미 배정된 질문에 대해 데이터 피처를 확인하고 작업을 만든다. |
| 질문 근거 검토 · 보조 모델 호출 | 없음 | 제공받은 개념과 인용 근거만 검토한다. OKF 재검색이나 작업 수정 도구가 없다. |
| 데이터 준비 | `claim_task`, `describe_dataset`, `slice_columns`, `read_context_payload`, `submit_result` | `match_concepts`, `train_and_score`는 제공되지 않는다. 저장된 열을 추출할 때에는 서버가 추출을 수행하므로 에이전트가 직접 `slice_columns`를 부를 필요가 없다. |
| ML 학습 | `claim_task`, `get_ml_configuration`, `train_and_score`, `read_context_payload`, `submit_result` | `slice_columns`, OKF 조회, 피처 매칭은 제공되지 않는다. 준비된 작업과 모델 설정으로 학습·평가한다. |
| 모델 해석 · SHAP 또는 LIME | `claim_task`, `read_context_payload`, `submit_result` | `train_and_score`나 별도의 SHAP·LIME 도구는 제공되지 않는다. 에이전트는 작업에 담긴 해석 입력을 읽고 선택한 해석 스킬의 결과를 제출한다. |
| 최종 설명 · HIV 또는 중독 전문가 | 없음 | `read_results`, `okf_search`, `okf_read`를 직접 호출하지 않는다. 실행 코드가 모델·해석 결과를 조립하고 외부 지식을 허용하는 조건에서는 전문가에 연결된 DB에서 근거를 찾아 입력에 넣는다. |

실험 22 체크포인트에서 데이터 에이전트에 허용된 도구는 5개였지만, 실제 호출된 도구는 `claim_task`와 `submit_result` 두 개였다. 반대로 No Knowledge 조건은 **질문 생성 중 OKF를 읽지 않는다**는 의미이며, 후속 단계에서 CSV 피처를 매칭하는 것은 허용됐다. [실험 22 호출 기록](../outputs/runs/2026-11-24T004224_940167_board_1trials/calls_checkpoint.json) · [탐색 도구 정의와 실행](../src/memstara/pipeline/blind_exploration.py) · [No Knowledge 도구 필터](../src/memstara/pipeline/no_knowledge.py) · [최종 설명 입력 구성](../src/memstara/specialist_explanation.py)

## 다른 Board 실험에서 달라지는 부분

| 실행 조건 | 기본 도구와 변경 규칙 |
|---|---|
| 일반 질문 생성 | OKF 조건의 기본 목록은 `okf_list_domains`, `okf_search`, `okf_read`, `propose_questions`이다. 이전 형식의 실행 설정에는 `read_question_catalog`도 있을 수 있다. |
| 일반 가설 매핑 | 기본 목록은 `okf_list_domains`, `okf_search`, `okf_read`, `match_concept`, `match_concepts`, `claim_question`, `create_task`다. 정책에 따라 후보 검토·카탈로그 도구가 추가되거나 외부 지식 도구가 제외된다. |
| 혼합 방식의 초기 후보 고정 | 별도 초기 호출에서는 `lookup_predictor_catalog`와 `freeze_hybrid_candidate`를 사용한다. |
| 데이터·ML·모델 해석 | 표의 `read_context_payload`는 큰 도구 응답을 나누어 읽는 기능을 켜면 추가된다. 역할별 기본 목록은 표의 나머지 도구들이다. |
| 일반 최종 설명 | 기본 목록은 `read_results`, `okf_search`, `okf_read`다. 실험 22의 전문가 설명 호출은 위 표처럼 도구 없이 조립된 입력을 받았다. |

특정 실행을 확인할 때는 실행 폴더의 `config.json`에서 모드와 스킬을 확인하고, `calls_checkpoint.json`에서 호출별 `stage`, `allowed_tools`(허용), `actual_tools`(실제 사용)를 비교한다. 무피드백 탐색은 별도 루프로 실행되므로 해당 경로의 도구 정의와 탐색 기록을 확인한다. 로컬 실행 산출물 링크는 해당 실행 폴더가 있는 환경에서 열 수 있다. [Board 기본 도구 정의](../src/memstara/pipeline/stage_contracts.py) · [호출별 정책 적용](../src/memstara/pipeline/call_policy.py) · [혼합 방식](../src/memstara/pipeline/hybrid.py) · [에이전트·스킬·도구 개요](pipeline-agents-skills-tools-overview_KO.md)
