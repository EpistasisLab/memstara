"""Memstara-owned provider compatibility, injected through Motoro's public seam."""
from typing import Any
from contextlib import contextmanager
from contextvars import ContextVar

from motoro.services.llm_service import LLMService

_request_options = ContextVar('memstara_provider_options', default=None)
_callback_installed = False


def provider_policy(model):
    """Freeze a bounded reasoning condition for Qwen pipeline runs."""
    if model.lower().rsplit('/', 1)[-1].startswith('qwen'):
        return {'max_tokens': 8192, 'extra_body': {'reasoning_effort': 'none'},
                'stage_reasoning_effort': {'report': 'low'}}
    return {}


def apply_request_options(kwargs):
    options = _request_options.get()
    if not options or not provider_policy(kwargs.get('model', '')):
        return kwargs
    extra = dict(kwargs.get('extra_body') or {})
    extra.update(options['extra_body'])
    return {**kwargs, 'max_tokens': max(kwargs.get('max_tokens') or 0, options['max_tokens']),
            'extra_body': extra}


def apply_interpretation_budget(kwargs):
    """Give technical interpretation room without changing reasoning or its skill."""
    from memstara.pipeline.diagnostics import call_context
    context = call_context.get()
    if (context and context[2].startswith('interpret#')
            and runtime_timeouts(kwargs.get('model', ''))):
        return {**kwargs, 'max_tokens': 65536}
    return kwargs


@contextmanager
def _request_policy(model):
    global _callback_installed
    if not _callback_installed:
        import litellm
        from litellm.integrations.custom_logger import CustomLogger

        class ProviderOptions(CustomLogger):
            async def async_pre_call_deployment_hook(self, kwargs, call_type):
                from memstara.pipeline.io_audit import provider_input
                kwargs = apply_request_options(kwargs)
                kwargs = apply_interpretation_budget(kwargs)
                from memstara.pilot_runtime import reserve_request
                from memstara.pipeline.reliability import before_provider
                await before_provider(kwargs)
                kwargs = reserve_request(kwargs)
                if _request_options.get() is not None:
                    kwargs = {**kwargs, 'num_retries': 0, 'max_retries': 0}
                    from memstara.pipeline.diagnostics import call_context
                    if call_context.get() and runtime_timeouts(kwargs.get('model', '')):
                        import httpx
                        kwargs['timeout'] = httpx.Timeout(1800, connect=15, read=1800, write=60, pool=15)
                provider_input(kwargs)
                return kwargs

            async def async_post_call_success_deployment_hook(self, request_data, response, call_type):
                from memstara.pipeline.io_audit import provider_output
                provider_output(request_data, response)
                return None

        litellm.callbacks.append(ProviderOptions())
        _callback_installed = True
    options = provider_policy(model)
    from memstara.pipeline.diagnostics import call_context
    context = call_context.get()
    stage = context[2] if context else None
    report_stage = isinstance(stage, str) and (stage == 'report' or stage.startswith('report-retry'))
    effort = options.get('stage_reasoning_effort', {}).get('report' if report_stage else stage)
    if report_stage and options:
        from memstara.pipeline.report_recovery import output_budget
        options['max_tokens'] = output_budget.get()
    if effort:
        options['extra_body']['reasoning_effort'] = effort
    token = _request_options.set(options)
    try:
        yield
    finally:
        _request_options.reset(token)


def runtime_timeouts(model):
    """Allow bounded long-context Qwen and Claude calls without short-timeout churn."""
    if model.lower().rsplit('/', 1)[-1].startswith(('qwen', 'claude')):
        return {'llm_call_timeout_seconds': 1800, 'hook_timeout_seconds': 5460,
                'agent_timeout_seconds': 10800}
    return {}


def _provider_messages(messages: list[dict[str, Any]], model_str: str) -> list[dict[str, Any]]:
    """Qwen templates accept one leading system message; preserve instruction order.

    Normalize only the outbound prefix, never the stored conversation or later
    system/tool turns. Other model families retain their original message layout.
    """
    if not model_str.lower().rsplit("/", 1)[-1].startswith("qwen"):
        return list(messages)
    end = 0
    while end < len(messages) and messages[end].get("role") == "system":
        end += 1
    if end < 2:
        return list(messages)
    contents = [message["content"] for message in messages[:end]]
    if all(isinstance(content, str) for content in contents):
        content = "\n\n".join(contents)
    else:
        content = []
        for item in contents:
            content.extend([{"type": "text", "text": item}] if isinstance(item, str) else item)
    return [{"role": "system", "content": content}, *messages[end:]]


class PipelineLLMService(LLMService):
    """Keep upstream Motoro unchanged while adapting this pipeline's requests."""

    async def _recorded(self, method, config, messages, *args, **kwargs):
        from memstara.pipeline.io_audit import service_scope, service_output
        from memstara.pilot_runtime import policy
        if policy() and method.__name__ in ('complete', 'complete_with_tools'):
            kwargs['max_retries'] = 0
        prepared = _provider_messages(messages, config.model)
        with service_scope(config.model, prepared) as record:
            with _request_policy(config.model):
                try:
                    result = await method(config, prepared, *args, **kwargs)
                except Exception as exc:
                    # Persist the first failure before any caller can replace it with
                    # a hook error or try another stage. Exception text is never saved.
                    from memstara.pipeline.reliability import record_provider_failure
                    record_provider_failure(exc)
                    raise
                service_output(record, result)
                return result

    async def complete(self, config, messages, response_model, *args, **kwargs):
        return await self._recorded(super().complete, config, messages, response_model, *args, **kwargs)

    async def complete_text(self, config, messages, *args, **kwargs):
        return await self._recorded(super().complete_text, config, messages, *args, **kwargs)

    async def complete_with_tools(self, config, messages, tools, *args, **kwargs):
        return await self._recorded(super().complete_with_tools, config, messages, tools, *args, **kwargs)

    # Tenacity's public retry_with API returns a new wrapper. The upstream class,
    # decorators and all other Motoro consumers remain unchanged. These adapters
    # cover transport retries, which max_retries=0 (validation only) does not.
    async def _complete(self, *args, **kwargs):
        from tenacity import stop_after_attempt
        return await LLMService._complete.retry_with(stop=stop_after_attempt(1))(self, *args, **kwargs)

    async def _complete_with_tools_once(self, *args, **kwargs):
        from tenacity import stop_after_attempt
        return await LLMService._complete_with_tools_once.retry_with(stop=stop_after_attempt(1))(
            self, *args, **kwargs)

    async def _complete_text(self, *args, **kwargs):
        from tenacity import stop_after_attempt
        return await LLMService._complete_text.retry_with(stop=stop_after_attempt(1))(self, *args, **kwargs)
