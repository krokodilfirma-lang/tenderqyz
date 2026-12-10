"""Инструменты агента: описание для Claude и их выполнение."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from . import margin, matching
from .db import DB

PROFILE_PROPS: dict[str, Any] = {
    "name": {"type": "string", "description": "Как обращаться"},
    "language": {"type": "string", "enum": ["kk", "ru"]},
    "business_form": {"type": "string", "enum": ["ИП", "ТОО"]},
    "has_eds": {"type": "boolean", "description": "Есть ли ЭЦП"},
    "registered_goszakup": {"type": "boolean", "description": "Зарегистрирована на zakup.gov.kz"},
    "registered_samruk": {"type": "boolean", "description": "Зарегистрирована на zakup.sk.kz"},
    "sk_doc_updated_at": {"type": "string", "description": "Дата (ГГГГ-ММ-ДД), когда обновлён талон/свидетельство на zakup.sk.kz"},
    "oked": {"type": "array", "items": {"type": "string"}, "description": "Коды ОКЭД"},
    "ktru": {"type": "array", "items": {"type": "string"}, "description": "Коды КТРУ (первые 4–6 цифр)"},
    "keywords": {"type": "array", "items": {"type": "string"}, "description": "Товары и услуги своими словами"},
    "regions": {"type": "array", "items": {"type": "string"}},
    "ships_other_regions": {"type": "boolean"},
    "amount_min": {"type": "number"},
    "amount_max": {"type": "number"},
    "experience": {"type": "string", "enum": ["none", "tried", "has_contracts"]},
    "tax_regime": {"type": "string", "enum": ["simplified", "general", "general_vat"]},
    "typical_markup_pct": {"type": "number", "description": "Типичная наценка, %"},
    "licenses": {"type": "array", "items": {"type": "string"}},
    "city": {"type": "string"},
    "share_profile": {"type": "boolean", "description": "Согласие показывать профиль другим участницам"},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "save_profile",
        "description": "Сохранить или обновить поля профиля пользовательницы. Передавай только изменившиеся поля.",
        "input_schema": {"type": "object", "properties": PROFILE_PROPS, "additionalProperties": False},
    },
    {
        "name": "get_profile",
        "description": "Получить профиль пользовательницы и пройденные шаги обучения.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "search_lots",
        "description": "Найти открытые лоты из базы мониторинга zakup.gov.kz и zakup.sk.kz. "
                       "Без фильтров подбирает по профилю. Возвращает до `limit` лотов с оценкой соответствия.",
        "input_schema": {
            "type": "object",
            "properties": {
                "keywords": {"type": "array", "items": {"type": "string"}},
                "ktru": {"type": "array", "items": {"type": "string"}},
                "regions": {"type": "array", "items": {"type": "string"}},
                "amount_min": {"type": "number"},
                "amount_max": {"type": "number"},
                "platform": {"type": "string", "enum": ["goszakup", "samruk", "any"]},
                "only_new": {"type": "boolean", "description": "Только лоты, которые ещё не показывали"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_lot",
        "description": "Подробности лота по lot_id.",
        "input_schema": {"type": "object", "properties": {"lot_id": {"type": "string"}},
                         "required": ["lot_id"], "additionalProperties": False},
    },
    {
        "name": "estimate_margin",
        "description": "Рассчитать маржу, налоги и риски (включая риск демпинга) по лоту.",
        "input_schema": {
            "type": "object",
            "properties": {
                "lot_id": {"type": "string"},
                "offer_price": {"type": "number", "description": "Цена предложения, ₸. По умолчанию сумма лота"},
                "cost": {"type": "number", "description": "Себестоимость, ₸. Не угадывай: спроси или оставь пустым"},
                "delivery": {"type": "number"},
                "guarantee_pct": {"type": "number", "description": "Обеспечение, доля (0.01 = 1%)"},
                "other": {"type": "number"},
                "tax_regime": {"type": "string", "enum": ["simplified", "general", "general_vat"]},
                "qualifications_missing": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["lot_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "find_partners",
        "description": "Найти участниц (давших согласие), которые могут быть поставщиками или партнёрами.",
        "input_schema": {
            "type": "object",
            "properties": {
                "keywords": {"type": "array", "items": {"type": "string"}},
                "ktru": {"type": "array", "items": {"type": "string"}},
                "region": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "request_intro",
        "description": "Отправить участнице приглашение к знакомству. Контакты передаются только после её согласия.",
        "input_schema": {
            "type": "object",
            "properties": {"partner_id": {"type": "integer"}, "message": {"type": "string"}},
            "required": ["partner_id", "message"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_progress",
        "description": "Отметить пройденный шаг обучения (1–10).",
        "input_schema": {"type": "object", "properties": {"step": {"type": "integer", "minimum": 1, "maximum": 10}},
                         "required": ["step"], "additionalProperties": False},
    },
]

IntroSender = Callable[[int, int, int, str], Awaitable[None]]  # intro_id, from, to, message


def _public(profile: dict[str, Any]) -> dict[str, Any]:
    return {k: profile.get(k) for k in ("name", "city", "regions", "keywords", "ktru", "business_form")}


class ToolBox:
    def __init__(self, db: DB, user_id: int, send_intro: IntroSender | None = None) -> None:
        self.db, self.user_id, self.send_intro = db, user_id, send_intro

    async def run(self, name: str, args: dict[str, Any]) -> str:
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            raise ValueError(f"неизвестный инструмент {name}")
        result = await fn(**args)
        return json.dumps(result, ensure_ascii=False, default=str)

    async def t_save_profile(self, **fields: Any) -> dict[str, Any]:
        allowed = {k: v for k, v in fields.items() if k in PROFILE_PROPS}
        return {"ok": True, "profile": self.db.save_profile(self.user_id, allowed)}

    async def t_get_profile(self) -> dict[str, Any]:
        return {"profile": self.db.get_profile(self.user_id), "steps_done": self.db.progress(self.user_id)}

    async def t_search_lots(self, keywords: list[str] | None = None, ktru: list[str] | None = None,
                            regions: list[str] | None = None, amount_min: float | None = None,
                            amount_max: float | None = None, platform: str = "any",
                            only_new: bool = False, limit: int = 5) -> dict[str, Any]:
        profile = dict(self.db.get_profile(self.user_id))
        for k, v in (("keywords", keywords), ("ktru", ktru), ("regions", regions),
                     ("amount_min", amount_min), ("amount_max", amount_max)):
            if v:
                profile[k] = v
        if ktru and not keywords:
            profile["keywords"] = []
        lots = self.db.open_lots()
        if platform and platform != "any":
            lots = [l for l in lots if l["platform"] == platform]
        exclude = self.db.sent_lot_ids(self.user_id) if only_new else set()
        found = matching.match(lots, profile, top=limit, exclude=exclude)
        for lot in found:
            dl = matching.days_left(lot.get("deadline"))
            lot["days_left"] = None if dl is None else round(dl, 1)
        self.db.mark_sent(self.user_id, [l["lot_id"] for l in found])
        return {"count": len(found), "total_open_lots": len(lots), "lots": found}

    async def t_get_lot(self, lot_id: str) -> dict[str, Any]:
        lot = self.db.get_lot(lot_id)
        return {"lot": lot} if lot else {"error": "лот не найден"}

    async def t_estimate_margin(self, lot_id: str, tax_regime: str | None = None, **kw: Any) -> dict[str, Any]:
        lot = self.db.get_lot(lot_id)
        if not lot:
            return {"error": "лот не найден"}
        regime = tax_regime or self.db.get_profile(self.user_id).get("tax_regime") or "simplified"
        res = margin.estimate(lot, tax_regime=regime, **kw)
        return {"lot_id": lot_id, "lot_amount": lot.get("amount"), **res.as_dict()}

    async def t_find_partners(self, keywords: list[str] | None = None, ktru: list[str] | None = None,
                              region: str | None = None) -> dict[str, Any]:
        query = {"keywords": keywords or [], "ktru": ktru or []}
        out = []
        for uid, prof in self.db.all_users():
            if uid == self.user_id or not prof.get("share_profile"):
                continue
            pseudo_lot = {"lot_id": str(uid), "title": " ".join(prof.get("keywords") or []),
                          "ktru": (prof.get("ktru") or [""])[0], "region": region or "", "deadline": None}
            s, _ = matching.score(pseudo_lot, {**query, "regions": []})
            if s > 0:
                out.append({"partner_id": uid, **_public(prof)})
        return {"count": len(out), "partners": out[:10]}

    async def t_request_intro(self, partner_id: int, message: str) -> dict[str, Any]:
        prof = self.db.get_profile(partner_id)
        if not prof.get("share_profile"):
            return {"error": "участница не давала согласия на знакомства"}
        intro_id = self.db.create_intro(self.user_id, partner_id, message)
        if self.send_intro:
            await self.send_intro(intro_id, self.user_id, partner_id, message)
        return {"ok": True, "intro_id": intro_id, "status": "приглашение отправлено, ждём согласия"}

    async def t_save_progress(self, step: int) -> dict[str, Any]:
        return {"steps_done": self.db.save_progress(self.user_id, step)}


def sk_reminder_due(profile: dict[str, Any], now: datetime | None = None) -> bool:
    """Пора ли напомнить обновить талон/свидетельство на zakup.sk.kz (раз в 30 дней)."""
    if not profile.get("registered_samruk"):
        return False
    now = now or datetime.now(timezone.utc)
    dates = []
    for key in ("sk_doc_updated_at", "sk_reminded_at"):
        try:
            dt = datetime.fromisoformat(str(profile.get(key)))
        except ValueError:
            continue
        dates.append(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
    return not dates or (now - max(dates)).days >= 30
