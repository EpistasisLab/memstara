# To trace how this module is used, follow its import in llm.py and hypothesis_exploration.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_motoro_transport_contract.py.
"""Temporary Motoro transport compatibility boundary, not an execution engine.

Motoro 0.15.1 hard-codes three Tenacity transport attempts. Its public
max_retries controls structured-output repair instead. Until Motoro exposes a
per-service transport policy, suppress only those inner attempts here so the
experiment request loop remains the single retry owner. Never patch Motoro's
global methods or settings. All provider calls and records still use Motoro.
"""

import inspect
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, cast

from tenacity import retry, stop_after_attempt
from motoro.services.llm_service import LLMService
from memstara.pipeline.prompts import verify_model_messages


class MotoroTransportCompatibilityError(RuntimeError):
    """The installed transport cannot safely preserve the single-owner contract."""


class _RetryWrapped(Protocol):
    def retry_with(self, **kwargs: Any) -> Callable[..., Awaitable[Any]]: ...


_METHODS = ("_complete", "_complete_with_tools_once", "_complete_text")


def validate_transport_contract():
    """Fail before a provider request when the required wrapper surface changes.

    This is a structural guard, not a claim of compatibility with every future
    Motoro release. Behavioral contract tests remain necessary on upgrades.
    """
    for name in _METHODS:
        method = getattr(LLMService, name, None)
        if not callable(getattr(method, "retry_with", None)) or not inspect.iscoroutinefunction(method):
            raise MotoroTransportCompatibilityError(
                f"Motoro transport compatibility changed at {name}; no model request was made. "
                "Review the installed Motoro version and transport contract tests before retrying."
            )


class SingleAttemptLLMService(LLMService):
    """Keep the upstream public methods and record creation unchanged."""

    def __init__(self, *args, **kwargs):
        validate_transport_contract()
        super().__init__(*args, **kwargs)

    # Preserve the upstream decorated-method interface without adding retries.
    # The request-level recovery loop remains the only transport retry owner.
    @retry(stop=stop_after_attempt(1), reraise=True)
    async def _complete(self, config, messages, *args, **kwargs):
        verify_model_messages(messages)
        return await cast(_RetryWrapped, LLMService._complete).retry_with(stop=stop_after_attempt(1))(
            self, config, messages, *args, **kwargs
        )

    @retry(stop=stop_after_attempt(1), reraise=True)
    async def _complete_with_tools_once(self, config, messages, *args, **kwargs):
        verify_model_messages(messages)
        return await cast(_RetryWrapped, LLMService._complete_with_tools_once).retry_with(stop=stop_after_attempt(1))(
            self, config, messages, *args, **kwargs
        )

    @retry(stop=stop_after_attempt(1), reraise=True)
    async def _complete_text(self, config, messages, *args, **kwargs):
        verify_model_messages(messages)
        return await cast(_RetryWrapped, LLMService._complete_text).retry_with(stop=stop_after_attempt(1))(
            self, config, messages, *args, **kwargs
        )
