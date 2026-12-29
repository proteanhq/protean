"""Guard expense reviews by the requester's role."""

from decimal import Decimal

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()
domain.config["event_processing"] = "sync"


class ExpenseSubmitted(Event, part_of="Expense"):
    """An employee submitted an expense."""

    expense_id: str
    submitter: str = field(max_length=100)
    amount: Decimal = field(precision=19, scale=4)
    description: str = field(max_length=500)


class ExpenseApproved(Event, part_of="Expense"):
    """An expense was approved."""

    expense_id: str
    approved_by: str = field(max_length=100)


class ExpenseRejected(Event, part_of="Expense"):
    """An expense was rejected."""

    expense_id: str
    rejected_by: str = field(max_length=100)
    reason: str = field(max_length=200)


ALLOWED_APPROVERS = {"manager", "finance", "admin"}


class Expense(Aggregate):
    """A claim an employee submits for money spent on company business."""

    submitter: str = field(max_length=100)
    amount: Decimal = field(precision=19, scale=4)
    description: str = field(max_length=500)
    status: str = field(max_length=20, default="pending")
    reviewed_by: str | None = field(max_length=100, default=None)

    @classmethod
    def submit(cls, submitter, amount, description):
        expense = cls(submitter=submitter, amount=amount, description=description)
        expense.raise_(
            ExpenseSubmitted(
                expense_id=expense.id,
                submitter=submitter,
                amount=amount,
                description=description,
            )
        )
        return expense

    def approve(self, approved_by):
        self.status = "approved"
        self.reviewed_by = approved_by
        self.raise_(ExpenseApproved(expense_id=self.id, approved_by=approved_by))

    def reject(self, rejected_by, reason):
        self.status = "rejected"
        self.reviewed_by = rejected_by
        self.raise_(
            ExpenseRejected(expense_id=self.id, rejected_by=rejected_by, reason=reason)
        )


class SubmitExpense(Command, part_of="Expense"):
    """A request to submit an expense."""

    submitter: str = field(max_length=100)
    amount: Decimal = field(precision=19, scale=4)
    description: str = field(max_length=500)


class ApproveExpense(Command, part_of="Expense"):
    """A request to approve an expense."""

    expense_id: str
    approved_by: str = field(max_length=100)
    requested_by_role: str = field(max_length=50)


class RejectExpense(Command, part_of="Expense"):
    """A request to reject an expense."""

    expense_id: str
    rejected_by: str = field(max_length=100)
    reason: str = field(max_length=200)
    requested_by_role: str = field(max_length=50)


class ExpenseCommandHandler(CommandHandler, part_of=Expense):
    """Handles the commands that change an Expense."""

    @handle(SubmitExpense)
    def handle_submit(self, command: SubmitExpense):
        # Anyone can submit an expense, so this handler has no guard.
        expense = Expense.submit(
            submitter=command.submitter,
            amount=command.amount,
            description=command.description,
        )
        domain.repository_for(Expense).add(expense)

    @handle(ApproveExpense)
    def handle_approve(self, command: ApproveExpense):
        if command.requested_by_role not in ALLOWED_APPROVERS:
            raise ValidationError(
                {
                    "authorization": [
                        "Only managers, finance, or admins can approve expenses"
                    ]
                }
            )

        # The get() call raises ObjectNotFoundError when no expense has this id.
        expense = domain.repository_for(Expense).get(command.expense_id)

        expense.approve(approved_by=command.approved_by)
        domain.repository_for(Expense).add(expense)

    @handle(RejectExpense)
    def handle_reject(self, command: RejectExpense):
        if command.requested_by_role not in ALLOWED_APPROVERS:
            raise ValidationError(
                {
                    "authorization": [
                        "Only managers, finance, or admins can reject expenses"
                    ]
                }
            )

        expense = domain.repository_for(Expense).get(command.expense_id)

        expense.reject(rejected_by=command.rejected_by, reason=command.reason)
        domain.repository_for(Expense).add(expense)


domain.init()
