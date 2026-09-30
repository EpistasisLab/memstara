"""Verify environment-selected Azure routing without making model calls."""
import asyncio
from types import SimpleNamespace
import pytest
from memstara.env import configured_llm, configured_api_base


def test_environment_overrides_old_draft(monkeypatch):
    monkeypatch.setenv('MEMSTARA_LLM_PROVIDER', 'openai')
    monkeypatch.setenv('MEMSTARA_LLM_MODEL', 'gpt-4o')
    assert configured_llm('azure_foundry', 'claude-sonnet-4-6') == ('openai', 'gpt-4o')


def test_missing_environment_rejects_saved_selection(monkeypatch):
    monkeypatch.delenv('MEMSTARA_LLM_PROVIDER', raising=False)
    monkeypatch.delenv('MEMSTARA_LLM_MODEL', raising=False)
    with pytest.raises(ValueError, match='MEMSTARA_LLM_PROVIDER'):
        configured_llm('anthropic', 'custom')


def test_motoro_native_resolver_keeps_azure_endpoint(monkeypatch):
    import pytest
    pytest.importorskip("motoro", reason="Requires optional Motoro runtime; exercised in the full development suite")
    from motoro import config as core_config
    from motoro.schemas.agent import ModelConfig, LLMProvider
    from motoro.services.credentials import env_credential_resolver
    base = 'https://example-resource.services.ai.azure.com/openai/v1/'
    monkeypatch.setenv('MEMSTARA_LLM_PROVIDER', 'openai')
    monkeypatch.setenv('MEMSTARA_LLM_API_BASE', base)
    monkeypatch.setattr(core_config, 'settings', SimpleNamespace(openai_api_key='test-only-key'))
    config = ModelConfig(provider=LLMProvider('openai'), model='gpt-4o', api_base=configured_api_base('openai'))
    conn = asyncio.run(env_credential_resolver(config))
    assert conn['api_base'] == base
    assert conn['api_key'] == 'test-only-key'
    assert config.model == 'gpt-4o'


@pytest.mark.parametrize('base', ['http://example.com', 'https://secret@example.com', 'https://example.com/?api-key=secret'])
def test_invalid_endpoint_rejected(monkeypatch, base):
    monkeypatch.setenv('MEMSTARA_LLM_PROVIDER', 'openai')
    monkeypatch.setenv('MEMSTARA_LLM_API_BASE', base)
    with pytest.raises(ValueError):
        configured_api_base('openai')


def test_foundry_preflight_accepts_explicit_base_without_resource(monkeypatch):
    monkeypatch.delenv('ANTHROPIC_FOUNDRY_BASE_URL', raising=False)
    from memstara.env import missing_vars
    monkeypatch.setenv('MEMSTARA_LLM_PROVIDER', 'azure_foundry')
    monkeypatch.setenv('MEMSTARA_LLM_API_BASE', 'https://example.services.ai.azure.com/anthropic')
    monkeypatch.setenv('ANTHROPIC_FOUNDRY_API_KEY', 'synthetic')
    monkeypatch.delenv('ANTHROPIC_FOUNDRY_RESOURCE', raising=False)
    assert not any('ANTHROPIC_FOUNDRY' in problem for problem in missing_vars('azure_foundry'))
    monkeypatch.setenv('MEMSTARA_LLM_API_BASE', '')
    assert any('ANTHROPIC_FOUNDRY_RESOURCE' in problem for problem in missing_vars('azure_foundry'))


def test_foundry_explicit_base_still_requires_credential(monkeypatch):
    from memstara.env import missing_vars
    monkeypatch.setenv('MEMSTARA_LLM_PROVIDER', 'azure_foundry')
    monkeypatch.setenv('MEMSTARA_LLM_API_BASE', 'https://example.services.ai.azure.com')
    monkeypatch.delenv('ANTHROPIC_FOUNDRY_API_KEY', raising=False)
    assert any('ANTHROPIC_FOUNDRY_API_KEY' in problem for problem in missing_vars('azure_foundry'))
