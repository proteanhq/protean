import pytest

from protean import Aggregate, Command, Domain
from protean.fields import field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _assert_naming_diagnostic_shape,
)
from tests.ir.support.type_namespace import field_namespace

# The test lists the verbs by hand. When someone drops or misspells a verb in
# ``IMPERATIVE_VERBS``, a test fails.
EXPECTED_IMPERATIVE_VERBS = [
    "accept",
    "activate",
    "add",
    "apply",
    "approve",
    "archive",
    "assign",
    "book",
    "cancel",
    "change",
    "charge",
    "close",
    "complete",
    "confirm",
    "convert",
    "create",
    "credit",
    "deactivate",
    "debit",
    "decline",
    "delete",
    "deliver",
    "deposit",
    "disable",
    "dispatch",
    "enable",
    "enroll",
    "escalate",
    "fail",
    "freeze",
    "generate",
    "grant",
    "hire",
    "initiate",
    "invite",
    "make",
    "mark",
    "merge",
    "notify",
    "onboard",
    "open",
    "pay",
    "place",
    "process",
    "publish",
    "reactivate",
    "record",
    "reduce",
    "refund",
    "register",
    "reject",
    "release",
    "remove",
    "rename",
    "renew",
    "reopen",
    "request",
    "reserve",
    "reset",
    "restock",
    "restore",
    "resume",
    "revoke",
    "schedule",
    "send",
    "set",
    "ship",
    "split",
    "start",
    "stop",
    "submit",
    "suspend",
    "transfer",
    "unassign",
    "update",
    "validate",
    "verify",
    "withdraw",
]


class OrderCreation(Command, part_of="Order"):
    order_id: str = field(identifier=True)


class OrderCommand(Command, part_of="Order"):
    order_id: str = field(identifier=True)


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Ticket(Aggregate):
    name: str | None = field(max_length=50, default=None)


class TestCommandNotImperative:
    def test_non_imperative_commands_flagged(self):
        domain = Domain(name="CommandNaming", root_path=".")
        try:
            domain.register(OrderCreation)

            domain.register(OrderCommand)

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            findings = [
                d for d in ir["diagnostics"] if d["code"] == "COMMAND_NOT_IMPERATIVE"
            ]
            assert len(findings) == 2
            flagged = {d["element"] for d in findings}
            assert any("OrderCreation" in f for f in flagged)
            assert any("OrderCommand" in f for f in flagged)
            for diag in findings:
                _assert_naming_diagnostic_shape(diag)
        finally:
            domain.close()

    @pytest.mark.parametrize(
        ("names", "expected_flagged"),
        [
            (("AddressChange", "AddItem"), {"AddressChange"}),
            (("Closeness", "Openness"), {"Closeness", "Openness"}),
        ],
        ids=["add-letters-in-a-noun", "close-and-open-letters-in-a-noun"],
    )
    def test_verb_prefix_requires_camelcase_boundary(self, names, expected_flagged):
        """`AddressChange` starts with the letters of `add`, and no capital follows them."""
        assert _flagged_commands(None, *names) == expected_flagged

    @pytest.mark.parametrize("verb", EXPECTED_IMPERATIVE_VERBS)
    def test_every_listed_verb_is_accepted(self, verb):
        """The rule lowercases a name before it compares, so `CloseTicket` passes."""
        domain = Domain(name="CommandNamingCommonVerbs", root_path=".")
        try:
            command_name = f"{verb.capitalize()}Ticket"
            command_cls = type(
                command_name,
                (Command,),
                field_namespace({"ticket_id": (str, field(identifier=True))}),
                part_of="Ticket",
            )
            domain.register(command_cls)

            domain.register(Ticket)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            commands = [
                c["name"]
                for cluster in ir["clusters"].values()
                for c in cluster["commands"].values()
            ]
            assert commands == [command_name]
            findings = [
                d for d in ir["diagnostics"] if d["code"] == "COMMAND_NOT_IMPERATIVE"
            ]
            assert findings == []
        finally:
            domain.close()


def _flagged_commands(command_verbs=None, *names):
    """Return the short names the rule flags among commands in a one-aggregate domain."""
    domain = Domain(name="CommandNamingProjectVerbs", root_path=".")
    if command_verbs is not None:
        domain.config["lint"]["command_verbs"] = command_verbs

    for name in names:
        command_cls = type(
            name,
            (Command,),
            field_namespace({"ticket_id": (str, field(identifier=True))}),
            part_of="Ticket",
        )
        domain.register(command_cls)

    class Ticket(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    commands = sorted(
        c["name"]
        for cluster in ir["clusters"].values()
        for c in cluster["commands"].values()
    )
    assert commands == sorted(names)
    return {
        d["element"].rsplit(".", 1)[-1]
        for d in ir["diagnostics"]
        if d["code"] == "COMMAND_NOT_IMPERATIVE"
    }


class TestProjectCommandVerbs:
    @pytest.mark.parametrize(
        "command_verbs", [None, []], ids=["setting-absent", "empty-list"]
    )
    def test_unknown_verb_is_flagged_without_project_verbs(self, command_verbs):
        assert _flagged_commands(command_verbs, "AdjustStock") == {"AdjustStock"}

    def test_project_verb_is_matched_case_insensitively(self):
        assert _flagged_commands(["Adjust"], "AdjustStock") == set()

    def test_noun_name_is_still_flagged(self):
        assert _flagged_commands(["adjust"], "OrderCreation") == {"OrderCreation"}
        assert _flagged_commands(["void", "reconcile"], "OrderCreation") == {
            "OrderCreation"
        }

    def test_project_verb_that_prefixes_a_noun_name_accepts_it(self):
        assert _flagged_commands(["order"], "OrderCreation") == set()

    def test_project_verb_needs_a_camelcase_boundary(self):
        assert _flagged_commands(["void"], "VoidInvoice", "Voidance") == {"Voidance"}

    def test_built_in_verbs_still_pass(self):
        assert _flagged_commands(["adjust"], "PlaceOrder", "AdjustStock") == set()
