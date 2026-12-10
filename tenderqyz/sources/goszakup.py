"""zakup.gov.kz — портал государственных закупок РК.

Данные берутся из официального API OWS v3 (ows.goszakup.gov.kz). Нужен токен:
его бесплатно выдают зарегистрированному на портале участнику по запросу.
Имена полей проверить после получения токена; разбор сделан с запасными именами.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from .common import first, to_float, to_iso

log = logging.getLogger(__name__)
PLATFORM = "goszakup"


def normalize(item: dict[str, Any], web: str) -> dict[str, Any] | None:
    lot_id = first(item, "id")
    if lot_id is None:
        return None
    buy_id = first(item, "trd_buy_id", "trdBuyId", "TrdBuy.id")
    number = first(item, "lot_number", "lotNumber", "number_anno", "numberAnno")
    url = f"{web}/ru/announce/index/{buy_id}" if buy_id else f"{web}/ru/search/lots"
    return {
        "lot_id": f"{PLATFORM}:{lot_id}",
        "platform": PLATFORM,
        "number": str(number) if number is not None else None,
        "title": first(item, "name_ru", "nameRu", "name_kz", default="Без названия"),
        "description": first(item, "description_ru", "descriptionRu", "description_kz"),
        "customer": first(item, "customer_name_ru", "customerNameRu", "Customer.name_ru", "customer_bin"),
        "region": first(item, "kato_name_ru", "region", "RefKato.name_ru", "delivery_place"),
        "amount": to_float(first(item, "amount", "total_sum", "totalSum")),
        "method": first(item, "trade_method_name_ru", "RefTradeMethods.name_ru", "ref_trade_methods_id"),
        "ktru": first(item, "enstru_code", "ktru_code", "RefEnstru.code"),
        "deadline": to_iso(first(item, "end_date", "endDate", "TrdBuy.end_date")),
        "url": url,
        "raw": item,
    }


async def fetch(token: str, api: str, web: str, pages: int = 5, limit: int = 200) -> list[dict[str, Any]]:
    """Свежие лоты. Без токена возвращает пустой список и пишет предупреждение."""
    if not token:
        log.warning("GOSZAKUP_TOKEN не задан: zakup.gov.kz пропущен")
        return []
    headers = {"Authorization": f"Bearer {token}"}
    url: str | None = f"{api}/lots?limit={limit}"
    out: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=30, headers=headers) as client:
        for _ in range(pages):
            if not url:
                break
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
            for item in data.get("items", []):
                lot = normalize(item, web)
                if lot:
                    out.append(lot)
            nxt = data.get("next_page")
            url = (api.rsplit("/v3", 1)[0] + nxt) if nxt and nxt.startswith("/") else nxt
    return out
