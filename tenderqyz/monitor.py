"""Ежедневный сбор лотов и подборки для пользовательниц."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from . import matching
from .config import settings
from .db import DB
from .sources import demo, goszakup, samruk
from .tools import sk_reminder_due

log = logging.getLogger(__name__)


async def collect(db: DB) -> dict[str, Any]:
    """Забрать свежие лоты со всех площадок. Ошибка одной площадки не останавливает другие."""
    report: dict[str, Any] = {}
    jobs = {
        "goszakup": lambda: goszakup.fetch(settings.goszakup_token, settings.goszakup_api, settings.goszakup_web),
        "samruk": lambda: samruk.fetch(settings.samruk_api, settings.samruk_web),
    }
    for name, job in jobs.items():
        try:
            lots = await job()
            report[name] = {"fetched": len(lots), "new": db.upsert_lots(lots)}
        except Exception as e:  # noqa: BLE001
            log.exception("сбор %s не удался", name)
            report[name] = {"error": str(e)}
    if settings.demo_mode:
        lots = demo.load()
        report["demo"] = {"fetched": len(lots), "new": db.upsert_lots(lots)}
    return report


def fmt_money(v: float | None) -> str:
    return "—" if v is None else f"{v:,.0f} ₸".replace(",", " ")


def lot_card(lot: dict[str, Any]) -> str:
    platform = {"goszakup": "zakup.gov.kz", "samruk": "zakup.sk.kz", "demo": "учебный лот"}.get(lot["platform"], lot["platform"])
    dl = matching.days_left(lot.get("deadline"))
    lines = [
        f"📌 {lot['title']}",
        f"🌐 {platform}" + (f", № {lot['number']}" if lot.get("number") else ""),
        f"🏢 {lot.get('customer') or '—'}, {lot.get('region') or 'регион не указан'}",
        f"💰 {fmt_money(lot.get('amount'))}" + (f", {lot['method']}" if lot.get("method") else ""),
    ]
    if dl is not None:
        lines.append(f"⏰ осталось {max(dl, 0):.0f} дн.")
    if lot.get("why"):
        lines.append("✅ " + "; ".join(lot["why"]))
    if lot.get("url"):
        lines.append(f"🔗 {lot['url']}")
    return "\n".join(lines)


def digest_for(db: DB, user_id: int, profile: dict[str, Any], now: datetime | None = None) -> str | None:
    """Утренняя подборка: до 5 новых лотов + напоминание для zakup.sk.kz, если пора."""
    now = now or datetime.now(timezone.utc)
    parts: list[str] = []
    kk = profile.get("language") == "kk"
    if sk_reminder_due(profile, now):
        parts.append(
            "🔔 Еске салу: zakup.sk.kz профиліңізде талонды / мемлекеттік тіркеу туралы куәлікті жаңартыңыз."
            if kk else
            "🔔 Напоминание: обновите на zakup.sk.kz талон о регистрации ИП или свидетельство (справку) "
            "о госрегистрации ТОО. Устаревший документ — частая причина отклонения заявки. "
            "Когда обновите, напишите мне «обновила талон»."
        )
        db.save_profile(user_id, {"sk_reminded_at": now.isoformat(timespec="seconds")})
    lots = matching.match(db.open_lots(now.isoformat()), profile, top=5,
                          exclude=db.sent_lot_ids(user_id), now=now)
    if lots:
        head = "Бүгінгі сізге лайық лоттар:" if kk else "Подходящие лоты на сегодня:"
        parts.append(head + "\n\n" + "\n\n".join(lot_card(l) for l in lots))
        parts.append("Қай лотты талдайық?" if kk else "Какой лот разберём? Напишите номер или название.")
        db.mark_sent(user_id, [l["lot_id"] for l in lots])
    return "\n\n".join(parts) if parts else None
