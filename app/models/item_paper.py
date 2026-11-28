"""PLAN step 15: what the Hub looked for online for one bought item, and what it found. One row per item and paper
sought (manual, warranty terms, return policy, how to return): the paper filed (or none found), where it came from,
until when it is kept, and, once taken out of use, when and the note left on the item."""

from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.models.strict import RefusesUnknownFields


class ItemPaper(RefusesUnknownFields, SQLModel, table=True):
    __tablename__ = "item_papers"

    id: Optional[int] = Field(default=None, primary_key=True)
    purchase_document_id: int = Field(foreign_key="documents.id", index=True)   # the invoice or order it was bought on
    item_name: str
    sought: str                                     # manual | warranty_terms | return_policy | return_how
    document_id: Optional[int] = Field(default=None, foreign_key="documents.id", index=True)   # None: nothing found
    url: Optional[str] = None
    until: Optional[date] = None                    # kept until (return period / warranty end); None: kept
    looked_at: datetime = Field(default_factory=datetime.utcnow)
    why: str = ""                                   # nothing found, or how `until` was set, in plain words
    removed_at: Optional[datetime] = None
    note: str = ""                                  # the note left on the item when it was taken out of use
