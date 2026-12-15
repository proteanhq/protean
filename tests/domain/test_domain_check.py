import logging

import pytest

from protean import Aggregate, Command, CommandHandler, Entity, Event, EventHandler
from protean.core.entity import invariant
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import HasOne, String
from protean.utils import folders
from protean.utils.mixins import handle


class Order(Aggregate):
    name: String(required=True)

    # Without a pre or post invariant, the AGGREGATE_NO_INVARIANTS design nudge
    # (info) would fire, and the domain would no longer report status=pass with
    # an empty diagnostics list.
    @invariant.post
    def name_is_present(self):
        if not self.name:
            raise ValidationError({"name": ["must be present"]})


class OrderPlaced(Event, part_of=Order):
    name: String(required=True)


class PlaceOrder(Command, part_of=Order):
    name: String(required=True)


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command):
        pass


class ESAggregate(Aggregate, event_sourced=True):
    name: String(required=True)


class ESEvent(Event, part_of=ESAggregate):
    name: String(required=True)


class Inventory(Aggregate):
    name: String()


class InventoryItem(Entity, part_of=Inventory):
    sku: String()


class BadAggregate(Aggregate):
    name: String()
    item: HasOne("InventoryItem")


class InfoOrder(Aggregate):
    name = String(required=True)


class InfoPlaceOrder(Command, part_of=InfoOrder):
    name = String(required=True)


class InfoPlaceOrderHandler(CommandHandler, part_of=InfoOrder):
    @handle(InfoPlaceOrder)
    def handle_place_order(self, command):
        pass


# An event with no fields triggers EVENT_WITHOUT_DATA, an info diagnostic.
class InfoOrderNudged(Event, part_of=InfoOrder):
    pass


class InfoNudgeHandler(EventHandler, part_of=InfoOrder):
    @handle(InfoOrderNudged)
    def on_nudge(self, event):
        pass


class TestDomainCheckClean:
    @pytest.mark.no_test_domain
    def test_clean_domain_returns_pass(self):
        domain = Domain(name="CleanDomain", root_path=__file__)
        try:
            domain.register(Order)
            domain.register(PlaceOrder)
            domain.register(PlaceOrderHandler)

            result = domain.check(traverse=False)

            assert result["domain"] == "CleanDomain"
            assert result["status"] == "pass"
            assert result["errors"] == []
            assert result["diagnostics"] == []
            assert result["counts"]["errors"] == 0
            assert result["counts"]["warnings"] == 0
            assert result["counts"]["infos"] == 0
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_check_returns_expected_keys(self):
        domain = Domain(name="KeyCheck", root_path=__file__)
        try:
            domain.register(Order)
            result = domain.check(traverse=False)

            expected_keys = {
                "domain",
                "status",
                "errors",
                "diagnostics",
                "counts",
            }
            assert set(result.keys()) == expected_keys
            assert set(result["counts"].keys()) == {"errors", "warnings", "infos"}
        finally:
            domain.close()


class TestDomainCheckWarnings:
    @pytest.mark.no_test_domain
    def test_unused_command_produces_warning(self):
        domain = Domain(name="WarnDomain", root_path=__file__)
        try:
            domain.register(Order)
            domain.register(PlaceOrder)
            # PlaceOrder has no handler, so the command is unused.

            result = domain.check(traverse=False)

            assert result["status"] == "warn"
            assert result["errors"] == []
            assert result["counts"]["warnings"] > 0

            codes = [d["code"] for d in result["diagnostics"]]
            assert "UNUSED_COMMAND" in codes
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_es_event_missing_apply_produces_warning(self):
        domain = Domain(name="ESWarnDomain", root_path=__file__)
        try:
            domain.register(ESAggregate)
            domain.register(ESEvent)

            result = domain.check(traverse=False)

            assert result["status"] == "warn"
            codes = [d["code"] for d in result["diagnostics"]]
            assert "ES_EVENT_MISSING_APPLY" in codes
        finally:
            domain.close()


class TestDomainCheckErrors:
    @pytest.mark.no_test_domain
    def test_identity_strategy_error(self):
        domain = Domain(name="ErrDomain", root_path=__file__)
        try:
            domain.config["identity_strategy"] = "function"
            domain.register(Order)

            result = domain.check(traverse=False)

            assert result["status"] == "fail"
            assert result["counts"]["errors"] > 0
            assert any("Identity Strategy" in e["message"] for e in result["errors"])
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_cross_aggregate_has_one_error(self):
        domain = Domain(name="CrossAggDomain", root_path=__file__)
        try:
            domain.register(Inventory)
            domain.register(InventoryItem)
            domain.register(BadAggregate)

            result = domain.check(traverse=False)

            assert result["status"] == "fail"
            assert result["counts"]["errors"] > 0
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_errors_prevent_diagnostics(self):
        domain = Domain(name="MixedDomain", root_path=__file__)
        try:
            domain.config["identity_strategy"] = "function"
            domain.register(Order)
            domain.register(PlaceOrder)
            # The missing handler alone would give a warning. The identity error
            # stops the IR build, so no warning appears.

            result = domain.check(traverse=False)

            assert result["status"] == "fail"
            assert result["counts"]["errors"] > 0
            assert result["diagnostics"] == []
            assert result["counts"]["warnings"] == 0
        finally:
            domain.close()


class TestDomainCheckDiagnostics:
    @pytest.mark.no_test_domain
    def test_diagnostics_included_when_no_errors(self):
        domain = Domain(name="DiagDomain", root_path=__file__)
        try:
            domain.register(Order)
            domain.register(PlaceOrder)
            # The unused command appears in the warnings and in the IR diagnostics.

            result = domain.check(traverse=False)

            assert result["status"] == "warn"
            # The IR builder decides whether the list holds entries, so the test
            # checks only its type.
            assert isinstance(result["diagnostics"], list)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_diagnostics_empty_when_errors_present(self):
        domain = Domain(name="ErrNoDiag", root_path=__file__)
        try:
            domain.config["identity_strategy"] = "function"
            domain.register(Order)

            result = domain.check(traverse=False)

            assert result["status"] == "fail"
            assert result["diagnostics"] == []
            assert result["counts"]["warnings"] == 0
            assert result["counts"]["infos"] == 0
        finally:
            domain.close()


class TestDomainCheckIRFailure:
    @pytest.mark.no_test_domain
    def test_ir_failure_is_reported_as_an_error(self, monkeypatch, caplog):
        domain = Domain(name="IRFails", root_path=__file__)
        try:
            domain.register(Order)

            def _broken_to_ir():
                raise RuntimeError("IR builder crashed")

            monkeypatch.setattr(domain, "to_ir", _broken_to_ir)
            caplog.set_level(logging.DEBUG, logger="protean.domain")

            result = domain.check(traverse=False)

            assert result["status"] == "fail"
            assert result["counts"] == {"errors": 1, "warnings": 0, "infos": 0}
            assert result["errors"] == [
                {
                    "code": "RuntimeError",
                    "element": "to_ir",
                    "level": "error",
                    "message": "Could not build the IR: RuntimeError: IR builder crashed",
                }
            ]
            assert result["diagnostics"] == []
            records = [
                r
                for r in caplog.records
                if r.name == "protean.domain" and r.levelno >= logging.WARNING
            ]
            assert len(records) == 1
            assert records[0].getMessage() == (
                "Could not build the IR for domain 'IRFails': "
                "RuntimeError: IR builder crashed"
            )
            # No record carries a traceback, at any level.
            assert all(
                r.exc_info is None for r in caplog.records if r.name == "protean.domain"
            )
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_no_warning_when_ir_builds(self, caplog):
        domain = Domain(name="IRBuilds", root_path=__file__)
        try:
            domain.register(Order)
            caplog.set_level(logging.WARNING, logger="protean.domain")

            domain.check(traverse=False)

            assert [r for r in caplog.records if r.name == "protean.domain"] == []
        finally:
            domain.close()


class TestDomainCheckRootPathFallback:
    @pytest.mark.no_test_domain
    def test_module_name_root_path_checks_without_traversal(self, caplog):
        domain = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
        try:
            domain.register(Order)
            caplog.set_level(logging.DEBUG, logger="protean.domain")

            result = domain.check()

            assert result["errors"] == []
            records = [
                r
                for r in caplog.records
                if r.name == "protean.domain" and r.levelno >= logging.WARNING
            ]
            assert len(records) == 1
            assert records[0].getMessage() == (
                "Root path 'no_such_dir_1685' of domain 'ModuleRoot' is not a "
                "directory or file; checking the domain without traversal"
            )
            assert records[0].exc_info is None
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_matches_check_without_traversal(self):
        traversed = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
        try:
            traversed.register(Order)
            traversed_result = traversed.check()
        finally:
            traversed.close()
        untraversed = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
        try:
            untraversed.register(Order)

            assert traversed_result == untraversed.check(traverse=False)
        finally:
            untraversed.close()

    @pytest.mark.no_test_domain
    def test_existing_root_directory_still_traverses(self, tmp_path, caplog):
        (tmp_path / "sibling.py").write_text("LOADED = True\n")
        domain = Domain(name="DirRoot", root_path=str(tmp_path))
        try:
            domain.register(Order)
            caplog.set_level(logging.DEBUG, logger="protean.domain")

            domain.check()

            messages = [
                r.getMessage() for r in caplog.records if r.name == "protean.domain"
            ]
            assert f"Loading domain from {tmp_path}..." in messages
            assert not any("without traversal" in m for m in messages)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_init_on_a_missing_root_path_claims_no_folder_and_warns(self, caplog):
        domain = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
        domain.register(Order)
        caplog.set_level(logging.WARNING, logger="protean.domain")

        try:
            domain.init()

            assert domain not in [held for _, held in folders.claimed_folders()]
            assert [
                r.getMessage()
                for r in caplog.records
                if r.name == "protean.domain.folder_assignment"
            ] == [
                (
                    "Root path 'no_such_dir_1685' of domain 'ModuleRoot' is not a "
                    "directory; the domain claims no folder and imports no modules"
                )
            ]
        finally:
            domain.close()


class TestDomainCheckInfoStatus:
    @pytest.mark.no_test_domain
    def test_info_only_produces_info_status(self):
        domain = Domain(name="InfoDomain", root_path=__file__)
        try:
            domain.register(InfoOrder)
            domain.register(InfoPlaceOrder)
            domain.register(InfoPlaceOrderHandler)
            domain.register(InfoOrderNudged)
            domain.register(InfoNudgeHandler)

            result = domain.check(traverse=False)

            assert result["status"] == "info"
            assert result["counts"]["errors"] == 0
            assert result["counts"]["warnings"] == 0
            assert result["counts"]["infos"] > 0

            codes = [d["code"] for d in result["diagnostics"]]
            assert "EVENT_WITHOUT_DATA" in codes
        finally:
            domain.close()


class TestPrepareRefactoring:
    @pytest.mark.no_test_domain
    def test_init_still_works(self):
        # init() and check() share the element and handler preparation steps.
        domain = Domain(name="InitTest", root_path=__file__)
        try:
            domain.register(Order)
            domain.register(OrderPlaced)
            domain.register(PlaceOrder)
            domain.register(PlaceOrderHandler)

            domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_init_still_raises_on_error(self):
        # init() raises on the first validation error. check() collects every
        # error.
        domain = Domain(name="InitErrTest", root_path=__file__)
        try:
            domain.config["identity_strategy"] = "function"
            domain.register(Order)

            with pytest.raises(Exception):
                domain.init(traverse=False)
        finally:
            domain.close()
