"""The schemas of a fact event list the fields of each child entity.

Protean builds a value object class from the child entity, and no domain element
registers it. The field entry that holds the class carries its fields in the IR.
"""

from __future__ import annotations

import copy
import io
import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, ValidationError, validate

from protean import Aggregate, Command, Domain, Entity, Event, ValueObject
from protean.core.value_object import _value_object_from_entity
from protean.fields import computed, field
from protean.ir import load_schema
from protean.ir.diff import classify_changes, diff_ir
from protean.ir.generators.avro import (
    generate_avro_schema,
    generate_avro_schemas,
    has_emittable_default,
)
from protean.ir.generators.protobuf import generate_proto_schema
from protean.ir.generators.schema import generate_element_schema, generate_schemas
from protean.ir.generators.schema_writer import (
    SUPPORTED_FORMATS,
    write_all_schemas,
    write_schemas,
)
from tests.ir.support.type_namespace import field_namespace

pytestmark = pytest.mark.no_test_domain

ITEM_VO = "abc.ItemValueObject"


# A registered class belongs to one domain at a time, so each test builds its own.
def _entity(
    name: str, /, module: str = __name__, part_of: str = "Order", **attrs: Any
) -> type:
    return type(
        name,
        (Entity,),
        {"__module__": module, **field_namespace(attrs)},
        part_of=part_of,
    )


def _copy_field(entity_cls: type) -> tuple[Any, Any]:
    """Return the annotation and default of a field that holds a copy of the entity."""
    return _value_object_from_entity(entity_cls) | None, None


def _copy_list(entity_cls: type) -> tuple[Any, Any]:
    """Return the annotation and default of a field that holds a list of copies."""
    copy = _value_object_from_entity(entity_cls)
    return list[copy], field(default_factory=list)  # type: ignore[valid-type]


def _copy_dict(entity_cls: type) -> tuple[Any, Any]:
    """Return the annotation and default of a field that maps names to copies."""
    copy = _value_object_from_entity(entity_cls)
    return dict[str, copy], field(default_factory=dict)  # type: ignore[valid-type]


def _item() -> type:
    return _entity("Item", quantity=(int | None, None))


def _cart_item() -> type:
    return _entity(
        "Item",
        module="shop.carts",
        part_of="Cart",
        sku=(str | None, field(max_length=20, default=None)),
    )


def _money() -> type:
    return type(
        "Money",
        (ValueObject,),
        {
            "__module__": __name__,
            **field_namespace(
                {
                    "amount": (int | None, None),
                    "currency": (str | None, field(max_length=3, default=None)),
                }
            ),
        },
    )


def _aggregate(name: str, /, *, fact_events: bool = False, **attrs: Any) -> type:
    return type(
        name,
        (Aggregate,),
        {"__module__": __name__, **field_namespace(attrs)},
        fact_events=fact_events,
    )


def _domain(children: dict[str, Any], *elements: type) -> Domain:
    """Return a domain of ``elements`` and an ``Order`` with ``children`` and fact events."""
    domain = Domain(name="Shop")
    domain.register(_aggregate("Order", fact_events=True, **children))
    for element in elements:
        domain.register(element)
    domain.init(traverse=False)
    return domain


@pytest.fixture
def shop() -> Domain:
    item = _item()
    return _domain({"items": (list[item], field(default_factory=list))}, item)


def _message(ir: dict[str, Any], name: str) -> dict[str, Any]:
    """Return the IR entry of the command or event called ``name``."""
    found = [
        element
        for cluster in ir["clusters"].values()
        for section in ("commands", "events")
        for element in cluster[section].values()
        if element["name"] == name
    ]
    assert len(found) == 1
    return found[0]


def _registered(domain: Domain, element_type: str, name: str) -> type:
    records = domain.registry._elements[element_type].values()
    return next(record.cls for record in records if record.cls.__name__ == name)


def _avro_records(node: Any) -> dict[str, set[str]]:
    """Return the field names of each record defined under ``node``, by record name."""
    records: dict[str, set[str]] = {}
    children: list[Any] = []
    if isinstance(node, list):
        children = node
    elif isinstance(node, dict):
        if node.get("type") == "record":
            assert node["name"] not in records, "defined twice"
            records[node["name"]] = {field["name"] for field in node["fields"]}
        children = list(node.values())
    for child in children:
        nested = _avro_records(child)
        assert not nested.keys() & records.keys(), "defined twice"
        records.update(nested)
    return records


def _proto_messages(text: str) -> dict[str, set[str]]:
    """Return the field names of each message in ``text``, by message name."""
    messages: dict[str, set[str]] = {}
    open_messages: list[str] = []
    for line in text.splitlines():
        if opened := re.match(r"\s*message (\w+) \{", line):
            assert opened[1] not in messages, "defined twice"
            open_messages.append(opened[1])
            messages[opened[1]] = set()
        elif line.strip() == "}":
            open_messages.pop()
        elif open_messages and (named := re.search(r" (\w+) = \d+;", line)):
            messages[open_messages[-1]].add(named[1])
    return messages


def _json_definitions(schema: dict[str, Any]) -> dict[str, set[str]]:
    return {
        key.rsplit(".", 1)[-1]: set(definition.get("properties", {}))
        for key, definition in schema.get("$defs", {}).items()
    }


def _definitions(text: str, fmt: str) -> dict[str, set[str]]:
    """Return the field names of each nested definition in a written schema."""
    if fmt == "json":
        return _json_definitions(json.loads(text))
    if fmt == "avro":
        schema = json.loads(text)
        found = _avro_records(schema)
        main = schema["name"]
    else:
        found = _proto_messages(text)
        main = next(iter(found))
    return {name: fields for name, fields in found.items() if name != main}


def _written(ir: dict[str, Any], out: Path, fmt: str, name: str) -> str:
    """Write the schemas of ``ir`` and return the text of the file of ``name``."""
    paths = [
        path for path in write_schemas(ir, out, fmt) if path.name.startswith(f"{name}.")
    ]
    assert len(paths) == 1
    return paths[0].read_text()


def _assert_lists(
    ir: dict[str, Any], name: str, expected: dict[str, set[str]], out: Path
) -> None:
    """Assert the nested definitions of ``name``, written in each format and in memory."""
    for fmt in SUPPORTED_FORMATS:
        assert _definitions(_written(ir, out, fmt, name), fmt) == expected, fmt
    fqn = _message(ir, name)["fqn"]
    assert _json_definitions(generate_schemas(ir)[fqn]) == expected
    records = _avro_records(generate_avro_schemas(ir)[fqn])
    records.pop(name)
    assert records == expected


class TestFieldEntry:
    def test_a_fact_event_carries_the_childs_fields(self, shop):
        entry = _message(shop.to_ir(), "OrderFactEvent")["fields"]["items"]
        assert entry["target"] == ITEM_VO
        assert set(entry["fields"]) == {"id", "quantity"}
        assert entry["fields"]["quantity"]["type"] == "Integer"

    def test_a_registered_value_object_carries_none(self):
        money = _money()
        ir = _domain({"total": (money | None, None)}, money).to_ir()
        entry = _message(ir, "OrderFactEvent")["fields"]["total"]
        assert entry["target"].endswith(".Money")
        assert "fields" not in entry

    def test_a_registered_copy_of_an_entity_carries_none(self):
        copied = _value_object_from_entity(_item())

        class AddItem(Command, part_of="Order"):
            item: copied | None = None

        ir = _domain({"name": (str | None, None)}, copied, AddItem).to_ir()
        entry = _message(ir, "AddItem")["fields"]["item"]
        assert entry["target"] == ITEM_VO
        assert "fields" not in entry

    def test_a_subclass_of_a_copy_is_registered_and_carries_none(self):
        class ItemData(_value_object_from_entity(_item())):
            note: str | None = None

        class AddItem(Command, part_of="Order"):
            item: ItemData | None = None

        domain = _domain({"name": (str | None, None)}, AddItem)
        assert _registered(domain, "VALUE_OBJECT", "ItemData") is ItemData
        assert "fields" not in _message(domain.to_ir(), "AddItem")["fields"]["item"]

    def test_a_published_contract_carries_the_fields_and_diffs_clean(self):
        class OrderPlaced(Event, part_of="Order", published=True):
            items: list[_value_object_from_entity(_item())]

        domain = Domain(name="Shop")
        domain.register(_aggregate("Order"))
        domain.register(OrderPlaced)
        domain.init(traverse=False)
        ir = domain.to_ir()
        contract = ir["contracts"]["events"][0]
        assert set(contract["fields"]["items"]["fields"]) == {"id", "quantity"}

        older = copy.deepcopy(ir)
        del older["contracts"]["events"][0]["fields"]["items"]["fields"]
        del _message(older, "OrderPlaced")["fields"]["items"]["fields"]
        diff = diff_ir(older, ir)
        assert not diff["summary"]["has_breaking_changes"]
        assert classify_changes(diff, older, ir).breaking_changes == []

    def test_the_new_key_is_no_breaking_change_on_a_fact_event(self, shop):
        ir = shop.to_ir()
        older = copy.deepcopy(ir)
        del _message(older, "OrderFactEvent")["fields"]["items"]["fields"]
        diff = diff_ir(older, ir)
        assert diff["summary"]["has_changes"]
        assert classify_changes(diff, older, ir).breaking_changes == []

    def test_the_diagnostics_stay_as_they_were(self, shop):
        """The key adds no finding to ``protean check`` (#2999)."""
        order = f"{__name__}.Order"
        found = [
            (entry["code"], entry["level"], entry["element"])
            for entry in shop.to_ir()["diagnostics"]
        ]
        assert found == [
            ("AGGREGATE_NO_INVARIANTS", "info", order),
            ("AGGREGATE_WITHOUT_COMMAND_HANDLER", "warning", order),
        ]


class TestIRSchema:
    def test_the_ir_validates(self, shop):
        validate(shop.to_ir(), load_schema())

    def test_fields_of_another_shape_fail(self, shop):
        ir = shop.to_ir()
        _message(ir, "OrderFactEvent")["fields"]["items"]["fields"] = "x"
        with pytest.raises(ValidationError):
            validate(ir, load_schema())

    @pytest.mark.parametrize(
        "definition, kind",
        [
            ("field_value_object", "value_object"),
            ("field_value_object_list", "value_object_list"),
            ("field_value_object_set", "value_object_set"),
            ("field_value_object_dict", "value_object_dict"),
        ],
    )
    def test_each_value_object_kind_declares_fields(self, definition, kind):
        schema = load_schema()
        validator = Draft202012Validator(
            {"$ref": f"#/$defs/{definition}", "$defs": schema["$defs"]}
        )
        entry = {"kind": kind, "target": ITEM_VO}
        quantity = {"kind": "standard", "type": "Integer"}
        assert validator.is_valid({**entry, "fields": {"quantity": quantity}})
        assert not validator.is_valid({**entry, "fields": "x"})


class TestGeneratedSchemas:
    def test_a_has_many_child(self, shop, tmp_path):
        ir = shop.to_ir()
        _assert_lists(
            ir, "OrderFactEvent", {"ItemValueObject": {"id", "quantity"}}, tmp_path
        )

    def test_the_generated_names_are_the_fqn_of_the_copy(self, shop, tmp_path):
        ir = shop.to_ir()
        fqn = _message(ir, "OrderFactEvent")["fqn"]
        written = json.loads(_written(ir, tmp_path, "json", "OrderFactEvent"))
        for schema in (written, generate_schemas(ir)[fqn]):
            assert list(schema["$defs"]) == [ITEM_VO]
        written = json.loads(_written(ir, tmp_path, "avro", "OrderFactEvent"))
        for schema in (written, generate_avro_schemas(ir)[fqn]):
            items = next(f for f in schema["fields"] if f["name"] == "items")
            assert items["type"]["type"] == "array"
            assert items["type"]["items"]["namespace"] == "abc"
            assert items["type"]["items"]["name"] == "ItemValueObject"

    def test_a_has_one_child(self, tmp_path):
        item = _item()
        ir = _domain({"item": (item | None, None)}, item).to_ir()
        _assert_lists(
            ir, "OrderFactEvent", {"ItemValueObject": {"id", "quantity"}}, tmp_path
        )

    def test_a_child_with_its_own_child(self, tmp_path):
        discount = _entity("Discount", part_of="Line", percent=(int | None, None))
        line = _entity(
            "Line",
            quantity=(int | None, None),
            discounts=(list[discount], field(default_factory=list)),
        )
        domain = Domain(name="Shop")
        domain.register(
            _aggregate(
                "Order",
                fact_events=True,
                lines=(list[line], field(default_factory=list)),
            )
        )
        domain.register(line)
        domain.register(discount)
        domain.init(traverse=False)
        expected = {
            "LineValueObject": {"id", "quantity", "discounts"},
            "DiscountValueObject": {"id", "percent"},
        }
        _assert_lists(domain.to_ir(), "OrderFactEvent", expected, tmp_path)

    @pytest.mark.parametrize(
        "make_field",
        [
            lambda: _copy_field(_item()),
            lambda: _copy_list(_item()),
            lambda: _copy_dict(_item()),
        ],
        ids=["single", "list", "dict"],
    )
    def test_a_command_field(self, make_field, tmp_path):
        add_item = type(
            "AddItem",
            (Command,),
            {"__module__": __name__, **field_namespace({"item": make_field()})},
            part_of="Order",
        )
        ir = _domain({"name": (str | None, None)}, add_item).to_ir()
        _assert_lists(ir, "AddItem", {"ItemValueObject": {"id", "quantity"}}, tmp_path)

    def test_a_command_field_that_holds_a_set(self, tmp_path):
        held = set[_value_object_from_entity(_item())]
        add_item = type(
            "AddItem",
            (Command,),
            {"__module__": __name__, "__annotations__": {"item": held}},
            part_of="Order",
        )
        ir = _domain({"name": (str | None, None)}, add_item).to_ir()
        assert _message(ir, "AddItem")["fields"]["item"]["kind"] == "value_object_set"
        _assert_lists(ir, "AddItem", {"ItemValueObject": {"id", "quantity"}}, tmp_path)

    def test_a_shared_type_over_a_copy(self, tmp_path):
        type ItemData = _value_object_from_entity(_item())

        add_item = type(
            "AddItem",
            (Command,),
            {"__module__": __name__, "__annotations__": {"item": ItemData}},
            part_of="Order",
        )
        ir = _domain({"name": (str | None, None)}, add_item).to_ir()
        validate(ir, load_schema())
        entry = _message(ir, "AddItem")["fields"]["item"]
        assert "fields" not in entry
        shared = ir["shared_types"][entry["shared_type"]]
        assert set(shared["fields"]) == {"id", "quantity"}
        _assert_lists(ir, "AddItem", {"ItemValueObject": {"id", "quantity"}}, tmp_path)

    @pytest.mark.parametrize("reverse", [False, True])
    def test_two_aggregates_with_a_child_of_one_name(self, reverse, tmp_path):
        domain = Domain(name="Shop")
        pairs = [("Order", _item()), ("Cart", _cart_item())]
        for name, child in reversed(pairs) if reverse else pairs:
            domain.register(
                _aggregate(
                    name,
                    fact_events=True,
                    items=(list[child], field(default_factory=list)),
                )
            )
            domain.register(child)
        domain.init(traverse=False)
        ir = domain.to_ir()
        orders = {"ItemValueObject": {"id", "quantity"}}
        carts = {"ItemValueObject": {"id", "sku"}}
        _assert_lists(ir, "OrderFactEvent", orders, tmp_path)
        _assert_lists(ir, "CartFactEvent", carts, tmp_path)

    def test_a_child_that_holds_a_registered_value_object(self, tmp_path):
        money = _money()
        line = _entity("Line", price=(money | None, None))
        ir = _domain(
            {"lines": (list[line], field(default_factory=list))}, money, line
        ).to_ir()
        texts = {
            fmt: _written(ir, tmp_path, fmt, "OrderFactEvent")
            for fmt in SUPPORTED_FORMATS
        }
        for fmt, text in texts.items():
            assert _definitions(text, fmt) == {"LineValueObject": {"id", "price"}}
        assert "Money.v1.json" in texts["json"]
        assert f"{__name__}.Money" in texts["avro"]
        assert "Money.v1.proto" in texts["protobuf"]

        fqn = _message(ir, "OrderFactEvent")["fqn"]
        assert _json_definitions(generate_schemas(ir)[fqn]) == {
            "LineValueObject": {"id", "price"},
            "Money": {"amount", "currency"},
        }

    def test_the_payload_round_trips_through_avro(self, shop):
        fastavro = pytest.importorskip("fastavro")
        ir = shop.to_ir()
        fqn = _message(ir, "OrderFactEvent")["fqn"]
        with shop.domain_context():
            item = _registered(shop, "ENTITY", "Item")(quantity=3)
            order = _registered(shop, "AGGREGATE", "Order")(items=[item])
            item_id = order.items[0].id
            shop.repository_for(type(order)).add(order)
            messages = shop.event_store.read(f"shop::order-fact-{order.id}")
            assert len(messages) == 1
            payload = messages[0].to_domain_object().to_dict()
        del payload["_metadata"]

        schema = fastavro.parse_schema(generate_avro_schemas(ir)[fqn])
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, schema, payload)
        buffer.seek(0)
        read = fastavro.schemaless_reader(buffer, schema)
        assert read["items"] == [{"id": item_id, "quantity": 3}]


def _integer(**extra: Any) -> dict[str, Any]:
    return {"kind": "standard", "type": "Integer", "nullable": True, **extra}


def _carried(target: str, **fields: Any) -> dict[str, Any]:
    return {
        "kind": "value_object",
        "target": target,
        "nullable": True,
        "fields": fields,
    }


def _held(target: str) -> dict[str, Any]:
    return {"kind": "value_object", "target": target, "nullable": True}


def _element(kind: str, fqn: str, **fields: Any) -> dict[str, Any]:
    name = fqn.rsplit(".", 1)[-1]
    return {"element_type": kind, "name": name, "fqn": fqn, "fields": fields}


def _generate_proto(element: dict[str, Any], **kwargs: Any) -> str:
    lookup = kwargs.pop("lookup", None) or (lambda target: None)
    return generate_proto_schema(element, import_path=lookup, **kwargs)


def _generate_json(element: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    return generate_element_schema(
        element, ref_path=kwargs.pop("lookup", None), **kwargs
    )


def _generate_avro(element: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    return generate_avro_schema(
        element, import_path=kwargs.pop("lookup", None), **kwargs
    )


GENERATORS = [_generate_json, _generate_avro, _generate_proto]


class Fee(ValueObject):
    amount: int = 0

    @computed
    def doubled(self) -> int:
        return self.amount * 2


class Section(ValueObject):
    title: str
    parts: list[Section] = field(default_factory=list)

    @computed
    def size(self) -> int:
        return 1 + sum(part.size for part in self.parts)


class Folder(ValueObject):
    label: str
    files: list[File] = field(default_factory=list)

    @computed
    def count(self) -> int:
        return len(self.files)


class File(ValueObject):
    path: str
    folder: Folder | None = None


class TestValueObjectWithAComputedMethod:
    def _ir(self, annotations: dict[str, Any], *elements: type) -> dict[str, Any]:
        domain = Domain(name="Shop")
        order = type(
            "Order",
            (Aggregate,),
            {
                "__module__": __name__,
                "__annotations__": annotations,
                **dict.fromkeys(annotations),
            },
            fact_events=True,
        )
        domain.register(order)
        for element in elements:
            domain.register(element)
        domain.init(traverse=False)
        return domain.to_ir()

    def test_the_fact_event_lists_the_computed_value(self, tmp_path):
        ir = self._ir({"fee": Fee | None}, Fee)
        entry = _message(ir, "OrderFactEvent")["fields"]["fee"]
        assert "computed" not in entry["fields"]["doubled"]
        _assert_lists(
            ir, "OrderFactEvent", {"FeeValueObject": {"amount", "doubled"}}, tmp_path
        )

    def test_a_value_object_that_holds_itself(self, tmp_path):
        ir = self._ir({"body": Section | None}, Section)
        validate(ir, load_schema())
        entry = _message(ir, "OrderFactEvent")["fields"]["body"]
        inner = entry["fields"]["parts"]
        assert inner["target"] == entry["target"]
        assert "fields" not in inner
        expected = {"SectionValueObject": {"title", "parts", "size"}}
        _assert_lists(ir, "OrderFactEvent", expected, tmp_path)

        older = copy.deepcopy(ir)
        assert classify_changes(diff_ir(older, ir), older, ir).breaking_changes == []

    def test_two_value_objects_that_hold_each_other(self, tmp_path):
        """Each field ends the cycle at another entry, and the two agree."""
        ir = self._ir({"file": File | None, "folder": Folder | None}, File, Folder)
        expected = {
            "FileValueObject": {"path", "folder"},
            "FolderValueObject": {"label", "files", "count"},
        }
        _assert_lists(ir, "OrderFactEvent", expected, tmp_path)


class TestNameClash:
    @pytest.mark.parametrize("generate", GENERATORS)
    @pytest.mark.parametrize("reverse", [False, True])
    def test_a_clash_between_grandchildren_raises(self, generate, reverse):
        first = _carried("abc.Line", tag=_carried("abc.Tag", label=_integer()))
        second = _carried("abc.Line", tag=_carried("abc.Tag", code=_integer()))
        held = [second, first] if reverse else [first, second]
        element = _element("EVENT", "shop.Placed", a=held[0], b=held[1])
        with pytest.raises(ValueError, match="uses the name abc.Tag for"):
            generate(element)

    @pytest.mark.parametrize("generate", GENERATORS)
    @pytest.mark.parametrize("order", [("held", "copied"), ("copied", "held")])
    def test_a_clash_with_the_child_of_a_registered_target_raises(
        self, generate, order
    ):
        """The copy makes the registered target's own child part of this schema."""
        registered = _element(
            "VALUE_OBJECT", ITEM_VO, tag=_carried("abc.Tag", label=_integer())
        )
        entries = {
            "held": _held(ITEM_VO),
            "copied": _carried(ITEM_VO, tag=_carried("abc.Tag", code=_integer())),
        }
        event = _element(
            "EVENT", "shop.Placed", **{name: entries[name] for name in order}
        )
        with pytest.raises(ValueError, match="uses the name abc.Tag for"):
            generate(event, all_elements={ITEM_VO: registered}, lookup=lambda _: "f")

    @pytest.mark.parametrize("fmt", SUPPORTED_FORMATS)
    def test_two_entities_of_one_name_in_a_command_raise(self, fmt, tmp_path):
        class MoveItem(Command, part_of="Order"):
            ordered: _value_object_from_entity(_item()) | None = None
            carted: _value_object_from_entity(_cart_item()) | None = None

        ir = _domain({"name": (str | None, None)}, MoveItem).to_ir()
        with pytest.raises(ValueError, match="distinct names") as raised:
            write_schemas(ir, tmp_path, fmt)
        assert ITEM_VO in str(raised.value)
        assert "MoveItem" in str(raised.value)

    @pytest.mark.parametrize("fmt", SUPPORTED_FORMATS)
    def test_two_copies_of_one_entity_need_a_name_of_their_own(self, fmt, tmp_path):
        item = _item()

        def ir(**options: Any) -> dict[str, Any]:
            lite = _value_object_from_entity(item, exclude={"quantity"}, **options)
            attrs = {
                **field_namespace(
                    {"full": _copy_field(item), "lite": (lite | None, None)}
                ),
            }
            command = type(
                "AddItem",
                (Command,),
                {"__module__": __name__, **attrs},
                part_of="Order",
            )
            return _domain({"name": (str | None, None)}, command).to_ir()

        with pytest.raises(ValueError, match="distinct names"):
            write_schemas(ir(), tmp_path, fmt)
        text = _written(ir(name="ItemLite"), tmp_path, fmt, "AddItem")
        assert _definitions(text, fmt) == {
            "ItemValueObject": {"id", "quantity"},
            "ItemLite": {"id"},
        }

    @pytest.mark.parametrize("fmt", [*SUPPORTED_FORMATS, None])
    def test_a_clash_leaves_the_files_of_the_last_run(self, fmt, tmp_path):
        class MoveItem(Command, part_of="Order"):
            ordered: _value_object_from_entity(_item()) | None = None
            carted: _value_object_from_entity(_cart_item()) | None = None

        ir = _domain({"name": (str | None, None)}, MoveItem).to_ir()
        kept = tmp_path / "schemas" / "old.json"
        kept.parent.mkdir()
        kept.write_text("{}")
        with pytest.raises(ValueError, match="distinct names"):
            if fmt is None:
                write_all_schemas(ir, tmp_path)
            else:
                write_schemas(ir, tmp_path, fmt)
        assert list((tmp_path / "schemas").rglob("*")) == [kept]

    @pytest.mark.parametrize("generate", GENERATORS)
    def test_a_target_with_the_name_of_the_element_raises(self, generate):
        event = _element("EVENT", ITEM_VO, item=_carried(ITEM_VO, quantity=_integer()))
        with pytest.raises(ValueError, match="different fields"):
            generate(event)

    def test_two_fields_of_one_entity_share_a_definition(self, tmp_path):
        item = _item()

        class SwapItem(Command, part_of="Order"):
            old: _value_object_from_entity(item) | None = None
            new: _value_object_from_entity(item) | None = None

        ir = _domain({"name": (str | None, None)}, SwapItem).to_ir()
        _assert_lists(ir, "SwapItem", {"ItemValueObject": {"id", "quantity"}}, tmp_path)

    def test_a_registered_copy_shares_the_definition_of_an_unregistered_one(
        self, tmp_path
    ):
        item = _item()
        registered = _value_object_from_entity(item)

        class SwapItem(Command, part_of="Order"):
            old: registered | None = None
            new: _value_object_from_entity(item) | None = None

        ir = _domain({"name": (str | None, None)}, registered, SwapItem).to_ir()
        fields = _message(ir, "SwapItem")["fields"]
        assert fields["old"]["target"] == fields["new"]["target"] == ITEM_VO
        assert "fields" not in fields["old"]
        _assert_lists(ir, "SwapItem", {"ItemValueObject": {"id", "quantity"}}, tmp_path)
        for fmt in SUPPORTED_FORMATS:
            text = _written(ir, tmp_path, fmt, "SwapItem")
            assert "ItemValueObject.v1" not in text, fmt

    @pytest.mark.parametrize("generate", GENERATORS)
    @pytest.mark.parametrize("fields_in_order", [("copy", "item"), ("item", "copy")])
    def test_a_registered_value_object_of_the_same_name_raises(
        self, generate, fields_in_order
    ):
        registered = _element("VALUE_OBJECT", ITEM_VO, sku=_integer())
        entries = {
            "copy": _carried(ITEM_VO, quantity=_integer()),
            "item": _held(ITEM_VO),
        }
        event = _element(
            "EVENT", "shop.Placed", **{name: entries[name] for name in fields_in_order}
        )
        with pytest.raises(ValueError, match="different fields"):
            generate(event, all_elements={ITEM_VO: registered}, lookup=lambda _: "f")

    def test_two_value_objects_of_one_name_in_two_files_do_not_raise(self, tmp_path):
        ir = {
            "ir_version": "0.5.0",
            "value_objects": {
                "shop.Box": _element(
                    "VALUE_OBJECT", "shop.Box", item=_carried(ITEM_VO, sku=_integer())
                ),
                "shop.Bag": _element(
                    "VALUE_OBJECT", "shop.Bag", item=_carried(ITEM_VO, size=_integer())
                ),
                "shop.Van": _element(
                    "VALUE_OBJECT",
                    "shop.Van",
                    box=_held("shop.Box"),
                    bag=_held("shop.Bag"),
                ),
            },
        }
        for fmt in SUPPORTED_FORMATS:
            assert _definitions(_written(ir, tmp_path, fmt, "Van"), fmt) == {}, fmt
        with pytest.raises(ValueError, match="different fields"):
            generate_schemas(ir)

    @pytest.mark.parametrize("generate", GENERATORS)
    def test_a_clash_inside_another_file_does_not_raise(self, generate):
        book = _element(
            "VALUE_OBJECT", "shop.Book", item=_carried(ITEM_VO, sku=_integer())
        )
        event = _element(
            "EVENT",
            "shop.Placed",
            book=_held("shop.Book"),
            item=_carried(ITEM_VO, quantity=_integer()),
        )
        text = json.dumps(
            generate(event, all_elements={"shop.Book": book}, lookup=lambda _: "f")
        )
        assert "quantity" in text
        assert "sku" not in text
        with pytest.raises(ValueError, match="different fields"):
            generate(event, all_elements={"shop.Book": book})


class TestCarriedTargets:
    @pytest.mark.parametrize("generate", GENERATORS)
    def test_the_carried_fields_win_over_a_registered_file(self, generate):
        registered = _element("VALUE_OBJECT", ITEM_VO, sku=_integer())
        index = {ITEM_VO: registered}
        event = _element(
            "EVENT", "shop.Placed", item=_carried(ITEM_VO, quantity=_integer())
        )
        text = json.dumps(generate(event, all_elements=index, lookup=lambda _: "f"))
        assert "quantity" in text
        assert "sku" not in text
        assert index == {ITEM_VO: registered}

    @pytest.mark.parametrize("generate", GENERATORS)
    @pytest.mark.parametrize("order", [("a", "b"), ("b", "a")])
    def test_a_grandchild_beside_a_registered_file_is_defined(self, generate, order):
        fields = {"part": _carried("abc.PartValueObject", size=_integer())}
        index = {ITEM_VO: _element("VALUE_OBJECT", ITEM_VO, **fields)}
        names = dict(zip(order, ("held", "copied"), strict=True))
        entries = {"held": _held(ITEM_VO), "copied": _carried(ITEM_VO, **fields)}
        event = _element(
            "EVENT", "shop.Placed", **{k: entries[names[k]] for k in sorted(names)}
        )
        text = json.dumps(generate(event, all_elements=index, lookup=lambda _: "f"))
        assert "size" in text

    @pytest.mark.parametrize("generate", GENERATORS)
    def test_a_call_without_the_index_defines_the_target(self, generate):
        event = _element(
            "EVENT", "shop.Placed", item=_carried(ITEM_VO, quantity=_integer())
        )
        assert "quantity" in json.dumps(generate(event))

    def test_the_avro_default_of_a_carried_target(self):
        entry = _carried(ITEM_VO, quantity=_integer())
        entry["default"] = {"quantity": 3}
        entry["required"] = True
        del entry["nullable"]
        event = _element("EVENT", "shop.Placed", item=entry)
        # ``quantity`` holds ``null`` first, so 3 does not fit and ``None`` does.
        assert "default" not in generate_avro_schema(event)["fields"][0]
        assert not has_emittable_default(entry)
        entry["default"] = {"quantity": None}
        assert generate_avro_schema(event)["fields"][0]["default"] == {"quantity": None}
        assert has_emittable_default(entry)

    def test_a_name_clash_does_not_stop_the_default_check(self):
        entry = _carried(
            "abc.LineValueObject",
            first=_carried(ITEM_VO, quantity=_integer()),
            second=_carried(ITEM_VO, sku=_integer()),
        )
        assert has_emittable_default(entry)

    def test_a_cycle_through_a_carried_target_imports_no_file_of_the_cycle(
        self, tmp_path
    ):
        first = _element(
            "VALUE_OBJECT",
            "shop.First",
            line=_carried("abc.LineValueObject", second=_held("shop.Second")),
        )
        second = _element("VALUE_OBJECT", "shop.Second", first=_held("shop.First"))
        ir = {
            "ir_version": "0.5.0",
            "value_objects": {"shop.First": first, "shop.Second": second},
        }
        for name in ("First", "Second"):
            assert "import" not in _written(ir, tmp_path, "protobuf", name)

    def test_a_file_that_defines_a_registered_target_does_not_refer_to_its_file(
        self, tmp_path
    ):
        order = _element(
            "VALUE_OBJECT",
            "shop.Order",
            held=_held(ITEM_VO),
            copied=_carried(ITEM_VO, order=_held("shop.Order")),
        )
        item = _element("VALUE_OBJECT", ITEM_VO, order=_held("shop.Order"))
        ir = {
            "ir_version": "0.5.0",
            "value_objects": {"shop.Order": order, ITEM_VO: item},
        }
        assert "import" not in _written(ir, tmp_path, "protobuf", "Order")
        # ``Order`` imports nothing, so the two files form no cycle.
        item_file = _written(ir, tmp_path, "protobuf", "ItemValueObject")
        assert 'import "value_objects/Order.v1.proto";' in item_file

    def test_a_carried_name_like_a_map_entry_message(self):
        event = _element(
            "EVENT",
            "shop.Placed",
            ledger={"kind": "standard", "type": "Dict"},
            entry=_carried("abc.LedgerEntry", quantity=_integer()),
        )
        messages = _proto_messages(_generate_proto(event))
        assert messages["LedgerEntry_"] == {"quantity"}


def _box_ir(default: dict[str, Any]) -> dict[str, Any]:
    """Return the IR of a ``Placed`` whose ``box`` has a default, and a registered ``Box`` with a carried ``item``."""
    quantity = {"kind": "standard", "type": "Integer", "required": True}
    item = {**_carried(ITEM_VO, quantity=quantity), "default": {"quantity": 7}}
    box = _element("VALUE_OBJECT", "shop.Box", n=_integer(), item=item)
    held = {"kind": "value_object", "target": "shop.Box", "default": default}
    placed = _element("VALUE_OBJECT", "shop.Placed", box=held)
    return {
        "ir_version": "0.5.0",
        "value_objects": {"shop.Box": box, "shop.Placed": placed},
    }


def _read_empty_record(ir: dict[str, Any], out: Path) -> dict[str, Any]:
    """Read a ``Placed`` written without fields through the written files of ``ir``."""
    fastavro = pytest.importorskip("fastavro")
    empty = {"type": "record", "name": "shop.Placed", "fields": []}
    buffer = io.BytesIO()
    fastavro.schemaless_writer(buffer, empty, {})
    buffer.seek(0)
    names: dict[str, Any] = {}
    fastavro.parse_schema(json.loads(_written(ir, out, "avro", "Box")), names)
    placed = json.loads(_written(ir, out, "avro", "Placed"))
    reader = fastavro.parse_schema(placed, names)
    return fastavro.schemaless_reader(buffer, empty, reader)


class TestAvroDefaultThroughARegisteredFile:
    def test_a_default_that_sets_the_carried_target_reaches_a_reader(self, tmp_path):
        default = {"n": None, "item": {"quantity": 2}}
        ir = _box_ir(default)
        placed = ir["value_objects"]["shop.Placed"]
        assert has_emittable_default(placed["fields"]["box"], ir["value_objects"])
        written = json.loads(_written(ir, tmp_path, "avro", "Placed"))
        assert written["fields"][0]["default"] == default
        in_memory = generate_avro_schemas(ir)["shop.Placed"]
        assert in_memory["fields"][0]["default"] == default
        assert _read_empty_record(ir, tmp_path) == {"box": default}

    def test_a_default_that_misses_the_first_branch_is_left_out(self, tmp_path):
        # ``item`` holds its record first, so a ``None`` there fits no default.
        ir = _box_ir({"n": None, "item": None})
        placed = ir["value_objects"]["shop.Placed"]
        assert not has_emittable_default(placed["fields"]["box"], ir["value_objects"])
        written = json.loads(_written(ir, tmp_path, "avro", "Placed"))
        assert "default" not in written["fields"][0]

    def test_a_registered_target_keeps_its_own_fields(self):
        index = {
            ITEM_VO: _element("VALUE_OBJECT", ITEM_VO, sku=_integer()),
            "shop.Box": _element("VALUE_OBJECT", "shop.Box", item=_held(ITEM_VO)),
        }
        del index["shop.Box"]["fields"]["item"]["nullable"]
        default = {"item": {"sku": None}}
        box = {"kind": "value_object", "target": "shop.Box", "default": default}
        event = _element(
            "EVENT",
            "shop.Placed",
            box=box,
            item=_carried(ITEM_VO, quantity=_integer()),
        )
        schema = _generate_avro(event, all_elements=index, lookup=index.get)
        assert schema["fields"][0]["default"] == default

    @pytest.mark.parametrize("fields", [None, "x", []])
    def test_malformed_fields_count_as_absent(self, fields):
        entry = {"kind": "value_object", "target": ITEM_VO, "fields": fields}
        assert has_emittable_default({**entry, "nullable": True})
        assert not has_emittable_default({**entry, "default": {"quantity": 1}})


NODE_VO = "abc.NodeValueObject"


def _node(**children: Any) -> dict[str, Any]:
    """Return a required entry that carries a node whose ``children`` are nodes."""
    held = {"kind": "value_object_list", "target": NODE_VO, **children}
    return {"kind": "value_object", "target": NODE_VO, "fields": {"children": held}}


class TestAvroDefaultOfACarriedTargetThatHoldsItself:
    def test_a_recursive_default_reaches_a_reader(self, tmp_path):
        default = {"children": [{"children": []}]}
        node = {**_node(), "default": default}
        placed = _element("VALUE_OBJECT", "shop.Placed", node=node)
        ir = {"ir_version": "0.5.0", "value_objects": {"shop.Placed": placed}}
        assert has_emittable_default(node)
        written = json.loads(_written(ir, tmp_path, "avro", "Placed"))
        assert written["fields"][0]["default"] == default

        fastavro = pytest.importorskip("fastavro")
        empty = {"type": "record", "name": "shop.Placed", "fields": []}
        buffer = io.BytesIO()
        fastavro.schemaless_writer(buffer, empty, {})
        buffer.seek(0)
        assert fastavro.schemaless_reader(buffer, empty, written) == {"node": default}

    def test_the_default_of_a_field_inside_the_target(self):
        default = [{"children": []}]
        event = _element("EVENT", "shop.Placed", node=_node(default=default))
        record = generate_avro_schema(event)["fields"][0]["type"]
        assert record["fields"][0]["default"] == default

    def test_a_cycle_through_a_second_carried_target(self):
        line = _carried("abc.LineValueObject", nodes=_node()["fields"]["children"])
        del line["nullable"]
        default = {"line": {"nodes": [{"line": {"nodes": []}}]}}
        node = {**_carried(NODE_VO, line=line), "default": default}
        event = _element("EVENT", "shop.Placed", node=node)
        assert generate_avro_schema(event)["fields"][0]["default"] == default

    def test_a_registered_target_does_not_see_the_carried_one_around_it(self):
        """``Box`` refers to the registered ``Item``, and its default fits only that one."""
        item = {"kind": "value_object", "target": ITEM_VO}
        box = {"kind": "value_object", "target": "shop.Box"}
        index = {
            ITEM_VO: _element("VALUE_OBJECT", ITEM_VO, sku=_integer()),
            "shop.Box": _element("VALUE_OBJECT", "shop.Box", item=item),
        }
        default = {"box": {"item": {"sku": None}}}
        entry = {**_carried(ITEM_VO, box=box), "default": default}
        event = _element("EVENT", "shop.Placed", item=entry)
        schema = _generate_avro(event, all_elements=index, lookup=index.get)
        assert schema["fields"][0]["default"] == default

    def test_a_field_added_with_a_recursive_default_is_backward_safe(self):
        def ir(**fields: Any) -> dict[str, Any]:
            node = _node()
            node["fields"] = {"size": _integer(), **fields}
            placed = _element("VALUE_OBJECT", "shop.Placed", node=node)
            return {"ir_version": "0.5.0", "value_objects": {"shop.Placed": placed}}

        added = _node(default=[{"size": None, "children": []}])["fields"]
        report, breaking, safe = _changes(ir(), ir(**added))
        assert breaking == []
        assert [change_type for change_type, _ in safe] == ["optional_field_added"]
        assert report.avro_verdict == "FULL"


def _placed_ir(make_field: Any = _copy_field, /, **attrs: Any) -> dict:
    """Return the IR of an event whose ``item`` holds a copy of an ``Item`` with ``attrs``."""
    placed = type(
        "OrderPlaced",
        (Event,),
        {
            "__module__": __name__,
            **field_namespace({"item": make_field(_entity("Item", **attrs))}),
        },
        part_of="Order",
    )
    return _domain({"name": (str | None, None)}, placed).to_ir()


def _changes(older: dict[str, Any], newer: dict[str, Any]) -> tuple[Any, list, list]:
    """Return the report, and the ``(type, field)`` of its breaking and safe changes."""
    report = classify_changes(diff_ir(older, newer), older, newer)
    return (
        report,
        [(c.change_type, c.field_name) for c in report.breaking_changes],
        [(c.change_type, c.message) for c in report.safe_changes],
    )


class TestCompatibility:
    @pytest.mark.parametrize(
        "make_field",
        [
            _copy_field,
            _copy_list,
            _copy_dict,
        ],
        ids=["single", "list", "dict"],
    )
    def test_a_required_field_added_to_the_entity_breaks_the_event(self, make_field):
        older = _placed_ir(make_field, quantity=(int | None, None))
        newer = _placed_ir(make_field, quantity=(int | None, None), size=int)
        report, breaking, _ = _changes(older, newer)
        assert breaking == [("required_field_added", "item.size")]
        assert report.breaking_changes[0].element_fqn == f"{__name__}.OrderPlaced"
        assert report.avro_verdict == "FORWARD"

    def test_an_optional_field_added_to_the_entity_is_safe(self):
        older = _placed_ir(quantity=(int | None, None))
        newer = _placed_ir(quantity=(int | None, None), size=(int | None, None))
        report, breaking, safe = _changes(older, newer)
        assert breaking == []
        assert [change_type for change_type, _ in safe] == ["optional_field_added"]
        assert "'item.size'" in safe[0][1]
        assert report.avro_verdict == "FULL"

    def test_a_field_removed_from_the_entity_breaks_the_event(self):
        older = _placed_ir(quantity=(int | None, None), size=(int | None, None))
        _, breaking, _ = _changes(older, _placed_ir(quantity=(int | None, None)))
        assert breaking == [("field_removed", "item.size")]

    def test_a_changed_type_breaks_the_event(self):
        older = _placed_ir(quantity=(int | None, None))
        _, breaking, _ = _changes(older, _placed_ir(quantity=(str | None, None)))
        assert breaking == [("field_type_changed", "item.quantity")]

    def test_a_stricter_min_length_breaks_the_event(self):
        older = _placed_ir(sku=(str, field(min_length=2)))
        newer = _placed_ir(sku=(str, field(min_length=3)))
        _, breaking, _ = _changes(older, newer)
        assert breaking == [("field_check_tightened", "item.sku")]

    def test_a_declared_rename_of_a_plain_field_is_a_removal(self):
        older = _placed_ir(qty=(int | None, None))
        newer = _placed_ir(
            quantity=(int | None, field(renamed_from="qty", default=None))
        )
        _, breaking, safe = _changes(older, newer)
        assert breaking == [("field_removed", "item.qty")]
        assert [change_type for change_type, _ in safe] == ["optional_field_added"]

    @pytest.mark.parametrize("base", [Command, Event])
    @pytest.mark.parametrize(
        ("make_field", "extra"),
        [
            (_copy_field, []),
            (
                _copy_list,
                [("field_type_changed", "address")],
            ),
        ],
        ids=["single", "list"],
    )
    def test_a_swap_to_another_entity_is_compared(self, make_field, extra, base):
        def ir(name: str, **attrs: Any) -> dict[str, Any]:
            address = make_field(_entity(name, **attrs))
            namespace = field_namespace({"address": address})
            holder = type(
                "Ship", (base,), {"__module__": __name__, **namespace}, part_of="Order"
            )
            return _domain({"name": (str | None, None)}, holder).to_ir()

        older = ir("Home", street=(str | None, None), zip=(str | None, None))
        report, breaking, _ = _changes(older, ir("Office", street=(str | None, None)))
        assert breaking == [*extra, ("field_removed", "address.zip")]
        assert {c.element_fqn for c in report.breaking_changes} == {f"{__name__}.Ship"}

    def test_a_grandchild_is_compared(self):
        def ir(**attrs: Any) -> dict[str, Any]:
            part = _entity("Part", part_of="Item", **attrs)
            item = _entity("Item", parts=(list[part], field(default_factory=list)))
            domain = Domain(name="Shop")
            domain.register(
                _aggregate(
                    "Order",
                    fact_events=True,
                    items=(list[item], field(default_factory=list)),
                )
            )
            domain.register(item)
            domain.register(part)
            domain.init(traverse=False)
            return domain.to_ir()

        report, _, _ = _changes(ir(), ir(size=int))
        assert {
            (c.change_type, c.field_name)
            for c in report.breaking_changes
            if c.element_fqn.endswith("OrderFactEvent")
        } == {("required_field_added", "items.parts.size")}

    def test_an_unchanged_entity_gives_no_change(self):
        ir = _placed_ir(quantity=(int | None, None))
        _, breaking, safe = _changes(ir, copy.deepcopy(ir))
        assert (breaking, safe) == ([], [])

    @pytest.mark.parametrize("registered_first", [False, True])
    def test_a_copy_that_becomes_registered_is_compared(self, registered_first):
        def ir(entry: dict[str, Any], **fields: Any) -> dict[str, Any]:
            holder = _element("VALUE_OBJECT", "shop.Order", item=entry)
            objects = {"shop.Order": holder}
            if fields:
                objects[ITEM_VO] = _element("VALUE_OBJECT", ITEM_VO, **fields)
            return {"ir_version": "0.5.0", "value_objects": objects}

        carried = ir(_carried(ITEM_VO, quantity=_integer()))
        registered = ir(_held(ITEM_VO), sku=_integer())
        sides = (registered, carried) if registered_first else (carried, registered)
        report, _, _ = _changes(*sides)
        removed = "item.sku" if registered_first else "item.quantity"
        assert ("field_removed", removed) in {
            (c.change_type, c.field_name)
            for c in report.breaking_changes
            if c.element_fqn == "shop.Order"
        }

    @pytest.mark.parametrize("fields", [None, "x", []])
    def test_malformed_fields_do_not_stop_the_comparison(self, fields):
        older = _placed_ir(quantity=(int | None, None))
        newer = copy.deepcopy(older)
        _message(newer, "OrderPlaced")["fields"]["item"]["fields"] = fields
        _, breaking, _ = _changes(older, newer)
        assert breaking == []
