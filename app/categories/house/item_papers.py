"""PLAN step 15: a purchase brings its own papers. For an item bought (a row of a filed House purchase paper) the Hub
goes online and finds its manual, its warranty terms, the shop's return policy and how to return it; each becomes an
ordinary paper filed under the item (a PDF kept as it is, a web page made into a PDF), so the wiki, search and Ask
know it. Return papers are taken out of use once the return period ends, warranty terms once the warranty ends; each
leaves a dated note on the item's wiki page (the purchase paper is its source).

What the AI does is checked by code (Q1): it only picks among the results the search gave, its return period is a
whole number of days, and the dates are worked out here. The purchase paper is read at its own privacy level; the
search and the pages found are public and go at the lowest level."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from sqlmodel import Session, select

from app.categories.fields import field_date, load_fields
from app.categories.house.kinds import HouseKind, ITEM_PAGE_TYPE
from app.categories.house.warranty import effective_warranty_expiry
from app.models.category import Category
from app.models.document import Document, DocumentSource, DocumentStatus, PaperItem
from app.models.item_paper import ItemPaper
from app.services.json_utils import strip_json_fences

logger = logging.getLogger(__name__)

ITEMS_PER_RUN = 2                       # each item costs about 8 searches and 6 small AI calls
RETURN_LOOK_DAYS = 45                   # a purchase older than this has no return period left worth a policy
ONLINE_RETURN_DAYS = 14                 # the EU minimum for an online purchase, from delivery
DELIVERY_DAYS = 7                       # delivery assumed within a week when a period counts from delivery
MAX_PAGE_CHARS = 60_000
MIN_PAGE_CHARS = 300
HUB = "Home Hub"


@dataclass(frozen=True)
class Sought:
    key: str
    label: str                          # in plain words, for the note and the name
    kind: str                           # the paper kind it is filed as
    needs_shop: bool = False


SOUGHT = (
    Sought("manual", "Manual", HouseKind.HOUSE_APPLIANCE.value),
    Sought("warranty_terms", "Warranty terms", HouseKind.WARRANTY_TERMS.value),
    Sought("return_policy", "Return policy", HouseKind.RETURN_POLICY.value, needs_shop=True),
    Sought("return_how", "How to return", HouseKind.RETURN_POLICY.value, needs_shop=True),
)
TAKEN_OUT = {"return_policy", "return_how", "warranty_terms"}


@dataclass
class Purchase:
    """What the search needs to know of one item bought."""
    document: Document
    item: str
    room: str = ""
    bought: Optional[date] = None
    shop: str = ""
    shop_site: str = ""
    brand: str = ""
    model: str = ""
    online: bool = False
    item_kind: str = HouseKind.HOUSE_APPLIANCE.value
    warranty_end: Optional[date] = None


@dataclass
class Run:
    items: int = 0
    filed: int = 0
    not_found: int = 0
    removed: int = 0
    problems: list[str] = field(default_factory=list)


# --- which items ---------------------------------------------------------------------------------------------------

def _purchase_papers(session: Session) -> list[Document]:
    return list(session.exec(select(Document).where(
        Document.category == Category.HOUSE, Document.paper_kind == HouseKind.WARRANTY_INVOICE.value,
        Document.status == DocumentStatus.PROCESSED).order_by(Document.id)))


def items_to_look_for(session: Session) -> list[tuple[Document, str, str, Optional[str]]]:
    """(purchase paper, item, room, its own warranty end) for every item bought not looked for yet."""
    looked = {(r.purchase_document_id, r.item_name) for r in session.exec(select(ItemPaper))}
    out = []
    for doc in _purchase_papers(session):
        rows = list(session.exec(select(PaperItem).where(PaperItem.document_id == doc.id).order_by(PaperItem.id)))
        fields = load_fields(doc)
        items = [(r.name, r.room or "", r.warranty_end) for r in rows] or (
            [(fields["item_name"], fields.get("room") or "", None)] if fields.get("item_name") else [])
        out.extend((doc, name, room, end) for name, room, end in items if (doc.id, name) not in looked)
    return out


# --- the AI ----------------------------------------------------------------------------------------------------------

_DESCRIBE_SYSTEM = """You read a purchase paper (an invoice, a receipt or an online order confirmation) and the name \
of one item on it. Answer ONLY with JSON:
{"shop": the seller's short name or "", "shop_site": the seller's website domain (e.g. "worten.pt") or "",
 "brand": the item's maker or "", "model": the item's model name or number or "", "online": true if it was bought \
online (an order confirmation, a web shop), else false, "indoor": false only for outdoor or garden equipment}"""

_PICK_SYSTEM = """You choose, among web search results, the one page that is what is asked for, for this exact \
purchase. Prefer the maker's or the shop's own site, a PDF for a manual, Portuguese or English. A result about \
another product, another shop, a forum or a shop selling it is not it. Answer ONLY with JSON: {"pick": the number of \
the result, or null if none is it}"""

_RETURN_SYSTEM = """You read a shop's return policy. Answer ONLY with JSON: {"days": the number of days a customer \
has to return a product (the general rule; null if the text states none), "from": "delivery" or "purchase" (what the \
days count from; "delivery" if unclear)}"""


async def _ask(gateway, system: str, user: str, *, sensitivity: Optional[str] = None) -> dict:
    from app.llm_gateway import CLASSIFICATION
    result = await gateway.run(CLASSIFICATION, system, user, sensitivity=sensitivity, max_tokens=400)
    try:
        answer = json.loads(strip_json_fences(result.text or ""))
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _low() -> str:
    from app.privacy.tiers import Tier
    return Tier.LOW.value


def _short(value, size: int = 80) -> str:
    return " ".join(value.split())[:size] if isinstance(value, str) else ""


async def describe(session: Session, document: Document, item: str, room: str, warranty_end: Optional[str],
                   gateway) -> Purchase:
    """The purchase as the search needs it: the paper's own text read at its own level (D16), checked by code."""
    from app.privacy.scope import privacy_scope
    from app.services.paper_search import text_row
    fields = load_fields(document)
    row = text_row(session, document.id)
    text = ((row.text if row is not None else "") or "")[:6000]
    answer = {}
    if text.strip():
        with privacy_scope(session, document.category, document.paper_kind):
            answer = await _ask(gateway, _DESCRIBE_SYSTEM, f"Item: {item}\n\nThe paper:\n{text}")
    site = _short(answer.get("shop_site"), 60).lower().removeprefix("https://").removeprefix("http://")
    site = site.removeprefix("www.").split("/")[0]
    expiry = effective_warranty_expiry({**fields, **({"warranty_expiry": warranty_end} if warranty_end else {})})
    return Purchase(
        document=document, item=item, room=room,
        bought=field_date(fields, "purchase_date") or document.created_at.date(),
        shop=_short(answer.get("shop"), 60), shop_site=site if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", site) else "",
        brand=_short(answer.get("brand"), 60), model=_short(answer.get("model"), 60),
        online=answer.get("online") is True,
        item_kind=HouseKind.OUTDOOR_GEAR.value if answer.get("indoor") is False else HouseKind.HOUSE_APPLIANCE.value,
        warranty_end=expiry.date if expiry else None)


def queries(p: Purchase, sought: Sought) -> list[str]:
    thing = " ".join(x for x in (p.brand, p.model) if x) or p.item
    shop = p.shop_site or p.shop
    return {
        "manual": [f"{thing} manual pdf", f"{thing} manual de instruções"],
        "warranty_terms": [f"{p.brand or thing} garantia condições Portugal", f"{thing} warranty terms"],
        "return_policy": [f"{shop} política de devoluções", f"{shop} return policy"],
        "return_how": [f"{shop} como devolver encomenda", f"{shop} how to return an order"],
    }[sought.key]


async def pick(p: Purchase, sought: Sought, results, gateway) -> Optional[int]:
    listing = "\n".join(f"{n}. {r.title}\n   {r.url}\n   {r.snippet[:300]}" for n, r in enumerate(results, 1))
    ask = (f"Asked for: {sought.label} for {p.item}" + (f" (maker {p.brand}, model {p.model})" if p.brand else "")
           + (f", bought at {p.shop or p.shop_site}" if sought.needs_shop else "") + f"\n\nResults:\n{listing}")
    choice = (await _ask(gateway, _PICK_SYSTEM, ask, sensitivity=_low())).get("pick")
    return choice - 1 if isinstance(choice, int) and not isinstance(choice, bool) and 1 <= choice <= len(results) else None


async def return_until(p: Purchase, text: str, gateway) -> tuple[date, str]:
    """The last day of the return period, and how it was set (in words)."""
    answer = await _ask(gateway, _RETURN_SYSTEM, text[:12000], sensitivity=_low())
    days, start = answer.get("days"), answer.get("from")
    bought = p.bought or date.today()
    if isinstance(days, int) and not isinstance(days, bool) and 1 <= days <= 365:
        if start == "purchase":
            return bought + timedelta(days=days), f"{days} days from the purchase on {bought.isoformat()}, as the policy says"
        return (bought + timedelta(days=DELIVERY_DAYS + days),
                f"{days} days from delivery, as the policy says (delivery taken as within a week of {bought.isoformat()})")
    if p.online:
        return (bought + timedelta(days=DELIVERY_DAYS + ONLINE_RETURN_DAYS),
                f"the policy states no period, so the EU minimum for an online purchase: {ONLINE_RETURN_DAYS} days "
                f"from delivery (taken as within a week of {bought.isoformat()})")
    return bought + timedelta(days=ONLINE_RETURN_DAYS), (
        f"the policy states no period; kept {ONLINE_RETURN_DAYS} days from the purchase on {bought.isoformat()}")


# --- the paper -------------------------------------------------------------------------------------------------------

def _is_pdf(page) -> bool:
    return page.content[:5] == b"%PDF-" or "pdf" in page.content_type.lower()


async def fetch(client, url: str) -> tuple[bytes, str]:
    """(PDF, its text) for a page: a PDF as it is; a web page as a PDF the Hub makes of its text (step 14)."""
    from app.channels.email_paper import html_to_text, text_pdf, tidy
    page = await client.download(url)
    if _is_pdf(page):
        return page.content, ""
    body = page.content.decode("utf-8", "replace")
    text = html_to_text(body) if "<" in body[:2000] else tidy(body)
    if len(text) < MIN_PAGE_CHARS * 3:                   # a page that builds itself in the browser
        text = tidy(await client.page_text(url)) or text
    text = text[:MAX_PAGE_CHARS]
    if len(text) < MIN_PAGE_CHARS:
        return b"", ""
    header = f"Found online by the Home Hub on {date.today().isoformat()}\nFrom: {page.url}"
    return text_pdf(header, text), text


def _name(p: Purchase, sought: Sought) -> str:
    from app.services.paper_names import filed_name, short_party
    who = short_party(p.shop) if sought.needs_shop else short_party(p.brand)
    return filed_name(paper_date=date.today().isoformat(), received=date.today(), kind=sought.label,
                      what=" ".join(x for x in (who, p.item) if x), who=None)


async def _file(session: Session, p: Purchase, sought: Sought, content: bytes, url: str,
                until: Optional[date]) -> Optional[Document]:
    from app.services import subjects
    from app.services.ingestion import Classification, IncomingFile, finalize_document, receive_file
    from app.models.subject import SubjectKind
    from app.services.paper_search import after_filing
    received = receive_file(session, IncomingFile(filename=_name(p, sought) + ".pdf", content=content,
                                                  source=DocumentSource.WEB, uploaded_by=HUB))
    document = received.document
    if received.duplicate:
        return document if document.status == DocumentStatus.PROCESSED else None
    kind = p.item_kind if sought.key == "manual" else sought.kind
    fields = {"item_name": p.item, "source_url": url[:300]}
    if p.room:
        fields["room"] = p.room
    if kind == HouseKind.RETURN_POLICY.value and until:
        fields["return_until"] = until.isoformat()
    await finalize_document(session, document, Classification(Category.HOUSE, kind, fields))
    thing = subjects.register(session, SubjectKind.THING, p.item)
    session.add(PaperItem(document_id=document.id, name=p.item, room=p.room or None,
                          subject_id=thing.id if thing is not None else None))
    document.tags_json = json.dumps([sought.label.lower(), "found online"] + ([p.shop] if p.shop else []),
                                    ensure_ascii=False)
    session.add(document)
    session.commit()
    after_filing(session, document)
    return document


async def look_for(session: Session, p: Purchase, client, gateway, run: Run) -> None:
    """Every paper sought for one item; one ItemPaper row each, found or not."""
    from app.services.web_search import WebError
    today = date.today()
    for sought in SOUGHT:
        row = ItemPaper(purchase_document_id=p.document.id, item_name=p.item, sought=sought.key)
        if sought.needs_shop and not (p.shop or p.shop_site):
            row.why = "Not looked for: the purchase paper does not say which shop it was bought from."
        elif sought.needs_shop and p.bought and (today - p.bought).days > RETURN_LOOK_DAYS:
            row.why = f"Not looked for: bought on {p.bought.isoformat()}, so any return period is long over."
        elif sought.key == "warranty_terms" and p.warranty_end and p.warranty_end < today:
            row.why = f"Not looked for: the warranty ended on {p.warranty_end.isoformat()}."
        else:
            try:
                await _find_one(session, p, sought, client, gateway, row)
            except WebError as exc:
                row.why = f"Not found this time: {exc}. It is looked for again on a later run."
                run.problems.append(f"{p.item}, {sought.label.lower()}: {exc}")
                continue                                  # no row: looked for again next run
        session.add(row)
        session.commit()
        run.filed += row.document_id is not None
        run.not_found += row.document_id is None


async def _find_one(session: Session, p: Purchase, sought: Sought, client, gateway, row: ItemPaper) -> None:
    seen, results = set(), []
    for query in queries(p, sought):
        for found in await client.search(query, max_results=5):
            if found.url not in seen:
                seen.add(found.url)
                results.append(found)
    choice = await pick(p, sought, results[:10], gateway) if results else None
    if choice is None:
        row.why = "Nothing found online that is this item's (or this shop's) page."
        return
    url = results[choice].url
    content, text = await fetch(client, url)
    if not content:
        row.why, row.url = "The page found had no text to keep.", url
        return
    if sought.needs_shop:
        if not text:
            from app.services.paper_search import pdf_text_of_bytes
            text = pdf_text_of_bytes(content)
        row.until, row.why = await return_until(p, text, gateway)
    elif sought.key == "warranty_terms":
        row.until = p.warranty_end
        row.why = (f"kept until the warranty ends on {p.warranty_end.isoformat()}" if p.warranty_end
                   else "kept: the warranty end is not known")
    document = await _file(session, p, sought, content, url, row.until)
    row.document_id, row.url = (document.id if document else None), url
    if document is None:
        row.why = "Already held as a paper that is not filed; nothing added."


# --- taking out of use -----------------------------------------------------------------------------------------------

def _note(row: ItemPaper, today: date) -> str:
    label = {"return_policy": "Return policy", "return_how": "How to return", "warranty_terms": "Warranty terms"}[row.sought]
    period = "the warranty" if row.sought == "warranty_terms" else "the return period"
    return (f"{label} removed on {today.isoformat()}: {period} ended on {row.until.isoformat()}. "
            f"It had been found at {row.url}.")


async def take_out_of_use(session: Session, run: Run, today: Optional[date] = None) -> None:
    """Return papers past their return period, warranty terms past the warranty end: out of the wiki, search, Ask
    and House (row and file kept, marked removed, the Hub's one rule), and a dated note on the item."""
    from app.problems import Problem, record_problem
    from app.services.paper_search import index_document
    from app.services.paper_uses import PaperInUse, filed_as, refuse_if_used
    from app.services.wiki_engine import withdraw_from_wiki
    from app.services.wiki_store import ClaimInput, PageRef, apply_claims, normalize_entity_key
    today = today or date.today()
    due = session.exec(select(ItemPaper).where(ItemPaper.sought.in_(TAKEN_OUT), ItemPaper.document_id.is_not(None),
                                               ItemPaper.removed_at.is_(None), ItemPaper.until.is_not(None),
                                               ItemPaper.until < today)).all()
    for row in due:
        document = session.get(Document, row.document_id)
        if document is not None and document.status == DocumentStatus.PROCESSED:
            try:
                refuse_if_used(session, document, what="Not removed.", takes_back=filed_as(document))
            except PaperInUse as refused:
                record_problem(session, area="House", ref=f"document:{document.id}", problem=Problem(
                    f"“{document.filename}” was not taken out of use, though its period ended on {row.until.isoformat()}.",
                    refused.problem.why, "Remove what still uses it, or keep the paper; the Hub tries again tomorrow."))
                continue
            await withdraw_from_wiki(session, document, description=f"{document.filename}: its period ended")
            document.status = DocumentStatus.DISCARDED
            session.add(document)
            session.commit()
            index_document(session, document)
        row.removed_at, row.note = datetime.utcnow(), _note(row, today)
        session.add(row)
        purchase = session.get(Document, row.purchase_document_id)
        page = PageRef(page_type=ITEM_PAGE_TYPE, title=row.item_name, entity_key=normalize_entity_key(row.item_name))
        apply_claims(session, [ClaimInput(page=page, key=f"removed_{row.sought}", value=row.note,
                                          label=f"{row.sought.replace('_', ' ').capitalize()} removed")],
                     document=purchase, category=Category.HOUSE, as_of=today,
                     description=f"{row.item_name}: {row.sought.replace('_', ' ')} taken out of use")
        session.commit()
        run.removed += 1


# --- the job ---------------------------------------------------------------------------------------------------------

async def run_once(session: Session, *, client=None, gateway=None, limit: int = ITEMS_PER_RUN,
                   today: Optional[date] = None) -> Run:
    from app.llm_gateway import get_gateway
    from app.services.web_search import get_search_client
    run = Run()
    await take_out_of_use(session, run, today)
    todo = items_to_look_for(session)[:limit]
    if not todo:
        return run
    client = client or get_search_client()             # raises SearchNotConfigured: the job says so
    gateway = gateway or get_gateway()
    for document, item, room, warranty_end in todo:
        purchase = await describe(session, document, item, room, warranty_end, gateway)
        await look_for(session, purchase, client, gateway, run)
        run.items += 1
    return run


def notes_for(session: Session, item_name: str) -> list[ItemPaper]:
    """The notes left on an item when its papers were taken out of use (shown on its House card)."""
    return list(session.exec(select(ItemPaper).where(ItemPaper.item_name == item_name,
                                                     ItemPaper.removed_at.is_not(None)).order_by(ItemPaper.id)))
