"""Electricity offers as dated data, each checked against its own ficha before it is used (PLAN step 18c, Q1).

An offer is read from its documents by Claude (judgment) and written as a JSON file: prices before VAT for our
contracted power, the discount and how long it lasts, the lock-in, the conditions, and the examples its ficha
normalizada prints (a month's price for a given use). Code then checks that the prices give those examples to the
cent; an offer whose prices do not is not used. The offer we are on is kept in `app/data/electricity_offers/`; the
quarterly run finds the others online in the same shape (`electricity_market.py`)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from app.services.electricity_review import Offer

OFFERS_DIR = Path(__file__).resolve().parent.parent / "data" / "electricity_offers"
DAYS_PER_MONTH = 30.4          # the month most fichas normalizadas use for their examples
MONTHS = (30.4, 30.0)          # some (Luzboa's, 2026-12-08) use a 30-day month; an example may match either
CENT = 0.01
VAT_TOLERANCE = 0.05           # euros: an example with VAT rounds each part its own way (PLAN step 18i)


@dataclass(frozen=True)
class Levy:
    per: str                   # "day", "kwh" or "month"
    price: float
    vat: float


@dataclass(frozen=True)
class TaxRules:
    """VAT and levies as our own latest bill applies them (PLAN step 18i): the kWh a day at the reduced rate, the
    two rates, the VAT on the power, and the levies. Read from the bill's lines, never typed by hand."""
    reduced_kwh_per_day: float
    reduced_rate: float
    normal_rate: float
    power_rate: float
    levies: tuple = ()
    from_bill: str = ""


def tax_rules(bills: list) -> Optional[TaxRules]:
    """From the latest bill whose kWh are split between two VAT rates (so the reduced allowance is known)."""
    from app.models.utility_reading import FEE, FIXED, LEVY
    for bill in reversed(bills):
        rates = sorted(r for r, kwh in bill.kwh_by_vat.items() if kwh)
        if len(rates) < 2 or not bill.days:
            continue
        power = [l.vat_rate for l in bill.lines if l.kind == FIXED and l.vat_rate is not None]
        if not power:
            continue
        levies = []
        for l in bill.lines:
            if l.kind not in (LEVY, FEE) or l.vat_rate is None:
                continue
            unit = (l.unit or "").lower()
            if unit.startswith(("dia", "day")) and l.unit_price:
                levies.append(Levy("day", l.unit_price, l.vat_rate))
            elif unit == "kwh" and l.unit_price:
                levies.append(Levy("kwh", l.unit_price, l.vat_rate))
            else:                                  # once a bill (DGEG's fee): a month's worth
                levies.append(Levy("month", round(l.amount * DAYS_PER_MONTH / bill.days, 4)
                                   if unit not in ("", "month", "mês", "mes") and bill.days else l.amount, l.vat_rate))
        return TaxRules(bill.kwh_by_vat[rates[0]] / bill.days, rates[0], rates[-1], power[0], tuple(levies), bill.period)
    return None


def example_month_with_vat(prices: dict, kwh_month: float, rules: TaxRules, off_peak_share: Optional[float] = None,
                           levies: bool = False, days: float = DAYS_PER_MONTH) -> float:
    """A ficha's month with VAT (and the levies, when `levies`), on our bill's rules: the reduced rate on the first
    kWh of the month (the daily allowance over 30.4 days), the normal rate on the rest, the power at its rate."""
    energy = example_month(prices, kwh_month, off_peak_share, days) - prices["per_day"] * days
    reduced_kwh = min(kwh_month, rules.reduced_kwh_per_day * days)
    by_rate: dict = {}

    def add(rate, amount):
        by_rate[rate] = by_rate.get(rate, 0.0) + amount
    add(rules.reduced_rate, energy * reduced_kwh / kwh_month if kwh_month else 0.0)
    add(rules.normal_rate, energy * (kwh_month - reduced_kwh) / kwh_month if kwh_month else 0.0)
    add(rules.power_rate, prices["per_day"] * days)
    if levies:
        for levy in rules.levies:
            add(levy.vat, levy.price * {"day": days, "kwh": kwh_month, "month": 1}[levy.per])
    return round(sum(v * (1 + r) for r, v in by_rate.items()), 2)


@dataclass
class OfferDoc:
    name: str
    supplier: str
    priced_on: date
    power_kva: float
    discounted: dict
    full: Optional[dict] = None
    discount_months: Optional[int] = None
    lock_in_months: int = 0
    url: Optional[str] = None
    documents: list = field(default_factory=list)
    conditions: list = field(default_factory=list)
    examples: list = field(default_factory=list)
    notes: str = ""
    started_on: Optional[str] = None     # yyyy-mm-dd we moved to this offer (the one we are on): the discount ends
                                         # discount_months later

    @classmethod
    def from_dict(cls, d: dict) -> "OfferDoc":
        d = dict(d)
        d["priced_on"] = date.fromisoformat(d["priced_on"])
        return cls(**d)

    def offer(self, prices: str = "discounted") -> Offer:
        p = self.discounted if prices == "discounted" else self.full
        if p is None:
            raise ValueError(f"{self.name} has no {prices} prices")
        label = self.name if prices == "discounted" or not self.discount_months else f"{self.name}, after the discount"
        return Offer(label, per_day=p["per_day"], per_kwh=dict(p["per_kwh"]))


def example_month(prices: dict, kwh_month: float, off_peak_share: Optional[float] = None,
                  days: float = DAYS_PER_MONTH) -> float:
    per_kwh = prices["per_kwh"]
    if "single" in per_kwh:
        energy = per_kwh["single"] * kwh_month
    else:
        if off_peak_share is None:
            raise ValueError("a two-rate example needs the off-peak share the ficha assumes")
        energy = kwh_month * (off_peak_share * per_kwh["off_peak"] + (1 - off_peak_share) * per_kwh["on_peak"])
    return round(energy + prices["per_day"] * days, 2)


def check(doc: OfferDoc, rules: Optional[TaxRules] = None) -> list[str]:
    """Plain sentences for each example the prices do not reproduce; empty when they all do. An offer with no
    example cannot be checked, and says so. An example with VAT included is checked on our bill's VAT and levy rules
    (`rules`), with or without the levies, as fichas differ on that (PLAN step 18i)."""
    if not doc.examples:
        return [f"{doc.name}: its ficha gives no example to check the prices against."]
    failures = []
    for ex in doc.examples:
        prices = doc.discounted if ex.get("prices", "discounted") == "discounted" else doc.full
        if prices is None:
            failures.append(f"{doc.name}: an example uses {ex['prices']} prices, which are not given.")
            continue
        if ex.get("vat_included"):
            if rules is None:
                failures.append(f"{doc.name}: its example for {ex['kwh_month']:g} kWh a month includes VAT, and no "
                                "bill of ours shows how VAT is applied, so it cannot be checked.")
                continue
            got = [example_month_with_vat(prices, ex["kwh_month"], rules, ex.get("off_peak_share"), levies=lv, days=d)
                   for d in MONTHS for lv in (False, True)]
            if min(abs(g - ex["total_month"]) for g in got) > VAT_TOLERANCE:
                failures.append(f"{doc.name}: for {ex['kwh_month']:g} kWh a month the ficha says "
                                f"€{ex['total_month']:.2f} with VAT, but its prices give €{got[0]:.2f} with VAT "
                                f"(€{got[1]:.2f} with the levies too), on the VAT of our bill of {rules.from_bill}.")
            continue
        options = [example_month(prices, ex["kwh_month"], ex.get("off_peak_share"), d) for d in MONTHS]
        got = options[0]
        if min(abs(g - ex["total_month"]) for g in options) > CENT:
            failures.append(f"{doc.name}: for {ex['kwh_month']:g} kWh a month the ficha says €{ex['total_month']:.2f}, "
                            f"but its prices give €{got:.2f}.")
    return failures


def load(path: Path) -> OfferDoc:
    return OfferDoc.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def ours() -> list[OfferDoc]:
    return [load(p) for p in sorted(OFFERS_DIR.glob("*.json"))]
