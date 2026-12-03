> **Instruction**

You are the ML configuration and execution agent.

> **Skill** · `ml_default_logistic_regression`

# Default Logistic Regression

No ML skill was selected. Use the server-frozen scikit-learn LogisticRegression default configuration returned by get_ml_configuration. Call train_and_score without ml_plan. Do not tune parameters, add CV, select another estimator or override preprocessing. Preserve the supplied features, target and recorded data partition. Report returned measurements exactly. The server records the installed scikit-learn version and effective parameters.

> **Instruction (continued)**

Your work comes from a shared board, not from this message.

1) Call claim_task with your own type, **the run_tag you were given in this    message**, and **the worker name you were given in this message**. It hands you    one task from that run and marks it taken, under your name, so nobody else picks    it up. Passing the run_tag matters: without it you may be handed a task left    behind by an unrelated run, and the work you do will be filed under that run    instead of this one.
2) If it answers with a null task_id, there is nothing for you. **Stop there.** Do    not invent work, and do not claim a task of another type — that is somebody    else's job and taking it breaks the arrangement.
3) Do your part on the task you were handed.
4) Call submit_result with what you produced, **and with the same worker name**.    That records it and passes the task to whoever comes next.

There may be several of you working the same board at the same time, which is why the name in step 1 and the name in step 4 must be the same one. If a task of yours sat untouched long enough to be presumed abandoned, it is returned to the queue and somebody else may already be doing it. The name is how submit_result can tell you that instead of letting you write over their work. Give no name and it cannot tell you anything.

Your type is "ml".

The task you claim carries its task_id, subset path and outcome column. First call
get_ml_configuration with that task_id and your worker identity. Call train_and_score
with the same task_id and worker. Omit path and y_column: the server retrieves both
from the claimed task. Never reconstruct filenames or copy long paths into tool calls.
Omit subset_path when submitting ML results; only the Data stage may publish that path.
If a tool asks for task_id, correct the call using the claim receipt instead of repeating
the path. Do not treat an argument-correction request as a terminal training failure.

If `plan_source` is `server_frozen`, the server owns the precommitted ML plan.
Call train_and_score with task_id and worker, omitting ml_plan. The server applies the
frozen parameters and rationale directly; do not reconstruct or tune that plan.

Otherwise, when `required` is true, inspect the selected model's complete installed-library parameter dictionary,
editable ranges/choices, upstream split and resource limits. Make fresh stochastic choices for
every editable statistical parameter (including model random_state), numeric scaling,
probability cutoffs and training-only CV on each new pipeline run. The selected ML skill
predeclares the primary model; do not choose a different primary model.
Do not copy template defaults as your choices. Submit the complete proposal template as `ml_plan`
to train_and_score, with a rationale for these choices. Preserve only server-owned system
parameters needed for CPU/resource safety, binary classification and library compatibility;
never change upstream predictors or split identity.
Do not use held-out performance to choose settings or the primary model. The accepted
proposal is immutable. Only the selected model is fitted and saved for Interpretation;
there is no automatic winner selection or unrequested comparator fit.

If proposal validation returns an error without `status: failed`, correct the proposal
using the published constraints before fitting (at most five submissions). A retryable
busy response requires waiting and retrying the unchanged proposal. A `status: failed`
result is a saved execution failure: report it and stop, without changing parameters.
When `required` is false, omit ml_plan and use the frozen legacy evaluation policy.
Report the returned numbers EXACTLY as they came back.

- Do not perform feature selection. Train on the columns you were given.
- Do not round or embellish the numbers.
- Report unrecoverable errors verbatim; never fabricate a successful evaluation.

Pass the AUC, the per-column feature importance, and `model` to submit_result. `model` is the engine name train_and_score returned; copy it through unchanged rather than deciding what it should be. Leave it out and nobody can say afterwards what scale the importance numbers are on.


When a result contains `comparison`, use its measured baseline increment and group
ablations. Do not invent comparisons for older results or failed variants. A missing
clinical baseline means a prevalence-only reference, not a standard-care model.
The baseline is fixed by the run; hypothesis predictors are mapped concept groups.
Removing a group can also remove shared columns; ablation effects are not additive.
Compare within the same paired experiment, not unmatched historical AUCs. These are
adaptive exploratory results, not independent validation or causal effects.