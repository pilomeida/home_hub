"""Structured extraction from bill/statement documents via the LLM gateway
(llmsel). Every call sends `build_content_block(...)` output as gateway
`attachments`; the document never names a model — the gateway picks one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from app.llm_gateway import (
    CLASSIFICATION,
    CRITIQUE_REVIEW,
    INTERACTIVE_RESEARCH,
    VISION_CLASSIFICATION,
    VISION_EXTRACTION,
    get_gateway,
)
from app.services.document_input import build_content_block, pdf_pages_block
from app.services.json_utils import strip_json_fences
from app.services.reading import ReadingError, day, number

_SYSTEM_PROMPT = """You extract structured billing data from a bill or bank \
statement document. Respond with ONLY a JSON object, no prose, matching this \
shape exactly:

{
  "provider": "string, the company/entity that issued the bill",
  "category_hint": "one lowercase word: electricity, water, telecom, or other",
  "amount": 0.00,
  "currency": "3-letter ISO code, default EUR",
  "issue_date": "YYYY-MM-DD or null, the date the document was issued",
  "due_date": "YYYY-MM-DD or null",
  "paid_date": "YYYY-MM-DD or null",
  "statement_period": "YYYY-MM or null"
}

If a field cannot be determined, use null (or 0.0 for amount as a last resort)."""

# No stricter than the prompt ("If a field cannot be determined, use null")
# and the parser (defaults: category_hint→other, amount→0.0, currency→EUR).
# `provider` is required because the parser indexes it directly.
_BILL_SCHEMA = {
    "type": "object",
    "required": ["provider"],
    "properties": {
        "provider": {"type": ["string", "null"]},
        "category_hint": {
            "type": ["string", "null"],
            "enum": ["electricity", "water", "telecom", "other", None],
        },
        "amount": {"type": ["number", "null"]},
        "currency": {"type": ["string", "null"], "minLength": 3, "maxLength": 3},
        "issue_date": {"type": ["string", "null"], "format": "date"},
        "due_date": {"type": ["string", "null"], "format": "date"},
        "paid_date": {"type": ["string", "null"], "format": "date"},
        "statement_period": {"type": ["string", "null"]},
    },
}

_EXTRACT_USER_PROMPT = "Extract the billing data as JSON."


class ExtractionError(ReadingError):
    pass


@dataclass
class ExtractedBill:
    provider: str
    category_hint: str
    amount: float
    currency: str
    due_date: Optional[date]
    paid_date: Optional[date]
    statement_period: Optional[str]
    issue_date: Optional[date] = None  # when the document reached you: the payment may be made from then on


def _parse_date(value: Optional[str]) -> Optional[date]:
    """A date the reading gave (ISO, or the paper's own dd/mm/aaaa); a value that is no date fails the reading."""
    if not value:
        return None
    parsed = day(value)
    if parsed is None:
        raise ValueError(f"{value!r} is not a valid date")
    return parsed


def _statement_day(value) -> date:
    parsed = _parse_date(value)
    if parsed is None:
        raise ValueError("a statement line has no date")
    return parsed


def _required_number(value) -> float:
    parsed = number(value)
    if parsed is None:
        raise ValueError(f"{value!r} is not a valid number")
    return parsed


async def extract_bill(file_path: str, gateway=None) -> ExtractedBill:
    """Extract structured billing data from a bill/statement document (the
    whole PDF, all pages, or a single image)."""
    gw = gateway or get_gateway()
    content_block = build_content_block(file_path)

    result = await gw.run(
        VISION_EXTRACTION,
        _SYSTEM_PROMPT,
        _EXTRACT_USER_PROMPT,
        attachments=[content_block],
        response_schema=_BILL_SCHEMA,
    )

    try:
        data = json.loads(strip_json_fences(result.text))
        return ExtractedBill(
            provider=data["provider"],
            category_hint=data.get("category_hint", "other"),
            amount=number(data.get("amount")) or 0.0,
            currency=data.get("currency") or "EUR",
            due_date=_parse_date(data.get("due_date")),
            paid_date=_parse_date(data.get("paid_date")),
            statement_period=data.get("statement_period"),
            issue_date=_parse_date(data.get("issue_date")),
        )
    except (IndexError, AttributeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ExtractionError(f"Could not parse extraction response: {exc}") from exc


class ClassificationError(ReadingError):
    pass


_STATEMENT_SYSTEM_PROMPT = """You extract every transaction line item from a \
bank account statement document (all pages). Respond with ONLY a JSON \
object, no prose, matching this shape exactly:

{
  "statement_period": "YYYY-MM",
  "opening_balance": 0.00 or null, the account balance printed at the START \
of the statement period (saldo inicial / saldo anterior), signed (negative \
if overdrawn); null when the statement prints none — never work it out \
yourself,
  "closing_balance": 0.00 or null, the account balance printed at the END of \
the statement period (saldo final / saldo atual), signed; null when none is \
printed — never work it out yourself,
  "transactions": [
    {
      "date": "YYYY-MM-DD",
      "description": "string, the merchant or counterparty",
      "amount": 0.00, always the positive magnitude of the transaction — \
never negative, regardless of how the source statement renders debits \
(e.g. as negative numbers or a separate debito column); direction is \
conveyed only via the "type" field below, never by the sign of amount,
      "currency": "3-letter ISO code, default EUR",
      "type": "debit, credit, or transfer — use transfer for a move \
between the account holder's own accounts. This includes indirect \
transfers: a Santander statement may show this as a payment to a \
temporary/virtual MB WAY-issued card (used to top up a Revolut account) \
rather than a literal 'transfer to Revolut' line — treat an MB WAY \
temporary card top-up as a transfer, not an ordinary purchase. On a \
Revolut statement, the matching incoming top-up (from Santander, \
directly or via such a card) is also a transfer, not income. A direct \
transfer in the other direction (Revolut back to Santander) is a \
transfer too.",
      "page": 1, the 1-based page of the document this line is printed on, \
or null if you cannot tell,
      "balance_after": 0.00 or null, the running balance the statement \
prints right after this line (saldo), signed; null when the statement \
prints no running balance for this line — copy only what is printed, never \
calculate it,
      "unclear": true only when the amount, date or description of this \
line is smudged, cut off, faint or ambiguous so that you are not sure you \
read it correctly; otherwise false. Do NOT guess: still give your best \
reading in the other fields, but mark the line unclear
    }
  ]
}

Include every transaction line item found across all pages of the statement."""

# Parser: data["transactions"] indexed directly (required); statement_period,
# opening_balance and closing_balance via .get (not required). Inside items:
# date/description/amount/type are indexed directly (required);
# currency/page/balance_after/unclear are .get-defaulted
# (optional, but null still tolerated — no stricter than the parser). The
# parser reads the check fields (D17) leniently: a missing, null or
# unreadable value there means "not printed", never a failure.
_STATEMENT_SCHEMA = {
    "type": "object",
    "required": ["transactions"],
    "properties": {
        "statement_period": {"type": ["string", "null"]},
        "opening_balance": {"type": ["number", "null"]},
        "closing_balance": {"type": ["number", "null"]},
        "transactions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["date", "description", "amount", "type"],
                "properties": {
                    "date": {"type": ["string", "null"], "format": "date"},
                    "description": {"type": ["string", "null"]},
                    "amount": {"type": ["number", "null"]},
                    "currency": {"type": ["string", "null"], "minLength": 3, "maxLength": 3},
                    "type": {
                        "type": ["string", "null"],
                        "enum": ["debit", "credit", "transfer", None],
                    },
                    "page": {"type": ["integer", "null"]},
                    "balance_after": {"type": ["number", "null"]},
                    "unclear": {"type": ["boolean", "null"]},
                },
            },
        },
    },
}

_STATEMENT_USER_PROMPT = "Extract every transaction as JSON."


class StatementExtractionError(ReadingError):
    pass


@dataclass
class ExtractedTransaction:
    transaction_date: date
    description: str
    amount: float
    currency: str
    transaction_type: str
    # Optional proof fields (decision D17); every one may be absent.
    page: Optional[int] = None              # 1-based page of the document the line is on
    balance_after: Optional[float] = None   # running balance printed after this line, if any
    unclear: bool = False                   # the model says the line is smudged/cut off/ambiguous


@dataclass
class ExtractedStatement:
    statement_period: Optional[str]
    transactions: list[ExtractedTransaction]
    opening_balance: Optional[float] = None
    closing_balance: Optional[float] = None


def _optional_number(value) -> Optional[float]:
    """A number the statement may or may not print. Missing, null, text that is not a number, a
    boolean, NaN or infinity all mean "not printed" -- an unreadable optional figure must never
    fail the whole statement."""
    return number(value)


def _optional_page(value) -> Optional[int]:
    number = _optional_number(value)
    if number is None or number < 1 or number != int(number):
        return None
    return int(number)


def _optional_flag(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return value is True


async def extract_statement_transactions(file_path: str, gateway=None) -> ExtractedStatement:
    """Extract every transaction line item from a bank statement document."""
    return await _read_statement(build_content_block(file_path), gateway)


async def extract_statement_in_parts(file_path: str, first_page: int, last_page: int, *, pages_per_part: int = 4,
                                     gateway=None) -> ExtractedStatement:
    """Read pages first_page..last_page of a statement too big to read whole (PLAN step 9 D11), a few pages per
    call. The parts never share a page, so no line is read twice; the opening balance is the first part's and the
    closing balance the last part's. A part that cannot be read fails the whole reading, naming its pages."""
    lines: list[ExtractedTransaction] = []
    opening = closing = period = None
    for start in range(first_page, last_page + 1, pages_per_part):
        end = min(start + pages_per_part - 1, last_page)
        try:
            part = await _read_statement(pdf_pages_block(file_path, start, end), gateway)
        except ReadingError as exc:
            raise StatementExtractionError(f"pages {start}-{end} could not be read: {exc}") from exc
        for line in part.transactions:
            if line.page is not None:
                line.page += start - 1               # the part's page 1 is the paper's page `start`
        lines.extend(part.transactions)
        opening = part.opening_balance if opening is None and start == first_page else opening
        closing = part.closing_balance
        period = period or part.statement_period
    return ExtractedStatement(statement_period=period, transactions=lines, opening_balance=opening,
                              closing_balance=closing)


async def _read_statement(content_block: dict, gateway=None) -> ExtractedStatement:
    gw = gateway or get_gateway()
    result = await gw.run(
        VISION_EXTRACTION,
        _STATEMENT_SYSTEM_PROMPT,
        _STATEMENT_USER_PROMPT,
        attachments=[content_block],
        response_schema=_STATEMENT_SCHEMA,
    )

    if result.stop_reason == "max_tokens":
        raise StatementExtractionError(
            "Statement response was truncated (max_tokens reached) — statement "
            "may have too many transactions for one call"
        )

    try:
        data = json.loads(strip_json_fences(result.text))
        transactions = [
            ExtractedTransaction(
                transaction_date=_statement_day(item["date"]),
                description=item["description"],
                amount=_required_number(item["amount"]),
                currency=item.get("currency") or "EUR",
                transaction_type=item["type"],
                page=_optional_page(item.get("page")),
                balance_after=_optional_number(item.get("balance_after")),
                unclear=_optional_flag(item.get("unclear")),
            )
            for item in data["transactions"]
        ]
        return ExtractedStatement(
            statement_period=data.get("statement_period"),
            transactions=transactions,
            opening_balance=_optional_number(data.get("opening_balance")),
            closing_balance=_optional_number(data.get("closing_balance")),
        )
    except (IndexError, AttributeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise StatementExtractionError(f"Could not parse statement extraction response: {exc}") from exc


_UTILITY_DETAIL_SYSTEM_PROMPT = """You read a utility bill (electricity, water, or telecom) and copy out \
every charge line, the meter readings and the totals exactly as printed. A line is one charge with its own amount; \
never copy a subtotal, a section total or a heading's total as a line (e.g. "Consumo" summing the lines under it). Respond with ONLY a JSON object, no \
prose, matching this shape:

{
  "period_label": "YYYY-MM — the calendar month holding the majority of days in this bill's billing period",
  "billing_period_start": "YYYY-MM-DD or null",
  "billing_period_end": "YYYY-MM-DD or null",
  "invoice_number": "string or null",
  "supplier": "string or null — who issued the bill",
  "consumption_value": "number or null — the consumption the bill states, if it states one figure",
  "consumption_unit": "string or null — e.g. kWh, m3, GB",
  "lines": [
    {"kind": "one of: consumption | network | consumption_charge | fixed | network_fixed | social_discount | \
levy | fee | other",
     "description": "the line's text as printed",
     "period_start": "YYYY-MM-DD or null", "period_end": "YYYY-MM-DD or null",
     "quantity": "number or null", "unit": "kWh | day | month | m3 | ... or null",
     "unit_price": "number or null — before VAT", "amount": "number — before VAT, negative for a discount",
     "vat_rate": "number or null — 0.06 for 6%, 0.23 for 23%"}
  ],
  "meter_readings": [
    {"date": "YYYY-MM-DD", "band": "single | peak | mid | off_peak", "value": "number",
     "source": "real | estimate | customer or null"}
  ],
  "total_ex_vat": "number or null — the bill's total before VAT",
  "vat": [{"rate": "number, e.g. 0.06", "amount": "number"}],
  "total": "number or null — the bill's total to pay, VAT included",
  "vs_regulated": "number or null — what the bill says this bill cost compared with the regulated tariff: \
positive if dearer (encargo suplementar), negative if cheaper (poupança)"
}

Line kinds: consumption = the price per unit used (energy, water), including an all-in price; network = network \
access charged per unit used (Acesso às redes); consumption_charge = other per-unit charges (regulation costs, \
system costs, social tariff funding); fixed = contracted power or fixed term; network_fixed = the networks' part of \
contracted power when printed as its own line; social_discount = social tariff discounts; levy = audiovisual \
contribution, DGEG fee, excise tax (IEC) and similar; fee = admin fees; other = anything else.

Copy every line, also when the bill repeats a charge for two sub-periods because a price changed mid-period: each \
sub-period is its own line. A meter reading row with values for several bands gives one entry per band. Copy \
numbers as printed (use a dot for decimals); never add, merge, round or guess. period_label is required; use null \
for anything the bill does not show."""

_UTILITY_SCHEMA = {
    "type": "object",
    "required": ["period_label"],
    "properties": {
        "period_label": {"type": "string"},
        "billing_period_start": {"type": ["string", "null"], "format": "date"},
        "billing_period_end": {"type": ["string", "null"], "format": "date"},
        "invoice_number": {"type": ["string", "null"]},
        "supplier": {"type": ["string", "null"]},
        "consumption_value": {"type": ["number", "null"]},
        "consumption_unit": {"type": ["string", "null"]},
        "lines": {"type": "array", "items": {"type": "object", "required": ["kind", "description", "amount"],
                  "properties": {"kind": {"type": "string"}, "description": {"type": "string"},
                                 "period_start": {"type": ["string", "null"]}, "period_end": {"type": ["string", "null"]},
                                 "quantity": {"type": ["number", "null"]}, "unit": {"type": ["string", "null"]},
                                 "unit_price": {"type": ["number", "null"]}, "amount": {"type": "number"},
                                 "vat_rate": {"type": ["number", "null"]}}}},
        "meter_readings": {"type": "array", "items": {"type": "object", "required": ["date", "band", "value"],
                           "properties": {"date": {"type": "string"}, "band": {"type": "string"},
                                          "value": {"type": "number"}, "source": {"type": ["string", "null"]}}}},
        "total_ex_vat": {"type": ["number", "null"]},
        "vat": {"type": "array", "items": {"type": "object", "properties": {"rate": {"type": "number"},
                                                                             "amount": {"type": "number"}}}},
        "total": {"type": ["number", "null"]},
        "vs_regulated": {"type": ["number", "null"]},
    },
}


class UtilityDetailExtractionError(ReadingError):
    pass


@dataclass
class ExtractedBillLine:
    kind: str
    description: str
    period_start: Optional[date]
    period_end: Optional[date]
    quantity: Optional[float]
    unit: Optional[str]
    unit_price: Optional[float]
    amount: float
    vat_rate: Optional[float]


@dataclass
class ExtractedMeterReading:
    read_on: date
    band: str
    value: float
    source: Optional[str]


@dataclass
class ExtractedUtilityDetail:
    period_label: str
    billing_period_start: Optional[date]
    billing_period_end: Optional[date]
    invoice_number: Optional[str]
    consumption_value: Optional[float]
    consumption_unit: Optional[str]
    energy_cost: Optional[float] = None
    power_cost: Optional[float] = None
    fees_taxes_cost: Optional[float] = None
    vat_cost: Optional[float] = None
    supplier: Optional[str] = None
    lines: list = field(default_factory=list)              # ExtractedBillLine
    meter_readings: list = field(default_factory=list)     # ExtractedMeterReading
    total_ex_vat: Optional[float] = None
    vat: dict = field(default_factory=dict)                # rate -> amount
    total: Optional[float] = None
    vs_regulated: Optional[float] = None


_LINE_KINDS = ("consumption", "network", "consumption_charge", "fixed", "network_fixed", "social_discount", "levy",
               "fee", "other")
_BANDS = {"single": "single", "simples": "single", "peak": "peak", "ponta": "peak", "mid": "mid", "cheias": "mid",
          "off_peak": "off_peak", "off-peak": "off_peak", "vazio": "off_peak"}


def _rate(v) -> Optional[float]:
    r = number(v)
    if r is None:
        return None
    return round(r / 100, 4) if r > 1 else r          # "23" and "0.23" both mean 23%


async def extract_utility_detail(
    file_path: str, utility_type: str, gateway=None
) -> ExtractedUtilityDetail:
    """Every line, meter reading and total of a utility bill, copied as printed. The AI only copies; the sums and
    the checks are code (app/services/utility_check.py, Q1). Callers treat a failure as non-fatal to the bill."""
    gw = gateway or get_gateway()
    content_block = build_content_block(file_path)

    result = await gw.run(
        VISION_EXTRACTION,
        _UTILITY_DETAIL_SYSTEM_PROMPT,
        f"Copy out this {utility_type} bill as JSON.",
        attachments=[content_block],
        response_schema=_UTILITY_SCHEMA,
    )

    try:
        data = json.loads(strip_json_fences(result.text))
        lines = []
        for raw in data.get("lines") or []:
            kind = str(raw.get("kind") or "other").strip().lower()
            amount = number(raw.get("amount"))
            if amount is None:
                raise ValueError(f"a line has no amount: {raw.get('description')!r}")
            lines.append(ExtractedBillLine(
                kind=kind if kind in _LINE_KINDS else "other", description=str(raw.get("description") or "").strip(),
                period_start=_parse_date(raw.get("period_start")), period_end=_parse_date(raw.get("period_end")),
                quantity=number(raw.get("quantity")), unit=(raw.get("unit") or None),
                unit_price=number(raw.get("unit_price")), amount=amount, vat_rate=_rate(raw.get("vat_rate"))))
        meters = []
        for raw in data.get("meter_readings") or []:
            when, value = _parse_date(raw.get("date")), number(raw.get("value"))
            band = _BANDS.get(str(raw.get("band") or "").strip().lower())
            if when is None or value is None or band is None:
                continue                                   # an unreadable row is left out; the meter check then says so
            meters.append(ExtractedMeterReading(read_on=when, band=band, value=value, source=raw.get("source")))
        vat = {}
        for raw in data.get("vat") or []:
            r, a = _rate(raw.get("rate")), number(raw.get("amount"))
            if r is not None and a is not None:
                vat[r] = vat.get(r, 0.0) + a
        return ExtractedUtilityDetail(
            period_label=data["period_label"],
            billing_period_start=_parse_date(data.get("billing_period_start")),
            billing_period_end=_parse_date(data.get("billing_period_end")),
            invoice_number=data.get("invoice_number"),
            consumption_value=number(data.get("consumption_value")),
            consumption_unit=data.get("consumption_unit"),
            energy_cost=number(data.get("energy_cost")),
            power_cost=number(data.get("power_cost")),
            fees_taxes_cost=number(data.get("fees_taxes_cost")),
            vat_cost=number(data.get("vat_cost")),
            supplier=data.get("supplier"),
            lines=lines, meter_readings=meters,
            total_ex_vat=number(data.get("total_ex_vat")), vat=vat, total=number(data.get("total")),
            vs_regulated=number(data.get("vs_regulated")),
        )
    except (IndexError, AttributeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise UtilityDetailExtractionError(f"Could not parse utility detail response: {exc}") from exc
