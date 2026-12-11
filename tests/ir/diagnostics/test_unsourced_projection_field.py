"""Test the rule against the sample domain in :mod:`tests.ir.support.unsourced_projection_domain.catalog`.

The rule reads projector method bodies through the static analysis in
``protean.ir.analysis``, which needs real, importable source.
"""

from pathlib import Path

import pytest

from protean import Domain
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.support import unsourced_projection_domain as _pkg
from tests.ir.support.unsourced_projection_domain import catalog, remote

CORPUS_ROOT = str(Path(_pkg.__file__).parent)


def _flagged(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "UNSOURCED_PROJECTION_FIELD"]


def _fields_for(ir: dict, projection: type) -> list[str]:
    element = fqn(projection)
    return [d["field"] for d in _flagged(ir) if d["element"] == element]


@pytest.fixture(scope="module")
def flagged_ir() -> dict:
    """Return the IR of every corpus projection and its projectors, built once per module."""
    domain = Domain(name="UnsourcedProjectionField", root_path=CORPUS_ROOT)
    domain.register(catalog.Thing)
    domain.register(catalog.ThingHappened, part_of=catalog.Thing)
    domain.register(catalog.OtherHappened, part_of=catalog.Thing)
    for projection in (
        catalog.PartialProjection,
        catalog.FullProjection,
        catalog.GuardProjection,
        catalog.DynamicProjection,
        catalog.IdentityOnlyProjection,
        catalog.MultiProjection,
        catalog.CompleteProjection,
        catalog.ReceiverProjection,
        catalog.DeleteProjection,
        catalog.BulkProjection,
        catalog.HelperProjection,
        catalog.UnrelatedProjection,
        catalog.NoSourceProjection,
        catalog.SelfHelperProjection,
        catalog.StaticHelperProjection,
        catalog.TemplateProjection,
        remote.RemoteProjection,
    ):
        domain.register(projection)
    domain.register(catalog.ExternalProjection, externally_populated=True)
    domain.register(
        catalog.PartialProjector,
        projector_for=catalog.PartialProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.FullProjector,
        projector_for=catalog.FullProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.GuardProjector,
        projector_for=catalog.GuardProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.DynamicProjector,
        projector_for=catalog.DynamicProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.IdentityOnlyProjector,
        projector_for=catalog.IdentityOnlyProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.MultiProjectorA,
        projector_for=catalog.MultiProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.MultiProjectorB,
        projector_for=catalog.MultiProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.ExternalProjector,
        projector_for=catalog.ExternalProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.CompleteProjector,
        projector_for=catalog.CompleteProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.ReceiverProjector,
        projector_for=catalog.ReceiverProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.DeleteProjector,
        projector_for=catalog.DeleteProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.BulkProjector,
        projector_for=catalog.BulkProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.HelperProjector,
        projector_for=catalog.HelperProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.UnrelatedProjector,
        projector_for=catalog.UnrelatedProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.NoSourceProjector,
        projector_for=catalog.NoSourceProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.SelfHelperProjector,
        projector_for=catalog.SelfHelperProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.StaticHelperProjector,
        projector_for=catalog.StaticHelperProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.TemplateProjector,
        projector_for=catalog.TemplateProjection,
        aggregates=[catalog.Thing],
    )
    domain.register(
        catalog.LocalImportProjector,
        projector_for=remote.RemoteProjection,
        aggregates=[catalog.Thing],
    )
    domain.init(traverse=False)
    return IRBuilder(domain).build()


class TestUnsourcedProjectionField:
    def test_unwritten_field_flagged_by_name(self, flagged_ir):
        """``PartialProjector`` writes ``name``, ``email``, ``status`` and ``region`` by keyword and never writes ``city``."""
        assert _fields_for(flagged_ir, catalog.PartialProjection) == ["city"]
        finding = next(
            d
            for d in _flagged(flagged_ir)
            if d["element"] == fqn(catalog.PartialProjection)
        )
        assert "city" in finding["message"]
        assert finding["level"] == "info"
        assert finding["category"] == "handler_completeness"

    def test_attribute_write_sources_only_written_fields(self, flagged_ir):
        """``FullProjector`` writes ``title`` and ``body`` as attributes and nothing else.

        The rule emits in sorted field-name order. If the rule ignored attribute
        writes, the write set would be empty and the evidence guard would flag
        nothing.
        """
        assert _fields_for(flagged_ir, catalog.FullProjection) == [
            "author",
            "subtitle",
        ]

    def test_externally_populated_projection_opts_out(self, flagged_ir):
        """No projector writes ``note`` on ``ExternalProjection``, which is registered ``externally_populated``."""
        assert fqn(catalog.ExternalProjection) in flagged_ir["projections"]
        assert _fields_for(flagged_ir, catalog.ExternalProjection) == []

    def test_no_observable_writes_flags_nothing(self, flagged_ir):
        """``GuardProjector`` builds its record through a helper the analysis cannot follow, so the evidence guard skips the projection."""
        # The projection is in the IR, so the empty result comes from the skip.
        assert fqn(catalog.GuardProjection) in flagged_ir["projections"]
        assert _fields_for(flagged_ir, catalog.GuardProjection) == []

    def test_dynamic_construction_flags_nothing(self, flagged_ir):
        """A ``**kwargs`` construction disables the check, even though no write names ``second``."""
        assert _fields_for(flagged_ir, catalog.DynamicProjection) == []

    def test_identity_field_never_flagged(self, flagged_ir):
        """The only unwritten field of ``IdentityOnlyProjection`` is its ``identity_field``, ``key``."""
        assert _fields_for(flagged_ir, catalog.IdentityOnlyProjection) == []
        assert "key" not in _fields_for(flagged_ir, catalog.PartialProjection)

    def test_sourced_fields_are_the_union_across_projectors(self, flagged_ir):
        """``MultiProjectorA`` writes ``alpha``.

        ``MultiProjectorB`` writes ``beta``. A check per projector would also flag ``alpha`` or ``beta``.
        """
        assert _fields_for(flagged_ir, catalog.MultiProjection) == ["gamma"]

    def test_fully_sourced_projection_flags_nothing(self, flagged_ir):
        """``CompleteProjector`` names every field of ``CompleteProjection`` except the identity.

        This case does not rely on the identity exemption. A rule that emitted for
        a sourced field would fail here.
        """
        assert fqn(catalog.CompleteProjection) in flagged_ir["projections"]
        assert _fields_for(flagged_ir, catalog.CompleteProjection) == []

    def test_a_write_on_a_handler_parameter_is_not_evidence(self, flagged_ir):
        """``ReceiverProjector`` assigns ``byline`` on ``self``, a parameter of the handler, so the write provably misses the record.

        A construction sources ``headline``, so the evidence guard lets the rule
        run. If the rule counted every ``is_write`` fact, the findings would not
        include ``byline``.
        """
        assert _fields_for(flagged_ir, catalog.ReceiverProjection) == ["byline"]

    def test_a_delete_is_not_evidence(self, flagged_ir):
        """``DeleteProjector`` stores ``kept`` and deletes ``marker``.

        Both operations are ``is_write`` attribute facts. Only the write to
        ``kept`` stores a value. If the rule read ``is_write`` alone, it would
        count the delete as a source for ``marker``.
        """
        assert _fields_for(flagged_ir, catalog.DeleteProjection) == ["marker"]

    def test_a_bulk_update_is_neither_evidence_nor_a_disabler(self, flagged_ir):
        """``BulkProjector`` names ``first`` in a construction and then calls ``update(**changes)``.

        A call fact carries only the callee name. The rule therefore cannot tell
        this ``update`` from ``dict.update``, or tie it to the projection. If the
        rule read it as a write, the check would turn off here. Any ``mapping.update(**changes)`` in
        any projector method would then stop the rule from reporting.
        """
        assert _fields_for(flagged_ir, catalog.BulkProjection) == ["second"]

    def test_a_helper_parameter_write_is_evidence(self, flagged_ir):
        """``HelperProjector`` writes ``headline`` through ``_apply(self, record, event)``, where the record is a parameter of the helper.

        The rule excludes a write on a handler parameter, and applies that
        exclusion to handlers only. If the rule applied that exclusion to a
        helper, it would report ``headline`` beside the unwritten ``byline``.
        """
        assert _fields_for(flagged_ir, catalog.HelperProjection) == ["byline"]

    def test_a_write_on_an_unrelated_object_is_not_evidence(self, flagged_ir):
        """``UnrelatedProjector`` builds its record through a helper the analysis cannot follow.

        Its only visible write sets ``trail`` on a plain object. ``trail`` names
        no field of the projection, so the rule observes no write and skips the
        projection. If the rule counted that write, it would pass the evidence
        guard and report ``label``.
        """
        assert fqn(catalog.UnrelatedProjection) in flagged_ir["projections"]
        assert _fields_for(flagged_ir, catalog.UnrelatedProjection) == []

    def test_a_helper_write_on_its_own_receiver_is_not_evidence(self, flagged_ir):
        """``SelfHelperProjector`` sources ``headline`` on the record and hands ``byline`` to a helper that assigns it on ``self``.

        The receiver of a helper is the projector, so that write sources nothing.
        If the rule counted writes on the receiver of a helper, the findings
        would not include ``byline``.
        """
        assert _fields_for(flagged_ir, catalog.SelfHelperProjection) == ["byline"]

    def test_a_static_helper_has_no_receiver_to_drop(self, flagged_ir):
        """``StaticHelperProjector`` writes ``tagline`` through a ``@staticmethod`` whose first parameter is the record.

        A static method has no receiver, so the first-parameter exclusion does not
        apply. Applied here, it would report ``tagline`` beside the unwritten
        ``footer``.
        """
        assert _fields_for(flagged_ir, catalog.StaticHelperProjection) == ["footer"]

    def test_a_positional_template_construction_flags_nothing(self, flagged_ir):
        """``TemplateProjector`` passes a template dict positionally.

        The container merges the keys of that dict in as fields. The rule cannot
        see those keys, so it disables the check for the projection. If the rule
        read the keywords as the whole field set, it would report ``first`` and
        ``second``.
        """
        assert fqn(catalog.TemplateProjection) in flagged_ir["projections"]
        assert _fields_for(flagged_ir, catalog.TemplateProjection) == []

    def test_an_unresolvable_projector_fails_open(self, flagged_ir):
        """``type()`` builds ``NoSourceProjector``, so the element index finds no class body for it.

        The rule skips the projector and raises nothing.
        """
        assert fqn(catalog.NoSourceProjection) in flagged_ir["projections"]
        assert _fields_for(flagged_ir, catalog.NoSourceProjection) == []

    def test_a_projection_imported_inside_the_handler_is_checked(self, flagged_ir):
        """``LocalImportProjector`` imports ``RemoteProjection`` inside its handler, and the import resolves the construction.

        A rule that ignored the import would observe no write, and the evidence
        guard would flag nothing.
        """
        assert _fields_for(flagged_ir, remote.RemoteProjection) == ["byline"]
