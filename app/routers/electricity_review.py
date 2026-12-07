"""The quarterly electricity review's acknowledgement (PLAN step 18f): only the person it is for can say they have
gone through it; the card leaves Home then, and who and when are kept."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.auth import current_email
from app.db import get_session
from app.problems import refusal_response
from app.services.electricity_reviews import acknowledge

router = APIRouter(prefix="/electricity-review", tags=["electricity review"])


@router.post("/{review_id}/done")
def done(request: Request, review_id: int, session: Session = Depends(get_session)):
    try:
        acknowledge(session, review_id, current_email(request))
    except ValueError as exc:
        return refusal_response(request, 403, exc.args[0])
    return RedirectResponse("/", status_code=303)
