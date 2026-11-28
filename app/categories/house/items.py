"""House item cards and Reference section.

Every document/record about one appliance/gear item (manual, warranty,
maintenance logs) is grouped by its item_name into one card; floor plans
and ownership documents form the Reference section. Built from
domain_entries() (documents and records alike, the source of truth); an
item's wiki page is linked, not read."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from sqlmodel import Session, select

from app.categories.entries import SourceEntry, category_entries
from app.categories.fields import field_date
from app.categories.house.kinds import (
    ITEM_KINDS, ITEM_TYPE_KINDS, ITEM_PAGE_TYPE, HouseKind,
)
from app.categories.house.warranty import REMINDER_LEAD_DAYS, effective_warranty_expiry
from app.models.document import Document, DocumentStatus, PaperItem
from app.models.category import Category
from app.services.wiki_store import PageRef, find_page, normalize_entity_key

KIND_SECTION_TITLES = {
    HouseKind.HOUSE_APPLIANCE.value: "House Appliances",
    HouseKind.OUTDOOR_GEAR.value: "Outdoor Gear",
}
OTHER_ITEMS_TITLE = "Other items"
NO_ROOM_TITLE = "No room set"
REFERENCE_TITLES = {
    HouseKind.FLOOR_PLAN.value: "Floor plans",
    HouseKind.OWNERSHIP_DOCUMENT.value: "Ownership documents",
}


@dataclass
class ItemCard:
    key: str
    name: str
    kind: Optional[str] = None
    room: Optional[str] = None
    documents: list[SourceEntry] = field(default_factory=list)
    warranty_expiry: Optional[date] = None
    warranty_assumed: bool = False
    last_serviced: Optional[date] = None
    wiki_page_id: Optional[int] = None
    notes: list[str] = field(default_factory=list)      # papers taken out of use, and why (PLAN step 15)

    @property
    def anchor(self) -> str:
        return "item-" + self.key.replace(" ", "-")

    def warranty_state(self, today: date) -> Optional[str]:
        if self.warranty_expiry is None:
            return None
        if self.warranty_expiry < today:
            return "lapsed"
        if self.warranty_expiry <= today + timedelta(days=REMINDER_LEAD_DAYS):
            return "due"
        return "ok"


def house_documents(session: Session) -> list[Document]:
    return list(session.exec(
        select(Document).where(
            Document.category == Category.HOUSE,
            Document.status.in_([DocumentStatus.PROCESSED, DocumentStatus.NEEDS_ATTENTION]),
        ).order_by(Document.created_at, Document.id)
    ).all())


def _later(current: Optional[date], candidate: Optional[date]) -> Optional[date]:
    if candidate is None:
        return current
    return candidate if current is None or candidate > current else current


def _listed_items(session: Session) -> dict[int, list[PaperItem]]:
    by_document: dict[int, list[PaperItem]] = {}
    for item in session.exec(select(PaperItem).order_by(PaperItem.id)):
        by_document.setdefault(item.document_id, []).append(item)
    return by_document


def _add_listed(cards: dict[str, ItemCard], entry: SourceEntry, item: PaperItem) -> None:
    """One card per item a paper lists (PLAN step 12d): an invoice of three appliances is on three cards."""
    key = normalize_entity_key(item.name)
    card = cards.setdefault(key, ItemCard(key=key, name=item.name))
    card.documents.append(entry)
    if item.room:
        card.room = item.room
    explicit = field_date(entry.fields, "warranty_expiry")
    end = explicit or _day(item.warranty_end)
    if end is not None and (card.warranty_expiry is None or end > card.warranty_expiry):
        card.warranty_expiry, card.warranty_assumed = end, explicit is None


def _day(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def build_item_cards(session: Session) -> list[ItemCard]:
    cards: dict[str, ItemCard] = {}
    listed = _listed_items(session)
    for entry in category_entries(session, Category.HOUSE):
        if entry.paper_kind not in ITEM_KINDS:
            continue
        document_id = entry.document.id if entry.document is not None else None
        if document_id in listed:
            for item in listed[document_id]:
                _add_listed(cards, entry, item)
            continue
        fields = entry.fields
        name = (fields.get("item_name") or "").strip()
        if not name:
            continue
        key = normalize_entity_key(name)
        card = cards.setdefault(key, ItemCard(key=key, name=name))
        card.name = name
        card.documents.append(entry)
        if entry.paper_kind in ITEM_TYPE_KINDS:
            card.kind = entry.paper_kind
        if fields.get("room"):
            card.room = fields["room"]
        warranty = effective_warranty_expiry(fields) if entry.paper_kind == HouseKind.WARRANTY_INVOICE.value else None
        if warranty is not None and (card.warranty_expiry is None or warranty.date > card.warranty_expiry):
            card.warranty_expiry, card.warranty_assumed = warranty.date, warranty.assumed
        card.last_serviced = _later(card.last_serviced, field_date(fields, "service_date"))
    from app.models.item_paper import ItemPaper
    removed: dict[str, list[str]] = {}
    for row in session.exec(select(ItemPaper).where(ItemPaper.removed_at.is_not(None)).order_by(ItemPaper.id)):
        removed.setdefault(normalize_entity_key(row.item_name), []).append(row.note)
    for card in cards.values():
        page = find_page(session, PageRef(ITEM_PAGE_TYPE, card.name, card.key))
        card.wiki_page_id = page.id if page is not None else None
        card.notes = removed.get(card.key, [])
    return sorted(cards.values(), key=lambda c: c.name.lower())


def group_item_cards(cards: list[ItemCard], group_by: str) -> list[tuple[str, list[ItemCard]]]:
    if group_by == "room":
        rooms: dict[str, list[ItemCard]] = {}
        for card in cards:
            rooms.setdefault(card.room or NO_ROOM_TITLE, []).append(card)
        titles = sorted((t for t in rooms if t != NO_ROOM_TITLE), key=str.lower)
        if NO_ROOM_TITLE in rooms:
            titles.append(NO_ROOM_TITLE)
        return [(title, rooms[title]) for title in titles]
    sections = [(title, [c for c in cards if c.kind == kind]) for kind, title in KIND_SECTION_TITLES.items()]
    others = [c for c in cards if c.kind is None]
    if others:
        sections.append((OTHER_ITEMS_TITLE, others))
    return sections


def reference_sections(session: Session) -> list[tuple[str, list[SourceEntry]]]:
    entries = category_entries(session, Category.HOUSE)
    return [
        (title, [e for e in entries if e.paper_kind == kind])
        for kind, title in REFERENCE_TITLES.items()
    ]


def describe_age(since: date, today: date) -> str:
    days = (today - since).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 60:
        return f"{days} days ago"
    if days < 730:
        return f"{days // 30} months ago"
    return f"{days // 365} years ago"
