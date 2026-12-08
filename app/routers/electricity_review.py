"""The quarterly electricity review on the Hub (PLAN step 18f/18h): its page, laid out like the 2026-12-07 deck; the
workbook as it was that quarter; and "I've gone through it", at the end of the page, which only the person it is for
can press. The card leaves Home then, the reminders stop, and who and when are kept."""

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlmodel import Session

from app.auth import current_email
from app.db import get_session
from app.models.electricity_review import ElectricityReview
from app.problems import Problem, refusal_response
from app.services import electricity_reviews as reviews
from app.services.electricity_page import page
from app.templating import templates

router = APIRouter(prefix="/electricity-review", tags=["electricity review"])

GONE = Problem("Not shown.", "That electricity review no longer exists.", "Go back to Home to see what is waiting.",
               link="/")


@router.get("/{review_id}")
def show(request: Request, review_id: int, session: Session = Depends(get_session)):
    review = session.get(ElectricityReview, review_id)
    if review is None:
        return refusal_response(request, 404, GONE)
    email = current_email(request)
    return templates.TemplateResponse(request, "electricity_review/page.html", {
        "review": review, "p": page(reviews.figures(review)),
        "mine": bool(email) and email.strip().lower() == review.for_email})


@router.get("/{review_id}/workbook")
def workbook(request: Request, review_id: int, session: Session = Depends(get_session)):
    from app.services.electricity_workbook import folder
    review = session.get(ElectricityReview, review_id)
    if review is None:
        return refusal_response(request, 404, GONE)
    path = Path(review.workbook_file or "")
    if not review.workbook_file or not path.is_file() or path.resolve().parent != folder().resolve():
        return refusal_response(request, 404, Problem(
            "The workbook was not downloaded.", f"The workbook for {review.quarter} is not on the server any more.",
            "Every figure is on the review page; the next quarter's review makes a new workbook.",
            link=f"/electricity-review/{review_id}"))
    return FileResponse(path, filename=f"electricity-{review.quarter}.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/{review_id}/done")
def done(request: Request, review_id: int, session: Session = Depends(get_session)):
    try:
        reviews.acknowledge(session, review_id, current_email(request))
    except ValueError as exc:
        return refusal_response(request, 403, exc.args[0])
    return RedirectResponse("/", status_code=303)
