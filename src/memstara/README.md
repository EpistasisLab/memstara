# Developer Guide to the Memstara Python Package

To trace one replicate, start with `run()` in [pipeline/board.py](pipeline/board.py). The role order is **Hypothesis → Data → ML → Interpretation → Explanation**. Inside `run_ready_tasks()`, the controller reads the shared task queue and dispatches Data, ML, or Interpretation work when it becomes ready. After verifying completion, it requests the Explanation report when the run settings call for one.

| What are you tracing? | Where to look |
| --- | --- |
| Which instructions and skills does an agent receive? | Start with the [agent guidance directory](agent_guidance/README.md). Follow [prompts.py](pipeline/prompts.py) for how Memstara loads the Markdown and [snapshot.py](pipeline/snapshot.py) for what it saves with the run. Hypothesis discovery stores the combined instruction and skill under `board/hypothesis_exploration:<skill>`. |
| When do concepts become candidate columns? | In [hypothesis_exploration.py](pipeline/hypothesis_exploration.py), find the call to `process_pending()` after discovery ends. [concept_feature_matching.py](pipeline/concept_feature_matching.py) applies the run’s matching policy to each concept. |
| Who chooses the final predictors? | In [final_feature_selection.py](pipeline/final_feature_selection.py), `select_final_features()` assembles one list of unique candidate names in dataset order and asks the hypothesis agent to select from it. |
| How does work pass from one role to the next? | [pipeline/board.py](pipeline/board.py) dispatches ready work. [mcp_servers/blackboard.py](mcp_servers/blackboard.py) handles task claims and submissions. The top-level [blackboard.py](blackboard.py) defines the database tables and run lock. |
| Where do the data split and seed come from? | [data_allocation.py](data_allocation.py) builds and validates the task’s split plan. [seed_schedule.py](seed_schedule.py) resolves its seed. For the backend-executed manual split, start at [manual_split.py](pipeline/manual_split.py). |
| Where are models trained and metrics calculated? | Follow `train_and_score` in [mcp_servers/ml.py](mcp_servers/ml.py) into [evaluation.py](evaluation.py). Individual metric calculations live in [performance_metrics.py](performance_metrics.py). |
| How does a fitted model produce interpretation evidence? | [interpretation_fanout.py](interpretation_fanout.py) routes work to the selected interpretation skills. [specialist_xai.py](specialist_xai.py) computes and records SHAP or LIME evidence. |
| What reaches the Explanation agent? | [report_inputs.py](report_inputs.py) scopes the report inputs to the loop. For domain-specific handoffs and citation checks, follow [specialist_explanation.py](specialist_explanation.py). |
