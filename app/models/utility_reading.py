"""UtilityReading: consumption + cost-breakdown detail for a utility bill,
beyond what the generic Transaction model tracks.

Since PLAN step 17/18a (2026-12-07) a reading also keeps every line of the bill (`UtilityBillLine`) and the meter
readings it prints (`UtilityMeterReading`). They are derived from the paper and rebuilt by reading it again (Q4).
Consumption is the sum of the bill's consumption lines (every sub-period), checked by code against the meter
readings and the printed totals (`app/services/utility_check.py`); a reading whose checks fail waits for a person on
"Waiting for you" and stays off the Utilities page until accepted or read again."""

from datetime import date, datetime
from enum import Enum
from typing import Optional

from sqlmodel import Field, SQLModel


class UtilityType(str, Enum):
    ELECTRICITY = "electricity"
    WATER = "water"
    TELECOM = "telecom"


# check_status values
CHECK_OK, CHECK_FAILED, CHECK_NONE = "ok", "failed", "unchecked"


class UtilityReading(SQLModel, table=True):
    __tablename__ = "utility_readings"

    id: Optional[int] = Field(default=None, primary_key=True)
    document_id: int = Field(foreign_key="documents.id", index=True)
    utility_type: UtilityType
    period_label: str = Field(index=True)
    billing_period_start: Optional[date] = None
    billing_period_end: Optional[date] = None
    invoice_number: Optional[str] = None
    consumption_value: Optional[float] = None
    consumption_unit: Optional[str] = None
    cost_total: float
    cost_per_unit: Optional[float] = None
    energy_cost: Optional[float] = None
    power_cost: Optional[float] = None
    fees_taxes_cost: Optional[float] = None
    vat_cost: Optional[float] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    # PLAN step 17/18a
    supplier: Optional[str] = None
    total_ex_vat: Optional[float] = None
    total_printed: Optional[float] = None
    vs_regulated: Optional[float] = None          # what the bill prints against the regulated tariff (+ = dearer)
    check_status: str = Field(default=CHECK_NONE, index=True)
    check_reason: Optional[str] = None            # plain words: which check failed and by how much
    accepted_by: Optional[str] = None             # a person said "it's right as read" despite a failed check
    accepted_at: Optional[datetime] = None
    reread_requested: bool = False                # a person asked for it to be read again (the job does it)


# UtilityBillLine.kind: what the line charges for (the bill's own wording stays in `description`)
CONSUMPTION = "consumption"            # the supplier's price per unit used (all-in where the bill does not split it)
NETWORK = "network"                    # network access charged per unit used
CONSUMPTION_CHARGE = "consumption_charge"   # other per-unit charges: regulation, system costs, social tariff funding
FIXED = "fixed"                        # contracted power / fixed term (supplier's, or all-in)
NETWORK_FIXED = "network_fixed"        # the networks' part of the contracted power, when printed apart
SOCIAL_DISCOUNT = "social_discount"    # social tariff discounts (negative)
LEVY = "levy"                          # audiovisual contribution, DGEG fee, excise tax, municipal levies
FEE = "fee"                            # admin fees (e.g. paying by Multibanco)
OTHER = "other"
LINE_KINDS = (CONSUMPTION, NETWORK, CONSUMPTION_CHARGE, FIXED, NETWORK_FIXED, SOCIAL_DISCOUNT, LEVY, FEE, OTHER)
# Lines that stay the same whoever supplies (kept when a bill is re-priced at another supplier's prices).
SUPPLIER_INDEPENDENT = (SOCIAL_DISCOUNT, LEVY)


class UtilityBillLine(SQLModel, table=True):
    __tablename__ = "utility_bill_lines"

    id: Optional[int] = Field(default=None, primary_key=True)
    reading_id: int = Field(foreign_key="utility_readings.id", index=True)
    position: int = 0
    kind: str
    description: str                       # as printed
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None             # kWh, day, month, m3 ...
    unit_price: Optional[float] = None     # before VAT
    amount: float                          # before VAT, as printed (negative for discounts)
    vat_rate: Optional[float] = None       # 0.06, 0.13, 0.23 ...


class UtilityMeterReading(SQLModel, table=True):
    __tablename__ = "utility_meter_readings"

    id: Optional[int] = Field(default=None, primary_key=True)
    reading_id: int = Field(foreign_key="utility_readings.id", index=True)
    read_on: date
    band: str                              # single | peak | mid | off_peak
    value: float
    source: Optional[str] = None           # real | estimate | customer, as printed
