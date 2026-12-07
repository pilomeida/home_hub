"""Imports every model module so SQLModel.metadata is fully populated."""

from app.models.account import Account, AccountType  # noqa: F401
from app.models.bank import BankAccountLink, BankApiCall, BankConnection, BankConnectionStatus  # noqa: F401
from app.models.person import Person  # noqa: F401
from app.models.commitment import Cadence, Commitment  # noqa: F401
from app.models.debt import Debt, DebtDirection, DebtKind  # noqa: F401
from app.models.merchant import Merchant  # noqa: F401
from app.models.document import Document, PaperItem  # noqa: F401
from app.models.inbox_item import InboxItem, InboxSkip  # noqa: F401
from app.models.transaction import Nature, StatementCheck, Transaction  # noqa: F401
from app.models.record import Record  # noqa: F401
from app.models.todo import Todo  # noqa: F401
from app.models.wiki import (  # noqa: F401
    ClaimStatus, WikiClaim, WikiClaimSource, WikiLink, WikiLogEntry, WikiOperation, WikiPage,
)
from app.models.utility_reading import UtilityBillLine, UtilityMeterReading, UtilityReading  # noqa: F401
from app.models.electricity_review import ElectricityReview  # noqa: F401
from app.models.ask import AskAction, AskConversation, AskStatus, AskTurn  # noqa: F401
from app.models.wiki_lint import LintFinding, LintRun  # noqa: F401
from app.models.category_node import CategoryNode  # noqa: F401
from app.models.budget import Budget  # noqa: F401
from app.models.provider_rule import ProviderRule  # noqa: F401
from app.models.position import (  # noqa: F401
    BalanceSnapshot, DebtEntry, DebtMatchRule, LoanAlert, LoanMovement, LoanSnapshot, PositionExtraction, ReminderLog, SavingsSnapshot,
)
from app.models.tag import Tag, NodeTag  # noqa: F401
from app.models.privacy import DocumentFingerprint, DocumentTypeSetting, PrivacySetting, TierChange  # noqa: F401
from app.models.baseline import BaselinePosition  # noqa: F401
from app.models.schedule import JobRun, JobSchedule, ProblemEntry  # noqa: F401
from app.models.notice import Notice  # noqa: F401
from app.models.subject import Subject, SubjectKind, SubjectMatch  # noqa: F401
from app.models.paper_type import PaperType  # noqa: F401
from app.models.paper_text import PaperText  # noqa: F401
from app.models.rule import Rule  # noqa: F401
from app.models.review import ReviewItem  # noqa: F401

from app.models.health import HealthArea, HealthCondition, HealthEntry, HealthEntryCondition, HealthEntryTag, HealthFollowUp, HealthMeasurement, HealthMedication, HealthMedicationChange, HealthNote, HealthOutlineProfile, HealthPerson, HealthTopic, HealthVisit  # noqa: F401
from app.models.item_paper import ItemPaper  # noqa: F401
