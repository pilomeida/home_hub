"""PLAN step 18c: an offer's prices must reproduce its own ficha's examples before they are used."""

import pytest

from app.services import electricity_offers as eo


def test_edp_digital_20_reproduces_its_ficha_to_the_cent():
    [edp] = eo.ours()
    assert eo.check(edp) == []
    assert edp.offer().per_kwh == {"single": 0.1337} and edp.offer("full").per_day == 0.578
    assert (edp.discount_months, edp.lock_in_months) == (12, 0)


def test_a_mistyped_price_is_caught_with_both_figures():
    [edp] = eo.ours()
    edp.discounted = {"per_day": 0.4624, "per_kwh": {"single": 0.1373}}
    failures = eo.check(edp)
    assert len(failures) == 2
    assert "for 225 kWh a month the ficha says €44.14, but its prices give €44.95." in failures[1]


def test_an_offer_with_no_example_cannot_be_checked():
    doc = eo.OfferDoc.from_dict({"name": "X", "supplier": "Y", "priced_on": "2027-03-01", "power_kva": 6.9,
                                 "discounted": {"per_day": 0.5, "per_kwh": {"single": 0.15}}})
    assert eo.check(doc) == ["X: its ficha gives no example to check the prices against."]


def test_a_two_rate_example_needs_its_off_peak_share():
    prices = {"per_day": 0.6178, "per_kwh": {"on_peak": 0.1548, "off_peak": 0.0895}}
    assert eo.example_month(prices, 225, 0.4) == round(225 * (0.4 * 0.0895 + 0.6 * 0.1548) + 0.6178 * 30.4, 2)
    with pytest.raises(ValueError, match="off-peak share"):
        eo.example_month(prices, 225)


# --- PLAN step 18i: examples printed with VAT, checked on our own bill's VAT and levies ------------------------------

async def _rules(session, tmp_path):
    from datetime import date

    from app.models.document import Document, DocumentSource, DocumentStatus
    from app.models.utility_reading import UtilityType
    from app.services import electricity_review as er
    from app.services.utility_store import store_reading
    from tests.fakes.utility_bills import FA_CO25_618, read_bill
    d = Document(filename="fa.pdf", file_path=str(tmp_path / "fa.pdf"), content_hash="fa",
                 source=DocumentSource.MANUAL, status=DocumentStatus.PROCESSED)
    session.add(d)
    session.commit()
    store_reading(session, d, UtilityType.ELECTRICITY, await read_bill(FA_CO25_618, tmp_path), 257.76)
    return eo.tax_rules(er.build(session, date(2025, 1, 10)).bills)


def _offer(*examples):
    return eo.OfferDoc.from_dict({"name": "Sol Casa", "supplier": "Sol", "priced_on": "2027-01-01", "power_kva": 6.9,
                                  "discounted": {"per_day": 0.40, "per_kwh": {"single": 0.12}},
                                  "examples": list(examples)})


@pytest.mark.asyncio
async def test_the_vat_rules_come_from_our_own_bill(session, tmp_path, levels_not_binding):
    rules = await _rules(session, tmp_path)
    assert rules.reduced_kwh_per_day == pytest.approx(100 / 30)        # 100 kWh at 6% over the bill's 30 days
    assert (rules.reduced_rate, rules.normal_rate, rules.power_rate, rules.from_bill) == (0.06, 0.23, 0.23, "2024-12")
    assert set(rules.levies) == {eo.Levy("day", 0.093634, 0.06), eo.Levy("kwh", 0.001, 0.23), eo.Levy("month", 0.07, 0.23)}


@pytest.mark.asyncio
async def test_an_example_with_vat_is_checked_with_or_without_the_levies(session, tmp_path, levels_not_binding):
    rules = await _rules(session, tmp_path)
    # 225 kWh at €0.12 = €27.00, of which 101.33 kWh (100 a 30 days, over 30.4) at 6%: €12.16 at 6%, €14.84 at 23%;
    # power 0.40 × 30.4 = €12.16 at 23% → €46.10. Levies: 2.85 at 6%, 0.23 and 0.07 at 23% → €49.48.
    assert eo.example_month_with_vat(_offer().discounted, 225, rules) == 46.10
    assert eo.example_month_with_vat(_offer().discounted, 225, rules, levies=True) == 49.48
    for printed in (46.10, 49.48, 46.14):
        assert eo.check(_offer({"kwh_month": 225, "total_month": printed, "vat_included": True}), rules) == []
    [failure] = eo.check(_offer({"kwh_month": 225, "total_month": 47.00, "vat_included": True}), rules)
    assert failure == ("Sol Casa: for 225 kWh a month the ficha says €47.00 with VAT, but its prices give €46.10 with "
                       "VAT (€49.48 with the levies too), on the VAT of our bill of 2024-12.")
    [failure] = eo.check(_offer({"kwh_month": 225, "total_month": 46.10, "vat_included": True}))
    assert "includes VAT, and no bill of ours shows how VAT is applied" in failure


def test_an_example_on_a_30_day_month_also_matches():
    # Luzboa's ficha (2026-12-08): 0.12 × 100 + 0.40 × 30 = 24.00 (24.16 on a 30.4-day month)
    assert eo.check(_offer({"kwh_month": 100, "total_month": 24.00})) == []
    assert eo.check(_offer({"kwh_month": 100, "total_month": 24.16})) == []
    assert eo.check(_offer({"kwh_month": 100, "total_month": 24.08})) != []
