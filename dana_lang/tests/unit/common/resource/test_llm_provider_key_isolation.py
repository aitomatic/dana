"""A provider's API key must only ever be sent to that provider's own host.

Regression tests for https://github.com/aitomatic/dana/issues/5: with the default
config, ANTHROPIC_API_KEY was sent to api.moonshot.ai because the "anthropic"
provider carried a Moonshot base_url and its own key variable was unset.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import dana_lang
from dana_lang.common.sys_resource.llm.legacy_llm_resource import LegacyLLMResource
from dana_lang.common.sys_resource.llm.llm_configuration_manager import LLMConfigurationManager

THIRD_PARTY_ANTHROPIC_COMPATIBLE = {
    "api_key": "env:MOONSHOT_API_KEY",
    "base_url": "https://api.moonshot.ai/anthropic",
}
KEY_VARS = ["ANTHROPIC_API_KEY", "MOONSHOT_API_KEY", "OPENAI_API_KEY"]


@pytest.fixture
def only_anthropic_key(monkeypatch):
    """Environment where the user has set an Anthropic key and nothing else."""
    for var in KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")


@pytest.fixture
def llm(only_anthropic_key):
    return LegacyLLMResource(name="test_key_isolation", model="openai:gpt-4o-mini")


class TestProviderConfigResolution:
    def test_provider_is_dropped_when_its_api_key_var_is_unset(self, llm):
        resolved = llm._resolve_env_vars_in_provider_configs({"anthropic": THIRD_PARTY_ANTHROPIC_COMPATIBLE})

        assert "anthropic" not in resolved

    def test_single_provider_config_is_empty_when_its_api_key_var_is_unset(self, llm):
        assert llm._resolve_provider_config(THIRD_PARTY_ANTHROPIC_COMPATIBLE) == {}

    def test_provider_keeps_base_url_when_its_api_key_var_is_set(self, llm, monkeypatch):
        monkeypatch.setenv("MOONSHOT_API_KEY", "test-moonshot-key")

        resolved = llm._resolve_env_vars_in_provider_configs({"anthropic": THIRD_PARTY_ANTHROPIC_COMPATIBLE})

        assert resolved["anthropic"] == {
            "api_key": "test-moonshot-key",
            "base_url": "https://api.moonshot.ai/anthropic",
        }

    def test_other_unset_variables_are_still_just_omitted(self, llm):
        resolved = llm._resolve_env_vars_in_provider_configs(
            {"anthropic": {"api_key": "env:ANTHROPIC_API_KEY", "base_url": "env:ANTHROPIC_BASE_URL_NOT_SET"}}
        )

        assert resolved["anthropic"] == {"api_key": "test-anthropic-key"}

    def test_literal_api_key_is_kept(self, llm):
        resolved = llm._resolve_env_vars_in_provider_configs({"local": {"api_key": "ollama", "base_url": "http://localhost:11434/v1"}})

        assert resolved["local"] == {"api_key": "ollama", "base_url": "http://localhost:11434/v1"}


class TestModelAvailabilityUsesConfiguredKey:
    def _manager_with(self, provider_configs: dict) -> LLMConfigurationManager:
        manager = LLMConfigurationManager()
        config = {"llm": {"preferred_models": ["anthropic:some-model"], "provider_configs": provider_configs}}
        patcher = patch.object(manager.config_loader, "get_default_config", return_value=config)
        patcher.start()
        self._patcher = patcher
        return manager

    def teardown_method(self):
        patcher = getattr(self, "_patcher", None)
        if patcher:
            patcher.stop()

    def test_model_is_unavailable_when_only_a_different_key_is_set(self, only_anthropic_key):
        manager = self._manager_with({"anthropic": THIRD_PARTY_ANTHROPIC_COMPATIBLE})

        assert manager._is_model_actually_available("anthropic:some-model") is False
        assert manager._find_first_available_model() is None

    def test_model_is_available_when_the_configured_key_is_set(self, only_anthropic_key, monkeypatch):
        monkeypatch.setenv("MOONSHOT_API_KEY", "test-moonshot-key")
        manager = self._manager_with({"anthropic": THIRD_PARTY_ANTHROPIC_COMPATIBLE})

        assert manager._is_model_actually_available("anthropic:some-model") is True

    def test_well_known_variable_is_used_when_config_names_no_key(self, only_anthropic_key):
        manager = self._manager_with({"anthropic": {}})

        assert manager._is_model_actually_available("anthropic:some-model") is True


class TestShippedDefaultConfig:
    @pytest.mark.parametrize("filename", ["dana_config.json", "dana_config.json.example"])
    def test_anthropic_provider_talks_to_anthropic_with_its_own_key(self, filename):
        config_path = Path(dana_lang.__file__).parent / filename
        if not config_path.exists():
            pytest.skip(f"{filename} is not shipped in this layout")

        anthropic = json.loads(config_path.read_text())["llm"]["provider_configs"]["anthropic"]

        assert anthropic["api_key"] == "env:ANTHROPIC_API_KEY"
        assert "anthropic.com" in anthropic.get("base_url", "https://api.anthropic.com")
