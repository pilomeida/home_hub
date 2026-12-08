"""PLAN step 17: a utility bill split in two by a price change is read whole, and code checks the reading.

The AI copies every line, meter reading and total (the production reader, fed by the shared fake gateway); code
adds them up. Consumption is the sum of every consumption line; it must match the meter readings; the lines must
add up to the printed totals. A bill that fails waits on "Waiting for you" and stays off the Utilities page until
a person accepts it or asks for it to be read again."""

import copy
from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.document import Document, DocumentSource, DocumentStatus
from app.models.review import APPROVED, DISCARDED
from app.models.utility_reading import (
    CHECK_FAILED, CHECK_OK, UtilityBillLine, UtilityMeterReading, UtilityReading, UtilityType,
)
from app.services import review
from app.services.utility_store import shown, store_reading
from tests.fakes.utility_bills import FA_CO25_618, bill_response, read_bill, second_run_only


def _doc(session, tmp_path, name="fa-co25-618.pdf"):
    d = Document(filename=name, file_path=str(tmp_path / "bill.pdf"), content_hash=name,
                 source=DocumentSource.MANUAL, status=DocumentStatus.PROCESSED)
    session.add(d)
    session.commit()
    session.refresh(d)
    return d


@pytest.mark.asyncio
async def test_fa_co25_618_reads_893_kwh_across_both_runs_of_lines_and_passes_every_check(session, tmp_path, levels_not_binding):
    detail = await read_bill(FA_CO25_618, tmp_path)
    reading = store_reading(session, _doc(session, tmp_path), UtilityType.ELECTRICITY, detail, 257.76)
    assert reading.consumption_value == 893                       # not the 714 of the second run alone
    assert (reading.check_status, reading.check_reason) == (CHECK_OK, None)
    assert (reading.total_ex_vat, reading.total_printed, reading.vs_regulated) == (213.00, 257.76, 41.10)
    assert reading.vat_cost == pytest.approx(44.76)
    assert reading.energy_cost + reading.power_cost + reading.fees_taxes_cost == pytest.approx(213.00)
    lines = session.exec(select(UtilityBillLine).where(UtilityBillLine.reading_id == reading.id)).all()
    meters = session.exec(select(UtilityMeterReading).where(UtilityMeterReading.reading_id == reading.id)).all()
    assert len(lines) == 18 and len(meters) == 6
    assert {l.period_start for l in lines if l.kind == "consumption"} == {date(2024, 11, 26), date(2024, 12, 2)}
    assert shown(reading)


@pytest.mark.asyncio
async def test_a_section_subtotal_copied_as_a_line_is_set_aside(session, tmp_path, levels_not_binding):
    # the live re-read of 2026-12-08 copied "Consumo €196.08", the subtotal heading a section, as an 11th line
    response = copy.deepcopy(FA_CO25_618)
    response["lines"].insert(10, {"kind": "other", "description": "Consumo", "period_start": None, "period_end": None,
                                  "quantity": None, "unit": "kWh", "unit_price": None, "amount": 196.08, "vat_rate": None})
    reading = store_reading(session, _doc(session, tmp_path), UtilityType.ELECTRICITY,
                            await read_bill(response, tmp_path), 257.76)
    assert (reading.consumption_value, reading.check_status) == (893, CHECK_OK)
    lines = session.exec(select(UtilityBillLine).where(UtilityBillLine.reading_id == reading.id)).all()
    assert len(lines) == 18 and "Consumo" not in [l.description for l in lines]


@pytest.mark.asyncio
async def test_lines_that_are_not_exactly_the_excess_are_not_set_aside(session, tmp_path, levels_not_binding):
    response = copy.deepcopy(FA_CO25_618)
    for amount in (100.00, 50.00):
        response["lines"].append({"kind": "other", "description": "Consumo", "quantity": None, "unit": None,
                                  "unit_price": None, "amount": amount, "vat_rate": None})
    reading = store_reading(session, _doc(session, tmp_path), UtilityType.ELECTRICITY,
                            await read_bill(response, tmp_path), 257.76)
    assert reading.check_status == CHECK_FAILED and "€150.00 apart" in reading.check_reason


@pytest.mark.asyncio
async def test_a_bill_whose_lines_disagree_with_its_meter_readings_waits_for_a_person(session, tmp_path, levels_not_binding):
    detail = await read_bill(second_run_only(FA_CO25_618), tmp_path)
    reading = store_reading(session, _doc(session, tmp_path), UtilityType.ELECTRICITY, detail, 257.76)
    assert reading.check_status == CHECK_FAILED and not shown(reading)
    assert "714 kWh" in reading.check_reason and "893 kWh" in reading.check_reason
    assert "before VAT" in reading.check_reason                     # the missing run also breaks the totals
    [item] = [i for i in review.waiting(session) if i.kind == review.UTILITY_CHECK]
    assert item.title == "A bill doesn't add up (electricity): FA CO25/618"
    assert "not on the Utilities page yet" in item.why and "893 kWh" in item.why
    assert [o["label"] for o in review.options(item)] == ["Read it again", "It's right as read"]


@pytest.mark.asyncio
async def test_lines_that_do_not_add_up_to_the_printed_total_fail_with_the_gap(session, tmp_path, levels_not_binding):
    response = bill_response(total=85.0)
    response["total_ex_vat"] = round(response["total_ex_vat"] + 3.0, 2)
    detail = await read_bill(response, tmp_path)
    reading = store_reading(session, _doc(session, tmp_path, "b.pdf"), UtilityType.ELECTRICITY, detail, 85.0)
    assert reading.check_status == CHECK_FAILED
    assert "€3.00 apart" in reading.check_reason


@pytest.mark.asyncio
async def test_a_reading_with_no_lines_cannot_be_checked_and_is_held(session, tmp_path, levels_not_binding):
    detail = await read_bill({"period_label": "2026-07", "consumption_value": 401}, tmp_path)
    reading = store_reading(session, _doc(session, tmp_path, "c.pdf"), UtilityType.ELECTRICITY, detail, 85.0)
    assert reading.check_status == CHECK_FAILED and "No charge lines" in reading.check_reason


@pytest.mark.asyncio
async def test_it_is_right_as_read_puts_it_on_the_page_and_remembers_who(session, tmp_path, levels_not_binding):
    detail = await read_bill(second_run_only(FA_CO25_618), tmp_path)
    reading = store_reading(session, _doc(session, tmp_path), UtilityType.ELECTRICITY, detail, 257.76)
    [item] = [i for i in review.waiting(session) if i.kind == review.UTILITY_CHECK]
    done = review.decide(session, item.id, review.APPROVE, by="pedro@example.com")
    session.refresh(reading)
    assert done.status == APPROVED and reading.accepted_by == "pedro@example.com" and shown(reading)
    assert [i for i in review.waiting(session) if i.kind == review.UTILITY_CHECK] == []


@pytest.mark.asyncio
async def test_read_it_again_is_done_by_the_job_at_the_papers_level_and_closes_the_item(engine, session, tmp_path,
                                                                                     monkeypatch, levels_not_binding):
    detail = await read_bill(second_run_only(FA_CO25_618), tmp_path)
    reading = store_reading(session, _doc(session, tmp_path), UtilityType.ELECTRICITY, detail, 257.76)
    [item] = [i for i in review.waiting(session) if i.kind == review.UTILITY_CHECK]
    assert review.decide(session, item.id, review.READ_AGAIN, by="p@x").status == DISCARDED
    session.refresh(reading)
    assert reading.reread_requested and [i for i in review.waiting(session) if i.kind == review.UTILITY_CHECK] == []

    from app.jobs import registry
    from tests.fakes.fake_gateway import FakeGateway, gateway_text_result
    import json
    fake = FakeGateway([gateway_text_result(json.dumps(FA_CO25_618))])
    monkeypatch.setattr("app.services.extraction.get_gateway", lambda: fake)
    outcome = await registry.JOBS["utility_rereads"].run(session, "manual")
    assert outcome.outcome == "ok" and "1 utility bill(s) read again; 0 still" in outcome.summary
    session.refresh(reading)
    assert (reading.consumption_value, reading.check_status, reading.reread_requested) == (893, CHECK_OK, False)
    assert len(session.exec(select(UtilityBillLine).where(UtilityBillLine.reading_id == reading.id)).all()) == 18
    assert len(fake.requests) == 1


def test_the_utilities_page_hides_a_held_bill_and_says_where_it_waits(client, engine, tmp_path):
    with Session(engine) as s:
        d = _doc(s, tmp_path, "held.pdf")
        s.add(UtilityReading(document_id=d.id, utility_type=UtilityType.ELECTRICITY, period_label="2024-12",
                             consumption_value=714.0, consumption_unit="kWh", cost_total=257.76,
                             check_status=CHECK_FAILED, check_reason="The consumption lines add up to 714 kWh, but "
                                                                     "the meter readings printed on the bill give 893 kWh."))
        s.commit()
    import html
    page = html.unescape(client.get("/financials/utilities/electricity").text)
    assert "1 bill isn't shown yet" in page and 'href="/waiting?area=money"' in page and "714" not in page


@pytest.mark.asyncio
async def test_withdrawing_the_paper_removes_its_lines_and_meter_readings_too(session, tmp_path, levels_not_binding):
    from app.categories.financials.handler import FinancialsHandler
    document = _doc(session, tmp_path)
    detail = await read_bill(FA_CO25_618, tmp_path)
    store_reading(session, document, UtilityType.ELECTRICITY, detail, 257.76)
    await FinancialsHandler().withdraw(session, document)
    session.commit()
    assert session.exec(select(UtilityReading)).all() == []
    assert session.exec(select(UtilityBillLine)).all() == [] and session.exec(select(UtilityMeterReading)).all() == []
