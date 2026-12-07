"""PLAN step 18f (and the Hub side of 18e): the quarterly electricity review — the figures the run takes from the Hub,
the heads-up on Home that only its reader can dismiss, the one Telegram notice, and a quarter that never landed."""

import html
import json
from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.document import Document, DocumentSource, DocumentStatus
from app.models.electricity_review import ElectricityReview
from app.models.schedule import ProblemEntry
from app.models.utility_reading import UtilityType
from app.services import electricity_reviews as reviews
from app.services import notices
from app.services.utility_store import store_reading
from scripts.electricity_review import compute
from tests.fakes.utility_bills import bill_response, read_bill

PEDRO, RUTE = "pedro@example.com", "rute@example.com"


def test_quarters_are_due_on_the_last_monday_of_the_quarter_from_2027_03_29():
    assert [reviews.due_on(2027, q) for q in (1, 2, 3, 4)] == [date(2027, 3, 29), date(2027, 6, 28),
                                                               date(2027, 9, 27), date(2027, 12, 27)]
    assert reviews.current_quarter(date(2026, 12, 7)) == ("2027-Q1", date(2027, 3, 29))
    assert reviews.current_quarter(date(2027, 4, 2)) == ("2027-Q1", date(2027, 3, 29))     # within its 7 days
    assert reviews.current_quarter(date(2027, 4, 6)) == ("2027-Q2", date(2027, 6, 28))
    assert reviews.quarters_due(date(2027, 3, 28)) == []


async def _edp_bills(session, tmp_path):
    for i, (period, kwh, total) in enumerate((("2027-01", 420, 70.0), ("2027-02", 390, 66.0), ("2027-03", 300, 55.0))):
        d = Document(filename=f"edp-{period}.pdf", file_path=str(tmp_path / "bill.pdf"), content_hash=period,
                     source=DocumentSource.MANUAL, status=DocumentStatus.PROCESSED)
        session.add(d)
        session.commit()
        response = bill_response(total=total, consumption=kwh, period=period, invoice=f"EDP {i}", supplier="EDP Comercial")
        response["billing_period_end"] = f"{period}-{28 if period == '2027-02' else 31}"
        store_reading(session, d, UtilityType.ELECTRICITY, await read_bill(response, tmp_path), total)


@pytest.mark.asyncio
async def test_compute_gives_the_run_every_figure_and_names_what_is_missing(session, tmp_path, levels_not_binding):
    await _edp_bills(session, tmp_path)
    out = compute(session, {"offers": []}, date(2027, 3, 29))
    json.dumps(out)                                                     # what goes over SSH is plain JSON
    assert [b["period"] for b in out["bills"]] == ["2027-01", "2027-02", "2027-03"]
    assert (out["kwh"], out["cost"]) == (1110, 191.0)
    assert all(b["method_ok"] for b in out["bills"])
    names = [o["name"] for o in out["offers"]]
    assert names == ["EDP Eletricidade DD+FE - Digital (20% off for 12 months)",
                     "EDP Eletricidade DD+FE - Digital (20% off for 12 months), after the discount"]
    assert out["offers"][1]["total"] > out["offers"][0]["total"]
    assert out["vs_regulated"] == []                                    # EDP prints none and no ERSE prices were given
    assert out["problems"] == []


@pytest.mark.asyncio
async def test_an_offer_whose_prices_miss_its_ficha_is_left_out_and_said(session, tmp_path, levels_not_binding):
    await _edp_bills(session, tmp_path)
    bad = {"name": "Cheap Co", "supplier": "Cheap", "priced_on": "2027-03-01", "power_kva": 6.9,
           "discounted": {"per_day": 0.40, "per_kwh": {"single": 0.10}},
           "examples": [{"prices": "discounted", "kwh_month": 225, "total_month": 30.00}]}
    out = compute(session, {"offers": [bad]}, date(2027, 3, 29))
    assert "Cheap Co" not in [o["name"] for o in out["offers"]]
    assert "Cheap Co: for 225 kWh a month the ficha says €30.00, but its prices give €34.66." in out["problems"]


def _as(monkeypatch, email):
    monkeypatch.setattr("app.routers.dashboard.current_email", lambda request: email)
    monkeypatch.setattr("app.routers.electricity_review.current_email", lambda request: email)


def test_the_heads_up_stays_on_home_until_its_reader_says_they_have_gone_through_it(client, engine, monkeypatch):
    with Session(engine) as s:
        review = reviews.land(s, quarter="2027-Q1", due=date(2027, 3, 29), for_email=PEDRO.upper(),
                              summary="Three EDP bills this quarter; the 20% discount ends in December.",
                              deck_url="https://claude.ai/artifact/x", workbook_path="~/Documents/Electricity/e.xlsx")
        rid = review.id
        assert [f.kind for f in notices.current(s, date(2027, 3, 29))].count(notices.REVIEW_READY) == 1

    _as(monkeypatch, RUTE)
    assert "Electricity review, 2027-Q1" not in html.unescape(client.get("/").text)
    refused = client.post(f"/electricity-review/{rid}/done", follow_redirects=False)
    assert refused.status_code == 403 and "only they can say they have gone through it" in refused.text

    _as(monkeypatch, PEDRO)
    page = html.unescape(client.get("/").text)
    assert "Electricity review, 2027-Q1: ready to read" in page and "the 20% discount ends in December" in page
    assert "I've gone through it" in page and 'href="https://claude.ai/artifact/x"' in page
    assert client.post(f"/electricity-review/{rid}/done", follow_redirects=False).status_code == 303
    assert "Electricity review, 2027-Q1" not in html.unescape(client.get("/").text)
    with Session(engine) as s:
        review = s.get(ElectricityReview, rid)
        assert review.acknowledged_by == PEDRO and review.acknowledged_at is not None
        assert notices.REVIEW_READY not in [f.kind for f in notices.current(s, date(2027, 3, 30))]


def test_a_quarter_with_no_review_seven_days_on_shows_on_problems_and_landing_clears_it(session):
    assert reviews.missed(session, date(2027, 4, 5)) == []
    [(quarter, due)] = reviews.missed(session, date(2027, 4, 6))
    from app.problems import record_problem
    record_problem(session, area=reviews.AREA, ref=f"electricity-review:{quarter}",
                   problem=reviews.missed_problem(quarter, due))
    [entry] = session.exec(select(ProblemEntry)).all()
    assert entry.what == "The electricity review for 2027-Q1 has not landed."
    assert "due on 2027-03-29" in entry.why and "Scheduled tasks" in entry.next_step
    reviews.land(session, quarter="2027-Q1", due=due, summary="s", for_email=PEDRO)
    session.refresh(entry)
    assert entry.resolved_at is not None and reviews.missed(session, date(2027, 4, 6)) == []
