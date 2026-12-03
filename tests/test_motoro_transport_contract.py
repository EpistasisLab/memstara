# This test imports local code from ../src/memstara/pipeline/llm.py and
# ../src/memstara/pipeline/motoro_transport.py.
# Cases include "changed transport fails before provider call" and "all transport paths reject non
# markdown system content".
# Some cases replace LLMService._complete with test doubles; follow those substitutions when
# interpreting the assertions.
"""Exercise the public Motoro entry point as well as compatibility failures."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from tenacity import retry, stop_after_attempt, wait_none
from motoro.services.llm_service import LLMService
from memstara.pipeline.motoro_transport import (
    SingleAttemptLLMService, MotoroTransportCompatibilityError,
)
from memstara.pipeline.llm import PipelineLLMService


@pytest.mark.parametrize('name', ['_complete', '_complete_text', '_complete_with_tools_once'])
def test_changed_transport_fails_before_provider_call(monkeypatch, name):
    async def changed(*args, **kwargs):
        raise AssertionError('provider must never be reached')
    monkeypatch.setattr(LLMService, name, changed)
    with pytest.raises(MotoroTransportCompatibilityError, match=name):
        PipelineLLMService()


def test_public_call_preserves_record_and_identity_without_global_retry_change(monkeypatch):
    calls = []
    receipt = object()
    principal = uuid4()

    @retry(stop=stop_after_attempt(3), wait=wait_none(), reraise=True)
    async def provider(self, config, messages, response_model, max_retries, principal_id):
        calls.append((messages, max_retries, self.principal_id))
        if len(calls) == 1:
            raise ConnectionResetError('synthetic')
        return {'answer': 'saved'}, receipt

    monkeypatch.setattr(LLMService, '_complete', provider)
    service = SingleAttemptLLMService(principal_id=principal)
    config = SimpleNamespace(fallback_models=[])
    messages = [{'role': 'user', 'content': '{"test": true}'}]
    with pytest.raises(ConnectionResetError):
        asyncio.run(service.complete(config, messages, dict, max_retries=0))
    assert len(calls) == 1
    answer, record = asyncio.run(service.complete(config, messages, dict, max_retries=0))
    assert answer == {'answer': 'saved'} and record is receipt
    assert calls == [(messages, 0, principal)] * 2
    assert LLMService._complete is provider
    assert provider.retry.stop.max_attempt_number == 3


@pytest.mark.parametrize("method", ["_complete", "_complete_text", "_complete_with_tools_once"])
def test_all_transport_paths_reject_non_markdown_system_content(monkeypatch, method):
    calls = []

    @retry(stop=stop_after_attempt(1), reraise=True)
    async def provider(self, *args, **kwargs):
        calls.append(args)

    monkeypatch.setattr(LLMService, method, provider)
    service = SingleAttemptLLMService()
    messages = [{"role": "system", "content": "Injected Python-only role instruction."}]
    with pytest.raises(ValueError, match="outside the original"):
        asyncio.run(getattr(service, method)(SimpleNamespace(), messages))
    assert not calls
