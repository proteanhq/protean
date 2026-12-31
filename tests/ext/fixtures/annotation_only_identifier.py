"""Fixture: an annotation-only identifier stops the added ``id``, as an assigned one does."""

from protean import Aggregate, Entity, Projection, fields
from protean.fields import Auto, Identifier, Integer, String


class SubIdentifierAggregate(Aggregate):
    pid: Identifier(identifier=True)


reveal_type(SubIdentifierAggregate(pid="1").id)  # SubIdentifierAggregate id
SubIdentifierAggregate(pid="1", id="x")  # SubIdentifierAggregate call


class SubAutoAggregate(Aggregate):
    pid: Auto(identifier=True)


reveal_type(SubAutoAggregate(pid="1").id)  # SubAutoAggregate id
SubAutoAggregate(pid="1", id="x")  # SubAutoAggregate call


class SubIdentifierEntity(Entity):
    pid: Identifier(identifier=True)


reveal_type(SubIdentifierEntity(pid="1").id)  # SubIdentifierEntity id
SubIdentifierEntity(pid="1", id="x")  # SubIdentifierEntity call


class SubAutoEntity(Entity):
    pid: Auto(identifier=True)


reveal_type(SubAutoEntity(pid="1").id)  # SubAutoEntity id
SubAutoEntity(pid="1", id="x")  # SubAutoEntity call


class SubIdentifierProjection(Projection):
    pid: Identifier(identifier=True)


reveal_type(SubIdentifierProjection(pid="1").id)  # SubIdentifierProjection id
SubIdentifierProjection(pid="1", id="x")  # SubIdentifierProjection call


class SubAutoProjection(Projection):
    pid: Auto(identifier=True)


reveal_type(SubAutoProjection(pid="1").id)  # SubAutoProjection id
SubAutoProjection(pid="1", id="x")  # SubAutoProjection call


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


# An underscored name that is the identifier also stops the added ``id``.
class SubUnderscored(Aggregate):
    _pid: Identifier(identifier=True)


reveal_type(SubUnderscored().id)  # SubUnderscored id
SubUnderscored(id="x")  # SubUnderscored call


# The assigned field replaces the annotation's.
class SubConflict(Aggregate):
    pid: Identifier(identifier=True) = Identifier(identifier=False)


reveal_type(SubConflict(pid="1", id="x").id)  # SubConflict id


class SubModuleConflict(Aggregate):
    pid: fields.Identifier(identifier=True) = fields.Identifier(identifier=False)


reveal_type(SubModuleConflict(id="x").id)  # SubModuleConflict id


class SubAssignedIdentifier(Aggregate):
    pid: Identifier(identifier=False) = Identifier(identifier=True)


reveal_type(SubAssignedIdentifier(pid="1").id)  # SubAssignedIdentifier id
SubAssignedIdentifier(pid="1", id="x")  # SubAssignedIdentifier call


# A plain default leaves the annotation as the declaration.
class SubPlainDefault(Aggregate):
    pid: Integer(identifier=True) = 5


reveal_type(SubPlainDefault(pid=1).id)  # SubPlainDefault id
SubPlainDefault(pid=1, id="x")  # SubPlainDefault call
