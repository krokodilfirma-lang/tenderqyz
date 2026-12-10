"""Учебные лоты для демонстрации без доступа к площадкам. Все помечены [ДЕМО]."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).resolve().parent / "demo_lots.json"


def load(now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    lots = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for lot in lots:
        lot["lot_id"] = f"demo:{lot.pop('id')}"
        lot["platform"] = "demo"
        lot["title"] = f"[ДЕМО] {lot['title']}"
        lot["deadline"] = (now + timedelta(days=lot.pop("days_left"))).isoformat(timespec="seconds")
        lot["url"] = None
    return lots
