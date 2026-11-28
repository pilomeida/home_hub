"""PLAN step 15: a purchase brings its own papers. Done when: on a made-up Hub, an order confirmation for an air
fryer gets its manual, warranty terms and return policy filed under the air fryer; Ask's search finds them by the
words inside; after the return date the return papers are out of use with a dated note on the item; the manual and
the warranty terms stay."""

import json
from datetime import date, timedelta

import pytest
from sqlmodel import select

from app.categories.house import item_papers
from app.channels.email_paper import text_pdf
from app.llm_gateway import set_gateway_provider
from app.models.category import Category
from app.models.document import Document, DocumentSource, DocumentStatus, PaperItem
from app.models.item_paper import ItemPaper
from app.models.paper_text import PaperText
from app.services.web_search import Found, Page
from tests.fakes.fake_gateway import FakeGateway, gateway_text_result
from tests.fakes.fake_web import FakeWeb

BOUGHT = date.today() - timedelta(days=3)

POLICY = ("<html><body><h1>Política de devoluções</h1><p>Tem 30 dias a partir da data de entrega para devolver "
          "qualquer artigo, na embalagem original. " + "O reembolso é feito pelo mesmo meio de pagamento. " * 10
          + "</p></body></html>")
HOW = ("<html><body><h1>Como devolver</h1><p>Entre na sua conta, escolha a encomenda e carregue em Devolver. "
       + "Imprima a etiqueta e entregue a embalagem num ponto de recolha. " * 10 + "</p></body></html>")
WARRANTY = ("<html><body><h1>Garantia Cosori</h1><p>Os produtos Cosori têm 3 anos de garantia em Portugal. "
            + "A garantia cobre defeitos de fabrico; para reclamar, contacte o apoio com a fatura. " * 10
            + "</p></body></html>")
MANUAL = text_pdf("Cosori CS-6L", "Manual de instruções. Para limpar o cesto, retire-o e lave com água quente e "
                  "detergente. Não use esfregões metálicos. " * 20)


def _web():
    found = lambda url, title: [Found(url, title, title), Found("https://forum.example/x", "Forum", "chat")]  # noqa: E731
    return FakeWeb(
        results={"manual": found("https://cosori.example/cs6l-manual.pdf", "Cosori CS-6L manual"),
                 "garantia": found("https://cosori.example/garantia", "Garantia Cosori"),
                 "política de devoluções": found("https://loja.example/devolucoes", "Devoluções | LOJA"),
                 "como devolver": found("https://loja.example/como-devolver", "Como devolver | LOJA")},
        pages={"https://cosori.example/cs6l-manual.pdf": Page("https://cosori.example/cs6l-manual.pdf",
                                                               "application/pdf", MANUAL),
               "https://cosori.example/garantia": Page("https://cosori.example/garantia", "text/html",
                                                       WARRANTY.encode()),
               "https://loja.example/devolucoes": Page("https://loja.example/devolucoes", "text/html", POLICY.encode()),
               "https://loja.example/como-devolver": Page("https://loja.example/como-devolver", "text/html",
                                                          HOW.encode())})


def _answers(request):
    system = request["system"]
    if system == item_papers._DESCRIBE_SYSTEM:
        return gateway_text_result(json.dumps({"shop": "LOJA", "shop_site": "https://www.loja.example/", "brand": "Cosori",
                                               "model": "CS-6L", "online": True, "indoor": True}))
    if system == item_papers._PICK_SYSTEM:
        return gateway_text_result(json.dumps({"pick": 1}))
    if system == item_papers._RETURN_SYSTEM:
        return gateway_text_result(json.dumps({"days": 30, "from": "delivery"}))
    return gateway_text_result("{}")                       # the wiki's own reading of each paper filed


@pytest.fixture()
def order(session):
    doc = Document(filename="2026-11-28 · Warranty invoice · Confirmacao de encomenda LOJA fritadeira.pdf",
                   file_path="/srv/x/order.pdf", content_hash="order", source=DocumentSource.EMAIL,
                   status=DocumentStatus.PROCESSED, category=Category.HOUSE, paper_kind="warranty_invoice",
                   fields_json=json.dumps({"item_name": "Air fryer", "room": "Kitchen",
                                           "purchase_date": BOUGHT.isoformat()}))
    session.add(doc)
    session.flush()
    session.add(PaperText(document_id=doc.id, method="pdf_text",
                          text="From: LOJA <encomendas@loja.example>\nArtigo: FRITADEIRA COSORI CS-6L 99,95 €"))
    session.add(PaperItem(document_id=doc.id, name="Air fryer", room="Kitchen"))
    session.commit()
    return doc


@pytest.fixture()
def files_dir(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.storage.settings.DOCUMENTS_DIR", tmp_path / "documents")
    return tmp_path / "documents"


@pytest.fixture()
def gateway():
    fake = FakeGateway(responder=_answers)
    set_gateway_provider(lambda: fake)
    yield fake
    set_gateway_provider(None)


def _found(session):
    return list(session.exec(select(Document).where(Document.source == DocumentSource.WEB).order_by(Document.id)))


@pytest.mark.asyncio
async def test_done_when_an_order_gets_its_manual_warranty_terms_and_return_policy(session, order, gateway, files_dir):
    web = _web()
    run = await item_papers.run_once(session, client=web, gateway=gateway)
    assert run.items == 1 and run.filed == 4 and run.not_found == 0
    papers = _found(session)
    assert [d.paper_kind for d in papers] == ["house_appliance", "warranty_terms", "return_policy", "return_policy"]
    for d in papers:
        fields = json.loads(d.fields_json)
        assert d.status == DocumentStatus.PROCESSED and d.category == Category.HOUSE
        assert fields["item_name"] == "Air fryer" and fields["room"] == "Kitchen" and fields["source_url"]
        assert session.exec(select(PaperItem).where(PaperItem.document_id == d.id)).one().name == "Air fryer"
    assert papers[0].filename.endswith(" · Manual · Cosori Air fryer.pdf")
    assert papers[2].filename.endswith(" · Return policy · LOJA Air fryer.pdf")
    rows = {r.sought: r for r in session.exec(select(ItemPaper))}
    assert rows["return_policy"].until == BOUGHT + timedelta(days=37)     # 30 days from delivery, delivery in a week
    assert json.loads(papers[2].fields_json)["return_until"] == (BOUGHT + timedelta(days=37)).isoformat()
    assert rows["warranty_terms"].until == date(BOUGHT.year + 3, BOUGHT.month, BOUGHT.day)
    assert rows["manual"].until is None
    describe = [r for r in gateway.requests if r["system"] == item_papers._DESCRIBE_SYSTEM]
    assert "FRITADEIRA COSORI" in describe[0]["user"]                   # the purchase paper read at its own level
    picks = [r for r in gateway.requests if r["system"] == item_papers._PICK_SYSTEM]
    assert all(r["sensitivity"] == "house_low" for r in picks)           # only public results at the lowest level
    assert "loja.example" in " ".join(web.searches) and "Cosori CS-6L manual pdf" in web.searches
    again = await item_papers.run_once(session, client=FakeWeb(), gateway=gateway)
    assert again.items == 0                                              # every item already looked for


@pytest.mark.asyncio
async def test_ask_finds_the_item_papers_by_the_words_inside(session, order, gateway, files_dir):
    from app.services.paper_search import search_papers
    await item_papers.run_once(session, client=_web(), gateway=gateway)
    how = [h.document.paper_kind for h in search_papers(session, "etiqueta recolha")]
    clean = [h.document.paper_kind for h in search_papers(session, "esfregões metálicos")]
    assert how[0] == "return_policy" and clean[0] == "house_appliance"


@pytest.mark.asyncio
async def test_after_the_return_date_the_return_papers_go_with_a_note_and_the_rest_stays(session, order, gateway,
                                                                                         files_dir):
    from app.services.paper_search import search_papers
    from app.services.wiki_store import PageRef, active_claims, find_page, normalize_entity_key
    await item_papers.run_once(session, client=_web(), gateway=gateway)
    until = BOUGHT + timedelta(days=37)
    on_the_day = await item_papers.run_once(session, client=FakeWeb(), gateway=gateway, today=until)
    assert on_the_day.removed == 0                                       # the last day still counts
    run = await item_papers.run_once(session, client=FakeWeb(), gateway=gateway, today=until + timedelta(days=1))
    assert run.removed == 2
    kinds = {d.paper_kind: d.status for d in _found(session)}
    assert kinds == {"house_appliance": DocumentStatus.PROCESSED, "warranty_terms": DocumentStatus.PROCESSED,
                     "return_policy": DocumentStatus.DISCARDED}
    assert "return_policy" not in {h.document.paper_kind for h in search_papers(session, "etiqueta recolha")}
    notes = item_papers.notes_for(session, "Air fryer")
    assert [n.sought for n in notes] == ["return_policy", "return_how"]
    assert notes[0].note.startswith(f"Return policy removed on {(until + timedelta(days=1)).isoformat()}: the return "
                                    f"period ended on {until.isoformat()}.")
    page = find_page(session, PageRef(page_type="house.item", title="Air fryer",
                                      entity_key=normalize_entity_key("Air fryer")))
    values = [c.value for c in active_claims(session, page.id)]
    assert any(v.startswith("Return policy removed on") for v in values)
    assert any(v.startswith("How to return removed on") for v in values)
    from app.categories.house.items import build_item_cards
    card = next(c for c in build_item_cards(session) if c.name == "Air fryer")
    assert card.notes == [n.note for n in notes]
    assert {d.paper_kind for d in card.documents} == {"warranty_invoice", "house_appliance", "warranty_terms"}


@pytest.mark.asyncio
async def test_an_old_purchase_gets_its_manual_but_no_return_papers(session, order, gateway, files_dir):
    order.fields_json = json.dumps({"item_name": "Air fryer", "purchase_date": "2024-01-10"})
    session.add(order)
    session.commit()
    await item_papers.run_once(session, client=_web(), gateway=gateway)
    rows = {r.sought: r for r in session.exec(select(ItemPaper))}
    assert rows["manual"].document_id is not None and rows["warranty_terms"].document_id is not None
    assert rows["return_policy"].document_id is None and "long over" in rows["return_policy"].why


@pytest.mark.asyncio
async def test_a_pick_outside_the_results_is_nothing_found(session, order, files_dir):
    def wrong(request):
        if request["system"] == item_papers._PICK_SYSTEM:
            return gateway_text_result(json.dumps({"pick": 7}))
        return _answers(request)
    fake = FakeGateway(responder=wrong)
    set_gateway_provider(lambda: fake)
    try:
        run = await item_papers.run_once(session, client=_web(), gateway=fake)
    finally:
        set_gateway_provider(None)
    assert run.filed == 0 and run.not_found == 4 and _found(session) == []


@pytest.mark.asyncio
async def test_when_the_gateway_cannot_search_the_job_says_what_to_do(session, order):
    from app.jobs.registry import JOBS
    from app.llm_gateway import GatewayError
    from app.models.schedule import ProblemEntry
    fake = FakeGateway(responder=_answers, searches=[GatewayError(503, "Web search is not available")])
    set_gateway_provider(lambda: fake)
    try:
        outcome = await JOBS["item_papers"].run(session, "manual")
    finally:
        set_gateway_provider(None)
    assert outcome.outcome == "failed" and "OPENROUTER_API_KEY" in outcome.summary
    problem = session.exec(select(ProblemEntry)).one()
    assert problem.what == "No manuals or return policies were looked for online."


@pytest.mark.asyncio
async def test_the_search_goes_through_the_gateway_and_the_hub_downloads_the_page():
    import httpx
    from app.llm_gateway import GatewayClient
    from app.services.web_search import GatewaySearch, WebError
    sent = []

    def gateway(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"results": [{"url": "https://a.example/m.pdf", "title": "M", "snippet": "c"},
                                                     {"url": "javascript:x", "title": "bad", "snippet": ""}],
                                         "cost_usd": 0.007, "cost_is_estimate": False})

    def web(request):
        if request.url.path == "/big.pdf":
            return httpx.Response(200, content=b"x" * (26 * 1024 * 1024), headers={"content-type": "application/pdf"})
        return httpx.Response(404)
    client = GatewaySearch(GatewayClient("http://gw", "t", transport=httpx.MockTransport(gateway)),
                           transport=httpx.MockTransport(web))
    assert [f.url for f in await client.search("Cosori manual pdf")] == ["https://a.example/m.pdf"]
    assert sent == [{"query": "Cosori manual pdf", "max_results": 5}]          # only the phrase goes out
    with pytest.raises(WebError, match="larger than 25 MB"):
        await client.download("https://a.example/big.pdf")
    with pytest.raises(WebError, match="404"):
        await client.download("https://a.example/none")
