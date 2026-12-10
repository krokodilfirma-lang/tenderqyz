"""Настройки из переменных окружения. Секреты в код не попадают."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    # Ключ Claude берётся SDK из ANTHROPIC_API_KEY (или профиля `ant auth login`).
    model: str = field(default_factory=lambda: _env("TENDERQYZ_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: _env("TENDERQYZ_EFFORT", "medium"))
    db_path: str = field(default_factory=lambda: _env("TENDERQYZ_DB", "tenderqyz.sqlite3"))
    timezone: str = field(default_factory=lambda: _env("TENDERQYZ_TZ", "Asia/Almaty"))
    digest_hour: int = field(default_factory=lambda: int(_env("TENDERQYZ_DIGEST_HOUR", "8")))

    # zakup.gov.kz (госзакупки): официальный API, нужен бесплатный токен участника.
    goszakup_token: str = field(default_factory=lambda: _env("GOSZAKUP_TOKEN"))
    goszakup_api: str = field(default_factory=lambda: _env("GOSZAKUP_API", "https://ows.goszakup.gov.kz/v3"))
    goszakup_web: str = field(default_factory=lambda: _env("GOSZAKUP_WEB", "https://goszakup.gov.kz"))

    # zakup.sk.kz (Самрук-Қазына): открытый поиск объявлений.
    samruk_api: str = field(
        default_factory=lambda: _env("SAMRUK_API", "https://zakup.sk.kz/eprocsearch/api/external/adverts")
    )
    samruk_web: str = field(default_factory=lambda: _env("SAMRUK_WEB", "https://zakup.sk.kz"))

    # Демо-режим для показа жюри без доступа к площадкам: учебные лоты с пометкой [ДЕМО].
    demo_mode: bool = field(default_factory=lambda: _env("TENDERQYZ_DEMO", "0") == "1")

    # Ставки налогов для оценки маржи (НК РК с 2026 г.; проверяйте актуальность).
    simplified_rate: float = field(default_factory=lambda: float(_env("TAX_SIMPLIFIED_RATE", "0.04")))
    vat_rate: float = field(default_factory=lambda: float(_env("TAX_VAT_RATE", "0.16")))
    cit_rate: float = field(default_factory=lambda: float(_env("TAX_CIT_RATE", "0.20")))


settings = Settings()
