from vendor import Base, VendorBase

from protean import Aggregate, Command, Domain, Projection
from protean.fields import Auto, DateTime, Identifier

domain = Domain(name="Inherited")
OPTIONS = {"event_sourced": True}
NO_OPTIONS = {}
CACHE = {"cache": "default"}


class BaseCommand(Command):
    note = Identifier()


class PlaceOrder(BaseCommand):
    key = Identifier(identifier=True)


class CancelOrder(PlaceOrder):
    other_key = Identifier(identifier=True)


class Mixed(VendorBase, Aggregate):
    key = Auto(identifier=True)


class PlainBase:
    pass


class Plain(PlainBase):
    key = Auto(identifier=True)


class Base(Base):
    key = Auto(identifier=True)


class SourcedBase(Aggregate, event_sourced=True):
    placed_at = DateTime(auto_now_add=True)


class SourcedChild(SourcedBase):
    created_at = DateTime(auto_now_add=True)


class ByKeywords(Aggregate, **OPTIONS):
    placed_at = DateTime(auto_now_add=True)


@domain.aggregate(**OPTIONS)
class ByDecorator:
    placed_at = DateTime(auto_now_add=True)


class ByFalse(Aggregate, event_sourced=False, **NO_OPTIONS):
    placed_at = DateTime(auto_now_add=True)


class ViewByKeywords(Projection, **CACHE):
    seen_at = DateTime(auto_now_add=True)


@domain.projection(cache="default")
class ViewByDecorator:
    seen_at = DateTime(auto_now_add=True)


class ViewByCall(Projection):
    seen_at = DateTime(auto_now_add=True)


domain.register(ViewByCall, cache="default")


class ViewUncached(Projection):
    seen_at = DateTime(auto_now_add=True)


domain.register(ViewUncached)
