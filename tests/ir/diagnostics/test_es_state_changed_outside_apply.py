from collections.abc import Callable, Iterator

import pytest

from protean import Domain
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.utils import fqn
from tests.ir.support import es_state_outside_apply_domain as mod

CODE = DiagnosticCode.ES_STATE_CHANGED_OUTSIDE_APPLY

# The support module's classes belong to one live domain at a time, so each
# test closes the domains it built.
_built: list[Domain] = []


@pytest.fixture(autouse=True)
def _close_built_domains() -> Iterator[None]:
    yield
    while _built:
        _built.pop().close()


def _report(*extra: type) -> dict:
    domain = Domain(name="EsStateOutsideApply", root_path=".")
    _built.append(domain)
    for cls in (
        mod.AccountOpened,
        mod.AccountRenamed,
        mod.NicknameSet,
        mod.EntryAdded,
        mod.AccountRestored,
        mod.NoteTaken,
        mod.EntriesImported,
        mod.EntryReopened,
        mod.Note,
        mod.Amount,
        mod.Entry,
        mod.Account,
        mod.Wallet,
        *extra,
    ):
        domain.register(cls)
    return domain.check(traverse=False)


def _first_body_line(function: Callable[..., object]) -> int:
    """Return the line of the first statement of a one-line-signature function."""
    return function.__code__.co_firstlineno + 1


def _by_method(report: dict) -> dict[tuple[str, str, str], dict]:
    """Map ``(class name, method name, field)`` to each finding of the rule."""
    found: dict[tuple[str, str, str], dict] = {}
    for d in report["diagnostics"]:
        if d["code"] == CODE:
            cls_name = d["element"].rsplit(".", 1)[-1]
            method = d["message"].split("`")[1]
            found[(cls_name, method, d["field"])] = d
    return found


@pytest.fixture
def findings() -> dict[tuple[str, str, str], dict]:
    report = _report()
    assert report["errors"] == []
    return _by_method(report)


# Every finding the rule gives on the default report, by class, method and field.
_EXPECTED = {
    ("Account", "rename", "name"),
    ("Account", "deposit", "balance"),
    ("Account", "forget_nickname", "nickname"),
    ("Account", "record_entry", "entries"),
    ("Account", "drop_entry", "entries"),
    ("Account", "rename_twice", "name"),
    ("Account", "rename_both", "name"),
    ("Account", "rename_both", "nickname"),
    ("Account", "rename_annotated", "name"),
    ("Account", "tidy", "name"),
    ("Account", "audit", "nickname"),
    ("Account", "__hooked", "nickname"),
    # ``renamed`` rebinds ``self``, so its call no longer counts as a call on
    # the receiver.
    ("Account", "_rename_from_event", "name"),
    ("Account", "tag", "tags"),
    ("Account", "annotate", "meta"),
    ("Account", "retag", "tags"),
    ("Account", "forget", "meta"),
    ("Account", "annotate_nested", "meta"),
    ("Account", "retag_all", "tags"),
    ("Entry", "relabel", "label"),
    ("Entry", "update", "label"),
    ("Entry", "title", "label"),
    ("Entry", "capitalize", "label"),
    ("Entry", "casefold", "label"),
    ("Entry", "lower", "label"),
    ("Entry", "clear", "label"),
    ("Entry", "move", "account_id"),
    ("Note", "reword", "text"),
}


def _methods(findings: dict[tuple[str, str, str], dict]) -> set[tuple[str, str]]:
    return {(cls_name, method) for cls_name, method, _ in findings}


class TestMetadata:
    def test_the_code_is_an_aggregate_design_error(self):
        meta = REGISTRY[CODE]
        assert meta.level == "error"
        assert meta.category == "aggregate_design"
        assert "`@apply` method" in meta.fix


class TestReportedChanges:
    def test_an_assignment_is_reported(self, findings):
        d = findings[("Account", "rename", "name")]
        assert d["level"] == "error"
        assert d["element"] == fqn(mod.Account)
        assert d["message"] == (
            "Method `rename` of event-sourced aggregate `Account` changes field "
            f"`name` (line {_first_body_line(mod.Account.rename)}) outside an "
            "`@apply` method, so Protean raises `IncorrectUsageError` if the method "
            "runs outside an `@apply` method."
        )
        assert d["suggestion"] == REGISTRY[CODE].fix

    def test_an_augmented_assignment_is_reported(self, findings):
        d = findings[("Account", "deposit", "balance")]
        assert "changes field `balance`" in d["message"]

    def test_a_delete_is_reported(self, findings):
        d = findings[("Account", "forget_nickname", "nickname")]
        assert "deletes field `nickname`" in d["message"]

    def test_each_target_of_a_tuple_assignment_is_reported(self, findings):
        assert ("Account", "rename_both", "name") in findings
        assert ("Account", "rename_both", "nickname") in findings

    def test_an_annotated_assignment_is_reported(self, findings):
        assert ("Account", "rename_annotated", "name") in findings

    @pytest.mark.parametrize(
        ("method", "helper"),
        [("record_entry", "add_entries"), ("drop_entry", "remove_entries")],
    )
    def test_an_association_helper_call_is_reported(self, findings, method, helper):
        d = findings[("Account", method, "entries")]
        assert f"calls `{helper}`, which changes field `entries`" in d["message"]

    def test_an_in_place_list_change_is_reported(self, findings):
        d = findings[("Account", "tag", "tags")]
        assert d["message"] == (
            "Method `tag` of event-sourced aggregate `Account` calls `append` on "
            f"field `tags` (line {_first_body_line(mod.Account.tag)}) outside an "
            "`@apply` method, so Protean raises `IncorrectUsageError` if the method "
            "runs outside an `@apply` method."
        )

    @pytest.mark.parametrize(
        ("method", "change", "field_name"),
        [
            ("append_item", "append", "items"),
            ("clear_items", "clear", "items"),
            ("extend_items", "extend", "items"),
            ("insert_item", "insert", "items"),
            ("pop_item", "pop", "items"),
            ("popitem_label", "popitem", "labels"),
            ("remove_item", "remove", "items"),
            ("reverse_items", "reverse", "items"),
            ("setdefault_label", "setdefault", "labels"),
            ("sort_items", "sort", "items"),
            ("update_labels", "update", "labels"),
        ],
    )
    def test_each_in_place_method_is_reported(self, method, change, field_name):
        report = _report(mod.Basket)
        assert report["errors"] == []
        d = _by_method(report)[("Basket", method, field_name)]
        assert f"calls `{change}` on field `{field_name}`" in d["message"]

    def test_an_in_place_change_before_an_assignment_is_reported_at_its_line(
        self, findings
    ):
        d = findings[("Account", "retag_all", "tags")]
        line = _first_body_line(mod.Account.retag_all)
        assert f"calls `append` on field `tags` (line {line})" in d["message"]

    def test_an_assignment_to_a_reference_shadow_field_is_reported(self, findings):
        d = findings[("Entry", "move", "account_id")]
        assert "changes field `account_id`" in d["message"]

    @pytest.mark.parametrize(
        ("method", "field_name", "action"),
        [
            ("annotate", "meta", "calls `update` on field `meta`"),
            ("retag", "tags", "changes an item of field `tags`"),
            ("forget", "meta", "deletes an item of field `meta`"),
            ("annotate_nested", "meta", "calls `append` on field `meta`"),
        ],
        ids=["dict-method", "item-assignment", "item-delete", "nested-item"],
    )
    def test_an_in_place_change_is_reported(self, findings, method, field_name, action):
        d = findings[("Account", method, field_name)]
        assert action in d["message"]

    def test_an_entity_method_is_reported(self, findings):
        d = findings[("Entry", "relabel", "label")]
        assert d["element"] == fqn(mod.Entry)
        assert (
            "of entity `Entry` of event-sourced aggregate `Account` changes "
            "field `label`" in d["message"]
        )

    def test_a_nested_entity_method_is_reported(self, findings):
        d = findings[("Note", "reword", "text")]
        assert d["element"] == fqn(mod.Note)
        assert "of entity `Note` of event-sourced aggregate `Account`" in d["message"]

    def test_an_apply_call_on_another_object_reaches_no_aggregate_method(
        self, findings
    ):
        """``entry.tidy(...)`` in an ``@apply`` method reaches ``Entry.tidy`` only."""
        assert ("Account", "tidy", "name") in findings

    def test_an_apply_call_on_a_field_reaches_no_entity_method(self, findings):
        """``self.meta.update(...)`` in an ``@apply`` method leaves ``Entry.update`` reported."""
        assert ("Entry", "update", "label") in findings

    @pytest.mark.parametrize(
        "method",
        ["title", "capitalize", "casefold", "lower", "clear"],
        ids=[
            "event-attribute",
            "keyword-only-event",
            "call-chain-on-the-event",
            "item-of-an-event-field",
            "call-chain-on-a-field",
        ],
    )
    def test_an_apply_call_on_the_event_or_a_field_reaches_no_entity_method(
        self, findings, method
    ):
        """A call on a value rooted at the event or at a data field of ``self`` in an ``@apply`` method leaves the entity method of that name reported."""
        assert ("Entry", method, "label") in findings

    def test_a_method_under_another_decorator_named_apply_is_reported(self, findings):
        """``@hooks.apply`` is not Protean's ``apply``, so ``audit`` is no handler."""
        assert ("Account", "audit", "nickname") in findings

    def test_a_name_mangled_method_under_another_decorator_named_apply_is_reported(
        self, findings
    ):
        assert ("Account", "__hooked", "nickname") in findings

    def test_a_field_changed_twice_in_one_method_is_reported_once(self, findings):
        twice = [key for key in findings if key[1] == "rename_twice"]
        assert twice == [("Account", "rename_twice", "name")]
        line = _first_body_line(mod.Account.rename_twice)
        assert f"(line {line})" in findings[twice[0]]["message"]

    def test_the_findings_fail_the_check(self):
        report = _report()
        found = [d for d in report["diagnostics"] if d["code"] == CODE]
        assert len(found) == len(_EXPECTED)
        assert report["counts"]["errors"] == len(found)
        assert report["status"] == "fail"


class TestUnreportedMethods:
    @pytest.mark.parametrize(
        ("cls_name", "method"),
        [
            ("Account", "opened"),
            ("Account", "nickname_set"),
            ("Account", "entry_added"),
            ("Account", "_set_balance"),
            ("Account", "_first_step"),
            ("Account", "_second_step"),
            ("Account", "_ping"),
            ("Account", "_pong"),
            ("Entry", "tidy"),
            ("Entry", "close"),
            ("Account", "open"),
            ("Account", "total"),
            ("Account", "remember"),
            ("Account", "blank"),
            ("Account", "describe"),
            ("Account", "rename_other"),
            ("Account", "record_for"),
            ("Account", "record_as"),
            ("Account", "tag_other"),
            ("Account", "tag_as"),
            ("Account", "rename_as"),
            ("Account", "tag_later"),
            ("Account", "tag_lazily"),
            ("Account", "model_post_init"),
            ("Account", "__enter__"),
            ("Account", "_archive"),
            ("Entry", "archive"),
            ("Account", "note_taken"),
            ("Account", "entries_imported"),
            ("Account", "entry_reopened"),
            ("Entry", "reopen"),
            ("Account", "__restored"),
            ("Account", "__reloaded"),
            ("Account", "rename_by_setattr"),
            ("Account", "sort_entries"),
            ("Account", "add_amount"),
            ("Wallet", "deposit"),
        ],
        ids=[
            "apply-method",
            "apply-under-an-alias",
            "apply-method-with-association-helper",
            "helper-called-from-apply",
            "transitive-helper-first-step",
            "transitive-helper-second-step",
            "mutual-recursion-ping",
            "mutual-recursion-pong",
            "entity-method-called-from-apply",
            "entity-method-called-through-association-in-apply",
            "raises-an-event",
            "local-variable",
            "non-field-attribute",
            "classmethod",
            "staticmethod",
            "assignment-on-another-object",
            "helper-call-on-another-object",
            "helper-call-after-rebinding-the-receiver",
            "in-place-change-on-another-object",
            "in-place-change-after-rebinding-the-receiver",
            "assignment-after-rebinding-the-receiver",
            "in-place-change-in-a-nested-function",
            "in-place-change-in-a-lambda",
            "model-post-init",
            "dunder-method",
            "helper-called-from-apply-with-an-entity-parameter",
            "entity-method-called-on-a-helper-parameter",
            "apply-with-a-keyword-only-event",
            "apply-with-call-chains",
            "apply-that-rebinds-the-event",
            "entity-method-called-on-a-rebound-event",
            "name-mangled-apply",
            "name-mangled-apply-under-an-alias",
            "setattr-known-gap",
            "has-many-in-place-change",
            "value-object-list-in-place-change",
            "state-based-aggregate",
        ],
    )
    def test_the_method_is_not_reported(self, findings, cls_name, method):
        assert (cls_name, method) not in _methods(findings)

    def test_only_the_expected_methods_are_reported(self, findings):
        assert set(findings) == _EXPECTED


class TestSuppression:
    @pytest.fixture
    def ledger_findings(self) -> dict[tuple[str, str, str], dict]:
        report = _report(mod.LedgerOpened, mod.LedgerLine, mod.LedgerNote, mod.Ledger)
        assert report["errors"] == []
        found = _by_method(report)
        return {key: d for key, d in found.items() if key[0].startswith("Ledger")}

    def test_suppress_checks_on_an_entity_silences_its_findings(self, ledger_findings):
        assert ("LedgerNote", "reword", "text") not in ledger_findings

    def test_suppress_checks_on_an_aggregate_silences_only_its_own_findings(
        self, ledger_findings
    ):
        """``suppress_checks`` holds per element, as on every other rule."""
        assert set(ledger_findings) == {("LedgerLine", "amend", "memo")}


def test_an_abstract_aggregate_is_not_reported():
    domain = Domain(name="EsStateAbstract", root_path=".")
    _built.append(domain)
    domain.register(mod.BaseLedger, abstract=True)
    report = domain.check(traverse=False)
    assert report["errors"] == []
    assert not [
        d
        for d in report["diagnostics"]
        if d["code"] == CODE and d["element"] == fqn(mod.BaseLedger)
    ]
