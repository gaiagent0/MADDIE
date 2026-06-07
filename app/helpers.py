from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import APP_SETTINGS_PATH, load_json, save_json

DEFAULT_PROVIDER = "ollama"

# Az elérhető szolgáltatók beépített profilja.
# Itt nincsenek titkos kulcsok, csak alapértelmezett címek.
PROVIDERS: dict[str, dict[str, Any]] = {
    "ollama": {
        "label": "Ollama (lokális)",
        "base_url": "http://localhost:11434/v1",
        "api_key": "",
        "needs_key": False,
        "notes": "CPU/GPU, több modell elérhető.",
    },
    "lmstudio": {
        "label": "LM Studio (lokális)",
        "base_url": "http://localhost:1234/v1",
        "api_key": "",
        "needs_key": False,
        "notes": "LM Studio OpenAI kompat. mód.",
    },
    "llamacpp": {
        "label": "llama.cpp (lokális)",
        "base_url": "http://localhost:8083/v1",
        "api_key": "",
        "needs_key": False,
        "notes": "llama.cpp szerver.",
    },
    "foundry": {
        "label": "Foundry Local (NPU)",
        "base_url": "http://localhost:5272/v1",
        "api_key": "",
        "needs_key": False,
        "notes": "Snapdragon NPU.",
    },
    "litellm": {
        "label": "LiteLLM proxy (lokális)",
        "base_url": "http://localhost:4001/v1",
        "api_key": "",
        "needs_key": False,
        "notes": "Összesített proxy.",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key": "",
        "needs_key": True,
        "notes": "Több API kulcs között választhat.",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "needs_key": True,
        "notes": "OpenAI API.",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "api_key": "",
        "needs_key": True,
        "notes": "OpenAI-kompatibilis végpont.",
    },
    "gemini": {
        "label": "Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key": "",
        "needs_key": True,
        "notes": "Generative Language OpenAI-kompat.",
    },
    "custom": {
        "label": "Egyedi OpenAI-kompat.",
        "base_url": "http://localhost:11434/v1",
        "api_key": "",
        "needs_key": False,
        "notes": "Egy saját végpont használata.",
    },
}


def _read_settings() -> dict[str, Any]:
    if not APP_SETTINGS_PATH.exists():
        return {}
    try:
        return json.loads(APP_SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_settings(data: dict[str, Any]) -> None:
    APP_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    APP_SETTINGS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def apply_provider_preset(provider: str, settings: dict[str, Any]) -> dict[str, Any]:
    preset = PROVIDERS.get(provider)
    if not preset:
        return settings

    base_url = (settings.get("llm_base_url") or "").strip()
    api_key = (settings.get("llm_api_key") or "").strip()

    # Ha manuálisan megváltoztatták a címet, azt tartsuk meg, amíg nem új provider.
    if provider not in (settings.get("llm_provider"),):
        base_url = preset["base_url"]
        api_key = preset["api_key"]

    settings["llm_provider"] = provider
    settings["llm_base_url"] = base_url
    settings["llm_api_key"] = api_key
    return settings


def migrate_legacy_settings(settings: dict[str, Any]) -> dict[str, Any]:
    if "llm_provider" in settings:
        return settings

    base_url = (settings.get("llm_base_url") or "").strip()
    api_key = (settings.get("llm_api_key") or "ollama").strip()

    provider = DEFAULT_PROVIDER

    if "openrouter" in base_url:
        provider = "openrouter"
    elif "generativelanguage.googleapis.com" in base_url or "gemini" in base_url:
        provider = "gemini"
    elif "groq" in base_url:
        provider = "groq"
    elif "local" not in base_url and base_url:
        provider = "custom"

    legacy_model = (settings.get("llm_model") or "").strip()
    if legacy_model and not settings.get("llm_model"):
        settings["llm_model"] = legacy_model

    settings["llm_provider"] = provider
    return settings
