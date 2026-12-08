"""The checks on a utility bill's reading (PLAN step 17, Q1 and Q2): the AI copies the lines, code adds them up.

- Consumption is the sum of every consumption line, across all sub-periods (a bill split by a mid-period price
  change has two runs of lines; both count).
- It must match the meter readings the bill prints (last minus first, per band, summed).
- The lines must add up to the printed total before VAT; each VAT rate's lines times the rate to the printed VAT;
  total before VAT plus VAT to the printed total; the printed total to the bill's amount; and each line's quantity
  times its price to its amount.

A failure is said in plain words (what, by how much); the caller sends the reading to "Waiting for you"."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.models.utility_reading import (
    CONSUMPTION, CONSUMPTION_CHARGE, FEE, FIXED, LEVY, NETWORK, NETWORK_FIXED, OTHER, SOCIAL_DISCOUNT,
)

PER_UNIT_KINDS = (CONSUMPTION, NETWORK, CONSUMPTION_CHARGE)
FIXED_KINDS = (FIXED, NETWORK_FIXED)
TIME_UNITS = ("day", "days", "dia", "dias", "month", "months", "mês", "meses")
MONEY_TOLERANCE = 0.05           # euros: printed amounts are each rounded to the cent


@dataclass
class CheckResult:
    consumption: Optional[float]
    energy_cost: Optional[float]
    power_cost: Optional[float]
    fees_taxes_cost: Optional[float]
    vat_cost: Optional[float]
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    @property
    def reason(self) -> Optional[str]:
        return " ".join(self.failures) if self.failures else None


def _eur(v: float) -> str:
    return f"€{v:,.2f}"


def _num(v: float) -> str:
    return f"{v:,.0f}" if abs(v - round(v)) < 0.05 else f"{v:,.2f}"


def _is_time_unit(unit: Optional[str]) -> bool:
    return (unit or "").strip().lower() in TIME_UNITS


def meter_consumption(meters) -> Optional[float]:
    """Last minus first reading per band, summed over bands; None when no band has two readings. Where the bill
    prints both a single total and per-band readings, the bands are used."""
    by_band: dict[str, list] = {}
    for m in meters:
        by_band.setdefault(m.band, []).append(m)
    bands = {b: rows for b, rows in by_band.items() if b != "single"} or by_band
    total, any_band = 0.0, False
    for rows in bands.values():
        rows = sorted(rows, key=lambda m: m.read_on)
        if len(rows) >= 2 and rows[-1].read_on > rows[0].read_on:
            total += rows[-1].value - rows[0].value
            any_band = True
    return round(total, 3) if any_band else None


def set_aside_subtotal(lines, total_ex_vat: Optional[float]) -> tuple[list, Optional[object]]:
    """A section's subtotal copied as if it were a charge (e.g. "Consumo €196.08" over the energy and network lines):
    a line with no VAT rate and no quantity whose amount is exactly what the lines come to above the printed total
    before VAT. Only one such line, and only then, is set aside (Q1: code decides, from the bill's own total)."""
    if total_ex_vat is None or not lines:
        return list(lines), None
    over = round(sum(l.amount for l in lines) - total_ex_vat, 2)
    if over <= MONEY_TOLERANCE:
        return list(lines), None
    found = [l for l in lines if l.vat_rate is None and l.quantity is None and abs(l.amount - over) <= MONEY_TOLERANCE]
    if len(found) != 1:
        return list(lines), None
    return [l for l in lines if l is not found[0]], found[0]


def check_reading(lines, meters, *, total_ex_vat: Optional[float], vat: dict, total: Optional[float],
                  bill_amount: Optional[float], unit: str = "kWh") -> CheckResult:
    failures: list[str] = []
    if not lines:
        return CheckResult(None, None, None, None, None,
                           ["No charge lines were read from the bill, so nothing could be added up."])

    consumption_lines = [l for l in lines if l.kind == CONSUMPTION and l.quantity is not None]
    consumption = round(sum(l.quantity for l in consumption_lines), 3) if consumption_lines else None

    metered = meter_consumption(meters)
    if consumption is not None and metered is not None:
        if abs(consumption - metered) > max(1.0, 0.005 * metered):
            failures.append(f"The consumption lines add up to {_num(consumption)} {unit}, but the meter readings "
                            f"printed on the bill give {_num(metered)} {unit}.")
    elif consumption is None and metered is not None:
        failures.append(f"No consumption line was read, but the meter readings give {_num(metered)} {unit}.")

    lines_sum = round(sum(l.amount for l in lines), 2)
    if total_ex_vat is not None and abs(lines_sum - total_ex_vat) > MONEY_TOLERANCE:
        failures.append(f"The lines add up to {_eur(lines_sum)} before VAT, but the bill's total before VAT is "
                        f"{_eur(total_ex_vat)} ({_eur(abs(lines_sum - total_ex_vat))} apart).")

    for rate, printed in sorted(vat.items()):
        base = sum(l.amount for l in lines if l.vat_rate is not None and abs(l.vat_rate - rate) < 1e-6)
        if abs(base * rate - printed) > MONEY_TOLERANCE:
            failures.append(f"The lines at {rate:.0%} VAT come to {_eur(base * rate)} of VAT, but the bill prints "
                            f"{_eur(printed)}.")

    vat_total = round(sum(vat.values()), 2) if vat else None
    if total_ex_vat is not None and vat_total is not None and total is not None \
            and abs(total_ex_vat + vat_total - total) > MONEY_TOLERANCE:
        failures.append(f"The total before VAT ({_eur(total_ex_vat)}) plus VAT ({_eur(vat_total)}) is not the "
                        f"bill's total ({_eur(total)}).")
    if total is not None and bill_amount is not None and abs(total - bill_amount) > MONEY_TOLERANCE:
        failures.append(f"The bill's printed total ({_eur(total)}) is not the amount recorded for it "
                        f"({_eur(bill_amount)}).")

    for l in lines:
        if l.quantity is not None and l.unit_price is not None:
            expected = l.quantity * l.unit_price
            if abs(expected - l.amount) > max(0.02, 0.005 * abs(l.amount)):
                failures.append(f"The line “{l.description}” says {_num(l.quantity)} × "
                                f"{l.unit_price:g} = {_eur(l.amount)}, but that makes {_eur(expected)}.")

    def total_of(pred) -> float:
        return round(sum(l.amount for l in lines if pred(l)), 2)

    energy = total_of(lambda l: l.kind in PER_UNIT_KINDS or (l.kind == SOCIAL_DISCOUNT and not _is_time_unit(l.unit)))
    power = total_of(lambda l: l.kind in FIXED_KINDS or (l.kind == SOCIAL_DISCOUNT and _is_time_unit(l.unit)))
    fees = total_of(lambda l: l.kind in (LEVY, FEE, OTHER))
    if vat_total is None:
        vat_total = round(sum(l.amount * (l.vat_rate or 0) for l in lines), 2)
    return CheckResult(consumption, energy, power, fees, vat_total, failures)
