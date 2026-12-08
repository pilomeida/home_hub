"""The background jobs whose schedule is editable on the Hub (decision D15).

Each job: a label, a plain description, a default schedule, and an async runner that
returns a JobOutcome. Adding a job = adding an entry here; the scheduler, the screen and the
history pick it up. FIXED_JOBS lists jobs still on a fixed server timer (none now); the screen
shows that section only when the list is not empty."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Awaitable, Callable, Optional

from sqlmodel import Session, select

from app.jobs.backup import NIGHTLY_KEEP, run_backup
from app.jobs.outcome import JobOutcome
from app.jobs.runners import (
    BANK_LIMIT_REASON, bank_legacy_last_start, run_bank_sync, run_check_nudge, run_mailbox_check, run_phone_notices,
    run_statement_reminder,
)
from app.services.schedule import Spec

__all__ = ["JobDef", "JobOutcome", "JOBS", "FIXED_JOBS"]


@dataclass(frozen=True)
class JobDef:
    key: str
    label: str
    description: str
    default: Spec
    run: Callable[[Session, str], Awaitable[JobOutcome]]
    legacy_last_start: Optional[Callable[[Session], Optional[datetime]]] = None
    # The most times a day this job may start, and why. A schedule that could exceed it is refused when saved.
    max_runs_per_day: Optional[int] = None
    max_runs_reason: str = ""
    # A job that runs every few minutes: its routine "ok" runs stay out of the history table and are
    # cleared after a couple of days (they would bury everything else); failures and manual runs are always kept.
    quiet_when_ok: bool = False
    # A job that can take minutes (a bank sync, the wiki check): it runs in the scheduler's "long" lane, its own
    # process on its own timer, so it never holds up the quick jobs (PLAN step 9, D5).
    long: bool = False


async def _run_electricity_review(session: Session, trigger: str) -> JobOutcome:
    """PLAN step 18h: on a quarter's due day (and each day after until it lands) the Hub runs the electricity review
    and lands it for its reader; 7 days after a due day with no review, the Problems page says so."""
    from datetime import date
    from app.config import settings
    from app.problems import Problem, record_problem
    from app.services import electricity_reviews as er
    from app.services.electricity_quarter import due_quarter, run_due
    from app.services.electricity_market import MarketUnavailable
    from app.services.web_search import SearchNotConfigured, WebError
    today = date.today()
    late = er.missed(session, today)
    for quarter, due in late:
        record_problem(session, area=er.AREA, ref=f"electricity-review:{quarter}", problem=er.missed_problem(quarter, due))
    due = due_quarter(session, today)
    if due is None:
        quarter, on = er.current_quarter(today)
        return JobOutcome("ok", f"No electricity review is due; the next, {quarter}, is due {on.isoformat()}.")
    reader = settings.HUB_ELECTRICITY_REVIEW_FOR.strip().lower()
    if not reader:
        problem = Problem(f"The electricity review for {due[0]} was not made.",
                          "The Hub does not know whose review it is: HUB_ELECTRICITY_REVIEW_FOR is not set on the server.",
                          "Set it to Pedro's sign-in email in the Hub's environment (docs/SYSADMIN.md); the job tries "
                          "again the next day.")
        record_problem(session, area=er.AREA, ref="electricity-review:no-reader", problem=problem)
        return JobOutcome("failed", problem.text)
    try:
        ran = await run_due(session, today, for_email=reader)
    except (SearchNotConfigured, WebError, MarketUnavailable) as exc:
        why = ("the AI gateway (llmsel) answered that it cannot search the web" if isinstance(exc, SearchNotConfigured)
               else f"the AI could not read some pages found: {exc}" if isinstance(exc, MarketUnavailable)
               else f"the web search failed ({exc})")
        problem = Problem(f"The electricity review for {due[0]} was not made today.",
                          f"The offers could not be looked at online: {why}.",
                          "The job tries again tomorrow; if this stays, check the gateway's web search "
                          "(docs/SYSADMIN.md, \"Web search\").")
        record_problem(session, area=er.AREA, ref=f"electricity-review-run:{due[0]}", problem=problem)
        return JobOutcome("failed", problem.text)
    from app.problems import resolve_for
    resolve_for(session, f"electricity-review-run:{due[0]}", by="the review landed")
    resolve_for(session, "electricity-review:no-reader", by="the review landed")
    return JobOutcome("partial" if late else "ok", ran.text)


async def _run_utility_rereads(session: Session, trigger: str) -> JobOutcome:
    """PLAN step 17: utility bills a person asked to have read again ("Waiting for you"), read again at their level."""
    from app.models.document import Document
    from app.models.utility_reading import CHECK_FAILED, UtilityReading
    from app.privacy.scope import privacy_scope
    from app.problems import Problem, record_problem
    from app.services.utility_store import read_again
    rows = list(session.exec(select(UtilityReading).where(UtilityReading.reread_requested == True)))  # noqa: E712
    done, failed, still = 0, [], 0
    for reading in rows:
        document = session.get(Document, reading.document_id)
        try:
            with privacy_scope(session, document.category, document.paper_kind):
                again = await read_again(session, reading)
            done += 1
            still += again.check_status == CHECK_FAILED
        except Exception as exc:                 # noqa: BLE001 — one bill's failure must not stop the others
            session.rollback()
            reading = session.get(UtilityReading, reading.id)
            reading.reread_requested = False      # back on "Waiting for you" with the old reading
            session.add(reading)
            session.commit()
            failed.append(document.filename)
            record_problem(session, area="Money", ref=f"utility-reread:{reading.id}", problem=Problem(
                f"The bill {document.filename} was not read again.",
                f"The AI reading failed ({str(exc)[:160]}).",
                "It is back on Waiting for you with its old reading; press Read it again to try once more."))
    if not rows:
        return JobOutcome("ok", "No utility bill was waiting to be read again.")
    text = f"{done} utility bill(s) read again; {still} still don't add up and wait on Waiting for you."
    if failed:
        return JobOutcome("partial", text + f" Not read again: {', '.join(failed)} (see Problems).")
    return JobOutcome("ok", text)


async def _run_item_papers(session: Session, trigger: str) -> JobOutcome:
    """PLAN step 15: papers found online for what was bought; return papers and warranty terms past their date out."""
    from app.categories.house.item_papers import run_once
    from app.problems import Problem, record_problem
    from app.services.web_search import SearchNotConfigured
    try:
        run = await run_once(session)
    except SearchNotConfigured:
        problem = Problem("No manuals or return policies were looked for online.",
                          "The AI gateway (llmsel) answered that it cannot search the web: it has no OpenRouter key.",
                          "Check the gateway's OPENROUTER_API_KEY (docs/SYSADMIN.md, \"Web search\"); the next run looks "
                          "for every item bought so far.")
        record_problem(session, area="House", problem=problem, ref="item-papers:no-key")
        return JobOutcome("failed", f"{problem.what} {problem.why} {problem.next_step}")
    done = (f"{run.items} item(s) looked for online: {run.filed} paper(s) filed, {run.not_found} not found; "
            f"{run.removed} paper(s) past their return period or warranty taken out of use.")
    if run.problems:
        return JobOutcome("partial", "Partly done: some pages could not be reached (" + "; ".join(run.problems[:3])
                          + "). They are looked for again on the next run. " + done)
    return JobOutcome("ok", done)


async def _run_paper_text(session: Session, trigger: str) -> JobOutcome:
    """PLAN step 1a: papers with no text get it (the PDF's own, else the AI reads them at their level, a few a run);
    then the search index is rebuilt, so a change made outside the filing path is caught."""
    from app.services.paper_search import read_missing_texts, rebuild_index
    run = await read_missing_texts(session)
    indexed = rebuild_index(session)
    done = (f"{run.read} paper(s) given their text, {run.no_text} with no text to read (a video or a spreadsheet); "
            f"{indexed} paper(s) searchable.")
    if run.left:
        done += f" {run.left} more wait for the next run (a few are read each time, to keep the cost low)."
    if run.waiting_for_level:
        done += (f" {run.waiting_for_level} paper(s) were not read because their kind has no privacy level yet; "
                 f"set it on the Privacy page and they are read on the next run.")
    if run.failed:
        return JobOutcome("partial", f"Partly done: the text of {run.failed} paper(s) couldn't be read by the AI this "
                                     f"time; they are tried again on the next run (three tries each). " + done)
    return JobOutcome("ok", "Done: " + done)


async def _run_privacy_selftest(session: Session, trigger: str) -> JobOutcome:
    from app.privacy.selftest import run_privacy_selftest
    return await run_privacy_selftest(session, trigger)


async def _run_wiki_lint(session: Session, trigger: str) -> JobOutcome:
    from app.models.wiki_lint import LintRunStatus
    from app.services.wiki_lint.runner import LintAlreadyRunning, run_lint
    try:
        run = await run_lint(session, trigger="timer" if trigger == "schedule" else "manual")
    except LintAlreadyRunning:
        return JobOutcome("failed", "Not started. A wiki check was already running, so this one would have collided with it. "
                                    "Wait for it to finish (it can take a few minutes), then run it again.")
    from app.privacy.reach import LeftOut
    from app.problems import explain_lint_errors
    left_out = LeftOut.from_json(run.left_out_json).problem("check")
    skipped = f" {left_out.text}" if left_out is not None else ""     # the privacy levels left some sources out
    if run.status == LintRunStatus.FAILED:
        return JobOutcome("failed", explain_lint_errors(run.errors, whole_run=True) + skipped)
    if run.status == LintRunStatus.PARTIAL:
        return JobOutcome("partial", f"Partly done: {run.open_count} open finding(s). "
                                     + explain_lint_errors(run.errors, whole_run=False) + skipped)
    done = f"Done: {run.new_count} new finding(s), {run.open_count} open in total."
    # A check that ran but not over everything must not look complete.
    return JobOutcome("partial" if left_out is not None else "ok", done + skipped)


def _lint_legacy_last_start(session: Session) -> Optional[datetime]:
    """The fixed weekly timer's last run, so switching to the flexible schedule does not re-run it at once."""
    from app.models.wiki_lint import LintRun
    row = session.exec(select(LintRun).where(LintRun.trigger == "timer").order_by(LintRun.started_at.desc())).first()
    return row.started_at if row else None


# The order is the order the scheduler runs due jobs in, one after another within each lane. The long jobs
# (long=True) run in a lane of their own (app/jobs/scheduler.py), so a bank sync or the wiki check never holds up the
# mailbox check or the reminders, even when it runs for half an hour.
JOBS: dict[str, JobDef] = {
    "mailbox_check": JobDef(
        key="mailbox_check", label="Mailbox check",
        description="Picks up documents forwarded to the Hub's email address and puts them in the Inbox.",
        default=Spec(kind="every_n_minutes", every_n=10),
        run=run_mailbox_check, quiet_when_ok=True),
    "phone_notices": JobDef(
        key="phone_notices", label="Phone notices",
        description="Tells you on Telegram, once, when something needs you: a bank's access has expired, a scheduled job keeps "
                    "failing, a bill is due within 3 days, or a loan has a new red flag. Nothing is sent between 22:00 and 08:00.",
        default=Spec(kind="every_n_minutes", every_n=15),
        run=run_phone_notices, quiet_when_ok=True),
    "statement_reminder": JobDef(
        key="statement_reminder", label="Statement reminder",
        description="Checks once a day whether it is time to download the latest bank statements, and if so reminds you on "
                    "Telegram (once per cycle). On every other day it does nothing.",
        default=Spec(kind="daily", time_of_day="09:00"),
        run=run_statement_reminder),
    "check_nudge": JobDef(
        key="check_nudge", label="Things to check",
        description="Once a week, if bank statement lines are waiting on the To check list, sends one Telegram message saying how many "
                    "and linking to the list. When nothing is waiting it sends nothing.",
        default=Spec(kind="weekly", weekday=0, time_of_day="09:00"),
        run=run_check_nudge),
    "backup": JobDef(
        key="backup", label="Backup",
        description=f"Every night, copies the Hub's database (checked for damage) and every uploaded paper to the backup folder "
                    f"on the server. The last {NIGHTLY_KEEP} nightly copies are kept.",
        default=Spec(kind="daily", time_of_day="03:00"),
        run=run_backup, long=True),
    "bank_sync": JobDef(
        key="bank_sync", label="Bank sync",
        description="Fetches new transactions from the linked bank accounts and files them. The bank allows only 4 requests per "
                    "account per day, and the “Sync now” button on the bank page uses the same allowance, so leave one spare.",
        default=Spec(kind="times_per_day", time_of_day="07:30,13:00,18:30"),
        run=run_bank_sync, legacy_last_start=bank_legacy_last_start,
        max_runs_per_day=4, max_runs_reason=BANK_LIMIT_REASON, long=True),
    "paper_text": JobDef(
        key="paper_text", label="Paper text",
        description="Makes every filed paper findable by the words inside it. A PDF's own text is taken when it is filed; "
                    "a scan or a photo is read by the AI at the paper's own privacy level, a few each hour so the cost stays "
                    "low. Then the search is brought up to date.",
        default=Spec(kind="every_n_minutes", every_n=60),
        run=_run_paper_text, quiet_when_ok=True, long=True),
    "utility_rereads": JobDef(
        key="utility_rereads", label="Utility bills read again",
        description="Reads again, at their own privacy level, the utility bills someone asked to have read again on Waiting "
                    "for you (a bill whose lines did not add up). When none is waiting it does nothing.",
        default=Spec(kind="every_n_minutes", every_n=5),
        run=_run_utility_rereads, quiet_when_ok=True),
    "electricity_review": JobDef(
        key="electricity_review", label="Electricity review, every quarter",
        description="On the last Monday of March, June, September and December (the first on 2027-03-29) the Hub looks "
                    "at every electricity bill and at the offers online, prices each offer on our bills, adds the quarter "
                    "to the workbook and puts the review on Home and Telegram until Pedro has gone through it. On other "
                    "days it does nothing; if a review could not be made it tries again each day, and 7 days on the "
                    "Problems page says so.",
        default=Spec(kind="daily", time_of_day="10:00"),
        run=_run_electricity_review, long=True),
    "item_papers": JobDef(
        key="item_papers", label="Papers for what was bought",
        description="For each item bought (on a House invoice or order), goes online and files its manual, its warranty terms, "
                    "the shop's return policy and how to return it, under the item. A couple of items each run, to keep the cost "
                    "low. Return papers are taken out of use when the return period ends, warranty terms when the warranty "
                    "ends, each leaving a dated note on the item.",
        default=Spec(kind="every_n_minutes", every_n=60),
        run=_run_item_papers, quiet_when_ok=True, long=True),
    "privacy_selftest": JobDef(
        key="privacy_selftest", label="Privacy self-test",
        description="Every night, proves that the privacy rules still hold: a document with no level reads as nothing, and a "
                    "High document is never reachable at a lower level or when the High service is unavailable. It uses a "
                    "scratch copy with made-up papers, never calls the AI, and tells you on the Problems page if a rule broke.",
        default=Spec(kind="daily", time_of_day="03:20"),
        run=_run_privacy_selftest, long=True),
    "wiki_lint": JobDef(
        key="wiki_lint", label="Wiki check",
        description="Looks through the household wiki for contradictions, out-of-date facts, gaps and loose ends, "
                    "and lists them for you to review. It never changes a fact by itself.",
        default=Spec(kind="weekly", weekday=6, time_of_day="04:30"),
        run=_run_wiki_lint, legacy_last_start=_lint_legacy_last_start, long=True),
}

# Jobs still on fixed server timers (not adjustable here): (label, when, what it does). Empty since the
# bank sync, mailbox check and statement reminder moved onto the Hub's scheduler.
FIXED_JOBS: list[tuple[str, str, str]] = []
