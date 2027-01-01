"""Fixture: a module that reads the parent of each child and imports no parent."""

from .aliased_child import AliasedChild
from .branched_child import BranchedChild
from .contained_child import ContainedChild
from .guarded_child import GuardedChild
from .inherited_child import InheritedChild
from .nested_child import NestedChild
from .renamed_child import RenamedChild
from .single_child import SingleChild
from .starred_child import StarredChild
from .switched_child import SwitchedChild
from .united_child import UnitedChild
from .wrapped_child import WrappedChild


def read(
    aliased: AliasedChild,
    branched: BranchedChild,
    contained: ContainedChild,
    guarded: GuardedChild,
    inherited: InheritedChild,
    nested: NestedChild,
    renamed: RenamedChild,
    single: SingleChild,
    starred: StarredChild,
    switched: SwitchedChild,
    united: UnitedChild,
    wrapped: WrappedChild,
) -> None:
    reveal_type(aliased.aliased_parent)
    reveal_type(branched.branched_parent)
    reveal_type(contained.contained_parent)
    reveal_type(guarded.guarded_parent)
    reveal_type(inherited.inherited_parent)
    reveal_type(nested.nested_parent)
    reveal_type(renamed.renamed_parent)
    reveal_type(single.single_parent)
    reveal_type(starred.starred_parent)
    reveal_type(switched.switched_parent)
    reveal_type(united.united_parent)
    reveal_type(wrapped.wrapped_parent)
