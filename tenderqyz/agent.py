"""Диалоговый агент TenderQyz на Claude (Messages API + инструменты)."""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import anthropic

from .config import settings
from .db import DB
from .tools import TOOLS, IntroSender, ToolBox

log = logging.getLogger(__name__)
SYSTEM_PROMPT = (Path(__file__).resolve().parent / "system_prompt.md").read_text(encoding="utf-8")
MAX_TOOL_ROUNDS = 8
MAX_HISTORY = 60  # после этого начинаем диалог заново (профиль и прогресс хранятся отдельно)

FALLBACK_TEXT = {
    "ru": "Извините, сейчас не получилось ответить. Попробуйте переформулировать вопрос.",
    "kk": "Кешіріңіз, қазір жауап бере алмадым. Сұрақты басқаша қойып көріңізші.",
}


class Agent:
    def __init__(self, db: DB, client: anthropic.AsyncAnthropic | None = None,
                 send_intro: IntroSender | None = None) -> None:
        self.db = db
        self.client = client or anthropic.AsyncAnthropic()
        self.send_intro = send_intro

    def _system(self) -> list[dict[str, Any]]:
        today = datetime.now(ZoneInfo(settings.timezone)).strftime("%Y-%m-%d %H:%M")
        return [
            {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": f"Сейчас {today} по времени Алматы/Астаны."},
        ]

    async def _create(self, messages: list[dict[str, Any]]) -> Any:
        return await self.client.beta.messages.create(
            model=settings.model,
            max_tokens=16000,
            system=self._system(),
            tools=TOOLS,
            messages=messages,
            output_config={"effort": settings.effort},
            # Если модель откажется отвечать, API сам повторит запрос на запасной модели.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

    async def reply(self, user_id: int, text: str) -> str:
        history = self.db.get_history(user_id)
        if len(history) > MAX_HISTORY:
            history = []
        messages = history + [{"role": "user", "content": text}]
        toolbox = ToolBox(self.db, user_id, self.send_intro)
        lang = self.db.get_profile(user_id).get("language", "ru")

        response = None
        for _ in range(MAX_TOOL_ROUNDS):
            response = await self._create(messages)
            messages.append({"role": "assistant",
                             "content": [b.model_dump(mode="json", exclude_none=True, by_alias=True) for b in response.content]})
            if response.stop_reason == "refusal":
                log.warning("refusal: %s", getattr(response, "stop_details", None))
                messages = history  # не сохраняем отклонённый ход
                return FALLBACK_TEXT.get(lang, FALLBACK_TEXT["ru"])
            if response.stop_reason != "tool_use":
                break
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                try:
                    out = await toolbox.run(block.name, dict(block.input or {}))
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
                except Exception as e:  # noqa: BLE001 — ошибку инструмента отдаём модели
                    log.exception("tool %s failed", block.name)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": f"Ошибка: {e}", "is_error": True})
            messages.append({"role": "user", "content": results})

        self.db.save_history(user_id, messages)
        texts = [b.text for b in (response.content if response else []) if b.type == "text"]
        return "\n\n".join(t for t in texts if t.strip()) or FALLBACK_TEXT.get(lang, FALLBACK_TEXT["ru"])
