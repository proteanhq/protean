"""A handler that converts a value object to an aggregate."""

from protean import Aggregate, Command, CommandHandler, ValueObject, handle


class Account(Aggregate):
    name: str
    credit_limit: int


class AccountPayload(ValueObject):
    name: str


class OpenAccount(Command, part_of=Account):
    account: AccountPayload


class Handler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open(self, command: OpenAccount):
        return Account.from_value_object(command.account)
