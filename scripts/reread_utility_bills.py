"""PLAN step 17/18a: the utility bills already in the Hub are read again by the new reader, so each gets its lines,
meter readings and checks. Each bill is read at its paper's own privacy level; one AI reading per bill. A bill whose
lines do not add up is held off Utilities and waits on Waiting for you, as a new bill would.

Run on the VPS, from the app folder, as the app's user (back up the database first):
    python scripts/reread_utility_bills.py                              dry run: the bills it would read; no AI call
    python scripts/reread_utility_bills.py --apply --invoice "FA CO25/618"   one bill
    python scripts/reread_utility_bills.py --apply --limit 3            the first 3
    python scripts/reread_utility_bills.py --apply                      all electricity bills
    --utility water|telecom picks another utility (default electricity).
A bill whose reading fails keeps its old reading and is listed; a second run reads every bill again."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session, select  # noqa: E402

from app.models.document import Document  # noqa: E402
from app.models.utility_reading import CHECK_FAILED, UtilityReading, UtilityType  # noqa: E402


def to_read(session: Session, utility: UtilityType, invoice: str | None) -> list[UtilityReading]:
    q = select(UtilityReading).where(UtilityReading.utility_type == utility)
    if invoice:
        q = q.where(UtilityReading.invoice_number == invoice)
    return list(session.exec(q.order_by(UtilityReading.period_label, UtilityReading.id)))


def _num(v) -> str:
    return "—" if v is None else f"{v:g}"


async def run(session: Session, *, utility: UtilityType, apply: bool, limit: int | None = None,
              invoice: str | None = None, gateway=None) -> dict:
    from app.privacy.scope import privacy_scope
    from app.services.utility_store import read_again
    counts = {"bills": 0, "ok": 0, "held": 0, "failed": 0}
    rows = to_read(session, utility, invoice)
    for reading in rows[:limit] if limit else rows:
        counts["bills"] += 1
        label = f"#{reading.id} {reading.period_label} {reading.invoice_number or '(no invoice number)'}"
        before = reading.consumption_value
        if not apply:
            print(f"{label}: {_num(before)} {reading.consumption_unit or ''} [{reading.check_status}]")
            continue
        document = session.get(Document, reading.document_id)
        try:
            with privacy_scope(session, document.category, document.paper_kind):
                again = await read_again(session, reading, gateway=gateway)
        except Exception as exc:                     # noqa: BLE001 — one bill's failure must not stop the others
            session.rollback()
            counts["failed"] += 1
            print(f"{label}: not read again, old reading kept ({str(exc)[:200]})")
            continue
        held = again.check_status == CHECK_FAILED
        counts["held" if held else "ok"] += 1
        print(f"{label}: {_num(before)} -> {_num(again.consumption_value)} {again.consumption_unit or ''}"
              + (f" HELD: {again.check_reason}" if held else " ok"))
    return counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--invoice", default=None)
    parser.add_argument("--utility", default="electricity", choices=[u.value for u in UtilityType])
    args = parser.parse_args()
    from app.db import engine
    with Session(engine) as session:
        counts = asyncio.run(run(session, utility=UtilityType(args.utility), apply=args.apply, limit=args.limit,
                                 invoice=args.invoice))
    if args.apply:
        print(f"read again {counts['ok'] + counts['held']} of {counts['bills']}: {counts['ok']} add up, "
              f"{counts['held']} held on Waiting for you, {counts['failed']} not read")
    else:
        print(f"dry run: {counts['bills']} bill(s) would be read again (one AI reading each); run with --apply")


if __name__ == "__main__":
    main()
