from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def first(d: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Первое непустое значение по списку возможных имён поля (API площадок меняются)."""
    for k in keys:
        cur: Any = d
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur not in (None, "", []):
            return cur
    return default


def to_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def to_iso(v: Any) -> str | None:
    """Дата площадки -> ISO 8601 UTC. Время без зоны считаем временем Астаны (UTC+5)."""
    if not v:
        return None
    s = str(v).strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
        except ValueError:
            continue
        if dt.tzinfo is None:
            from datetime import timedelta
            dt = dt.replace(tzinfo=timezone(timedelta(hours=5)))
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    return None
