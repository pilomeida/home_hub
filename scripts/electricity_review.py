"""The quarterly electricity review's two steps on the Hub (PLAN step 18b-18f), called by the scheduled run on
Pedro's computer over SSH. Only electricity bill figures leave the server, never the database.

    python scripts/electricity_review.py compute < input.json > review.json
        input: {"since": "yyyy-mm-dd" (optional), "offers": [offer, ...], "regulated": [{"start", "end", "per_day",
        "per_kwh"}, ...]}; each offer in the shape of app/data/electricity_offers/*.json. The offers kept there
        (the one we are on) are always added. Prints the review as JSON: every bill's figures, each offer priced on
        every bill, the totals by season, the off-peak share and break-even, the running total against the
        regulated tariff (printed or computed, and the check of ours against the printed one), the missing and held
        bills, and every check that failed, in plain words.
    python scripts/electricity_review.py land --quarter 2027-Q1 --for EMAIL --summary "..." [--deck-url URL]
        [--workbook PATH]
        The run's last step: the heads-up on Home (and one Telegram message), until EMAIL says they have gone
        through it.
Run on the VPS, from the app folder, as the app's user."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session  # noqa: E402

from app.services import electricity_offers as eo  # noqa: E402
from app.services import electricity_review as er  # noqa: E402
from app.services import electricity_reviews as reviews  # noqa: E402


def _bill(b: er.BillFigures) -> dict:
    return {
        "period": b.period, "start": b.start.isoformat() if b.start else None, "end": b.end.isoformat() if b.end else None,
        "supplier": b.supplier, "kwh": b.kwh, "kwh_by_vat": {str(k): v for k, v in b.kwh_by_vat.items()}, "days": b.days,
        "kwh_by_band": b.kwh_by_band, "off_peak_share": b.off_peak_share, "energy": b.energy, "networks": b.networks,
        "other_per_kwh": b.other_per_kwh, "power": b.power, "social_discount": b.social_discount, "levies": b.levies,
        "vat": b.vat, "total": b.total, "rebuilt": b.rebuilt, "method_ok": b.method_ok, "per_kwh": b.per_kwh,
        "per_day": b.per_day, "vs_regulated_printed": b.vs_regulated, "offers": {},
    }


def compute(session: Session, payload: dict, today: date) -> dict:
    since = date.fromisoformat(payload["since"]) if payload.get("since") else None
    review = er.build(session, today, since)
    problems: list[str] = []
    if review.unread:
        problems.append(f"{review.unread} bill(s) were read before the Hub kept each line; read them again "
                        "(scripts/reread_utility_bills.py) and run the review again.")
    if review.held:
        problems.append(f"{review.held} bill(s) don't add up and wait on Waiting for you; they are left out.")
    for b in review.method_failures:
        problems.append(f"The bill of {b.period} rebuilt from its lines gives €{b.rebuilt:.2f}, not its €{b.total:.2f}; "
                        "the offers priced on it are not to be trusted.")
    problems += [str(g)[0].upper() + str(g)[1:] + "." for g in review.gaps]

    docs = eo.ours() + [eo.OfferDoc.from_dict(o) for o in payload.get("offers", [])]
    usable = []
    for doc in docs:
        failures = eo.check(doc)
        if failures:
            problems += failures + [f"{doc.name} is left out: its prices do not give its own ficha's examples."]
            continue
        usable.append((doc, doc.offer("discounted")))
        if doc.full and doc.discount_months:
            usable.append((doc, doc.offer("full")))

    share = review.off_peak_share
    bills = [_bill(b) for b in review.bills]
    for out, b in zip(bills, review.bills):
        for doc, offer in usable:
            try:
                out["offers"][offer.name] = er.reprice(b, offer, share)
            except ValueError as exc:
                out["offers"][offer.name] = None
                problems.append(f"{offer.name} on the bill of {b.period}: {exc}.")

    regulated_rows = [er.DatedPrices(date.fromisoformat(r["start"]), date.fromisoformat(r["end"]) if r.get("end") else None,
                                     r["per_day"], r["per_kwh"]) for r in payload.get("regulated", [])]
    checks, regulated_ok = [], False
    if regulated_rows:
        try:
            checks = er.regulated_checks(review.bills, regulated_rows)
            regulated_ok = bool(checks) and all(c.ok for c in checks)
            if not regulated_ok:
                problems.append("Our regulated-tariff figure does not match what the bills print"
                                + ("" if checks else " (no bill prints it)")
                                + "; only the printed figures are used.")
        except ValueError as exc:
            problems.append(f"The regulated tariff could not be computed: {exc}.")
    running, total = [], 0.0
    for out, b in zip(bills, review.bills):
        figure = b.vs_regulated
        source = "printed"
        if figure is None and regulated_ok:
            figure, source = round(b.total - er.reprice(b, er.regulated_offer(b, regulated_rows)), 2), "computed"
        if figure is not None:
            total += figure
            running.append({"period": b.period, "vs_regulated": figure, "source": source, "running": round(total, 2)})

    break_even = None
    singles = [o for _, o in usable if not o.two_rate]
    twos = [o for _, o in usable if o.two_rate]
    if singles and twos:
        break_even = {"single": singles[0].name, "two_rate": twos[0].name,
                      "share": er.break_even_off_peak(singles[0], twos[0], review.kwh, review.days)}
    return {
        "computed_on": today.isoformat(), "since": since.isoformat() if since else None,
        "bills": bills, "kwh": review.kwh, "cost": review.cost, "days": review.days,
        "social_discount": review.social_discount, "off_peak_share": share, "by_season": review.by_season(),
        "offers": [{"name": o.name, "supplier": d.supplier, "priced_on": d.priced_on.isoformat(), "url": d.url,
                    "discount_months": d.discount_months, "lock_in_months": d.lock_in_months,
                    "conditions": d.conditions, "total": round(sum(x["offers"].get(o.name) or 0 for x in bills), 2)}
                   for d, o in usable],
        "vs_regulated": running,
        "regulated_checks": [{"period": c.period, "printed": c.printed, "computed": c.computed, "ok": c.ok}
                             for c in checks],
        "break_even": break_even, "held": review.held, "unread": review.unread,
        "gaps": [str(g) for g in review.gaps], "problems": problems,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="step", required=True)
    sub.add_parser("compute")
    land = sub.add_parser("land")
    land.add_argument("--quarter", required=True)
    land.add_argument("--for", dest="for_email", required=True)
    land.add_argument("--summary", required=True)
    land.add_argument("--deck-url")
    land.add_argument("--workbook")
    args = parser.parse_args()
    from app.db import engine
    with Session(engine) as session:
        if args.step == "compute":
            print(json.dumps(compute(session, json.load(sys.stdin), date.today()), ensure_ascii=False, indent=1))
            return
        year, q = args.quarter.split("-Q")
        review = reviews.land(session, quarter=args.quarter, due=reviews.due_on(int(year), int(q)),
                              summary=args.summary, for_email=args.for_email, deck_url=args.deck_url,
                              workbook_path=args.workbook)
        print(f"landed the electricity review for {review.quarter}; it is on Home until it is marked as gone through")


if __name__ == "__main__":
    main()
