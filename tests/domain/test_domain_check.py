import logging

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.entity import BaseEntity, invariant
from protean.core.event import BaseEvent
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import HasOne, String
from protean.utils import folders
from protean.utils.mixins import handle


class Order(BaseAggregate):
    name: String(required=True)

    # Without a pre or post invariant, the AGGREGATE_NO_INVARIANTS design nudge
    # (info) would fire, and the domain would no longer report status=pass with
    # an empty diagnostics list.
    @invariant.post
    def name_is_present(self):
        if not self.name:
            raise ValidationError({"name": ["must be present"]})


class OrderPlaced(BaseEvent):
    name: String(required=True)


class PlaceOrder(BaseCommand):
    name: String(required=True)


class PlaceOrderHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def handle_place_order(self, command):
        pass


class TestDomainCheckClean:
    @pytest.mark.no_test_domain
    def test_clean_domain_returns_pass(self):
        domain = Domain(name="CleanDomain", root_path=__file__)
        domain.register(Order)
        domain.register(PlaceOrder, part_of=Order)
        domain.register(PlaceOrderHandler, part_of=Order)

        result = domain.check(traverse=False)

        assert result["domain"] == "CleanDomain"
        assert result["status"] == "pass"
        assert result["errors"] == []
        assert result["diagnostics"] == []
        assert result["counts"]["errors"] == 0
        assert result["counts"]["warnings"] == 0
        assert result["counts"]["infos"] == 0
        domain.close()

    @pytest.mark.no_test_domain
    def test_check_returns_expected_keys(self):
        domain = Domain(name="KeyCheck", root_path=__file__)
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
        domain.close()


class TestDomainCheckWarnings:
    @pytest.mark.no_test_domain
    def test_unused_command_produces_warning(self):
        domain = Domain(name="WarnDomain", root_path=__file__)
        domain.register(Order)
        domain.register(PlaceOrder, part_of=Order)
        # PlaceOrder has no handler, so the command is unused.

        result = domain.check(traverse=False)

        assert result["status"] == "warn"
        assert result["errors"] == []
        assert result["counts"]["warnings"] > 0

        codes = [d["code"] for d in result["diagnostics"]]
        assert "UNUSED_COMMAND" in codes
        domain.close()

    @pytest.mark.no_test_domain
    def test_es_event_missing_apply_produces_warning(self):
        class ESAggregate(BaseAggregate):
            name: String(required=True)

        class ESEvent(BaseEvent):
            name: String(required=True)

        domain = Domain(name="ESWarnDomain", root_path=__file__)
        domain.register(ESAggregate, event_sourced=True)
        domain.register(ESEvent, part_of=ESAggregate)

        result = domain.check(traverse=False)

        assert result["status"] == "warn"
        codes = [d["code"] for d in result["diagnostics"]]
        assert "ES_EVENT_MISSING_APPLY" in codes
        domain.close()


class TestDomainCheckErrors:
    @pytest.mark.no_test_domain
    def test_identity_strategy_error(self):
        domain = Domain(name="ErrDomain", root_path=__file__)
        domain.config["identity_strategy"] = "function"
        domain.register(Order)

        result = domain.check(traverse=False)

        assert result["status"] == "fail"
        assert result["counts"]["errors"] > 0
        assert any("Identity Strategy" in e["message"] for e in result["errors"])
        domain.close()

    @pytest.mark.no_test_domain
    def test_cross_aggregate_has_one_error(self):
        class Inventory(BaseAggregate):
            name: String()

        class InventoryItem(BaseEntity):
            sku: String()

        class BadAggregate(BaseAggregate):
            name: String()
            item: HasOne("InventoryItem")

        domain = Domain(name="CrossAggDomain", root_path=__file__)
        domain.register(Inventory)
        domain.register(InventoryItem, part_of=Inventory)
        domain.register(BadAggregate)

        result = domain.check(traverse=False)

        assert result["status"] == "fail"
        assert result["counts"]["errors"] > 0
        domain.close()

    @pytest.mark.no_test_domain
    def test_errors_prevent_diagnostics(self):
        domain = Domain(name="MixedDomain", root_path=__file__)
        domain.config["identity_strategy"] = "function"
        domain.register(Order)
        domain.register(PlaceOrder, part_of=Order)
        # The missing handler alone would give a warning. The identity error
        # stops the IR build, so no warning appears.

        result = domain.check(traverse=False)

        assert result["status"] == "fail"
        assert result["counts"]["errors"] > 0
        assert result["diagnostics"] == []
        assert result["counts"]["warnings"] == 0
        domain.close()


class TestDomainCheckDiagnostics:
    @pytest.mark.no_test_domain
    def test_diagnostics_included_when_no_errors(self):
        domain = Domain(name="DiagDomain", root_path=__file__)
        domain.register(Order)
        domain.register(PlaceOrder, part_of=Order)
        # The unused command appears in the warnings and in the IR diagnostics.

        result = domain.check(traverse=False)

        assert result["status"] == "warn"
        # The IR builder decides whether the list holds entries, so the test
        # checks only its type.
        assert isinstance(result["diagnostics"], list)
        domain.close()

    @pytest.mark.no_test_domain
    def test_diagnostics_empty_when_errors_present(self):
        domain = Domain(name="ErrNoDiag", root_path=__file__)
        domain.config["identity_strategy"] = "function"
        domain.register(Order)

        result = domain.check(traverse=False)

        assert result["status"] == "fail"
        assert result["diagnostics"] == []
        assert result["counts"]["warnings"] == 0
        assert result["counts"]["infos"] == 0
        domain.close()


class TestDomainCheckIRFailure:
    @pytest.mark.no_test_domain
    def test_ir_failure_is_reported_as_an_error(self, monkeypatch, caplog):
        domain = Domain(name="IRFails", root_path=__file__)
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
        domain.close()

    @pytest.mark.no_test_domain
    def test_no_warning_when_ir_builds(self, caplog):
        domain = Domain(name="IRBuilds", root_path=__file__)
        domain.register(Order)
        caplog.set_level(logging.WARNING, logger="protean.domain")

        domain.check(traverse=False)

        assert [r for r in caplog.records if r.name == "protean.domain"] == []
        domain.close()


class TestDomainCheckRootPathFallback:
    @pytest.mark.no_test_domain
    def test_module_name_root_path_checks_without_traversal(self, caplog):
        domain = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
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
        domain.close()

    @pytest.mark.no_test_domain
    def test_matches_check_without_traversal(self):
        traversed = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
        traversed.register(Order)
        traversed_result = traversed.check()
        traversed.close()
        untraversed = Domain(name="ModuleRoot", root_path="no_such_dir_1685")
        untraversed.register(Order)

        assert traversed_result == untraversed.check(traverse=False)
        untraversed.close()

    @pytest.mark.no_test_domain
    def test_existing_root_directory_still_traverses(self, tmp_path, caplog):
        (tmp_path / "sibling.py").write_text("LOADED = True\n")
        domain = Domain(name="DirRoot", root_path=str(tmp_path))
        domain.register(Order)
        caplog.set_level(logging.DEBUG, logger="protean.domain")

        domain.check()

        messages = [
            r.getMessage() for r in caplog.records if r.name == "protean.domain"
        ]
        assert f"Loading domain from {tmp_path}..." in messages
        assert not any("without traversal" in m for m in messages)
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
        from protean.core.event_handler import BaseEventHandler

        class InfoOrder(BaseAggregate):
            name = String(required=True)

        class InfoPlaceOrder(BaseCommand):
            name = String(required=True)

        class InfoPlaceOrderHandler(BaseCommandHandler):
            @handle(InfoPlaceOrder)
            def handle_place_order(self, command):
                pass

        # An event with no fields triggers EVENT_WITHOUT_DATA, an info diagnostic.
        class InfoOrderNudged(BaseEvent):
            pass

        class InfoNudgeHandler(BaseEventHandler):
            @handle(InfoOrderNudged)
            def on_nudge(self, event):
                pass

        domain = Domain(name="InfoDomain", root_path=__file__)
        domain.register(InfoOrder)
        domain.register(InfoPlaceOrder, part_of=InfoOrder)
        domain.register(InfoPlaceOrderHandler, part_of=InfoOrder)
        domain.register(InfoOrderNudged, part_of=InfoOrder)
        domain.register(InfoNudgeHandler, part_of=InfoOrder)

        result = domain.check(traverse=False)

        assert result["status"] == "info"
        assert result["counts"]["errors"] == 0
        assert result["counts"]["warnings"] == 0
        assert result["counts"]["infos"] > 0

        codes = [d["code"] for d in result["diagnostics"]]
        assert "EVENT_WITHOUT_DATA" in codes
        domain.close()


class TestPrepareRefactoring:
    @pytest.mark.no_test_domain
    def test_init_still_works(self):
        # init() and check() share the element and handler preparation steps.
        domain = Domain(name="InitTest", root_path=__file__)
        domain.register(Order)
        domain.register(OrderPlaced, part_of=Order)
        domain.register(PlaceOrder, part_of=Order)
        domain.register(PlaceOrderHandler, part_of=Order)

        domain.init(traverse=False)
        domain.close()

    @pytest.mark.no_test_domain
    def test_init_still_raises_on_error(self):
        # init() raises on the first validation error. check() collects every
        # error.
        domain = Domain(name="InitErrTest", root_path=__file__)
        domain.config["identity_strategy"] = "function"
        domain.register(Order)

        with pytest.raises(Exception):
            domain.init(traverse=False)
        domain.close()
