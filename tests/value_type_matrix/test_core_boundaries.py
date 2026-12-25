"""Audit probe: each non-JSON scalar type across the boundaries outside storage."""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from protean import Aggregate, Command, Event, ValueObject
from protean.core.aggregate import apply
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.ir.generators.avro import generate_avro_schemas
from protean.ir.generators.protobuf import generate_proto_schemas
from protean.ir.generators.schema import generate_schemas
from protean.utils.eventing import Message

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class Case:
    type_: Any
    values: tuple[Any, ...]
    # Two values that compare equal and differ in form.
    equal_pair: tuple[Any, Any] | None = None


CASES = {
    "decimal": Case(
        Decimal,
        (Decimal("-1.5"), Decimal("10.12345678901234567890123")),
        (Decimal("10.5"), Decimal("10.50")),
    ),
    "datetime": Case(
        datetime,
        (datetime(1999, 12, 31, 23, tzinfo=IST), datetime(2026, 1, 2, 3, 4, 5, 6, UTC)),
        (datetime(2026, 1, 1, 5, 30, tzinfo=IST), datetime(2026, 1, 1, tzinfo=UTC)),
    ),
    "date": Case(date, (date(1999, 12, 31), date(2026, 1, 2))),
    "time": Case(time, (time(1, 0), time(9, 0, 0, 500))),
    "timedelta": Case(
        timedelta,
        (timedelta(days=-1, seconds=3600, microseconds=7), timedelta(hours=2)),
    ),
    "bytes": Case(bytes, (b"\x00\xff", b"abc")),
    "uuid": Case(
        uuid.UUID,
        (
            uuid.UUID("00000000-0000-4000-8000-000000000001"),
            uuid.UUID("f0000000-0000-4000-8000-000000000003"),
        ),
    ),
}


def build(t: Any) -> dict[str, type]:
    class Box(ValueObject):
        v: t | None = None

    class Recorded(Event, part_of="Holder"):
        holder_id: uuid.UUID | None = None
        one: t | None = None
        many: list[t] = field(default_factory=list)
        by_key: dict[str, t] | None = None
        box = ValueObjectField(Box)

    class Record(Command, part_of="Holder"):
        holder_id: uuid.UUID | None = None
        one: t | None = None
        many: list[t] = field(default_factory=list)
        by_key: dict[str, t] | None = None
        box = ValueObjectField(Box)

    class Holder(Aggregate, event_sourced=True):
        one: t | None = None
        many: list[t] = field(default_factory=list)
        by_key: dict[str, t] | None = None
        box = ValueObjectField(Box)

        def record(self, **kwargs):
            self.raise_(Recorded(holder_id=self.id, **kwargs))

        @apply
        def on_recorded(self, event: Recorded) -> None:
            self.one = event.one
            self.many = list(event.many)
            self.by_key = event.by_key
            self.box = event.box

    return {"Box": Box, "Holder": Holder, "Recorded": Recorded, "Record": Record}


def payload(case: Case, box: type) -> dict[str, Any]:
    v0, v1 = case.values
    return {
        "one": v0,
        "many": [v0, v1],
        "by_key": {"a": v0, "b": v1},
        "box": box(v=v1),
    }


def check_same(obj: Any, case: Case, box: type) -> None:
    v0, v1 = case.values
    problems = []
    if not (obj.one == v0 and type(obj.one) is type(v0)):
        problems.append(f"one: {obj.one!r}")
    if obj.many != [v0, v1] or any(type(x) is not type(v0) for x in obj.many):
        problems.append(f"many: {obj.many!r}")
    if obj.by_key != {"a": v0, "b": v1} or any(
        type(x) is not type(v0) for x in (obj.by_key or {}).values()
    ):
        problems.append(f"by_key: {obj.by_key!r}")
    if obj.box is None or not (obj.box.v == v1 and type(obj.box.v) is type(v1)):
        problems.append(f"box: {obj.box!r}")
    assert not problems, "; ".join(problems)


@pytest.fixture(params=list(CASES))
def setup(request, test_domain):
    case = CASES[request.param]
    classes = build(case.type_)
    for cls in classes.values():
        test_domain.register(cls)
    test_domain.init(traverse=False)
    return case, classes


class TestDictForm:
    def test_aggregate_to_dict_rebuilds(self, setup):
        case, c = setup
        h = c["Holder"](**payload(case, c["Box"]))
        rebuilt = c["Holder"](**h.to_dict())
        check_same(rebuilt, case, c["Box"])

    def test_aggregate_to_dict_is_json(self, setup):
        case, c = setup
        h = c["Holder"](**payload(case, c["Box"]))
        rebuilt = c["Holder"](**json.loads(json.dumps(h.to_dict())))
        check_same(rebuilt, case, c["Box"])

    def test_value_object_to_dict_is_json(self, setup):
        case, c = setup
        box = c["Box"](v=case.values[1])
        rebuilt = c["Box"](**json.loads(json.dumps(box.to_dict())))
        assert rebuilt == box and type(rebuilt.v) is type(box.v), repr(rebuilt.v)


class TestMessages:
    def test_event_through_json_message(self, setup, test_domain):
        case, c = setup
        h = c["Holder"]()
        h.record(**payload(case, c["Box"]))
        message = Message.from_domain_object(h._events[-1])
        raw = json.loads(json.dumps(message.to_dict()))
        event = Message.deserialize(raw).to_domain_object()
        check_same(event, case, c["Box"])

    def test_command_through_json_message(self, setup, test_domain):
        case, c = setup
        cmd = c["Record"](holder_id=uuid.uuid4(), **payload(case, c["Box"]))
        cmd = test_domain._enrich_command(cmd, True)
        message = Message.from_domain_object(cmd)
        raw = json.loads(json.dumps(message.to_dict()))
        loaded = Message.deserialize(raw).to_domain_object()
        check_same(loaded, case, c["Box"])

    def test_event_sourced_aggregate_reloads(self, setup, test_domain):
        case, c = setup
        h = c["Holder"]()
        h.record(**payload(case, c["Box"]))
        repo = test_domain.repository_for(c["Holder"])
        repo.add(h)
        check_same(repo.get(h.id), case, c["Box"])


class TestEquality:
    def test_value_objects_with_equal_values_are_equal(self, setup):
        case, c = setup
        if case.equal_pair is None:
            pytest.skip("no equal pair")
        a, b = case.equal_pair
        x, y = c["Box"](v=a), c["Box"](v=b)
        assert x == y
        assert hash(x) == hash(y)


class TestChoices:
    def test_choice_accepts_value_and_its_text(self, test_domain, setup):
        case, _ = setup
        t = case.type_
        v0, v1 = case.values

        class Pick(Aggregate):
            v: t | None = field(choices=[v0, v1], default=None)

        test_domain.register(Pick)
        test_domain.init(traverse=False)
        assert Pick(v=v0).v == v0
        text = v0.isoformat() if hasattr(v0, "isoformat") else str(v0)
        if t is not bytes:
            loaded = Pick(v=text).v
            assert loaded == v0 and type(loaded) is type(v0), repr(loaded)


class TestSchemas:
    @pytest.mark.usefixtures("setup")
    def test_ir_and_generators(self, test_domain):
        ir = test_domain.to_ir()
        generate_avro_schemas(ir)
        generate_proto_schemas(ir)
        generate_schemas(ir)

    def test_default_value_in_generators(self, test_domain):
        for key, case in CASES.items():
            t = case.type_
            default = case.values[1]

            class Defaulted(Event, part_of="Owner"):
                v: t = field(default=default)

            class Owner(Aggregate):
                name: str | None = None

            from protean.domain import Domain

            d = Domain(name=f"D{key}")
            d.register(Owner)
            d.register(Defaulted)
            d.init(traverse=False)
            ir = d.to_ir()
            try:
                generate_avro_schemas(ir)
                generate_proto_schemas(ir)
                generate_schemas(ir)
            except Exception as e:
                pytest.fail(f"{key}: {type(e).__name__}: {e}")
