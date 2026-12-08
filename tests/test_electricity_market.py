"""PLAN step 18h: the Hub looks at the electricity market itself. What the AI reads from an offer's page is kept only
if code accepts it (numbers in range, our power) and, where the review is computed, only if its prices give its own
ficha's examples. Search results and AI answers are made up with the shared fakes (tests/fakes)."""

import json
from datetime import date

import pytest

from app.llm_gateway import CLASSIFICATION
from app.privacy.tiers import Tier
from app.services import electricity_market as market
from app.services.web_search import Found, Page, SearchNotConfigured
from tests.fakes.fake_gateway import FakeGateway, gateway_text_result
from tests.fakes.fake_web import FakeWeb

TODAY = date(2027, 3, 29)
SOL = {"name": "Sol", "site": "sol.example"}
LUA = {"name": "Lua", "site": "lua.example"}
# 0.12 × 225 + 0.40 × 30.4 = 39.16: the ficha's example, before VAT, on a 30.4-day month
SOL_READ = {"name": "Sol Casa", "power_kva": 6.9, "priced_on": "2027-01-01",
            "discounted": {"per_day": 0.40, "per_kwh": {"single": 0.12}}, "full": None, "discount_months": None,
            "lock_in_months": 0, "conditions": ["direct debit"],
            "examples": [{"prices": "discounted", "kwh_month": 225, "total_month": 39.16}]}
REGULATED_READ = {"rows": [{"start": "2027-01-01", "end": None, "per_day": 0.33, "per_kwh": {"single": 0.15}}]}


def web(pages: dict) -> FakeWeb:
    results = {name: [Found(f"https://{site}/ficha", f"{name} ficha normalizada", "preços")]
               for name, site in (("Sol", "sol.example"), ("Lua", "lua.example"), ("ERSE", "erse.example"),
                                  ("tarifa regulada", "erse.example"))}
    return FakeWeb(results=results, pages={url: Page(url, "text/html", f"<p>{text}</p>".encode())
                                           for url, text in pages.items()})


def gateway(answers: dict) -> FakeGateway:
    """Picks the first result; reads a page by which supplier (or ERSE) the request names."""
    def respond(request):
        if request["system"].startswith("You choose"):
            return gateway_text_result(json.dumps({"pick": 1}))
        for words, answer in answers.items():
            if words in (request["user"] or "") or words in request["system"]:
                return gateway_text_result(json.dumps(answer))
        return gateway_text_result("{}")
    return FakeGateway(responder=respond)


def _supplied(monkeypatch, *suppliers):
    monkeypatch.setattr(market, "load_market", lambda: {"power_kva": 6.9, "suppliers": list(suppliers)})


@pytest.mark.asyncio
async def test_an_offer_and_the_regulated_prices_are_read_and_accepted(monkeypatch):
    _supplied(monkeypatch, SOL)
    fake = gateway({"Supplier: Sol": SOL_READ, "regulated electricity prices": REGULATED_READ})
    found = await market.survey(web({"https://sol.example/ficha": "Sol Casa 6,9 kVA",
                                     "https://erse.example/ficha": "tarifas transitórias"}), fake, TODAY)
    [offer] = found.offers
    assert offer["name"] == "Sol Casa" and offer["supplier"] == "Sol" and offer["url"] == "https://sol.example/ficha"
    assert offer["discounted"] == {"per_day": 0.40, "per_kwh": {"single": 0.12}} and offer["examples"][0]["total_month"] == 39.16
    assert found.regulated == [{"start": "2027-01-01", "end": None, "per_day": 0.33, "per_kwh": {"single": 0.15}}]
    assert found.problems == []
    # only phrases went out to the search, and every AI call was at the lowest level (public pages)
    assert {r["sensitivity"] for r in fake.requests} == {Tier.LOW.value}
    assert all(r["workload_type"] == CLASSIFICATION for r in fake.requests)


@pytest.mark.asyncio
async def test_what_code_does_not_accept_is_left_out_and_said(monkeypatch):
    _supplied(monkeypatch, SOL, LUA)
    misread = {**SOL_READ, "name": "Lua Luz", "discounted": {"per_day": 0.40, "per_kwh": {"single": 12}}}
    other_power = {**SOL_READ, "power_kva": 3.45}
    found = await market.survey(web({"https://sol.example/ficha": "x", "https://lua.example/ficha": "y"}),
                                gateway({"Supplier: Sol": other_power, "Supplier: Lua": misread}), TODAY)
    assert found.offers == []
    assert "Sol's offer was not found online: the prices read are for 3.45 kVA, not our 6.9 kVA" in found.problems
    assert ("Lua's offer was not found online: the current single price a kWh reads 12, not a price between 0.02 "
            "and 0.6") in found.problems
    assert "ERSE's regulated prices were not found online: the page answered 404" in found.problems


@pytest.mark.asyncio
async def test_a_gateway_that_cannot_search_stops_the_survey(monkeypatch):
    _supplied(monkeypatch, SOL)

    class NoSearch(FakeWeb):
        async def search(self, query, max_results=5):
            raise SearchNotConfigured()
    with pytest.raises(SearchNotConfigured):
        await market.survey(NoSearch(), gateway({}), TODAY)


def test_regulated_rows_are_checked():
    with pytest.raises(ValueError, match="prints no regulated prices"):
        market.regulated_from({"rows": []}, TODAY)
    with pytest.raises(ValueError, match="not a price"):
        market.regulated_from({"rows": [{"start": "2027-01-01", "per_day": 33, "per_kwh": {"single": 0.15}}]}, TODAY)


@pytest.mark.asyncio
async def test_a_gateway_outage_stops_the_survey_so_nothing_lands_with_offers_missing(monkeypatch):
    from app.llm_gateway import GatewayError
    _supplied(monkeypatch, SOL)
    outage = FakeGateway(errors=[GatewayError(503, '{"detail":"OpenRouter didn\'t respond","code":"supplier_unavailable"}')],
                         responder=gateway({"Supplier: Sol": SOL_READ}).__dict__["_responder"])
    with pytest.raises(market.MarketUnavailable, match="Sol's offer \\(the AI gateway answered 503\\)"):
        await market.survey(web({"https://sol.example/ficha": "Sol Casa", "https://erse.example/ficha": "ERSE"}),
                            outage, TODAY)


def test_a_long_document_is_cut_to_the_parts_about_our_power():
    text = "x" * 50_000 + " Potência 6,9 kVA: 0,3300 €/dia; energia 0,1500 €/kWh " + "y" * 50_000
    cut = market.relevant(text, 6.9)
    assert "6,9 kVA: 0,3300 €/dia" in cut and len(cut) < 6_000
    assert market.relevant("short", 6.9) == "short"


def test_a_price_read_as_printed_text_is_taken_as_its_number():
    assert market._number("0.4636", *market.PER_DAY, "x") == 0.4636
    assert market._number("0,1337 €", *market.PER_KWH, "x") == 0.1337
    with pytest.raises(ValueError):
        market._number("n/a", *market.PER_DAY, "x")


def test_an_indexed_offer_is_said_and_left_out():
    with pytest.raises(ValueError, match="indexed to the wholesale market"):
        market.offer_from({**SOL_READ, "indexed": True}, SOL, "https://sol.example/ficha", TODAY, 6.9)


def test_an_example_said_to_use_full_prices_uses_the_only_prices_there_are():
    # Luzboa's ficha (2026-12-08) has one set of prices; the reader once called its example "full"
    one = {**SOL_READ, "examples": [{"prices": "full", "kwh_month": 225, "total_month": 39.16}]}
    offer = market.offer_from(one, SOL, "https://sol.example/ficha", TODAY, 6.9)
    assert offer["examples"][0]["prices"] == "discounted"
    two = {**one, "full": {"per_day": 0.50, "per_kwh": {"single": 0.15}}}
    assert market.offer_from(two, SOL, "https://sol.example/ficha", TODAY, 6.9)["examples"][0]["prices"] == "full"


@pytest.mark.asyncio
async def test_a_pdf_whose_text_has_no_prices_is_sent_as_the_file(monkeypatch):
    # Endesa's ficha (2026-12-08): the text layer has the table's headings but its numbers are drawn
    monkeypatch.setattr(market, "_pdf_text", lambda content: "Potência 6,9 kVA Termo de potência [€/dia] " * 20)
    fake = gateway({"Supplier: Sol": SOL_READ})
    pdf = FakeWeb(pages={"https://sol.example/ficha.pdf": Page("https://sol.example/ficha.pdf", "application/pdf",
                                                              b"%PDF-1.4 drawn")})
    monkeypatch.setattr("app.services.document_input.build_content_block", lambda path: {"type": "document"})
    await market._read(pdf, fake, "https://sol.example/ficha.pdf", "s", "Supplier: Sol", 6.9)
    assert fake.requests[-1]["attachments"]
