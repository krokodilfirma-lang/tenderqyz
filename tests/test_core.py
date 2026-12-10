import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


from tenderqyz import margin, matching, monitor
from tenderqyz.agent import Agent
from tenderqyz.db import DB
from tenderqyz.sources import demo, goszakup, samruk
from tenderqyz.sources.common import to_iso
from tenderqyz.tools import ToolBox, sk_reminder_due

NOW = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)


def lot(**kw):
    base = {"lot_id": "goszakup:1", "platform": "goszakup", "number": "1", "title": "Пошив спецодежды",
            "description": "костюм рабочий", "customer": "Акимат", "region": "Алматы", "amount": 1_000_000,
            "method": "ЗЦП", "ktru": "141211", "deadline": (NOW + timedelta(days=6)).isoformat(), "url": None}
    base.update(kw)
    return base


PROFILE = {"keywords": ["пошив одежды"], "regions": ["Алматы"], "amount_min": 100_000, "amount_max": 5_000_000}


def test_match_by_keyword_and_region():
    s, why = matching.score(lot(), PROFILE, NOW)
    assert s >= 80 and why


def test_match_by_ktru_prefix():
    s, _ = matching.score(lot(title="Товар"), {"ktru": ["1412"]}, NOW)
    assert s > 0


def test_no_match_other_region_or_topic_or_expired():
    assert matching.score(lot(region="Атырау"), PROFILE, NOW)[0] == 0
    assert matching.score(lot(title="Ремонт дороги", description="асфальт", ktru="421110"), PROFILE, NOW)[0] == 0
    assert matching.score(lot(deadline=(NOW - timedelta(days=1)).isoformat()), PROFILE, NOW)[0] == 0


def test_match_ranks_and_excludes():
    lots = [lot(lot_id="a", amount=50_000_000), lot(lot_id="b"), lot(lot_id="c", title="Ремонт", description="", ktru="")]
    res = matching.match(lots, PROFILE, now=NOW, exclude={"x"})
    assert [l["lot_id"] for l in res] == ["b", "a"]


def test_margin_simplified():
    r = margin.estimate(lot(deadline=None), offer_price=900_000, cost=600_000, delivery=50_000)
    assert r.tax == 36_000  # 4% от 900 000
    assert r.margin == 214_000
    assert r.recommendation == "Стоит участвовать"


def test_margin_dumping_flag():
    r = margin.estimate(lot(deadline=None), offer_price=700_000, cost=500_000)
    assert any(x["type"] == "демпинг" for x in r.risks)
    assert r.recommendation.startswith("Лучше пропустить")


def test_margin_unknown_cost_is_approximate():
    r = margin.estimate(lot(deadline=None))
    assert r.approximate and r.margin is None and r.recommendation == "Участвовать с осторожностью"


def test_sk_reminder():
    assert not sk_reminder_due({"registered_samruk": False}, NOW)
    assert sk_reminder_due({"registered_samruk": True}, NOW)
    assert not sk_reminder_due({"registered_samruk": True, "sk_doc_updated_at": "2026-12-01"}, NOW)
    assert sk_reminder_due({"registered_samruk": True, "sk_doc_updated_at": "2026-10-01"}, NOW)
    assert not sk_reminder_due({"registered_samruk": True, "sk_doc_updated_at": "2026-10-01",
                                "sk_reminded_at": "2026-12-05T00:00:00+00:00"}, NOW)


def test_normalizers_and_dates():
    g = goszakup.normalize({"id": 7, "trd_buy_id": 99, "name_ru": "Лот", "amount": "1500.5",
                            "end_date": "2026-12-20 18:00:00"}, "https://goszakup.gov.kz")
    assert g["lot_id"] == "goszakup:7" and g["amount"] == 1500.5 and g["url"].endswith("/99")
    assert g["deadline"] == "2026-12-20T13:00:00+00:00"
    s = samruk.normalize({"id": "x1", "nameRu": "Уборка", "sumTruNoNds": 10}, "https://zakup.sk.kz")
    assert s["platform"] == "samruk" and s["amount"] == 10
    assert to_iso("20.12.2026 18:00") == "2026-12-20T13:00:00+00:00"


def test_db_digest_and_demo():
    db = DB()
    db.upsert_lots(demo.load(NOW))
    db.save_profile(1, {"keywords": ["пошив спецодежды"], "regions": ["Алматы"], "registered_samruk": True})
    text = monitor.digest_for(db, 1, db.get_profile(1), NOW)
    assert "[ДЕМО] Пошив спецодежды" in text and "талон" in text
    # второй раз тот же лот не присылаем, напоминание тоже не повторяем
    assert monitor.digest_for(db, 1, db.get_profile(1), NOW) is None


def test_toolbox_partners_and_intro():
    db = DB()
    db.save_profile(2, {"name": "Айгуль", "keywords": ["пошив одежды"], "share_profile": True})
    db.save_profile(3, {"name": "Скрыта", "keywords": ["пошив одежды"], "share_profile": False})
    sent = []

    async def send(*a):
        sent.append(a)

    tb = ToolBox(db, 1, send)
    res = json.loads(asyncio.run(tb.run("find_partners", {"keywords": ["пошив"]})))
    assert [p["partner_id"] for p in res["partners"]] == [2]
    res = json.loads(asyncio.run(tb.run("request_intro", {"partner_id": 3, "message": "привет"})))
    assert "error" in res
    res = json.loads(asyncio.run(tb.run("request_intro", {"partner_id": 2, "message": "привет"})))
    assert res["ok"] and sent


class FakeClient:
    """Имитация Claude: сначала вызывает search_lots, потом отвечает текстом."""

    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **kw):
        self.calls.append(kw)
        if len(self.calls) == 1:
            block = SimpleNamespace(type="tool_use", id="t1", name="search_lots", input={"limit": 3})
            block.model_dump = lambda **_: {"type": "tool_use", "id": "t1", "name": "search_lots", "input": {"limit": 3}}
            return SimpleNamespace(stop_reason="tool_use", content=[block])
        block = SimpleNamespace(type="text", text="Нашла 1 лот")
        block.model_dump = lambda **_: {"type": "text", "text": "Нашла 1 лот"}
        return SimpleNamespace(stop_reason="end_turn", content=[block])


def test_agent_tool_loop():
    db = DB()
    db.upsert_lots([lot(deadline=(datetime.now(timezone.utc) + timedelta(days=5)).isoformat())])
    db.save_profile(1, PROFILE)
    fc = FakeClient()
    out = asyncio.run(Agent(db, client=fc).reply(1, "что нового?"))
    assert out == "Нашла 1 лот"
    second = fc.calls[1]["messages"]
    tool_result = json.loads(second[2]["content"][0]["content"])
    assert tool_result["count"] == 1
    assert fc.calls[0]["fallbacks"] == "default"
    assert len(db.get_history(1)) == 4
