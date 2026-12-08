"""Storing a utility bill's reading with its lines, meter readings and checks (PLAN step 17/18a).

One place for both the first reading (app/categories/financials/handler.py) and "Read it again" (the
`utility_rereads` job, after a person asks on "Waiting for you"). Everything stored here is derived from the paper
and can be rebuilt by reading it again (Q4)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from sqlmodel import Session, select

from app.models.document import Document
from app.models.utility_reading import (
    CHECK_FAILED, CHECK_OK, UtilityBillLine, UtilityMeterReading, UtilityReading, UtilityType,
)
from app.services.extraction import ExtractedUtilityDetail, extract_utility_detail
from app.services.utility_check import check_reading, set_aside_subtotal

logger = logging.getLogger(__name__)


def _fill(reading: UtilityReading, detail: ExtractedUtilityDetail, bill_amount: float) -> list:
    unit = detail.consumption_unit or ("kWh" if reading.utility_type == UtilityType.ELECTRICITY else "")
    detail.lines, subtotal = set_aside_subtotal(detail.lines, detail.total_ex_vat)
    if subtotal is not None:
        logger.info("bill %s: %r (€%.2f) is a subtotal, not a charge; set aside", detail.invoice_number,
                    subtotal.description, subtotal.amount)
    result = check_reading(detail.lines, detail.meter_readings, total_ex_vat=detail.total_ex_vat, vat=detail.vat,
                           total=detail.total, bill_amount=bill_amount, unit=unit or "units")
    reading.period_label = detail.period_label
    reading.billing_period_start = detail.billing_period_start
    reading.billing_period_end = detail.billing_period_end
    reading.invoice_number = detail.invoice_number
    reading.supplier = detail.supplier
    # consumption: the sum of the bill's consumption lines; the AI's single figure only where there are no lines
    reading.consumption_value = result.consumption if result.consumption is not None else detail.consumption_value
    reading.consumption_unit = unit or detail.consumption_unit
    reading.cost_total = bill_amount
    reading.cost_per_unit = bill_amount / reading.consumption_value if reading.consumption_value else None
    if detail.lines:
        reading.energy_cost, reading.power_cost = result.energy_cost, result.power_cost
        reading.fees_taxes_cost, reading.vat_cost = result.fees_taxes_cost, result.vat_cost
    else:
        reading.energy_cost, reading.power_cost = detail.energy_cost, detail.power_cost
        reading.fees_taxes_cost, reading.vat_cost = detail.fees_taxes_cost, detail.vat_cost
    reading.total_ex_vat, reading.total_printed, reading.vs_regulated = detail.total_ex_vat, detail.total, detail.vs_regulated
    reading.check_status = CHECK_OK if result.ok else CHECK_FAILED
    reading.check_reason = result.reason
    reading.accepted_by = reading.accepted_at = None
    reading.reread_requested = False
    return [result]


def _children(session: Session, reading: UtilityReading, detail: ExtractedUtilityDetail) -> None:
    for i, l in enumerate(detail.lines):
        session.add(UtilityBillLine(reading_id=reading.id, position=i, kind=l.kind, description=l.description,
                                    period_start=l.period_start, period_end=l.period_end, quantity=l.quantity,
                                    unit=l.unit, unit_price=l.unit_price, amount=l.amount, vat_rate=l.vat_rate))
    for m in detail.meter_readings:
        session.add(UtilityMeterReading(reading_id=reading.id, read_on=m.read_on, band=m.band, value=m.value,
                                        source=m.source))


def clear_reading_children(session: Session, reading_id: int) -> None:
    for model in (UtilityBillLine, UtilityMeterReading):
        for row in session.exec(select(model).where(model.reading_id == reading_id)):
            session.delete(row)
    session.flush()


def store_reading(session: Session, document: Document, utility: UtilityType, detail: ExtractedUtilityDetail,
                  bill_amount: float) -> UtilityReading:
    """A new reading for the bill (or the bill's existing one, rebuilt). Commits."""
    reading = session.exec(select(UtilityReading).where(UtilityReading.document_id == document.id)).first()
    if reading is None:
        reading = UtilityReading(document_id=document.id, utility_type=utility, period_label=detail.period_label,
                                 cost_total=bill_amount)
        session.add(reading)
        session.flush()
    else:
        clear_reading_children(session, reading.id)
        reading.utility_type = utility
    _fill(reading, detail, bill_amount)
    _children(session, reading, detail)
    session.add(reading)
    session.commit()
    session.refresh(reading)
    return reading


async def read_again(session: Session, reading: UtilityReading, gateway=None) -> UtilityReading:
    """Read the bill's paper again and rebuild its reading, lines and checks."""
    document = session.get(Document, reading.document_id)
    detail = await extract_utility_detail(document.file_path, reading.utility_type.value, gateway=gateway)
    return store_reading(session, document, reading.utility_type, detail, reading.cost_total)


def accept(session: Session, reading: UtilityReading, by: Optional[str]) -> None:
    reading.accepted_by, reading.accepted_at = by or "someone in the family", datetime.utcnow()
    session.add(reading)


def shown(reading: UtilityReading) -> bool:
    """On the Utilities page: checked fine, accepted by a person, or read before the checks existed."""
    return reading.check_status != CHECK_FAILED or reading.accepted_at is not None
