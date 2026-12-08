"""The electricity market, looked at online by the Hub each quarter (PLAN step 18h).

For each supplier in `app/data/electricity_market.json` the Hub searches the web through the gateway's search door
(only a phrase goes out: a supplier's name and "6,9 kVA", nothing of ours), the AI picks that supplier's ficha
normalizada or price table among the results, and reads it into the shape of `app/data/electricity_offers/*.json`.
The same for ERSE's regulated prices. Everything the AI reads is checked by code (Q1): the numbers must be numbers
in a plausible range, for our contracted power, and an offer is used only if its prices give its own ficha's examples
(`electricity_offers.check`, done where the review is computed). Regulated prices are used only where they agree with
what the bills print (`electricity_review.regulated_checks`). The pages are public and go at the lowest level."""

from __future__ import annotations

import json
import logging
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from app.services.json_utils import strip_json_fences

logger = logging.getLogger(__name__)

MARKET_FILE = Path(__file__).resolve().parent.parent / "data" / "electricity_market.json"
MAX_PAGE_CHARS = 40_000
PER_DAY = (0.05, 2.0)            # € a day before VAT: anything outside is a misread, not a price
PER_KWH = (0.02, 0.60)           # € a kWh before VAT


class MarketUnavailable(Exception):
    """The AI gateway could not read the pages found (a supplier outage, a spending cap): nothing is landed, the
    job tries again the next day rather than land a review with offers missing for a passing reason."""


@dataclass
class Market:
    offers: list = field(default_factory=list)          # dicts in the shape of electricity_offers/*.json
    regulated: list = field(default_factory=list)       # [{"start", "end", "per_day", "per_kwh"}]
    regulated_url: Optional[str] = None
    problems: list = field(default_factory=list)        # plain sentences: what was not found, and why


def load_market() -> dict:
    return json.loads(MARKET_FILE.read_text(encoding="utf-8"))


# --- the AI ----------------------------------------------------------------------------------------------------------

_PICK_SYSTEM = """You choose, among web search results, the one page that is asked for. Prefer the supplier's own \
site (or ERSE's for regulated prices), a PDF, the current year. A news article, a comparison site, a forum or another \
supplier's page is not it. Answer ONLY with JSON: {"pick": the number of the result, or null if none is it}"""

_OFFER_SYSTEM = """You copy a Portuguese electricity offer for a home from its ficha normalizada or price table, for \
a contracted power of {power} kVA. Copy only what is printed; never work a number out. If the document has several \
offers, take the one for {power} kVA single-rate (tarifa simples), or two-rate (bi-horária) if it has no single-rate; \
prefer a fixed price to one indexed to the wholesale market. Answer ONLY with JSON:
{{"name": the offer's name as printed, "indexed": true if its energy price follows the wholesale market (indexado, \
OMIE), false if it is fixed, "power_kva": the contracted power the prices are for (a number),
 "priced_on": the date the prices are valid from, yyyy-mm-dd, or null,
 "discounted": {{"per_day": € a day for the power, before VAT, "per_kwh": {{"single": € a kWh}} or {{"on_peak": €, \
"off_peak": €}}}} — the prices a new client pays now (with any discount),
 "full": the same shape without the discount, or null if there is no discount,
 "discount_months": how many months the discount lasts, or null,
 "lock_in_months": the months of loyalty (fidelização), 0 if none,
 "conditions": [short plain-English strings: who qualifies, direct debit, e-invoice, whether the social tariff applies],
 "examples": [{{"prices": "discounted" for the prices a new client pays now (also when there is only one set of \
prices), "full" for the prices without the discount, "kwh_month": the kWh a month of a worked example, "total_month": that \
example's € a month as printed, "vat_included": true if that figure includes VAT (com IVA), false if it is before \
VAT (sem IVA), "off_peak_share": for a two-rate example the off-peak share it assumes, as a fraction}}] — every worked \
example the document prints; [] if it prints none}}"""

_REGULATED_SYSTEM = """You copy ERSE's regulated electricity prices for a home ("tarifas transitórias" / "tarifa \
regulada", baixa tensão normal) for a contracted power of {power} kVA, single-rate (simples), before VAT. Copy only \
what is printed. Answer ONLY with JSON:
{{"rows": [{{"start": yyyy-mm-dd the prices apply from, "end": yyyy-mm-dd the last day or null if still in force, \
"per_day": € a day for the power, "per_kwh": {{"single": € a kWh}}}}]}} — [] if the document does not print them"""


async def _ask(gateway, system: str, user: str, attachment: Optional[dict] = None, max_tokens: int = 400) -> dict:
    from app.llm_gateway import CLASSIFICATION, VISION_EXTRACTION
    from app.privacy.tiers import Tier
    if attachment is not None:
        result = await gateway.run(VISION_EXTRACTION, system, user, attachments=[attachment],
                                   sensitivity=Tier.LOW.value, max_tokens=max_tokens)
    else:
        result = await gateway.run(CLASSIFICATION, system, user, sensitivity=Tier.LOW.value, max_tokens=max_tokens)
    try:
        answer = json.loads(strip_json_fences(result.text or ""))
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


async def _pick(gateway, asked: str, results) -> Optional[int]:
    listing = "\n".join(f"{n}. {r.title}\n   {r.url}\n   {r.snippet[:300]}" for n, r in enumerate(results, 1))
    choice = (await _ask(gateway, _PICK_SYSTEM, f"Asked for: {asked}\n\nResults:\n{listing}")).get("pick")
    ok = isinstance(choice, int) and not isinstance(choice, bool) and 1 <= choice <= len(results)
    return choice - 1 if ok else None


async def _search(client, queries: list[str]) -> list:
    seen, results = set(), []
    for query in queries:
        for found in await client.search(query, max_results=5):
            if found.url not in seen:
                seen.add(found.url)
                results.append(found)
    return results[:10]


def _pdf_text(content: bytes) -> str:
    try:
        import io
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(content)).pages)
    except Exception:                    # noqa: BLE001 — an unreadable PDF is sent as a file instead
        return ""


def relevant(text: str, power: float, size: int = MAX_PAGE_CHARS) -> str:
    """A long document cut to the parts around our contracted power ("6,9 kVA"), so the prices for it are what the
    AI reads (ERSE's tariff publications run to hundreds of pages)."""
    if len(text) <= size:
        return text
    import re
    marks = {f"{power:g}".replace(".", ","), f"{power:g}"}
    spots = sorted({m.start() for m in re.finditer("|".join(re.escape(x) for x in marks), text)})
    if not spots:
        return text[:size]
    keep, last_end, window = [], -1, 2500
    for i in spots:
        start, end = max(0, i - window), min(len(text), i + window)
        if start <= last_end:
            keep[-1] = (keep[-1][0], end)
        else:
            keep.append((start, end))
        last_end = end
    return "\n…\n".join(text[a:b] for a, b in keep)[:size]


PRICE = re.compile(r"\b0[,.]\d{3,}")          # a price as printed: 0,1614


async def _read(client, gateway, url: str, system: str, ask: str, power: float = 6.9) -> dict:
    """The page read by the AI: its text (a PDF's own text when it has one, cut to the parts about our power when
    long); a PDF with no text layer is sent as a file."""
    from app.channels.email_paper import html_to_text, tidy
    from app.services.document_input import build_content_block
    page = await client.download(url)
    if page.content[:5] == b"%PDF-" or "pdf" in page.content_type.lower():
        text = _pdf_text(page.content)
        if len(text.strip()) < 300 or not PRICE.search(relevant(text, power)):     # no text, or its numbers are drawings
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "page.pdf"
                path.write_bytes(page.content)
                return await _ask(gateway, system, ask, attachment=build_content_block(str(path)), max_tokens=1500)
    else:
        body = page.content.decode("utf-8", "replace")
        text = (html_to_text(body) if "<" in body[:2000] else tidy(body)) or tidy(await client.page_text(url))
    if not text.strip():
        return {}
    return await _ask(gateway, system, f"{ask}\n\nThe page ({page.url}):\n{relevant(text, power)}", max_tokens=1500)


# --- what code accepts -----------------------------------------------------------------------------------------------

def _number(value, low: float, high: float, what: str) -> float:
    if isinstance(value, str):                         # "0.4636" or "0,4636 €" as printed
        try:
            value = float(value.replace("€", "").replace(",", ".").strip())
        except ValueError:
            pass
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{what} reads {value!r}, not a price between {low} and {high}")
    return float(value)


def _prices(raw, what: str) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("per_kwh"), dict):
        raise ValueError(f"no {what} prices were read")
    per_kwh = raw["per_kwh"]
    keys = set(per_kwh)
    if keys not in ({"single"}, {"on_peak", "off_peak"}):
        raise ValueError(f"the {what} energy prices are neither single-rate nor two-rate ({sorted(keys)})")
    return {"per_day": _number(raw.get("per_day"), *PER_DAY, f"the {what} price a day"),
            "per_kwh": {k: _number(v, *PER_KWH, f"the {what} {k.replace('_', '-')} price a kWh")
                        for k, v in per_kwh.items()}}


def _date(value, today: date) -> Optional[date]:
    try:
        d = date.fromisoformat(str(value))
    except ValueError:
        return None
    return d if d <= today else None


def offer_from(answer: dict, supplier: dict, url: str, today: date, power: float) -> dict:
    """The offer as code accepts it (raises ValueError with the reason). Its ficha check comes later."""
    name = " ".join(str(answer.get("name") or "").split())[:120]
    if not name:
        raise ValueError("no offer name was read")
    read_power = answer.get("power_kva")
    if isinstance(read_power, bool) or not isinstance(read_power, (int, float)) or abs(read_power - power) > 0.01:
        raise ValueError(f"the prices read are for {read_power!r} kVA, not our {power:g} kVA")
    if answer.get("indexed") is True:
        raise ValueError("its price is indexed to the wholesale market (OMIE), so it changes every hour; only "
                         "fixed-price offers are compared")
    discounted = _prices(answer.get("discounted"), "current")
    full = _prices(answer["full"], "full") if answer.get("full") else None
    months = answer.get("discount_months")
    months = months if isinstance(months, int) and not isinstance(months, bool) and 0 < months <= 60 else None
    lock_in = answer.get("lock_in_months")
    lock_in = lock_in if isinstance(lock_in, int) and not isinstance(lock_in, bool) and 0 <= lock_in <= 60 else 0
    examples = []
    for ex in answer.get("examples") or []:
        if not isinstance(ex, dict) or ex.get("prices", "discounted") not in ("discounted", "full"):
            continue
        kwh, total = ex.get("kwh_month"), ex.get("total_month")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in (kwh, total)):
            continue
        # an example said to use full prices, where the offer has only one set, can only use those
        row = {"prices": ex.get("prices", "discounted") if full else "discounted", "kwh_month": float(kwh), "total_month": float(total),
               "vat_included": ex.get("vat_included") is True}
        share = ex.get("off_peak_share")
        if isinstance(share, (int, float)) and not isinstance(share, bool) and 0 < share < 1:
            row["off_peak_share"] = float(share)
        examples.append(row)
    priced_on = _date(answer.get("priced_on"), today) or today
    return {"name": f"{supplier['name']}: {name}" if supplier["name"].lower() not in name.lower() else name,
            "supplier": supplier["name"], "priced_on": priced_on.isoformat(), "power_kva": power, "url": url,
            "documents": [url], "discounted": discounted, "full": full, "discount_months": months if full else None,
            "lock_in_months": lock_in,
            "conditions": [" ".join(str(c).split())[:160] for c in (answer.get("conditions") or []) if str(c).strip()][:8],
            "examples": examples, "notes": f"Read by the Hub from {url} on {today.isoformat()}."}


def regulated_from(answer: dict, today: date) -> list[dict]:
    rows = []
    for raw in answer.get("rows") or []:
        if not isinstance(raw, dict):
            continue
        start = _date(raw.get("start"), date.max)
        end = _date(raw.get("end"), date.max) if raw.get("end") else None
        if start is None or (end is not None and end < start):
            continue
        prices = _prices(raw, "regulated")
        if set(prices["per_kwh"]) != {"single"}:
            continue
        rows.append({"start": start.isoformat(), "end": end.isoformat() if end else None, **prices})
    if not rows:
        raise ValueError("the page found prints no regulated prices for our power")
    return sorted(rows, key=lambda r: r["start"])


# --- the survey ------------------------------------------------------------------------------------------------------

async def find_offer(supplier: dict, client, gateway, today: date, power: float) -> dict:
    """One supplier's offer, as code accepts it (raises ValueError or WebError with the reason)."""
    kva = f"{power:g}".replace(".", ",")
    results = await _search(client, [f"{supplier['name']} ficha normalizada eletricidade {kva} kVA",
                                     f"{supplier['site']} tarifário eletricidade preços {kva} kVA"])
    if not results:
        raise ValueError("the search found nothing")
    choice = await _pick(gateway, f"{supplier['name']}'s own ficha normalizada or price table for home electricity, "
                                  f"{kva} kVA (site {supplier['site']})", results)
    if choice is None:
        raise ValueError("none of the pages found is its ficha or price table")
    url = results[choice].url
    answer = await _read(client, gateway, url, _OFFER_SYSTEM.format(power=f"{power:g}"),
                         f"Supplier: {supplier['name']}. Copy out the offer as JSON.", power)
    if not answer:
        raise ValueError(f"the page found ({url}) could not be read")
    return offer_from(answer, supplier, url, today, power)


async def find_regulated(client, gateway, today: date, power: float) -> tuple[list[dict], str]:
    kva = f"{power:g}".replace(".", ",")
    results = await _search(client, [f"ERSE tarifas transitórias eletricidade {today.year} preços BTN {kva} kVA",
                                     f"tarifa regulada eletricidade {today.year} {kva} kVA preço potência energia"])
    if not results:
        raise ValueError("the search found nothing")
    choice = await _pick(gateway, f"ERSE's regulated (transitional) home electricity prices for {today.year}, "
                                  f"{kva} kVA single-rate", results)
    if choice is None:
        raise ValueError("none of the pages found prints them")
    url = results[choice].url
    answer = await _read(client, gateway, url, _REGULATED_SYSTEM.format(power=f"{power:g}"),
                         "Copy out the regulated prices as JSON.", power)
    return regulated_from(answer, today), url


async def survey(client, gateway, today: date) -> Market:
    """Every supplier's offer and the regulated prices; what could not be found is said, never guessed. Raises
    SearchNotConfigured when the gateway cannot search at all, and MarketUnavailable when it could not read the pages
    (nothing is landed either way; the job tries again the next day)."""
    from app.llm_gateway import GatewayError
    from app.services.web_search import SearchNotConfigured, WebError
    market = load_market()
    power = float(market["power_kva"])
    out = Market()
    unavailable: list[str] = []

    async def attempt(what: str, find):
        try:
            return await find()
        except SearchNotConfigured:
            raise
        except GatewayError as exc:
            unavailable.append(f"{what} (the AI gateway answered {exc.status})")
        except (ValueError, WebError) as exc:
            out.problems.append(f"{what} {'were' if what.endswith('prices') else 'was'} not found online: {exc}")
        return None

    for supplier in market["suppliers"]:
        offer = await attempt(f"{supplier['name']}'s offer", lambda s=supplier: find_offer(s, client, gateway, today, power))
        if offer is not None:
            out.offers.append(offer)
    found = await attempt("ERSE's regulated prices", lambda: find_regulated(client, gateway, today, power))
    if found is not None:
        out.regulated, out.regulated_url = found
    if unavailable:
        raise MarketUnavailable("; ".join(unavailable))
    return out
