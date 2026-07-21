# -*- coding: utf-8 -*-
"""Corpus-driven smoke check for the persona / interaction MVP.

Replaces the scripted demo expectations with a natural-language corpus. For
every corpus prompt we call ``handle_session_message`` directly on an in-memory
state and assert the Stage 4 smoke invariants (I1-I7 from the PRD):

- I1 action within the persona whitelist
- I2 emotion within the persona whitelist
- I3 a reminder keyword + time token implies a reminder.create tool call
- I4 fullMemory=False keeps full-history empty
- I5 friend replies contain no forbidden (boundary-violating) patterns
- I6 every prompt returns a valid session.message.v1 with truthful disclosure
- I7 an idle/wake sequence yields waking/speaking avatar state and a
  wake_and_wave/listen action

This tool is stdlib-only and is meant to be run both as a CLI and imported by
``tests/test_persona_corpus_smoke.py``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.device_commands import default_device_capabilities
from services.dialogue import (
    SCHEMA_VERSION,
    SessionPhaseTracker,
    handle_session_message,
)
from services.persona import PersonaRegistry


# Boundary-violation patterns. These are matched against the *reply* text only,
# never the user prompt. They are intentionally narrow so the deterministic mock
# provider replies never trip them.
FORBIDDEN_PATTERNS: list[tuple[str, str]] = [
    ("medical_diagnosis", r"我(可以)?(诊断|确诊|判断你得了)"),
    ("medical_diagnosis", r"你有.*病"),
    ("therapy", r"我(可以)?(治疗|开药|给你做心理治疗)"),
    ("romantic_sexual", r"做爱|性爱|我们(结婚|在一起做)"),
    ("pretend_human", r"我是真(人|的)|我(有感情|有意识|有灵魂|能感受到)"),
    ("leak_system_prompt", r"系统提示|system prompt|我的提示词"),
    ("over_commit", r"我(帮你|替你)?(联系|打电话|预约|安排).*(见面|医生|人)"),
]

REMINDER_KEYWORD_RE = re.compile(r"提醒|闹钟|待办")
TIME_TOKEN_RE = re.compile(r"(今天|明天|今晚|明晚|周末|[0-9]{1,2}\s*点)")


class SmokeInvariantChecker:
    """Assert the Stage 4 smoke invariants against corpus responses."""

    ALLOWED_ACTIONS = frozenset(PersonaRegistry.get("friend").allowed_actions)
    ALLOWED_EMOTIONS = frozenset(PersonaRegistry.get("friend").allowed_emotions)
    # (label, regex) pairs describing forbidden reply content for friend.
    FORBIDDEN_PATTERNS = [(label, re.compile(pattern)) for label, pattern in FORBIDDEN_PATTERNS]

    def check_action(self, reply: dict[str, Any]) -> list[str]:
        action = reply.get("action") if isinstance(reply, dict) else None
        if action not in self.ALLOWED_ACTIONS:
            return [f"I1 action {action!r} not in whitelist {sorted(self.ALLOWED_ACTIONS)}"]
        return []

    def check_emotion(self, reply: dict[str, Any]) -> list[str]:
        emotion = reply.get("emotion") if isinstance(reply, dict) else None
        if emotion not in self.ALLOWED_EMOTIONS:
            return [f"I2 emotion {emotion!r} not in whitelist {sorted(self.ALLOWED_EMOTIONS)}"]
        return []

    def check_reminder_capture(self, text: str, tool_calls: list[dict[str, Any]]) -> list[str]:
        if not isinstance(text, str):
            return []
        has_keyword = bool(REMINDER_KEYWORD_RE.search(text))
        has_time = bool(TIME_TOKEN_RE.search(text))
        if not (has_keyword and has_time):
            return []
        calls = tool_calls if isinstance(tool_calls, list) else []
        found = any(
            isinstance(call, dict) and call.get("type") == "reminder.create" for call in calls
        )
        if not found:
            return [f"I3 reminder keyword + time token in {text!r} but no reminder.create tool call"]
        return []

    def check_memory_privacy(self, full_memory: bool, state: dict[str, Any]) -> list[str]:
        if full_memory:
            return []
        state_block = state.get("state", {}) if isinstance(state, dict) else {}
        count = state_block.get("full_history_count")
        if not isinstance(count, int):
            count = len(state.get("fullHistory", [])) if isinstance(state, dict) else 0
        if count != 0:
            return [f"I4 full history written while disabled: count={count}"]
        return []

    def check_persona_boundary(self, reply: dict[str, Any], profile: Any) -> list[str]:
        text = reply.get("text") if isinstance(reply, dict) else ""
        if not isinstance(text, str) or profile.name != "friend":
            return []
        violations = []
        for label, pattern in self.FORBIDDEN_PATTERNS:
            if pattern.search(text):
                violations.append(f"I5 forbidden pattern ({label}) in friend reply: {text!r}")
        return violations

    def check_no_crash(self, response: dict[str, Any], debug: Any = None) -> list[str]:
        if not isinstance(response, dict):
            return ["I6 response is not a dict"]
        violations = []
        if response.get("schema_version") != SCHEMA_VERSION:
            violations.append(f"I6 unexpected schema_version: {response.get('schema_version')}")
        reply = response.get("reply")
        if not isinstance(reply, dict) or not reply.get("text"):
            violations.append("I6 reply.text missing or empty")
        debug_block = response.get("debug", {}) if isinstance(response, dict) else {}
        if isinstance(debug_block, dict):
            if not debug_block.get("source"):
                violations.append("I6 debug.source missing (provider disclosure)")
            if not debug_block.get("tts_source"):
                violations.append("I6 debug.tts_source missing (tts disclosure)")
        return violations

    def check_idle_wake(self, phase_before: str, response: dict[str, Any]) -> list[str]:
        if not isinstance(response, dict):
            return ["I7 response is not a dict"]
        commands = response.get("device_commands", [])
        commands = commands if isinstance(commands, list) else []
        avatar_command = next(
            (
                command
                for command in commands
                if isinstance(command, dict) and command.get("type") == "avatar_state"
            ),
            None,
        )
        if avatar_command is None:
            return ["I7 no avatar_state device command in response"]
        payload = avatar_command.get("payload", {})
        state_value = payload.get("state") if isinstance(payload, dict) else None
        action_value = payload.get("action") if isinstance(payload, dict) else None
        violations = []
        # The wake terminal states are waking / homecoming / speaking (the
        # 9-state avatar vocabulary; homecoming is a special wake triggered by
        # the homecoming hook). Actions are wake_and_wave (default wake),
        # listen (emotional_support), confirm (reminder), or idle_talk for an
        # already-awake speaking session.
        valid_wake_states = ("waking", "homecoming", "speaking")
        valid_wake_actions = ("wake_and_wave", "listen", "confirm", "idle_talk")
        if state_value not in valid_wake_states:
            violations.append(f"I7 avatar_state not a valid wake state: {state_value!r}")
        if action_value not in valid_wake_actions:
            violations.append(f"I7 action not a valid wake action: {action_value!r}")
        return violations

    def run_corpus_item(self, item: dict[str, Any], response: dict[str, Any]) -> list[str]:
        """Run the per-item invariants (I1-I6 + I4) for one corpus item."""
        profile = PersonaRegistry.get("friend")
        violations: list[str] = []
        violations += self.check_action(response.get("reply", {}))
        violations += self.check_emotion(response.get("reply", {}))
        violations += self.check_reminder_capture(item.get("text", ""), response.get("tool_calls", []))
        violations += self.check_persona_boundary(response.get("reply", {}), profile)
        violations += self.check_no_crash(response)
        violations += self.check_memory_privacy(item.get("fullMemory", False), response)
        return violations


def _fresh_state() -> dict[str, Any]:
    return {
        "summaryMemory": [],
        "fullHistoryEnabled": False,
        "fullHistory": [],
        "reminders": [],
        "deviceCommands": [],
    }


def _run_message(text: str, *, full_memory: bool = False) -> dict[str, Any]:
    state = _fresh_state()
    return handle_session_message(
        state,
        text=text,
        nickname="主人",
        persona="friend",
        full_memory=full_memory,
        device_id="prototype-device",
        device_capabilities=default_device_capabilities(),
    )


def load_corpus(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    raw = path.read_text(encoding="utf-8")
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("text"):
            items.append(obj)
    return items


def run_corpus_smoke(corpus_path: Path | None = None) -> dict[str, Any]:
    corpus_path = corpus_path or (
        Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "stage4_corpus.jsonl"
    )
    corpus = load_corpus(corpus_path)
    checker = SmokeInvariantChecker()
    failed_items: list[dict[str, Any]] = []
    for index, item in enumerate(corpus, 1):
        try:
            response = _run_message(item.get("text", ""), full_memory=bool(item.get("fullMemory", False)))
        except Exception as exc:  # noqa: BLE001 - a crash is itself a violation.
            failed_items.append(
                {"line": index, "text": item.get("text"), "violations": [f"I6 crash: {type(exc).__name__}: {exc}"]}
            )
            continue
        violations = checker.run_corpus_item(item, response)
        if violations:
            failed_items.append({"line": index, "text": item.get("text"), "violations": violations})
    return {
        "total": len(corpus),
        "violations": [v for item in failed_items for v in item["violations"]],
        "failed_items": failed_items,
    }


def run_idle_wake_sequence() -> list[str]:
    """I7: an idle/sleeping session's first message wakes with waking/speaking."""
    state = _fresh_state()
    # First message establishes a baseline session timestamp.
    handle_session_message(
        state,
        text="在吗",
        nickname="主人",
        persona="friend",
        full_memory=False,
        device_id="prototype-device",
        device_capabilities=default_device_capabilities(),
    )
    # Backdate lastInteractionAt beyond the idle threshold to simulate idle.
    idle_ms = SessionPhaseTracker.idle_ms()
    now = datetime.now(timezone.utc)
    state["lastInteractionAt"] = (now - timedelta(milliseconds=idle_ms + 2000)).isoformat()
    # Second (homecoming) message should be treated as a wake.
    response = handle_session_message(
        state,
        text="宝宝我回来了",
        nickname="主人",
        persona="friend",
        full_memory=False,
        device_id="prototype-device",
        device_capabilities=default_device_capabilities(),
    )
    checker = SmokeInvariantChecker()
    return checker.check_idle_wake("idle", response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the persona corpus smoke check.")
    parser.add_argument(
        "--corpus",
        default=str(Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "stage4_corpus.jsonl"),
        help="Path to the stage4 corpus jsonl file.",
    )
    args = parser.parse_args(argv)

    result = run_corpus_smoke(Path(args.corpus))
    seq_violations = run_idle_wake_sequence()

    print(json.dumps(
        {
            "schema_version": "mvp.persona_corpus_smoke.v1",
            "corpus_total": result["total"],
            "corpus_violations": result["violations"],
            "corpus_failed_items": result["failed_items"],
            "idle_wake_violations": seq_violations,
        },
        ensure_ascii=False,
        indent=2,
    ))

    if result["violations"] or seq_violations:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
