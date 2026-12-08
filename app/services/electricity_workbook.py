"""The electricity workbook, added to each quarter by the Hub (PLAN step 18e/18h; Pedro, 2026-12-07: added to, not
replaced). The workbook lives on the server next to the database (`data/electricity/workbook.xlsx`, started from
Pedro's own 2026-12-07 workbook); each quarter adds a sheet named after it (every bill: its figures as read, typed in
blue; totals, the method check and the differences as formulas; one column per offer) and one line at the foot of
Summary, then keeps a copy of the workbook as it is then (`workbook-<quarter>.xlsx`), which the review page offers
for download. A quarter added before is replaced, so a rerun does not duplicate. The formulas are worked out when the
workbook is opened (Excel or LibreOffice recalculates on load)."""

from __future__ import annotations

import shutil
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

ARIAL = "Arial"
BLUE = "0000FF"
EUR = '€#,##0.00;-€#,##0.00;-'
KWH = '#,##0'
PCT = '0.0%'

COLUMNS = [  # (header, key in the bill, number format)
    ("Billing month", "period", None), ("From", "start", None), ("To", "end", None), ("Supplier", "supplier", None),
    ("Days", "days", "0"), ("kWh", "kwh", KWH), ("Off-peak share", "off_peak_share", PCT),
    ("Energy (€)", "energy", EUR), ("Networks (€)", "networks", EUR), ("Other per kWh (€)", "other_per_kwh", EUR),
    ("Power (€)", "power", EUR), ("Social discount (€)", "social_discount", EUR), ("Levies (€)", "levies", EUR),
    ("VAT (€)", "vat", EUR), ("Charged (€)", "total", EUR), ("Rebuilt from lines (€)", "rebuilt", EUR),
]


def font(**k) -> Font:
    return Font(**{"name": ARIAL, "size": 10, **k})


def folder() -> Path:
    from app.config import settings
    return Path(settings.DATABASE_PATH).parent / "electricity"


def add_quarter(review: dict, quarter: str, where: Path | None = None) -> Path:
    """Adds the quarter to the workbook in `where` (a new one if there is none yet) and returns the quarter's copy."""
    where = where or folder()
    where.mkdir(parents=True, exist_ok=True)
    path = where / "workbook.xlsx"
    if path.exists():
        wb = load_workbook(path)
    else:
        wb = Workbook()
        wb.active.title = "Summary"
        wb["Summary"]["A1"] = "Electricity, a line per quarter (each quarter has its own sheet)"
        wb["Summary"]["A1"].font = font(bold=True, size=14)
    if quarter in wb.sheetnames:
        del wb[quarter]
    ws = wb.create_sheet(quarter)
    ws["A1"] = f"Electricity review {quarter}"
    ws["A1"].font = font(bold=True, size=14)
    ws["A2"] = (f"Computed on the Hub on {review['computed_on']} from every bill"
                + (f" since {review['since']}" if review.get("since") else "") + ". Typed figures (blue) are as read "
                "from the bills; black cells are formulas.")
    ws["A2"].font = font(italic=True)
    offers = [o["name"] for o in review["offers"]]
    head = 4
    headers = [h for h, _, _ in COLUMNS] + ["Method check", "vs regulated (€)", "source"] + offers
    for c, h in enumerate(headers, 1):
        cell = ws.cell(head, c, h)
        cell.font = font(bold=True)
        cell.fill = PatternFill("solid", start_color="EDEAE3")
    regulated = {r["period"]: r for r in review.get("vs_regulated", [])}
    first = head + 1
    n = len(COLUMNS)
    for i, bill in enumerate(review["bills"]):
        r = first + i
        for c, (_, key, fmt) in enumerate(COLUMNS, 1):
            cell = ws.cell(r, c, bill.get(key))
            cell.font = font(color=BLUE)
            if fmt:
                cell.number_format = fmt
        charged, rebuilt = get_column_letter(n - 1), get_column_letter(n)
        ws.cell(r, n + 1, f'=IF(ABS({rebuilt}{r}-{charged}{r})<=0.05,"ok","off by "&TEXT({rebuilt}{r}-{charged}{r},"0.00"))').font = font()
        reg = regulated.get(bill["period"])
        ws.cell(r, n + 2, reg["vs_regulated"] if reg else None).font = font(color=BLUE)
        ws.cell(r, n + 2).number_format = EUR
        ws.cell(r, n + 3, reg["source"] if reg else "not known").font = font()
        for j, name in enumerate(offers):
            cell = ws.cell(r, n + 4 + j, bill["offers"].get(name))
            cell.font, cell.number_format = font(color=BLUE), EUR
    last = first + len(review["bills"]) - 1
    total_row = last + 1
    ws.cell(total_row, 1, "Total").font = font(bold=True)
    sums = [5, 6] + list(range(8, n + 1)) + [n + 2] + list(range(n + 4, n + 4 + len(offers)))
    for c in sums:
        col = get_column_letter(c)
        cell = ws.cell(total_row, c, f"=SUM({col}{first}:{col}{last})" if review["bills"] else 0)
        cell.font = font(bold=True)
        cell.number_format = ws.cell(first, c).number_format if review["bills"] else EUR
    charged_total = f"{get_column_letter(n - 1)}{total_row}"
    row = total_row + 2
    ws.cell(row, 1, "Against each offer (what we paid − what the offer would have charged)").font = font(bold=True)
    for j, name in enumerate(offers):
        row += 1
        ws.cell(row, 1, name).font = font()
        cell = ws.cell(row, 6, f"={charged_total}-{get_column_letter(n + 4 + j)}{total_row}")
        cell.font, cell.number_format = font(), EUR
    row += 2
    ws.cell(row, 1, "What to know").font = font(bold=True)
    for p in review.get("problems") or ["Every bill adds up; nothing is missing."]:
        row += 1
        ws.cell(row, 1, p).font = font()
    for c in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(c)].width = 14 if c > 1 else 16
    ws.freeze_panes = ws.cell(first, 2)

    summary = wb["Summary"]
    label = f"{quarter}: kWh, charged (€), details on the {quarter} sheet"
    target = next((r for r in range(1, summary.max_row + 1) if summary.cell(r, 1).value == label), None)
    if target is None:
        target = summary.max_row + 2
    summary.cell(target, 1, label).font = font()
    summary.cell(target, 2, f"='{quarter}'!F{total_row}").font = font(color="008000")
    summary.cell(target, 2).number_format = KWH
    summary.cell(target, 3, f"='{quarter}'!{charged_total}").font = font(color="008000")
    summary.cell(target, 3).number_format = EUR
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    copy = where / f"workbook-{quarter}.xlsx"
    shutil.copy2(path, copy)
    return copy
