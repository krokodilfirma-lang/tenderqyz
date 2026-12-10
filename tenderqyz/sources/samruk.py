"""zakup.sk.kz — закупки группы Самрук-Қазына. Открытый поиск объявлений без токена.

Адрес и поля API проверить при первом подключении (сеть до площадки нужна).
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from .common import first, to_float, to_iso

log = logging.getLogger(__name__)
PLATFORM = "samruk"


def normalize(item: dict[str, Any], web: str) -> dict[str, Any] | None:
    lot_id = first(item, "id", "advertId", "lotId")
    if lot_id is None:
        return None
    number = first(item, "number", "advertNumber", "lotNumber")
    return {
        "lot_id": f"{PLATFORM}:{lot_id}",
        "platform": PLATFORM,
        "number": str(number) if number is not None else None,
        "title": first(item, "nameRu", "name", "title", default="Без названия"),
        "description": first(item, "descriptionRu", "description"),
        "customer": first(item, "customerNameRu", "customer.nameRu", "organizerNameRu"),
        "region": first(item, "deliveryPlaceRu", "katoNameRu", "region"),
        "amount": to_float(first(item, "sumTruNoNds", "amount", "plannedSum", "totalSum")),
        "method": first(item, "tenderTypeRu", "purchaseMethodRu", "method"),
        "ktru": first(item, "truCode", "ktruCode", "enstruCode"),
        "deadline": to_iso(first(item, "acceptanceEndDate", "endDate", "applicationEndDate")),
        "url": f"{web}/#/ext(popup:item/{lot_id}/advert)",
        "raw": item,
    }


async def fetch(api: str, web: str, pages: int = 5, size: int = 100) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=30) as client:
        for page in range(pages):
            r = await client.get(api, params={"page": page, "size": size})
            r.raise_for_status()
            data = r.json()
            items = data.get("content") or data.get("items") or (data if isinstance(data, list) else [])
            if not items:
                break
            for item in items:
                lot = normalize(item, web)
                if lot:
                    out.append(lot)
    return out
