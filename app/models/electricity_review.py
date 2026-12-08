"""ElectricityReview: one quarter's electricity review, run and landed by the Hub (PLAN step 18f/18h).

The Hub's job computes the figures, adds the quarter to the workbook and lands the review here, with every figure
the review page shows. It shows as a card on Home for the person it is for, and goes away only when that person
says, at the end of the review page, that they have gone through it; who and when are kept."""

from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class ElectricityReview(SQLModel, table=True):
    __tablename__ = "electricity_reviews"

    id: Optional[int] = Field(default=None, primary_key=True)
    quarter: str = Field(index=True, unique=True)        # "2027-Q1"
    due_on: date
    landed_at: datetime = Field(default_factory=datetime.utcnow)
    summary: str                                         # a few plain sentences, worked out from the figures
    figures_json: str = "{}"                             # everything the review page shows (electricity_quarter.compute)
    workbook_file: Optional[str] = None                  # the workbook as it was this quarter, on the server
    for_email: str                                       # the person it is for; only they can acknowledge it
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[datetime] = None

    @property
    def alerts(self) -> list:
        """What makes this review's figures untrustworthy (said first on Home and on the page)."""
        import json
        return json.loads(self.figures_json or "{}").get("alerts", [])
