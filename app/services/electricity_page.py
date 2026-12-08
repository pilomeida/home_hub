"""What the electricity review page shows (PLAN step 18h), worked out from the stored figures only, in the order of
the 2026-12-07 deck: the headline, the bills over time, the seasons, where the money goes, the social tariff, the
price, against the regulated tariff, what is ahead, the options, single- against two-rate, and the caveats with the
sources. Nothing here is typed by hand: each number comes from `electricity_quarter.compute`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from markupsafe import Markup

from app.ui import charts

SEASON_ORDER = ("winter", "spring", "summer", "autumn")
PARTS = (("energy", "Energy"), ("networks", "Networks"), ("power", "Power (a day)"), ("other_per_kwh", "Other per kWh"),
         ("levies", "Levies"), ("vat", "VAT"), ("social_discount", "Social tariff discount"))


@dataclass
class Page:
    empty: bool
    alerts: list = field(default_factory=list)
    kwh_chart: Optional[Markup] = None
    cost_chart: Optional[Markup] = None
    bills: list = field(default_factory=list)
    seasons: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    social: Optional[dict] = None
    price: Optional[dict] = None
    regulated: list = field(default_factory=list)
    regulated_note: str = ""
    ahead: str = ""
    offers: list = field(default_factory=list)
    two_rate: str = ""
    caveats: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    kwh: float = 0.0
    cost: float = 0.0
    years: float = 1.0


def _kwh(v: float) -> str:
    return f"{v:,.0f} kWh"


def page(f: dict) -> Page:
    bills = f.get("bills") or []
    if not bills:
        return Page(True, alerts=f.get("alerts", []), caveats=f.get("problems", []))
    years = max(f["days"], 1) / 365
    p = Page(False, alerts=f.get("alerts", []), kwh=f["kwh"], cost=f["cost"], years=years, bills=bills)
    p.kwh_chart = charts.columns([charts.Item(b["period"], b["kwh"]) for b in bills], fmt=_kwh, w=560)
    p.cost_chart = charts.columns([charts.Item(b["period"], b["total"]) for b in bills], w=560)
    seasons = f.get("by_season") or {}
    p.seasons = [{"name": s, **seasons[s], "per_bill": seasons[s]["cost"] / seasons[s]["bills"]}
                 for s in SEASON_ORDER if s in seasons]
    p.parts = [{"label": label, "amount": round(sum(b.get(key) or 0 for b in bills), 2),
                "share": sum(b.get(key) or 0 for b in bills) / f["cost"] if f["cost"] else 0}
               for key, label in PARTS]
    discounted = [b for b in bills if (b.get("social_discount") or 0) < 0]
    p.social = {"total": f["social_discount"], "bills": len(discounted), "of": len(bills),
                "on_last": (bills[-1].get("social_discount") or 0) < 0}
    priced = [b for b in bills if b.get("per_kwh")]
    if priced:
        last = priced[-1]
        p.price = {"per_kwh": last["per_kwh"], "per_day": last["per_day"], "period": last["period"],
                   "average_per_kwh": sum(b["total"] for b in bills) / f["kwh"] if f["kwh"] else None}
    p.regulated = f.get("vs_regulated") or []
    checks = f.get("regulated_checks") or []
    if checks:
        ok = sum(1 for c in checks if c["ok"])
        p.regulated_note = (f"Our figure from ERSE's prices was checked against {len(checks)} bill(s) that print their "
                            f"own; {ok} agree within €0.50.")
    end = f.get("discount_end")
    if end and end.get("ends_on"):
        full = next((o for o in f["offers"] if o["ours"] and o["after_discount"]), None)
        now = next((o for o in f["offers"] if o["ours"] and not o["after_discount"]), None)
        p.ahead = (f"The {end['months']}-month discount on {end['offer']} ends on {end['ends_on']}."
                   + (f" At full price the same bills would have cost €{full['total']:,.2f}, against €{now['total']:,.2f} "
                      f"with the discount: about €{(full['total'] - now['total']) / years:,.2f} more a year."
                      if full and now else ""))
    elif end:
        p.ahead = (f"The discount on {end['offer']} lasts {end['months']} months from the day we moved; the Hub does "
                   "not know that day yet, so it cannot say when it ends.")
    for o in f.get("offers") or []:
        p.offers.append({**o, "vs_paid": round(f["cost"] - o["total"], 2),
                         "a_year": round((f["cost"] - o["total"]) / years, 2)})
    share, be = f.get("off_peak_share"), f.get("break_even")
    if be and share is not None and be.get("share") is not None:
        better = "two-rate" if share >= be["share"] else "single-rate"
        p.two_rate = (f"We use {share:.1%} of our electricity off-peak. {be['two_rate']} beats {be['single']} only above "
                      f"{be['share']:.1%}, so {better} is the cheaper kind for us.")
    elif share is None:
        p.two_rate = "The bills used do not show the meter by time of day, so single- against two-rate cannot be compared."
    p.caveats = list(f.get("problems") or [])
    p.caveats.append("Offers are priced on our own past bills: the same kWh and days, with the social tariff discount "
                     "and the levies kept as billed. Future use and prices will differ.")
    p.sources = [(o["name"], o["url"]) for o in f.get("offers") or [] if o.get("url") and not o["after_discount"]]
    if f.get("regulated_url"):
        p.sources.append(("ERSE, regulated prices", f["regulated_url"]))
    return p
