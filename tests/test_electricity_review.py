"""PLAN step 18b: the electricity review's figures as code, on bills built by the production reader (W3).

FA CO25/618 is the real Coopérnico bill (tests/fakes/utility_bills.py); the expected EDP figures were worked out by
hand from its lines and EDP Digital 20%'s published prices, the same way as the 2026-12-07 analysis."""

from datetime import date

import pytest

from app.models.document import Document, DocumentSource, DocumentStatus
from app.models.utility_reading import UtilityType
from app.services import electricity_review as er
from app.services.utility_store import store_reading
from tests.fakes.utility_bills import FA_CO25_618, bill_response, read_bill, second_run_only

EDP_SINGLE = er.Offer("EDP Digital 20% (first 12 months)", per_day=0.4624, per_kwh={"single": 0.1337})
EDP_TWO_RATE = er.Offer("EDP Digital bi-horária", per_day=0.6178, per_kwh={"on_peak": 0.1548, "off_peak": 0.0895})


async def _store(session, tmp_path, response, amount, name):
    d = Document(filename=name, file_path=str(tmp_path / "bill.pdf"), content_hash=name,
                 source=DocumentSource.MANUAL, status=DocumentStatus.PROCESSED)
    session.add(d)
    session.commit()
    return store_reading(session, d, UtilityType.ELECTRICITY, await read_bill(response, tmp_path), amount)


@pytest.mark.asyncio
async def test_fa_co25_618_figures_and_the_rebuild_gives_the_printed_total(session, tmp_path, levels_not_binding):
    await _store(session, tmp_path, FA_CO25_618, 257.76, "fa")
    [bill] = er.build(session, date(2025, 1, 10)).bills
    assert (bill.period, bill.kwh, bill.days) == ("2024-12", 893, 30)
    assert bill.kwh_by_vat == {0.06: 100, 0.23: 793}                  # the first 100 kWh at 6%, as printed
    assert bill.kwh_by_band == {"peak": 158, "mid": 344, "off_peak": 391}
    assert bill.off_peak_share == pytest.approx(391 / 893)
    assert (bill.rebuilt, bill.method_ok) == (257.76, True)
    assert bill.vat == pytest.approx(44.76, abs=0.01)
    assert (bill.power, bill.levies) == (10.30, 3.77)
    assert bill.per_day == pytest.approx(0.3433, abs=1e-4)


@pytest.mark.asyncio
async def test_repricing_keeps_the_levies_and_replaces_the_rest(session, tmp_path, levels_not_binding):
    await _store(session, tmp_path, FA_CO25_618, 257.76, "fa")
    [bill] = er.build(session, date(2025, 1, 10)).bills
    assert er.reprice(bill, EDP_SINGLE) == 165.81                      # VAT rounded per rate, as a bill does
    assert er.reprice(bill, EDP_TWO_RATE) == 163.44                    # at the bill's own 43.8% off-peak


@pytest.mark.asyncio
async def test_the_review_over_bills_names_gaps_held_bills_and_the_regulated_running_total(session, tmp_path,
                                                                                             levels_not_binding):
    july = bill_response(total=85.0, consumption=401, period="2026-07", invoice="A")
    july["vs_regulated"] = 4.10
    september = bill_response(total=60.0, consumption=280, period="2026-09", invoice="B")
    september["vs_regulated"] = -1.00
    await _store(session, tmp_path, july, 85.0, "a")
    await _store(session, tmp_path, september, 60.0, "b")
    await _store(session, tmp_path, second_run_only(FA_CO25_618), 257.76, "held")
    review = er.build(session, date(2026, 10, 5))
    assert [b.period for b in review.bills] == ["2026-07", "2026-09"] and review.held == 1
    assert [str(g) for g in review.gaps] == ["no bill from 2026-07-29 to 2026-08-31"]
    assert (review.kwh, review.cost) == (681, 145.0)
    assert review.vs_regulated_running() == [("2026-07", 4.10, 4.10), ("2026-09", -1.00, 3.10)]
    assert review.by_season() == {"summer": {"kwh": 401, "cost": 85.0, "bills": 1},
                                  "autumn": {"kwh": 280, "cost": 60.0, "bills": 1}}
    assert review.method_failures == []
    assert [str(g) for g in er.build(session, date(2026, 12, 1)).gaps][-1] == "no bill after 2026-09-28"


@pytest.mark.asyncio
async def test_a_two_rate_offer_on_bills_with_no_bands_uses_the_overall_share_or_says_why_not(session, tmp_path,
                                                                                               levels_not_binding):
    await _store(session, tmp_path, bill_response(total=85.0, consumption=401), 85.0, "a")
    review = er.build(session, date(2026, 8, 1))
    with pytest.raises(ValueError, match="no meter readings by band"):
        review.against(EDP_TWO_RATE)
    assert er.reprice(review.bills[0], EDP_TWO_RATE, off_peak_share=0.5) > 0


def test_break_even_off_peak_share():
    # 400 kWh over 30 days: single 0.1337×400 + 0.4624×30 = 67.35; two-rate equal at s where
    # (0.1548 − 0.0653 s)×400 + 0.6178×30 = 67.35
    assert er.break_even_off_peak(EDP_SINGLE, EDP_TWO_RATE, 400, 30) == pytest.approx(0.5015, abs=1e-3)


@pytest.mark.asyncio
async def test_the_regulated_figure_is_computed_day_by_day_and_checked_against_the_printed_one(session, tmp_path,
                                                                                                levels_not_binding):
    await _store(session, tmp_path, FA_CO25_618, 257.76, "fa")
    [bill] = er.build(session, date(2025, 1, 10)).bills
    # made-up regulated prices, changing on 2024-12-01: 5 days at the first, 25 at the second
    table = [er.DatedPrices(date(2024, 1, 1), date(2024, 11, 30), 0.30, {"single": 0.15}),
             er.DatedPrices(date(2024, 12, 1), None, 0.36, {"single": 0.18})]
    regulated = er.regulated_offer(bill, table)
    assert regulated.per_day == pytest.approx((5 * 0.30 + 25 * 0.36) / 30)
    assert regulated.per_kwh["single"] == pytest.approx((5 * 0.15 + 25 * 0.18) / 30)
    [check] = er.regulated_checks([bill], table)
    assert check.printed == 41.10 and check.computed == round(257.76 - er.reprice(bill, regulated), 2)
    assert check.ok is (abs(check.computed - 41.10) <= 0.50)
    with pytest.raises(ValueError, match="no regulated prices are known for 2024-11-26"):
        er.regulated_offer(bill, table[1:])
