"""Projector method bodies for the UNSOURCED_PROJECTION_FIELD tests.

The test registers each projection and projector as a domain, the same as for
``behavioral_domain.behavior``. A projection name then resolves to a registered
element FQN. A projector method that constructs the projection gives a
``ConstructionFact`` on the projection's FQN.
"""

from protean import Aggregate, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto, computed, field


class Thing(Aggregate):
    thing_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class ThingHappened(Event, part_of=Thing):
    thing_id: str = field(identifier=True)
    name: str | None = field(max_length=50, default=None)
    email: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    region: str | None = field(max_length=50, default=None)


class OtherHappened(Event, part_of=Thing):
    thing_id: str = field(identifier=True)
    email: str | None = field(max_length=100, default=None)


class PartialProjection(Projection):
    key: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    email: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    region: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=50, default=None)


class PartialProjector(Projector, projector_for=PartialProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # Positive case: the construction names every data field except
        # ``city``, so the rule flags ``city``.
        record = PartialProjection(
            key=event.thing_id,
            name=event.name,
            email=event.email,
            status=event.status,
            region=event.region,
        )
        current_domain.repository_for(PartialProjection).add(record)


class FullProjection(Projection):
    key: str = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)
    body: str | None = field(max_length=200, default=None)
    subtitle: str | None = field(max_length=50, default=None)
    author: str | None = field(max_length=50, default=None)


class FullProjector(Projector, projector_for=FullProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # Attribute writes source ``title`` and ``body``, and the rule flags
        # ``subtitle`` and ``author``. Without the attribute-evidence branch the
        # write set is empty, and the evidence guard then flags nothing. The
        # flagged fields also test the sort order of findings: ``author`` comes
        # before ``subtitle``, though the class declares them the other way
        # round.
        record = current_domain.repository_for(FullProjection).get(event.thing_id)
        record.title = event.name
        record.body = event.email
        current_domain.repository_for(FullProjection).add(record)


def _build_guard_record(event: ThingHappened) -> "GuardProjection":
    """Build the record outside ``GuardProjector``, so ``element_facts(GuardProjector)`` records no construction."""
    return GuardProjection(key=event.thing_id, label=event.name)


class GuardProjection(Projection):
    key: str = auto(identifier=True)
    label: str | None = field(max_length=50, default=None)


class GuardProjector(Projector, projector_for=GuardProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # The evidence guard case: the analysis finds no field write in this
        # projector's own methods. The rule then skips ``GuardProjection``.
        record = _build_guard_record(event)
        current_domain.repository_for(GuardProjection).add(record)


class DynamicProjection(Projection):
    key: str = auto(identifier=True)
    first: str | None = field(max_length=50, default=None)
    second: str | None = field(max_length=50, default=None)


class DynamicProjector(Projector, projector_for=DynamicProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # A ``**data`` splat beside a named field makes the field set
        # unknowable. The rule then disables the check for this projection and
        # flags nothing, though no keyword names ``second``.
        data = {"first": event.name, "second": event.email}
        record = DynamicProjection(key=event.thing_id, **data)
        current_domain.repository_for(DynamicProjection).add(record)


class IdentityOnlyProjection(Projection):
    key: str = auto(identifier=True)
    caption: str | None = field(max_length=50, default=None)


class IdentityOnlyProjector(
    Projector, projector_for=IdentityOnlyProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # The framework fills the identity field ``key`` on write, so the rule
        # exempts it and flags nothing.
        record = IdentityOnlyProjection(caption=event.name)
        current_domain.repository_for(IdentityOnlyProjection).add(record)


class MultiProjection(Projection):
    key: str = auto(identifier=True)
    alpha: str | None = field(max_length=50, default=None)
    beta: str | None = field(max_length=50, default=None)
    gamma: str | None = field(max_length=50, default=None)


class MultiProjectorA(Projector, projector_for=MultiProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        record = MultiProjection(key=event.thing_id, alpha=event.name)
        current_domain.repository_for(MultiProjection).add(record)


class MultiProjectorB(Projector, projector_for=MultiProjection, aggregates=[Thing]):
    @on(OtherHappened)
    def on_other_happened(self, event: OtherHappened) -> None:
        # Coverage is the union of this projector and ``MultiProjectorA``, so
        # only ``gamma`` is flagged. A check per projector would also flag
        # ``alpha`` or ``beta``.
        record = MultiProjection(key=event.thing_id, beta=event.email)
        current_domain.repository_for(MultiProjection).add(record)


class ExternalProjection(Projection, externally_populated=True):
    key: str = auto(identifier=True)
    tag: str | None = field(max_length=50, default=None)
    note: str | None = field(max_length=50, default=None)


class ExternalProjector(
    Projector, projector_for=ExternalProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # The projection is registered ``externally_populated``, so the rule
        # skips it and does not flag ``note``. Without the opt-out branch, the
        # rule would flag ``note``.
        record = ExternalProjection(key=event.thing_id, tag=event.name)
        current_domain.repository_for(ExternalProjection).add(record)


class CompleteProjection(Projection):
    key: str = auto(identifier=True)
    headline: str | None = field(max_length=50, default=None)
    summary: str | None = field(max_length=200, default=None)


class CompleteProjector(
    Projector, projector_for=CompleteProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # Every non-identity field is named, so a finding here means the rule
        # reported a covered field.
        record = CompleteProjection(
            key=event.thing_id,
            headline=event.name,
            summary=event.email,
        )
        current_domain.repository_for(CompleteProjection).add(record)


class ComputedProjection(Projection):
    key: str = field(identifier=True, max_length=50)
    size: int
    colour: str | None = None

    @computed
    def doubled(self) -> int:
        return self.size * 2


class ComputedProjector(
    Projector, projector_for=ComputedProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # The construction leaves ``colour`` unwritten, so the rule runs.
        record = ComputedProjection(key=event.thing_id, size=len(event.name))
        current_domain.repository_for(ComputedProjection).add(record)


class ReceiverProjection(Projection):
    key: str = auto(identifier=True)
    headline: str | None = field(max_length=50, default=None)
    byline: str | None = field(max_length=50, default=None)


class ReceiverProjector(
    Projector, projector_for=ReceiverProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # ``self`` is a parameter of this handler and provably not the record.
        # The write to ``self.byline`` is then no evidence, and ``byline`` stays
        # flagged.
        self.byline = event.name
        record = ReceiverProjection(key=event.thing_id, headline=event.name)
        current_domain.repository_for(ReceiverProjection).add(record)


class DeleteProjection(Projection):
    key: str = auto(identifier=True)
    kept: str | None = field(max_length=50, default=None)
    marker: str | None = field(max_length=50, default=None)


class DeleteProjector(Projector, projector_for=DeleteProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # Both statements give ``is_write`` attribute facts. Only the store fills
        # a value. The ``del`` unbinds ``marker``, so ``marker`` stays flagged.
        record = current_domain.repository_for(DeleteProjection).get(event.thing_id)
        record.kept = event.name
        del record.marker
        current_domain.repository_for(DeleteProjection).add(record)


class BulkProjection(Projection):
    key: str = auto(identifier=True)
    first: str | None = field(max_length=50, default=None)
    second: str | None = field(max_length=50, default=None)


class BulkProjector(Projector, projector_for=BulkProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # A call fact carries only the callee name, so the rule cannot tie this
        # ``update`` to the projection, the same as for a ``dict.update``. The
        # rule treats the call as no write and keeps the check on, so ``second``
        # stays flagged.
        repository = current_domain.repository_for(BulkProjection)
        record = BulkProjection(key=event.thing_id, first=event.name)
        repository.add(record)
        changes = {"second": event.email}
        repository._dao.query.filter(key=event.thing_id).update(**changes)


class NoSourceProjection(Projection):
    key: str = auto(identifier=True)
    label: str | None = field(max_length=50, default=None)
    extra: str | None = field(max_length=50, default=None)


def _no_source_handler(self, event: ThingHappened) -> None:
    """Handle the event for ``NoSourceProjector``, which ``type()`` builds without a class body."""
    record = NoSourceProjection(key=event.thing_id, label=event.name)
    current_domain.repository_for(NoSourceProjection).add(record)


#: The source holds no ``class NoSourceProjector``, so ``element_class_entry``
#: returns ``None``. The rule fails open and skips the projector without
#: raising. ``NoSourceProjection`` then has no observed write, and the rule
#: reports none of its fields, ``extra`` included.
NoSourceProjector = type(
    "NoSourceProjector",
    (Projector,),
    {"on_thing_happened": on(ThingHappened)(_no_source_handler)},
    projector_for=NoSourceProjection,
    aggregates=[Thing],
)


class HelperProjection(Projection):
    key: str = auto(identifier=True)
    headline: str | None = field(max_length=50, default=None)
    byline: str | None = field(max_length=50, default=None)


class HelperProjector(Projector, projector_for=HelperProjection, aggregates=[Thing]):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        record = HelperProjection(key=event.thing_id)
        self._apply(record, event)
        current_domain.repository_for(HelperProjection).add(record)

    def _apply(self, record: HelperProjection, event: ThingHappened) -> None:
        # ``record`` is a parameter of this helper. The rule must apply its
        # exclusion of handler parameters to handlers only. Otherwise it drops
        # this write and reports ``headline``.
        record.headline = event.name


class _AuditLog:
    trail: str | None = None


def _build_unrelated_record(event: ThingHappened) -> "UnrelatedProjection":
    """Build the record outside ``UnrelatedProjector``, so its facts record no construction."""
    return UnrelatedProjection(key=event.thing_id, label=event.name)


class UnrelatedProjection(Projection):
    key: str = auto(identifier=True)
    label: str | None = field(max_length=50, default=None)


class UnrelatedProjector(
    Projector, projector_for=UnrelatedProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # ``trail`` is no field of ``UnrelatedProjection``, so its write is no
        # evidence. The evidence guard stays in place. The rule skips the
        # projection and flags nothing. A rule that counted this write would
        # report every field of the projection.
        record = _build_unrelated_record(event)
        log = _AuditLog()
        log.trail = event.name
        current_domain.repository_for(UnrelatedProjection).add(record)


class SelfHelperProjection(Projection):
    key: str = auto(identifier=True)
    headline: str | None = field(max_length=50, default=None)
    byline: str | None = field(max_length=50, default=None)


class SelfHelperProjector(
    Projector, projector_for=SelfHelperProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        record = SelfHelperProjection(key=event.thing_id, headline=event.name)
        self._stash(event)
        current_domain.repository_for(SelfHelperProjection).add(record)

    def _stash(self, event: ThingHappened) -> None:
        # ``self`` is the receiver of this helper, the projector. The write is
        # no record write, so ``byline`` stays flagged.
        self.byline = event.name


class StaticHelperProjection(Projection):
    key: str = auto(identifier=True)
    tagline: str | None = field(max_length=50, default=None)
    footer: str | None = field(max_length=50, default=None)


class StaticHelperProjector(
    Projector, projector_for=StaticHelperProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        record = StaticHelperProjection(key=event.thing_id)
        self._apply(record, event)
        current_domain.repository_for(StaticHelperProjection).add(record)

    @staticmethod
    def _apply(record: StaticHelperProjection, event: ThingHappened) -> None:
        # A ``@staticmethod`` has no receiver, so the rule drops no parameter
        # here. It flags only ``footer``. Dropping ``record`` would report
        # ``tagline``.
        record.tagline = event.name


class TemplateProjection(Projection):
    key: str = auto(identifier=True)
    first: str | None = field(max_length=50, default=None)
    second: str | None = field(max_length=50, default=None)


class TemplateProjector(
    Projector, projector_for=TemplateProjection, aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # A positional argument raises ``TypeError`` at runtime. The rule
        # cannot see the keys of the dict, so it disables the check.
        # It flags nothing, though no keyword names ``first`` or ``second``.
        data = {"first": event.name, "second": event.email}
        record = TemplateProjection(data, key=event.thing_id)
        current_domain.repository_for(TemplateProjection).add(record)


class LocalImportProjector(
    Projector, projector_for="RemoteProjection", aggregates=[Thing]
):
    @on(ThingHappened)
    def on_thing_happened(self, event: ThingHappened) -> None:
        # The import inside the handler resolves the construction, so the rule
        # flags ``byline``.
        from .remote import RemoteProjection

        record = RemoteProjection(key=event.thing_id, headline=event.name)
        current_domain.repository_for(RemoteProjection).add(record)
