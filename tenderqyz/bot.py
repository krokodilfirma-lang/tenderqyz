"""Telegram-бот TenderQyz. Запуск: python -m tenderqyz.bot"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .agent import Agent
from .config import settings
from .db import DB
from .monitor import collect, digest_for

log = logging.getLogger("tenderqyz")
GREETING = (
    "Сәлеметсіз бе! Здравствуйте! Я TenderQyz — помогу вам выйти на госзакупки: научу шаг за шагом, "
    "буду каждый день находить подходящие лоты, посчитаю маржу и помогу найти партнёров.\n\n"
    "На каком языке удобнее общаться: қазақша или по-русски?"
)
TG_LIMIT = 4000


def build(db: DB, bot: Bot) -> Dispatcher:
    dp = Dispatcher()

    async def send_intro(intro_id: int, from_user: int, to_user: int, message: str) -> None:
        name = db.get_profile(from_user).get("name") or "Участница TenderQyz"
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Да, познакомиться", callback_data=f"intro:{intro_id}:yes"),
            InlineKeyboardButton(text="Нет, спасибо", callback_data=f"intro:{intro_id}:no"),
        ]])
        await bot.send_message(to_user, f"🤝 {name} хочет познакомиться:\n\n{message}", reply_markup=kb)

    agent = Agent(db, send_intro=send_intro)

    @dp.message(CommandStart())
    async def start(m: Message) -> None:
        db.save_profile(m.from_user.id, {"tg_username": m.from_user.username})
        await m.answer(GREETING)

    @dp.message(Command("reset"))
    async def reset(m: Message) -> None:
        db.reset_history(m.from_user.id)
        await m.answer("Начнём разговор заново. Ваш профиль сохранён.")

    @dp.message(Command("lots"))
    async def lots(m: Message) -> None:
        text = digest_for(db, m.from_user.id, db.get_profile(m.from_user.id))
        await m.answer(text or "Новых подходящих лотов пока нет. Расскажите подробнее о вашей деятельности, и я расширю поиск.")

    @dp.callback_query(F.data.startswith("intro:"))
    async def intro_answer(c: CallbackQuery) -> None:
        _, intro_id, answer = c.data.split(":")
        intro = db.get_intro(int(intro_id))
        if not intro or intro["to_user"] != c.from_user.id or intro["status"] != "pending":
            await c.answer("Приглашение уже неактуально")
            return
        if answer == "yes":
            db.set_intro_status(intro["id"], "accepted")
            a, b = db.get_profile(intro["from_user"]), db.get_profile(intro["to_user"])
            await bot.send_message(intro["from_user"], f"🤝 {b.get('name', 'Участница')} согласилась! Контакт: @{b.get('tg_username') or '—'}")
            await c.message.answer(f"Отлично! Контакт: {a.get('name', 'участница')} @{a.get('tg_username') or '—'}")
        else:
            db.set_intro_status(intro["id"], "declined")
            await bot.send_message(intro["from_user"], "Участница пока не готова к знакомству. Поищем другого партнёра?")
            await c.message.answer("Хорошо, я передам.")
        await c.answer()

    @dp.message(F.text)
    async def chat(m: Message) -> None:
        await bot.send_chat_action(m.chat.id, ChatAction.TYPING)
        db.save_profile(m.from_user.id, {"tg_username": m.from_user.username})
        try:
            text = await agent.reply(m.from_user.id, m.text)
        except Exception:  # noqa: BLE001
            log.exception("agent failed")
            text = "Извините, произошла ошибка. Попробуйте ещё раз через минуту."
        for i in range(0, len(text), TG_LIMIT):
            await m.answer(text[i:i + TG_LIMIT])

    return dp


async def daily_loop(db: DB, bot: Bot) -> None:
    tz = ZoneInfo(settings.timezone)
    while True:
        now = datetime.now(tz)
        nxt = now.replace(hour=settings.digest_hour, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        await asyncio.sleep((nxt - now).total_seconds())
        log.info("сбор лотов: %s", await collect(db))
        for user_id, profile in db.all_users():
            text = digest_for(db, user_id, profile)
            if text:
                try:
                    await bot.send_message(user_id, text)
                except Exception:  # noqa: BLE001
                    log.exception("не удалось отправить подборку %s", user_id)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not settings.telegram_token:
        raise SystemExit("Задайте TELEGRAM_BOT_TOKEN")
    db = DB(settings.db_path)
    bot = Bot(settings.telegram_token)
    log.info("первичный сбор лотов: %s", await collect(db))
    dp = build(db, bot)
    asyncio.create_task(daily_loop(db, bot))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
