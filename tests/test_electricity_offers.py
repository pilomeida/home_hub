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
