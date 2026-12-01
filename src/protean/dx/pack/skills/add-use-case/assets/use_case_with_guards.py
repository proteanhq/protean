"""Guard expense reviews by the requester's role."""

from protean import Domain, handle
from protean.exceptions import ValidationError
from protean.fields import Decimal, Identifier, String

domain = Domain(__name__)
domain.config["event_processing"] = "sync"


@domain.event(part_of="Expense")
class ExpenseSubmitted:
    """An employee submitted an expense."""

    expense_id: Identifier(required=True)
    submitter: String(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    description: String(required=True)


@domain.event(part_of="Expense")
class ExpenseApproved:
    """An expense was approved."""

    expense_id: Identifier(required=True)
    approved_by: String(required=True)


@domain.event(part_of="Expense")
class ExpenseRejected:
    """An expense was rejected."""

    expense_id: Identifier(required=True)
    rejected_by: String(required=True)
    reason: String(required=True)


ALLOWED_APPROVERS = {"manager", "finance", "admin"}


@domain.aggregate
class Expense:
    """A claim an employee submits for money spent on company business."""

    submitter: String(required=True, max_length=100)
    amount: Decimal(precision=19, scale=4, required=True)
    description: String(required=True, max_length=500)
    status: String(default="pending")
    reviewed_by: String(max_length=100)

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


@domain.command(part_of="Expense")
class SubmitExpense:
    """A request to submit an expense."""

    submitter: String(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    description: String(required=True)


@domain.command(part_of="Expense")
class ApproveExpense:
    """A request to approve an expense."""

    expense_id: Identifier(required=True)
    approved_by: String(required=True)
    requested_by_role: String(required=True)


@domain.command(part_of="Expense")
class RejectExpense:
    """A request to reject an expense."""

    expense_id: Identifier(required=True)
    rejected_by: String(required=True)
    reason: String(required=True)
    requested_by_role: String(required=True)


@domain.command_handler(part_of=Expense)
class ExpenseCommandHandler:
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
