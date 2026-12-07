"""ElectricityReview: one quarter's electricity review, landed by the quarterly run (PLAN step 18f).

The run (a scheduled Claude task on Pedro's computer) computes the figures on the Hub, builds the deck and adds to
the workbook, then lands the review here. It shows as a card on Home for the person it is for, and goes away only
when that person says they have gone through it; who and when are kept."""

from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class ElectricityReview(SQLModel, table=True):
    __tablename__ = "electricity_reviews"

    id: Optional[int] = Field(default=None, primary_key=True)
    quarter: str = Field(index=True, unique=True)        # "2027-Q1"
    due_on: date
    landed_at: datetime = Field(default_factory=datetime.utcnow)
    summary: str                                         # a few plain sentences: what changed, what to look at
    deck_url: Optional[str] = None
    workbook_path: Optional[str] = None                  # on the reader's computer; shown, not linked
    for_email: str                                       # the person it is for; only they can acknowledge it
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[datetime] = None
