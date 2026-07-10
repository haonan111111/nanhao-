# -*- coding: utf-8 -*-
"""LLM provider connectivity probe.

The probe is intentionally opt-in for network calls. It can verify mock/local
provider wiring without contacting a vendor, and it only calls a real provider
when --allow-network is passed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.provider_status import build_provider_status  # noqa: E402
from services.providers.factory import get_llm_provider  # noqa: E402


PROVIDER_ENV_KEYS = {
    "AI_COMPANION_LLM_PROVIDER",
    "AI_COMPANION_ASR_PROVIDER",
    "AI_COMPANION_TTS_PROVIDER",
    "AI_COMPANION_DOUBAO_API_BASE",
    "AI_COMPANION_DOUBAO_API_KEY",
    "AI_COMPANION_DOUBAO_MODEL",
    "AI_COMPANION_DOUBAO_TIMEOUT",
}
SECRET_KEY_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
REPLY_FIELDS = ("intent", "emotion", "action", "text", "tts_text", "display_text")


def load_env_file(path: str | Path) -> dict[str, str]:
    env_path = Path(path)
    if not env_path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.lstrip("\ufeff").strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]
        if key.replace("_", "").isalnum() and (key[0].isalpha() or key[0] == "_"):
            values[key] = value
    return values


def effective_env(env: dict[str, str] | None) -> dict[str, str]:
    if env is None:
        return dict(os.environ)

    result = dict(os.environ)
    for key in PROVIDER_ENV_KEYS:
        result.pop(key, None)
    result.update({str(key): str(value) for key, value in env.items()})
    return result


@contextlib.contextmanager
def provider_environment(env: dict[str, str]):
    touched_keys = set(PROVIDER_ENV_KEYS) | set(env.keys())
    old_values = {key: os.environ.get(key) for key in touched_keys}
    try:
        for key in PROVIDER_ENV_KEYS:
            os.environ.pop(key, None)
        for key, value in env.items():
            os.environ[key] = value
        yield
    finally:
        for key, value in old_values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def secret_values(env: dict[str, str]) -> list[str]:
    values: list[str] = []
    for key, value in env.items():
        if not value:
            continue
        upper_key = key.upper()
        if any(marker in upper_key for marker in SECRET_KEY_MARKERS):
            values.append(value)
    return sorted(set(values), key=len, reverse=True)


def redact(text: str, env: dict[str, str]) -> str:
    redacted = text
    for secret in secret_values(env):
        redacted = redacted.replace(secret, "[redacted]")
    return redacted


def reply_summary(reply: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
    fields = [field for field in REPLY_FIELDS if field in reply]
    preview = str(reply.get("display_text") or reply.get("text") or "")[:120]
    return {
        "reply_fields": fields,
        "reply_preview": redact(preview, env),
    }


def base_result(provider: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "provider.probe.v1",
        "provider_kind": "llm",
        "provider": provider,
        "network_attempted": False,
    }


def run_probe(
    *,
    allow_network: bool,
    probe_text: str,
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    source_env = effective_env(env)
    readiness = build_provider_status(source_env)
    provider = readiness["providers"]["llm"]
    result = base_result(provider)

    if provider["status"] != "ready":
        result.update(
            {
                "status": "blocked",
                "message": "LLM provider is not ready; fix missing or unsupported configuration before probing.",
            }
        )
        return 2, result

    if not provider["is_mock"] and not allow_network:
        result.update(
            {
                "status": "network_not_allowed",
                "message": "Real LLM provider is configured, but network probing requires --allow-network.",
            }
        )
        return 3, result

    try:
        with provider_environment(source_env):
            llm = get_llm_provider()
            reply = llm.generate(
                text=probe_text,
                nickname="probe",
                persona="friend",
                summary_memory=[],
            )
    except Exception as exc:  # noqa: BLE001 - probe must report provider failures as data.
        result.update(
            {
                "status": "failed",
                "network_attempted": not provider["is_mock"],
                "error": {
                    "type": type(exc).__name__,
                    "message": redact(str(exc), source_env),
                },
            }
        )
        return 4, result

    result.update(
        {
            "status": "ready",
            "network_attempted": not provider["is_mock"],
            **reply_summary(reply, source_env),
        }
    )
    return 0, result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Probe the selected LLM provider.")
    parser.add_argument("--env-file", default="")
    parser.add_argument("--text", default="provider connectivity probe")
    parser.add_argument("--allow-network", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env = dict(os.environ)
    if args.env_file:
        env.update(load_env_file(args.env_file))

    exit_code, result = run_probe(
        allow_network=args.allow_network,
        probe_text=args.text,
        env=env,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
