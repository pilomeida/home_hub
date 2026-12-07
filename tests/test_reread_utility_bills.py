"""The script that reads the Hub's utility bills again with the new reader (PLAN step 17/18a), rehearsed on a made-up
Hub: the old one-figure reading of FA CO25/618 (714 kWh) becomes 893 kWh with its lines; a dry run reads nothing."""

import json

import pytest
from sqlmodel import select

from app.models.document import Document, DocumentSource, DocumentStatus
from app.models.utility_reading import CHECK_NONE, CHECK_OK, UtilityBillLine, UtilityReading, UtilityType
from scripts.reread_utility_bills import run
from tests.fakes.fake_gateway import FakeGateway, gateway_text_result
from tests.fakes.utility_bills import FA_CO25_618


def _old_reading(session, tmp_path):
    pdf = tmp_path / "fa.pdf"
    pdf.write_bytes(b"%PDF-1.4 bill")
    d = Document(filename="fa.pdf", file_path=str(pdf), content_hash="fa", source=DocumentSource.MANUAL,
                 status=DocumentStatus.PROCESSED)
    session.add(d)
    session.commit()
    r = UtilityReading(document_id=d.id, utility_type=UtilityType.ELECTRICITY, period_label="2024-12",
                       invoice_number="FA CO25/618", consumption_value=714.0, consumption_unit="kWh", cost_total=257.76)
    session.add(r)
    session.commit()
    return r


@pytest.mark.asyncio
async def test_a_dry_run_reads_nothing(session, tmp_path, capsys):
    _old_reading(session, tmp_path)
    fake = FakeGateway([])
    counts = await run(session, utility=UtilityType.ELECTRICITY, apply=False, gateway=fake)
    assert counts["bills"] == 1 and fake.requests == []
    assert "FA CO25/618: 714 kWh [unchecked]" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_the_old_reading_of_fa_co25_618_becomes_893_kwh(session, tmp_path, capsys, levels_not_binding):
    reading = _old_reading(session, tmp_path)
    assert reading.check_status == CHECK_NONE
    fake = FakeGateway([gateway_text_result(json.dumps(FA_CO25_618))])
    counts = await run(session, utility=UtilityType.ELECTRICITY, apply=True, invoice="FA CO25/618", gateway=fake)
    assert counts == {"bills": 1, "ok": 1, "held": 0, "failed": 0}
    session.refresh(reading)
    assert (reading.consumption_value, reading.check_status) == (893, CHECK_OK)
    assert len(session.exec(select(UtilityBillLine)).all()) == 18
    assert "714 -> 893 kWh ok" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_a_bill_that_cannot_be_read_keeps_its_old_reading(session, tmp_path, capsys, levels_not_binding):
    reading = _old_reading(session, tmp_path)
    fake = FakeGateway([gateway_text_result("not json")])
    counts = await run(session, utility=UtilityType.ELECTRICITY, apply=True, gateway=fake)
    assert counts["failed"] == 1
    session.refresh(reading)
    assert reading.consumption_value == 714.0 and reading.check_status == CHECK_NONE
    assert "not read again, old reading kept" in capsys.readouterr().out
