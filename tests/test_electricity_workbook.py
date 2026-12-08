"""PLAN step 18e/18h: the Hub adds each quarter to the workbook it keeps (Pedro: added to, not replaced), from the
figures it computed, and keeps a copy of the workbook as it was that quarter for the review page's download."""

from openpyxl import Workbook, load_workbook

from app.services import electricity_workbook as mod

BILL = {"period": "2027-01", "start": "2027-01-01", "end": "2027-01-31", "supplier": "EDP", "days": 31, "kwh": 420,
        "off_peak_share": None, "energy": 56.15, "networks": 0, "other_per_kwh": 0, "power": 14.33,
        "social_discount": -20.0, "levies": 3.7, "vat": 10.2, "total": 64.38, "rebuilt": 64.38,
        "offers": {"EDP Digital": 64.38, "EDP Digital, after the discount": 78.9}}
REVIEW = {"computed_on": "2027-03-29", "since": None, "bills": [BILL, {**BILL, "period": "2027-02", "total": 60.0,
                                                                       "rebuilt": 60.0}],
          "offers": [{"name": "EDP Digital"}, {"name": "EDP Digital, after the discount"}],
          "vs_regulated": [], "problems": ["No bill from 2027-03-01 to 2027-03-31."]}


def _workbook(tmp_path):
    p = tmp_path / "workbook.xlsx"
    wb = Workbook()
    wb.active.title = "Summary"
    wb["Summary"]["A1"] = "Electricity"
    wb.save(p)
    return p


def test_a_quarter_is_added_with_formulas_and_a_copy_and_a_rerun_replaces_it(tmp_path):
    p = _workbook(tmp_path)
    copy = mod.add_quarter(REVIEW, "2027-Q1", tmp_path)
    assert copy == tmp_path / "workbook-2027-Q1.xlsx" and load_workbook(copy).sheetnames == ["Summary", "2027-Q1"]
    wb = load_workbook(p)
    assert wb.calculation.fullCalcOnLoad                     # the formulas are worked out when it is opened
    ws = wb["2027-Q1"]
    assert [ws.cell(4, c).value for c in (1, 6, 15, 17)] == ["Billing month", "kWh", "Charged (€)", "Method check"]
    assert ws["A5"].value == "2027-01" and ws["F5"].value == 420 and ws["F5"].font.color.rgb.endswith("0000FF")
    assert ws["F7"].value == "=SUM(F5:F6)" and ws["O7"].value == "=SUM(O5:O6)"
    assert ws["Q5"].value.startswith('=IF(ABS(P5-O5)<=0.05,"ok"')
    assert "No bill from 2027-03-01 to 2027-03-31." in [c.value for c in ws["A"]]
    summary = wb["Summary"]
    rows = [r for r in range(1, summary.max_row + 1) if (summary.cell(r, 1).value or "").startswith("2027-Q1")]
    assert len(rows) == 1 and summary.cell(rows[0], 3).value == "='2027-Q1'!O7"
    mod.add_quarter(REVIEW, "2027-Q1", tmp_path)
    wb = load_workbook(p)
    assert wb.sheetnames.count("2027-Q1") == 1
    assert len([r for r in range(1, wb["Summary"].max_row + 1)
                if (wb["Summary"].cell(r, 1).value or "").startswith("2027-Q1")]) == 1


def test_with_no_workbook_yet_the_hub_starts_one(tmp_path):
    copy = mod.add_quarter(REVIEW, "2027-Q2", tmp_path / "electricity")
    wb = load_workbook(copy)
    assert wb.sheetnames == ["Summary", "2027-Q2"] and wb["Summary"]["A1"].value.startswith("Electricity")
