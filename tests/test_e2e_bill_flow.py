import io
import json
from datetime import date, timedelta

import app.categories.financials.handler as pipeline_module
import app.services.wiki_engine as wiki_engine_module
from app.services.extraction import ExtractedBill, ExtractedStatement, ExtractedTransaction


from tests.fakes.fake_gateway import FakeGateway


def _fake_gateway(response_text: str):
    return FakeGateway([{
        "text": response_text, "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }])


async def _fake_classify_bill(file_path, gateway=None):
    return "bill"


async def _fake_classify_statement(file_path, gateway=None):
    return "statement"


async def _noop_classify_transaction(session, transaction, gateway=None):
    return None


def _last_month_period_and_date(today: date = None) -> tuple[str, date]:
    """Compute "last month"'s statement_period and a representative date in
    it, so this test's notion of "last month" tracks the calendar without
    hardcoding a date."""
    today = today or date.today()
    last_month_date = date(today.year, today.month, 1) - timedelta(days=1)
    last_period = f"{last_month_date.year:04d}-{last_month_date.month:02d}"
    return last_period, last_month_date


def _this_month_period(today: date = None) -> str:
    """Compute "this month"'s statement_period, so this test's notion of
    "this month" tracks the calendar without hardcoding a date."""
    today = today or date.today()
    return f"{today.year:04d}-{today.month:02d}"


def _next_month_date(today: date = None, day: int = 5) -> date:
    """A date in the month following `today` — used as a plausible bill due
    date that stays meaningful regardless of when the suite runs."""
    today = today or date.today()
    if today.month == 12:
        return date(today.year + 1, 1, day)
    return date(today.year, today.month + 1, day)


def test_full_bill_ingestion_flow(client, monkeypatch):
    wiki_response = json.dumps({"pages": [
        {"title": "Electricity — provider & contract", "summary": "EDP", "facts": {"provider": "EDP"}},
    ]})

    # Target "this month" (relative to whenever the suite runs), so this
    # test never breaks on a calendar rollover.
    this_period = _this_month_period()
    due_date = _next_month_date()

    async def fake_extract_bill(file_path, gateway=None):
        return ExtractedBill(
            provider="EDP", category_hint="electricity", amount=87.32, currency="EUR",
            due_date=due_date, paid_date=None, statement_period=this_period,
        )

    async def fake_ingest_into_wiki(session, document, context=None, **kwargs):
        return await wiki_engine_module.ingest_into_wiki(
            session, document, context=context, gateway=_fake_gateway(wiki_response)
        )

    monkeypatch.setattr(pipeline_module, "classify_document", _fake_classify_bill)
    monkeypatch.setattr(pipeline_module, "extract_bill", fake_extract_bill)
    monkeypatch.setattr(pipeline_module, "ingest_into_wiki", fake_ingest_into_wiki)
    monkeypatch.setattr(pipeline_module, "classify_transaction", _noop_classify_transaction)

    upload_response = client.post(
        "/financials/bills/upload",
        files={"file": ("edp-august.pdf", io.BytesIO(b"fake-pdf-bytes"), "application/pdf")},
        follow_redirects=False,
    )
    assert upload_response.status_code == 303

    dashboard_response = client.get("/overview")
    assert dashboard_response.status_code == 200
    assert "electricity" in dashboard_response.text.lower()
    assert "EDP" in dashboard_response.text

    todos_response = client.get("/todos")
    assert "EDP" in todos_response.text

    wiki_list_response = client.get("/wiki")
    assert "Electricity" in wiki_list_response.text


def test_full_statement_ingestion_flow(client, monkeypatch):
    # Target "last month" (relative to whenever the suite runs), so this
    # test never breaks on a calendar rollover.
    last_period, last_month_date = _last_month_period_and_date()

    async def fake_extract_statement_transactions(file_path, gateway=None):
        return ExtractedStatement(
            statement_period=last_period,
            transactions=[
                ExtractedTransaction(
                    transaction_date=last_month_date, description="CONTINENTE MAFRA",
                    amount=42.15, currency="EUR", transaction_type="debit",
                ),
                ExtractedTransaction(
                    transaction_date=last_month_date, description="SALARIO EMPRESA X",
                    amount=2200.0, currency="EUR", transaction_type="credit",
                ),
            ],
        )

    monkeypatch.setattr(pipeline_module, "classify_document", _fake_classify_statement)
    monkeypatch.setattr(pipeline_module, "extract_statement_transactions", fake_extract_statement_transactions)
    monkeypatch.setattr(pipeline_module, "classify_transaction", _noop_classify_transaction)

    upload_response = client.post(
        "/financials/bills/upload",
        files={"file": ("santander-july.pdf", io.BytesIO(b"fake-pdf-bytes"), "application/pdf")},
        follow_redirects=False,
    )
    assert upload_response.status_code == 303
    document_url = upload_response.headers["location"]

    detail_response = client.get(document_url)
    assert detail_response.status_code == 200
    assert "CONTINENTE MAFRA" in detail_response.text
    assert "SALARIO EMPRESA X" in detail_response.text

    # The Overview screen (built in this branch's later tasks) now renders
    # real finance content on the home page -- the ingested statement's
    # spend shows up in the category-comparison table (as last month's
    # rolling-average contribution, since last_month_date falls outside the
    # current, still-empty month-to-date bucket). Classification is stubbed,
    # so the lines are not filed on the tree yet: they show as Unsorted.
    dashboard_response = client.get("/overview")
    assert dashboard_response.status_code == 200
    assert "unsorted" in dashboard_response.text.lower()

    todos_response = client.get("/todos")
    assert "CONTINENTE" not in todos_response.text
    assert "SALARIO" not in todos_response.text

    wiki_list_response = client.get("/wiki")
    assert "No wiki pages yet." in wiki_list_response.text


def test_electricity_bill_upload_appears_in_utilities_tab(client, monkeypatch):
    async def fake_classify_bill(file_path, gateway=None):
        return "bill"

    async def fake_extract_bill(file_path, gateway=None):
        return ExtractedBill(
            provider="EDP", category_hint="electricity", amount=85.0, currency="EUR",
            due_date=None, paid_date=None, statement_period="2026-07",
        )

    from app.services.extraction import extract_utility_detail as real_reader
    from tests.fakes.fake_gateway import FakeGateway, gateway_text_result
    from tests.fakes.utility_bills import bill_response

    async def fake_extract_utility_detail(file_path, utility_type, gateway=None):
        # the production reader on a bill whose lines, meter readings and totals add up (PLAN step 17)
        answer = gateway_text_result(json.dumps(bill_response(total=85.0, consumption=401.0)))
        return await real_reader(file_path, utility_type, gateway=FakeGateway([answer]))

    async def fake_ingest_into_wiki(session, document, context=None, **kwargs):
        return None

    monkeypatch.setattr(pipeline_module, "classify_document", fake_classify_bill)
    monkeypatch.setattr(pipeline_module, "extract_bill", fake_extract_bill)
    monkeypatch.setattr(pipeline_module, "extract_utility_detail", fake_extract_utility_detail)
    monkeypatch.setattr(pipeline_module, "ingest_into_wiki", fake_ingest_into_wiki)
    monkeypatch.setattr(pipeline_module, "classify_transaction", _noop_classify_transaction)

    upload_response = client.post(
        "/financials/bills/upload",
        files={"file": ("edp-july.pdf", io.BytesIO(b"fake-pdf-bytes"), "application/pdf")},
        follow_redirects=False,
    )
    assert upload_response.status_code == 303

    electricity_response = client.get("/financials/utilities/electricity")
    assert electricity_response.status_code == 200
    assert "2026-07" in electricity_response.text
    assert "401" in electricity_response.text

    dashboard_response = client.get("/financials/transactions")             # Money's row links the utility (step 10b)
    assert dashboard_response.status_code == 200
    assert 'href="/financials/utilities/electricity"' in dashboard_response.text
