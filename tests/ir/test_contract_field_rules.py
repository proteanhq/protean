"""The published-contract check and the compatibility report apply one set of field rules.

``diff_ir()`` builds ``contracts.breaking_changes`` for published events, and
``classify_changes()`` builds the compatibility report over every persisted
element. For a published event's fields, both lists must flag the same breaks,
with one exception: a moved Protobuf field number (``field_number_changed``)
is in the report only and has no contract entry.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from protean import Aggregate, Domain, Event
from protean.cli import app
from protean.cli.hooks import _check_compat_single
from protean.fields import field
from protean.ir.builder import IRBuilder
from protean.ir.config import CompatConfig
from protean.ir.diff import (
    CompatibilityChange,
    CompatibilityReport,
    breaking_change_messages,
    classify_changes,
    diff_ir,
)
from tests.ir.support.git_repo import commit_ir
from tests.ir.support.shared_types import has_no_spaces
from tests.ir.support.type_namespace import field_namespace

pytestmark = pytest.mark.no_test_domain

EVENT_FQN = "shop.Placed"
EVENT_TYPE = "Shop.Placed.v1"

runner = CliRunner()


def _build(
    published: bool = True,
    version: int = 1,
    order_fields: dict[str, Any] | None = None,
    without_precision: str | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Build the IR of a domain with one event ``Placed`` holding *fields*.

    Each field is an annotation, or an ``(annotation, value)`` pair.
    *order_fields* go on the ``Order`` aggregate the event belongs to.
    *without_precision* names a ``Decimal`` field that records only its
    ``scale``, as an IR written before the two came together can.
    """
    domain = Domain(name="Shop")
    try:
        order = type(
            "Order",
            (Aggregate,),
            {
                "__module__": "shop",
                **field_namespace({"name": (str | None, None), **(order_fields or {})}),
            },
        )
        domain.register(order)
        # Each case keeps the same field names on both sides, or adds, removes
        # or renames one field that sorts after ``account_id``. No case moves a
        # Protobuf field number, so none adds ``field_number_changed``.
        placed = type(
            "Placed",
            (Event,),
            {
                "__module__": "shop",
                **field_namespace({"account_id": (str | None, None), **fields}),
            },
            part_of=order,
            published=published,
            version=version,
        )
        domain.register(placed)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
    finally:
        domain.close()
    if without_precision is not None:
        entries = [event["fields"] for event in ir["contracts"]["events"]]
        entries += [
            cluster["events"][EVENT_FQN]["fields"]
            for cluster in ir["clusters"].values()
        ]
        for entry in entries:
            entry[without_precision].pop("precision")
    return ir


def _contract_breaks(
    left: dict[str, Any], right: dict[str, Any]
) -> list[dict[str, Any]]:
    return diff_ir(left, right).get("contracts", {}).get("breaking_changes", [])


def _report(left: dict[str, Any], right: dict[str, Any]):
    return classify_changes(diff_ir(left, right), left, right)


# Each case: (left fields, right fields, the fields both lists must flag).
_PARITY_CASES = {
    "type-change": (
        {"qty": (int | None, None)},
        {"qty": (str | None, None)},
        {"qty"},
    ),
    "scale-change": (
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        },
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=4, default=None),
            )
        },
        {"amount"},
    ),
    "precision-lowered": (
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        },
        {
            "amount": (
                Decimal | None,
                field(precision=10, scale=2, default=None),
            )
        },
        {"amount"},
    ),
    "precision-added": (
        {
            "amount": (
                Decimal | None,
                field(precision=10, scale=2, default=None),
            ),
            "without_precision": "amount",
        },
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        },
        {"amount"},
    ),
    "precision-raised": (
        {
            "amount": (
                Decimal | None,
                field(precision=10, scale=2, default=None),
            )
        },
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        },
        set(),
    ),
    "none-dropped": (
        {"note": (str | None, None)},
        {"note": str},
        {"note"},
    ),
    "none-added": (
        {"note": str},
        {"note": (str | None, None)},
        set(),
    ),
    "required-added-without-default": (
        {},
        {"note": str},
        {"note"},
    ),
    "required-added-with-default": (
        {},
        {"note": (str, "none")},
        set(),
    ),
    "optional-added": (
        {},
        {"note": (str | None, None)},
        set(),
    ),
    "rename-with-type-change": (
        {"qty": (int | None, None)},
        {"count": (str | None, field(renamed_from="qty", default=None))},
        {"qty"},
    ),
    "rename-with-scale-change": (
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        },
        {
            "total": (
                Decimal | None,
                field(precision=19, scale=4, renamed_from="amount", default=None),
            )
        },
        {"amount"},
    ),
    "plain-rename": (
        {
            "amount": (
                Decimal | None,
                field(precision=19, scale=2, default=None),
            )
        },
        {
            "total": (
                Decimal | None,
                field(precision=19, scale=2, renamed_from="amount", default=None),
            )
        },
        set(),
    ),
    "list-content-type-changed": (
        {"tags": (list[str], field(default_factory=list))},
        {"tags": (list[int], field(default_factory=list))},
        {"tags"},
    ),
    "rename-with-value-type-change": (
        {"tags": (list[str], field(default_factory=list))},
        {"labels": (list[int], field(renamed_from="tags", default_factory=list))},
        {"tags"},
    ),
    "same-value-type": (
        {"tags": (list[str], field(default_factory=list))},
        {"tags": (list[str], field(description="Tags", default_factory=list))},
        set(),
    ),
    "looser-check": (
        {"note": (str | None, field(max_length=50, default=None))},
        {"note": (str | None, field(max_length=100, default=None))},
        set(),
    ),
    "stricter-check": (
        {"note": (str | None, field(max_length=100, default=None))},
        {"note": (str | None, field(max_length=50, default=None))},
        {"note"},
    ),
    "rename-with-a-stricter-check": (
        {"note": (str | None, field(max_length=100, default=None))},
        {
            "remark": (
                str | None,
                field(max_length=50, renamed_from="note", default=None),
            )
        },
        {"remark"},
    ),
    "added-validator": (
        {"note": (str | None, None)},
        {"note": (str | None, field(validators=[has_no_spaces], default=None))},
        {"note"},
    ),
}


class TestContractAndReportAgree:
    @pytest.mark.filterwarnings("ignore::UserWarning")
    @pytest.mark.parametrize(
        ("left_fields", "right_fields", "expected"),
        list(_PARITY_CASES.values()),
        ids=list(_PARITY_CASES),
    )
    def test_a_field_is_flagged_by_both_lists_or_by_neither(
        self, left_fields, right_fields, expected
    ):
        left, right = _build(**left_fields), _build(**right_fields)

        contract_fields = {b["field"] for b in _contract_breaks(left, right)}
        report_fields = {
            c.field_name
            for c in _report(left, right).breaking_changes
            if c.element_fqn == EVENT_FQN
        }

        assert contract_fields == expected
        assert report_fields == expected


class TestSameNameFieldChanges:
    def test_a_scale_change_is_a_contract_break(self):
        result = diff_ir(
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                )
            ),
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=4, default=None),
                )
            ),
        )

        assert result["contracts"]["breaking_changes"] == [
            {
                "type": "contract_field_type_changed",
                "fqn": EVENT_FQN,
                "field": "amount",
                "left": "Decimal",
                "right": "Decimal",
                "message": (
                    "Field 'amount' Decimal shape changed (scale from 2 to 4) in "
                    f"published event '{EVENT_TYPE}'"
                ),
            }
        ]
        assert result["summary"]["has_breaking_changes"] is True

    def test_a_type_change_is_a_contract_break(self):
        result = diff_ir(_build(qty=(int | None, None)), _build(qty=(str | None, None)))

        assert result["contracts"]["breaking_changes"] == [
            {
                "type": "contract_field_type_changed",
                "fqn": EVENT_FQN,
                "field": "qty",
                "left": "Integer",
                "right": "String",
                "message": (
                    "Field 'qty' type changed from 'Integer' to 'String' in "
                    f"published event '{EVENT_TYPE}'"
                ),
            }
        ]
        assert result["summary"]["has_breaking_changes"] is True

    def test_a_type_change_that_also_drops_the_shape_reports_the_type(self):
        left = _build(
            amount=(Decimal | None, field(precision=19, scale=2, default=None))
        )
        right = _build(amount=(float | None, None))

        breaks = _contract_breaks(left, right)
        assert [b["message"] for b in breaks] == [
            (
                "Field 'amount' type changed from 'Decimal' to 'Float' in "
                f"published event '{EVENT_TYPE}'"
            )
        ]
        report = _report(left, right)
        assert [c.change_type for c in report.breaking_changes] == [
            "field_type_changed"
        ]
        assert "type changed from 'Decimal' to 'Float'" in (
            report.breaking_changes[0].message
        )

    @pytest.mark.parametrize(
        "right_fields",
        [
            {
                "amount": (
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                )
            },
            {
                "amount": (
                    Decimal | None,
                    field(precision=10, scale=2, default=None),
                ),
                "without_precision": "amount",
            },
        ],
        ids=["precision-raised", "precision-removed"],
    )
    def test_a_precision_widening_is_not_a_contract_break(self, right_fields):
        result = diff_ir(
            _build(
                amount=(
                    Decimal | None,
                    field(precision=10, scale=2, default=None),
                )
            ),
            _build(**right_fields),
        )

        assert result["contracts"].get("breaking_changes", []) == []
        assert result["summary"]["has_breaking_changes"] is False

    def test_breaks_are_listed_in_field_order(self):
        # Set iteration order follows the string hash seed, so five fields
        # declared in reverse make an accidentally sorted order unlikely.
        names = ["e", "d", "c", "b", "a"]
        breaks = _contract_breaks(
            _build(**dict.fromkeys(names, (int | None, None))),
            _build(**dict.fromkeys(names, (str | None, None))),
        )

        assert [b["field"] for b in breaks] == ["a", "b", "c", "d", "e"]

    def test_an_internal_event_has_no_contract_entry(self):
        left = _build(
            published=False,
            amount=(Decimal | None, field(precision=19, scale=2, default=None)),
        )
        right = _build(
            published=False,
            amount=(Decimal | None, field(precision=19, scale=4, default=None)),
        )

        assert _contract_breaks(left, right) == []
        assert [c.field_name for c in _report(left, right).breaking_changes] == [
            "amount"
        ]


def _with_note(left_note: dict, right_note: dict, left_version: str = "0.5.0"):
    """Return two built IRs whose published event records ``note`` as given."""
    irs = _build(note=(str | None, None)), _build(note=(str | None, None))
    for ir, note, version in zip(
        irs, (left_note, right_note), (left_version, "0.5.0"), strict=True
    ):
        ir["ir_version"] = version
        ir["contracts"]["events"][0]["fields"]["note"] = note
        (cluster,) = ir["clusters"].values()
        cluster["events"][EVENT_FQN]["fields"]["note"] = note
        # ``account_id`` and ``name`` stay out of the comparison across versions.
        ir["contracts"]["events"][0]["fields"].pop("account_id")
        cluster["events"][EVENT_FQN]["fields"].pop("account_id")
        cluster["aggregate"]["fields"] = {}
    return irs


class TestNullabilityContractEntry:
    def test_a_dropped_none_gives_its_own_entry(self):
        left, right = _build(qty=(int | None, None)), _build(qty=int)

        assert _contract_breaks(left, right) == [
            {
                "type": "contract_field_made_non_nullable",
                "fqn": EVENT_FQN,
                "field": "qty",
                "left": True,
                "right": None,
                "message": (
                    f"Field 'qty' no longer accepts None in published event "
                    f"'{EVENT_TYPE}'"
                ),
            }
        ]

    def test_a_rename_that_drops_none_gives_one_entry(self):
        left = _build(qty=(int | None, None))
        right = _build(count=(int, field(renamed_from="qty")))

        (entry,) = _contract_breaks(left, right)
        assert entry["type"] == "contract_field_made_non_nullable"
        assert (entry["field"], entry["renamed_to"]) == ("qty", "count")
        assert (entry["left"], entry["right"]) == (True, None)
        assert entry["message"] == (
            "Field 'qty' renamed to 'count' and no longer accepts None in "
            f"published event '{EVENT_TYPE}'"
        )

    def test_a_dropped_none_on_the_items_gives_the_item_values(self):
        items = {"kind": "list", "content_type": "String", "nullable": True}
        left, right = _with_note({**items, "content_nullable": True}, items)

        (entry,) = _contract_breaks(left, right)
        assert entry["type"] == "contract_field_made_non_nullable"
        assert (entry["left"], entry["right"]) == (True, None)
        assert "as an item" in entry["message"]

    def test_an_added_none_gives_no_entry(self):
        left, right = _build(note=str), _build(note=(str | None, None))

        assert _contract_breaks(left, right) == []
        assert diff_ir(left, right)["summary"]["has_breaking_changes"] is False


class TestContractAcrossIRVersions:
    def test_a_type_stored_the_same_way_exits_3(self, tmp_path):
        left, right = _with_note(
            {"kind": "text", "type": "Text"},
            {"kind": "standard", "type": "String", "nullable": True},
            "0.4.0",
        )

        result = _diff_cli(tmp_path, left, right, "--format", "json")
        assert result.exit_code == 3
        contracts = json.loads(result.output)["contracts"]
        assert contracts.get("breaking_changes", []) == []

    def test_a_field_with_an_equal_entry_that_drops_none_prints_and_exits_1(
        self, tmp_path
    ):
        """The older entry means ``None`` is accepted, and the newer one refuses it."""
        note = {"kind": "standard", "type": "String"}
        left, right = _with_note(note, note, "0.4.0")
        assert diff_ir(left, right)["summary"]["has_changes"] is False

        result = _diff_cli(tmp_path, left, right)
        assert result.exit_code == 1
        assert "No changes detected" not in result.output
        section = _breaking_section(result.output)
        assert section.count("Field 'note' no longer accepts None") == 1

    def test_a_renamed_field_with_a_type_stored_the_same_way_is_no_break(self):
        left, right = _with_note({"kind": "text", "type": "Text"}, {}, "0.4.0")
        remark = {
            "kind": "standard",
            "type": "String",
            "nullable": True,
            "renamed_from": ["note"],
        }
        fields = right["contracts"]["events"][0]["fields"]
        del fields["note"]
        fields["remark"] = remark

        assert _contract_breaks(left, right) == []

    def test_a_break_between_equal_entries_of_an_excluded_event_exits_1(self, tmp_path):
        """The report leaves the event out, and the contract check still covers it."""
        note = {"kind": "standard", "type": "String"}
        left, right = _with_note(note, note, "0.4.0")
        config = tmp_path / ".protean" / "config.toml"
        config.parent.mkdir()
        config.write_text(
            f'[compatibility]\nexclude = ["{EVENT_FQN}"]\n', encoding="utf-8"
        )

        result = _diff_cli(tmp_path, left, right, "--dir", str(config.parent))
        assert result.exit_code == 1
        assert "Field 'note' no longer accepts None" in _breaking_section(result.output)

    def test_warn_prints_the_break_and_exits_0(self, tmp_path, monkeypatch):
        note = {"kind": "standard", "type": "String"}
        left, right = _with_note(note, note, "0.4.0")
        config = tmp_path / ".protean" / "config.toml"
        config.parent.mkdir()
        config.write_text('[compatibility]\nstrictness = "warn"\n', encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        result = _diff_cli(tmp_path, left, right)
        assert result.exit_code == 0
        output = " ".join(result.output.split())
        assert "Field 'note' no longer accepts None" in output

    @pytest.mark.parametrize(
        ("strictness", "passes"), [("strict", False), ("warn", True)]
    )
    def test_the_hook_reports_a_break_between_equal_entries(
        self, tmp_path, monkeypatch, isolated_git, capsys, strictness, passes
    ):
        note = {"kind": "standard", "type": "String"}
        left, right = _with_note(note, note, "0.4.0")
        commit_ir(tmp_path, left)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("protean.cli.hooks._load_live_ir", lambda _module: right)

        result = _check_compat_single(
            "shop.py",
            Path(".protean"),
            base="HEAD",
            config=CompatConfig(strictness=strictness),
        )
        assert result is passes
        err = " ".join(capsys.readouterr().err.split())
        assert "Field 'note' no longer accepts None" in err


class TestFieldCheckContractEntry:
    FIX = (
        "Stored events that break the new rule need a data migration, which is an "
        "upcaster to a new `__version__`"
    )

    def test_a_stricter_option_gives_one_entry(self):
        result = diff_ir(
            _build(note=(str | None, field(max_length=100, default=None))),
            _build(note=(str | None, field(max_length=50, default=None))),
        )

        assert result["contracts"]["breaking_changes"] == [
            {
                "type": "contract_field_check_tightened",
                "fqn": EVENT_FQN,
                "field": "note",
                "left": {"max_length": 100},
                "right": {"max_length": 50},
                "message": (
                    "Field 'note' changes max_length from 100 to 50 in published "
                    f"event '{EVENT_TYPE}'. {self.FIX}"
                ),
            }
        ]
        assert result["summary"]["has_breaking_changes"] is True

    def test_a_looser_option_gives_no_entry(self):
        left = _build(note=(str | None, field(max_length=100, default=None)))
        right = _build(note=(str | None, field(max_length=200, default=None)))
        assert _contract_breaks(left, right) == []

    def test_a_bound_that_changes_its_key_names_both(self):
        left = _build(qty=(int | None, field(min_value=0, default=None)))
        right = _build(qty=(int | None, field(greater_than=0, default=None)))

        (entry,) = _contract_breaks(left, right)
        assert (entry["left"], entry["right"]) == (
            {"min_value": 0},
            {"greater_than": 0},
        )

    def test_an_added_validator_holds_its_ir_entry(self):
        right = _build(
            note=(str | None, field(validators=[has_no_spaces], default=None))
        )
        (validator,) = right["contracts"]["events"][0]["fields"]["note"]["validators"]

        (entry,) = _contract_breaks(_build(note=(str | None, None)), right)
        assert entry["type"] == "contract_field_check_tightened"
        assert (entry["left"], entry["right"]) == (None, validator)
        assert _contract_breaks(right, _build(note=(str | None, None))) == []

    @pytest.mark.parametrize(
        "edit", [{"hash": "sha256:" + "b" * 64}, {"args": {"strict": True}}]
    )
    def test_a_changed_validator_holds_both_ir_entries(self, edit):
        left = _build(
            note=(str | None, field(validators=[has_no_spaces], default=None))
        )
        right = copy.deepcopy(left)
        (old,) = left["contracts"]["events"][0]["fields"]["note"]["validators"]
        (new,) = right["contracts"]["events"][0]["fields"]["note"]["validators"]
        new.update(edit)

        (entry,) = _contract_breaks(left, right)
        assert (entry["type"], entry["field"]) == (
            "contract_field_check_tightened",
            "note",
        )
        assert (entry["left"], entry["right"]) == (old, {**old, **edit})

    def test_the_message_names_the_shared_type(self):
        left = _build(note=(str | None, field(max_length=100, default=None)))
        right = _build(note=(str | None, field(max_length=50, default=None)))
        for ir in (left, right):
            note = ir["contracts"]["events"][0]["fields"]["note"]
            note["shared_type"] = "shop.Note"
            ir["shared_types"] = {
                "shop.Note": {"name": "Note", "targets": [], "type": "String"}
            }

        (entry,) = _contract_breaks(left, right)
        assert "(shared type 'shop.Note')" in entry["message"]

    def test_an_older_ir_gives_no_validator_entry(self):
        left = _build(note=(str | None, None))
        right = _build(
            note=(str | None, field(validators=[has_no_spaces], default=None))
        )
        left["ir_version"] = "0.4.0"
        assert "contract_field_check_tightened" not in {
            entry["type"] for entry in _contract_breaks(left, right)
        }

    def test_a_type_change_gives_only_the_type_entry(self):
        left = _build(code=(str | None, field(max_length=100, default=None)))
        right = _build(code=(int | None, field(max_value=50, default=None)))
        assert [entry["type"] for entry in _contract_breaks(left, right)] == [
            "contract_field_type_changed"
        ]

    def test_a_safe_rename_keeps_its_entry_beside_the_break(self):
        contracts = diff_ir(
            _build(note=(str | None, field(max_length=100, default=None))),
            _build(
                remark=(
                    str | None,
                    field(max_length=50, renamed_from="note", default=None),
                )
            ),
        )["contracts"]

        assert [r["renamed_to"] for r in contracts["renamed_fields"]] == ["remark"]
        (entry,) = contracts["breaking_changes"]
        assert entry["field"] == "remark"
        assert "renamed_to" not in entry

    def test_an_upcaster_leaves_the_contract_entry_in_place(self, tmp_path):
        left = _build(note=(str | None, field(max_length=100, default=None)))
        right = _build(version=2, note=(str | None, field(max_length=50, default=None)))
        right["upcasters"] = {"Placed": [{"from_version": 1, "to_version": 2}]}

        report = _report(left, right)
        assert report.breaking_changes == []
        assert "field_check_tightened" in {c.change_type for c in report.safe_changes}
        assert "contract_field_check_tightened" in {
            entry["type"] for entry in _contract_breaks(left, right)
        }
        assert _diff_cli(tmp_path, left, right).exit_code == 1


class TestAddedFields:
    def test_a_required_field_without_a_default_is_a_contract_break(self):
        result = diff_ir(_build(), _build(note=str))

        assert result["contracts"]["breaking_changes"] == [
            {
                "type": "contract_required_field_added",
                "fqn": EVENT_FQN,
                "field": "note",
                "message": (
                    f"Required field 'note' added to published event '{EVENT_TYPE}' "
                    "without a default value"
                ),
            }
        ]
        assert result["summary"]["has_breaking_changes"] is True

    @pytest.mark.filterwarnings("ignore::UserWarning")
    @pytest.mark.parametrize(
        "added",
        [(str, "none"), (str | None, None)],
        ids=["required-with-default", "optional"],
    )
    def test_a_safe_addition_is_not_a_contract_break(self, added):
        result = diff_ir(_build(), _build(note=added))

        assert result["contracts"].get("breaking_changes", []) == []
        assert result["summary"]["has_breaking_changes"] is False

    def test_a_required_field_claimed_by_a_rename_is_not_an_addition(self):
        breaks = _contract_breaks(
            _build(qty=int),
            _build(count=(int, field(renamed_from="qty"))),
        )

        assert breaks == []


class TestReportFieldName:
    @pytest.mark.parametrize(
        ("left_fields", "right_fields", "expected"),
        [
            (
                {"qty": (int | None, None)},
                {"qty": (str | None, None)},
                ("field_type_changed", "qty"),
            ),
            (
                {
                    "amount": (
                        Decimal | None,
                        field(precision=19, scale=2, default=None),
                    )
                },
                {
                    "amount": (
                        Decimal | None,
                        field(precision=19, scale=4, default=None),
                    )
                },
                ("field_type_changed", "amount"),
            ),
            (
                {"qty": (int | None, None)},
                {"count": (str | None, field(renamed_from="qty", default=None))},
                ("field_type_changed", "qty"),
            ),
            (
                {
                    "qty": (
                        Decimal | None,
                        field(precision=19, scale=2, default=None),
                    )
                },
                {
                    "count": (
                        Decimal | None,
                        field(precision=19, scale=4, renamed_from="qty", default=None),
                    )
                },
                ("field_type_changed", "qty"),
            ),
            (
                {"qty": (int | None, None)},
                {"qty": int},
                ("field_made_non_nullable", "qty"),
            ),
            ({}, {"note": str}, ("required_field_added", "note")),
        ],
        ids=[
            "same-name-type-change",
            "same-name-shape-change",
            "rename-with-type-change",
            "rename-with-shape-change",
            "none-dropped",
            "required-field-added",
        ],
    )
    def test_the_report_names_the_field(self, left_fields, right_fields, expected):
        report = _report(_build(**left_fields), _build(**right_fields))

        assert [(c.change_type, c.field_name) for c in report.breaking_changes] == [
            expected
        ]


def _write(tmp_path, name: str, ir: dict[str, Any]) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(ir), encoding="utf-8")
    return str(path)


def _diff_cli(tmp_path, left, right, *extra: str):
    return runner.invoke(
        app,
        [
            "ir",
            "diff",
            "-l",
            _write(tmp_path, "left.json", left),
            "-r",
            _write(tmp_path, "right.json", right),
            *extra,
        ],
    )


def _breaking_section(output: str) -> str:
    """Return the "Breaking Changes" list of the text output, with line wrapping removed.

    The Avro verdict printed after the list repeats the report's messages. A count
    over the whole output would see a break more than once.
    """
    flat = " ".join(output.split())
    start = flat.index("Breaking Changes (")
    end = flat.find("Avro compatibility", start)
    return flat[start:] if end == -1 else flat[start:end]


class TestTextOutputPrintsEachBreakOnce:
    def test_a_same_name_scale_change_prints_once(self, tmp_path):
        result = _diff_cli(
            tmp_path,
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                )
            ),
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=4, default=None),
                )
            ),
        )

        output = _breaking_section(result.output)
        assert result.exit_code == 1
        assert "Breaking Changes (1):" in output
        assert output.count("Decimal shape changed (scale from 2 to 4)") == 1
        assert f"in published event '{EVENT_TYPE}'" in output

    def test_a_rename_with_a_scale_change_prints_once(self, tmp_path):
        result = _diff_cli(
            tmp_path,
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                )
            ),
            _build(
                total=(
                    Decimal | None,
                    field(precision=19, scale=4, renamed_from="amount", default=None),
                )
            ),
        )

        output = _breaking_section(result.output)
        assert result.exit_code == 1
        assert "Breaking Changes (1):" in output
        assert output.count("renamed to 'total' with a Decimal shape change") == 1
        assert f"in published event '{EVENT_TYPE}'" in output

    def test_a_dropped_none_prints_once(self, tmp_path):
        left, right = _build(note=(str | None, None)), _build(note=str)

        result = _diff_cli(tmp_path, left, right)
        assert result.exit_code == 1
        section = _breaking_section(result.output)
        assert section.count("no longer accepts None") == 1

    @pytest.mark.parametrize(
        ("left_fields", "right_fields", "lines"),
        [
            (
                {"note": (str | None, field(max_length=100, default=None))},
                {"note": (str | None, field(max_length=50, default=None))},
                ["max_length from 100 to 50"],
            ),
            (
                {"note": (str | None, field(max_length=100, default=None))},
                {
                    "remark": (
                        str | None,
                        field(max_length=50, renamed_from="note", default=None),
                    )
                },
                ["max_length from 100 to 50"],
            ),
            (
                {"note": (str | None, field(max_length=100, default=None))},
                {
                    "note": (
                        str | None,
                        field(max_length=50, min_length=3, default=None),
                    )
                },
                ["max_length from 100 to 50", "adds min_length 3"],
            ),
            (
                {"note": (str | None, field(max_length=100, default=None))},
                {
                    "note": (
                        str | None,
                        field(max_length=50, validators=[has_no_spaces], default=None),
                    )
                },
                ["max_length from 100 to 50", "adds validator"],
            ),
        ],
        ids=["one-option", "renamed", "two-options", "option-and-validator"],
    )
    def test_each_stricter_check_prints_once(
        self, tmp_path, left_fields, right_fields, lines
    ):
        result = _diff_cli(tmp_path, _build(**left_fields), _build(**right_fields))

        output = _breaking_section(result.output)
        assert result.exit_code == 1
        assert f"Breaking Changes ({len(lines)}):" in output
        assert [output.count(line) for line in lines] == [1] * len(lines)

    def test_a_required_field_added_prints_once(self, tmp_path):
        result = _diff_cli(tmp_path, _build(), _build(note=str))

        output = _breaking_section(result.output)
        assert "Breaking Changes (1):" in output
        assert output.count("Required field 'note' added") == 1

    def test_a_removed_field_prints_once(self, tmp_path):
        result = _diff_cli(tmp_path, _build(note=(str | None, None)), _build())

        output = _breaking_section(result.output)
        assert "Breaking Changes (1):" in output
        assert output.count("Field 'note' removed") == 1

    def test_breaks_on_two_fields_each_print(self, tmp_path):
        result = _diff_cli(
            tmp_path,
            _build(
                qty=(int | None, None),
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                ),
            ),
            _build(
                qty=(str | None, None),
                amount=(
                    Decimal | None,
                    field(precision=19, scale=4, default=None),
                ),
            ),
        )

        output = _breaking_section(result.output)
        assert "Breaking Changes (2):" in output
        assert output.count("Field 'amount' Decimal shape changed") == 1
        assert output.count("Field 'qty' type changed") == 1

    def test_a_break_on_an_internal_event_still_prints(self, tmp_path):
        result = _diff_cli(
            tmp_path,
            _build(
                published=False,
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                ),
            ),
            _build(
                published=False,
                amount=(
                    Decimal | None,
                    field(precision=19, scale=4, default=None),
                ),
            ),
        )

        output = _breaking_section(result.output)
        assert result.exit_code == 1
        assert "Breaking Changes (1):" in output
        assert (
            f"Field 'amount' Decimal shape changed (scale from 2 to 4) in EVENT "
            f"'{EVENT_FQN}'" in output
        )

    def test_an_event_type_change_prints_from_both_lists(self, tmp_path):
        result = _diff_cli(tmp_path, _build(), _build(version=2))

        output = _breaking_section(result.output)
        assert "Breaking Changes (2):" in output
        assert "type changed for published event" in output
        assert f"Type string changed for '{EVENT_FQN}'" in output


class TestBreakingChangeMessagesMatchOnEveryKeyPart:
    """A report change is dropped only when element, field and kind all match."""

    _CONTRACT = {
        "type": "contract_field_type_changed",
        "fqn": EVENT_FQN,
        "field": "amount",
        "message": "contract: amount",
    }

    def _messages(self, **change: str) -> list[str]:
        report = CompatibilityReport(
            breaking_changes=[
                CompatibilityChange(
                    severity="breaking",
                    message="report: amount",
                    **{
                        "element_fqn": EVENT_FQN,
                        "change_type": "field_type_changed",
                        "field_name": "amount",
                        **change,
                    },
                )
            ]
        )
        return breaking_change_messages(
            {"contracts": {"breaking_changes": [self._CONTRACT]}}, report
        )

    def test_a_full_match_drops_the_report_change(self):
        assert self._messages() == ["contract: amount"]

    @pytest.mark.parametrize(
        "change",
        [
            {"element_fqn": "shop.Order"},
            {"field_name": "qty"},
            {"change_type": "field_removed"},
        ],
        ids=["other-element", "other-field", "other-kind"],
    )
    def test_a_partial_match_keeps_the_report_change(self, change):
        assert self._messages(**change) == ["contract: amount", "report: amount"]

    def test_without_a_report_only_contract_messages_are_listed(self):
        assert breaking_change_messages(
            {"contracts": {"breaking_changes": [self._CONTRACT]}}
        ) == ["contract: amount"]


class TestSameFieldOnTwoElements:
    def test_an_aggregate_break_still_prints_beside_the_event_break(self, tmp_path):
        result = _diff_cli(
            tmp_path,
            _build(
                order_fields={
                    "amount": (
                        Decimal | None,
                        field(precision=19, scale=2, default=None),
                    )
                },
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                ),
            ),
            _build(
                order_fields={
                    "amount": (
                        Decimal | None,
                        field(precision=19, scale=4, default=None),
                    )
                },
                amount=(
                    Decimal | None,
                    field(precision=19, scale=4, default=None),
                ),
            ),
        )

        output = _breaking_section(result.output)
        assert "Breaking Changes (2):" in output
        assert "in AGGREGATE 'shop.Order'" in output
        assert f"in published event '{EVENT_TYPE}'" in output


class TestExcludedPublishedEvent:
    def test_a_field_break_on_an_excluded_published_event_exits_1(self, tmp_path):
        protean_dir = tmp_path / ".protean"
        protean_dir.mkdir()
        (protean_dir / "config.toml").write_text(
            f'[compatibility]\nexclude = ["{EVENT_FQN}"]\n', encoding="utf-8"
        )

        result = _diff_cli(
            tmp_path,
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=2, default=None),
                )
            ),
            _build(
                amount=(
                    Decimal | None,
                    field(precision=19, scale=4, default=None),
                )
            ),
            "--dir",
            str(protean_dir),
            "-f",
            "json",
        )

        assert result.exit_code == 1
        payload = json.loads(result.output)
        assert payload["compatibility"]["breaking_changes"] == []
        assert [b["field"] for b in payload["contracts"]["breaking_changes"]] == [
            "amount"
        ]

    def test_under_warn_the_break_is_printed_and_exits_0(self, tmp_path):
        protean_dir = tmp_path / ".protean"
        protean_dir.mkdir()
        (protean_dir / "config.toml").write_text(
            f'[compatibility]\nstrictness = "warn"\nexclude = ["{EVENT_FQN}"]\n',
            encoding="utf-8",
        )

        result = _diff_cli(
            tmp_path,
            _build(qty=(int | None, None)),
            _build(qty=(str | None, None)),
            "--dir",
            str(protean_dir),
        )

        assert result.exit_code == 0
        assert (
            f"Field 'qty' type changed from 'Integer' to 'String' in "
            f"published event '{EVENT_TYPE}'" in _breaking_section(result.output)
        )


class TestJsonCompatibilityBlock:
    def test_field_name_is_filled_for_a_type_change(self, tmp_path):
        result = _diff_cli(
            tmp_path,
            _build(qty=(int | None, None)),
            _build(qty=(str | None, None)),
            "-f",
            "json",
        )

        payload = json.loads(result.output)
        breaks = payload["compatibility"]["breaking_changes"]
        assert [(b["change_type"], b["field_name"]) for b in breaks] == [
            ("field_type_changed", "qty")
        ]


_SHOP_SOURCE = Path(__file__).parent / "domain_sources" / "qty_string_shop.py"


class TestHookOnExcludedPublishedEvent:
    """The pre-commit hook names a contract break the `exclude` filter left in."""

    @pytest.fixture(autouse=True)
    def _repo(self, tmp_path, monkeypatch, isolated_git):
        # HEAD holds the IR with an Integer qty; shop.py, the live domain,
        # declares it as a String.
        commit_ir(tmp_path, _build(qty=(int | None, None)))
        shutil.copyfile(_SHOP_SOURCE, tmp_path / "shop.py")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "shop", raising=False)
        yield
        sys.modules.pop("shop", None)

    def _check(self, config: CompatConfig) -> bool:
        return _check_compat_single(
            "shop.py", Path(".protean"), base="HEAD", config=config
        )

    def test_strict_blocks_and_names_the_break(self, capsys):
        assert self._check(CompatConfig(exclude=(EVENT_FQN,))) is False

        err = " ".join(capsys.readouterr().err.split())
        assert "Breaking IR changes detected for shop.py:" in err
        assert (
            f"! Field 'qty' type changed from 'Integer' to 'String' in "
            f"published event '{EVENT_TYPE}'" in err
        )

    def test_warn_passes_and_names_the_break(self, capsys):
        config = CompatConfig(strictness="warn", exclude=(EVENT_FQN,))
        assert self._check(config) is True

        err = " ".join(capsys.readouterr().err.split())
        assert "Field 'qty' type changed from 'Integer' to 'String'" in err
        assert "strictness=warn" in err
