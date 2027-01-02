"""Most tests reach ``DomainValidator`` through ``Domain.init()``, the path production uses."""

import logging

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    Projection,
    Projector,
    Query,
    QueryHandler,
    apply,
)
from protean.domain import Domain
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import auto, field
from protean.utils import fqn
from protean.utils.mixins import handle, read


class Account(Aggregate):
    name: str


class AccountEntity(Entity, part_of=Account):
    label: str | None = None


class AccountCreatedForAccount(Event, part_of=Account):
    name: str


class CreateAccount(Command, part_of=Account):
    name: str


class Handler(CommandHandler, part_of=Account):
    @handle(CreateAccount)
    def create(self, command: CreateAccount) -> None:
        pass


class ESAggregate(Aggregate, event_sourced=True):
    name: str | None = None


class AccountCreated(Event, part_of=ESAggregate):
    name: str


class SomeEvent(Event, part_of=ESAggregate):
    data: str | None = None


class CreateAccountForESAggregate(Command, part_of=ESAggregate):
    name: str


class AccountCreatedWithApply(Event, part_of="ESAggregateWithApply"):
    name: str


class ESAggregateWithApply(Aggregate, event_sourced=True):
    name: str | None = None

    @apply
    def on_created(self, event: AccountCreatedWithApply) -> None:
        pass


class Parent(Aggregate):
    name: str | None = None
    children: list["NonExistentChild"] = field(default_factory=list)  # noqa: F821


class Dummy(Aggregate):
    pass


class Order(Aggregate):
    name: str | None = None
    detail: "OrderDetail | None" = None


class OrderDetail(Entity, part_of=Order):
    info: str | None = None


class Catalog(Aggregate):
    name: str | None = None
    items: list["CatalogItem"] = field(default_factory=list)


class CatalogItem(Entity, part_of=Catalog):
    sku: str | None = None


class Warehouse(Aggregate):
    name: str | None = None


class Shelf(Entity, part_of=Warehouse):
    label: str | None = None


class Store(Aggregate):
    name: str | None = None
    shelf: "Shelf | None" = None


class Dept(Aggregate):
    name: str | None = None


class Worker(Entity, part_of=Dept):
    name: str | None = None


class Project(Aggregate):
    name: str | None = None
    workers: list["Worker"] = field(default_factory=list)


class SharedEvent(Event, part_of="AggA"):
    data: str | None = None


class AggA(Aggregate, event_sourced=True):
    name: str | None = None

    @apply
    def on_shared(self, event: SharedEvent) -> None:
        pass


class AggB(Aggregate, event_sourced=True):
    name: str | None = None

    @apply
    def on_shared(self, event: SharedEvent) -> None:
        pass


class DeptOnPrimaryDatabase(Aggregate, database="primary"):
    name: str | None = None
    dean: "Dean | None" = None


class Dean(Entity, part_of=DeptOnPrimaryDatabase):
    name: str | None = None


class UserProjection(Projection):
    user_id: str = auto(identifier=True)
    name: str | None = None


class UserProjector(Projector, projector_for=UserProjection, aggregates=[Account]):
    @handle(AccountCreatedForAccount)
    def on_created(self, event: AccountCreatedForAccount) -> None:
        pass


class GhostProjection(Projection):
    ghost_id: str = auto(identifier=True)
    name: str | None = None


class BadProjector(Projector, projector_for=GhostProjection, aggregates=[Account]):
    pass


class ItemProjection(Projection):
    item_id: str = auto(identifier=True)
    name: str | None = None


class FindItems(Query, part_of=ItemProjection):
    keyword: str | None = None


class MissingProjection(Projection):
    proj_id: str = auto(identifier=True)
    name: str | None = None


class SearchItems(Query, part_of=MissingProjection):
    keyword: str | None = None


class ReportProjection(Projection):
    report_id: str = auto(identifier=True)
    title: str | None = None


class GetReport(Query, part_of=ReportProjection):
    report_id: str | None = None


class ReportQueryHandler(QueryHandler, part_of=ReportProjection):
    @read(GetReport)
    def get(self, query: GetReport):
        pass


class AbsentProjection(Projection):
    absent_id: str = auto(identifier=True)
    name: str | None = None


class FetchData(Query, part_of=AbsentProjection):
    data_id: str | None = None


class DataQueryHandler(QueryHandler, part_of=AbsentProjection):
    @read(FetchData)
    def fetch(self, query: FetchData):
        pass


class OrderWithPublishedEvent(Aggregate):
    name: str | None = None


class OrderShipped(Event, part_of=OrderWithPublishedEvent, published=True):
    order_id: str | None = None


class TestCheckUnresolvedReferences:
    """``test_unresolved_reference_errors.py`` covers these cases in full."""

    @pytest.mark.no_test_domain
    def test_unresolved_has_many_raises_configuration_error(self):
        domain = Domain(__name__, "Tests")
        try:
            domain.register(Parent)

            with pytest.raises(ConfigurationError, match="Unresolved references"):
                domain.init(traverse=False)
        finally:
            domain.close()


class TestValidateIdentityConfig:
    @pytest.mark.no_test_domain
    def test_function_strategy_without_identity_function_raises_error(self):
        domain = Domain()
        try:
            domain.config["identity_strategy"] = "function"

            domain.register(Dummy)

            with pytest.raises(ConfigurationError, match="no Identity Function"):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_function_strategy_with_identity_function_passes(self):
        domain = Domain(identity_function=lambda: 7)
        try:
            domain.config["identity_strategy"] = "function"
            domain.config["identity_type"] = "integer"

            domain.register(Dummy)
            domain.init(traverse=False)
        finally:
            domain.close()

    def test_uuid_strategy_passes_without_identity_function(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)


class TestValidateAssociationFields:
    def test_valid_has_one_within_same_cluster_passes(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderDetail)
        test_domain.init(traverse=False)

    def test_valid_has_many_within_same_cluster_passes(self, test_domain):
        test_domain.register(Catalog)
        test_domain.register(CatalogItem)
        test_domain.init(traverse=False)

    def test_has_one_targeting_cross_cluster_entity_raises_error(self, test_domain):
        test_domain.register(Warehouse)
        test_domain.register(Shelf)
        test_domain.register(Store)

        with pytest.raises(IncorrectUsageError, match="different aggregate"):
            test_domain.init(traverse=False)

    def test_has_many_targeting_cross_cluster_entity_raises_error(self, test_domain):
        test_domain.register(Dept)
        test_domain.register(Worker)
        test_domain.register(Project)

        with pytest.raises(IncorrectUsageError, match="different aggregate"):
            test_domain.init(traverse=False)


class TestValidateEventSourcedAggregates:
    def test_single_event_sourced_aggregate_passes(self, test_domain):
        test_domain.register(ESAggregateWithApply)
        test_domain.register(AccountCreatedWithApply)
        test_domain.init(traverse=False)

    def test_duplicate_event_across_es_aggregates_raises_error(
        self, test_domain, monkeypatch
    ):
        test_domain.register(AggA)
        test_domain.register(AggB)
        test_domain.register(SharedEvent)

        # The test adds the event to AggB's map by hand to create the duplicate.
        monkeypatch.setitem(AggB._events_cls_map, fqn(SharedEvent), SharedEvent)

        with pytest.raises(
            IncorrectUsageError, match="associated with multiple event sourced"
        ):
            test_domain.init(traverse=False)


class TestEntityDatabase:
    def test_entity_takes_the_aggregate_database(self, test_domain):
        test_domain.register(DeptOnPrimaryDatabase)
        test_domain.register(Dean)
        test_domain.init(traverse=False)

        assert Dean.meta_.database == "primary"


class TestValidateProjectorAssociations:
    def test_projector_for_registered_projection_passes(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreatedForAccount)
        test_domain.register(UserProjection)
        test_domain.register(UserProjector)
        test_domain.init(traverse=False)

    def test_projector_for_unregistered_projection_raises_error(self, test_domain):
        test_domain.register(Account)

        test_domain.register(BadProjector)

        with pytest.raises(IncorrectUsageError, match="is not a Projection"):
            test_domain.init(traverse=False)


class TestValidateQueryAssociations:
    def test_query_for_registered_projection_passes(self, test_domain):
        test_domain.register(ItemProjection)
        test_domain.register(FindItems)
        test_domain.init(traverse=False)

    def test_query_for_unregistered_projection_raises_error(self, test_domain):
        test_domain.register(SearchItems)

        with pytest.raises(IncorrectUsageError, match="is not a Projection"):
            test_domain.init(traverse=False)


class TestValidateQueryHandlerAssociations:
    def test_query_handler_for_registered_projection_passes(self, test_domain):
        test_domain.register(ReportProjection)
        test_domain.register(GetReport)
        test_domain.register(ReportQueryHandler)
        test_domain.init(traverse=False)

    def test_query_handler_for_unregistered_projection_raises_error(self, test_domain):
        test_domain.register(FetchData)
        test_domain.register(DataQueryHandler)

        with pytest.raises(IncorrectUsageError, match="is not a Projection"):
            test_domain.init(traverse=False)


class TestWarnUnhandledCommands:
    def test_unhandled_command_logs_warning(self, test_domain, caplog):
        test_domain.register(Account)
        test_domain.register(CreateAccount)

        with caplog.at_level(logging.WARNING, logger="protean.domain.validation"):
            test_domain.init(traverse=False)

        assert any(
            "CreateAccount" in r.message and "handler" in r.message
            for r in caplog.records
        )

    def test_handled_command_no_warning(self, test_domain, caplog):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.register(Handler)

        with caplog.at_level(logging.WARNING, logger="protean.domain.validation"):
            test_domain.init(traverse=False)

        assert not any(
            "CreateAccount" in r.message and "handler" in r.message
            for r in caplog.records
        )


class TestWarnMissingApplyHandlers:
    def test_event_without_apply_handler_logs_warning(self, test_domain, caplog):
        test_domain.register(ESAggregate)
        test_domain.register(AccountCreated)

        with caplog.at_level(logging.WARNING, logger="protean.domain.validation"):
            test_domain.init(traverse=False)

        assert any(
            "AccountCreated" in r.message and "@apply" in r.message
            for r in caplog.records
        )

    def test_event_with_apply_handler_no_warning(self, test_domain, caplog):
        test_domain.register(ESAggregateWithApply)
        test_domain.register(AccountCreatedWithApply)

        with caplog.at_level(logging.WARNING, logger="protean.domain.validation"):
            test_domain.init(traverse=False)

        assert not any(
            "AccountCreated" in r.message and "@apply" in r.message
            for r in caplog.records
        )

    def test_non_es_aggregate_events_not_warned(self, test_domain, caplog):
        test_domain.register(Account)
        test_domain.register(AccountCreatedForAccount)

        with caplog.at_level(logging.WARNING, logger="protean.domain.validation"):
            test_domain.init(traverse=False)

        assert not any("@apply" in r.message for r in caplog.records)


class TestValidateOrchestration:
    def test_valid_domain_passes_all_checks(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountEntity)
        test_domain.register(CreateAccount)
        test_domain.register(AccountCreatedForAccount)
        test_domain.register(Handler)
        test_domain.init(traverse=False)


class TestStructuredWarnings:
    # Each warning dict has the code, element, level and message keys of an IR
    # diagnostic.

    def test_unhandled_command_collected_as_structured_warning(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.init(traverse=False)

        warnings = test_domain._validator.warnings
        assert len(warnings) == 1
        w = warnings[0]
        assert w["code"] == "UNUSED_COMMAND"
        assert "CreateAccount" in w["element"]
        assert w["level"] == "warning"
        assert "handler" in w["message"]

    def test_missing_apply_handler_collected_as_structured_warning(self, test_domain):
        test_domain.register(ESAggregate)
        test_domain.register(AccountCreated)
        test_domain.init(traverse=False)

        warnings = test_domain._validator.warnings
        es_warnings = [w for w in warnings if w["code"] == "ES_EVENT_MISSING_APPLY"]
        assert len(es_warnings) == 1
        assert "AccountCreated" in es_warnings[0]["element"]
        assert "@apply" in es_warnings[0]["message"]

    @pytest.mark.no_test_domain
    def test_published_event_no_broker_collected_as_structured_warning(self):
        domain = Domain(__name__, "TestPublished")
        try:
            domain.register(OrderWithPublishedEvent)
            domain.register(OrderShipped)
            domain.init(traverse=False)

            warnings = domain._validator.warnings
            broker_warnings = [
                w for w in warnings if w["code"] == "PUBLISHED_NO_EXTERNAL_BROKER"
            ]
            assert len(broker_warnings) == 1
            assert "published events" in broker_warnings[0]["message"]
        finally:
            domain.close()

    def test_no_warnings_when_domain_is_well_formed(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.register(Handler)
        test_domain.init(traverse=False)

        assert test_domain._validator.warnings == []

    def test_warnings_property_returns_copy(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.init(traverse=False)

        warnings = test_domain._validator.warnings
        warnings.clear()
        assert len(test_domain._validator.warnings) == 1

    def test_multiple_warnings_collected(self, test_domain):
        test_domain.register(ESAggregate)
        test_domain.register(SomeEvent)
        test_domain.register(CreateAccountForESAggregate)
        test_domain.init(traverse=False)

        warnings = test_domain._validator.warnings
        codes = {w["code"] for w in warnings}
        assert "UNUSED_COMMAND" in codes
        assert "ES_EVENT_MISSING_APPLY" in codes


class TestStructuredErrors:
    def test_errors_empty_on_valid_domain(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)

        assert test_domain._validator.errors == []

    def test_errors_property_returns_copy(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)

        # A valid domain has no errors, so the test adds one by hand.
        test_domain._validator._errors.append(
            {"code": "TEST", "element": "x", "level": "error", "message": "test"}
        )
        errors = test_domain._validator.errors
        errors.clear()
        assert len(test_domain._validator.errors) == 1


class TestReset:
    def test_reset_clears_warnings(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.init(traverse=False)

        assert len(test_domain._validator.warnings) > 0
        test_domain._validator.reset()
        assert test_domain._validator.warnings == []

    def test_reset_clears_errors(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)

        # A valid domain has no errors, so the test adds one by hand.
        test_domain._validator._errors.append(
            {"code": "TEST", "element": "x", "level": "error", "message": "test"}
        )
        assert len(test_domain._validator.errors) == 1
        test_domain._validator.reset()
        assert test_domain._validator.errors == []

    def test_reset_clears_both(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.init(traverse=False)

        test_domain._validator._errors.append(
            {"code": "TEST", "element": "x", "level": "error", "message": "test"}
        )
        assert len(test_domain._validator.warnings) > 0
        assert len(test_domain._validator.errors) > 0

        test_domain._validator.reset()
        assert test_domain._validator.warnings == []
        assert test_domain._validator.errors == []


class TestValidateOutboxSetting:
    @pytest.mark.no_test_domain
    def test_outbox_with_event_store_subscription_raises_error(self):
        domain = Domain(__name__, "TestOutbox")
        try:
            domain.config["enable_outbox"] = True
            domain.config["server"] = {"default_subscription_type": "event_store"}

            domain.register(Account)

            with pytest.raises(
                ConfigurationError, match="nothing reads what it publishes"
            ):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_outbox_with_stream_subscription_passes(self):
        domain = Domain(__name__, "TestOutbox")
        try:
            domain.config["outbox"]["enabled"] = True
            domain.config["server"] = {"default_subscription_type": "stream"}

            domain.register(Account)
            domain.init(traverse=False)
        finally:
            domain.close()

    def test_no_outbox_passes(self, test_domain):
        test_domain.register(Account)
        test_domain.init(traverse=False)


class TestValidatePriorityLanesConfig:
    @pytest.mark.no_test_domain
    def test_enabled_must_be_bool(self):
        domain = Domain(__name__, "TestLanes")
        try:
            domain.config["server"] = {"priority_lanes": {"enabled": "yes"}}

            domain.register(Account)

            with pytest.raises(ConfigurationError, match="must be a bool"):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_threshold_must_be_numeric(self):
        domain = Domain(__name__, "TestLanes")
        try:
            domain.config["server"] = {
                "priority_lanes": {"enabled": True, "threshold": "high"}
            }

            domain.register(Account)

            with pytest.raises(ConfigurationError, match="must be an integer"):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_backfill_suffix_must_be_nonempty_string(self):
        domain = Domain(__name__, "TestLanes")
        try:
            domain.config["server"] = {
                "priority_lanes": {
                    "enabled": True,
                    "threshold": 100,
                    "backfill_suffix": "",
                }
            }

            domain.register(Account)

            with pytest.raises(ConfigurationError, match="non-empty string"):
                domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_valid_priority_lanes_config_passes(self):
        domain = Domain(__name__, "TestLanes")
        try:
            domain.config["server"] = {
                "priority_lanes": {
                    "enabled": True,
                    "threshold": 100,
                    "backfill_suffix": "backfill",
                }
            }

            domain.register(Account)
            domain.init(traverse=False)
        finally:
            domain.close()


class TestValidateAll:
    @pytest.mark.no_test_domain
    def test_collects_multiple_errors(self):
        domain = Domain(__name__, "TestMultiError")
        # With no identity function, ``_validate_identity_config`` reports an error.
        domain.config["identity_strategy"] = "function"
        # Outbox with event_store subscriptions makes
        # ``_validate_outbox_setting`` report an error.
        domain.config["enable_outbox"] = True
        domain.config["server"] = {"default_subscription_type": "event_store"}

        try:
            domain.register(Account)
            # These are the init steps that run before validation.
            domain._resolve_references()
            domain._validator.check_unresolved_references()
            domain._assign_aggregate_clusters()
            domain._set_aggregate_cluster_options()
            domain._generate_fact_event_classes()
            domain._set_and_record_event_and_command_type()
            domain._build_upcaster_chains()
            domain._setup_command_handlers()
            domain._setup_event_handlers()
            domain._setup_projectors()
            domain._setup_process_managers()
            domain._set_query_type()
            domain._setup_query_handlers()

            domain._validator.validate_all()

            errors = domain._validator.errors
            assert len(errors) >= 2
            codes = {e["code"] for e in errors}
            assert "ConfigurationError" in codes
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_validate_all_collects_only_errors(self):
        domain = Domain(__name__, "TestMixed")
        # With no identity function, validation reports an error.
        domain.config["identity_strategy"] = "function"

        try:
            domain.register(Account)
            # A command with no handler is a warning condition.
            domain.register(CreateAccount)

            domain._resolve_references()
            domain._validator.check_unresolved_references()
            domain._assign_aggregate_clusters()
            domain._set_aggregate_cluster_options()
            domain._generate_fact_event_classes()
            domain._set_and_record_event_and_command_type()
            domain._build_upcaster_chains()
            domain._setup_command_handlers()
            domain._setup_event_handlers()
            domain._setup_projectors()
            domain._setup_process_managers()
            domain._set_query_type()
            domain._setup_query_handlers()

            domain._validator.validate_all()

            assert len(domain._validator.errors) >= 1
            # IRBuilder diagnostics report warnings, so ``validate_all()`` collects none.
            assert domain._validator.warnings == []
        finally:
            domain.close()

    def test_validate_still_raises_on_first_error(self, test_domain):
        test_domain.config["identity_strategy"] = "function"

        test_domain.register(Account)

        with pytest.raises(ConfigurationError, match="no Identity Function"):
            test_domain.init(traverse=False)

    def test_clean_domain_has_no_errors(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.register(Handler)
        test_domain.init(traverse=False)

        test_domain._validator.validate_all()
        assert test_domain._validator.errors == []
        assert test_domain._validator.warnings == []

    def test_validate_all_resets_before_collecting(self, test_domain):
        test_domain.config["identity_strategy"] = "function"
        test_domain.register(Account)
        test_domain.register(CreateAccount)

        test_domain._prepare(traverse=False, validate=False)

        test_domain._validator.validate_all()
        assert len(test_domain._validator.errors) >= 1

        error_count = len(test_domain._validator.errors)
        test_domain._validator.validate_all()
        assert len(test_domain._validator.errors) == error_count
