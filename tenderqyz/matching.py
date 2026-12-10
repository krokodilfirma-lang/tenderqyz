"""Подбор лотов под профиль пользовательницы (без ИИ: быстро и дёшево)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

MIN_DAYS = 3  # меньше трёх дней на заявку — слишком мало для новичка


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\w-]{4,}", (text or "").lower())}


def _stem(w: str) -> str:
    return w[:6]  # грубая основа слова для русского/казахского


def days_left(deadline: str | None, now: datetime | None = None) -> float | None:
    if not deadline:
        return None
    now = now or datetime.now(timezone.utc)
    return (datetime.fromisoformat(deadline) - now).total_seconds() / 86400


def score(lot: dict[str, Any], profile: dict[str, Any], now: datetime | None = None) -> tuple[float, list[str]]:
    """Оценка 0..100 и причины. 0 = не подходит."""
    reasons: list[str] = []
    pts = 0.0

    # 1. Вид деятельности: КТРУ / ОКЭД или ключевые слова
    lot_code = str(lot.get("ktru") or "")
    codes = [str(c) for c in (profile.get("ktru") or []) + (profile.get("oked") or [])]
    code_hit = any(lot_code.startswith(c[:4]) for c in codes if len(c) >= 4) if lot_code else False
    keywords = profile.get("keywords") or []
    lot_stems = {_stem(w) for w in _words(f"{lot.get('title', '')} {lot.get('description', '')}")}
    kw_hits = [k for k in keywords if {_stem(w) for w in _words(k)} & lot_stems]
    if code_hit:
        pts += 50
        reasons.append(f"код {lot_code} совпадает с вашим видом деятельности")
    elif kw_hits:
        pts += 40
        reasons.append("совпадает с вашим профилем: " + ", ".join(kw_hits[:3]))
    else:
        return 0.0, []

    # 2. Регион
    regions = [r.lower() for r in profile.get("regions") or []]
    lot_region = (lot.get("region") or "").lower()
    if not regions or any(r in lot_region or lot_region in r for r in regions if lot_region):
        pts += 20
        if lot_region:
            reasons.append(f"регион: {lot.get('region')}")
    elif profile.get("ships_other_regions"):
        pts += 8
    else:
        return 0.0, []

    # 3. Сумма
    amount = lot.get("amount")
    lo, hi = profile.get("amount_min"), profile.get("amount_max")
    if amount is not None and ((lo and amount < lo) or (hi and amount > hi)):
        pts -= 15
    elif amount is not None:
        pts += 15

    # 4. Срок
    dl = days_left(lot.get("deadline"), now)
    if dl is not None:
        if dl < 0:
            return 0.0, []
        if dl < MIN_DAYS:
            pts -= 10
            reasons.append(f"мало времени: {dl:.0f} дн.")
        else:
            pts += 15

    return max(0.0, min(100.0, pts)), reasons


def match(lots: list[dict[str, Any]], profile: dict[str, Any], top: int = 5,
          exclude: set[str] | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    exclude = exclude or set()
    ranked = []
    for lot in lots:
        if lot["lot_id"] in exclude:
            continue
        s, why = score(lot, profile, now)
        if s > 0:
            ranked.append({**lot, "score": round(s), "why": why})
    ranked.sort(key=lambda l: (-l["score"], l.get("deadline") or "9999"))
    return ranked[:top]
