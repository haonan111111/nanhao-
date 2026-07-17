# -*- coding: utf-8 -*-
"""Rule-based mock provider used before a real LLM is connected."""

from __future__ import annotations

import re
from typing import Any

from ..persona import PersonaRegistry
from .base import normalize_reply


class MockLLMProvider:
    name = "mock"

    def generate(
        self,
        *,
        text: str,
        nickname: str,
        persona: str,
        summary_memory: list[str],
    ) -> dict[str, Any]:
        profile = PersonaRegistry.get(persona)
        if re.search(r"回来|回家|宝宝", text):
            if persona == "intimate":
                reply = f"{nickname}，怎么才回来呀。我刚刚还在等你。"
            else:
                homecoming = profile.wake_greeting_homecoming or (
                    f"{nickname}，你回来啦。今天辛苦了，要不要先坐一会儿？"
                )
                reply = homecoming
            return normalize_reply(
                {
                    "intent": "homecoming",
                    "emotion": "surprised",
                    "action": "wake_and_wave",
                    "text": reply,
                    "tts_text": reply,
                    "display_text": reply,
                }
            )

        if re.search(r"累|烦|难受|压力|复盘", text):
            text_reply = "我先听你说。你可以从今天最消耗你的那一件事开始，我会帮你整理重点。"
            return normalize_reply(
                {
                    "intent": "emotional_support",
                    "emotion": "calm",
                    "action": "listen",
                    "text": text_reply,
                    "tts_text": text_reply,
                    "display_text": "我先听你说。你可以从最消耗你的事开始。",
                }
            )

        if re.search(r"提醒|闹钟|待办|明天|今晚|明晚", text):
            text_reply = "我先帮你记下了。接入真实服务后，这里会同步到设备提醒和手机 App。"
            return normalize_reply(
                {
                    "intent": "reminder",
                    "emotion": "focused",
                    "action": "confirm",
                    "text": text_reply,
                    "tts_text": text_reply,
                    "display_text": "已记录提醒。",
                }
            )

        if "天气" in text:
            text_reply = "天气能力需要后端接入天气 API。当前测试版先保留入口，不返回真实天气。"
            return normalize_reply(
                {
                    "intent": "weather",
                    "emotion": "neutral",
                    "action": "explain",
                    "text": text_reply,
                    "tts_text": text_reply,
                    "display_text": "天气接口待接入。",
                }
            )

        text_reply = "我在。你可以继续说，我会把重要内容整理成摘要记忆。"
        return normalize_reply(
            {
                "intent": "conversation",
                "emotion": "friendly",
                "action": "idle_talk",
                "text": text_reply,
                "tts_text": text_reply,
                "display_text": "我在，继续说。",
            }
        )
