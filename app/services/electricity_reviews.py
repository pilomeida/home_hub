"""The quarterly electricity review on the Hub (PLAN step 18f/18h): when each quarter is due, landing a review, the
Home card for the person it is for, their acknowledgement, the reminders, and a quarter whose review never landed.

A quarter is due on the last Monday of March, June, September and December, the first on 2027-03-29; the Hub's job
`electricity_review` runs it that day (and each day after until it lands). If no review has landed 7 days after,
the Problems page says so. Once landed: one Telegram message, then a reminder every REMIND_EVERY days until its
reader presses "I've gone through it" at the end of the review page."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

from sqlmodel import Session, select

from app.models.electricity_review import ElectricityReview
from app.problems import Problem

FIRST_DUE = date(2027, 3, 29)
GRACE = timedelta(days=7)
REMIND_EVERY = 7                 # days between Telegram reminders of a review not yet gone through
AREA = "Money"


def due_on(year: int, quarter: int) -> date:
    """The last Monday of the quarter's last month."""
    month = quarter * 3
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    return last - timedelta(days=last.weekday())


def quarter_label(year: int, quarter: int) -> str:
    return f"{year}-Q{quarter}"


def quarters_due(today: date) -> list[tuple[str, date]]:
    """Every quarter due on or before today, from the first."""
    out, year, q = [], FIRST_DUE.year, (FIRST_DUE.month - 1) // 3 + 1
    while (d := due_on(year, q)) <= today:
        out.append((quarter_label(year, q), d))
        year, q = (year + 1, 1) if q == 4 else (year, q + 1)
    return out


def current_quarter(today: date) -> tuple[str, date]:
    """The quarter whose review is due next, or was due within the last GRACE days."""
    year, q = today.year, (today.month - 1) // 3        # start from the previous quarter
    if q == 0:
        year, q = year - 1, 4
    while due_on(year, q) + GRACE < today or due_on(year, q) < FIRST_DUE:
        year, q = (year + 1, 1) if q == 4 else (year, q + 1)
    return quarter_label(year, q), due_on(year, q)


def land(session: Session, *, quarter: str, due: date, summary: str, for_email: str, figures: Optional[dict] = None,
         workbook_file: Optional[str] = None) -> ElectricityReview:
    """The run's last step. Landing the same quarter again replaces it and asks for a new acknowledgement."""
    import json
    from app.problems import resolve_for
    review = session.exec(select(ElectricityReview).where(ElectricityReview.quarter == quarter)).first()
    review = review or ElectricityReview(quarter=quarter, due_on=due, summary=summary, for_email=for_email)
    review.due_on, review.summary, review.for_email = due, summary.strip(), for_email.strip().lower()
    review.figures_json = json.dumps(figures or {}, ensure_ascii=False)
    review.workbook_file = workbook_file
    review.landed_at, review.acknowledged_by, review.acknowledged_at = datetime.utcnow(), None, None
    session.add(review)
    session.commit()
    session.refresh(review)
    resolve_for(session, f"electricity-review:{quarter}", by="the review landed")
    return review


def waiting_for(session: Session, email: Optional[str]) -> list[ElectricityReview]:
    """The reviews this person has not yet gone through (none for someone signed out or someone else)."""
    if not email:
        return []
    return list(session.exec(select(ElectricityReview).where(ElectricityReview.for_email == email.strip().lower(),
                                                             ElectricityReview.acknowledged_at == None)  # noqa: E711
                             .order_by(ElectricityReview.due_on)))


def acknowledge(session: Session, review_id: int, email: Optional[str]) -> ElectricityReview:
    """Raises ValueError with a Problem when it is not theirs to acknowledge."""
    review = session.get(ElectricityReview, review_id)
    if review is None:
        raise ValueError(Problem("Not marked as read.", "That electricity review no longer exists.",
                                 "Reload Home to see what is still waiting.", link="/"))
    if not email or email.strip().lower() != review.for_email:
        raise ValueError(Problem("Not marked as read.",
                                 "This electricity review is for someone else; only they can say they have gone through it.",
                                 "Ask them to open the review and press “I've gone through it” at its end.", link="/"))
    if review.acknowledged_at is None:
        review.acknowledged_by, review.acknowledged_at = email.strip().lower(), datetime.utcnow()
        session.add(review)
        session.commit()
    return review


def missed(session: Session, today: date) -> list[tuple[str, date]]:
    """Quarters due more than GRACE ago with no review landed for them or after them (a later review covers every
    bill, so an earlier quarter it covers is not missed any more)."""
    landed = [due for due in session.exec(select(ElectricityReview.due_on)).all()]
    return [(q, d) for q, d in quarters_due(today)
            if not any(x >= d for x in landed) and today > d + GRACE]


def weeks_waiting(review: ElectricityReview, today: date) -> int:
    """0 on the day it lands, 1 a REMIND_EVERY days later, and so on: each step is one Telegram message."""
    return max(0, (today - review.landed_at.date()).days // REMIND_EVERY)


def figures(review: ElectricityReview) -> dict:
    import json
    return json.loads(review.figures_json or "{}")


def missed_problem(quarter: str, due: date) -> Problem:
    return Problem(
        f"The electricity review for {quarter} has not landed.",
        f"It was due on {due.isoformat()} and the Hub's job has not managed to run it in the 7 days since.",
        "Open the Schedules page: the last runs of “Electricity review, every quarter” say what went wrong (often the "
        "web search or the AI gateway); fix that and press Run now.")
