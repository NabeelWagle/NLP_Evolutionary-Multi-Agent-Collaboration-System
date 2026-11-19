from __future__ import annotations

import pytest
from pydantic import ValidationError

from mas_platform.llm.client import LLMClient, LLMError
from mas_platform.settings import LLMSettings


@pytest.mark.parametrize(("provider", "base_url"), [
    ("hkgai", "https://api1.hkgai.net"),
    ("deepseek", "https://api.deepseek.com/v1"),
])
def test_supported_llm_backbones(provider, base_url):
    LLMSettings(provider=provider, base_url=base_url)


@pytest.mark.parametrize(("provider", "base_url"), [
    ("openai", "https://api.openai.com/v1"),
    ("anthropic", "https://api.anthropic.com"),
    ("deepseek", "https://api.openai.com/v1"),
    ("hkgai", "https://api.deepseek.com"),
    ("hkgai", "http://api1.hkgai.net"),
])
def test_unsupported_llm_backbones_are_rejected(provider, base_url):
    with pytest.raises(ValidationError):
        LLMSettings(provider=provider, base_url=base_url)


def test_llm_client_revalidates_mutated_provider():
    settings = LLMSettings(provider="hkgai", base_url="https://api1.hkgai.net", api_key="test")
    settings.provider = "openai"
    settings.base_url = "https://api.openai.com/v1"
    with pytest.raises(ValidationError):
        LLMClient(settings)


def test_http_client_cannot_be_used_with_mock_provider():
    with pytest.raises(LLMError, match="Use MockLLMClient"):
        LLMClient(LLMSettings(provider="mock", api_key="test"))
