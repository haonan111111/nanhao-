# -*- coding: utf-8 -*-
"""Tests for memory export and retention expiry."""

from __future__ import annotations

import json
import os
import unittest
from datetime import datetime, timedelta, timezone

from services.memory_export import MemoryExporter, default_retention_ms


def _state_with_full_history(ages_ms: list[int]) -> dict[str, object]:
    now = datetime.now(timezone.utc)
    full = []
    for age in ages_ms:
        ts = (now - timedelta(milliseconds=age)).isoformat()
        full.append(
            {
                "time": ts,
                "request_id": "msg-x",
                "user": "我喜欢在周末喝手冲咖啡",
                "ai": "好啊，周末慢一点挺好。",
                "intent": "conversation",
                "emotion": "friendly",
            }
        )
    return {"summaryMemory": ["用户偏好手冲咖啡"], "fullHistory": full}


class MemoryExportTests(unittest.TestCase):
    def test_export_contains_both_memories(self) -> None:
        state = _state_with_full_history([1000])
        data = MemoryExporter.export(state)
        self.assertEqual("memory.export.v1", data["schema_version"])
        self.assertEqual(["用户偏好手冲咖啡"], data["summaryMemory"])
        self.assertEqual(1, len(data["fullHistory"]))
        self.assertFalse(data["anonymized"])

    def test_anonymize_hashes_user_text_and_drops_nickname(self) -> None:
        entry = {
            "time": datetime.now(timezone.utc).isoformat(),
            "user": "我喜欢在周末喝手冲咖啡",
            "ai": "好啊",
            "nickname": "主人",
        }
        state = {"summaryMemory": ["我喜欢在周末喝手冲咖啡"], "fullHistory": [entry]}
        data = MemoryExporter.export(state, anonymize=True)
        self.assertTrue(data["anonymized"])
        # Original user text must not appear; a stable anon token must.
        blob = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("我喜欢在周末喝手冲咖啡", blob)
        self.assertIn("anon:", blob)
        # Nickname dropped from the exported entry.
        self.assertNotIn("nickname", data["fullHistory"][0])

    def test_anonymize_is_stable_for_same_text(self) -> None:
        state_a = {"summaryMemory": ["相同句子"], "fullHistory": []}
        state_b = {"summaryMemory": ["相同句子"], "fullHistory": []}
        a = MemoryExporter.export(state_a, anonymize=True)["summaryMemory"][0]
        b = MemoryExporter.export(state_b, anonymize=True)["summaryMemory"][0]
        self.assertEqual(a, b)

    def test_purge_expired_removes_only_old_entries(self) -> None:
        # retention window of 5000 ms; one entry 1000 ms old (kept), one 10000
        # ms old (purged).
        os.environ["AI_COMPANION_FULL_HISTORY_RETENTION_MS"] = "5000"
        try:
            state = _state_with_full_history([1000, 10000])
            removed = MemoryExporter.purge_expired(state)
            self.assertEqual(1, removed)
            self.assertEqual(1, len(state["fullHistory"]))
        finally:
            os.environ.pop("AI_COMPANION_FULL_HISTORY_RETENTION_MS", None)

    def test_purge_expired_default_window_keeps_recent(self) -> None:
        # With the default 30-day window, an entry a few seconds old is kept.
        state = _state_with_full_history([1000])
        removed = MemoryExporter.purge_expired(state)
        self.assertEqual(0, removed)
        self.assertEqual(1, len(state["fullHistory"]))

    def test_default_retention_ms_is_positive(self) -> None:
        self.assertGreater(default_retention_ms(), 0)


if __name__ == "__main__":
    unittest.main()
