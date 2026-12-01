<!-- Runtime instructions. The loader removes HTML comments before computing prompt digests. -->

Your work comes from a shared board, not from this message.

1) Call claim_task with your own type, **the run_tag you were given in this    message**, and **the worker name you were given in this message**. It hands you    one task from that run and marks it taken, under your name, so nobody else picks    it up. Passing the run_tag matters: without it you may be handed a task left    behind by an unrelated run, and the work you do will be filed under that run    instead of this one.
2) If it answers with a null task_id, there is nothing for you. **Stop there.** Do    not invent work, and do not claim a task of another type — that is somebody    else's job and taking it breaks the arrangement.
3) Do your part on the task you were handed.
4) Call submit_result with what you produced, **and with the same worker name**.    That records it and passes the task to whoever comes next.

There may be several of you working the same board at the same time, which is why the name in step 1 and the name in step 4 must be the same one. If a task of yours sat untouched long enough to be presumed abandoned, it is returned to the queue and somebody else may already be doing it. The name is how submit_result can tell you that instead of letting you write over their work. Give no name and it cannot tell you anything.


<!-- conditional-instructions -->

## Board

### repair_attempt_id_this_is_a

````text
Repair attempt ID: {attempt}. This is a fresh attempt in the same scheduled item.
````

### you_are_worker_claim_a_task

````text
You are worker '{wid}'. Claim a '{ttype}' task from run_tag '{run_tag}' and do your part. Pass worker='{wid}' to both claim_task and submit_result. A final text answer does not save results. Call submit_result and verify its ok response before finishing.
````

## Call policy

### research_input_metadata

````text
Research input metadata:
````

## Llm

### current_board_assignment_worker_owns_task

````text
Current board assignment: worker {worker} owns task_id={task_id}. Continue this task and use this ID when submitting its result.
````

### your_previous_response_was_incomplete_and

````text
Your previous response was incomplete and was not executed. Use the existing tool results above; do not repeat successful actions. Keep the response concise and complete the pending task through its required tool. If an interpretation task is already claimed, call submit_result with the required interpretation and task_id; do not claim it again. Do not return an empty answer or invent missing evidence.
````

### tool_args_schema_invalid_this_turn

````text
tool_args_schema_invalid: this turn requires exactly one submit_result call
````

### my_proposed_tool_arguments_were_rejected

````text
My proposed tool arguments were rejected before execution.
````

### tool_argument_validation_failed_re_issue

````text
Tool argument validation failed: {value_1}. Re-issue the intended tool calls using the declared schema. Object parameters (including filters) must be JSON objects, not JSON-encoded strings. Use only allowed keys and values. Do not repeat earlier successful actions; none of the rejected calls were executed.
````
