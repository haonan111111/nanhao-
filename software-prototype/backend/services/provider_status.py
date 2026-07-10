# -*- coding: utf-8 -*-
"""Provider readiness inspection without exposing secrets."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any


PROVIDER_SPECS: dict[str, dict[str, dict[str, Any]]] = {
    "llm": {
        "mock": {"required_config": [], "real": False},
        "doubao": {
            "required_config": [
                "AI_COMPANION_DOUBAO_API_BASE",
                "AI_COMPANION_DOUBAO_API_KEY",
                "AI_COMPANION_DOUBAO_MODEL",
            ],
            "real": True,
        },
    },
    "asr": {
        "mock": {"required_config": [], "real": False},
    },
    "tts": {
        "mock": {"required_config": [], "real": False},
    },
}

PROVIDER_ENV_KEYS = {
    "llm": "AI_COMPANION_LLM_PROVIDER",
    "asr": "AI_COMPANION_ASR_PROVIDER",
    "tts": "AI_COMPANION_TTS_PROVIDER",
}


def env_value(env: Mapping[str, str], key: str, default: str = "") -> str:
    return str(env.get(key, default)).strip()


def selected_provider(env: Mapping[str, str], kind: str) -> str:
    return env_value(env, PROVIDER_ENV_KEYS[kind], "mock").lower() or "mock"


def provider_detail(env: Mapping[str, str], kind: str) -> dict[str, Any]:
    selected = selected_provider(env, kind)
    specs = PROVIDER_SPECS[kind]
    spec = specs.get(selected)
    if spec is None:
        return {
            "kind": kind,
            "selected": selected,
            "status": "unsupported",
            "is_mock": False,
            "required_config": [],
            "missing_config": [],
            "can_claim_real_ai": False,
            "message": f"Unsupported {kind.upper()} provider: {selected}",
        }

    required_config = list(spec["required_config"])
    missing_config = [key for key in required_config if not env_value(env, key)]
    is_mock = selected == "mock"
    status = "ready" if not missing_config else "not_ready"
    can_claim_real_ai = bool(spec["real"]) and status == "ready"

    if is_mock:
        message = "Mock provider is available for prototype testing only."
    elif status == "ready":
        message = "Real provider configuration is present; runtime calls may still fail and must not fallback silently."
    else:
        message = "Real provider is selected but required configuration is missing."

    return {
        "kind": kind,
        "selected": selected,
        "status": status,
        "is_mock": is_mock,
        "required_config": required_config,
        "missing_config": missing_config,
        "can_claim_real_ai": can_claim_real_ai,
        "message": message,
    }


def build_provider_status(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    source_env = os.environ if env is None else env
    providers = {
        kind: provider_detail(source_env, kind)
        for kind in ("llm", "asr", "tts")
    }
    blocking = [
        detail
        for detail in providers.values()
        if detail["status"] in {"not_ready", "unsupported"}
    ]
    return {
        "schema_version": "providers.status.v1",
        "providers": providers,
        "mock_disclosure_required": any(detail["is_mock"] for detail in providers.values()),
        "can_claim_real_ai": all(
            (not detail["is_mock"]) and detail["status"] == "ready"
            for detail in providers.values()
        ),
        "blocking": [
            {
                "kind": detail["kind"],
                "selected": detail["selected"],
                "status": detail["status"],
                "missing_config": detail["missing_config"],
                "message": detail["message"],
            }
            for detail in blocking
        ],
    }
