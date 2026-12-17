"""``protean check`` reports ``UPCASTER_GAP`` when an event's ``__version__`` is ahead of its upcasters.

Without the check, the gap shows only at read time, as a ``DeserializationError``
when an old stored payload loads.
"""

import pytest

from protean import Aggregate, Event, Upcaster
from protean.domain import Domain
from protean.fields import String
from protean.ir.builder import IRBuilder
from protean.utils.upcasting import missing_upcaster_source_versions


class TestMissingUpcasterSourceVersions:
    @pytest.mark.parametrize(
        "edges, current, expected",
        [
            ([], 1, []),  # No earlier version exists.
            ([], 2, [1]),  # No upcaster covers v1.
            ([], 3, [1, 2]),  # No upcaster covers v1 or v2.
            ([(1, 2), (2, 3)], 3, []),  # The chain covers every version.
            ([(2, 3)], 3, [1]),  # Only v2 has an upcaster.
            ([(1, 2)], 3, [1, 2]),  # The chain ends at v2 and never reaches v3.
            ([(1, 3)], 3, [2]),  # Nothing upcasts from v2.
            # The coverage walk keeps a set of seen versions, so it stops on this
            # cycle before v3 and leaves v1 and v2 uncovered.
            ([(1, 2), (2, 1)], 3, [1, 2]),
        ],
    )
    def test_coverage(self, edges, current, expected):
        assert missing_upcaster_source_versions(edges, current) == expected


@pytest.mark.no_test_domain
class TestUpcasterGapDiagnostic:
    def _gaps(self, domain):
        result = domain.check(traverse=False)
        return [d for d in result["diagnostics"] if d["code"] == "UPCASTER_GAP"]

    def test_zero_upcasters_at_v2_is_a_gap(self):
        domain = Domain(name="GapZero")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class OrderPlaced(Event, part_of=Order):
            __version__ = 2
            name = String()

        domain.register(OrderPlaced)

        gaps = self._gaps(domain)
        assert len(gaps) == 1
        assert gaps[0]["level"] == "warning"
        assert "OrderPlaced" in gaps[0]["element"]
        assert "v1" in gaps[0]["message"]

    def test_partial_coverage_is_a_gap(self):
        domain = Domain(name="GapPartial")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class OrderPlaced(Event, part_of=Order):
            __version__ = 3
            name = String()

        domain.register(OrderPlaced)

        class UpcastV2ToV3(
            Upcaster,
            event_type=OrderPlaced,
            from_version=2,
            to_version=3,
        ):
            def upcast(self, data):
                return data

        domain.register(UpcastV2ToV3)

        gaps = self._gaps(domain)
        assert len(gaps) == 1
        # The 2-to-3 upcaster covers v2 and leaves v1 uncovered.
        assert "OrderPlaced" in gaps[0]["element"]
        assert "v1" in gaps[0]["message"]

    def test_full_coverage_is_not_a_gap(self):
        domain = Domain(name="NoGap")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class OrderPlaced(Event, part_of=Order):
            __version__ = 3
            name = String()

        domain.register(OrderPlaced)

        class UpcastV1ToV2(
            Upcaster,
            event_type=OrderPlaced,
            from_version=1,
            to_version=2,
        ):
            def upcast(self, data):
                return data

        domain.register(UpcastV1ToV2)

        class UpcastV2ToV3(
            Upcaster,
            event_type=OrderPlaced,
            from_version=2,
            to_version=3,
        ):
            def upcast(self, data):
                return data

        domain.register(UpcastV2ToV3)

        assert self._gaps(domain) == []

    def test_v1_event_is_not_a_gap(self):
        domain = Domain(name="V1Only")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class OrderPlaced(Event, part_of=Order):  # The default version is 1.
            name = String()

        domain.register(OrderPlaced)

        assert self._gaps(domain) == []

    def test_abstract_event_is_not_a_gap(self):
        """An abstract event is a base class with no stored payloads, so the check skips it at any version."""
        domain = Domain(name="AbsGap")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class BaseOrderEvent(Event, part_of=Order, abstract=True):
            __version__ = 2
            name = String()

        assert self._gaps(domain) == []

    def test_string_event_type_upcaster_is_credited(self):
        domain = Domain(name="StrCovered")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class OrderPlaced(Event, part_of=Order):
            __version__ = 2
            name = String()

        domain.register(OrderPlaced)

        class UpcastV1ToV2(
            Upcaster,
            event_type="OrderPlaced",
            from_version=1,
            to_version=2,
        ):
            def upcast(self, data):
                return data

        domain.register(UpcastV1ToV2)

        assert self._gaps(domain) == []

    def test_rule_reads_the_upcaster_edges_from_the_ir(self, monkeypatch):
        # The rule reads its edges from ``ir["upcasters"]``. An edge missing there
        # is a gap even while the registry still holds its upcaster.
        domain = Domain(name="IrEdges")

        class Order(Aggregate, event_sourced=True):
            name = String()

        domain.register(Order)

        class OrderPlaced(Event, part_of=Order):
            __version__ = 3
            name = String()

        domain.register(OrderPlaced)

        class UpcastV1ToV2(
            Upcaster,
            event_type=OrderPlaced,
            from_version=1,
            to_version=2,
        ):
            def upcast(self, data):
                return data

        domain.register(UpcastV1ToV2)

        class UpcastV2ToV3(
            Upcaster,
            event_type=OrderPlaced,
            from_version=2,
            to_version=3,
        ):
            def upcast(self, data):
                return data

        domain.register(UpcastV2ToV3)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        assert ir["upcasters"]["OrderPlaced"] == [
            {"from_version": 1, "to_version": 2},
            {"from_version": 2, "to_version": 3},
        ]
        assert all(d["code"] != "UPCASTER_GAP" for d in ir["diagnostics"])

        # The IR section loses the 2 -> 3 edge, and the registry keeps it.
        original = IRBuilder._build_upcasters

        def without_last_edge(builder):
            section = original(builder)
            section["OrderPlaced"] = section["OrderPlaced"][:1]
            return section

        monkeypatch.setattr(IRBuilder, "_build_upcasters", without_last_edge)
        ir = IRBuilder(domain).build()

        gaps = [d for d in ir["diagnostics"] if d["code"] == "UPCASTER_GAP"]
        assert len(gaps) == 1
        assert "v1, v2" in gaps[0]["message"]
