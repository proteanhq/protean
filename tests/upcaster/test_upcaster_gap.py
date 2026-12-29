"""``protean check`` reports ``UPCASTER_GAP`` when an event's ``__version__`` is ahead of its upcasters.

Without the check, the gap shows only at read time, as a ``DeserializationError``
when an old stored payload loads.
"""

import pytest

from protean import Aggregate, Event, Upcaster
from protean.domain import Domain
from protean.exceptions import DeserializationError
from protean.ir.builder import IRBuilder
from protean.utils.eventing import Message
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


class Order(Aggregate, event_sourced=True):
    name: str | None = None


class OrderPlaced(Event, part_of=Order):
    __version__ = 3
    name: str | None = None


class OrderPlacedAtVersion2(Event, part_of=Order):
    __version__ = 2
    name: str | None = None


class OrderPlacedAtVersion1(Event, part_of=Order):  # The default version is 1.
    name: str | None = None


class BaseOrderEvent(Event, part_of=Order, abstract=True):
    __version__ = 2
    name: str | None = None


class UpcastV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data):
        return data


class UpcastV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    def upcast(self, data):
        return data


class UpcastV1ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=3,
):
    def upcast(self, data):
        return data


class UpcastV1ToV2ByEventName(
    Upcaster,
    event_type="OrderPlacedAtVersion2",
    from_version=1,
    to_version=2,
):
    def upcast(self, data):
        return data


@pytest.mark.no_test_domain
class TestUpcasterGapDiagnostic:
    def _gaps(self, domain):
        result = domain.check(traverse=False)
        return [d for d in result["diagnostics"] if d["code"] == "UPCASTER_GAP"]

    def test_zero_upcasters_at_v2_is_a_gap(self):
        domain = Domain(name="GapZero")
        try:
            domain.register(Order)
            domain.register(OrderPlacedAtVersion2)

            gaps = self._gaps(domain)
            assert len(gaps) == 1
            assert gaps[0]["level"] == "warning"
            assert (
                gaps[0]["element"]
                == "tests.upcaster.test_upcaster_gap.OrderPlacedAtVersion2"
            )
            assert "v1" in gaps[0]["message"]
        finally:
            domain.close()

    def test_partial_coverage_is_a_gap(self):
        domain = Domain(name="GapPartial")
        try:
            domain.register(Order)
            domain.register(OrderPlaced)
            domain.register(UpcastV2ToV3)

            gaps = self._gaps(domain)
            assert len(gaps) == 1
            # The 2-to-3 upcaster covers v2 and leaves v1 uncovered.
            assert "OrderPlaced" in gaps[0]["element"]
            assert "v1" in gaps[0]["message"]
        finally:
            domain.close()

    def test_full_coverage_is_not_a_gap(self):
        domain = Domain(name="NoGap")
        try:
            domain.register(Order)
            domain.register(OrderPlaced)
            domain.register(UpcastV1ToV2)
            domain.register(UpcastV2ToV3)

            assert self._gaps(domain) == []
        finally:
            domain.close()

    def test_v1_event_is_not_a_gap(self):
        domain = Domain(name="V1Only")
        try:
            domain.register(Order)
            domain.register(OrderPlacedAtVersion1)

            assert self._gaps(domain) == []
        finally:
            domain.close()

    def test_abstract_event_is_not_a_gap(self):
        """An abstract event is a base class with no stored payloads, so the check skips it at any version."""
        domain = Domain(name="AbsGap")
        try:
            domain.register(Order)
            domain.register(BaseOrderEvent, abstract=True)

            assert self._gaps(domain) == []
        finally:
            domain.close()

    def test_string_event_type_upcaster_is_credited(self):
        domain = Domain(name="StrCovered")
        try:
            domain.register(Order)
            domain.register(OrderPlacedAtVersion2)
            domain.register(UpcastV1ToV2ByEventName)

            assert self._gaps(domain) == []
        finally:
            domain.close()

    def test_rule_reads_the_upcaster_edges_from_the_ir(self, monkeypatch):
        # The rule reads its edges from ``ir["upcasters"]``. An edge missing there
        # is a gap even while the registry still holds its upcaster.
        domain = Domain(name="IrEdges")
        try:
            domain.register(Order)
            domain.register(OrderPlaced)
            domain.register(UpcastV1ToV2)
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
        finally:
            domain.close()


def _stored_order_placed(domain, version):
    """Return an ``OrderPlaced`` message in the shape an older deployment stored."""
    type_string = f"{domain.camel_case_name}.OrderPlaced.v{version}"
    return Message.deserialize(
        {
            "data": {"name": "Book"},
            "metadata": {
                "headers": {
                    "id": "msg-1",
                    "type": type_string,
                    "time": "2025-01-01T00:00:00+00:00",
                    "stream": "order-1",
                },
                "envelope": {"specversion": "1.0"},
                "domain": {
                    "fqn": f"{OrderPlaced.__module__}.OrderPlaced",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "stream_category": "order",
                    "version": version,
                    "sequence_id": "0",
                    "asynchronous": True,
                },
            },
        },
        validate=False,
    )


@pytest.mark.no_test_domain
class TestInitAcceptsAVersionGap:
    """A version gap is valid when no payload is stored at the uncovered version.

    ``domain.init()`` has no way to know what is stored, so it starts, and only
    ``protean check`` reports the gap (#2948).
    """

    @pytest.mark.parametrize(
        "upcasters, readable, uncovered",
        [
            pytest.param([UpcastV1ToV3], [1, 3], [2], id="v2-never-deployed"),
            pytest.param([UpcastV2ToV3], [2, 3], [1], id="v1-events-rewritten"),
            pytest.param([], [3], [1, 2], id="only-current-version-stored"),
        ],
    )
    def test_domain_starts_and_only_the_uncovered_versions_fail_to_read(
        self, upcasters, readable, uncovered
    ):
        domain = Domain(name="GapAtInit")
        try:
            for element in (Order, OrderPlaced, *upcasters):
                domain.register(element)

            domain.init(traverse=False)

            with domain.domain_context():
                for version in readable:
                    event = _stored_order_placed(domain, version).to_domain_object()
                    assert isinstance(event, OrderPlaced)
                    assert event.name == "Book"
                for version in uncovered:
                    with pytest.raises(DeserializationError, match="is not registered"):
                        _stored_order_placed(domain, version).to_domain_object()

            gaps = [
                d
                for d in IRBuilder(domain).build()["diagnostics"]
                if d["code"] == "UPCASTER_GAP"
            ]
            assert len(gaps) == 1
            assert gaps[0]["level"] == "warning"
            assert gaps[0]["element"].endswith(".OrderPlaced")
            versions = ", ".join(f"v{v}" for v in uncovered)
            assert f"stored payloads at {versions}, if any exist" in gaps[0]["message"]
        finally:
            domain.close()
