# -*- coding: utf-8 -*-
"""Tests for local provider configuration templates and self-check script."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CHECK_PROVIDERS = ROOT / "scripts" / "Check-Providers.ps1"
ENV_EXAMPLE = ROOT / ".env.example"
GITIGNORE = ROOT.parent / ".gitignore"


class ProviderConfigFilesTests(unittest.TestCase):
    def run_check_providers(self, env_file: Path) -> subprocess.CompletedProcess[str]:
        self.assertTrue(CHECK_PROVIDERS.exists(), "Check-Providers.ps1 should exist")
        return subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(CHECK_PROVIDERS),
                "-EnvFile",
                str(env_file),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
            check=False,
        )

    def test_env_example_documents_provider_keys_without_secret_values(self) -> None:
        self.assertTrue(ENV_EXAMPLE.exists(), ".env.example should exist")
        content = ENV_EXAMPLE.read_text(encoding="utf-8")

        required_keys = [
            "AI_COMPANION_LLM_PROVIDER",
            "AI_COMPANION_ASR_PROVIDER",
            "AI_COMPANION_TTS_PROVIDER",
            "AI_COMPANION_DEVICE_ADAPTER",
            "AI_COMPANION_DEVICE_HTTP_BASE_URL",
            "AI_COMPANION_DEVICE_HTTP_COMMAND_PATH",
            "AI_COMPANION_DEVICE_HTTP_TOKEN",
            "AI_COMPANION_DEVICE_HTTP_TIMEOUT",
            "AI_COMPANION_DOUBAO_API_BASE",
            "AI_COMPANION_DOUBAO_API_KEY",
            "AI_COMPANION_DOUBAO_MODEL",
            "AI_COMPANION_DOUBAO_TIMEOUT",
        ]
        for key in required_keys:
            self.assertIn(f"{key}=", content)

        lowered = content.lower()
        self.assertNotIn("secret-value", lowered)
        self.assertNotIn("sk-", lowered)

    def test_env_files_are_ignored_by_git(self) -> None:
        content = GITIGNORE.read_text(encoding="utf-8")

        self.assertIn(".env", content)
        self.assertIn(".env.*", content)
        self.assertIn("!software-prototype/.env.example", content)

    def test_check_providers_passes_with_default_mock_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_env_file = Path(temp_dir) / ".env"
            completed = self.run_check_providers(missing_env_file)

        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn('"schema_version": "providers.status.v1"', completed.stdout)
        self.assertIn('"selected": "mock"', completed.stdout)
        self.assertIn('"status": "ready"', completed.stdout)

    def test_check_providers_reports_missing_real_config_without_leaking_secret(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "AI_COMPANION_LLM_PROVIDER=doubao",
                        "AI_COMPANION_DOUBAO_API_KEY=secret-value",
                    ]
                ),
                encoding="utf-8",
            )
            completed = self.run_check_providers(env_file)

        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn('"schema_version": "providers.status.v1"', completed.stdout)
        self.assertIn('"selected": "doubao"', completed.stdout)
        self.assertIn('"status": "not_ready"', completed.stdout)
        self.assertIn("AI_COMPANION_DOUBAO_API_BASE", completed.stdout)
        self.assertIn("AI_COMPANION_DOUBAO_MODEL", completed.stdout)
        self.assertNotIn("secret-value", completed.stdout)

    def test_check_providers_accepts_utf8_bom_on_first_key(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "AI_COMPANION_LLM_PROVIDER=doubao",
                        "AI_COMPANION_DOUBAO_API_BASE=https://example.invalid/v1",
                        "AI_COMPANION_DOUBAO_API_KEY=secret-value",
                        "AI_COMPANION_DOUBAO_MODEL=probe-model",
                    ]
                ),
                encoding="utf-8-sig",
            )
            completed = self.run_check_providers(env_file)

        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn('"selected": "doubao"', completed.stdout)
        self.assertIn('"status": "ready"', completed.stdout)
        self.assertNotIn("secret-value", completed.stdout)


if __name__ == "__main__":
    unittest.main()
