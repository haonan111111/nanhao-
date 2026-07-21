# -*- coding: utf-8 -*-
"""Provider readiness inspection without exposing secrets.

Stage 1 (sellable) additions over the MVP version:
- Real providers now disclose their ``vendor`` and ``version``.
- ``disclosure_complete`` marks whether a real provider has enough disclosure to
  be claimed as "real AI". A real provider missing vendor/version is NOT
  complete, so the overall ``can_claim_real_ai`` flag is forced ``False``
  (explicit disclosure, no silent upgrade).
- Mock providers are always treated as fully disclosed (they are honestly a
  mock), so they do not block the completeness check.

Only the Python standard library is used. No provider API keys or secrets are
ever placed in the output.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any


# Where the real provider's vendor/version disclosure lives. Only the LLM
# provider (Doubao) has a real disclosure object in this stage; ASR/TTS remain
# mock and keep vendor/version as None until real providers are wired up.
VENDOR_ENV_KEYS = {"llm": "AI_COMPANION_DOUBAO_VENDOR"}
VERSION_ENV_KEYS = {"llm": "AI_COMPANION_DOUBAO_MODEL"}
DEFAULT_DOUBAO_VENDOR = "Volcengine Doubao"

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
        "whisper": {
            "required_config": [
                "AI_COMPANION_WHISPER_API_BASE",
                "AI_COMPANION_WHISPER_API_KEY",
            ],
            "real": True,
        },
        "azure": {
            "required_config": [
                "AI_COMPANION_AZURE_SPEECH_ENDPOINT",
                "AI_COMPANION_AZURE_SPEECH_KEY",
            ],
            "real": True,
        },
    },
    "tts": {
        "mock": {"required_config": [], "real": False},
        "whisper": {
            "required_config": [
                "AI_COMPANION_WHISPER_API_BASE",
                "AI_COMPANION_WHISPER_API_KEY",
            ],
            "real": True,
        },
        "azure": {
            "required_config": [
                "AI_COMPANION_AZURE_SPEECH_ENDPOINT",
                "AI_COMPANION_AZURE_SPEECH_KEY",
            ],
            "real": True,
        },
    },
}

# Content-safety (input/output moderation) provider selection. The ``is_mock``
# disclosure for content safety is derived here and is the SINGLE source of truth
# consumed by /policy, /diagnostics, and /ai/status. No other module may invent
# its own is_mock for content safety.
CONTENT_SAFETY_PROVIDER_ENV = "AI_COMPANION_CONTENT_SAFETY_PROVIDER"
CONTENT_SAFETY_ENABLED_ENV = "AI_COMPANION_CONTENT_SAFETY_ENABLED"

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
            "vendor": None,
            "version": None,
            "required_config": [],
            "missing_config": [],
            "can_claim_real_ai": False,
            "disclosure_complete": False,
            "message": f"Unsupported {kind.upper()} provider: {selected}",
        }

    required_config = list(spec["required_config"])
    missing_config = [key for key in required_config if not env_value(env, key)]
    is_mock = selected == "mock"
    status = "ready" if not missing_config else "not_ready"
    can_claim_real_ai = bool(spec["real"]) and status == "ready"

    vendor: str | None = None
    version: str | None = None
    if not is_mock:
        # Real provider: read disclosure. Vendor defaults to the known vendor
        # when the env key is absent, but an explicitly empty value means
        # "incomplete disclosure" (per product decision).
        vendor = env_value(env, VENDOR_ENV_KEYS.get(kind, ""), DEFAULT_DOUBAO_VENDOR) or None
        version = env_value(env, VERSION_ENV_KEYS.get(kind, ""), "") or None

    if is_mock:
        message = "Mock provider is available for prototype testing only."
    elif status == "ready":
        message = "Real provider configuration is present; runtime calls may still fail and must not fallback silently."
    else:
        message = "Real provider is selected but required configuration is missing."

    disclosure_complete = is_disclosure_complete(
        {
            "is_mock": is_mock,
            "status": status,
            "vendor": vendor,
            "version": version,
        }
    )
    can_claim_real_ai = bool(spec["real"]) and status == "ready" and disclosure_complete

    return {
        "kind": kind,
        "selected": selected,
        "status": status,
        "is_mock": is_mock,
        "vendor": vendor,
        "version": version,
        "required_config": required_config,
        "missing_config": missing_config,
        "can_claim_real_ai": can_claim_real_ai,
        "disclosure_complete": disclosure_complete,
        "message": message,
    }


def is_disclosure_complete(detail: Mapping[str, Any]) -> bool:
    """Return ``True`` iff the provider's disclosure is complete enough to claim.

    - Mock providers are honestly a mock: always complete.
    - A not-ready real provider is incomplete.
    - A ready real provider must disclose both ``vendor`` and ``version``.
    """
    if detail.get("is_mock"):
        return True
    if detail.get("status") != "ready":
        return False
    return bool(detail.get("vendor")) and bool(detail.get("version"))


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

    # Content-safety (input/output moderation) disclosure. ``is_mock`` here is the
    # single, authoritative source for content-safety mock/real status; /policy,
    # /diagnostics and /ai/status all read it from this object.
    cs_provider = env_value(source_env, CONTENT_SAFETY_PROVIDER_ENV, "mock").lower() or "mock"
    cs_enabled = env_value(source_env, CONTENT_SAFETY_ENABLED_ENV, "true").lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
    content_safety = {
        "is_mock": cs_provider == "mock",
        "enabled": cs_enabled,
        "status": "disabled" if not cs_enabled else ("planned_mock" if cs_provider == "mock" else "deferred"),
        "provider": cs_provider,
        "can_claim_real_ai": False,
    }

    return {
        "schema_version": "providers.status.v1",
        "providers": providers,
        "content_safety": content_safety,
        "mock_disclosure_required": any(detail["is_mock"] for detail in providers.values()),
        "can_claim_real_ai": all(
            (not detail["is_mock"]) and detail["status"] == "ready" and detail["disclosure_complete"]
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
