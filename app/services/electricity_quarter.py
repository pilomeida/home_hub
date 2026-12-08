"""The quarterly electricity review, run by the Hub on the server (PLAN step 18h; Pedro, 2026-12-08: it runs on the
VPS as part of the Hub). It follows the steps of the 2026-12-07 analysis:

1-2. every electricity bill, read line by line and checked (step 17); held and missing bills are named;
3-5. each bill's figures, the bill rebuilt from its lines (it must give the printed total), seasons, the social
     discount, the off-peak share (`electricity_review.py`);
6.   the market: each supplier's offer and ERSE's regulated prices, found online and read by the AI
     (`electricity_market.py`); an offer counts only if its prices give its own ficha's examples, regulated prices
     only where they agree with what the bills print;
7.   every offer priced on our own bills, the break-even off-peak share, the running total against the regulated
     tariff, when the discount we are on ends;
8.   the review page, the workbook (added to), and a heads-up on Home and Telegram that stays until its reader says
     they have gone through it.

Every figure and every sentence of the summary is worked out here by code; the AI only reads the offers' documents."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlmodel import Session, select

from app.services import electricity_offers as eo
from app.services import electricity_review as er
from app.services import electricity_reviews as reviews

SAVING_WORTH_A_LOOK = 50.0       # € a year: below this, switching is not worth the bother
DISCOUNT_ENDS_SOON = 120         # days: the end of the discount we are on is "the one thing" this close to it


def _bill(b: er.BillFigures) -> dict:
    return {
        "period": b.period, "start": b.start.isoformat() if b.start else None, "end": b.end.isoformat() if b.end else None,
        "supplier": b.supplier, "kwh": b.kwh, "kwh_by_vat": {str(k): v for k, v in b.kwh_by_vat.items()}, "days": b.days,
        "kwh_by_band": b.kwh_by_band, "off_peak_share": b.off_peak_share, "energy": b.energy, "networks": b.networks,
        "other_per_kwh": b.other_per_kwh, "power": b.power, "social_discount": b.social_discount, "levies": b.levies,
        "vat": b.vat, "total": b.total, "rebuilt": b.rebuilt, "method_ok": b.method_ok, "per_kwh": b.per_kwh,
        "per_day": b.per_day, "vs_regulated_printed": b.vs_regulated, "offers": {},
    }


def _rows(regulated: list) -> list[er.DatedPrices]:
    return [er.DatedPrices(date.fromisoformat(r["start"]), date.fromisoformat(r["end"]) if r.get("end") else None,
                           r["per_day"], r["per_kwh"]) for r in regulated]


def compute(session: Session, payload: dict, today: date) -> dict:
    """The review as plain data: {"since"?, "offers": [offer dicts], "regulated": [dated rows]} in."""
    since = date.fromisoformat(payload["since"]) if payload.get("since") else None
    review = er.build(session, today, since)
    problems: list[str] = []
    alerts: list[str] = []                                  # what makes figures untrustworthy: said first on Home
    if review.unread:
        alerts.append(f"{review.unread} bill(s) were read before the Hub kept each line, so they are left out; they "
                      "are read again on the next run once scripts/reread_utility_bills.py has run.")
    if review.held:
        alerts.append(f"{review.held} bill(s) don't add up and wait on Waiting for you; they are left out until "
                      "someone reads them again or accepts them.")
    for b in review.method_failures:
        alerts.append(f"The bill of {b.period} rebuilt from its lines gives €{b.rebuilt:.2f}, not its €{b.total:.2f}; "
                      "the offers priced on it are not to be trusted.")
    problems += [str(g)[0].upper() + str(g)[1:] + "." for g in review.gaps]

    docs = [(d, True) for d in eo.ours()] + [(eo.OfferDoc.from_dict(o), False) for o in payload.get("offers", [])]
    usable = []
    rules = eo.tax_rules(review.bills)
    for doc, ours in docs:
        failures = eo.check(doc, rules)
        if failures:
            problems += failures + [f"{doc.name} is left out: its prices do not give its own ficha's examples"
                                    + (f" ({doc.url})." if doc.url else ".")]
            continue
        usable.append((doc, doc.offer("discounted"), ours))
        if doc.full and doc.discount_months:
            usable.append((doc, doc.offer("full"), ours))

    share = review.off_peak_share
    bills = [_bill(b) for b in review.bills]
    for out, b in zip(bills, review.bills):
        for doc, offer, _ in usable:
            try:
                out["offers"][offer.name] = er.reprice(b, offer, share)
            except ValueError as exc:
                out["offers"][offer.name] = None
                problems.append(f"{offer.name} on the bill of {b.period}: {exc}.")

    # The regulated tariff: our figure is used only where ERSE's prices cover the bill, and only if it agrees with
    # every bill that prints its own (Q2). Bills that print none and no check possible: used, and said.
    rows = _rows(payload.get("regulated", []))
    checks: list[er.RegulatedCheck] = []
    covered: dict[str, float] = {}
    for b in review.bills:
        try:
            computed = round(b.total - er.reprice(b, er.regulated_offer(b, rows)), 2) if rows else None
        except ValueError:
            computed = None
        if computed is None:
            continue
        covered[b.period] = computed
        if b.vs_regulated is not None:
            checks.append(er.RegulatedCheck(b.period, b.vs_regulated, computed))
    regulated_ok = all(c.ok for c in checks)
    if covered and not regulated_ok:
        bad = [c for c in checks if not c.ok]
        problems.append(f"Our regulated-tariff figure does not match what {len(bad)} bill(s) print (e.g. "
                        f"{bad[0].period}: printed €{bad[0].printed:.2f}, ours €{bad[0].computed:.2f}); only the "
                        "printed figures are used.")
    elif covered and not checks:
        problems.append("ERSE's regulated prices could not be checked against any bill (none of the bills they cover "
                        "prints its difference to the regulated tariff); the figures computed from them are marked so.")
    running, total = [], 0.0
    for b in review.bills:
        figure, source = b.vs_regulated, "printed"
        if figure is None and regulated_ok and b.period in covered:
            figure, source = covered[b.period], "computed" if checks else "computed, not checked"
        if figure is not None:
            total += figure
            running.append({"period": b.period, "vs_regulated": figure, "source": source, "running": round(total, 2)})

    break_even = None
    singles = [o for _, o, _ in usable if not o.two_rate]
    twos = [o for _, o, _ in usable if o.two_rate]
    if singles and twos and review.kwh:
        break_even = {"single": singles[0].name, "two_rate": twos[0].name,
                      "share": er.break_even_off_peak(singles[0], twos[0], review.kwh, review.days)}
    offers = [{"name": o.name, "supplier": d.supplier, "ours": ours, "priced_on": d.priced_on.isoformat(),
               "url": d.url, "discount_months": d.discount_months, "lock_in_months": d.lock_in_months,
               "conditions": d.conditions, "after_discount": o.name != d.name,
               "total": round(sum(x["offers"].get(o.name) or 0 for x in bills), 2)}
              for d, o, ours in usable]
    discount_end = None
    for d, _, ours in usable:
        if ours and d.discount_months:
            discount_end = {"offer": d.name, "months": d.discount_months, "started_on": d.started_on,
                            "ends_on": _add_months(date.fromisoformat(d.started_on), d.discount_months).isoformat()
                            if d.started_on else None}
            break
    return {
        "computed_on": today.isoformat(), "since": since.isoformat() if since else None,
        "bills": bills, "kwh": review.kwh, "cost": review.cost, "days": review.days,
        "social_discount": review.social_discount, "off_peak_share": share, "by_season": review.by_season(),
        "offers": sorted(offers, key=lambda o: o["total"]), "vs_regulated": running,
        "regulated_checks": [{"period": c.period, "printed": c.printed, "computed": c.computed, "ok": c.ok}
                             for c in checks],
        "break_even": break_even, "discount_end": discount_end, "held": review.held, "unread": review.unread,
        "gaps": [str(g) for g in review.gaps], "alerts": alerts, "problems": problems,
    }


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    year, month = d.year + m // 12, m % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


def _eur(v: float) -> str:
    return f"€{abs(v):,.2f}"


def summary(figures: dict, quarter: str, today: date) -> str:
    """Three to five plain sentences, all from the figures: what the bills cost, against the best offer and the
    regulated tariff, and the one thing to look at."""
    bills = figures["bills"]
    if not bills:
        return (f"No electricity bill could be used for {quarter}, so there is nothing to compare. "
                + (figures["alerts"] or figures["problems"] or ["Send the bills to the Hub."])[0])
    first, last = bills[0], bills[-1]
    years = max(figures["days"], 1) / 365
    out = [f"{len(bills)} bills from {first['start'] or first['period']} to {last['end'] or last['period']}: "
           f"{figures['kwh']:,.0f} kWh for {_eur(figures['cost'])}."]
    others = [o for o in figures["offers"] if not o["after_discount"] and not o["ours"]]
    ours = next((o for o in figures["offers"] if o["ours"] and not o["after_discount"]), None)
    best = others[0] if others else None
    if best:
        gap = figures["cost"] - best["total"]
        out.append(f"The cheapest other offer found, {best['name']}, would have charged {_eur(best['total'])} for the same "
                   f"electricity, {_eur(gap)} {'less' if gap >= 0 else 'more'} than we paid.")
    if figures["vs_regulated"]:
        run = figures["vs_regulated"][-1]["running"]
        unchecked = any(r["source"] == "computed, not checked" for r in figures["vs_regulated"])
        out.append(f"Against the regulated tariff we paid {_eur(run)} {'more' if run > 0 else 'less'} over the bills "
                   + ("where it is known (from ERSE's prices, not checked against a bill)." if unchecked
                      else "where it is known."))
    out.append(_one_thing(figures, best, ours, years, today))
    return " ".join(out)


def _one_thing(figures: dict, best: Optional[dict], ours: Optional[dict], years: float, today: date) -> str:
    if figures["alerts"]:
        return "Look at first: " + figures["alerts"][0]
    end = figures.get("discount_end")
    if end and end["ends_on"] and 0 <= (date.fromisoformat(end["ends_on"]) - today).days <= DISCOUNT_ENDS_SOON:
        return (f"The one thing: the {end['months']}-month discount on {end['offer']} ends on {end['ends_on']}; "
                "the review page shows what the year after costs and the offers to compare.")
    if end and not end["started_on"]:
        return ("The one thing: tell the Hub the date we moved to " + end["offer"]
                + " (PLAN, Waiting on Pedro), so it can say when the discount ends.")
    if best and ours and best["name"] != ours["name"]:
        a_year = (ours["total"] - best["total"]) / years
        if a_year >= SAVING_WORTH_A_LOOK:
            return f"The one thing: {best['name']} would save about {_eur(a_year)} a year; the review page has its terms."
    return "Nothing needs doing this quarter."


# --- the run ---------------------------------------------------------------------------------------------------------

@dataclass
class Ran:
    quarter: Optional[str] = None
    landed: bool = False
    text: str = ""


def due_quarter(session: Session, today: date) -> Optional[tuple[str, date]]:
    """The latest quarter due with no review landed (one review covers every bill, so earlier ones are not redone)."""
    from app.models.electricity_review import ElectricityReview
    landed = set(session.exec(select(ElectricityReview.quarter)).all())
    due = [(q, d) for q, d in reviews.quarters_due(today) if q not in landed]
    return due[-1] if due else None


def known_regulated(session: Session, found: list) -> list:
    """ERSE prices found now, plus those found by earlier reviews for periods not found now (older bills)."""
    import json
    from app.models.electricity_review import ElectricityReview
    rows = {r["start"]: r for r in found}
    for review in session.exec(select(ElectricityReview).order_by(ElectricityReview.due_on.desc())).all():
        for r in json.loads(review.figures_json or "{}").get("regulated_rows", []):
            rows.setdefault(r["start"], r)
    return sorted(rows.values(), key=lambda r: r["start"])


async def run_due(session: Session, today: date, *, client=None, gateway=None, for_email: str = "",
                  workbook_folder=None, force_quarter: Optional[str] = None, land: bool = True) -> Ran:
    """Runs the review for the quarter that is due, if any. Raises SearchNotConfigured when the market cannot be
    looked at; nothing lands then (the job says so and tries again the next day)."""
    import json
    from app.llm_gateway import get_gateway
    from app.services import electricity_market as market
    from app.services.electricity_workbook import add_quarter
    from app.services.web_search import get_search_client
    if force_quarter:
        year, q = force_quarter.split("-Q")
        due = (force_quarter, reviews.due_on(int(year), int(q)))
    else:
        due = due_quarter(session, today)
    if due is None:
        quarter, on = reviews.current_quarter(today)
        return Ran(text=f"No electricity review is due; the next, {quarter}, is due {on.isoformat()}.")
    quarter, due_on = due
    found = await market.survey(client or get_search_client(), gateway or get_gateway(), today)
    regulated = known_regulated(session, found.regulated)
    figures = compute(session, {"offers": found.offers, "regulated": regulated}, today)
    figures["problems"] = found.problems + figures["problems"]
    figures["regulated_rows"], figures["regulated_url"] = regulated, found.regulated_url
    figures["quarter"], figures["due_on"] = quarter, due_on.isoformat()
    text = summary(figures, quarter, today)
    if not land:
        return Ran(quarter, False, text + "\n\n" + json.dumps(figures, ensure_ascii=False, indent=1))
    copy = add_quarter(figures, quarter, workbook_folder)
    reviews.land(session, quarter=quarter, due=due_on, summary=text, for_email=for_email, figures=figures,
                 workbook_file=str(copy))
    return Ran(quarter, True, f"The electricity review for {quarter} landed: {text}")

