"""The electricity review's figures, as code (PLAN step 18b): what the 2026-12-07 analysis computed by hand, from the
bills' stored lines and meter readings (step 17/18a), so a quarterly run gets the same figures every time (Q10).

- Per bill: kWh (split by VAT rate, as the bill splits it), days, each part of the bill, price per kWh and per day,
  the social discount, kWh by band from the meter readings, and the bill rebuilt from its lines, which must give the
  printed total to the cent (the "method check": the same rebuild then prices the bill at another supplier).
- Re-pricing: a bill at another offer's prices keeps the lines that do not depend on the supplier (social discount,
  levies: `SUPPLIER_INDEPENDENT`) and replaces the rest with the offer's price per kWh (per band for a two-rate offer)
  and per day, on the bill's own kWh, VAT split and days.
- Over the bills: totals, by season and by month, the off-peak share, the running total against the regulated
  tariff, the bills that are missing, and the break-even off-peak share between a single-rate and a two-rate offer.

Only readings shown on Utilities are used (checked fine, or accepted by a person)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from sqlmodel import Session, select

from app.models.utility_reading import (
    CONSUMPTION, CONSUMPTION_CHARGE, FEE, FIXED, LEVY, NETWORK, NETWORK_FIXED, OTHER, SOCIAL_DISCOUNT,
    SUPPLIER_INDEPENDENT, UtilityBillLine, UtilityMeterReading, UtilityReading, UtilityType,
)
from app.services.utility_check import meter_consumption
from app.services.utility_store import shown

TIME_UNITS = ("day", "days", "dia", "dias")
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}
CENT = 0.05            # euros: the rebuild must give the printed total within this (each line is rounded to the cent)


@dataclass(frozen=True)
class Offer:
    """An offer's prices before VAT. `per_kwh` holds "single" for a single-rate offer, or "off_peak" and "on_peak"
    (fora de vazio) for a two-rate one."""
    name: str
    per_day: float
    per_kwh: dict
    power_vat: float = 0.23

    @property
    def two_rate(self) -> bool:
        return "off_peak" in self.per_kwh


@dataclass
class BillFigures:
    reading_id: int
    period: str                      # yyyy-mm of the bill's end
    start: Optional[date]
    end: Optional[date]
    supplier: Optional[str]
    kwh: float
    kwh_by_vat: dict                 # VAT rate -> kWh, as the bill splits it
    days: float
    energy: float                    # the supplier's price per kWh
    networks: float                  # network access, per kWh and fixed
    other_per_kwh: float             # regulation, system costs, social tariff funding
    power: float                     # contracted power (supplier's or all-in)
    social_discount: float           # negative
    levies: float                    # audiovisual contribution, DGEG, excise tax, fees
    vat: float
    total: float                     # as recorded for the bill
    rebuilt: float                   # the bill rebuilt from its lines, VAT included
    vs_regulated: Optional[float]
    kwh_by_band: dict = field(default_factory=dict)   # peak / mid / off_peak from the meter readings, when printed
    lines: list = field(default_factory=list, repr=False)

    @property
    def method_ok(self) -> bool:
        return abs(self.rebuilt - self.total) <= CENT

    @property
    def per_kwh(self) -> Optional[float]:
        """What one more kWh costs before VAT: the supplier's energy, the networks' per-kWh part and the other
        per-kWh charges, over the kWh."""
        per_unit = sum(l.amount for l in self.lines if l.kind in (CONSUMPTION, NETWORK, CONSUMPTION_CHARGE))
        return round(per_unit / self.kwh, 4) if self.kwh else None

    @property
    def per_day(self) -> Optional[float]:
        return round(self.power / self.days, 4) if self.days else None

    @property
    def off_peak_share(self) -> Optional[float]:
        banded = sum(self.kwh_by_band.values())
        return self.kwh_by_band.get("off_peak", 0.0) / banded if banded else None


def _with_vat(amounts_by_rate: dict) -> float:
    """As a bill does it: the VAT of each rate rounded to the cent, then added."""
    return sum(round(v, 2) + round(v * r, 2) for r, v in amounts_by_rate.items())


def _by_band(meters) -> dict:
    out = {}
    for band in ("peak", "mid", "off_peak"):
        rows = [m for m in meters if m.band == band]
        used = meter_consumption(rows)
        if used is not None:
            out[band] = used
    return out


def bill_figures(reading: UtilityReading, lines: list, meters: list) -> BillFigures:
    def total(kinds) -> float:
        return round(sum(l.amount for l in lines if l.kind in kinds), 2)

    kwh_by_vat: dict = defaultdict(float)
    for l in lines:
        if l.kind == CONSUMPTION and l.quantity is not None:
            kwh_by_vat[l.vat_rate or 0.0] += l.quantity
    days = sum(l.quantity or 0 for l in lines if l.kind == FIXED and (l.unit or "").lower() in TIME_UNITS)
    if not days and reading.billing_period_start and reading.billing_period_end:
        days = (reading.billing_period_end - reading.billing_period_start).days + 1
    by_rate: dict = defaultdict(float)
    for l in lines:
        by_rate[l.vat_rate or 0.0] += l.amount
    end = reading.billing_period_end
    return BillFigures(
        reading_id=reading.id, period=end.strftime("%Y-%m") if end else reading.period_label,
        start=reading.billing_period_start, end=end, supplier=reading.supplier,
        kwh=round(sum(kwh_by_vat.values()), 3), kwh_by_vat=dict(kwh_by_vat), days=days,
        energy=total((CONSUMPTION,)), networks=total((NETWORK, NETWORK_FIXED)), other_per_kwh=total((CONSUMPTION_CHARGE,)),
        power=total((FIXED,)), social_discount=total((SOCIAL_DISCOUNT,)), levies=total((LEVY, FEE, OTHER)),
        vat=round(sum(round(v * r, 2) for r, v in by_rate.items()), 2), total=reading.cost_total,
        rebuilt=round(_with_vat(by_rate), 2), vs_regulated=reading.vs_regulated, kwh_by_band=_by_band(meters),
        lines=list(lines))


def reprice(bill: BillFigures, offer: Offer, off_peak_share: Optional[float] = None) -> float:
    """The bill at the offer's prices, VAT included: the supplier-independent lines kept, the rest replaced. A
    two-rate offer needs the off-peak share (the bill's own from its meter readings, else the one given)."""
    by_rate: dict = defaultdict(float)
    for l in bill.lines:
        if l.kind in SUPPLIER_INDEPENDENT:
            by_rate[l.vat_rate or 0.0] += l.amount
    if offer.two_rate:
        share = bill.off_peak_share if bill.off_peak_share is not None else off_peak_share
        if share is None:
            raise ValueError(f"the bill of {bill.period} has no meter readings by band, and no off-peak share was given")
        price = share * offer.per_kwh["off_peak"] + (1 - share) * offer.per_kwh["on_peak"]
    else:
        price = offer.per_kwh["single"]
    for rate, kwh in bill.kwh_by_vat.items():
        by_rate[rate] += price * kwh
    by_rate[offer.power_vat] += offer.per_day * bill.days
    return round(_with_vat(by_rate), 2)


def break_even_off_peak(single: Offer, two_rate: Offer, kwh: float, days: float) -> Optional[float]:
    """The off-peak share above which the two-rate offer costs less than the single-rate one, for this use
    (VAT left out: it applies to both alike)."""
    on, off = two_rate.per_kwh["on_peak"], two_rate.per_kwh["off_peak"]
    if on == off or not kwh:
        return None
    return ((on - single.per_kwh["single"]) * kwh + (two_rate.per_day - single.per_day) * days) / ((on - off) * kwh)


@dataclass(frozen=True)
class DatedPrices:
    """Regulated prices (ERSE, for our contracted power, before VAT) from `start` to `end` (inclusive; None = still
    in force). `per_kwh` as in Offer."""
    start: date
    end: Optional[date]
    per_day: float
    per_kwh: dict


def regulated_offer(bill: BillFigures, table: list) -> Offer:
    """The regulated tariff over the bill's days: each day at the prices in force that day, use spread evenly."""
    if not (bill.start and bill.end):
        raise ValueError(f"the bill of {bill.period} has no billing period")
    days = [bill.start + timedelta(days=i) for i in range((bill.end - bill.start).days + 1)]
    picked = []
    for day in days:
        row = next((t for t in table if t.start <= day and (t.end is None or day <= t.end)), None)
        if row is None:
            raise ValueError(f"no regulated prices are known for {day.isoformat()}")
        picked.append(row)
    n = len(picked)
    keys = picked[0].per_kwh.keys()
    return Offer("Regulated tariff", per_day=sum(p.per_day for p in picked) / n,
                 per_kwh={k: sum(p.per_kwh[k] for p in picked) / n for k in keys})


@dataclass
class RegulatedCheck:
    period: str
    printed: float                   # what the bill says it cost above (+) or below (−) the regulated tariff
    computed: float

    @property
    def ok(self) -> bool:
        return abs(self.printed - self.computed) <= REGULATED_TOLERANCE


REGULATED_TOLERANCE = 0.50       # euros a bill: the supplier's own computation rounds and spreads days its own way


def regulated_checks(bills: list, table: list) -> list[RegulatedCheck]:
    """For each bill that prints its difference to the regulated tariff: that figure against ours (Q2). Ours is used
    for bills that print none only when every check here is ok."""
    out = []
    for b in bills:
        if b.vs_regulated is not None:
            out.append(RegulatedCheck(b.period, b.vs_regulated, round(b.total - reprice(b, regulated_offer(b, table)), 2)))
    return out


@dataclass
class Gap:
    after: Optional[date]
    before: Optional[date]

    def __str__(self) -> str:
        if self.before is None:
            return f"no bill after {self.after.isoformat()}"
        return f"no bill from {(self.after + timedelta(days=1)).isoformat()} to {(self.before - timedelta(days=1)).isoformat()}"


@dataclass
class Review:
    bills: list
    held: int                        # bills left out because their checks failed and nobody accepted them
    gaps: list
    unread: int = 0                  # bills read before step 17, with no lines yet: read them again first

    @property
    def kwh(self) -> float:
        return round(sum(b.kwh for b in self.bills), 1)

    @property
    def cost(self) -> float:
        return round(sum(b.total for b in self.bills), 2)

    @property
    def days(self) -> float:
        return sum(b.days for b in self.bills)

    @property
    def social_discount(self) -> float:
        return round(sum(b.social_discount for b in self.bills), 2)

    @property
    def off_peak_share(self) -> Optional[float]:
        banded = [b for b in self.bills if b.kwh_by_band]
        total = sum(sum(b.kwh_by_band.values()) for b in banded)
        return sum(b.kwh_by_band.get("off_peak", 0.0) for b in banded) / total if total else None

    @property
    def method_failures(self) -> list:
        return [b for b in self.bills if not b.method_ok]

    def vs_regulated_running(self) -> list[tuple[str, float, float]]:
        """(period, this bill, running total) for each bill that prints its difference to the regulated tariff."""
        out, running = [], 0.0
        for b in self.bills:
            if b.vs_regulated is not None:
                running += b.vs_regulated
                out.append((b.period, b.vs_regulated, round(running, 2)))
        return out

    def by_season(self) -> dict:
        out: dict = defaultdict(lambda: {"kwh": 0.0, "cost": 0.0, "bills": 0})
        for b in self.bills:
            s = out[SEASONS[int(b.period[5:7])]]
            s["kwh"] += b.kwh
            s["cost"] += b.total
            s["bills"] += 1
        return dict(out)

    def against(self, offer: Offer) -> tuple[float, float]:
        """(what the bills cost at the offer's prices, what they cost as paid)."""
        share = self.off_peak_share
        return round(sum(reprice(b, offer, share) for b in self.bills), 2), self.cost


def gaps(bills: list, today: date, max_age_days: int = 45) -> list[Gap]:
    out = []
    dated = [b for b in bills if b.start and b.end]
    for prev, nxt in zip(dated, dated[1:]):
        if (nxt.start - prev.end).days > 1:
            out.append(Gap(prev.end, nxt.start))
    if dated and (today - dated[-1].end).days > max_age_days:
        out.append(Gap(dated[-1].end, None))
    return out


def build(session: Session, today: date, since: Optional[date] = None) -> Review:
    readings = session.exec(select(UtilityReading).where(UtilityReading.utility_type == UtilityType.ELECTRICITY)).all()
    if since:
        readings = [r for r in readings if (r.billing_period_end or date.max) >= since]
    held = sum(1 for r in readings if not shown(r))
    bills, unread = [], 0
    for r in readings:
        if not shown(r):
            continue
        lines = session.exec(select(UtilityBillLine).where(UtilityBillLine.reading_id == r.id)
                             .order_by(UtilityBillLine.position)).all()
        if not lines:
            unread += 1              # read before step 17: no lines to add up; read it again first
            continue
        meters = session.exec(select(UtilityMeterReading).where(UtilityMeterReading.reading_id == r.id)).all()
        bills.append(bill_figures(r, lines, meters))
    bills.sort(key=lambda b: (b.end or date.min, b.reading_id))
    return Review(bills, held, gaps(bills, today), unread)
