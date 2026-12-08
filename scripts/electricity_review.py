"""The quarterly electricity review by hand (PLAN step 18h). The Hub's job `electricity_review` runs it on its own each
quarter; this is for a rehearsal or a rerun.

    python scripts/electricity_review.py rehearse
        Looks at the offers online and computes the review on today's bills; prints the summary and every figure.
        Lands nothing: no card, no Telegram, no workbook.
    python scripts/electricity_review.py run --quarter 2027-Q1
        Runs and lands that quarter's review (replacing it if it landed before): the workbook is added to, the card
        goes on Home for HUB_ELECTRICITY_REVIEW_FOR and one Telegram message goes out.
Run on the VPS, from the app folder, as the app's user."""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session  # noqa: E402


async def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="step", required=True)
    sub.add_parser("rehearse")
    run = sub.add_parser("run")
    run.add_argument("--quarter", required=True)
    args = parser.parse_args()
    from app.config import settings
    from app.db import engine
    from app.services.electricity_market import MarketUnavailable
    from app.services.electricity_quarter import run_due
    from app.services.web_search import SearchNotConfigured, WebError
    today = date.today()
    try:
        await _run(args, settings, engine, run_due, today)
    except SearchNotConfigured:
        sys.exit("Not run: the AI gateway answered that it cannot search the web.")
    except (MarketUnavailable, WebError) as exc:
        sys.exit(f"Not run: the offers could not be looked at online ({exc}); nothing landed. Try again later.")


async def _run(args, settings, engine, run_due, today) -> None:
    with Session(engine) as session:
        if args.step == "rehearse":
            year, q = today.year, (today.month - 1) // 3 + 1
            ran = await run_due(session, today, force_quarter=f"{year}-Q{q}", land=False)
        else:
            reader = settings.HUB_ELECTRICITY_REVIEW_FOR.strip().lower()
            if not reader:
                sys.exit("Not run: HUB_ELECTRICITY_REVIEW_FOR is not set, so the Hub does not know whose review it is.")
            ran = await run_due(session, today, force_quarter=args.quarter, for_email=reader)
    print(ran.text)


if __name__ == "__main__":
    asyncio.run(main())
