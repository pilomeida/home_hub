"""PLAN step 18f/18h: the quarterly electricity review, run by the Hub. The figures and the summary from the bills;
the run on its due day (offers found online with the shared fakes); the Home card that only its reader sees and that
leaves only when they say, at the end of the review page, they have gone through it; one Telegram message and a
reminder each week; and a quarter that never landed."""

import html
import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.models.document import Document, DocumentSource, DocumentStatus
from app.models.electricity_review import ElectricityReview
from app.models.schedule import ProblemEntry
from app.models.utility_reading import UtilityType
from app.services import electricity_market as market
from app.services import electricity_reviews as reviews
from app.services import notices
from app.services.electricity_quarter import compute, run_due, summary
from app.services.utility_store import store_reading
from tests.fakes.utility_bills import bill_response, read_bill
from tests.test_electricity_market import REGULATED_READ, SOL, SOL_READ, gateway, web

PEDRO, RUTE = "pedro@example.com", "rute@example.com"
EDP = "EDP Eletricidade DD+FE - Digital (20% off for 12 months)"
DUE = date(2027, 3, 29)


def test_quarters_are_due_on_the_last_monday_of_the_quarter_from_2027_03_29():
    assert [reviews.due_on(2027, q) for q in (1, 2, 3, 4)] == [date(2027, 3, 29), date(2027, 6, 28),
                                                               date(2027, 9, 27), date(2027, 12, 27)]
    assert reviews.current_quarter(date(2026, 12, 7)) == ("2027-Q1", date(2027, 3, 29))
    assert reviews.current_quarter(date(2027, 4, 2)) == ("2027-Q1", date(2027, 3, 29))     # within its 7 days
    assert reviews.current_quarter(date(2027, 4, 6)) == ("2027-Q2", date(2027, 6, 28))
    assert reviews.quarters_due(date(2027, 3, 28)) == []


@contextmanager
def _reader_allowed():
    """Storing the made-up bills runs the production reader, which production calls inside a privacy scope."""
    from app.privacy import scope
    token = scope._open.set(True)
    try:
        yield
    finally:
        scope._open.reset(token)


async def _edp_bills(session, tmp_path):
    with _reader_allowed():
        for i, (period, kwh, total) in enumerate((("2027-01", 420, 70.0), ("2027-02", 390, 66.0), ("2027-03", 300, 55.0))):
            d = Document(filename=f"edp-{period}.pdf", file_path=str(tmp_path / "bill.pdf"), content_hash=period,
                         source=DocumentSource.MANUAL, status=DocumentStatus.PROCESSED)
            session.add(d)
            session.commit()
            response = bill_response(total=total, consumption=kwh, period=period, invoice=f"EDP {i}",
                                     supplier="EDP Comercial")
            response["billing_period_end"] = f"{period}-{28 if period == '2027-02' else 31}"
            store_reading(session, d, UtilityType.ELECTRICITY, await read_bill(response, tmp_path), total)


@pytest.mark.asyncio
async def test_compute_gives_every_figure_and_names_what_is_missing(session, tmp_path):
    await _edp_bills(session, tmp_path)
    out = compute(session, {"offers": []}, DUE)
    json.dumps(out)                                                     # stored as plain JSON
    assert [b["period"] for b in out["bills"]] == ["2027-01", "2027-02", "2027-03"]
    assert (out["kwh"], out["cost"]) == (1110, 191.0)
    assert all(b["method_ok"] for b in out["bills"])
    assert [o["name"] for o in out["offers"]] == [EDP, f"{EDP}, after the discount"]      # cheapest first
    assert out["vs_regulated"] == [] and out["alerts"] == [] and out["problems"] == []
    assert out["discount_end"] == {"offer": EDP, "months": 12, "started_on": None, "ends_on": None}


@pytest.mark.asyncio
async def test_an_offer_whose_prices_miss_its_ficha_is_left_out_and_said(session, tmp_path):
    await _edp_bills(session, tmp_path)
    bad = {"name": "Cheap Co", "supplier": "Cheap", "priced_on": "2027-03-01", "power_kva": 6.9,
           "discounted": {"per_day": 0.40, "per_kwh": {"single": 0.10}},
           "examples": [{"prices": "discounted", "kwh_month": 225, "total_month": 30.00}]}
    out = compute(session, {"offers": [bad]}, DUE)
    assert "Cheap Co" not in [o["name"] for o in out["offers"]]
    assert "Cheap Co: for 225 kWh a month the ficha says €30.00, but its prices give €34.66." in out["problems"]


@pytest.mark.asyncio
async def test_the_summary_is_worked_out_from_the_figures(session, tmp_path):
    await _edp_bills(session, tmp_path)
    sol = {**SOL_READ, "supplier": "Sol", "url": "https://sol.example/ficha"}
    figures = compute(session, {"offers": [sol]}, DUE)
    text = summary(figures, "2027-Q1", DUE)
    assert text.startswith("3 bills from ")
    assert "1,110 kWh for €191.00." in text
    cheapest = next(o for o in figures["offers"] if not o["ours"])
    assert f"The cheapest other offer found, {cheapest['name']}, would have charged €{cheapest['total']:,.2f}" in text
    assert text.endswith(f"tell the Hub the date we moved to {EDP} (PLAN, Waiting on Pedro), so it can say when the "
                         "discount ends.")


def _as(monkeypatch, email):
    monkeypatch.setattr("app.routers.dashboard.current_email", lambda request: email)
    monkeypatch.setattr("app.routers.electricity_review.current_email", lambda request: email)


@pytest.mark.asyncio
async def test_the_run_on_its_due_day_lands_a_review_only_its_reader_can_clear(client, engine, tmp_path, monkeypatch):
    monkeypatch.setattr(market, "load_market", lambda: {"power_kva": 6.9, "suppliers": [SOL]})
    monkeypatch.setattr("app.services.electricity_workbook.folder", lambda: tmp_path / "electricity")
    fake_web = web({"https://sol.example/ficha": "Sol Casa", "https://erse.example/ficha": "ERSE"})
    with Session(engine) as s:
        await _edp_bills(s, tmp_path)
        assert (await run_due(s, DUE - timedelta(days=1), client=fake_web, gateway=gateway({}))).landed is False
        ran = await run_due(s, DUE, client=fake_web, for_email=PEDRO.upper(), workbook_folder=tmp_path / "electricity",
                            gateway=gateway({"Supplier: Sol": SOL_READ, "regulated electricity prices": REGULATED_READ}))
        assert ran.landed and ran.quarter == "2027-Q1"
        [review] = s.exec(select(ElectricityReview)).all()
        rid = review.id
        assert review.for_email == PEDRO and review.workbook_file.endswith("workbook-2027-Q1.xlsx")
        assert "Sol Casa" in [o["name"] for o in reviews.figures(review)["offers"]]
        assert (await run_due(s, DUE, client=fake_web, gateway=gateway({}))).landed is False     # landed already

    _as(monkeypatch, RUTE)
    assert "Electricity review, 2027-Q1" not in html.unescape(client.get("/").text)
    page = html.unescape(client.get(f"/electricity-review/{rid}").text)
    assert "Our electricity, 2027-Q1" in page and "I've gone through it" not in page
    refused = client.post(f"/electricity-review/{rid}/done", follow_redirects=False)
    assert refused.status_code == 403 and "only they can say they have gone through it" in refused.text

    _as(monkeypatch, PEDRO)
    home = html.unescape(client.get("/").text)
    assert "Electricity review, 2027-Q1: ready to read" in home and f'href="/electricity-review/{rid}"' in home
    assert "I've gone through it" not in home                         # the button is at the end of the review
    page = html.unescape(client.get(f"/electricity-review/{rid}").text)
    assert "Sol Casa" in page and "The options, priced on our own bills" in page and "I've gone through it" in page
    book = client.get(f"/electricity-review/{rid}/workbook")
    assert book.status_code == 200 and book.content[:2] == b"PK"
    assert client.post(f"/electricity-review/{rid}/done", follow_redirects=False).status_code == 303
    assert "Electricity review, 2027-Q1" not in html.unescape(client.get("/").text)
    with Session(engine) as s:
        review = s.get(ElectricityReview, rid)
        assert review.acknowledged_by == PEDRO and review.acknowledged_at is not None
        assert notices.REVIEW_READY not in [f.kind for f in notices.current(s, DUE)]


def test_one_message_when_it_lands_then_one_a_week(session):
    review = reviews.land(session, quarter="2027-Q1", due=DUE, summary="s", for_email=PEDRO)
    review.landed_at = datetime(2027, 3, 29, 10, 0)
    session.add(review)
    session.commit()

    def told(day):
        return [f for f in notices.current(session, day) if f.kind == notices.REVIEW_READY]
    [first] = told(date(2027, 3, 29))
    assert first.text == "The electricity review for 2027-Q1 is ready to read on the Hub."
    assert first.link == f"/electricity-review/{review.id}"
    assert [f.ref for f in told(date(2027, 4, 4))] == [first.ref]            # nothing new within the week
    [again] = told(date(2027, 4, 5))
    assert again.ref != first.ref and again.text.startswith("Reminder: the electricity review for 2027-Q1, ready since 2027-03-29")


def test_a_quarter_with_no_review_seven_days_on_shows_on_problems_and_landing_clears_it(session):
    assert reviews.missed(session, date(2027, 4, 5)) == []
    [(quarter, due)] = reviews.missed(session, date(2027, 4, 6))
    from app.problems import record_problem
    record_problem(session, area=reviews.AREA, ref=f"electricity-review:{quarter}",
                   problem=reviews.missed_problem(quarter, due))
    [entry] = session.exec(select(ProblemEntry)).all()
    assert entry.what == "The electricity review for 2027-Q1 has not landed."
    assert "due on 2027-03-29" in entry.why and "Schedules page" in entry.next_step
    reviews.land(session, quarter="2027-Q1", due=due, summary="s", for_email=PEDRO)
    session.refresh(entry)
    assert entry.resolved_at is not None and reviews.missed(session, date(2027, 4, 6)) == []
    # a later review covers every bill, so an earlier quarter it covers is not missed any more
    assert [q for q, _ in reviews.missed(session, date(2027, 10, 5))] == ["2027-Q2", "2027-Q3"]
    reviews.land(session, quarter="2027-Q3", due=reviews.due_on(2027, 3), summary="s", for_email=PEDRO)
    assert reviews.missed(session, date(2027, 10, 5)) == []


@pytest.mark.asyncio
async def test_the_job_says_why_when_it_cannot_make_the_review(session, monkeypatch):
    from app.config import settings
    from app.jobs import registry
    from app.services.web_search import SearchNotConfigured

    class Today(date):
        @classmethod
        def today(cls):
            return DUE
    monkeypatch.setattr("datetime.date", Today)
    monkeypatch.setattr(settings, "HUB_ELECTRICITY_REVIEW_FOR", "")
    out = await registry.JOBS["electricity_review"].run(session, "manual")
    assert out.outcome == "failed" and "HUB_ELECTRICITY_REVIEW_FOR is not set" in out.summary

    async def no_search(*a, **k):
        raise SearchNotConfigured()
    monkeypatch.setattr(settings, "HUB_ELECTRICITY_REVIEW_FOR", PEDRO)
    monkeypatch.setattr(market, "survey", no_search)
    out = await registry.JOBS["electricity_review"].run(session, "manual")
    assert out.outcome == "failed" and "cannot search the web" in out.summary
    assert session.exec(select(ElectricityReview)).all() == []
    assert "electricity-review-run:2027-Q1" in [p.ref for p in session.exec(select(ProblemEntry)).all()]
