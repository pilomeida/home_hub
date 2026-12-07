"""Utility bills for tests, read through the production reader (CLAUDE.md: test data from the production path).

`bill_response(...)` is what the gateway would answer for a bill: every line, the meter readings and the totals,
in the reader's own JSON shape. `read_bill(...)` passes it through the real `extract_utility_detail` with the shared
fake gateway, so a test gets exactly what production would store.

`FA_CO25_618` is the real Coopérnico bill FA CO25/618 (2024-11-26 → 2024-12-25): two runs of lines because prices
changed on 2024-12-02; 893 kWh on its lines and on its meter readings; €257.76."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.extraction import extract_utility_detail
from tests.fakes.fake_gateway import FakeGateway, gateway_text_result


def _line(kind, description, qty, unit, price, amount, vat, start=None, end=None):
    return {"kind": kind, "description": description, "period_start": start, "period_end": end, "quantity": qty,
            "unit": unit, "unit_price": price, "amount": amount, "vat_rate": vat}


def bill_response(*, total: float, consumption: float = 401.0, unit: str = "kWh", period: str = "2026-07",
                  invoice: str = "FA CO26/42 105", meters: bool = True, supplier: str = "Coopérnico") -> dict:
    """A simple bill that adds up: one consumption line, 30 days of contracted power, all at 23% VAT; the meter
    readings (when `meters`) agree with the consumption."""
    power = 4.50
    energy = round(total / 1.23 - power, 2)
    vat = round((energy + power) * 0.23, 2)
    out = {
        "period_label": period, "billing_period_start": f"{period}-01", "billing_period_end": f"{period}-28",
        "invoice_number": invoice, "supplier": supplier, "consumption_value": consumption, "consumption_unit": unit,
        "lines": [_line("consumption", "Consumo", consumption, unit, energy / consumption, energy, 0.23),
                  _line("fixed", "Potência contratada", 30, "day", 0.15, power, 0.23)],
        "meter_readings": [], "total_ex_vat": round(energy + power, 2), "vat": [{"rate": 0.23, "amount": vat}],
        "total": round(energy + power + vat, 2), "vs_regulated": None,
    }
    if meters:
        out["meter_readings"] = [{"date": f"{period}-01", "band": "single", "value": 1000.0, "source": "real"},
                                 {"date": f"{period}-28", "band": "single", "value": 1000.0 + consumption,
                                  "source": "real"}]
    return out


_A, _B = ("2024-11-26", "2024-12-01"), ("2024-12-02", "2024-12-25")
FA_CO25_618 = {
    "period_label": "2024-12", "billing_period_start": "2024-11-26", "billing_period_end": "2024-12-25",
    "invoice_number": "FA CO25/618", "supplier": "Coopérnico", "consumption_value": 714, "consumption_unit": "kWh",
    "lines": [
        _line("fixed", "6,9 kVA - Potência Contratada", 6, "day", 0.3432, 2.06, 0.23, *_A),
        _line("fixed", "6,9 kVA - Potência Contratada", 24, "day", 0.3432, 8.24, 0.23, *_B),
        _line("consumption", "Consumo em Simples (até 100 kWh)", 20, "kWh", 0.176117, 3.52, 0.06, *_A),
        _line("consumption", "Consumo em Simples", 159, "kWh", 0.176117, 28.00, 0.23, *_A),
        _line("consumption", "Consumo medido em Simples (até 100 kWh)", 80, "kWh", 0.13787, 11.03, 0.06, *_B),
        _line("consumption", "Consumo medido em Simples", 634, "kWh", 0.13787, 87.41, 0.23, *_B),
        _line("network", "Acesso às redes em Simples (até 100 kWh)", 20, "kWh", 0.0625, 1.25, 0.06, *_A),
        _line("network", "Acesso às redes em Simples", 159, "kWh", 0.0625, 9.94, 0.23, *_A),
        _line("network", "Acesso às redes em Simples (até 100 kWh)", 80, "kWh", 0.0625, 5.00, 0.06, *_B),
        _line("network", "Acesso às redes em Simples", 634, "kWh", 0.0625, 39.63, 0.23, *_B),
        _line("consumption_charge", "Financiamento Tarifa Social", 714, "kWh", 0.002893, 2.07, 0.23, *_B),
        _line("levy", "Contribuição AudioVisual", 30, "day", 0.093634, 2.81, 0.06),
        _line("levy", "Imposto Especial de Consumo Eletricidade", 893, "kWh", 0.001, 0.89, 0.23),
        _line("consumption_charge", "Custos de Regulação Simples (até 100 kWh)", 80, "kWh", 0.015052, 1.20, 0.06),
        _line("consumption_charge", "Custos de Regulação Simples", 634, "kWh", 0.015052, 9.54, 0.23),
        _line("consumption_charge", "Custos de Sistema Simples (até 100 kWh)", 80, "kWh", 0.000472, 0.04, 0.06),
        _line("consumption_charge", "Custos de Sistema Simples", 634, "kWh", 0.000472, 0.30, 0.23),
        _line("levy", "Taxa de Exploração DGEG", 1, None, 0.07, 0.07, 0.23),
    ],
    "meter_readings": [
        {"date": "2024-11-26", "band": "peak", "value": 682, "source": "real"},
        {"date": "2024-11-26", "band": "off_peak", "value": 1642, "source": "real"},
        {"date": "2024-11-26", "band": "mid", "value": 1630, "source": "real"},
        {"date": "2024-12-26", "band": "peak", "value": 840, "source": "real"},
        {"date": "2024-12-26", "band": "off_peak", "value": 2033, "source": "real"},
        {"date": "2024-12-26", "band": "mid", "value": 1974, "source": "real"},
    ],
    "total_ex_vat": 213.00, "vat": [{"rate": 0.06, "amount": 1.49}, {"rate": 0.23, "amount": 43.27}],
    "total": 257.76, "vs_regulated": 41.10,
}


def second_run_only(response: dict) -> dict:
    """What the old reader saw on FA CO25/618: only the lines from 2024-12-02 (the bug of PLAN step 17)."""
    out = json.loads(json.dumps(response))
    out["lines"] = [l for l in out["lines"] if l["period_start"] != "2024-11-26"]
    return out


async def read_bill(response: dict, tmp_path: Path, utility: str = "electricity"):
    """The production reader's result for this gateway answer."""
    pdf = tmp_path / "bill.pdf"
    if not pdf.exists():
        pdf.write_bytes(b"%PDF-1.4 bill")
    return await extract_utility_detail(str(pdf), utility, gateway=FakeGateway([gateway_text_result(json.dumps(response))]))


def reader_answering(response: dict):
    """A stand-in for `extract_utility_detail` (to monkeypatch where the pipeline imports it) that runs the real
    reader on this gateway answer."""
    async def reader(file_path, utility_type, client=None, gateway=None):
        if not Path(file_path).exists():          # tests' documents often point at a file never written
            Path(file_path).write_bytes(b"%PDF-1.4 bill")
        return await extract_utility_detail(file_path, utility_type,
                                            gateway=FakeGateway([gateway_text_result(json.dumps(response))]))
    return reader
