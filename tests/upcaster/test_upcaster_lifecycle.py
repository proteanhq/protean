from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.upcaster import BaseUpcaster
from protean.fields import String
from protean.utils import DomainObjects


class Order(BaseAggregate):
    name = String(max_length=100)


class OrderPlaced(BaseEvent):
    __version__ = 2
    name = String()


class UpcastOrderPlacedV1ToV2(BaseUpcaster):
    def upcast(self, data):
        return data


def _register_valid(test_domain):
    test_domain.register(Order, event_sourced=True)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.upcaster(
        UpcastOrderPlacedV1ToV2,
        event_type=OrderPlaced,
        from_version=1,
        to_version=2,
    )


class TestUpcasterStandardLifecycle:
    def test_upcaster_carries_the_upcaster_element_type(self):
        assert UpcastOrderPlacedV1ToV2.element_type == DomainObjects.UPCASTER

    def test_registered_upcaster_lands_in_the_domain_registry(self, test_domain):
        _register_valid(test_domain)
        bucket = test_domain._domain_registry._elements[DomainObjects.UPCASTER.value]
        assert UpcastOrderPlacedV1ToV2 in [record.cls for record in bucket.values()]

    def test_upcasters_property_is_sourced_from_the_registry(self, test_domain):
        _register_valid(test_domain)
        assert UpcastOrderPlacedV1ToV2 in test_domain._upcasters

    def test_imperative_register_routes_like_the_decorator(self, test_domain):
        # The class carries ``element_type``, so ``domain.register`` adds the same
        # registry entry as ``@domain.upcaster``.
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(
            UpcastOrderPlacedV1ToV2,
            event_type=OrderPlaced,
            from_version=1,
            to_version=2,
        )
        assert UpcastOrderPlacedV1ToV2 in test_domain._upcasters


class TestUpcasterInIR:
    def test_upcaster_appears_in_the_ir_elements_index(self, test_domain):
        _register_valid(test_domain)
        test_domain.init(traverse=False)

        upcasters = test_domain.to_ir()["elements"].get("UPCASTER", [])
        assert len(upcasters) == 1
        assert any("UpcastOrderPlacedV1ToV2" in fqn for fqn in upcasters)

    def test_upcaster_chain_is_projected_into_the_ir(self, test_domain):
        # The IR compatibility check reads upcaster coverage from these edges and
        # needs no live domain.
        _register_valid(test_domain)
        test_domain.init(traverse=False)

        assert test_domain.to_ir()["upcasters"] == {
            "OrderPlaced": [{"from_version": 1, "to_version": 2}]
        }

    def test_upcaster_free_domain_omits_the_section(self, test_domain):
        # Leaving the section out keeps the IR and its checksum byte-identical for
        # a domain with no upcasters.
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        assert "upcasters" not in test_domain.to_ir()


class TestMalformedChainReportedByCheck:
    def test_duplicate_chain_is_a_structured_error(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlaced, part_of=Order)

        class UpcastA(BaseUpcaster):
            def upcast(self, data):
                return data

        class UpcastB(BaseUpcaster):
            def upcast(self, data):
                return data

        # Two upcasters for one event and one ``from_version`` make the chain malformed.
        test_domain.upcaster(
            UpcastA, event_type=OrderPlaced, from_version=1, to_version=2
        )
        test_domain.upcaster(
            UpcastB, event_type=OrderPlaced, from_version=1, to_version=2
        )

        result = test_domain.check(traverse=False)

        assert result["status"] == "fail"
        assert result["counts"]["errors"] >= 1
        upcaster_errors = [
            e for e in result["errors"] if "upcaster" in e["message"].lower()
        ]
        assert len(upcaster_errors) == 1
        assert upcaster_errors[0]["level"] == "error"

    def test_valid_chain_reports_no_upcaster_error(self, test_domain):
        _register_valid(test_domain)

        result = test_domain.check(traverse=False)

        upcaster_errors = [
            e for e in result["errors"] if "upcaster" in e["message"].lower()
        ]
        assert upcaster_errors == []

    def test_repeated_check_is_idempotent(self, test_domain):
        # The chain build keeps no state across calls, so a second ``check()``
        # reports the same single error.
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlaced, part_of=Order)

        class UpcastA(BaseUpcaster):
            def upcast(self, data):
                return data

        class UpcastB(BaseUpcaster):
            def upcast(self, data):
                return data

        test_domain.upcaster(
            UpcastA, event_type=OrderPlaced, from_version=1, to_version=2
        )
        test_domain.upcaster(
            UpcastB, event_type=OrderPlaced, from_version=1, to_version=2
        )

        first = [
            e
            for e in test_domain.check(traverse=False)["errors"]
            if "upcaster" in e["message"].lower()
        ]
        second = [
            e
            for e in test_domain.check(traverse=False)["errors"]
            if "upcaster" in e["message"].lower()
        ]
        assert len(first) == 1
        assert second == first

    def test_string_event_type_resolves_for_a_registered_event(self, test_domain):
        test_domain.register(Order, event_sourced=True)
        test_domain.register(OrderPlaced, part_of=Order)

        class UpcastByName(BaseUpcaster):
            def upcast(self, data):
                return data

        test_domain.upcaster(
            UpcastByName, event_type="OrderPlaced", from_version=1, to_version=2
        )

        result = test_domain.check(traverse=False)

        assert result["status"] != "fail"
        upcaster_errors = [
            e for e in result["errors"] if "upcaster" in e["message"].lower()
        ]
        assert upcaster_errors == []

    def test_string_event_type_for_unregistered_event_is_a_clean_error(
        self, test_domain
    ):
        # The chain check finds no registered event at the end of the chain. It
        # reports the unknown name as a structured error before the code can raise
        # ``AttributeError``.
        test_domain.register(Order, event_sourced=True)

        class UpcastByName(BaseUpcaster):
            def upcast(self, data):
                return data

        test_domain.upcaster(
            UpcastByName, event_type="Nonexistent", from_version=1, to_version=2
        )

        result = test_domain.check(traverse=False)

        assert result["status"] == "fail"
        assert len(result["errors"]) == 1
        assert "Nonexistent" in result["errors"][0]["message"]

    def test_check_does_not_build_the_runtime_chain(self, test_domain):
        # ``check()`` validates a throwaway chain. Only ``init()`` builds the chain
        # that deserialization uses.
        _register_valid(test_domain)

        test_domain.check(traverse=False)
        assert not test_domain._upcaster_chain.needs_upcasting("Test.OrderPlaced.v1")

        test_domain.init(traverse=False)
        assert test_domain._upcaster_chain.needs_upcasting("Test.OrderPlaced.v1")
