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
DAYS_PER_MONTH = 30.4          # the month the fichas normalizadas use for their examples
CENT = 0.01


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


def example_month(prices: dict, kwh_month: float, off_peak_share: Optional[float] = None) -> float:
    per_kwh = prices["per_kwh"]
    if "single" in per_kwh:
        energy = per_kwh["single"] * kwh_month
    else:
        if off_peak_share is None:
            raise ValueError("a two-rate example needs the off-peak share the ficha assumes")
        energy = kwh_month * (off_peak_share * per_kwh["off_peak"] + (1 - off_peak_share) * per_kwh["on_peak"])
    return round(energy + prices["per_day"] * DAYS_PER_MONTH, 2)


def check(doc: OfferDoc) -> list[str]:
    """Plain sentences for each example the prices do not reproduce; empty when they all do. An offer with no
    example cannot be checked, and says so."""
    if not doc.examples:
        return [f"{doc.name}: its ficha gives no example to check the prices against."]
    failures = []
    for ex in doc.examples:
        prices = doc.discounted if ex.get("prices", "discounted") == "discounted" else doc.full
        if prices is None:
            failures.append(f"{doc.name}: an example uses {ex['prices']} prices, which are not given.")
            continue
        got = example_month(prices, ex["kwh_month"], ex.get("off_peak_share"))
        if abs(got - ex["total_month"]) > CENT:
            failures.append(f"{doc.name}: for {ex['kwh_month']:g} kWh a month the ficha says €{ex['total_month']:.2f}, "
                            f"but its prices give €{got:.2f}.")
    return failures


def load(path: Path) -> OfferDoc:
    return OfferDoc.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def ours() -> list[OfferDoc]:
    return [load(p) for p in sorted(OFFERS_DIR.glob("*.json"))]
