"""Compare two IR snapshots field by field.

Public API::

    from protean.ir.diff import diff_ir, classify_changes

    result = diff_ir(left_ir, right_ir)
    report = classify_changes(result, left_ir, right_ir)
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import zip_longest
from typing import Any, Literal, Self

from protean.exceptions import ConfigurationError
from protean.fields.resolved import GENERATED_UUID_TEXT_LENGTH
from protean.ir.constants import IDENTITY_IR_TYPES
from protean.ir.field_checks import FieldCheck, compare_field_checks
from protean.ir.generators.avro import _field_to_avro_type, has_emittable_default
from protean.ir.generators.base import ElementScope, carried_fields, has_null_branch
from protean.ir.generators.protobuf import field_numbers
from protean.ir.generators.schema import (
    _build_schema_elements,
    iter_data_elements,
)
from protean.ir.schema_version import (
    is_optional,
    parse_version_tuple,
    records_stored_form,
    with_nullable,
)
from protean.ir.shared_types import resolve_shared_types
from protean.ir.stored_names import (
    AttributeChange,
    StoredElement,
    StoredNameChange,
    StoredNameDiff,
    StoredRename,
    compare_stored_names,
)
from protean.utils import _require_version_string
from protean.utils.upcasting import missing_upcaster_source_versions

# The Avro compatibility verdicts, in Confluent and Avro terms.
AvroVerdict = Literal["FULL", "BACKWARD", "FORWARD", "NONE"]

# Matches the version segment at the end of a ``__type__`` string, such as
# ``.v2`` in ``"Ordering.OrderPlaced.v2"``. The rest of the string is the base.
# The runtime registers each upcaster chain under the base.
_VERSION_SUFFIX = re.compile(r"\.v\d+$")

# The type that an IR from ``STORED_FORM_VERSION`` on records for a field that
# an older IR gave the key's type.
_STORED_FORM_TYPES = {
    "Text": "String",
    "Status": "String",
    "Identifier": "String",
    "Auto": "String",
}


@dataclass(frozen=True)
class _VersionRules:
    """How to read the fields of the two IRs, given the schema version of both."""

    left_records_stored_form: bool
    right_records_stored_form: bool
    identity_type: str
    identity_strategy: str

    @classmethod
    def between(cls, left: Mapping[str, Any], right: Mapping[str, Any]) -> Self:
        """Return the rules for comparing the *left* IR with the *right* one."""
        domain = _as_mapping(left.get("domain"))
        return cls(
            left_records_stored_form=records_stored_form(left),
            right_records_stored_form=records_stored_form(right),
            identity_type=domain.get("identity_type") or "string",
            identity_strategy=domain.get("identity_strategy") or "uuid",
        )

    @property
    def compare_stored_names(self) -> bool:
        """Return whether both IRs record stored names."""
        return self.left_records_stored_form and self.right_records_stored_form

    @property
    def compare_validators(self) -> bool:
        """Return whether both IRs record field validators."""
        return self.left_records_stored_form and self.right_records_stored_form

    def left_field(self, left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
        """Return *left* in the form the right IR would record it in.

        Two IRs on the same side of ``STORED_FORM_VERSION`` compare as they
        are. Otherwise a nullability key takes the value *right* has, so it
        compares equal. An older *left* gets its ``type`` as stored, its own
        ``nullable`` when its entry shows whether it accepts ``None``. When the
        left domain's identity settings give UUID text, an older ``Auto``
        identifier with no length, ``increment`` or default also gets the length
        of that text if *right* records it.
        """
        if self.left_records_stored_form == self.right_records_stored_form:
            return left
        read = dict(left)
        _copy_key(right, read, "nullable")
        _copy_key(right, read, "content_nullable")
        if self.left_records_stored_form:
            return read
        read["type"] = self._stored_form_type(left)
        if "nullable" in left:
            read["nullable"] = left["nullable"]
        elif _nullability_is_known(left):
            read["nullable"] = is_optional(left)
        length = GENERATED_UUID_TEXT_LENGTH
        if right.get("max_length") == length and self._held_generated_uuid_text(left):
            read["max_length"] = length
        return read

    def left_cluster(self, left: dict[str, Any]) -> dict[str, Any]:
        """Return the cluster *left* with its fact event's copy of the identifier read as an identifier.

        The copy never holds ``None``. A copy of the ``id`` Protean adds has the
        type that ``identity_type`` gives. A *left* that is not older than the
        right IR comes back as it is.
        """
        if self.left_records_stored_form or not self.right_records_stored_form:
            return left
        fields = left.get("aggregate", {}).get("fields", {})
        name = next((n for n, f in fields.items() if f.get("identifier")), None)
        if name is None:
            return left
        added = bool(fields[name].get("auto_generated"))
        events = {
            fqn: self._read_fact_event(event, name, added)
            if event.get("is_fact_event")
            else event
            for fqn, event in left.get("events", {}).items()
        }
        return {**left, "events": events}

    def _read_fact_event(
        self, event: dict[str, Any], identifier: str, added: bool
    ) -> dict[str, Any]:
        fields = event.get("fields", {})
        if identifier not in fields:
            return event
        # The older IR gives the copy no ``identifier`` flag. Without one, the
        # copy reads as a field that accepts ``None``. ``required`` stays unset,
        # because the older Avro schema gave the copy a ``null`` default, so an
        # old reader accepts an event without it.
        copied = {**fields[identifier], "nullable": False}
        if added and copied.get("type") == "String":
            copied["type"] = IDENTITY_IR_TYPES.get(self.identity_type, "String")
        return {**event, "fields": {**fields, identifier: copied}}

    def _stored_form_type(self, field: dict[str, Any]) -> Any:
        recorded = field.get("type")
        # The flag that marks a type whose value follows ``identity_type``.
        flag = {"Identifier": "identifier", "Auto": "auto_generated"}.get(
            recorded or ""
        )
        if flag is not None and field.get(flag):
            return IDENTITY_IR_TYPES.get(self.identity_type, recorded)
        return _STORED_FORM_TYPES.get(recorded or "", recorded)

    def _held_generated_uuid_text(self, field: dict[str, Any]) -> bool:
        """Return whether *field* is an ``Auto`` identifier with no length on a domain of UUID text.

        An ``increment`` identifier held an integer, and one with a default held
        a value of any length, so neither is one.
        """
        return (
            field.get("type") == "Auto"
            and bool(field.get("identifier"))
            and not field.get("increment")
            and "default" not in field
            and "max_length" not in field
            and self.identity_type == "string"
            and self.identity_strategy == "uuid"
        )


def _copy_key(source: dict[str, Any], target: dict[str, Any], key: str) -> None:
    target.pop(key, None)
    if key in source:
        target[key] = source[key]


def _nullability_is_known(field: dict[str, Any]) -> bool:
    """Return whether an older IR's entry is read for whether the field accepts ``None``.

    The older IR records ``str = "new"`` and ``str | None = "new"`` the same
    way, and a ``ValueObjectList`` the same way whether it is required or not.
    It also records ``str`` and ``str | None`` with no default the same way, as
    ``required``. Such a field is read as one that refuses ``None``.
    """
    if "default" in field:
        return False
    return field.get("kind") != "value_object_list" or bool(field.get("required"))


def diff_ir(
    left: dict[str, Any],
    right: dict[str, Any],
    *,
    current_version: str | None = None,
) -> dict[str, Any]:
    """Compare two IR dicts and return a structured diff.

    The result holds one diff per section and a summary. The sections are
    clusters, projections, flows, contracts, diagnostics, domain, enrichers,
    ``value_objects`` and ``shared_types``. ``value_objects`` holds the value
    objects that no cluster places. ``shared_types`` compares each entry as
    written. The other sections compare each field with the type and options of
    its shared type, so a changed type or option also appears on each field that
    takes it from the shared type. A field that holds the shared type as a
    collection item takes none of them.
    The summary holds counts and breaking-change flags. A value object
    that moves between that section and a cluster appears as removed from one and
    added to the other. An enricher kind whose list changed, including a change of
    order, appears under ``enrichers["changed"]`` with its left and right lists.
    The diff skips the keys in :data:`protean.ir.constants.VOLATILE_IR_KEYS`.

    Args:
        left: The old IR.
        right: The new IR.
        current_version: The release version to compare deprecated removals
            against. A deprecated element or field removed at or past its
            ``removal`` version is an expected (safe) removal. A missing version
            segment counts as zero, so ``2.3`` reaches ``2.3.0``. Without a
            current version, every deprecated removal is premature (breaking).

    Raises:
        ConfigurationError: If a ``deprecated`` block in either IR is malformed
            (for example, a ``since`` or ``removal`` version written as a
            number), or if *current_version* is not a string.
        ValueError: If the shared types of either IR cannot be resolved, as in
            :func:`~protean.ir.shared_types.resolve_shared_types`.
    """
    _check_current_version(current_version)
    _check_deprecations(left, "left")
    _check_deprecations(right, "right")
    left, right = resolve_shared_types(left), resolve_shared_types(right)

    result: dict[str, Any] = {}

    result["clusters"] = _diff_keyed_section(
        left.get("clusters", {}),
        right.get("clusters", {}),
        _diff_cluster,
    )
    result["projections"] = _diff_keyed_section(
        left.get("projections", {}),
        right.get("projections", {}),
        _diff_projection_group,
    )
    result["value_objects"] = _diff_keyed_section(
        left.get("value_objects", {}),
        right.get("value_objects", {}),
        _diff_element,
    )
    result["shared_types"] = _diff_keyed_section(
        left.get("shared_types", {}),
        right.get("shared_types", {}),
        _diff_flat_dict,
    )
    result["flows"] = _diff_flows(
        left.get("flows", {}),
        right.get("flows", {}),
    )
    result["contracts"] = _diff_contracts(
        left.get("contracts", {}),
        right.get("contracts", {}),
        _VersionRules.between(left, right),
        current_version=current_version,
    )
    result["diagnostics"] = _diff_diagnostics(
        left.get("diagnostics", []),
        right.get("diagnostics", []),
    )
    result["domain"] = _diff_domain(
        left.get("domain", {}),
        right.get("domain", {}),
    )
    result["enrichers"] = _diff_flat_dict(
        left.get("enrichers", {}),
        right.get("enrichers", {}),
    )
    result["summary"] = _build_summary(result, left, right)

    return result


def _diff_keyed_section(
    left: dict[str, Any],
    right: dict[str, Any],
    element_differ: Any,
) -> dict[str, Any]:
    """Diff two FQN-keyed dicts using *element_differ* for shared keys."""
    added: dict[str, Any] = {}
    removed: dict[str, Any] = {}
    changed: dict[str, Any] = {}

    left_keys = set(left.keys())
    right_keys = set(right.keys())

    for key in sorted(right_keys - left_keys):
        added[key] = _element_summary(right[key])

    for key in sorted(left_keys - right_keys):
        removed[key] = _element_summary(left[key])

    for key in sorted(left_keys & right_keys):
        delta = element_differ(left[key], right[key])
        if delta:
            changed[key] = delta

    return _prune_empty({"added": added, "removed": removed, "changed": changed})


def _element_summary(entry: dict[str, Any]) -> dict[str, Any]:
    """Return a minimal summary of an element for the added and removed listings."""
    summary: dict[str, Any] = {}
    for key in ("name", "element_type", "fqn"):
        if key in entry:
            summary[key] = entry[key]
    if "aggregate" in entry:
        summary["name"] = entry["aggregate"].get("name", "")
        summary["element_type"] = "CLUSTER"
    if "projection" in entry:
        summary["name"] = entry["projection"].get("name", "")
        summary["element_type"] = "PROJECTION"
    return summary


def _diff_flat_dict(
    left: dict[str, Any],
    right: dict[str, Any],
    skip_keys: set[str] | None = None,
) -> dict[str, Any]:
    """Compare two flat dicts attribute by attribute.

    Returns ``{"changed": {key: {"left": ..., "right": ...}}}`` for
    attributes that differ.
    """
    skip = skip_keys or set()
    changed: dict[str, Any] = {}

    all_keys = sorted(set(left.keys()) | set(right.keys()))
    for key in all_keys:
        if key in skip:
            continue
        left_val = left.get(key)
        right_val = right.get(key)
        if left_val != right_val:
            changed[key] = {"left": left_val, "right": right_val}

    return _prune_empty({"changed": changed})


def _diff_fields(
    left_fields: dict[str, Any],
    right_fields: dict[str, Any],
) -> dict[str, Any]:
    """Diff two field dicts at attribute level."""
    added: dict[str, Any] = {}
    removed: dict[str, Any] = {}
    changed: dict[str, Any] = {}

    left_names = set(left_fields.keys())
    right_names = set(right_fields.keys())

    for name in sorted(right_names - left_names):
        added[name] = right_fields[name]

    for name in sorted(left_names - right_names):
        removed[name] = left_fields[name]

    for name in sorted(left_names & right_names):
        left_f = left_fields[name]
        right_f = right_fields[name]
        if left_f != right_f:
            field_delta: dict[str, Any] = {}
            all_attrs = sorted(set(left_f.keys()) | set(right_f.keys()))
            for attr in all_attrs:
                lv = left_f.get(attr)
                rv = right_f.get(attr)
                if lv != rv:
                    field_delta[attr] = {"left": lv, "right": rv}
            if field_delta:
                changed[name] = field_delta

    return _prune_empty({"added": added, "removed": removed, "changed": changed})


def _diff_invariants(
    left_inv: dict[str, Any],
    right_inv: dict[str, Any],
) -> dict[str, Any]:
    """Diff the pre and post invariants of two element entries, matched by name.

    Each category lists the ``added`` and ``removed`` names, and under
    ``changed`` each invariant whose ``hash`` differs, when both sides carry a
    hash. A name string, the form of an IR built before invariants carried a
    hash, reads as an entry with that name and no hash.
    """
    result: dict[str, Any] = {}
    for category in ("pre", "post"):
        left = _invariant_hashes(left_inv.get(category, []))
        right = _invariant_hashes(right_inv.get(category, []))
        entry: dict[str, Any] = {}
        added = sorted(right.keys() - left.keys())
        removed = sorted(left.keys() - right.keys())
        if added:
            entry["added"] = added
        if removed:
            entry["removed"] = removed
        changed = {
            name: {"left": left[name], "right": right[name]}
            for name in sorted(left.keys() & right.keys())
            if left[name] is not None
            and right[name] is not None
            and left[name] != right[name]
        }
        if changed:
            entry["changed"] = changed
        if entry:
            result[category] = entry
    return result


def _invariant_hashes(entries: list[Any]) -> dict[str, str | None]:
    """Return each invariant's hash by name, ``None`` for an entry with no hash."""
    hashes: dict[str, str | None] = {}
    for entry in entries:
        if isinstance(entry, str):
            hashes[entry] = None
        else:
            hashes[entry["name"]] = entry.get("hash")
    return hashes


def _diff_handlers(
    left_handlers: dict[str, Any],
    right_handlers: dict[str, Any],
) -> dict[str, Any]:
    """Diff handler maps ({__type__: [method_names]})."""
    added: dict[str, Any] = {}
    removed: dict[str, Any] = {}
    changed: dict[str, Any] = {}

    left_keys = set(left_handlers.keys())
    right_keys = set(right_handlers.keys())

    for key in sorted(right_keys - left_keys):
        added[key] = right_handlers[key]

    for key in sorted(left_keys - right_keys):
        removed[key] = left_handlers[key]

    for key in sorted(left_keys & right_keys):
        if left_handlers[key] != right_handlers[key]:
            changed[key] = {
                "left": left_handlers[key],
                "right": right_handlers[key],
            }

    return _prune_empty({"added": added, "removed": removed, "changed": changed})


def _diff_method_edges(
    left_edges: dict[str, Any],
    right_edges: dict[str, Any],
) -> dict[str, Any]:
    """Diff ``method_edges`` maps ({method_name: {raises, invokes}}).

    Each method's edge value is compared whole, so a gained, lost or altered
    producer or consumer edge is reported once under that method.
    """
    added: dict[str, Any] = {}
    removed: dict[str, Any] = {}
    changed: dict[str, Any] = {}

    left_keys = set(left_edges.keys())
    right_keys = set(right_edges.keys())

    for key in sorted(right_keys - left_keys):
        added[key] = right_edges[key]

    for key in sorted(left_keys - right_keys):
        removed[key] = left_edges[key]

    for key in sorted(left_keys & right_keys):
        if left_edges[key] != right_edges[key]:
            changed[key] = {
                "left": left_edges[key],
                "right": right_edges[key],
            }

    return _prune_empty({"added": added, "removed": removed, "changed": changed})


# The element sections diffed by a dedicated differ, in output order. Every key
# here is also skipped by the scalar attribute diff in ``_diff_element``.
_ELEMENT_SECTION_DIFFERS: tuple[
    tuple[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]], ...
] = (
    ("fields", _diff_fields),
    ("options", _diff_flat_dict),
    ("invariants", _diff_invariants),
    ("handlers", _diff_handlers),  # command/event handlers, projectors
    ("apply_handlers", _diff_flat_dict),  # ES aggregates
    ("method_edges", _diff_method_edges),  # raise/invoke derivation
)


def _diff_element(
    left_el: dict[str, Any],
    right_el: dict[str, Any],
) -> dict[str, Any]:
    """Diff one domain element, such as an aggregate, an entity or a command."""
    delta: dict[str, Any] = {}

    for key, differ in _ELEMENT_SECTION_DIFFERS:
        section_diff = _diff_element_section(left_el, right_el, key, differ)
        if section_diff:
            delta[key] = section_diff

    skip = {key for key, _ in _ELEMENT_SECTION_DIFFERS} | {"subscription"}
    scalar_diff = _diff_flat_dict(left_el, right_el, skip_keys=skip)
    if scalar_diff.get("changed"):
        delta["attributes"] = scalar_diff

    return delta


def _diff_element_section(
    left_el: dict[str, Any],
    right_el: dict[str, Any],
    key: str,
    differ: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Return *differ*'s diff of section *key*, or ``{}`` when it is unchanged."""
    left_section = left_el.get(key, {})
    right_section = right_el.get(key, {})
    if left_section == right_section:
        return {}
    return differ(left_section, right_section)


_CLUSTER_SUBSECTIONS = (
    "entities",
    "value_objects",
    "commands",
    "events",
    "command_handlers",
    "event_handlers",
    "repositories",
    "database_models",
    "application_services",
)

_PROJECTION_SUBSECTIONS = ("database_models", "projectors", "queries", "query_handlers")

_FLOW_SUBSECTIONS = ("domain_services", "process_managers", "subscribers")


def _diff_cluster(
    left_cluster: dict[str, Any],
    right_cluster: dict[str, Any],
) -> dict[str, Any]:
    delta: dict[str, Any] = {}

    agg_diff = _diff_element(left_cluster["aggregate"], right_cluster["aggregate"])
    if agg_diff:
        delta["aggregate"] = agg_diff

    for section in _CLUSTER_SUBSECTIONS:
        left_sec = left_cluster.get(section, {})
        right_sec = right_cluster.get(section, {})
        if left_sec != right_sec:
            sec_diff = _diff_keyed_section(left_sec, right_sec, _diff_element)
            if sec_diff:
                delta[section] = sec_diff

    return delta


def _diff_projection_group(
    left_proj: dict[str, Any],
    right_proj: dict[str, Any],
) -> dict[str, Any]:
    delta: dict[str, Any] = {}

    proj_diff = _diff_element(
        left_proj.get("projection", {}),
        right_proj.get("projection", {}),
    )
    if proj_diff:
        delta["projection"] = proj_diff

    for section in _PROJECTION_SUBSECTIONS:
        left_sec = left_proj.get(section, {})
        right_sec = right_proj.get(section, {})
        if left_sec != right_sec:
            sec_diff = _diff_keyed_section(left_sec, right_sec, _diff_element)
            if sec_diff:
                delta[section] = sec_diff

    return delta


def _diff_flows(
    left_flows: dict[str, Any],
    right_flows: dict[str, Any],
) -> dict[str, Any]:
    delta: dict[str, Any] = {}

    for section in _FLOW_SUBSECTIONS:
        left_sec = left_flows.get(section, {})
        right_sec = right_flows.get(section, {})
        if left_sec != right_sec:
            sec_diff = _diff_keyed_section(left_sec, right_sec, _diff_element)
            if sec_diff:
                delta[section] = sec_diff

    return delta


def _check_current_version(current_version: object) -> None:
    if current_version is not None and not isinstance(current_version, str):
        raise ConfigurationError(
            f"current_version is {current_version!r}, which is not a string. "
            'Pass it as a string, such as "0.20".'
        )


def _check_deprecated(value: object, subject: str) -> None:
    """Raise ``ConfigurationError`` unless *value* is a valid ``deprecated`` block.

    ``None`` means not deprecated.
    """
    if value is None:
        return
    if not isinstance(value, Mapping):
        raise ConfigurationError(
            f"The `deprecated` value of {subject} is {value!r}, which is not an "
            'object. Write it as an object, such as {"since": "0.18"}.'
        )
    if "since" not in value:
        raise ConfigurationError(
            f"The `deprecated` value of {subject} has no `since` version. "
            'Add one as a string, such as "since": "0.18".'
        )
    _require_version_string("since", value["since"], subject)
    if value.get("removal") is not None:
        _require_version_string("removal", value["removal"], subject)


def _as_mapping(value: object) -> Mapping[str, Any]:
    """Return *value* when it is a mapping, else an empty one.

    The check looks only at ``deprecated`` blocks. A section or entry of any
    other shape goes to the diff unchecked.
    """
    return value if isinstance(value, Mapping) else {}


def _element_entries(ir: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Yield a label and the entry of each element in *ir*, published events too."""
    for event in _as_mapping(ir.get("contracts")).get("events") or []:
        if isinstance(event, Mapping):
            yield f"published event '{event.get('type') or event.get('fqn')}'", event

    entries: list[object] = []
    for cluster in _as_mapping(ir.get("clusters")).values():
        cluster = _as_mapping(cluster)
        entries.append(cluster.get("aggregate"))
        for section in _CLUSTER_SUBSECTIONS:
            entries.extend(_as_mapping(cluster.get(section)).values())
    for group in _as_mapping(ir.get("projections")).values():
        group = _as_mapping(group)
        entries.append(group.get("projection"))
        for section in _PROJECTION_SUBSECTIONS:
            entries.extend(_as_mapping(group.get(section)).values())
    entries.extend(_as_mapping(ir.get("value_objects")).values())
    flows = _as_mapping(ir.get("flows"))
    for section in _FLOW_SUBSECTIONS:
        entries.extend(_as_mapping(flows.get(section)).values())

    for entry in entries:
        if isinstance(entry, Mapping):
            yield f"{entry.get('element_type')} '{entry.get('fqn')}'", entry


def _check_deprecations(ir: Mapping[str, Any], side: str) -> None:
    """Raise ``ConfigurationError`` on a malformed ``deprecated`` block in *ir*.

    Every element and field is checked. The builder always writes a well-formed
    block, so a bad one comes from a hand-edited IR file. Checking every block
    before diffing refuses that file whatever else changed. A check run only on
    a removal would accept the file until that removal.
    """
    for label, entry in _element_entries(ir):
        where = f"{label} in the {side} IR"
        _check_deprecated(entry.get("deprecated"), where)
        for field_name, field_entry in _as_mapping(entry.get("fields")).items():
            _check_deprecated(
                _as_mapping(field_entry).get("deprecated"),
                f"field '{field_name}' of {where}",
            )


def _classify_removal(
    deprecated: Mapping[str, str] | None,
    current_version: str | None = None,
) -> Literal["expected_removal", "premature_removal", "unexpected_removal"]:
    """Classify a removal by its deprecation metadata.

    Expects *deprecated* and *current_version* to have passed
    :func:`_check_deprecations` and :func:`_check_current_version`.

    Returns:
        ``"expected_removal"`` (safe) for a deprecated entry when
        *current_version* has reached its ``removal`` version.
        ``"premature_removal"`` (breaking) for every other deprecated entry,
        including one with no ``removal`` version, a missing *current_version*
        and two versions that cannot be compared. ``"unexpected_removal"``
        (breaking) for an entry that was never deprecated.
    """
    if deprecated is None:
        return "unexpected_removal"

    removal = _removal_version(deprecated)
    # Consumers may not have migrated off an entry deprecated with no removal
    # version. Without a current version, nothing confirms that the removal is due.
    if removal is None or current_version is None:
        return "premature_removal"
    if _has_reached(current_version, removal):
        return "expected_removal"
    return "premature_removal"


def _removal_version(deprecated: Mapping[str, str]) -> str | None:
    """Return the ``removal`` version, or ``None`` when it is absent or blank."""
    return (deprecated.get("removal") or "").strip() or None


def _has_reached(current_version: str, removal: str) -> bool | None:
    """Return whether *current_version* is at or past *removal*.

    A missing segment counts as zero, so ``2.3`` equals ``2.3.0``. Returns
    ``None`` when the first segments that differ are not both numbers, as in
    ``v9`` and ``v10``, because text does not sort in release order.
    """
    pairs = zip_longest(
        parse_version_tuple(current_version), parse_version_tuple(removal), fillvalue=0
    )
    for current, target in pairs:
        if current == target:
            continue
        if isinstance(current, int) and isinstance(target, int):
            return current > target
        return None
    return True


def _deprecation_note(
    deprecated: Mapping[str, str] | None, current_version: str | None
) -> str:
    """Return the deprecation facts that end a breaking removal's message.

    Without a *current_version*, a removal that has a ``removal`` version also
    gets the option that supplies one. With one that cannot be compared with the
    ``removal`` version, it says so. An entry that was never deprecated gives an
    empty string.
    """
    if not deprecated:
        return ""
    since, removal = deprecated["since"], _removal_version(deprecated)
    if removal is None:
        return f" (deprecated since v{since}, no removal version set)"
    note = f" (deprecated since v{since}, scheduled for removal in v{removal})"
    if current_version is None:
        note += (
            ". Pass the version you are releasing with --current-version to "
            "check it against the removal version"
        )
    elif _has_reached(current_version, removal) is None:
        note += (
            f". The current version '{current_version}' cannot be compared with "
            f"'{removal}', because the first segments that differ are not both "
            "numbers"
        )
    return note


@dataclass
class _ContractChanges:
    """The change lists ``_diff_contracts`` collects, in report order."""

    breaking: list[dict[str, Any]] = field(default_factory=list)
    expected_removals: list[dict[str, Any]] = field(default_factory=list)
    renamed_fields: list[dict[str, Any]] = field(default_factory=list)


def _diff_contracts(
    left_contracts: dict[str, Any],
    right_contracts: dict[str, Any],
    rules: _VersionRules,
    current_version: str | None = None,
) -> dict[str, Any]:
    """Diff the contracts section and detect breaking changes.

    Contract entries use language-neutral keys: ``type`` (in place of
    ``__type__``), ``version``, ``fields`` and ``fqn``.

    Removals follow the deprecation rules of :func:`_classify_removal`.
    """
    left_events = left_contracts.get("events", [])
    right_events = right_contracts.get("events", [])

    left_by_fqn = {e["fqn"]: e for e in left_events}
    right_by_fqn = {e["fqn"]: e for e in right_events}

    left_fqns = set(left_by_fqn.keys())
    right_fqns = set(right_by_fqn.keys())

    added = [right_by_fqn[f] for f in sorted(right_fqns - left_fqns)]
    removed = [left_by_fqn[f] for f in sorted(left_fqns - right_fqns)]

    changes = _ContractChanges()

    for event in removed:
        _classify_removed_contract_event(event, current_version, changes)

    for event_fqn in sorted(left_fqns & right_fqns):
        _diff_contract_event(
            event_fqn,
            left_by_fqn[event_fqn],
            right_by_fqn[event_fqn],
            rules,
            current_version,
            changes,
        )

    result: dict[str, Any] = {}
    if added:
        result["added"] = added
    if removed:
        result["removed"] = removed
    if changes.breaking:
        result["breaking_changes"] = changes.breaking
    if changes.expected_removals:
        result["expected_removals"] = changes.expected_removals
    if changes.renamed_fields:
        result["renamed_fields"] = changes.renamed_fields

    return result


def _classify_removed_contract_event(
    event: dict[str, Any],
    current_version: str | None,
    changes: _ContractChanges,
) -> None:
    """Record a removed published event as an expected or a breaking removal."""
    event_label = event.get("type", event["fqn"])
    deprecated: Any = event.get("deprecated")
    classification = _classify_removal(deprecated, current_version)

    if classification == "expected_removal":
        changes.expected_removals.append(
            {
                "type": "contract_event_removed",
                "classification": "expected_removal",
                "event": event_label,
                "fqn": event["fqn"],
                "deprecated": deprecated,
                "message": (
                    f"Published event '{event_label}' was removed "
                    f"(deprecated since v{deprecated['since']}, "
                    f"removal expected in v{deprecated.get('removal', '?')})"
                ),
            }
        )
        return

    entry: dict[str, Any] = {
        "type": "contract_event_removed",
        "classification": classification,
        "event": event_label,
        "fqn": event["fqn"],
        "message": (
            f"Published event '{event_label}' was removed"
            f"{_deprecation_note(deprecated, current_version)}"
        ),
    }
    if deprecated:
        entry["deprecated"] = deprecated
    changes.breaking.append(entry)


def _diff_contract_event(
    event_fqn: str,
    left_evt: dict[str, Any],
    right_evt: dict[str, Any],
    rules: _VersionRules,
    current_version: str | None,
    changes: _ContractChanges,
) -> None:
    """Record the changes to a published event present on both sides."""
    left_type = left_evt.get("type", "")
    right_type = right_evt.get("type", "")
    if left_type != right_type:
        changes.breaking.append(
            {
                "type": "contract_type_changed",
                "fqn": event_fqn,
                "left": left_type,
                "right": right_type,
                "message": (
                    f"type changed for published event: '{left_type}' → '{right_type}'"
                ),
            }
        )

    left_fields = left_evt.get("fields", {})
    right_fields = right_evt.get("fields", {})
    removed_fields = set(left_fields.keys()) - set(right_fields.keys())

    # A surviving field can claim a removed field in `renamed_from`. The alias
    # resolves old payloads, so the pair is one rename. It is safe unless the
    # field's shape also changes in a breaking way.
    added_fields = {
        name: right_fields[name]
        for name in sorted(right_fields.keys() - left_fields.keys())
    }
    contract_renames = _detect_field_renames(added_fields, removed_fields)
    for old_name, new_name in contract_renames.items():
        new_field = right_fields[new_name]
        old_field = rules.left_field(left_fields[old_name], new_field)
        _classify_contract_rename(
            event_fqn, left_type, old_name, new_name, old_field, new_field, changes
        )
        pair = _FieldPair(old_name, new_name, old_field, new_field)
        _classify_contract_field_checks(event_fqn, left_type, pair, rules, changes)

    for field_name in sorted(left_fields.keys() & right_fields.keys()):
        new_field = right_fields[field_name]
        old_field = rules.left_field(left_fields[field_name], new_field)
        _classify_contract_field_change(
            event_fqn, left_type, field_name, old_field, new_field, changes
        )
        pair = _FieldPair(field_name, field_name, old_field, new_field)
        _classify_contract_field_checks(event_fqn, left_type, pair, rules, changes)

    renamed_new = set(contract_renames.values())
    for field_name, field_dict in added_fields.items():
        if field_name in renamed_new or not _is_breaking_addition(field_dict):
            continue
        changes.breaking.append(
            {
                "type": "contract_required_field_added",
                "fqn": event_fqn,
                "field": field_name,
                "message": (
                    f"Required field '{field_name}' added to published event "
                    f"'{left_type}' without a default value"
                ),
            }
        )

    for field_name in sorted(removed_fields):
        if field_name in contract_renames:
            continue
        _classify_contract_field_removal(
            event_fqn,
            left_type,
            field_name,
            left_fields[field_name].get("deprecated"),
            current_version,
            changes,
        )


def _rename_change_detail(
    change: str | None, old_field: dict[str, Any], new_field: dict[str, Any]
) -> str | None:
    """Describe a rename's breaking shape change, or ``None`` when it has none.

    The text follows "renamed to '<new>'" in the change message.
    """
    if change == "type":
        return f"with a type change from '{old_field.get('type')}' to '{new_field.get('type')}'"
    if change == "decimal_breaking":
        return f"with a Decimal shape change ({_decimal_shape_delta(old_field, new_field)})"
    if change == "content_type":
        return f"with a value type change {_content_type_delta(old_field, new_field)}"
    if change == "non_nullable":
        return f"and {_nullability_loss(old_field, new_field)}"
    return None


def _field_change_detail(
    change: str | None, old_field: dict[str, Any], new_field: dict[str, Any]
) -> str | None:
    """Describe a field's breaking shape change, or ``None`` when it has none.

    The text follows "Field '<name>'" in the change message. A widened Decimal
    is not breaking, so it gets ``None``.
    """
    if change == "type":
        return (
            f"type changed from '{_shape_type(old_field)}' "
            f"to '{_shape_type(new_field)}'"
        )
    if change == "decimal_breaking":
        return f"Decimal shape changed ({_decimal_shape_delta(old_field, new_field)})"
    if change == "content_type":
        return f"value type changed {_content_type_delta(old_field, new_field)}"
    if change == "non_nullable":
        return _nullability_loss(old_field, new_field)
    return None


def _nullability_loss(old_field: dict[str, Any], new_field: dict[str, Any]) -> str:
    if _drops_none(old_field, new_field, "nullable"):
        return "no longer accepts None"
    return "no longer accepts None as an item"


def _contract_shape_break(
    change: str | None, old_field: dict[str, Any], new_field: dict[str, Any]
) -> dict[str, Any]:
    """Return the ``type``, ``left`` and ``right`` keys of a field's contract entry."""
    if change != "non_nullable":
        return {
            "type": "contract_field_type_changed",
            "left": _shape_type(old_field),
            "right": _shape_type(new_field),
        }
    key = (
        "nullable"
        if _drops_none(old_field, new_field, "nullable")
        else "content_nullable"
    )
    return {
        "type": "contract_field_made_non_nullable",
        "left": old_field.get(key),
        "right": new_field.get(key),
    }


def _classify_contract_rename(
    event_fqn: str,
    left_type: str,
    old_name: str,
    new_name: str,
    old_field: dict[str, Any],
    new_field: dict[str, Any],
    changes: _ContractChanges,
) -> None:
    """Record a field rename as breaking when its shape changed, else as safe."""
    change = _field_change_kind(old_field, new_field)
    detail = _rename_change_detail(change, old_field, new_field)
    if detail is not None:
        changes.breaking.append(
            {
                **_contract_shape_break(change, old_field, new_field),
                "fqn": event_fqn,
                "field": old_name,
                "renamed_to": new_name,
                "message": (
                    f"Field '{old_name}' renamed to '{new_name}' {detail} "
                    f"in published event '{left_type}'"
                ),
            }
        )
        return

    changes.renamed_fields.append(
        {
            "type": "contract_field_renamed",
            "fqn": event_fqn,
            "field": old_name,
            "renamed_to": new_name,
            "message": (
                f"Field '{old_name}' renamed to '{new_name}' in "
                f"published event '{left_type}'"
            ),
        }
    )


def _classify_contract_field_change(
    event_fqn: str,
    left_type: str,
    field_name: str,
    old_field: dict[str, Any],
    new_field: dict[str, Any],
    changes: _ContractChanges,
) -> None:
    """Record a field present on both sides when its shape changed."""
    change = _field_change_kind(old_field, new_field)
    detail = _field_change_detail(change, old_field, new_field)
    if detail is None:
        return
    changes.breaking.append(
        {
            **_contract_shape_break(change, old_field, new_field),
            "fqn": event_fqn,
            "field": field_name,
            "message": (
                f"Field '{field_name}' {detail} in published event '{left_type}'"
            ),
        }
    )


@dataclass(frozen=True)
class _FieldPair:
    """One field on both sides, with its old entry read by ``_VersionRules.left_field``."""

    old_name: str
    new_name: str
    old: dict[str, Any]
    new: dict[str, Any]

    def changed_checks(self, rules: _VersionRules) -> list[FieldCheck]:
        """Return the field's stricter and looser checks, or none when its type changed.

        A check on the old type says nothing about the new one.
        """
        if _field_change_kind(self.old, self.new) == "type":
            return []
        return compare_field_checks(
            self.old, self.new, compare_validators=rules.compare_validators
        )

    def check_message(self, check: FieldCheck, place: str) -> str:
        """Say what *check* changes on the field. *place* names the element."""
        renamed = (
            f" (renamed from '{self.old_name}')"
            if self.old_name != self.new_name
            else ""
        )
        return (
            f"Field '{self.new_name}'{renamed} {check.detail} in {place}"
            f"{self._shared_type_note()}"
        )

    def _shared_type_note(self) -> str:
        old, new = self.old.get("shared_type"), self.new.get("shared_type")
        if old == new:
            return f" (shared type '{new}')" if new else ""
        if old and new:
            return f" (shared type changed from '{old}' to '{new}')"
        if new:
            return f" (now uses shared type '{new}')"
        return f" (no longer uses shared type '{old}')"


_STORED_DATA_FIX = "Stored data that breaks the new rule needs a data migration"
_PRE_INVARIANT_EFFECT = (
    "Stored data that breaks the new rule still loads, and its next change is refused"
)
_STORED_EVENT_FIX = (
    "Stored events that break the new rule need a data migration, which is an "
    "upcaster to a new `__version__`"
)
_STORED_FACT_EVENT_FIX = (
    "No upcaster can correct stored fact events, because their `__version__` cannot "
    "be raised. Keep the old rule while a handler or a projection rebuild still reads "
    "fact events that break the new one"
)


def _classify_contract_field_checks(
    event_fqn: str,
    left_type: str,
    pair: _FieldPair,
    rules: _VersionRules,
    changes: _ContractChanges,
) -> None:
    """Record each stricter check of a field as breaking. A looser one gets no entry."""
    for check in pair.changed_checks(rules):
        if not check.tightened:
            continue
        message = pair.check_message(check, f"published event '{left_type}'")
        changes.breaking.append(
            {
                "type": "contract_field_check_tightened",
                "fqn": event_fqn,
                "field": pair.new_name,
                "left": check.left,
                "right": check.right,
                "message": f"{message}. {_STORED_EVENT_FIX}",
            }
        )


def _classify_contract_field_removal(
    event_fqn: str,
    left_type: str,
    field_name: str,
    field_deprecated: Mapping[str, str] | None,
    current_version: str | None,
    changes: _ContractChanges,
) -> None:
    """Record a removed field as an expected or a breaking removal."""
    field_classification = _classify_removal(field_deprecated, current_version)

    if field_classification == "expected_removal":
        changes.expected_removals.append(
            {
                "type": "contract_field_removed",
                "classification": "expected_removal",
                "fqn": event_fqn,
                "field": field_name,
                "deprecated": field_deprecated,
                "message": (
                    f"Field '{field_name}' removed from published "
                    f"event '{left_type}' (expected removal)"
                ),
            }
        )
        return

    f_entry: dict[str, Any] = {
        "type": "contract_field_removed",
        "classification": field_classification,
        "fqn": event_fqn,
        "field": field_name,
        "message": (
            f"Field '{field_name}' removed from published event '{left_type}'"
            f"{_deprecation_note(field_deprecated, current_version)}"
        ),
    }
    if field_deprecated:
        f_entry["deprecated"] = field_deprecated
    changes.breaking.append(f_entry)


def _diff_diagnostics(
    left_diag: list[dict[str, Any]],
    right_diag: list[dict[str, Any]],
) -> dict[str, Any]:
    """Diff two diagnostic lists, matching entries on ``(code, element)``."""
    left_set = {(d["code"], d["element"]) for d in left_diag}
    right_set = {(d["code"], d["element"]) for d in right_diag}

    right_by_key = {(d["code"], d["element"]): d for d in right_diag}
    left_by_key = {(d["code"], d["element"]): d for d in left_diag}

    added = [right_by_key[k] for k in sorted(right_set - left_set)]
    resolved = [left_by_key[k] for k in sorted(left_set - right_set)]

    result: dict[str, Any] = {}
    if added:
        result["added"] = added
    if resolved:
        result["resolved"] = resolved

    return result


def _diff_domain(
    left_domain: dict[str, Any],
    right_domain: dict[str, Any],
) -> dict[str, Any]:
    return _diff_flat_dict(left_domain, right_domain)


def _count_changes(section: dict[str, Any]) -> dict[str, int]:
    return {
        "added": len(section.get("added", {})),
        "removed": len(section.get("removed", {})),
        "changed": len(section.get("changed", {})),
    }


def _build_summary(
    result: dict[str, Any],
    left: dict[str, Any],
    right: dict[str, Any],
) -> dict[str, Any]:
    total_added = 0
    total_removed = 0
    total_changed = 0

    for section_name in ("clusters", "projections", "value_objects", "shared_types"):
        counts = _count_changes(result.get(section_name, {}))
        total_added += counts["added"]
        total_removed += counts["removed"]
        total_changed += counts["changed"]

    flows = result.get("flows", {})
    for sub in ("domain_services", "process_managers", "subscribers"):
        counts = _count_changes(flows.get(sub, {}))
        total_added += counts["added"]
        total_removed += counts["removed"]
        total_changed += counts["changed"]

    has_breaking = bool(result.get("contracts", {}).get("breaking_changes", []))

    has_changes = (
        total_added > 0
        or total_removed > 0
        or total_changed > 0
        or bool(result.get("contracts", {}).get("added"))
        or bool(result.get("contracts", {}).get("removed"))
        or bool(result.get("diagnostics", {}))
        or bool(result.get("domain", {}).get("changed"))
        or bool(result.get("enrichers", {}).get("changed"))
    )

    return {
        "has_breaking_changes": has_breaking,
        "has_changes": has_changes,
        "left_checksum": left.get("checksum", ""),
        "right_checksum": right.get("checksum", ""),
        "counts": {
            "added": total_added,
            "changed": total_changed,
            "removed": total_removed,
        },
    }


def _prune_empty(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v}


_PERSISTED_CLUSTER_SUBSECTIONS: tuple[str, ...] = (
    "entities",
    "value_objects",
    "commands",
    "events",
    "database_models",
)

_SECTION_TO_ELEMENT_TYPE: dict[str, str] = {
    "entities": "ENTITY",
    "value_objects": "VALUE_OBJECT",
    "commands": "COMMAND",
    "events": "EVENT",
    "database_models": "DATABASE_MODEL",
}


@dataclass
class CompatibilityChange:
    """One entry in a compatibility report."""

    severity: str  # "breaking" or "safe"
    element_fqn: str
    change_type: str
    message: str
    # The upcaster coverage that makes a breaking entry safe, such as
    # "upcaster OrderPlaced v1->v3". A registered upcaster transforms the old
    # payloads. An added field that is safe but has no Avro default carries it too.
    mitigated_by: str | None = None
    # ``backward_safe`` and ``forward_safe`` override the Avro safety that
    # ``_AVRO_CHANGE_SAFETY`` gives the change type. ``None`` means the table
    # default applies. An entry whose safety depends on the field sets them. An
    # added field that the report calls safe sets ``backward_safe=False`` when
    # its Avro schema writes no default for it.
    backward_safe: bool | None = None
    forward_safe: bool | None = None
    # The field the entry is about. Only the change types about one field set
    # it: ``field_removed``, ``field_type_changed``, ``field_made_nullable``,
    # ``field_made_non_nullable`` and ``stored_name_changed`` (the old name, for
    # a rename), ``required_field_added``, ``reservation_removed``, and
    # ``field_check_tightened``, ``field_check_loosened`` and
    # ``field_validator_changed`` (the new name, for a rename). A
    # ``stored_name_changed`` about a table name leaves it ``None``, as does
    # every other change type, ``invariant_added``, ``invariant_changed`` and
    # ``invariant_removed`` included. A per-field mitigation uses it to match one
    # removal when an element removes several fields and reserves only some. The
    # text output uses it to match a report change to the published-contract
    # entry for the same field.
    field_name: str | None = None


# Avro compatibility safety per change type, as (backward_safe, forward_safe).
# BACKWARD means a new-schema reader decodes data written with the old schema.
# FORWARD means an old-schema reader decodes data written with the new schema.
# A change type absent from this table counts as fully incompatible. A change's
# own ``backward_safe`` or ``forward_safe`` override wins over the table when
# set.
_AVRO_CHANGE_SAFETY: dict[str, tuple[bool, bool]] = {
    "element_added": (True, True),
    "element_removed": (False, False),
    "optional_field_added": (True, True),
    "required_field_with_default_added": (True, True),
    "required_field_added": (False, True),
    # A new reader ignores a removed field. It reads a renamed field through the
    # emitted Avro ``aliases``, which hold the names in ``renamed_from``. A rename
    # found by its stored name alone has no alias and sets its backward safety.
    # Forward safety depends on the old field and is set per change. The table
    # default is False. A change with ``forward_safe`` unset then counts as
    # forward-incompatible.
    "field_removed": (True, False),
    "field_renamed": (True, False),
    "field_type_changed": (False, False),
    # Every old value fits a Decimal with wider precision, so the report calls
    # this safe. Avro resolves two ``decimal`` types only when precision and
    # scale both match, so its verdict differs from the report's.
    "field_precision_widened": (False, False),
    # Avro reads a plain type as a union with ``null``, and never the reverse.
    "field_made_nullable": (True, False),
    "field_made_non_nullable": (False, True),
    # An Avro schema names each field by its domain name. When an element's own
    # field gets a name the old IR does not have, and the report has no
    # ``field_renamed`` entry for it, the ``stored_name_changed`` entry sets both
    # values. For fields that swap names, the entry keeps this default.
    "stored_name_changed": (True, True),
    "type_string_changed": (False, False),
    # Visibility flips change the publication contract and leave the payload
    # bytes unchanged, so they are neutral for Avro decode. They remain breaking
    # in the report and still gate the exit code through ``is_breaking``. The
    # verdict and the gate are computed separately.
    "visibility_public_to_internal": (True, True),
    "visibility_internal_to_public": (True, True),
    # A replay hazard means an event-sourced aggregate can no longer be rebuilt
    # from its history. Each change type below moves the history's source or
    # drops its handler. None of them changes a payload's
    # bytes. Like a visibility flip, they are neutral for Avro decode and
    # breaking in the report.
    "event_sourcing_changed": (True, True),
    "stream_category_changed": (True, True),
    "identity_field_changed": (True, True),
    "apply_handler_removed": (True, True),
    "reservation_removed": (True, True),
    # A Protobuf field number is not part of an Avro schema, so moving one
    # leaves Avro bytes unchanged.
    "field_number_changed": (True, True),
    # An Avro schema holds no length, bound, pattern, choice, uniqueness,
    # validator or invariant.
    "field_check_tightened": (True, True),
    "field_check_loosened": (True, True),
    "field_validator_changed": (True, True),
    "invariant_added": (True, True),
    "invariant_changed": (True, True),
    "invariant_removed": (True, True),
}


def _change_avro_safety(change: CompatibilityChange) -> tuple[bool, bool]:
    """Return ``(backward_safe, forward_safe)`` for one change under Avro rules."""
    table_backward, table_forward = _AVRO_CHANGE_SAFETY.get(
        change.change_type, (False, False)
    )
    backward = table_backward if change.backward_safe is None else change.backward_safe
    forward = table_forward if change.forward_safe is None else change.forward_safe
    if change.mitigated_by is not None:
        # A registered upcaster transforms old payloads to the new shape at
        # read time, or an event-sourced aggregate's `reserved` declaration
        # drops the removed name at replay. Either way old data reaches the new
        # shape, so the change is backward-safe.
        backward = True
    return backward, forward


def _verdict_from_safety(backward: bool, forward: bool) -> AvroVerdict:
    if backward and forward:
        return "FULL"
    if backward:
        return "BACKWARD"
    if forward:
        return "FORWARD"
    return "NONE"


def _avro_verdict(changes: list[CompatibilityChange]) -> AvroVerdict:
    """Fold per-change Avro safety into one verdict.

    An empty change set is ``FULL``.
    """
    backward = all(_change_avro_safety(c)[0] for c in changes)
    forward = all(_change_avro_safety(c)[1] for c in changes)
    return _verdict_from_safety(backward, forward)


@dataclass
class CompatibilityReport:
    """Report of compatibility changes between two IR snapshots."""

    breaking_changes: list[CompatibilityChange] = field(default_factory=list)
    safe_changes: list[CompatibilityChange] = field(default_factory=list)
    # Fields whose Avro type or ``null`` branch differs from the one an older
    # Protean wrote, when neither list above reports the difference. They count
    # only toward the Avro verdicts.
    avro_type_changes: list[CompatibilityChange] = field(default_factory=list)

    @property
    def _avro_changes(self) -> list[CompatibilityChange]:
        return self.breaking_changes + self.safe_changes + self.avro_type_changes

    @property
    def is_breaking(self) -> bool:
        """Return whether the report holds a breaking change."""
        return bool(self.breaking_changes)

    @property
    def avro_verdict(self) -> AvroVerdict:
        """Return the domain-wide Avro compatibility verdict.

        The verdict is the intersection across all changes, breaking and safe
        alike, because a safe change such as a rename can still be
        forward-incompatible. It includes ``avro_type_changes``.
        :meth:`avro_verdicts_by_element` gives the verdict of each element.
        """
        return _avro_verdict(self._avro_changes)

    def avro_verdicts_by_element(self) -> dict[str, AvroVerdict]:
        """Return the Avro verdict for each element that changed, keyed by FQN.

        The domain-wide :attr:`avro_verdict` is the intersection of these. Avro
        compatibility is per subject. The breakdown shows which element carries a
        weaker verdict.
        """
        by_element: dict[str, list[CompatibilityChange]] = {}
        for change in self._avro_changes:
            by_element.setdefault(change.element_fqn, []).append(change)
        return {fqn: _avro_verdict(changes) for fqn, changes in by_element.items()}

    def avro_direction_breaks(
        self,
    ) -> list[tuple[Literal["BACKWARD", "FORWARD"], CompatibilityChange]]:
        """Return ``(direction, change)`` for each change that breaks a direction.

        A change unsafe in both directions yields two entries. Callers use the
        list to explain a non-``FULL`` verdict.
        """
        breaks: list[tuple[Literal["BACKWARD", "FORWARD"], CompatibilityChange]] = []
        for change in self._avro_changes:
            backward, forward = _change_avro_safety(change)
            if not backward:
                breaks.append(("BACKWARD", change))
            if not forward:
                breaks.append(("FORWARD", change))
        return breaks


def classify_changes(
    diff_result: dict[str, Any],
    left_ir: dict[str, Any],
    right_ir: dict[str, Any],
    current_version: str | None = None,
) -> CompatibilityReport:
    """Classify persisted-schema changes in a diff result as breaking or safe.

    Classifies the persisted elements in the ``clusters``, ``projections`` and
    ``value_objects`` sections of *diff_result*: aggregates, entities, value
    objects, commands, events, database models and projections. Handlers,
    repositories, application services and flows are not classified. The fields
    present on both sides, the stored names and the replay hazards of an
    event-sourced aggregate are read from *left_ir* and *right_ir*, because the
    diff cannot show a break that leaves an entry unchanged.

    The rules, and the deprecation, upcaster and ``reserved`` refinements that
    downgrade a break to safe, are listed in the compatibility reference
    (``docs/reference/compatibility/index.md``).

    Args:
        diff_result: The result of :func:`diff_ir` for *left_ir* and *right_ir*.
        left_ir: The old IR.
        right_ir: The new IR.
        current_version: The release version to compare deprecated removals
            against, as in :func:`diff_ir`. When the removal of an aggregate or
            a projection is expected, each persisted element removed with it is
            rated by its own ``deprecated`` block. A generated fact event gets
            no entry.

    Returns:
        A report with every classified change in ``breaking_changes`` or
        ``safe_changes``. A downgraded change carries ``mitigated_by``. When
        *left_ir* is older than schema v0.5.0 and *right_ir* is not,
        ``avro_type_changes`` holds each field whose Avro type or ``null``
        branch changed in a way that the other two lists do not report. When
        only *right_ir* is older, it holds each field whose own ``null`` branch,
        or that of its items or values, changed.

    Raises:
        ConfigurationError: A ``deprecated`` block in either IR is malformed,
            or *current_version* is not a string, as in :func:`diff_ir`. Also
            raised when the entry of a classified element in *left_ir* is not
            an object.
        ValueError: The shared types of either IR cannot be resolved, as in
            :func:`~protean.ir.shared_types.resolve_shared_types`.
    """
    _check_current_version(current_version)
    _check_deprecations(left_ir, "left")
    _check_deprecations(right_ir, "right")
    _check_classified_entries(left_ir)
    left_ir, right_ir = resolve_shared_types(left_ir), resolve_shared_types(right_ir)

    report = CompatibilityReport()

    comparison = _Comparison.of(left_ir, right_ir, current_version)
    _classify_clusters(diff_result.get("clusters", {}), report, comparison)
    _classify_projections(diff_result.get("projections", {}), report, comparison)
    _classify_section(
        diff_result.get("value_objects", {}),
        (left_ir.get("value_objects", {}), right_ir.get("value_objects", {})),
        "VALUE_OBJECT",
        report,
        comparison,
    )
    # Replay hazards come from the two IRs and never from the diff. They depend
    # on the aggregate's state on both sides, such as whether it is event-sourced
    # at all. They also depend on what moved.
    _classify_replay_hazards(report, left_ir, right_ir)
    _classify_field_number_changes(report, left_ir, right_ir)
    _rate_avro_types_of_older_ir(report, comparison)
    _rate_null_branches_against_older_ir(report, comparison)

    _apply_upcaster_mitigation(report, left_ir, right_ir)

    # An event-sourced aggregate can list a removed field in `reserved`. Replay
    # then drops assignments to that field and list calls that change it, so the
    # declaration migrates the old events.
    _apply_reserved_mitigation(report, left_ir, right_ir)

    return report


# The report change types that name the same break as each contract field entry.
_CONTRACT_TO_REPORT_CHANGE: dict[str, frozenset[str]] = {
    "contract_field_check_tightened": frozenset(
        {"field_check_tightened", "field_validator_changed"}
    ),
    "contract_field_made_non_nullable": frozenset({"field_made_non_nullable"}),
    "contract_field_type_changed": frozenset({"field_type_changed"}),
    "contract_required_field_added": frozenset({"required_field_added"}),
    "contract_field_removed": frozenset({"field_removed"}),
}


def breaking_change_messages(
    diff_result: dict[str, Any], report: CompatibilityReport | None = None
) -> list[str]:
    """List the message of every breaking change, each break once.

    Contract entries from *diff_result* come first. A change in *report* is
    left out when a contract entry names the same element, field and kind of
    change, because both lists see a field break on a published event and word
    it differently. The match is on those three parts, so two fields on one
    event, or one field name on two elements, each keep their own line.
    """
    contract_breaks = diff_result.get("contracts", {}).get("breaking_changes", [])
    messages: list[str] = [bc["message"] for bc in contract_breaks]
    if report is None:
        return messages

    seen = set(messages)
    contract_keys = {
        (bc.get("fqn"), bc.get("field"), change_type)
        for bc in contract_breaks
        for change_type in _CONTRACT_TO_REPORT_CHANGE.get(bc.get("type"), ())
    }
    messages += [
        change.message
        for change in report.breaking_changes
        if change.message not in seen
        and (change.element_fqn, change.field_name, change.change_type)
        not in contract_keys
    ]
    return messages


def _events_by_fqn(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    events: dict[str, dict[str, Any]] = {}
    for cluster in ir.get("clusters", {}).values():
        events.update(cluster.get("events", {}))
    return events


def _type_string_base(entry: dict[str, Any]) -> str:
    """Return the ``__type__`` string of *entry* without its version segment.

    ``"Ordering.OrderPlaced.v2"`` gives ``"Ordering.OrderPlaced"``. The runtime
    registers each upcaster chain under this key. ``TypeManager`` builds every
    chain's key as ``f"{domain.camel_case_name}.{event_name}"``
    (``domain/type_manager.py``). ``UpcasterChain`` looks up a stored message by
    the base of its own type string. An entry with no ``__type__`` gives ``""``.
    Two entries with no ``__type__`` compare equal, so the base comparison alone
    never rejects them.
    """
    return _VERSION_SUFFIX.sub("", str(entry.get("__type__") or ""))


# Change types that alter the payload shape or the values a field accepts. An
# upcaster can transform an old payload across them. An upcaster cannot cover a
# change that only comes with the version bump, such as a visibility flip or the
# removal of the element.
_UPCASTER_MITIGATABLE = frozenset(
    {
        "field_check_tightened",
        "field_made_non_nullable",
        "field_removed",
        "field_type_changed",
        "field_validator_changed",
        "required_field_added",
        "type_string_changed",
    }
)

# Added fields that the report calls safe. One with no Avro default is still not
# backward-safe, unless an upcaster supplies its value.
_SAFE_ADDITIONS = frozenset(
    {"optional_field_added", "required_field_with_default_added"}
)


def _apply_upcaster_mitigation(
    report: CompatibilityReport,
    left_ir: dict[str, Any],
    right_ir: dict[str, Any],
) -> None:
    """Downgrade a breaking event change to safe when an upcaster covers the bump.

    An upcaster chain covers the bump when it reaches the event's new
    ``__version__`` from every prior version. The chain then transforms stored
    old-version payloads to the new shape. The payload changes in that bump are
    then safe: field removals, type changes, dropped ``None`` values, stricter
    field checks, added or changed field validators, required-field additions
    and the ``__type__`` version-string bump. Only those change types are
    downgraded. An unrelated change such as a public-to-internal visibility flip
    stays breaking. Each downgraded change moves to ``safe_changes`` with
    ``mitigated_by`` set to the covering upcaster. An added field that is safe
    but has no Avro default gets the same ``mitigated_by``.
    """
    upcasters = right_ir.get("upcasters", {})
    if not upcasters or not report.breaking_changes:
        return

    left_events = _events_by_fqn(left_ir)
    right_events = _events_by_fqn(right_ir)

    mitigation: dict[str, str] = {}
    for event_fqn, right_entry in right_events.items():
        left_entry = left_events.get(event_fqn)
        if left_entry is None:
            continue
        citation = _upcaster_citation(left_entry, right_entry, upcasters)
        if citation is not None:
            mitigation[event_fqn] = citation

    if not mitigation:
        return

    for change in report.safe_changes:
        if change.change_type in _SAFE_ADDITIONS and change.backward_safe is False:
            change.mitigated_by = mitigation.get(change.element_fqn)
    _downgrade_mitigated(report, partial(_upcaster_mitigation_for, mitigation))
    for change in report.avro_type_changes:
        change.mitigated_by = _upcaster_mitigation_for(mitigation, change)


def _upcaster_mitigation_for(
    mitigation: Mapping[str, str], change: CompatibilityChange
) -> str | None:
    """Return the upcaster citation for *change*, or ``None`` to keep it breaking."""
    if change.change_type not in _UPCASTER_MITIGATABLE:
        return None
    return mitigation.get(change.element_fqn)


def _upcaster_citation(
    left_entry: dict[str, Any],
    right_entry: dict[str, Any],
    upcasters: dict[str, Any],
) -> str | None:
    """Name the upcaster chain that covers an event's version bump, if one does.

    Returns ``None`` when either ``__version__`` is not an int, when the
    version did not rise, when the chain misses a stored version, or when the
    type string's base moved.
    """
    left_v = left_entry.get("__version__")
    right_v = right_entry.get("__version__")
    if not isinstance(left_v, int) or not isinstance(right_v, int):
        return None
    if right_v <= left_v:
        return None
    # The IR keys upcasters by the event's class name, the `Name` in the
    # `Domain.Name` type string. `Domain.init()` makes that name unique among
    # the domain's events and commands from 0.19. A stored IR built by an
    # earlier version can hold the edges of two same-named events under one key.
    edges = [
        (e["from_version"], e["to_version"])
        for e in upcasters.get(right_entry.get("name", ""), [])
    ]
    # Every stored version has to reach right_v. The old IR's version is only
    # the newest payload in the store. The store still holds v1 payloads written
    # before an earlier bump. Take an event bumped from v2 to v3 whose v1->v2
    # edge was deleted. No upcaster can bring its stored v1 payloads to v3. The
    # upcaster does not make a change that comes with that bump safe. The build-time
    # ``UPCASTER_GAP`` diagnostic applies the same rule, so this check and the
    # diagnostic agree about the same domain.
    if missing_upcaster_source_versions(edges, right_v):
        return None
    # The chain is keyed by the type string's base (see `_type_string_base`).
    # Renaming the domain or the event class moves that base. A stored
    # ``Ordering.OrderPlaced.v1`` message then matches no chain and no class.
    # Upcasters registered under the new base do not change that.
    if _type_string_base(left_entry) != _type_string_base(right_entry):
        return None
    return f"upcaster {right_entry.get('name', '')} v{left_v}->v{right_v}"


def _downgrade_mitigated(
    report: CompatibilityReport,
    citation_for: Callable[[CompatibilityChange], str | None],
) -> None:
    """Move each breaking change *citation_for* cites to ``safe_changes``.

    A moved change gets ``severity="safe"`` and the citation as
    ``mitigated_by``. Both lists keep their relative order.
    """
    still_breaking: list[CompatibilityChange] = []
    for change in report.breaking_changes:
        citation = citation_for(change)
        if citation is None:
            still_breaking.append(change)
            continue
        change.severity = "safe"
        change.mitigated_by = citation
        report.safe_changes.append(change)
    report.breaking_changes = still_breaking


def _apply_reserved_mitigation(
    report: CompatibilityReport,
    left_ir: dict[str, Any],
    right_ir: dict[str, Any],
) -> None:
    """Downgrade a removed field an event-sourced aggregate declares reserved.

    Moves a ``field_removed`` change from ``breaking_changes`` to
    ``safe_changes``, with ``mitigated_by="reserved"``, when the aggregate is
    event-sourced in both snapshots and the removed name is in the new
    snapshot's ``reserved`` list. Only the aggregate's own field matches: a
    removal on a child entity or value object stays breaking, as do a type
    change and a newly required field.

    The safe rating assumes the retained ``@apply`` handlers only write the
    removed name. The IR cannot show a handler that reads it, so that case is
    not checked. The compatibility reference explains what the declaration does
    at replay.
    """
    if not report.breaking_changes:
        return

    left_clusters = left_ir.get("clusters", {})
    reserved_by_aggregate: dict[str, set[str]] = {}
    for fqn, right_cluster in right_ir.get("clusters", {}).items():
        left_cluster = left_clusters.get(fqn)
        if left_cluster is None:
            continue
        reserved = _reserved_names(left_cluster, right_cluster)
        if reserved:
            reserved_by_aggregate[fqn] = reserved

    if not reserved_by_aggregate:
        return

    _downgrade_mitigated(
        report, partial(_reserved_mitigation_for, reserved_by_aggregate)
    )


def _reserved_names(
    left_cluster: dict[str, Any], right_cluster: dict[str, Any]
) -> set[str]:
    """Return the names the aggregate reserves, or an empty set.

    The set is empty unless the aggregate is event-sourced in both snapshots.
    """
    left_agg = left_cluster.get("aggregate", {})
    right_agg = right_cluster.get("aggregate", {})
    left_es = bool(left_agg.get("options", {}).get("is_event_sourced"))
    right_es = bool(right_agg.get("options", {}).get("is_event_sourced"))
    if not (left_es and right_es):
        return set()
    return set(right_agg.get("options", {}).get("reserved") or [])


def _reserved_mitigation_for(
    reserved_by_aggregate: Mapping[str, set[str]], change: CompatibilityChange
) -> str | None:
    """Return ``"reserved"`` when *change* removes a reserved field, else ``None``."""
    reserved = reserved_by_aggregate.get(change.element_fqn)
    if (
        change.change_type == "field_removed"
        and reserved is not None
        and change.field_name in reserved
    ):
        return "reserved"
    return None


def _classify_replay_hazards(
    report: CompatibilityReport,
    left_ir: dict[str, Any],
    right_ir: dict[str, Any],
) -> None:
    """Flag the changes that stop an event-sourced aggregate being rebuilt.

    Appends one breaking change to *report* for each hazard on an aggregate
    present in both IRs, with the aggregate's FQN as ``element_fqn``:

    - ``event_sourcing_changed``: event sourcing turned on or off. The other
      checks are skipped for that aggregate.
    - ``stream_category_changed``: the stream category moved.
    - ``identity_field_changed``: the identity moved to another field.
    - ``apply_handler_removed``: an ``@apply`` handler was dropped, unless the
      same diff removed its event.
    - ``reservation_removed``: a name was dropped from ``reserved``. One change
      per name, with the name as ``field_name``.

    An aggregate that is classic on both sides gets none of these. The
    compatibility reference explains why each one stops a replay.
    """
    left_clusters = left_ir.get("clusters", {})
    # Events this diff dropped from the domain, read across every cluster: an
    # aggregate can apply an event that belongs to another aggregate's cluster.
    removed_events = set(_events_by_fqn(left_ir)) - set(_events_by_fqn(right_ir))
    for fqn, right_cluster in right_ir.get("clusters", {}).items():
        left_cluster = left_clusters.get(fqn)
        if left_cluster is None:
            # A newly added aggregate has no history to strand.
            continue
        report.breaking_changes.extend(
            _aggregate_replay_hazards(
                fqn,
                left_cluster.get("aggregate", {}),
                right_cluster.get("aggregate", {}),
                removed_events,
            )
        )


def _classify_field_number_changes(
    report: CompatibilityReport,
    left_ir: dict[str, Any],
    right_ir: dict[str, Any],
) -> None:
    """Flag an event whose Protobuf field numbers move within one version.

    Appends one breaking ``field_number_changed`` change for each event present
    in both IRs with the same ``__version__`` on both sides, when a field kept
    by name or by a declared ``renamed_from`` rename gets a different number.
    An event with a missing ``__version__`` on either side is skipped, and so
    is a fact event or other framework-generated event, whose version nobody
    can bump. Other element types are not checked.
    """
    left_events = _events_by_fqn(left_ir)
    for fqn, right_entry in _events_by_fqn(right_ir).items():
        left_entry = left_events.get(fqn)
        if (
            left_entry is None
            or _is_generated_event(right_entry)
            or not _same_event_version(left_entry, right_entry)
        ):
            continue
        moved = _moved_field_numbers(
            left_entry.get("fields", {}), right_entry.get("fields", {})
        )
        if moved:
            report.breaking_changes.append(
                CompatibilityChange(
                    severity="breaking",
                    element_fqn=fqn,
                    change_type="field_number_changed",
                    message=_field_number_message(
                        fqn, right_entry["__version__"], moved
                    ),
                )
            )


def _rate_avro_types_of_older_ir(
    report: CompatibilityReport, comparison: _Comparison
) -> None:
    """Rate each kept field by the Avro types in the older and the newer schema.

    ``_VersionRules`` reads an older field in the form the newer IR records, so
    the report can miss a changed Avro type, or hold a type change for a field
    whose Avro type stays the same. A reported ``field_type_changed`` gets its
    Avro safety from the two schemas. Any other field goes in
    ``avro_type_changes`` when its Avro type differs, or when its ``null`` branch
    differs and the report has no nullability change for it.
    """
    rules = comparison.rules
    if rules.left_records_stored_form or not rules.right_records_stored_form:
        return
    reported = {
        (change.element_fqn, change.field_name): change
        for change in report.breaking_changes
        if change.change_type == "field_type_changed"
    }
    nullability_rated = {
        (change.element_fqn, change.field_name)
        for change in [*report.breaking_changes, *report.safe_changes]
        if change.change_type in {"field_made_nullable", "field_made_non_nullable"}
    }
    for fqn, element_type, pair in _kept_field_pairs(comparison):
        old, new = pair.old, pair.new
        change = reported.get((fqn, pair.old_name))
        if change is None:
            if not _has_unrated_avro_change(
                old, new, nullability_rated=(fqn, pair.old_name) in nullability_rated
            ):
                continue
            change = _avro_type_change(
                fqn, element_type, pair, _avro_change_text(old, new)
            )
            report.avro_type_changes.append(change)
        change.backward_safe, change.forward_safe = _older_field_avro_safety(old, new)
        if pair.old_name != pair.new_name:
            # An old reader finds no field of the old name, so it needs a default.
            change.forward_safe = comparison.left_absence_is_readable(old)


def _rate_null_branches_against_older_ir(
    report: CompatibilityReport, comparison: _Comparison
) -> None:
    """List each kept field whose ``null`` branches differ from an older right IR's.

    The Avro generator reads an optional field of an older IR as one that accepts
    ``None``, and the items and values of a collection as refusing it. The comparison
    reports no ``None`` change against such an IR.
    """
    rules = comparison.rules
    if rules.right_records_stored_form or not rules.left_records_stored_form:
        return
    for fqn, element_type, pair in _kept_field_pairs(comparison):
        old_null, new_null = has_null_branch(pair.old), has_null_branch(pair.new)
        old_type, new_type = _avro_type(pair.old), _avro_type(pair.new)
        old_nulls = old_null, _split_item_null(old_type)[1]
        new_nulls = new_null, _split_item_null(new_type)[1]
        if old_nulls == new_nulls:
            continue
        text = _avro_types_text((old_type, old_null), (new_type, new_null))
        change = _avro_type_change(fqn, element_type, pair, text)
        # Any other difference in the type has its own entry.
        change.backward_safe = _null_branches_fit(old_nulls, new_nulls)
        change.forward_safe = _null_branches_fit(new_nulls, old_nulls)
        if pair.old_name != pair.new_name:
            change.forward_safe = comparison.left_absence_is_readable(pair.old)
        report.avro_type_changes.append(change)


def _kept_field_pairs(
    comparison: _Comparison,
) -> Iterator[tuple[str, str, _FieldPair]]:
    """Yield the element's FQN and type, and the pair, for each field on both sides."""
    for fqn, right in iter_data_elements(comparison.right_elements):
        new_fields = right["fields"]
        old_fields = comparison.left_elements.get(fqn, {}).get("fields", {})
        for old_name, new_name in _kept_fields(old_fields, new_fields).items():
            old, new = old_fields[old_name], new_fields[new_name]
            pair = _FieldPair(old_name, new_name, old, new)
            yield fqn, right["element_type"], pair


def _avro_type_change(
    fqn: str, element_type: str, pair: _FieldPair, types: str
) -> CompatibilityChange:
    """Return the entry that lists a kept field in ``avro_type_changes``."""
    return CompatibilityChange(
        severity="safe",
        element_fqn=fqn,
        change_type="field_type_changed",
        message=(
            f"Field '{pair.new_name}' Avro type changed from {types} in "
            f"{element_type} '{fqn}'"
        ),
        field_name=pair.new_name,
    )


def _has_unrated_avro_change(
    old: dict[str, Any], new: dict[str, Any], *, nullability_rated: bool
) -> bool:
    """Return whether the older and the newer Avro schema type a field differently.

    A difference that the report already rates does not count.
    """
    if not nullability_rated and _older_has_null_branch(old) != has_null_branch(new):
        return True
    # The report already rates a changed precision or scale.
    return old.get("type") != "Decimal" and _older_avro_type(old) != _avro_type(new)


def _older_has_null_branch(field: Mapping[str, Any]) -> bool:
    """Return whether the schema that Protean 0.18 wrote gives *field* a ``null`` branch."""
    return not _is_avro_required(field)


def _older_field_avro_safety(
    old: dict[str, Any], new: dict[str, Any]
) -> tuple[bool, bool]:
    """Return ``(backward_safe, forward_safe)`` for a field of an older IR and its newer form."""
    old_type, old_item_null = _split_item_null(_older_avro_type(old))
    new_type, new_item_null = _split_item_null(_avro_type(new))
    if old_type != new_type:
        return False, False
    old_nulls = _older_has_null_branch(old), old_item_null
    new_nulls = has_null_branch(new), new_item_null
    return (
        _null_branches_fit(old_nulls, new_nulls),
        _null_branches_fit(new_nulls, old_nulls),
    )


def _null_branches_fit(writer: tuple[bool, bool], reader: tuple[bool, bool]) -> bool:
    """Return whether the reader's schema has each ``null`` branch that the writer's has.

    Each side says whether the field, and then its items, have the branch.
    """
    return all(
        read or not written for written, read in zip(writer, reader, strict=True)
    )


def _split_item_null(avro_type: Any) -> tuple[Any, bool]:
    """Return a type without the ``null`` branch of its items or values, and whether it had one."""
    if isinstance(avro_type, dict):
        for key in ("items", "values"):
            if isinstance(avro_type.get(key), list):
                _, content = avro_type[key]
                return {**avro_type, key: content}, True
    return avro_type, False


def _kept_fields(left: dict[str, Any], right: dict[str, Any]) -> dict[str, str]:
    """Return ``{old_name: new_name}`` for each field kept by name or by a declared rename."""
    added = {n: f for n, f in right.items() if n not in left}
    removed = {n: f for n, f in left.items() if n not in right}
    return {n: n for n in left if n in right} | _detect_field_renames(added, removed)


def _avro_type(field: dict[str, Any]) -> Any:
    """Return the Avro type that decides whether a reader can decode the field.

    A reader ignores every logical type but ``decimal`` when it matches two types.
    The type leaves out the field's own ``null`` branch and keeps the one of its items.
    """
    # 0.18 listed no fields for a value object built from an entity, so the fields
    # that a newer entry carries are left out of the comparison.
    own = {key: value for key, value in field.items() if key != "fields"}
    return _without_logical_type(_field_to_avro_type(own, ElementScope(), set()))


def _without_logical_type(avro_type: Any) -> Any:
    if isinstance(avro_type, list):
        return [_without_logical_type(branch) for branch in avro_type]
    if not isinstance(avro_type, dict) or avro_type.get("logicalType") == "decimal":
        return avro_type
    if "logicalType" in avro_type:
        return avro_type["type"]
    return {
        key: _without_logical_type(value) if key in {"items", "values"} else value
        for key, value in avro_type.items()
    }


def _older_avro_type(field: dict[str, Any]) -> Any:
    """Return the ``_avro_type`` of a field in the schema that Protean 0.18 wrote."""
    if field.get("type") == "Auto" and field.get("increment"):
        return "long"
    if field.get("kind") == "dict":
        return {"type": "map", "values": "string"}
    # 0.18 wrote a datetime as a ``timestamp-millis`` long.
    if field.get("type") == "DateTime":
        return "long"
    if field.get("kind") == "list" and field.get("content_type") == "DateTime":
        return {"type": "array", "items": "long"}
    return _avro_type(field)


def _avro_change_text(old: dict[str, Any], new: dict[str, Any]) -> str:
    return _avro_types_text(
        (_older_avro_type(old), _older_has_null_branch(old)),
        (_avro_type(new), has_null_branch(new)),
    )


def _avro_types_text(old: tuple[Any, bool], new: tuple[Any, bool]) -> str:
    """Word a changed Avro type, with the ``null`` branch when only one side has it.

    Each side is the type without that branch, and whether the schema has it.
    """
    (old_type, old_null), (new_type, new_null) = old, new
    if old_null and not new_null:
        old_type = ["null", old_type]
    elif new_null and not old_null:
        new_type = ["null", new_type]
    return f"{_avro_type_text(old_type)} to {_avro_type_text(new_type)}"


def _avro_type_text(avro_type: Any) -> str:
    if isinstance(avro_type, dict | list):
        return f"'{json.dumps(avro_type)}'"
    return f"'{avro_type}'"


def _is_avro_required(field: Mapping[str, Any]) -> bool:
    """Return whether the schema that Protean 0.18 wrote treats *field* as required.

    Avro data can lack a required field only when the schema gives it a default.
    """
    return bool(field.get("required") or field.get("identifier"))


def _is_generated_event(entry: dict[str, Any]) -> bool:
    return bool(entry.get("is_fact_event") or entry.get("auto_generated"))


def _same_event_version(
    left_entry: dict[str, Any], right_entry: dict[str, Any]
) -> bool:
    left_v = left_entry.get("__version__")
    right_v = right_entry.get("__version__")
    return left_v is not None and right_v is not None and left_v == right_v


def _moved_field_numbers(
    left_fields: dict[str, dict[str, Any]],
    right_fields: dict[str, dict[str, Any]],
) -> list[tuple[str, str, int, int]]:
    """List ``(new_name, old_name, old_number, new_number)`` for each moved field.

    A right field matches the left field of the same name, or each left field
    its ``renamed_from`` names when that field is gone from the right, so one
    field can appear once per old name it replaces. The list is ordered by the
    new number.
    """
    left_numbers = field_numbers(left_fields)
    right_numbers = field_numbers(right_fields)
    added = {n: f for n, f in right_fields.items() if n not in left_fields}
    removed = [n for n in left_fields if n not in right_fields]
    pairs = [(n, n) for n in right_fields if n in left_fields]
    pairs.extend(
        (new, old) for old, new in _detect_field_renames(added, removed).items()
    )
    moved = [
        (new, old, left_numbers[old], right_numbers[new])
        for new, old in pairs
        if left_numbers[old] != right_numbers[new]
    ]
    return sorted(moved, key=lambda m: (m[3], m[2]))


def _field_number_message(
    fqn: str, version: object, moved: list[tuple[str, str, int, int]]
) -> str:
    """Word a ``field_number_changed`` change, naming each moved field."""
    listing = ", ".join(
        f"{new} (from {old}) {old_no} -> {new_no}"
        if new != old
        else f"{new} {old_no} -> {new_no}"
        for new, old, old_no, new_no in moved
    )
    return (
        f"Protobuf field numbers changed in event '{fqn}' within version "
        f"{version}: {listing}. Bump `__version__` and register an upcaster for "
        "the old version, which may return the payload unchanged"
    )


def _aggregate_replay_hazards(
    fqn: str,
    left_aggregate: dict[str, Any],
    right_aggregate: dict[str, Any],
    removed_events: set[str],
) -> list[CompatibilityChange]:
    """Return the replay hazards of one aggregate present in both IRs."""
    left_options = left_aggregate.get("options", {})
    right_options = right_aggregate.get("options", {})
    left_es = bool(left_options.get("is_event_sourced"))
    right_es = bool(right_options.get("is_event_sourced"))
    if not left_es and not right_es:
        # Classic on both sides: it is a table, and its field changes are
        # already classified. Nothing here applies.
        return []

    if left_es != right_es:
        direction = (
            "classic to event-sourced" if right_es else "event-sourced to classic"
        )
        # The checks below need an event-sourced aggregate on both sides. A
        # change of storage mode leaves no like-for-like stream to compare. The
        # ``event_sourcing_changed`` entry already reports that the rebuild is
        # broken.
        return [
            CompatibilityChange(
                severity="breaking",
                element_fqn=fqn,
                change_type="event_sourcing_changed",
                message=(
                    f"AGGREGATE '{fqn}' changed from {direction}; "
                    f"existing state cannot be read the new way"
                ),
            )
        ]

    return [
        *_stream_hazards(fqn, left_aggregate, right_aggregate),
        *_apply_handler_hazards(fqn, left_aggregate, right_aggregate, removed_events),
        *_reservation_hazards(fqn, left_options, right_options),
    ]


def _stream_hazards(
    fqn: str, left_aggregate: dict[str, Any], right_aggregate: dict[str, Any]
) -> list[CompatibilityChange]:
    """Return the stream category and identity field changes, in that order."""
    hazards: list[CompatibilityChange] = []
    left_category = left_aggregate.get("options", {}).get("stream_category")
    right_category = right_aggregate.get("options", {}).get("stream_category")
    if left_category != right_category:
        hazards.append(
            CompatibilityChange(
                severity="breaking",
                element_fqn=fqn,
                change_type="stream_category_changed",
                message=(
                    f"Stream category changed for AGGREGATE '{fqn}': "
                    f"'{left_category}' → '{right_category}'; existing "
                    f"events stay under the old category"
                ),
            )
        )

    left_identity = left_aggregate.get("identity_field")
    right_identity = right_aggregate.get("identity_field")
    if left_identity != right_identity:
        hazards.append(
            CompatibilityChange(
                severity="breaking",
                element_fqn=fqn,
                change_type="identity_field_changed",
                message=(
                    f"Identity field changed for AGGREGATE '{fqn}': "
                    f"'{left_identity}' → '{right_identity}'; existing "
                    f"events are keyed by the old field's value"
                ),
            )
        )
    return hazards


def _apply_handler_hazards(
    fqn: str,
    left_aggregate: dict[str, Any],
    right_aggregate: dict[str, Any],
    removed_events: set[str],
) -> list[CompatibilityChange]:
    """Return one change per dropped ``@apply`` handler, in the old IR's order."""
    right_apply_handlers = right_aggregate.get("apply_handlers", {})
    # The list skips a handler whose event this diff deleted. The
    # `element_removed` entry on that event covers the deletion of the class and
    # its `@apply` method as one change, and a second entry would report it
    # twice. That entry is safe when the event's removal is expected, although
    # a stored event of that type can still stop the rebuild. The compatibility
    # reference states that limit. The list reports every other dropped handler.
    # That includes a handler for an event that neither snapshot registers. No
    # other check reports that case.
    return [
        CompatibilityChange(
            severity="breaking",
            element_fqn=fqn,
            change_type="apply_handler_removed",
            message=(
                f"AGGREGATE '{fqn}' dropped its @apply handler for "
                f"'{event_fqn}'; stored events of that type stop "
                f"the rebuild"
            ),
        )
        for event_fqn in left_aggregate.get("apply_handlers", {})
        if event_fqn not in right_apply_handlers and event_fqn not in removed_events
    ]


def _reservation_hazards(
    fqn: str, left_options: dict[str, Any], right_options: dict[str, Any]
) -> list[CompatibilityChange]:
    """Return one change per name dropped from ``reserved``, sorted by name."""
    # A name dropped from `reserved` takes back the field removal that
    # declaration earned. Reported per name, so an aggregate that drops one
    # reservation and keeps another names the one it dropped.
    left_reserved = set(left_options.get("reserved") or ())
    right_reserved = set(right_options.get("reserved") or ())
    return [
        CompatibilityChange(
            severity="breaking",
            element_fqn=fqn,
            change_type="reservation_removed",
            message=(
                f"AGGREGATE '{fqn}' no longer reserves '{name}'; replay "
                f"stops dropping an assignment to that name or a list call "
                f"that changes it, which a retained @apply handler for a "
                f"retired event can still make"
            ),
            field_name=name,
        )
        for name in sorted(left_reserved - right_reserved)
    ]


@dataclass(frozen=True)
class _Comparison:
    """What classifying an element needs besides its two entries."""

    rules: _VersionRules
    current_version: str | None
    left_clusters: dict[str, Any]
    right_clusters: dict[str, Any]
    left_projections: dict[str, Any]
    right_projections: dict[str, Any]
    left_models: dict[str, dict[str, Any]]
    right_models: dict[str, dict[str, Any]]
    left_value_objects: dict[str, Any]
    right_value_objects: dict[str, Any]
    # The elements as the schema generators read them.
    left_elements: ElementScope
    right_elements: ElementScope
    # The FQN of every persisted element in the right IR.
    right_fqns: frozenset[str]

    @classmethod
    def of(
        cls,
        left_ir: dict[str, Any],
        right_ir: dict[str, Any],
        current_version: str | None,
    ) -> Self:
        """Return the comparison of two IRs."""
        return cls(
            rules=_VersionRules.between(left_ir, right_ir),
            current_version=current_version,
            left_clusters=left_ir.get("clusters", {}),
            right_clusters=right_ir.get("clusters", {}),
            left_projections=left_ir.get("projections", {}),
            right_projections=right_ir.get("projections", {}),
            left_models=_models_by_element(left_ir),
            right_models=_models_by_element(right_ir),
            left_value_objects=_value_objects_by_fqn(left_ir),
            right_value_objects=_value_objects_by_fqn(right_ir),
            left_elements=ElementScope(_build_schema_elements(left_ir)),
            right_elements=ElementScope(_build_schema_elements(right_ir)),
            right_fqns=_persisted_fqns(right_ir),
        )

    def left_absence_is_readable(self, field: Mapping[str, Any]) -> bool:
        """Return whether a reader on the left Avro schema can decode data that lacks *field*.

        Pass the field as the left IR records it. ``_VersionRules.left_field`` can
        give it the right field's ``nullable``, which hides the default that the
        left schema has.
        """
        # The schema that Protean 0.18 wrote gives every optional field the
        # default ``null``.
        if not self.rules.left_records_stored_form and not _is_avro_required(field):
            return True
        return has_emittable_default(field, self.left_elements)

    def right_absence_is_readable(self, field: Mapping[str, Any]) -> bool:
        """Return whether a reader on the right Avro schema can decode data that lacks *field*."""
        if not self.rules.right_records_stored_form:
            field = with_nullable(field)
        return has_emittable_default(field, self.right_elements)

    def stored_names(
        self, fqn: str, left: dict[str, Any], right: dict[str, Any]
    ) -> StoredNameDiff | None:
        """Compare the stored names of a saved element, when both IRs record them."""
        if not self.rules.compare_stored_names:
            return None
        return compare_stored_names(
            StoredElement(left, self.left_models.get(fqn, {}), self.left_value_objects),
            StoredElement(
                right, self.right_models.get(fqn, {}), self.right_value_objects
            ),
        )


def _persisted_fqns(ir: dict[str, Any]) -> frozenset[str]:
    fqns = {*ir.get("clusters", {}), *ir.get("projections", {})}
    fqns.update(ir.get("value_objects", {}))
    for cluster in ir.get("clusters", {}).values():
        for section in _PERSISTED_CLUSTER_SUBSECTIONS:
            fqns.update(cluster.get(section, {}))
    for group in ir.get("projections", {}).values():
        fqns.update(group.get("database_models", {}))
    return frozenset(fqns)


def _check_classified_entries(left_ir: Mapping[str, Any]) -> None:
    """Raise ``ConfigurationError`` unless every classified element's entry is an object.

    Only a hand-edited IR file holds any other entry. The check covers the whole
    IR, because building the comparison and comparing stored names read entries
    before their removal is rated.
    """
    entries: list[tuple[str, str, object]] = []
    for fqn, cluster in _as_mapping(left_ir.get("clusters")).items():
        cluster = _as_mapping(cluster)
        entries.append(("AGGREGATE", fqn, cluster.get("aggregate", {})))
        for section in _PERSISTED_CLUSTER_SUBSECTIONS:
            element_type = _SECTION_TO_ELEMENT_TYPE[section]
            for child_fqn, entry in _as_mapping(cluster.get(section)).items():
                entries.append((element_type, child_fqn, entry))
    for fqn, group in _as_mapping(left_ir.get("projections")).items():
        group = _as_mapping(group)
        entries.append(("PROJECTION", fqn, group.get("projection", {})))
        for child_fqn, entry in _as_mapping(group.get("database_models")).items():
            entries.append(("DATABASE_MODEL", child_fqn, entry))
    for fqn, entry in _as_mapping(left_ir.get("value_objects")).items():
        entries.append(("VALUE_OBJECT", fqn, entry))

    for element_type, fqn, entry in entries:
        if not isinstance(entry, Mapping):
            raise ConfigurationError(
                f"The entry of {element_type} '{fqn}' in the left IR is {entry!r}, "
                "which is not an object."
            )


def _models_by_element(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the database models of each element, keyed by the element's FQN.

    A model that records no ``element`` is left out, and so is an entry that is
    not an object.
    """
    models: dict[str, dict[str, Any]] = {}
    for section in ("clusters", "projections"):
        for group in ir.get(section, {}).values():
            for fqn, model in group.get("database_models", {}).items():
                element = _as_mapping(model).get("element")
                if element is not None:
                    models.setdefault(element, {})[fqn] = model
    return models


def _value_objects_by_fqn(ir: dict[str, Any]) -> dict[str, Any]:
    value_objects = dict(ir.get("value_objects", {}))
    for cluster in ir.get("clusters", {}).values():
        value_objects.update(cluster.get("value_objects", {}))
    return value_objects


def _is_event_sourced(cluster: dict[str, Any]) -> bool:
    options = cluster.get("aggregate", {}).get("options", {})
    return bool(options.get("is_event_sourced"))


def _classify_clusters(
    clusters_diff: dict[str, Any], report: CompatibilityReport, comparison: _Comparison
) -> None:
    expected = _classify_added_and_removed(
        clusters_diff,
        {f: c.get("aggregate", {}) for f, c in comparison.left_clusters.items()},
        "AGGREGATE",
        report,
        comparison,
    )
    for fqn in expected:
        cluster = comparison.left_clusters[fqn]
        for section in _PERSISTED_CLUSTER_SUBSECTIONS:
            _classify_removed_children(
                cluster.get(section, {}),
                _SECTION_TO_ELEMENT_TYPE[section],
                report,
                comparison,
            )

    changed = clusters_diff.get("changed", {})
    for fqn in sorted(comparison.left_clusters.keys() & comparison.right_clusters):
        delta = changed.get(fqn, {})
        left = _with_fact_event_deprecations(
            comparison.rules.left_cluster(comparison.left_clusters[fqn]),
            comparison.left_elements,
        )
        right = comparison.right_clusters[fqn]
        # An event-sourced aggregate saves events, so no stored name applies.
        saved = not (_is_event_sourced(left) or _is_event_sourced(right))
        _classify_element(
            delta.get("aggregate", {}),
            (left.get("aggregate", {}), right.get("aggregate", {})),
            _Subject(fqn, "AGGREGATE", saved),
            report,
            comparison,
        )
        for section in _PERSISTED_CLUSTER_SUBSECTIONS:
            _classify_section(
                delta.get(section, {}),
                (left.get(section, {}), right.get(section, {})),
                _SECTION_TO_ELEMENT_TYPE[section],
                report,
                comparison,
                saved=saved and section == "entities",
            )


def _with_fact_event_deprecations(
    cluster: dict[str, Any], elements: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    """Return *cluster* with field deprecations on its generated fact event.

    The IR records ``deprecated`` on the field of the aggregate, entity or value
    object, and leaves it off the generated fact event's copy. Nobody can declare
    it on that copy. *elements* holds the left IR's elements by FQN.
    """
    declared = cluster.get("aggregate", {}).get("fields", {})
    events = {
        fqn: {
            **event,
            "fields": _with_deprecations(event.get("fields", {}), declared, elements),
        }
        if event.get("is_fact_event") and event.get("auto_generated")
        else event
        for fqn, event in cluster.get("events", {}).items()
    }
    return {**cluster, "events": events}


def _with_deprecations(
    copied: Mapping[str, dict[str, Any]],
    declared: Mapping[str, dict[str, Any]],
    elements: Mapping[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return the *copied* fields with the ``deprecated`` of each *declared* field.

    A copied field that carries the fields of a child entity or a value object
    gets the deprecations that class declares, at every depth.
    """
    fields = {}
    for name, entry in copied.items():
        source = declared.get(name, {})
        if source.get("deprecated"):
            entry = {**entry, "deprecated": source["deprecated"]}
        carried = carried_fields(entry)
        if carried is not None:
            held = elements.get(source.get("target", ""), {}).get("fields", {})
            entry = {**entry, "fields": _with_deprecations(carried, held, elements)}
        fields[name] = entry
    return fields


def _classify_section(
    section_diff: dict[str, Any],
    entries: tuple[dict[str, Any], dict[str, Any]],
    element_type: str,
    report: CompatibilityReport,
    comparison: _Comparison,
    *,
    saved: bool = False,
) -> None:
    """Classify the added, removed and common elements of one section.

    *entries* holds the section in the left and the right IR. *saved* states
    whether a repository saves the section's elements as records.
    """
    left, right = entries
    _classify_added_and_removed(section_diff, left, element_type, report, comparison)
    changed = section_diff.get("changed", {})
    for fqn in sorted(left.keys() & right.keys()):
        _classify_element(
            changed.get(fqn, {}),
            (left[fqn], right[fqn]),
            _Subject(
                fqn,
                element_type,
                saved,
                is_fact_event=right[fqn].get("is_fact_event", False),
            ),
            report,
            comparison,
        )


def _classify_added_and_removed(
    section_diff: dict[str, Any],
    left_entries: Mapping[str, dict[str, Any]],
    element_type: str,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> list[str]:
    """Record each added element as safe, then rate each removed one.

    *left_entries* holds the elements of the section in the left IR. Returns the
    FQN of each element whose removal is expected.
    """
    for fqn in section_diff.get("added", {}):
        report.safe_changes.append(
            CompatibilityChange(
                severity="safe",
                element_fqn=fqn,
                change_type="element_added",
                message=f"{element_type} '{fqn}' was added",
            )
        )

    expected = []
    for fqn in section_diff.get("removed", {}):
        change = _element_removal_change(
            fqn, left_entries.get(fqn, {}), element_type, comparison
        )
        _record_change(report, change)
        if change.severity == "safe":
            expected.append(fqn)
    return expected


def _classify_removed_children(
    children: Mapping[str, dict[str, Any]],
    element_type: str,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Rate each element that went with a parent whose removal is expected.

    A generated event gets no entry, because nobody can deprecate it.
    """
    for fqn, entry in sorted(children.items()):
        if not entry.get("auto_generated"):
            _record_change(
                report, _element_removal_change(fqn, entry, element_type, comparison)
            )


def _element_removal_change(
    fqn: str,
    entry: Mapping[str, Any],
    element_type: str,
    comparison: _Comparison,
) -> CompatibilityChange:
    """Rate an element that left its section by its deprecation status.

    An element that the right IR still holds in another section is breaking at
    every version, because it was moved and ``deprecated`` covers only a removal.
    """
    deprecated: Any = entry.get("deprecated")
    current_version = comparison.current_version
    moved = fqn in comparison.right_fqns
    expected = (
        not moved
        and _classify_removal(deprecated, current_version) == "expected_removal"
    )
    if moved:
        note = " from its place in the IR, and the new IR holds it in another place"
    elif expected:
        note = f" (expected removal, deprecated since v{deprecated['since']})"
    else:
        note = _deprecation_note(deprecated, current_version)
    return CompatibilityChange(
        severity="safe" if expected else "breaking",
        element_fqn=fqn,
        change_type="element_removed",
        message=f"{element_type} '{fqn}' was removed{note}",
    )


def _classify_projections(
    projections_diff: dict[str, Any],
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    expected = _classify_added_and_removed(
        projections_diff,
        {f: g.get("projection", {}) for f, g in comparison.left_projections.items()},
        "PROJECTION",
        report,
        comparison,
    )
    for fqn in expected:
        _classify_removed_children(
            comparison.left_projections[fqn].get("database_models", {}),
            "DATABASE_MODEL",
            report,
            comparison,
        )

    changed = projections_diff.get("changed", {})
    for fqn in sorted(
        comparison.left_projections.keys() & comparison.right_projections
    ):
        delta = changed.get(fqn, {})
        left = comparison.left_projections[fqn]
        right = comparison.right_projections[fqn]
        _classify_element(
            delta.get("projection", {}),
            (left.get("projection", {}), right.get("projection", {})),
            _Subject(fqn, "PROJECTION", saved=True),
            report,
            comparison,
        )
        _classify_section(
            delta.get("database_models", {}),
            (left.get("database_models", {}), right.get("database_models", {})),
            "DATABASE_MODEL",
            report,
            comparison,
        )


@dataclass(frozen=True)
class _Subject:
    """The element a change is about."""

    fqn: str
    element_type: str
    # Whether a repository saves the element as a record.
    saved: bool
    is_fact_event: bool = False

    @property
    def stored_data_fix(self) -> str:
        """Return what to do about stored data that breaks a stricter field check."""
        if self.is_fact_event:
            return _STORED_FACT_EVENT_FIX
        return _STORED_EVENT_FIX if self.element_type == "EVENT" else _STORED_DATA_FIX


def _classify_element(
    element_delta: dict[str, Any],
    entries: tuple[dict[str, Any], dict[str, Any]],
    subject: _Subject,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Classify an element present on both sides, from its entry in each IR."""
    left, right = entries
    stored = (
        comparison.stored_names(subject.fqn, left, right) if subject.saved else None
    )
    _classify_field_changes(
        (left.get("fields", {}), right.get("fields", {})),
        subject,
        stored,
        report,
        comparison,
    )
    if stored is not None:
        _classify_stored_names(stored, subject, report, comparison)
        for attribute in stored.attribute_changes:
            change = _attribute_change(attribute, stored, subject, comparison)
            if change is not None:
                _record_change(report, change)
            _classify_attribute_checks(attribute, subject, report, comparison)
    _classify_invariants(element_delta.get("invariants", {}), subject, report)
    _classify_attribute_changes(
        element_delta.get("attributes", {}), subject.fqn, report
    )


def _detect_field_renames(
    added: dict[str, Any],
    removed: Collection[str],
) -> dict[str, str]:
    """Return ``{old_name: new_name}`` for declared renames in a fields diff.

    When an added field's ``renamed_from`` names a removed field, the pair
    counts as one rename. The alias resolves old stored payloads. Each removed
    name is claimed by at most one rename.
    """
    renames: dict[str, str] = {}
    for new_name, field_dict in added.items():
        for old_name in field_dict.get("renamed_from") or []:
            if old_name in removed and old_name not in renames:
                renames[old_name] = new_name
    return renames


def _classify_field_changes(
    fields: tuple[dict[str, Any], dict[str, Any]],
    subject: _Subject,
    stored: StoredNameDiff | None,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Classify the renamed, added, removed and common fields of one element."""
    left_fields, right_fields = fields
    fqn, element_type = subject.fqn, subject.element_type
    added = {n: right_fields[n] for n in sorted(right_fields.keys() - left_fields)}
    removed = {n: left_fields[n] for n in sorted(left_fields.keys() - right_fields)}
    renames = _classify_renamed_fields(
        added, removed, subject, stored, report, comparison
    )

    renamed_new = set(renames.values())
    for field_name, field_dict in added.items():
        if field_name in renamed_new:
            continue
        _record_change(
            report,
            _field_addition_change(
                field_name, field_dict, fqn, element_type, comparison
            ),
        )

    for field_name, field_dict in removed.items():
        if field_name in renames:
            continue
        _record_change(
            report,
            _field_removal_change(
                field_name,
                field_dict,
                fqn,
                element_type,
                comparison,
            ),
        )

    _classify_common_fields(fields, subject, stored, report, comparison)


def _classify_renamed_fields(
    added: dict[str, Any],
    removed: dict[str, Any],
    subject: _Subject,
    stored: StoredNameDiff | None,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> dict[str, str]:
    """Classify each renamed field, and return the renames as ``{old_name: new_name}``."""
    # The alias covers old payloads, so a declared rename on a message is safe.
    # A saved record is read by its stored name, so ``stored`` decides there.
    # The classifier skips the removal and the addition that the diff holds for
    # the old and new names. The classifier rates the renamed pair with
    # ``_field_change_kind``, as it rates a field that keeps its name. So a rename
    # can still give a breaking entry for a changed type.
    if stored is None:
        renames = _detect_field_renames(added, removed)
    else:
        renames = {old: rename.new_name for old, rename in stored.renames.items()}
    for old_name, new_name in renames.items():
        new_field = added[new_name]
        old_field = comparison.rules.left_field(removed[old_name], new_field)
        if stored is not None and stored.renames[old_name].stored:
            _classify_stored_rename(
                stored.renames[old_name],
                old_field,
                new_field,
                subject,
                report,
                comparison,
            )
        else:
            _classify_field_rename(
                old_name,
                new_name,
                old_field,
                new_field,
                subject.fqn,
                subject.element_type,
                report,
                forward_safe=comparison.left_absence_is_readable(removed[old_name]),
            )
        pair = _FieldPair(old_name, new_name, old_field, new_field)
        _classify_field_checks(pair, subject, report, comparison)
        _classify_carried_fields(pair, subject, report, comparison)
    return renames


def _classify_common_fields(
    fields: tuple[dict[str, Any], dict[str, Any]],
    subject: _Subject,
    stored: StoredNameDiff | None,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Classify the fields whose name is on both sides."""
    left_fields, right_fields = fields
    # Fields that swap names hold each other's data, so the check of one name
    # compares unrelated data. ``attribute_changes`` pairs them by their data.
    swapped = {
        change.taken_over_by
        for change in (stored.attribute_changes if stored else ())
        if change.taken_over_by is not None
    }
    for field_name in sorted(left_fields.keys() & right_fields.keys()):
        new_field = right_fields[field_name]
        old_field = comparison.rules.left_field(left_fields[field_name], new_field)
        change = _field_shape_change(
            field_name, old_field, new_field, subject.fqn, subject.element_type
        )
        if change is not None:
            _record_change(report, change)
        if field_name not in swapped:
            pair = _FieldPair(field_name, field_name, old_field, new_field)
            _classify_field_checks(pair, subject, report, comparison)
            _classify_carried_fields(pair, subject, report, comparison)


def _classify_carried_fields(
    pair: _FieldPair,
    subject: _Subject,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Classify the fields of a value object that has no IR entry of its own.

    The changes go on the element that holds it, under a path such as
    ``items.quantity``. When only one side carries the fields, the other side's come
    from the registered value object, and a side without either gives no entry.
    """
    if carried_fields(pair.old) is None and carried_fields(pair.new) is None:
        return
    if _field_change_kind(pair.old, pair.new) == "type":
        return
    old = _held_fields(pair.old, comparison.left_elements)
    new = _held_fields(pair.new, comparison.right_elements)
    if old is None or new is None:
        return
    fields = _under_path(pair.new_name, old), _under_path(pair.new_name, new)
    inside = replace(
        comparison,
        left_elements=comparison.left_elements.enter(pair.old),
        right_elements=comparison.right_elements.enter(pair.new),
    )
    _classify_field_changes(fields, subject, None, report, inside)


def _held_fields(
    holder: Mapping[str, Any], elements: Mapping[str, dict[str, Any]]
) -> Mapping[str, Any] | None:
    """Return the fields of the value object that a field entry holds, or ``None`` when the IR lists none."""
    carried = carried_fields(holder)
    if carried is not None:
        return carried
    return elements.get(holder.get("target", ""), {}).get("fields")


def _under_path(
    path: str, fields: Mapping[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Return *fields* with *path* before each name, the names in ``renamed_from`` included."""
    placed = {}
    for name, entry in fields.items():
        old_names = [f"{path}.{old}" for old in entry.get("renamed_from") or []]
        renamed = {**entry, "renamed_from": old_names} if old_names else entry
        placed[f"{path}.{name}"] = renamed
    return placed


# A projection is left out because it is rebuilt from events.
_CHECKED_ELEMENT_TYPES = frozenset({"AGGREGATE", "ENTITY", "VALUE_OBJECT", "EVENT"})

_INVARIANT_ELEMENT_TYPES = frozenset({"AGGREGATE", "ENTITY", "VALUE_OBJECT"})


def _classify_field_checks(
    pair: _FieldPair,
    subject: _Subject,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Record each stricter check of a field as breaking, and each looser one as safe.

    An element type outside ``_CHECKED_ELEMENT_TYPES`` gets no entry.
    """
    if subject.element_type not in _CHECKED_ELEMENT_TYPES:
        return
    for check in pair.changed_checks(comparison.rules):
        message = pair.check_message(check, f"{subject.element_type} '{subject.fqn}'")
        _record_change(
            report,
            CompatibilityChange(
                severity="breaking" if check.tightened else "safe",
                element_fqn=subject.fqn,
                change_type=_check_change_type(check),
                message=f"{message}. {subject.stored_data_fix}"
                if check.tightened
                else message,
                field_name=pair.new_name,
            ),
        )


def _check_change_type(check: FieldCheck) -> str:
    if not check.tightened:
        return "field_check_loosened"
    return "field_validator_changed" if check.is_validator else "field_check_tightened"


def _classify_attribute_checks(
    attribute: AttributeChange,
    subject: _Subject,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Rate the checks of an attribute that both sides record."""
    if attribute.old is None or attribute.new is None or attribute.new_path is None:
        return
    pair = _FieldPair(
        attribute.path, attribute.new_path, dict(attribute.old), dict(attribute.new)
    )
    _classify_field_checks(pair, subject, report, comparison)


def _classify_invariants(
    invariants_delta: dict[str, Any], subject: _Subject, report: CompatibilityReport
) -> None:
    """Record each added or changed invariant as breaking, and each removed one as safe.

    An element type outside ``_INVARIANT_ELEMENT_TYPES`` gets no entry.
    """
    if subject.element_type not in _INVARIANT_ELEMENT_TYPES:
        return
    for category, delta in invariants_delta.items():
        for kind in _INVARIANT_VERBS:
            for name in delta.get(kind, ()):
                _record_change(report, _invariant_change(name, category, kind, subject))


_INVARIANT_VERBS = {
    "added": "was added to",
    "changed": "changed in",
    "removed": "was removed from",
}


def _invariant_change(
    name: str, category: str, kind: str, subject: _Subject
) -> CompatibilityChange:
    """Return the entry of one added, changed or removed invariant."""
    is_safe = kind == "removed"
    message = (
        f"Invariant '{name}' ({category}) {_INVARIANT_VERBS[kind]} "
        f"{subject.element_type} '{subject.fqn}'"
    )
    advice = "" if is_safe else _invariant_advice(category, subject)
    return CompatibilityChange(
        severity="safe" if is_safe else "breaking",
        element_fqn=subject.fqn,
        change_type=f"invariant_{kind}",
        message=f"{message}. {advice}" if advice else message,
    )


def _invariant_advice(category: str, subject: _Subject) -> str:
    """Return what an added or changed invariant means for stored data.

    The text is empty for a ``pre`` invariant of a value object, which never runs.
    """
    if category == "post":
        return _STORED_DATA_FIX
    return "" if subject.element_type == "VALUE_OBJECT" else _PRE_INVARIANT_EFFECT


def _classify_stored_rename(
    rename: StoredRename,
    old_field: dict[str, Any],
    new_field: dict[str, Any],
    subject: _Subject,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Record the rename of a saved field, and beside it a change of the field's shape.

    ``_classify_stored_names`` records each stored name the rename changes.
    """
    if rename.kept:
        report.safe_changes.append(_kept_rename_change(rename, subject, comparison))
    shape = _field_shape_change(
        rename.old_name,
        old_field,
        new_field,
        subject.fqn,
        subject.element_type,
        renamed=True,
    )
    if shape is not None:
        _record_change(report, shape)


def _kept_rename_change(
    rename: StoredRename, subject: _Subject, comparison: _Comparison
) -> CompatibilityChange:
    """Return the safe entry of a rename that keeps the stored name."""
    return CompatibilityChange(
        severity="safe",
        element_fqn=subject.fqn,
        change_type="field_renamed",
        message=(
            f"Field '{rename.old_name}' renamed to '{rename.new_name}' in "
            f"{subject.element_type} '{subject.fqn}' (its stored name is unchanged)"
        ),
        backward_safe=_rename_backward_safe(rename, comparison),
        forward_safe=comparison.left_absence_is_readable(rename.old_field),
    )


def _rename_backward_safe(rename: StoredRename, comparison: _Comparison) -> bool:
    """Return whether an Avro reader on the new schema can decode old data.

    The emitted schema holds an alias only for a declared rename. A new reader
    fills any other new name from its default.
    """
    return rename.declared or comparison.right_absence_is_readable(rename.new_field)


def _rename_that_moved(
    stored: StoredNameDiff, change: StoredNameChange | AttributeChange
) -> StoredRename | None:
    """Return the rename that gives *change*, unless it is ``kept``."""
    rename = stored.renames.get(change.rename or "")
    return None if rename is None or rename.kept else rename


def _classify_stored_names(
    stored: StoredNameDiff,
    subject: _Subject,
    report: CompatibilityReport,
    comparison: _Comparison,
) -> None:
    """Record each changed stored name, and each value object attribute that keeps its own."""
    for rename in stored.attribute_renames:
        report.safe_changes.append(_kept_rename_change(rename, subject, comparison))
    for change in stored.changes:
        message = f"{change.detail} in {subject.element_type} '{subject.fqn}'"
        if change.model is not None:
            message += f" under database model '{change.model}'"
        # A rename that is not ``kept`` has no ``field_renamed`` entry, so this
        # entry carries the rename's Avro safety.
        moved = _rename_that_moved(stored, change)
        report.breaking_changes.append(
            CompatibilityChange(
                severity="breaking",
                element_fqn=subject.fqn,
                change_type="stored_name_changed",
                message=message,
                field_name=change.field_name,
                backward_safe=_rename_backward_safe(moved, comparison)
                if moved
                else None,
                forward_safe=(
                    comparison.left_absence_is_readable(moved.old_field)
                    if moved
                    else None
                ),
            )
        )


def _attribute_change(
    attribute: AttributeChange,
    stored: StoredNameDiff,
    subject: _Subject,
    comparison: _Comparison,
) -> CompatibilityChange | None:
    """Rate one attribute change as a field of its own is rated."""
    path, fqn, element_type = attribute.path, subject.fqn, subject.element_type
    old = None if attribute.old is None else dict(attribute.old)
    new = None if attribute.new is None else dict(attribute.new)
    if new is not None:
        if old is None:
            return _field_addition_change(path, new, fqn, element_type, comparison)
        change = _field_shape_change(path, old, new, fqn, element_type)
        if change is None or attribute.taken_over_by is None:
            return change
        renamed = f"{change.message} (renamed to '{attribute.taken_over_by}')"
        return replace(change, message=renamed)
    removal = _field_removal_change(path, old or {}, fqn, element_type, comparison)
    moved = _rename_that_moved(stored, attribute)
    if moved is None:
        return removal
    # The rename has no ``field_renamed`` entry, so the removal carries its Avro safety.
    return replace(
        removal,
        backward_safe=_rename_backward_safe(moved, comparison),
        forward_safe=removal.forward_safe
        and comparison.left_absence_is_readable(moved.old_field),
    )


def _record_change(report: CompatibilityReport, change: CompatibilityChange) -> None:
    """Append *change* to the breaking or the safe list of *report*, by severity."""
    if change.severity == "breaking":
        report.breaking_changes.append(change)
    else:
        report.safe_changes.append(change)


def _classify_field_rename(
    old_name: str,
    new_name: str,
    old_field: dict[str, Any],
    new_field: dict[str, Any],
    fqn: str,
    element_type: str,
    report: CompatibilityReport,
    *,
    forward_safe: bool,
) -> None:
    """Record a declared rename as breaking when its shape changed, else as safe.

    *forward_safe* states whether an old Avro reader can fill the absent old name.
    """
    change = _field_change_kind(old_field, new_field)
    detail = _rename_change_detail(change, old_field, new_field)
    if detail is not None:
        report.breaking_changes.append(
            CompatibilityChange(
                severity="breaking",
                element_fqn=fqn,
                change_type=_shape_break_type(change),
                message=(
                    f"Field '{old_name}' renamed to '{new_name}' {detail} "
                    f"in {element_type} '{fqn}'"
                ),
                field_name=old_name,
                # ``_AVRO_CHANGE_SAFETY`` rates the change of shape alone. An old
                # reader also has to fill the absent old name.
                forward_safe=None if forward_safe else False,
            )
        )
        return

    report.safe_changes.append(
        CompatibilityChange(
            severity="safe",
            element_fqn=fqn,
            change_type="field_renamed",
            message=(
                f"Field '{old_name}' renamed to '{new_name}' in {element_type} '{fqn}'"
            ),
            # The rename is backward-safe through the emitted Avro ``aliases``.
            forward_safe=forward_safe,
        )
    )
    if change == "decimal_widened":
        report.safe_changes.append(
            _precision_widened_change(new_name, old_field, new_field, fqn, element_type)
        )
    elif change == "nullable":
        report.safe_changes.append(_made_nullable_change(old_name, fqn, element_type))


def _field_addition_change(
    field_name: str,
    field_dict: dict[str, Any],
    fqn: str,
    element_type: str,
    comparison: _Comparison,
) -> CompatibilityChange:
    """Rate an added field: breaking when required with no default, else safe."""
    if _is_breaking_addition(field_dict):
        return CompatibilityChange(
            severity="breaking",
            element_fqn=fqn,
            change_type="required_field_added",
            message=(
                f"Required field '{field_name}' added to {element_type} "
                f"'{fqn}' without a default value"
            ),
            field_name=field_name,
        )
    # When the Avro schema gives the field no default, a new reader has no value
    # for old data that lacks the field.
    backward_safe = comparison.right_absence_is_readable(field_dict)
    if field_dict.get("required", False):
        return CompatibilityChange(
            severity="safe",
            element_fqn=fqn,
            change_type="required_field_with_default_added",
            message=(
                f"Required field '{field_name}' added to {element_type} "
                f"'{fqn}' with a default value"
            ),
            backward_safe=backward_safe,
        )
    return CompatibilityChange(
        severity="safe",
        element_fqn=fqn,
        change_type="optional_field_added",
        message=f"Optional field '{field_name}' added to {element_type} '{fqn}'",
        backward_safe=backward_safe,
    )


def _field_removal_change(
    field_name: str,
    old_field: dict[str, Any],
    fqn: str,
    element_type: str,
    comparison: _Comparison,
) -> CompatibilityChange:
    """Rate a removed field by its deprecation status."""
    # A field deprecated and past its removal version is a safe, expected
    # removal. This applies to every persisted element, including internal and
    # event-sourced events.
    deprecated: Any = old_field.get("deprecated")
    classification = _classify_removal(deprecated, comparison.current_version)
    forward_safe = comparison.left_absence_is_readable(old_field)
    if classification == "expected_removal":
        return CompatibilityChange(
            severity="safe",
            element_fqn=fqn,
            change_type="field_removed",
            message=(
                f"Field '{field_name}' removed from {element_type} '{fqn}' "
                f"(expected removal, deprecated since "
                f"v{deprecated['since']})"
            ),
            field_name=field_name,
            forward_safe=forward_safe,
        )

    # Past this point the removal is premature or unexpected, so it is breaking.
    return CompatibilityChange(
        severity="breaking",
        element_fqn=fqn,
        change_type="field_removed",
        message=(
            f"Field '{field_name}' removed from {element_type} '{fqn}'"
            f"{_deprecation_note(deprecated, comparison.current_version)}"
        ),
        field_name=field_name,
        forward_safe=forward_safe,
    )


def _field_shape_change(
    field_name: str,
    left: dict[str, Any],
    right: dict[str, Any],
    fqn: str,
    element_type: str,
    *,
    renamed: bool = False,
) -> CompatibilityChange | None:
    """Rate what a field holds on each side.

    Returns a breaking change, a safe change for a widened Decimal or a field
    that starts to accept ``None``, or ``None`` when the report needs no entry.
    *renamed* states that the new schema has no field of the old name.
    """
    change = _field_change_kind(left, right)
    if change == "decimal_widened":
        return _precision_widened_change(field_name, left, right, fqn, element_type)
    if change == "nullable":
        return _made_nullable_change(field_name, fqn, element_type)
    detail = _field_change_detail(change, left, right)
    if detail is None:
        return None
    return CompatibilityChange(
        severity="breaking",
        element_fqn=fqn,
        change_type=_shape_break_type(change),
        message=f"Field '{field_name}' {detail} in {element_type} '{fqn}'",
        field_name=field_name,
        # After a rename, an old reader never reads the new field's values.
        forward_safe=False if not renamed and _adds_none(left, right) else None,
    )


def _shape_break_type(change: str | None) -> str:
    """Return the change type that reports a breaking result of ``_field_change_kind``."""
    if change == "non_nullable":
        return "field_made_non_nullable"
    return "field_type_changed"


def _made_nullable_change(
    field_name: str, fqn: str, element_type: str
) -> CompatibilityChange:
    return CompatibilityChange(
        severity="safe",
        element_fqn=fqn,
        change_type="field_made_nullable",
        message=f"Field '{field_name}' now accepts None in {element_type} '{fqn}'",
        field_name=field_name,
        forward_safe=False,
    )


def _field_change_kind(left: dict[str, Any], right: dict[str, Any]) -> str | None:
    """Classify how a field changed between two field dicts.

    Returns ``"type"`` when the ``type`` differs, ``"content_type"`` when a
    collection field's item or value type is added, changed or removed,
    ``"decimal_breaking"`` or ``"decimal_widened"`` when only a Decimal
    field's precision or scale differs (see ``_classify_decimal_shape``),
    ``"non_nullable"`` or ``"nullable"`` when only what accepts ``None`` differs
    (see ``_classify_nullability``), and ``None`` otherwise. Both the
    compatibility report and the published-contract check call this, so they
    agree on which field changes break old payloads. Both pass the left field
    through ``_VersionRules.left_field`` first.
    """
    if _shape_type(left) != _shape_type(right):
        return "type"
    # A reader still on the old value type can reject rows written under the
    # new one, so every value type difference breaks, widening included. The
    # Avro and Protobuf schemas write only ``content_type``, so a reorder that
    # changes ``content_type`` breaks too, with the same set of types.
    if left.get("content_type") != right.get("content_type") or (
        _value_types(left) != _value_types(right)
    ):
        return "content_type"
    shape = _classify_decimal_shape(left, right)
    if shape is None:
        return _classify_nullability(left, right)
    return "decimal_widened" if shape == "widened" else "decimal_breaking"


def _value_types(field: dict[str, Any]) -> set[str]:
    """Return the name of every type the field's items or values can hold.

    A field that records none gives ``{"None"}``.
    """
    return {str(t) for t in field.get("content_types") or [field.get("content_type")]}


_NULLABILITY_KEYS = ("nullable", "content_nullable")


def _drops_none(left: dict[str, Any], right: dict[str, Any], key: str) -> bool:
    return bool(left.get(key)) and not right.get(key)


def _adds_none(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Return whether the field, or its items or values, start to accept ``None``.

    An old Avro reader of a field that keeps its name then fails on new data, also
    when the other of the two stops accepting ``None``.
    """
    return any(_drops_none(right, left, key) for key in _NULLABILITY_KEYS)


def _classify_nullability(left: dict[str, Any], right: dict[str, Any]) -> str | None:
    """Compare ``nullable`` and ``content_nullable`` of two field dicts.

    Returns ``"non_nullable"`` when either key is dropped, else ``"nullable"``
    when either is added, else ``None``. A ``@computed`` field on the right
    gives ``None``, because its column accepts ``None`` and a load ignores the
    stored value.
    """
    if right.get("computed"):
        return None
    if any(_drops_none(left, right, key) for key in _NULLABILITY_KEYS):
        return "non_nullable"
    return "nullable" if _adds_none(left, right) else None


_VALUE_OBJECT_COLLECTION_TYPES = {
    "value_object_list": "List",
    "value_object_set": "Set",
    "value_object_dict": "Dict",
}

# Kinds whose entries carry no ``type``. The kind names the shape instead.
_UNTYPED_KINDS = frozenset({"value_object", "has_one", "has_many", "reference"})


def _shape_type(field: dict[str, Any]) -> Any:
    """Return the field's IR ``type``, the collection type of a value-object kind, or the kind of an untyped entry."""
    kind = field.get("kind", "")
    # A dict that gains a value-object value moves from ``standard``/``Dict`` to
    # ``value_object_dict``. Both store a dict, so only the value type changed.
    if kind in _VALUE_OBJECT_COLLECTION_TYPES:
        return _VALUE_OBJECT_COLLECTION_TYPES[kind]
    if kind in _UNTYPED_KINDS:
        return kind
    return field.get("type")


def _is_breaking_addition(field: dict[str, Any]) -> bool:
    return bool(field.get("required", False)) and "default" not in field


def _classify_decimal_shape(left: dict[str, Any], right: dict[str, Any]) -> str | None:
    """Compare the ``precision`` and ``scale`` of two Decimal field dicts.

    Returns ``None`` when both match, ``"widened"`` when every old value still
    fits the new field (precision raised or removed, scale unchanged), and
    ``"breaking"`` otherwise: a scale change, or precision lowered or added.
    """
    left_precision, right_precision = left.get("precision"), right.get("precision")
    if left_precision == right_precision and left.get("scale") == right.get("scale"):
        return None
    if left.get("scale") != right.get("scale") or left_precision is None:
        return "breaking"
    if right_precision is None or right_precision > left_precision:
        return "widened"
    return "breaking"


def _decimal_shape_delta(left: dict[str, Any], right: dict[str, Any]) -> str:
    """Describe how ``precision`` and ``scale`` differ: ``precision from 10 to 19``."""

    def shown(value: Any) -> str:
        return "unset" if value is None else str(value)

    return ", ".join(
        f"{key} from {shown(left.get(key))} to {shown(right.get(key))}"
        for key in ("precision", "scale")
        if left.get(key) != right.get(key)
    )


def _content_type_delta(left: dict[str, Any], right: dict[str, Any]) -> str:
    """Describe how the value types differ: ``from 'Integer | String' to 'Integer'``.

    Each side names its ``content_type`` first and its other types in sorted
    order. A side with no ``content_type`` reads ``unset``.
    """

    def shown(field: dict[str, Any]) -> str:
        first = field.get("content_type")
        if first is None:
            return "unset"
        return " | ".join([str(first), *sorted(_value_types(field) - {str(first)})])

    return f"from '{shown(left)}' to '{shown(right)}'"


def _precision_widened_change(
    field_name: str,
    left: dict[str, Any],
    right: dict[str, Any],
    fqn: str,
    element_type: str,
) -> CompatibilityChange:
    return CompatibilityChange(
        severity="safe",
        element_fqn=fqn,
        change_type="field_precision_widened",
        message=(
            f"Field '{field_name}' precision widened "
            f"({_decimal_shape_delta(left, right)}) in {element_type} '{fqn}'"
        ),
    )


def _classify_attribute_changes(
    attrs_diff: dict[str, Any],
    fqn: str,
    report: CompatibilityReport,
) -> None:
    changed = attrs_diff.get("changed", {})

    if "__type__" in changed:
        type_change = changed["__type__"]
        left_type = type_change.get("left")
        right_type = type_change.get("right")
        report.breaking_changes.append(
            CompatibilityChange(
                severity="breaking",
                element_fqn=fqn,
                change_type="type_string_changed",
                message=(
                    f"Type string changed for '{fqn}': '{left_type}' → '{right_type}'"
                ),
            )
        )

    if "published" in changed:
        pub_change = changed["published"]
        left_published = pub_change.get("left")
        right_published = pub_change.get("right")
        if left_published and not right_published:
            report.breaking_changes.append(
                CompatibilityChange(
                    severity="breaking",
                    element_fqn=fqn,
                    change_type="visibility_public_to_internal",
                    message=f"'{fqn}' changed from public to internal (breaking change)",
                )
            )
        elif not left_published and right_published:
            report.safe_changes.append(
                CompatibilityChange(
                    severity="safe",
                    element_fqn=fqn,
                    change_type="visibility_internal_to_public",
                    message=f"'{fqn}' changed from internal to public",
                )
            )
