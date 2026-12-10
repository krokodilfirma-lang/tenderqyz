"""Оценка маржи и рисков по лоту. Расчёт прозрачный, ИИ только объясняет результат."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .config import settings
from .matching import days_left

DUMPING_GAP = 0.20  # цена ниже суммы лота более чем на 20% — риск демпинга


@dataclass
class MarginResult:
    offer_price: float
    cost: float | None
    delivery: float
    guarantee: float
    other: float
    tax_regime: str
    tax: float | None
    margin: float | None
    margin_pct: float | None
    approximate: bool
    risks: list[dict[str, str]] = field(default_factory=list)
    recommendation: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _tax(regime: str, revenue: float, expenses: float) -> float:
    """Упрощённо: упрощёнка — % от дохода; ОУР — КПН/ИПН с прибыли; НДС — сверху для плательщиков."""
    if regime == "simplified":
        return revenue * settings.simplified_rate
    if regime == "general_vat":
        net = revenue / (1 + settings.vat_rate)
        vat = revenue - net
        return vat + max(0.0, net - expenses) * settings.cit_rate
    # general (ОУР без НДС)
    return max(0.0, revenue - expenses) * settings.cit_rate


def estimate(lot: dict[str, Any], offer_price: float | None = None, cost: float | None = None,
             delivery: float = 0.0, guarantee_pct: float = 0.0, other: float = 0.0,
             tax_regime: str = "simplified", qualifications_missing: list[str] | None = None) -> MarginResult:
    amount = float(lot.get("amount") or 0)
    price = float(offer_price or amount)
    approximate = cost is None
    guarantee = price * guarantee_pct
    risks: list[dict[str, str]] = []

    if cost is None:
        margin = margin_pct = tax = None
    else:
        expenses = cost + delivery + guarantee + other
        tax = _tax(tax_regime, price, expenses)
        margin = price - expenses - tax
        margin_pct = margin / price * 100 if price else None

    # Риски
    dl = days_left(lot.get("deadline"))
    if dl is not None and dl < 3:
        risks.append({"type": "срок", "level": "высокий", "why": f"до окончания приёма {max(dl, 0):.1f} дн."})
    elif dl is not None and dl < 5:
        risks.append({"type": "срок", "level": "средний", "why": f"до окончания приёма {dl:.0f} дн."})

    if margin_pct is not None:
        if margin_pct < 0:
            risks.append({"type": "финансы", "level": "высокий", "why": "цена ниже затрат: будет убыток"})
        elif margin_pct < 10:
            risks.append({"type": "финансы", "level": "средний", "why": f"маржа {margin_pct:.1f}% ниже 10%"})
    if guarantee_pct >= 0.03:
        risks.append({"type": "финансы", "level": "средний", "why": f"обеспечение {guarantee_pct:.0%} замораживает оборотные средства"})

    if amount and price < amount * (1 - DUMPING_GAP):
        risks.append({"type": "демпинг", "level": "высокий",
                      "why": f"цена ниже суммы лота на {(1 - price / amount):.0%}: заявку могут отклонить "
                             "или потребовать дополнительное обеспечение; сверьте порог демпинга в правилах площадки"})
    elif cost is not None and price < cost + delivery:
        risks.append({"type": "демпинг", "level": "высокий", "why": "цена ниже себестоимости с доставкой"})

    for q in qualifications_missing or []:
        risks.append({"type": "требования", "level": "высокий", "why": f"нет в профиле: {q}"})

    levels = [r["level"] for r in risks]
    if "высокий" in levels or (margin_pct is not None and margin_pct < 0):
        rec = "Лучше пропустить или сначала устранить высокие риски"
    elif "средний" in levels or approximate:
        rec = "Участвовать с осторожностью"
    else:
        rec = "Стоит участвовать"

    return MarginResult(
        offer_price=price, cost=cost, delivery=delivery, guarantee=round(guarantee, 2), other=other,
        tax_regime=tax_regime, tax=None if tax is None else round(tax, 2),
        margin=None if margin is None else round(margin, 2),
        margin_pct=None if margin_pct is None else round(margin_pct, 1),
        approximate=approximate, risks=risks, recommendation=rec,
    )
