"""Fixture: an annotation-only identifier stops the added ``id``, as an assigned one does."""

from protean import Aggregate, Domain, Entity, Projection
from protean.fields import Auto, Identifier, String

domain = Domain(name="AnnotationOnlyIdentifier")


@domain.aggregate
class DecIdentifierAggregate:
    pid: Identifier(identifier=True)


reveal_type(DecIdentifierAggregate(pid="1").id)  # DecIdentifierAggregate id
DecIdentifierAggregate(pid="1", id="x")  # DecIdentifierAggregate call


@domain.aggregate
class DecAutoAggregate:
    pid: Auto(identifier=True)


reveal_type(DecAutoAggregate(pid="1").id)  # DecAutoAggregate id
DecAutoAggregate(pid="1", id="x")  # DecAutoAggregate call


class SubIdentifierAggregate(Aggregate):
    pid: Identifier(identifier=True)


reveal_type(SubIdentifierAggregate(pid="1").id)  # SubIdentifierAggregate id
SubIdentifierAggregate(pid="1", id="x")  # SubIdentifierAggregate call


class SubAutoAggregate(Aggregate):
    pid: Auto(identifier=True)


reveal_type(SubAutoAggregate(pid="1").id)  # SubAutoAggregate id
SubAutoAggregate(pid="1", id="x")  # SubAutoAggregate call


@domain.entity
class DecIdentifierEntity:
    pid: Identifier(identifier=True)


reveal_type(DecIdentifierEntity(pid="1").id)  # DecIdentifierEntity id
DecIdentifierEntity(pid="1", id="x")  # DecIdentifierEntity call


@domain.entity
class DecAutoEntity:
    pid: Auto(identifier=True)


reveal_type(DecAutoEntity(pid="1").id)  # DecAutoEntity id
DecAutoEntity(pid="1", id="x")  # DecAutoEntity call


class SubIdentifierEntity(Entity):
    pid: Identifier(identifier=True)


reveal_type(SubIdentifierEntity(pid="1").id)  # SubIdentifierEntity id
SubIdentifierEntity(pid="1", id="x")  # SubIdentifierEntity call


class SubAutoEntity(Entity):
    pid: Auto(identifier=True)


reveal_type(SubAutoEntity(pid="1").id)  # SubAutoEntity id
SubAutoEntity(pid="1", id="x")  # SubAutoEntity call


@domain.projection
class DecIdentifierProjection:
    pid: Identifier(identifier=True)


reveal_type(DecIdentifierProjection(pid="1").id)  # DecIdentifierProjection id
DecIdentifierProjection(pid="1", id="x")  # DecIdentifierProjection call


@domain.projection
class DecAutoProjection:
    pid: Auto(identifier=True)


reveal_type(DecAutoProjection(pid="1").id)  # DecAutoProjection id
DecAutoProjection(pid="1", id="x")  # DecAutoProjection call


class SubIdentifierProjection(Projection):
    pid: Identifier(identifier=True)


reveal_type(SubIdentifierProjection(pid="1").id)  # SubIdentifierProjection id
SubIdentifierProjection(pid="1", id="x")  # SubIdentifierProjection call


class SubAutoProjection(Projection):
    pid: Auto(identifier=True)


reveal_type(SubAutoProjection(pid="1").id)  # SubAutoProjection id
SubAutoProjection(pid="1", id="x")  # SubAutoProjection call


@domain.aggregate
class DecPlain:
    name: String(max_length=10)


reveal_type(DecPlain(id="x").id)  # DecPlain id


@domain.aggregate
class DecNotIdentifier:
    pid: Identifier(identifier=False)


reveal_type(DecNotIdentifier(id="x").id)  # DecNotIdentifier id


class SubPlain(Aggregate):
    name: String(max_length=10)


reveal_type(SubPlain(id="x").id)  # SubPlain id


class SubNotIdentifier(Aggregate):
    pid: Identifier(identifier=False)


reveal_type(SubNotIdentifier(id="x").id)  # SubNotIdentifier id


def build() -> None:
    class SubLocalAggregate(Aggregate):
        pid: Identifier(identifier=True)

    reveal_type(SubLocalAggregate(pid="1").id)  # SubLocalAggregate id
    SubLocalAggregate(pid="1", id="x")  # SubLocalAggregate call


# The decorator drops an underscored name at runtime and adds ``id``.
@domain.aggregate
class DecUnderscored:
    _pid: Identifier(identifier=True)


reveal_type(DecUnderscored(id="x").id)  # DecUnderscored id


@domain.aggregate
class DecUnderscoredAssigned:
    _pid = Identifier(identifier=True)


reveal_type(DecUnderscoredAssigned(id="x").id)  # DecUnderscoredAssigned id


# A class that extends a base gets no ``id`` at runtime beside such a name.
class SubUnderscored(Aggregate):
    _pid: Identifier(identifier=True)


reveal_type(SubUnderscored().id)  # SubUnderscored id
SubUnderscored(id="x")  # SubUnderscored call


@domain.aggregate
class DecSubUnderscored(Aggregate):
    _pid: Identifier(identifier=True)


reveal_type(DecSubUnderscored().id)  # DecSubUnderscored id
DecSubUnderscored(id="x")  # DecSubUnderscored call
